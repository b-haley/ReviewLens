"""Expand the reviewed RuReviews training partition with text-only weak labels."""

import argparse
import csv
import hashlib
import json
import random
import re
import shutil
import tempfile
from collections import Counter, defaultdict
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path

from ml.datasets.rureviews_rules import annotate
from ml.datasets.splitter import (
    connected_groups,
    distribution,
    json_line,
    normalized_text,
    records_hash,
)
from ml.datasets.validator import SCHEMA_VERSION, validate_record, validated_lines

REVISION = "2f6e61d30dc6c58ba47dce72e5803e1f0a3f38a7"
SOURCE_HASH = "db226708d966a1506560136ef85b33ea326eaf6119465d4b1edb5bf9395330fd"
PARTITIONS = ("train", "validation", "internal_test")
LETTERS = re.compile(r"[а-яё]+", re.IGNORECASE)
ALLOWED_TEXT = re.compile(r"[а-яёА-ЯЁ ,.!?…—–:;()-]{20,260}")
CONTACT = re.compile(
    r"\b(?:адрес\w*|улиц\w*|переул\w*|проспект\w*|телефон\w*|позвон\w*|звон\w*|"
    r"контакт\w*|паспорт\w*|аккаунт\w*|профил\w*|инстаграм\w*|телеграм\w*|"
    r"меня зовут|фамили\w*|город\w*|квартир\w*|индекс\w*|почт\w+ ящик)\b",
    re.IGNORECASE,
)
PROPER = {"Name", "Surn", "Patr", "Geox"}
DOMAIN_WORD = re.compile(r"(?:[бм]ольшемер\w*|маломер\w*|великоват\w*|оверсайз|трек\w*|леггинс\w*)")


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def privacy_filter():
    from pymorphy3 import MorphAnalyzer

    morph = MorphAnalyzer(lang="ru")

    @lru_cache(maxsize=60_000)
    def common_word(word):
        if DOMAIN_WORD.fullmatch(word):
            return True
        analyses = morph.parse(word)
        known = [option for option in analyses if option.is_known]
        return bool(known) and not any(option.tag.grammemes & PROPER for option in known)

    def accepted(text):
        return (ALLOWED_TEXT.fullmatch(text) and not CONTACT.search(text)
                and all(common_word(word) for word in LETTERS.findall(text.casefold())))

    return accepted


def read_reviewed(directory):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if (manifest["algorithm"] != "reviewlens-group-split-v1"
            or manifest["scope"] != "rureviews_pilot_unknown_products"):
        raise ValueError("expected the reviewed RuReviews pilot split")
    partitions = {}
    seen = set()
    for name in PARTITIONS:
        rows = []
        for line, row, errors in validated_lines(directory / f"{name}.jsonl"):
            if errors or row["id"] in seen or row["source"] != "rureviews" or not row["metadata"]["human_verified"]:
                raise ValueError(f"{name} line {line}: invalid or overlapping reviewed record")
            seen.add(row["id"])
            rows.append(row)
        entry = manifest["splits"][name]
        if len(rows) != entry["records"] or records_hash(rows) != entry["sha256"]:
            raise ValueError(f"reviewed {name} checksum mismatch")
        partitions[name] = rows
    return manifest, partitions


def candidates(source, reviewed, seed, max_pool):
    accepted = privacy_filter()
    existing = {normalized_text(row["text"]) for row in reviewed}
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        candidates_by_index = [(index, row["review"].strip()) for index, row in enumerate(reader, 1)]
    random.Random(seed).shuffle(candidates_by_index)
    pool = []
    rejected = Counter()
    for index, content in candidates_by_index:
        # Keep punctuation and original text for auditable offsets. No rating column is used.
        if not ALLOWED_TEXT.fullmatch(content) or CONTACT.search(content):
            rejected["format_or_contact"] += 1
            continue
        labels, evidence = annotate(content)
        if not any(value is not None and value != "not_mentioned" for value in labels.values()):
            rejected["no_concrete_cue"] += 1
            continue
        if not accepted(content):
            rejected["dictionary_filter"] += 1
            continue
        key = normalized_text(content)
        if key in existing:
            rejected["exact_duplicate"] += 1
            continue
        existing.add(key)
        record = {
            "id": f"ru-exp-{index:05d}", "source": "rureviews", "text": content, "product_id": None,
            "category": "womens_clothing_accessories", "labels": labels, "evidence": evidence,
            "metadata": {"schema_version": SCHEMA_VERSION, "annotation_method": "weak_rules",
                         "human_verified": False},
        }
        if validate_record(record):
            raise ValueError("generated record violates taxonomy v1")
        pool.append(record)
        if len(pool) == max_pool:
            break
    return pool, rejected


