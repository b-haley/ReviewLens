
[CmdletBinding()]
param(
    [string]$Root = (Get-Location).Path,
    [switch]$Preview,
    [switch]$SkipChecks
)

$ErrorActionPreference = 'Stop'
$Root = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Root)
$python = Join-Path $Root '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $python)) {
    throw 'Project .venv not found.'
}

& $python -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3,12) else 1)'

if ($LASTEXITCODE -ne 0) {
    throw 'Python 3.12 required.'
}

$previewFlag = if ($Preview) { '1' } else { '0' }

$installer = @'
import ast
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from uuid import uuid4

ROOT = Path(sys.argv[1]).resolve()
PREVIEW = sys.argv[2] == "1"
MARK = "# ReviewLens stage 10.8"
BASE = "src/reviewlens/marketplaces/live/"
changes = {}


MODULE = r'''
"""Offline Ozon HTML import and verified DOM review extraction."""

import argparse
import asyncio
import hashlib
import json
import re
from collections import Counter
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from html import unescape
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from bs4 import BeautifulSoup

from reviewlens.domain.enums import Marketplace
from reviewlens.marketplaces.live.contracts import ContractError, LiveError


ITEM = '[data-widget="webListReviews"] [data-review-uuid]'
PREFIX = "html:"
HOSTS = {"www.ozon.ru", "ozon.ru"}


def product_sku(url):
    parts = urlsplit(url)

    if parts.scheme != "https" or parts.netloc not in HOSTS:
        return None

    match = re.fullmatch(
        r"/product/(?:[^/]+-)?([0-9]+)/?",
        parts.path,
    )

    return int(match.group(1)) if match else None


def source_url(html):
    match = re.search(
        r"<!--\s*saved from url=\(\d+\)([^\s]+)",
        html[:8192],
        re.IGNORECASE,
    )

    if match is None:
        raise ContractError("Saved page URL is missing")

    url = unescape(match.group(1))
    sku = product_sku(url)

    if sku is None:
        raise ContractError("Saved HTML is not an Ozon product page")

    return "https://www.ozon.ru" + urlsplit(url).path, sku


def node_text(node):
    if node is None:
        return None

    return node.get_text(" ", strip=True) or None


def valid_uuid(value):
    if not isinstance(value, str):
        return None

    try:
        return str(UUID(value))
    except ValueError:
        return None


def mapping(value):
    return value if isinstance(value, dict) else {}


def pinned_ids(soup):
    result = set()

    for node in soup.select(
        '[id^="state-pinnedReview-"][data-state]'
    ):
        try:
            state = json.loads(node["data-state"])
        except (ValueError, TypeError):
            continue

        footer = mapping(mapping(state).get("reviewFooter"))
        usefulness = mapping(footer.get("usefulness"))
        useful = mapping(usefulness.get("useful"))
        vote = mapping(useful.get("vote"))
        data = mapping(vote.get("data"))

        identifier = valid_uuid(data.get("reviewUuid"))

        if identifier is not None:
            result.add(identifier)

    return result


def read_rating(node):
    container = node.select_one(".rpProduct_d1a")

    if container is None:
        return None

    stars = container.select("svg.a5d5_5_8-a8")

    if len(stars) != 5:
        return None

    rating = sum(
        "a5d5_5_8-a9" in star.get("class", [])
        for star in stars
    )

    return rating if 1 <= rating <= 5 else None


def read_timestamp(node):
    value = str(node.get("publishedat", ""))

    if not value.isascii() or not value.isdecimal():
        return None

    try:
        stamp = datetime.fromtimestamp(int(value), UTC)
    except (ValueError, OverflowError, OSError):
        return None

    minimum = datetime(2000, 1, 1, tzinfo=UTC)
    maximum = datetime.now(UTC) + timedelta(days=1)

    if not minimum <= stamp <= maximum:
        return None

    return stamp.isoformat()


def read_variant(node):
    candidates = {
        sku
        for link in node.select("a.rpProduct_ae1[href]")
        if (sku := product_sku(link["href"])) is not None
    }

    return next(iter(candidates)) if len(candidates) == 1 else None


def read_media(node):
    gallery = node.select_one(".rpProduct_ab6")

    if gallery is None:
        return False, False

    photo = False
    video = False

    for element in gallery.select("img, video, source"):
        values = " ".join(
            str(element.get(key, ""))
            for key in ("src", "srcset", "poster")
        )

        if "/rp-photo-" in values:
            photo = True

        if "/video-" in values or ".mp4" in values:
            video = True

        if element.name == "video":
            video = True

    return (
        True if photo else None,
        True if video else None,
    )


def parse_ozon(html, sku):
    soup = BeautifulSoup(html, "html.parser")
    title = node_text(soup.title) or ""

    if "antibot challenge" in title.casefold():
        raise ContractError(
            "Ozon access denied. Import an accessible saved product page."
        )

    cards = soup.select(ITEM)
    excluded_pinned = pinned_ids(soup)

    seen = {}
    other_skus = Counter()

    rows = []
    skipped_pinned = 0
    unattributed = 0
    invalid = 0
    duplicate_count = 0

    for node in cards:
        identifier = valid_uuid(node.get("data-review-uuid"))

        if identifier is None:
            invalid += 1
            continue

        if identifier in excluded_pinned:
            skipped_pinned += 1
            continue

        if identifier in seen:
            duplicate_count += 1
            continue

        review_sku = read_variant(node)
        seen[identifier] = review_sku

        if review_sku is None:
            unattributed += 1
            continue

        if review_sku != sku:
            other_skus[review_sku] += 1
            continue

        rating = read_rating(node)

        if rating is None:
            invalid += 1
            continue

        parts = [
            text
            for element in node.select(
                ".rpProduct_d3a .rpProduct_a3d"
            )
            if (text := node_text(element))
        ]

        text = "\n".join(parts) or None

        truncated = node.select_one(
            ".rpProduct_d3a .rpProduct_a4d"
        ) is not None

        photo, video = read_media(node)

        rows.append({
            "review_id": identifier,
            "review_sku": review_sku,
            "rating": rating,

            # Do not score incomplete text.
            "text": None if truncated else text,
            "text_preview": text if truncated else None,
            "text_truncated": truncated,

            "published_at": read_timestamp(node),
            "date_display": node_text(
                node.select_one(".rpProduct_a1d")
            ),
            "variant_params_display": node_text(
                node.select_one("a.rpProduct_ae1")
            ),
            "has_photo": photo,
            "has_video": video,
        })

    diagnostics = {
        "visible_cards": len(cards),
        "unique_nonpinned_ids": len(seen),
        "pinned_excluded": skipped_pinned,
        "duplicates_excluded": duplicate_count,
        "invalid": invalid,
        "unattributed": unattributed,
        "other_sku": sum(other_skus.values()),
        "other_sku_counts": {
            str(key): value
            for key, value in sorted(other_skus.items())
        },
        "selected_sku_count": len(rows),
        "text_count": sum(bool(r["text"]) for r in rows),
        "dated_count": sum(
            bool(r["published_at"]) for r in rows
        ),
        "truncated_count": sum(
            r["text_truncated"] for r in rows
        ),
        "rating_counts": {
            str(rating): sum(
                row["rating"] == rating for row in rows
            )
            for rating in range(1, 6)
        },
        "comments_anchor_present": (
            soup.select_one("#comments") is not None
        ),
    }

    return rows, "ozon_verified_sku", diagnostics


def read_html(path, root):
    from reviewlens.marketplaces.live.dom_pool import load_dom_config

    cfg = load_dom_config(root)

    if path.suffix.casefold() not in {".html", ".htm"}:
        raise LiveError("Select an HTML file")

    maximum = int(cfg["max_html_bytes"])

    try:
        with path.open("rb") as stream:
            raw = stream.read(maximum + 1)
    except OSError as exc:
        raise LiveError("Cannot read selected HTML") from exc

    if len(raw) > maximum:
        raise LiveError("HTML exceeds configured size limit")

    return raw


def decode_html(raw):
    try:
        return raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise LiveError("HTML must be encoded as UTF-8") from exc


def file_reference(path, root):
    path = Path(path).resolve()
    raw = read_html(path, root)
    digest = hashlib.sha256(raw).hexdigest()

    return f"{PREFIX}{digest}:{path}"


def resolve_reference(reference, root):
    try:
        prefix, expected, filename = reference.split(":", 2)
    except ValueError as exc:
        raise LiveError("Invalid HTML reference") from exc

    if prefix != "html":
        raise LiveError("Invalid HTML reference")

    raw = read_html(Path(filename), root)
    actual = hashlib.sha256(raw).hexdigest()

    if expected != actual:
        raise LiveError(
            "HTML changed after the task was created. Import it again."
        )

    return raw


def build_snapshot(raw, limit):
    html = decode_html(raw)
    url, sku = source_url(html)

    rows, scope, diagnostics = parse_ozon(html, sku)
    rows = rows[:limit]

    soup = BeautifulSoup(html, "html.parser")

    title = (
        node_text(soup.select_one("h1"))
        or node_text(soup.title)
        or f"Ozon {sku}"
    )

    return {
        "schema_version": 2,
        "marketplace": "ozon",
        "source": "html-import",
        "page_sku": sku,
        "canonical_url": url,
        "title": title,
        "scope": scope,
        "observed_at": datetime.now(UTC).isoformat(),
        "coverage_confirmed": False,
        "stop_reason": "offline_html_import",
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "count": len(rows),
        "diagnostics": diagnostics,
        "reviews": rows,
    }


def import_snapshot(root, reference, limit, settings):
    from reviewlens.marketplaces.live.dom_pool import (
        load_dom_config,
        save_snapshot,
    )

    maximum = min(
        settings.collection.limits.max_reviews,
        load_dom_config(root)["max_reviews"],
    )

    if not 1 <= limit <= maximum:
        raise LiveError("Invalid HTML import review limit")

    raw = resolve_reference(reference, root)
    snapshot = build_snapshot(raw, limit)
    path = save_snapshot(root, snapshot)

    if not snapshot["count"]:
        raise ContractError(
            "No verified reviews for the selected SKU. "
            "Diagnostic snapshot saved."
        )

    return snapshot, path


async def analyze_import(root, request, settings, progress):
    from reviewlens.analysis.semantic.embedding_service import EmbeddingService
    from reviewlens.domain.entities.card import Card
    from reviewlens.domain.entities.variant import Variant
    from reviewlens.domain.enums import IdentityKind
    from reviewlens.domain.value_objects import CardIdentity
    from reviewlens.marketplaces.live.dom_pool import revision_from_row
    from reviewlens.scoring.statistical import analyze_card
    from reviewlens.ui.service import CardView, DesktopResult

    if request.marketplace != Marketplace.OZON:
        raise LiveError("Stage 10.8 HTML import supports Ozon")

    progress("Reading saved Ozon HTML...")

    snapshot, _ = await asyncio.to_thread(
        import_snapshot,
        root,
        request.value,
        request.review_limit,
        settings,
    )

    sku = snapshot["page_sku"]
    market = Marketplace.OZON

    card = Card(
        CardIdentity(market, f"html:ozon:sku:{sku}"),
        snapshot["title"],
        snapshot["canonical_url"],
        identity_kind=IdentityKind.PROVISIONAL,
    )

    variant = Variant(
        marketplace=market,
        external_variant_id=f"html:ozon:sku:{sku}",
        card_id=card.id,
        title=f"SKU {sku}",
        external_product_id=str(sku),
        brand="Ozon",
        model_name=f"SKU {sku}",
    )

    revisions = tuple(
        revision_from_row(
            row,
            card,
            variant,
            settings.app.normalization_version,
        )
        for row in snapshot["reviews"]
    )

    embeddings = (
        EmbeddingService(
            root,
            settings,
            checkpoint=lambda: progress("Semantic analysis..."),
        )
        if settings.semantic.enabled
        else None
    )

    progress("Analyzing imported reviews...")

    result = await asyncio.to_thread(
        analyze_card,
        card,
        (variant,),
        revisions,
        settings,
        exhausted=False,
        min_reviews=settings.collection.limits.default_min_reviews,
        embeddings=embeddings,
    )

    diagnostics = snapshot["diagnostics"]

    view = CardView(
        card.title,
        len(revisions),
        1,
        False,
        result,
        source="html-import",
        stop_reason=snapshot["stop_reason"],
        unattributed=diagnostics["unattributed"],
        other_sku=diagnostics["other_sku"],
        collected_at=snapshot["observed_at"],
    )

    return DesktopResult(
        market,
        settings.app.algorithm_version,
        (view,),
        source="html-import",
        warning=(
            "Imported HTML sample. Coverage is unknown. "
            "Only verified SKU reviews are scored. "
            "Author identities and truncated texts are not used."
        ),
        partial=True,
    )


async def execute(args):
    from reviewlens.config.loader import load_settings
    from reviewlens.ui.service import AnalysisRequest

    root = args.root.resolve()
    settings = load_settings(root)
    reference = file_reference(args.html, root)

    if args.probe:
        snapshot, path = await asyncio.to_thread(
            import_snapshot,
            root,
            reference,
            args.reviews,
            settings,
        )

        summary = {
            key: value
            for key, value in snapshot.items()
            if key != "reviews"
        }

        summary["snapshot"] = str(path)

        print(json.dumps(
            summary,
            ensure_ascii=False,
            indent=2,
        ))
        print("OZON HTML IMPORT OK")
        return

    request = AnalysisRequest(
        Marketplace.OZON,
        reference,
        False,
        1,
        args.reviews,
        live=True,
    )

    result = await analyze_import(
        root,
        request,
        settings,
        print,
    )

    print(json.dumps(
        asdict(result),
        ensure_ascii=False,
        indent=2,
        allow_nan=False,
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--html", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--reviews", type=int, default=200)
    parser.add_argument("--probe", action="store_true")

    args = parser.parse_args()

    try:
        asyncio.run(execute(args))
    except LiveError as exc:
        print(f"IMPORT ERROR: {exc}")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


TESTS = r'''
"""Regression tests for saved Ozon HTML."""

