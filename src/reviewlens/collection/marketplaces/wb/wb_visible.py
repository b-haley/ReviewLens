"""Read already rendered WB review cards, without assigning unknown IDs or SKUs."""

import argparse
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from bs4 import BeautifulSoup

from reviewlens.collection.marketplaces.wb.observations import visible_photo

ITEM = '[data-testid="feedbacks-list-item"]'
MAX_HTML_BYTES = 16_000_000
MAX_ROWS = 1000


def wb_page_sku(url: str) -> int | None:
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in {"www.wildberries.ru", "wildberries.ru"}:
        return None
    match = re.fullmatch(r"/catalog/([0-9]+)/feedbacks/?", parts.path)
    return int(match.group(1)) if match else None


def _text(node, selector: str) -> str | None:
    element = node.select_one(selector)
    return element.get_text(" ", strip=True) or None if element else None


def parse_visible_html(html: str, *, page_sku: int | None = None) -> dict:
    """Observations only: no stable review ID, exact timestamp, or SKU inferred."""
    if len(html.encode("utf-8")) > MAX_HTML_BYTES:
        raise ValueError("HTML snapshot exceeds configured size bound")
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select(ITEM, limit=MAX_ROWS + 1)
    rows = []
    for node in cards[:MAX_ROWS]:
        ratings = {
            int(cls[4:])
            for star in node.select(".stars-line")
            for cls in star.get("class", [])
            if re.fullmatch(r"star[1-5]", cls)
        }
        body_parts = []
        for body in node.select('[itemprop="reviewBody"]'):
            # Keep only reviewBody; never seller replies or UI expansion labels.
            for extra in body.select('[data-feedback-text-trailing], button, [class*="updated--"]'):
                extra.decompose()
            value = body.get_text(" ", strip=True)
            if value:
                body_parts.append(value)
        params = []
        for param in node.select('[class*="paramsItem--"]'):
            value = param.get_text(" ", strip=True)
            if value and value != "·" and not param.select_one('[class*="colorText--"]'):
                params.append(value)
        tags = []
        for group in node.select('[class*="content--"] [class*="container--"]'):
            title = _text(group, '[class*="title--"]')
            if title in {"Плюсы товара", "Минусы товара"}:
                tags.append({"label": title, "values": [li.get_text(" ", strip=True) for li in group.select("li")]})
        rows.append({
            "position": len(rows) + 1,
            "review_id": None,
            "review_sku": None,
            "rating": next(iter(ratings)) if len(ratings) == 1 else None,
            "has_photo": visible_photo(node),
            "date_display": _text(node, '[class*="itemDateWrapper--"]'),
            "color_display": _text(node, '[class*="colorText--"]'),
            "variant_params_display": params,
            "text": "\n".join(body_parts) or None,
            "tags": tags,
            "seller_reply_present": bool(node.select_one('[class*="sellerReplyText--"]')),
        })
    counts = Counter(row["rating"] for row in rows)
    return {
        "schema_version": 1,
        "marketplace": "wb",
        "source": "visible_dom_observation",
        "page_sku": page_sku,
        "observed_at": datetime.now(UTC).isoformat(),
        "coverage_confirmed": False,
        "attribution_confirmed": False,
        "eligible_for_sku_score": False,
        "truncated": len(cards) > MAX_ROWS,
        "count": len(rows),
        "text_count": sum(bool(row["text"]) for row in rows),
        "rating_counts": {str(r): counts[r] for r in range(1, 6)},
        "unrated_count": counts[None],
        "reviews": rows,
    }


def save_snapshot(root: Path, snapshot: dict) -> Path:
    folder = root / "var" / "diagnostics" / "wb-visible"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"wb-{snapshot['page_sku'] or 'unknown'}-{uuid4().hex}.json"
    with path.open("x", encoding="utf-8") as handle:
        json.dump(snapshot, handle, ensure_ascii=False, indent=2)
    return path


async def capture_visible_page(page, sku: int) -> dict | None:
    if page.is_closed() or wb_page_sku(page.url) != sku:
        return None
    # No navigation, scrolling, clicks, network replay or challenge access.
    html = await page.locator(ITEM + ":visible").evaluate_all(
        "els => els.slice(0, 1001).map(el => el.outerHTML).join('')"
    )
    snapshot = parse_visible_html(html, page_sku=sku)
    if page.is_closed() or wb_page_sku(page.url) != sku:
        return None
    return snapshot if snapshot["count"] else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("html", type=Path)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    if args.html.stat().st_size > MAX_HTML_BYTES:
        parser.error("HTML exceeds size bound")
    html = args.html.read_text(encoding="utf-8-sig")
    # The browser's saved-from comment can identify the page, not individual reviews.
    saved = re.search(r"<!--\s*saved from url=\(\d+\)([^\s]+)", html[:2048])
    sku = wb_page_sku(saved.group(1)) if saved else None
    snapshot = parse_visible_html(html, page_sku=sku)
    if not snapshot["count"]:
        parser.error("No WB review cards found")
    path = save_snapshot(args.root.resolve(), snapshot)
    print(json.dumps({k: v for k, v in snapshot.items() if k != "reviews"}, ensure_ascii=False))
    print(f"DOM snapshot: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