def select(pool, reviewed, limit):
    independent = []
    for group in connected_groups(reviewed + pool, []):
        if not any(row["metadata"]["human_verified"] for row in group):
            independent.append(group[0])
    order = {row["id"]: index for index, row in enumerate(pool)}
    independent.sort(key=lambda row: order[row["id"]])
    buckets = defaultdict(list)
    for row in independent:
        for head, label in row["labels"].items():
            if label is not None and label != "not_mentioned":
                buckets[head, label].append(row)

    chosen = {}
    support = Counter()
    quota = max(1, limit // 24)

    def add(row):
        chosen[row["id"]] = row
        support.update((head, value) for head, value in row["labels"].items() if value is not None)

    # Fill minority classes first, with a bounded target per class.
    for key, rows in sorted(buckets.items(), key=lambda item: len(item[1])):
        for row in rows:
            if len(chosen) == limit or support[key] >= quota:
                break
            if row["id"] not in chosen:
                add(row)
    for row in independent:
        if len(chosen) == limit:
            break
        if row["id"] not in chosen:
            add(row)
    if len(chosen) != limit:
        raise ValueError(f"only {len(chosen)} eligible independent records for {limit} requested")
    return list(chosen.values()), len(independent)


def build(source, pilot, license_path, output, size, seed):
    if output.exists():
        raise ValueError("choose a fresh output directory")
    if sha(source) != SOURCE_HASH:
        raise ValueError("RuReviews source hash mismatch")
    original, partitions = read_reviewed(pilot)
    reviewed = [row for rows in partitions.values() for row in rows]
    pool, rejected = candidates(source, reviewed, seed, max_pool=size * 4)
    weak, independent_count = select(pool, reviewed, size)

    manifest = {**original, "scope": "rureviews_expanded_unknown_products"}
    manifest["expansion"] = {
        "source_revision": REVISION, "source_sha256": SOURCE_HASH, "license": "Apache-2.0",
        "annotation_method": "weak_rules", "original_rating_labels_used": False,
        "rules_sha256": sha(Path(__file__).with_name("rureviews_rules.py")),
        "builder_sha256": sha(Path(__file__)),
        "pilot_split_sha256": original["split_sha256"], "seed": seed,
        "candidate_pool": len(pool), "independent_candidates": independent_count,
        "discarded_before_grouping": rejected, "selected_weak_train": len(weak),
        "privacy_dictionary": {name: version(name) for name in ("pymorphy3", "pymorphy3-dicts-ru", "dawg2-python")},
        "weak_distribution": distribution(weak),
    }
    partitions["train"].extend(weak)
    partitions["train"].sort(key=lambda row: row["id"])
    all_rows = sorted((row for rows in partitions.values() for row in rows), key=lambda row: row["id"])
    manifest["corpus_sha256"] = records_hash(all_rows)
    manifest["split_sha256"] = hashlib.sha256(
        json_line({row["id"]: name for name, rows in partitions.items() for row in rows})
    ).hexdigest()
    train_entry = manifest["splits"]["train"]
    train_entry.update(records=len(partitions["train"]), groups=train_entry["groups"] + len(weak),
                       sha256=records_hash(partitions["train"]), distribution=distribution(partitions["train"]))

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "split"
        stage.mkdir()
        for name, rows in partitions.items():
            (stage / f"{name}.jsonl").write_bytes(b"".join(json_line(row) for row in rows))
        shutil.copyfile(license_path, stage / "LICENSE")
        (stage / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        stage.rename(output)
    print(f"Added {len(weak)} weak records from {independent_count} independent candidates")
    print("Split SHA-256:", manifest["split_sha256"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("pilot", type=Path)
    parser.add_argument("license", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--size", type=int, default=3600)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)
    if args.size < 1:
        parser.error("size must be positive")
    try:
        build(args.source, args.pilot, args.license, args.output, args.size, args.seed)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