import json
from html import escape

import pytest

from reviewlens.marketplaces.live.contracts import ContractError
from reviewlens.marketplaces.live.ozon_html import (
    parse_ozon,
    product_sku,
    source_url,
)


ID1 = "11111111-1111-4111-8111-111111111111"
ID2 = "22222222-2222-4222-8222-222222222222"


def card(identifier, sku, rating=5, truncated=False):
    stars = "".join(
        '<svg class="a5d5_5_8-a8'
        + (' a5d5_5_8-a9' if index < rating else '')
        + '"></svg>'
        for index in range(5)
    )

    expansion = (
        '<span class="rpProduct_a4d">More</span>'
        if truncated else ""
    )

    return (
        f'<div data-review-uuid="{identifier}" '
        'publishedat="1700000000">'
        f'<div class="rpProduct_d1a">{stars}</div>'
        '<div class="rpProduct_a1d">Date</div>'
        f'<a class="rpProduct_ae1" '
        f'href="https://www.ozon.ru/product/demo-{sku}/">'
        'Variant</a>'
        '<div class="rpProduct_d3a">'
        '<span class="rpProduct_a3d">Review text</span>'
        f'{expansion}</div></div>'
    )


def wrap(*cards):
    return (
        '<div data-widget="webListReviews">'
        + "".join(cards)
        + '</div>'
    )


