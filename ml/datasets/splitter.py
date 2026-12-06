"""Build reproducible, product- and duplicate-grouped ABSA splits."""

import argparse
import hashlib
import json
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from ml.datasets.validator import LABEL_VALUES, SCHEMA_VERSION, validated_lines

TARGET_PERCENT = {"train": 80, "validation": 10, "internal_test": 10}
NEAR_PERCENT = 85
SHINGLE_WIDTH = 3


def json_line(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def read_records(path, role, *, rureviews_pilot=False):
    records = []
    for line, record, errors in validated_lines(path):
        if errors:
            raise ValueError(f"{role} line {line}: {', '.join(errors)}")
        meta = record["metadata"]
        synthetic = record["source"] == "synthetic" or meta["annotation_method"] == "synthetic_llm"
        pilot = rureviews_pilot and record["source"] == "rureviews" and meta["human_verified"]
        if not record.get("product_id") and not (synthetic and meta.get("template_id")) and not pilot:
            raise ValueError(f"{role} line {line}: missing product_id or synthetic template_id")
        records.append(record)
    if not records:
        raise ValueError(f"{role} has no records")
    return sorted(records, key=lambda row: row["id"])


def normalized_text(text):
    folded = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    words = "".join(" " if unicodedata.category(char).startswith("P") else char for char in folded)
    return " ".join(words.split()) or folded.strip()


def connected_groups(corpus, gold):
    records = corpus + gold
    boundary = len(corpus)
    parents = list(range(len(records)))
    sizes = [1] * len(records)

    def root(index):
        while index != parents[index]:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def link(left, right, reason):
        if (left < boundary) != (right < boundary):
            raise ValueError(f"external gold overlap: {reason}")
        a, b = root(left), root(right)
        if a == b:
            return
        if sizes[a] < sizes[b]:
            a, b = b, a
        parents[b] = a
        sizes[a] += sizes[b]

    first = {}
    prefixes = defaultdict(list)
    shingles = {}
    for index, row in enumerate(records):
        meta = row["metadata"]
        for field, key in (("id", row["id"]), ("product_id", row.get("product_id")),
                           ("template_id", meta.get("template_id")),
                           ("duplicate_group_id", meta.get("duplicate_group_id"))):
            if key:
                link(index, first.setdefault((field, key), index), field)

        text = normalized_text(row["text"])
        if not text:
            continue
        previous = first.setdefault(("text", text), index)
        if previous != index:
            link(index, previous, "normalized text")
            continue

        grams = {text[pos:pos + SHINGLE_WIDTH] for pos in range(len(text) - SHINGLE_WIDTH + 1)}
        if not grams:
            continue
        # A Jaccard match must share an element in the two ordered prefixes.
        required = (len(grams) * NEAR_PERCENT + 99) // 100
        prefix = sorted(grams)[:len(grams) - required + 1]
        candidates = {other for gram in prefix for other in prefixes.get(gram, ())}
        for other in candidates:
            old = shingles[other]
            if 100 * min(len(old), len(grams)) < NEAR_PERCENT * max(len(old), len(grams)):
                continue
            hits = len(old & grams)
            if 100 * hits >= NEAR_PERCENT * (len(old) + len(grams) - hits):
                link(index, other, "near-duplicate text")
        shingles[index] = grams
        for gram in prefix:
            prefixes[gram].append(index)

    groups = defaultdict(list)
    for index, row in enumerate(corpus):
        groups[root(index)].append(row)
    return list(groups.values())


def assign(groups, seed):
    if len(groups) < len(TARGET_PERCENT):
        raise ValueError("need at least three independent groups for three nonempty splits")

    def priority(group):
        # Members arrived in stable record-ID order.
        return -len(group), hashlib.sha256(json_line([seed, group[0]["id"]])).digest()

    total = sum(map(len, groups))
    splits = {name: [] for name in TARGET_PERCENT}
    group_counts = Counter()
    for remaining, group in zip(range(len(groups), 0, -1), sorted(groups, key=priority), strict=True):
        empty = [name for name in splits if not splits[name]]
        choices = empty if len(empty) == remaining else splits
        name = max(choices, key=lambda key: total * TARGET_PERCENT[key] - 100 * len(splits[key]))
        splits[name].extend(group)
        group_counts[name] += 1
    for rows in splits.values():
        rows.sort(key=lambda row: row["id"])
    return splits, group_counts


def records_hash(records):
    digest = hashlib.sha256()
    for record in records:
        digest.update(json_line(record))
    return digest.hexdigest()


def distribution(rows):
    counts = {head: Counter() for head in LABEL_VALUES}
    for row in rows:
        for head, histogram in counts.items():
            value = row.get("labels", {}).get(head)
            label = {True: "true", False: "false", None: "missing"}.get(value, value)
            histogram[label] += 1
    return {"labels": counts, "sources": Counter(row["source"] for row in rows),
            "categories": Counter(row.get("category") or "(unknown)" for row in rows)}


def build(corpus_path, output, *, gold_path=None, seed=42, rureviews_pilot=False):
    if output.exists():
        raise ValueError("output already exists; choose a new directory")
    corpus = read_records(corpus_path, "corpus", rureviews_pilot=rureviews_pilot)
    if rureviews_pilot and (gold_path is not None or any(
        row["source"] != "rureviews" or not row["metadata"]["human_verified"] for row in corpus
    )):
        raise ValueError("pilot mode requires a reviewed RuReviews-only corpus without external gold")
    gold = read_records(gold_path, "external gold") if gold_path is not None else []
    groups = connected_groups(corpus, gold)
    splits, counts = assign(groups, seed)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "split"
        stage.mkdir()
        manifest = {
            "algorithm": "reviewlens-group-split-v1", "schema_version": SCHEMA_VERSION, "seed": seed,
            "target_percent": TARGET_PERCENT, "char_shingle_width": SHINGLE_WIDTH,
            "near_jaccard_percent": NEAR_PERCENT, "corpus_sha256": records_hash(corpus),
            "external_gold": {"checked": bool(gold), "records": len(gold),
                              "sha256": records_hash(gold) if gold else None},
            "splits": {},
        }
        if rureviews_pilot:
            manifest["scope"] = "rureviews_pilot_unknown_products"
        assignment = {}
        for name, rows in splits.items():
            with (stage / f"{name}.jsonl").open("wb") as stream:
                for row in rows:
                    stream.write(json_line(row))
                    assignment[row["id"]] = name
            manifest["splits"][name] = {
                "records": len(rows), "groups": counts[name], "sha256": records_hash(rows),
                "distribution": distribution(rows),
            }
        manifest["split_sha256"] = hashlib.sha256(json_line(assignment)).hexdigest()
        (stage / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8", newline="\n",
        )
        stage.rename(output)
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--gold", type=Path, help="external gold JSONL for overlap checking only")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--rureviews-pilot", action="store_true", help="group reviewed RuReviews by text")
    args = parser.parse_args(argv)
    try:
        manifest = build(
            args.corpus, args.output, gold_path=args.gold, seed=args.seed, rureviews_pilot=args.rureviews_pilot,
        )
    except OSError as exc:
        print(f"Split I/O error ({exc.errno}).", file=sys.stderr)
        return 2
    except UnicodeError:
        print("Invalid Unicode in input.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    for name, stats in manifest["splits"].items():
        print(f"{name}: {stats['records']} records, {stats['groups']} groups")
    print("Gold overlap check:", "passed" if args.gold else "not run")
    print("Split SHA-256:", manifest["split_sha256"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
