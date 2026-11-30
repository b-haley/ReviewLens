# ReviewLens stage 4A: explainable statistical analysis of synthetic review samples.
# PowerShell 5.1 / 7. No network, database migrations, Docker start or Git operations.
[CmdletBinding()]
param(
    [string]$Root = (Get-Location).Path,
    [switch]$SkipChecks
)
$ErrorActionPreference = 'Stop'
$Root = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Root)
$utf8 = New-Object System.Text.UTF8Encoding($false)
$python = Join-Path $Root '.venv/Scripts/python.exe'
foreach ($required in @('src/reviewlens/config/loader.py', 'src/reviewlens/collectors/wb.py', 'src/reviewlens/normalization/wb_reviews.py', 'tests/fixtures/wb/synthetic.json', 'config/analysis.yaml', 'config/scoring.yaml', '.gitignore')) {
    if (-not (Test-Path -LiteralPath (Join-Path $Root $required) -PathType Leaf)) {
        throw "Required stage 1-3 file missing: $required"
    }
}
if (-not $SkipChecks -and -not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Local .venv missing.'
}
$files = [ordered]@{}
$files['src/reviewlens/grouping/model_groups.py'] = @'
from dataclasses import dataclass
from uuid import UUID

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import ReviewRevision
from reviewlens.domain.entities.variant import Variant


@dataclass(frozen=True, slots=True)
class ModelSample:
    key: tuple[str, str, str]
    variant_ids: tuple[UUID, ...]
    revisions: tuple[ReviewRevision, ...]


def partition_models(
    card: Card, variants: tuple[Variant, ...], revisions: tuple[ReviewRevision, ...],
) -> tuple[tuple[ModelSample, ...], int]:
    groups: dict[tuple[str, str, str], list[UUID]] = {}
    membership: dict[UUID, tuple[str, str, str]] = {}
    seen: set[UUID] = set()
    for variant in variants:
        if (variant.card_id != card.id or variant.marketplace != card.identity.marketplace
                or variant.id in seen):
            raise ValueError("Invalid variant membership")
        seen.add(variant.id)
        brand = (variant.brand or "").strip().casefold()
        model = (variant.model_name or "").strip().casefold()
        code = (variant.manufacturer_code or "").strip().casefold()
        if not brand or not model:
            continue
        key = (brand, model, code)
        membership[variant.id] = key
        groups.setdefault(key, []).append(variant.id)
    assigned: dict[tuple[str, str, str], list[ReviewRevision]] = {k: [] for k in groups}
    review_ids: set[UUID] = set()
    unknown = 0
    for revision in revisions:
        if revision.card_id_at_collection != card.id or revision.review_id in review_ids:
            raise ValueError("Cross-card or duplicate review revision")
        review_ids.add(revision.review_id)
        key = membership.get(revision.variant_id_at_collection) if revision.variant_id_at_collection else None
        if key is None:
            unknown += 1
        else:
            assigned[key].append(revision)
    return tuple(ModelSample(k, tuple(groups[k]), tuple(assigned[k])) for k in sorted(groups)), unknown
'@
$files['src/reviewlens/analysis/statistical.py'] = @'
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import shake_256
from zoneinfo import ZoneInfo

from reviewlens.config.schemas import AnalysisConfig, NearDuplicatesConfig
from reviewlens.domain.entities.review import ReviewRevision


@dataclass(frozen=True, slots=True)
class Feature:
    value: float | None
    numerator: int | None = None
    denominator: int | None = None


def ratio(numerator: int, denominator: int) -> Feature:
    return Feature(numerator / denominator if denominator else None, numerator, denominator)