def test_rating_date_and_sku():
    rows, scope, info = parse_ozon(
        wrap(card(ID1, 42, 4), card(ID2, 43)),
        42,
    )

    assert scope == "ozon_verified_sku"
    assert len(rows) == 1
    assert rows[0]["rating"] == 4
    assert rows[0]["published_at"] is not None
    assert info["other_sku"] == 1


def test_repeated_uuid():
    rows, _, info = parse_ozon(
        wrap(card(ID1, 42), card(ID1, 42)),
        42,
    )

    assert len(rows) == 1
    assert info["duplicates_excluded"] == 1


def test_same_text_different_uuid():
    rows, _, _ = parse_ozon(
        wrap(card(ID1, 42), card(ID2, 42)),
        42,
    )

    assert len(rows) == 2


def test_truncated_text_not_scored():
    rows, _, _ = parse_ozon(
        wrap(card(ID1, 42, truncated=True)),
        42,
    )

    assert rows[0]["text"] is None
    assert rows[0]["text_preview"] == "Review text"


def test_pinned_uuid_excluded():
    state = {
        "reviewFooter": {
            "usefulness": {
                "useful": {
                    "vote": {
                        "data": {"reviewUuid": ID1}
                    }
                }
            }
        }
    }

    encoded = escape(json.dumps(state), quote=True)

    html = (
        wrap(card(ID1, 42), card(ID2, 42))
        + '<div id="state-pinnedReview-1-default-1" '
        + f'data-state="{encoded}"></div>'
    )

    rows, _, info = parse_ozon(html, 42)

    assert len(rows) == 1
    assert rows[0]["review_id"] == ID2
    assert info["pinned_excluded"] == 1


