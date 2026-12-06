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
    burst_threshold: float, members=None,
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
    if members is not None:
        indices = {
            'exact_duplicate_ratio': exact,
            'near_duplicate_ratio': near - exact,
            'short_review_ratio': {i for i, t in text_rows.items() if len(t.split()) <= cfg.short_text_max_tokens},
            'five_star_ratio': {i for i, r in enumerate(revisions) if r.rating == 5},
            'photo_ratio': {i for i, r in enumerate(revisions) if r.has_photo is True},
            'repeat_author_ratio': {i for i, r in enumerate(revisions) if r.author_key and repeats[r.author_key] > 1},
        }
        for key, ids in indices.items():
            if result[key].value is not None:
                members[key] = tuple(revisions[i] for i in sorted(ids))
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
            if members is not None:
                members['burst_ratio'] = tuple(revisions[i] for i in sorted(burst))
                if result['duplicate_burst_ratio'].value is not None:
                    members['duplicate_burst_ratio'] = tuple(revisions[i] for i in sorted(burst & (exact | near)))
    return result