def _simhash(shingles: frozenset[str], bits: int) -> int:
    votes = [0] * bits
    for shingle in shingles:
        digest = int.from_bytes(shake_256(shingle.encode()).digest((bits + 7) // 8), "little")
        for bit in range(bits):
            votes[bit] += 1 if digest & (1 << bit) else -1
    return sum(1 << bit for bit, vote in enumerate(votes) if vote >= 0)


def near_members(texts: dict[str, list[int]], cfg: NearDuplicatesConfig) -> set[int]:
    # Pigeonhole bands: any fingerprints within distance d share one of d+1 bands.
    # Confirm candidates with both Hamming distance and actual shingle Jaccard.
    bands = min(cfg.max_hamming_distance + 1, cfg.simhash_bits)
    buckets: dict[tuple[int, int], list[str]] = defaultdict(list)
    vectors: dict[str, tuple[int, frozenset[str]]] = {}
    neighbors: dict[str, set[str]] = defaultdict(set)
    for text in sorted(texts):
        n = cfg.character_ngram
        shingles = frozenset(text[i:i + n] for i in range(len(text) - n + 1))
        if not shingles:
            continue
        fingerprint = _simhash(shingles, cfg.simhash_bits)
        keys = []
        for band in range(bands):
            start = band * cfg.simhash_bits // bands
            end = (band + 1) * cfg.simhash_bits // bands
            keys.append((band, (fingerprint >> start) & ((1 << (end - start)) - 1)))
        candidates = set(vectors) if cfg.max_hamming_distance >= cfg.simhash_bits else {
            other for key in keys for other in buckets[key]
        }
        for other in candidates:
            old_hash, old_shingles = vectors[other]
            if (fingerprint ^ old_hash).bit_count() > cfg.max_hamming_distance:
                continue
            intersection = len(shingles & old_shingles)
            if intersection / (len(shingles) + len(old_shingles) - intersection) >= cfg.jaccard_threshold:
                neighbors[text].add(other)
                neighbors[other].add(text)
        vectors[text] = (fingerprint, shingles)
        for key in keys:
            buckets[key].append(text)
    # Count members with enough directly matching reviews; avoid transitive chains.
    return {i for text, matches in neighbors.items()
            if len(texts[text]) + sum(len(texts[m]) for m in matches) >= cfg.min_cluster_size
            for i in texts[text]}


def _median_with_zeros(counts: list[int], total_days: int) -> float:
    freq = Counter(counts)
    freq[0] += total_days - len(counts)
    return _weighted_median(freq)


def _weighted_median(freq: Counter[int | float]) -> float:
    size = sum(freq.values())
    positions = ((size - 1) // 2, size // 2)
    values = []
    offset = 0
    for value, count in sorted(freq.items()):
        for pos in positions:
            if offset <= pos < offset + count:
                values.append(value)
        offset += count
    return sum(values) / 2


def extract_features(
    revisions: tuple[ReviewRevision, ...], cfg: AnalysisConfig, *, exhausted: bool,
    burst_threshold: float,
) -> dict[str, Feature]:
    text_rows = {i: r.text_lexical.strip() for i, r in enumerate(revisions) if r.text_lexical}
    text_rows = {i: t for i, t in text_rows.items() if t}
    informative: dict[str, list[int]] = defaultdict(list)
    for i, text in text_rows.items():
        if len(text.split()) >= cfg.near_duplicates.min_informative_tokens:
            informative[text].append(i)
    eligible_text = sum(map(len, informative.values()))
    exact = {i for indexes in informative.values() if len(indexes) >= 2 for i in indexes}
    near = near_members(informative, cfg.near_duplicates)
    ratings = [r.rating for r in revisions if r.rating is not None]
    photos = [r.has_photo for r in revisions if r.has_photo is not None]
    authors = [r.author_key for r in revisions if r.author_key]
    repeats = Counter(authors)
    result = {
        "exact_duplicate_ratio": ratio(len(exact), eligible_text if eligible_text >= 2 else 0),
        "near_duplicate_ratio": ratio(len(near - exact), eligible_text if eligible_text >= 2 else 0),
        "short_review_ratio": ratio(sum(len(t.split()) <= cfg.short_text_max_tokens
                                        for t in text_rows.values()), len(text_rows)),
        "five_star_ratio": ratio(ratings.count(5), len(ratings)),
        "photo_ratio": ratio(photos.count(True), len(photos)),
        "repeat_author_ratio": ratio(sum(n for n in repeats.values() if n > 1), len(authors)),
        "burst_strength": Feature(None), "burst_ratio": Feature(None),
        "duplicate_burst_ratio": Feature(None),
    }
    # Temporal evidence: robust baseline with zero-review days, excluding edges.
    if exhausted and revisions and all(r.published_at is not None for r in revisions):
        tz = ZoneInfo(cfg.timezone)
        dates = {i: r.published_at.astimezone(tz).date() for i, r in enumerate(revisions)
                 if r.published_at is not None}
        first, last = min(dates.values()), max(dates.values())
        span = (last - first).days - 1
        eligible = {i for i, day in dates.items() if first < day < last}
        if span >= cfg.min_temporal_days and eligible:
            counts = Counter(dates[i] for i in eligible)
            baseline = _median_with_zeros(list(counts.values()), span)
            deviations: Counter[int | float] = Counter(abs(n - baseline) for n in counts.values())
            deviations[abs(baseline)] += span - len(counts)
            mad = _weighted_median(deviations)
            strengths = {d: max(0.0, (n - baseline) / (1.4826 * mad) if mad else n - baseline)
                         for d, n in counts.items()}
            threshold = burst_threshold if mad else max(burst_threshold, cfg.zero_mad_min_absolute_deviation)
            burst = {i for i in eligible if strengths[dates[i]] >= threshold}
            informative_inside = eligible & {i for ids in informative.values() for i in ids}
            peak = max(strengths.values())
            if not mad and peak < cfg.zero_mad_min_absolute_deviation:
                peak = 0.0
            result.update(burst_strength=Feature(peak),
                          burst_ratio=ratio(len(burst), len(eligible)),
                          duplicate_burst_ratio=ratio(len(burst & (exact | near)), len(informative_inside)
                                                      if len(informative_inside) >= 2 else 0))
    return result
'@
$files['src/reviewlens/scoring/statistical.py'] = @'
from dataclasses import dataclass

from reviewlens.analysis.statistical import Feature, extract_features
from reviewlens.config.schemas import Settings
from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.review import ReviewRevision
from reviewlens.domain.entities.variant import Variant
from reviewlens.grouping.model_groups import partition_models


@dataclass(frozen=True, slots=True)
class GroupScore:
    model: tuple[str, str, str]
    sample_size: int
    features: dict[str, Feature]
    families: dict[str, float]
    coverage: float
    confidence: float
    observed_weight: float
    score: float | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class CardScore:
    external_card_id: str
    groups: tuple[GroupScore, ...]
    unknown_reviews: int
    score: float | None


def analyze_card(
    card: Card, variants: tuple[Variant, ...], revisions: tuple[ReviewRevision, ...],
    settings: Settings, *, exhausted: bool, min_reviews: int,
) -> CardScore:
    if min_reviews < 1:
        raise ValueError("min_reviews must be positive")
    if len(revisions) > settings.collection.limits.max_reviews:
        raise ValueError("Review limit exceeded")
    groups, unknown = partition_models(card, variants, revisions)
    cfg = settings.scoring
    results = []
    attribution = (len(revisions) - unknown) / len(revisions) if revisions else 0.0
    for group in groups:
        features = extract_features(group.revisions, settings.analysis, exhausted=exhausted,
                                    burst_threshold=cfg.thresholds["burst_strength"].low)
        scaled = {}
        for key, feature in features.items():
            if feature.value is not None and key in cfg.thresholds:
                threshold = cfg.thresholds[key]
                scaled[key] = max(0.0, min(1.0, (feature.value - threshold.low)
                                           / (threshold.high - threshold.low)))
        families = {}
        for name, keys in {
            "text_similarity": ("exact_duplicate_ratio", "near_duplicate_ratio"),
            "temporal": ("burst_strength", "burst_ratio"),
            "combined": ("duplicate_burst_ratio",),
            "text_form": ("short_review_ratio",), "rating": ("five_star_ratio",),
        }.items():
            available = [scaled[k] for k in keys if k in scaled]
            if available and cfg.weights[name] > 0:
                families[name] = max(available)
        # Author/media are descriptive until thresholds are explicitly configured.
        coverage = sum(cfg.weights[k] for k in families)
        size = len(group.revisions)
        # Weight actual field coverage, not just the presence of a single observation.
        denominators = {
            "text_similarity": features["exact_duplicate_ratio"].denominator,
            "text_form": features["short_review_ratio"].denominator,
            "rating": features["five_star_ratio"].denominator,
            "temporal": size,
            "combined": features["duplicate_burst_ratio"].denominator,
        }
        observed_weight = sum(cfg.weights[k] * (denominators[k] or 0) / size
                              for k in families) if size else 0.0
        confidence = min(1.0, size / cfg.target_sample_size) * observed_weight * attribution
        # Combined is derived, not independent; rating alone cannot establish risk.
        independent = len(set(families) - {"combined"})
        reason = None
        if size < min_reviews:
            reason = "insufficient_reviews"
        elif coverage <= 0 or coverage < cfg.min_feature_coverage:
            reason = "insufficient_feature_coverage"
        elif independent < cfg.min_independent_feature_groups:
            reason = "insufficient_independent_features"
        elif confidence < cfg.min_confidence:
            reason = "insufficient_confidence"
        score = None if reason else 100 * sum(cfg.weights[k] * v for k, v in families.items()) / coverage
        results.append(GroupScore(group.key, size, features, families, coverage, confidence, observed_weight, score, reason))
    valid = [g.score for g in results if g.score is not None]
    return CardScore(card.identity.external_card_id, tuple(results), unknown, max(valid) if valid else None)
'@
$files['src/reviewlens/cli/analyze.py'] = @'
import argparse
import asyncio
import json
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfoNotFoundError

from reviewlens.collectors.wb import WbCollection, collect_wb
from reviewlens.config.hashing import build_analysis_config_hash
from reviewlens.config.loader import load_settings
from reviewlens.domain.exceptions import ConfigurationError
from reviewlens.marketplaces.wb.adapter import FixtureWbSource
from reviewlens.marketplaces.wb.schemas import WbReview
from reviewlens.normalization.wb_reviews import normalize_review
from reviewlens.scoring.statistical import analyze_card


def showcase(batch: WbCollection) -> WbCollection:
    # Entirely artificial fixture; demonstrates known repeated text and burst patterns.
    variant = batch.variants[0]
    nm_id = int(variant.external_product_id or "0")
    start = datetime(2026, 1, 1, 12, tzinfo=UTC)
    reviews = tuple(WbReview(id=f"stage4-showcase-{i}", nm_id=nm_id, rating=5,
                            text="Synthetic repeated review pattern for analysis testing only",
                            published_at=start + timedelta(days=10 if i >= 30 else i), photo_count=0)
                    for i in range(60))
    return replace(batch, reviews=reviews, exhausted=True)


async def run(args: argparse.Namespace) -> None:
    root = args.root.resolve()
    settings = load_settings(root)
    if not settings.wb.enabled or settings.wb.source.mode != "synthetic":
        raise ValueError("Only the enabled synthetic WB source is supported")
    source = FixtureWbSource.from_file(root / "tests/fixtures/wb/synthetic.json")
    limits = settings.collection.limits
    batches = await collect_wb(source, query=args.query, nm_id=None,
                               card_limit=limits.default_cards, review_limit=limits.default_reviews,
                               max_pages=settings.collection.pagination.max_pages_per_scope)
    if args.showcase:
        if not batches or not batches[0].variants:
            raise ValueError("Showcase requires a fixture card")
        batches = (showcase(batches[0]),)
    result = []
    for batch in batches:
        revisions = tuple(normalize_review(raw, batch.card, batch.variants,
                                           settings.app.normalization_version)[1] for raw in batch.reviews)
        result.append(asdict(analyze_card(batch.card, batch.variants, revisions, settings,
                                         exhausted=batch.exhausted, min_reviews=limits.default_min_reviews)))
    print(json.dumps({"source": "synthetic", "method": "statistical-v1",
                      "algorithm_version": settings.app.algorithm_version,
                      "analysis_config_hash": build_analysis_config_hash(settings),
                      "score_is_probability": False, "cards": result}, indent=2, allow_nan=False))


def main() -> int:
    parser = argparse.ArgumentParser(description="ReviewLens statistical analysis (synthetic only)")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--query", default="headphones")
    parser.add_argument("--showcase", action="store_true")
    args = parser.parse_args()
    try:
        asyncio.run(run(args))
    except (ConfigurationError, OSError, ValueError, ZoneInfoNotFoundError) as exc:
        print(f"ANALYSIS ERROR: {type(exc).__name__}; check configuration and fixtures")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'@
$files['tests/unit/test_statistical_analysis.py'] = @'
import asyncio
from dataclasses import replace
from pathlib import Path

import pytest

from reviewlens.analysis.statistical import extract_features, near_members
from reviewlens.cli.analyze import showcase
from reviewlens.collectors.wb import WbCollection, collect_wb
from reviewlens.config.loader import load_settings
from reviewlens.marketplaces.wb.adapter import FixtureWbSource
from reviewlens.normalization.wb_reviews import normalize_review
from reviewlens.scoring.statistical import CardScore, analyze_card


@pytest.fixture
def batch() -> WbCollection:
    source = FixtureWbSource.from_file(Path(__file__).resolve().parents[1] / "fixtures/wb/synthetic.json")
    return asyncio.run(collect_wb(source, query="headphones", nm_id=None,
                                  card_limit=1, review_limit=100, max_pages=10))[0]


def calculate(batch: WbCollection, root: Path) -> CardScore:
    settings = load_settings(root)
    revisions = tuple(normalize_review(r, batch.card, batch.variants,
                                       settings.app.normalization_version)[1] for r in batch.reviews)
    return analyze_card(batch.card, batch.variants, revisions, settings, exhausted=batch.exhausted,
                        min_reviews=settings.collection.limits.default_min_reviews)


def test_model_split_and_unknown(batch: WbCollection, config_root: Path) -> None:
    result = calculate(batch, config_root)
    assert [g.sample_size for g in result.groups] == [2, 1]
    assert result.unknown_reviews == 1
    assert result.score is None
    assert all(g.reason == "insufficient_reviews" for g in result.groups)


def test_showcase_score_and_evidence(batch: WbCollection, config_root: Path) -> None:
    result = calculate(showcase(batch), config_root)
    group = result.groups[0]
    assert group.sample_size == 60
    assert group.features["exact_duplicate_ratio"].value == 1
    assert group.features["burst_strength"].value == 30
    assert group.features["duplicate_burst_ratio"].numerator == 31
    assert group.features["repeat_author_ratio"].value is None
    assert result.score == pytest.approx(100 * 0.85 / 0.95)
    assert group.confidence == pytest.approx(0.6 * (0.75 + 0.2 * 58 / 60))


def test_partial_history_not_temporal(batch: WbCollection, config_root: Path) -> None:
    result = calculate(replace(showcase(batch), exhausted=False), config_root)
    group = result.groups[0]
    assert group.features["burst_strength"].value is None
    assert group.features["burst_ratio"].value is None
    assert group.features["duplicate_burst_ratio"].value is None
    assert group.score == pytest.approx(80.0)


def test_no_reviews(batch: WbCollection, config_root: Path) -> None:
    result = calculate(replace(batch, reviews=()), config_root)
    assert result.score is None
    assert result.unknown_reviews == 0
    assert all(g.confidence == 0 for g in result.groups)


def test_duplicate_revision_rejected(batch: WbCollection, config_root: Path) -> None:
    settings = load_settings(config_root)
    revision = normalize_review(batch.reviews[0], batch.card, batch.variants,
                                settings.app.normalization_version)[1]
    with pytest.raises(ValueError, match="duplicate review"):
        analyze_card(batch.card, batch.variants, (revision, revision), settings, exhausted=True, min_reviews=1)


def test_missing_fields_not_zero(batch: WbCollection, config_root: Path) -> None:
    settings = load_settings(config_root)
    revision = normalize_review(batch.reviews[0], batch.card, batch.variants,
                                settings.app.normalization_version)[1]
    revision = replace(revision, rating=None, text_lexical=None, published_at=None, has_photo=None)
    features = extract_features((revision,), settings.analysis, exhausted=True, burst_threshold=3.5)
    assert all(feature.value is None for feature in features.values())


def test_near_matches_are_verified(config_root: Path) -> None:
    config = load_settings(config_root).analysis.near_duplicates.model_copy(
        update={"max_hamming_distance": 64, "jaccard_threshold": 0.7},
    )
    texts = {"synthetic example repeated text for analysis": [0],
             "synthetic example repeated text for analysis today": [1],
             "completely unrelated string about oranges and pears": [2]}
    assert near_members(texts, config) == {0, 1}
'@

# Preflight all paths before writing. Preserve all nonempty modified files.
$conflicts = @()
foreach ($entry in $files.GetEnumerator()) {
    $path = Join-Path $Root $entry.Key
    if (Test-Path -LiteralPath $path) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            $conflicts += $entry.Key
            continue
        }
        $old = [System.IO.File]::ReadAllText($path)
        $oldNorm = ($old -replace '\r\n?', "`n") -replace '\n+\z', ''
        $newNorm = ($entry.Value -replace '\r\n?', "`n") -replace '\n+\z', ''
        if (-not [string]::IsNullOrWhiteSpace($old) -and $oldNorm -cne $newNorm) {
            $conflicts += $entry.Key
        }
    }
}
if ($conflicts.Count -gt 0) {
    throw ('Existing nonempty files differ; no files written: ' + ($conflicts -join ', '))
}
$written = 0
foreach ($entry in $files.GetEnumerator()) {
    $path = Join-Path $Root $entry.Key
    if (Test-Path -LiteralPath $path -PathType Leaf) {
        $old = [System.IO.File]::ReadAllText($path)
        if (-not [string]::IsNullOrWhiteSpace($old)) {
            Write-Host "UNCHANGED $($entry.Key)"
            continue
        }
    }
    $null = New-Item -ItemType Directory -Force -Path (Split-Path -Parent $path)
    [System.IO.File]::WriteAllText($path, (($entry.Value -replace '\r\n?', "`n") + "`n"), $utf8)
    $written++
    Write-Host "WRITTEN $($entry.Key)"
}
Write-Host "STAGE 4A FILES READY ($written written)"
if (-not $SkipChecks) {
    Push-Location -LiteralPath $Root
    try {
        & $python -m reviewlens doctor
        if ($LASTEXITCODE -ne 0) { throw 'Doctor failed.' }
        & $python -m pytest tests/unit -q
        if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed.' }
        & $python -m ruff check src tests migrations
        if ($LASTEXITCODE -ne 0) { throw 'Ruff check failed; files preserved.' }
        & $python -m reviewlens.cli.analyze --query headphones
        if ($LASTEXITCODE -ne 0) { throw 'Statistical fixture demo failed.' }
        & $python -m reviewlens.cli.analyze --showcase
        if ($LASTEXITCODE -ne 0) { throw 'Statistical showcase failed.' }
        Write-Host 'STAGE 4A LOCAL CHECKS OK' -ForegroundColor Green
    } finally { Pop-Location }
}