def test_challenge_document():
    with pytest.raises(ContractError):
        parse_ozon(
            "<html><title>Antibot Challenge</title></html>",
            42,
        )


def test_product_url_validation():
    assert product_sku(
        "https://www.ozon.ru/product/demo-42/"
    ) == 42

    assert product_sku(
        "https://example.com/product/demo-42/"
    ) is None


def test_saved_source_strips_query():
    url, sku = source_url(
        "<!-- saved from url=(0066)"
        "https://www.ozon.ru/product/demo-42/?sh=test -->"
    )

    assert sku == 42
    assert url == "https://www.ozon.ru/product/demo-42/"
'''


def read(rel):
    path = ROOT / rel

    if not path.is_file():
        raise SystemExit("Required file missing: " + rel)

    return path.read_text(encoding="utf-8-sig")


def schedule(rel, updated, new=False):
    path = ROOT / rel

    if path.exists():
        original = read(rel)

        if original == updated or MARK in original:
            print("UNCHANGED", rel)
            return

        if new:
            raise SystemExit("Existing file conflict: " + rel)
    else:
        original = None

    if rel.endswith(".py"):
        ast.parse(updated, filename=rel)

    changes[rel] = (original, updated)


def update(rel, edit):
    original = read(rel)

    if MARK in original:
        print("UNCHANGED", rel)
        return

    updated = edit(original)

    schedule(
        rel,
        updated.rstrip() + "\n\n" + MARK + "\n",
    )


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise SystemExit(
            "Patch conflict: " + old[:160]
        )

    return source.replace(old, new, 1)


def find_function(source, name):
    matches = [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == name
    ]

    if len(matches) != 1:
        raise SystemExit("Function conflict: " + name)

    return matches[0]


def indent_block(code, count):
    return textwrap.indent(
        textwrap.dedent(code).strip() + "\n",
        " " * count,
    )


def repair_encoding(source):
    repaired = []
    count = 0

    for line in source.splitlines(keepends=True):
        if not line.isascii():
            try:
                fixed = line.encode("cp1251").decode("utf-8")
            except UnicodeError:
                fixed = line

            if fixed != line:
                line = fixed
                count += 1

        # Known stage 10.7 progress message.
        if (
            'f"DOM:' in line
            and "{len(rows)}/{limit}" in line
        ):
            indent = line[:len(line) - len(line.lstrip())]

            line = (
                indent
                + 'f"DOM: {len(rows)}/{limit} reviews collected"\n'
            )

        repaired.append(line)

    print("ENCODING LINES REPAIRED", count)

    return "".join(repaired)


def patch_dom_pool(source):
    source = repair_encoding(source)
    node = find_function(source, "parse_ozon")

    replacement = '''
def parse_ozon(html, sku):
    from reviewlens.marketplaces.live.ozon_html import (
        parse_ozon as parse_saved_ozon,
    )

    return parse_saved_ozon(html, sku)
'''

    lines = source.splitlines(keepends=True)

    lines[node.lineno - 1:node.end_lineno] = [
        replacement.lstrip() + "\n"
    ]

    return "".join(lines)


def patch_service(source):
    node = find_function(source, "analyze_request")

    targets = [
        item for item in node.body
        if isinstance(item, ast.If)
        and ast.unparse(item.test) == "request.live"
    ]

    if len(targets) != 1:
        raise SystemExit("Desktop service routing conflict")

    target = targets[0]

    code = '''
if request.value.startswith("html:"):
    from reviewlens.marketplaces.live.ozon_html import analyze_import

    return await analyze_import(
        root,
        request,
        settings,
        progress,
    )
'''

    lines = source.splitlines(keepends=True)
    lines.insert(
        target.lineno - 1,
        indent_block(code, target.col_offset),
    )

    return "".join(lines)


def patch_gui(source):
    source = replace_once(
        source,
        "        actions.addWidget(self.start_button)\n",
        "        actions.addWidget(self.start_button)\n"
        "        self.import_html_button = QPushButton("
        '"\\u0418\\u043c\\u043f\\u043e\\u0440\\u0442 HTML Ozon")\n'
        "        actions.addWidget(self.import_html_button)\n"
        "        self.import_html_button.clicked.connect("
        "self.import_ozon_html)\n",
    )

    node = find_function(source, "launch")

    method = '''
def import_ozon_html(self) -> None:
    from PySide6.QtWidgets import QFileDialog

    from reviewlens.marketplaces.live.ozon_html import file_reference

    filename, _ = QFileDialog.getOpenFileName(
        self,
        "Import saved Ozon page",
        str(self.root),
        "HTML (*.html *.htm)",
    )

    if not filename:
        return

    try:
        reference = file_reference(Path(filename), self.root)

        request = AnalysisRequest(
            Marketplace.OZON,
            reference,
            False,
            1,
            self.reviews.value(),
            live=True,
        )

        task = self.queue.submit(
            request,
            load_settings(self.root),
        )

    except (LiveError, ConfigurationError, ValueError):
        self.status.setText(
            "Cannot import HTML. Check file and queue capacity."
        )
        return

    self.selected_id = task.run.id
    self.refresh_queue()
    self.start_next()
'''

    lines = source.splitlines(keepends=True)

    lines.insert(
        node.end_lineno,
        "\n" + indent_block(method, node.col_offset),
    )

    return "".join(lines)


def patch_transport(source):
    # Remove the temporary 30-second diagnostic delay
    # only if the previous suggested block is present.
    tree = ast.parse(source)

    temporary = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.If)
        and ast.unparse(node.test)
        == "nav.status == 403 and self.market == Marketplace.OZON"
        and "diagnostic window (30 seconds)"
        in (ast.get_source_segment(source, node) or "")
    ]

    if len(temporary) == 1:
        node = temporary[0]
        lines = source.splitlines(keepends=True)
        del lines[node.lineno - 1:node.end_lineno]
        source = "".join(lines)

    browser = find_function(source, "browser")

    targets = [
        node
        for node in ast.walk(browser)
        if isinstance(node, ast.Expr)
        and ast.unparse(node.value) == "classify(nav.status)"
    ]

    if len(targets) != 1:
        raise SystemExit("Browser status handler conflict")

    target = targets[0]

    code = '''
if nav.status == 403 and self.market == Marketplace.OZON:
    from playwright.async_api import Error as PlaywrightError

    challenge = False

    try:
        title = await asyncio.wait_for(
            page.title(),
            timeout=2,
        )
        challenge = "antibot challenge" in title.casefold()
    except (PlaywrightError, TimeoutError):
        pass

    self.trace(
        "ozon_document_denied",
        status=403,
        antibot_challenge=challenge,
    )

    if challenge:
        raise AccessDenied(
            "Ozon Antibot Challenge (HTTP 403). "
            "Collection stopped. Use saved HTML import."
        )

    raise AccessDenied(
        "Ozon HTTP 403. Collection stopped. "
        "Use saved HTML import."
    )
'''

    lines = source.splitlines(keepends=True)

    lines.insert(
        target.lineno - 1,
        indent_block(code, target.col_offset),
    )

    return "".join(lines)


required = (
    BASE + "dom_pool.py",
    BASE + "transport.py",
    "src/reviewlens/ui/service.py",
    "src/reviewlens/ui/app.py",
    "src/reviewlens/scoring/statistical.py",
)

for rel in required:
    read(rel)

if "# ReviewLens stage 10.7" not in read(BASE + "dom_pool.py"):
    raise SystemExit("Install stage 10.7 first.")

schedule(
    BASE + "ozon_html.py",
    MODULE.strip() + "\n\n" + MARK + "\n",
    new=True,
)

schedule(
    "tests/unit/test_ozon_html.py",
    TESTS.strip() + "\n\n" + MARK + "\n",
    new=True,
)

update(BASE + "dom_pool.py", patch_dom_pool)
update(BASE + "transport.py", patch_transport)
update("src/reviewlens/ui/service.py", patch_service)
update("src/reviewlens/ui/app.py", patch_gui)

for ignored in (
    "var/diagnostics/dom-pools/example.json",
    "var/backups/stage10_8-example/file.py",
):
    check = subprocess.run(
        ["git", "check-ignore", "-q", "--", ignored],
        cwd=ROOT,
        check=False,
    )

    if check.returncode != 0:
        raise SystemExit("Path must be ignored by Git: " + ignored)

for rel, (original, _) in changes.items():
    print(
        "WILL CREATE" if original is None else "WILL UPDATE",
        rel,
    )

if PREVIEW:
    print(f"PREVIEW OK ({len(changes)} files)")
    sys.exit(0)

if not changes:
    print("STAGE 10.8 ALREADY INSTALLED")
    sys.exit(0)

backup = ROOT / "var/backups" / ("stage10_8-" + uuid4().hex)
backup.mkdir(parents=True, exist_ok=True)

for rel, (original, _) in changes.items():
    if original is not None:
        destination = backup / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, destination)

print("BACKUP", backup)

written = []

try:
    for rel, (original, updated) in changes.items():
        path = ROOT / rel

        if original is None and path.exists():
            raise SystemExit("File appeared during install: " + rel)

        if original is not None and read(rel) != original:
            raise SystemExit("File changed during install: " + rel)

        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".stage108.tmp")

        try:
            temporary.write_text(
                updated,
                encoding="utf-8",
                newline="\n",
            )
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

        written.append(rel)
        print("WRITTEN", rel)

except BaseException:
    for rel in reversed(written):
        old = backup / rel
        path = ROOT / rel

        if old.exists():
            shutil.copy2(old, path)
        else:
            path.unlink(missing_ok=True)

    raise

print(f"STAGE 10.8 FILES READY ({len(written)} written)")
'@

$temp = Join-Path `
([System.IO.Path]::GetTempPath()) `
("reviewlens-stage108-" + [guid]::NewGuid().ToString("N") + ".py")

try {
    [System.IO.File]::WriteAllText(
        $temp,
        $installer,
        [System.Text.UTF8Encoding]::new($false)
    )

    & $python $temp $Root $previewFlag

    if ($LASTEXITCODE -ne 0) {
        throw 'Installer stopped; check output.'
    }
}
finally {
    if (Test-Path -LiteralPath $temp) {
        Remove-Item -LiteralPath $temp -Force
    }
}

if ($Preview -or $SkipChecks) {
    return
}

Push-Location -LiteralPath $Root

try {
    & $python -m ruff check `
        '--select=I001,F401,FURB167,RUF100' `
        --fix `
        src/reviewlens/marketplaces/live/dom_pool.py `
        src/reviewlens/marketplaces/live/ozon_html.py `
        src/reviewlens/marketplaces/live/transport.py `
        src/reviewlens/ui/service.py `
        src/reviewlens/ui/app.py `
        tests/unit/test_ozon_html.py

    if ($LASTEXITCODE -ne 0) {
        throw 'Targeted Ruff fixes failed; files preserved.'
    }

    & $python -m ruff check src tests migrations

    if ($LASTEXITCODE -ne 0) {
        throw 'Ruff check failed; files preserved.'
    }

    & $python -m pytest tests/unit -q

    if ($LASTEXITCODE -ne 0) {
        throw 'Unit tests failed; files preserved.'
    }

    & $python -m reviewlens.ui.app --smoke

    if ($LASTEXITCODE -ne 0) {
        throw 'GUI smoke test failed; files preserved.'
    }

    Write-Host 'STAGE 10.8 LOCAL CHECKS OK' -ForegroundColor Green
}
finally {
    Pop-Location
}
