"""Build a grouped WB corpus and add LLM-annotated and synthetic examples."""

import argparse
import csv
import hashlib
import json
import random
import re
import shutil
import tempfile
from collections import Counter
from functools import lru_cache
from pathlib import Path

from ml.datasets.expand_rureviews import sha
from ml.datasets.rureviews_rules import annotate
from ml.datasets.splitter import (
    assign,
    connected_groups,
    distribution,
    json_line,
    records_hash,
)
from ml.datasets.validator import (
    LABEL_VALUES,
    SCHEMA_VERSION,
    validate_record,
    validated_lines,
)

REVISION = "c207a9df3e78b0fbf22ece02dcafdd84481165b1"
SOURCE_SHA256 = "eca8620637127841f3f8cc108ffbee839e18d0584de79ed5eef74c8e020b9cf6"
ASPECTS = tuple(LABEL_VALUES)[2:]
PARTS = ("train", "validation", "internal_test")
TOKENS = re.compile(r"[а-яё]+", re.IGNORECASE)
CONTACT = re.compile(
    r"@|https?://|www\.|\d{4,}|(?:\d\D{0,3}){7,}|"
    r"\b(?:телефон\w*|адрес\w*|улиц\w*|домофон\w*|квартир\w*|почтовый индекс|"
    r"паспорт\w*|звон\w*|ватсап\w*|вотсап\w*|телеграм\w*|фамили\w*|меня зовут)\b",
    re.IGNORECASE,
)
PROPER = {"Name", "Surn", "Patr", "Geox"}
CHARACTERS = re.compile(r"[а-яёА-ЯЁ0-9 ,.!?«»…—–:;()/№+%'\-]+")
RARE = {
    "completeness": {
        "complete": r"(?:все|всё|оба|обе) (?:детали|части|насадки|винты|элементы|предметы|штуки)?\s*(?:на месте|в наличии)|"
                    r"комплектаци[яи] (?:полн\w*|как заявлено)|(?:весь креп[её]ж|все насадки) (?:положили|есть)",
        "incomplete": r"не хват(?:ило|ает) (?:\w+ ){0,2}(?:крепеж\w*|крепёж\w*|болт\w*|винт\w*|насад\w*|"
                      r"детал\w*|крышк\w*|част\w*)|(?:насадк\w*|винт\w*|креп[её]ж|пульт|крышк\w*) (?:не положили|отсутств\w*)",
        "wrong": r"комплект(?:ация)? (?:другая|перепутан\w*|не тот)|(?:вместо|заместо) .{3,24} "
                 r"(?:положили|прислали) (?:друг\w*|чуж\w*|не те|не ту)",
    },
    "packaging": {
        "positive": r"(?:без повреждений|цел\w*|без вмятин) (?:упаковк\w*|коробк\w*)|"
                    r"(?:коробк\w*|упаковк\w*) (?:без повреждений|без вмятин|не помят\w*|цел\w+)|"
                    r"упакова\w* (?:на совесть|аккуратно|над[её]жно)|(?:пломба|заводская пл[её]нка) (?:цел\w+|на месте)",
        "negative": r"(?:порван\w*|помят\w*|разорван\w*|вскрыт\w*|мокр\w*|рван\w*) (?:упаковк\w*|коробк\w*|пакет\w*)|"
                    r"(?:угл\w* коробк\w*|коробк\w*|упаковк\w*).{0,16}(?:смят\w*|размок\w*|в дырках|помят\w*)",
    },
}
RARE = {head: {label: re.compile(rf"\b(?:{pattern})\b", re.IGNORECASE) for label, pattern in cues.items()}
        for head, cues in RARE.items()}


def label_text(text):
    labels, evidence = annotate(text)
    for head, cues in RARE.items():
        matches = [(label, match) for label, pattern in cues.items() if (match := pattern.search(text))]
        if not matches:
            continue
        old = labels.get(head)
        signs = {label for label, _ in matches}
        if old not in (None, "not_mentioned", "neutral"):
            signs.add(old)
        labels[head] = next(iter(signs)) if len(signs) == 1 else "mixed"
        evidence.setdefault(head, []).extend(
            {"text": match[0], "start": match.start(), "end": match.end()} for _, match in matches
        )
        negative = next((match for label, match in matches if label in {"negative", "incomplete", "wrong"}), None)
        if negative:
            labels["contains_negative"] = True
            evidence["contains_negative"] = [
                {"text": negative[0], "start": negative.start(), "end": negative.end()},
            ]
            if labels.get("sentiment") in ("positive", "neutral"):
                labels["sentiment"] = "mixed"
    return labels, evidence


def privacy_filter():
    from pymorphy3 import MorphAnalyzer

    analyzer = MorphAnalyzer(lang="ru")

    @lru_cache(maxsize=60_000)
    def identifiable(word):
        known = [option for option in analyzer.parse(word) if option.is_known]
        return any(option.tag.grammemes & PROPER for option in known)

    def accepted(text):
        return bool(CHARACTERS.fullmatch(text)) and not CONTACT.search(text) and not any(
            identifiable(word) for word in TOKENS.findall(text.casefold())
        )

    return accepted


def read_source(csv_path, seed):
    if sha(csv_path) != SOURCE_SHA256:
        raise ValueError("unexpected WB corpus hash")
    accepted = privacy_filter()
    rows = []
    with csv_path.open(encoding="utf-8-sig", newline="") as stream:
        raw = list(csv.DictReader(stream))
    random.Random(seed).shuffle(raw)
    for item in raw:
        chunks = [" ".join(item[field].split()).strip(" .") for field in ("text", "pros", "cons")]
        text = ". ".join(part for part in chunks if part)
        if not 30 <= len(text) <= 480 or not accepted(text):
            continue
        labels, evidence = label_text(text)
        if not any(value is not None and value != "not_mentioned" for value in labels.values()):
            continue
        rows.append({
            "id": f"wb-{int(item['review_id'])}",
            "source": "wildberries",
            "product_id": f"wb-group-{int(item['product_id'])}",
            "category": item["category"],
            "text": text,
            "labels": labels,
            "evidence": evidence,
            "metadata": {"schema_version": SCHEMA_VERSION, "annotation_method": "weak_rules",
                         "human_verified": False},
        })
    return rows


def review_order(rows, limit, seed):
    rng = random.Random(seed)
    candidates = rows.copy()
    rng.shuffle(candidates)
    chosen = []
    products = set()
    support = Counter()
    while candidates and len(chosen) < limit:
        def priority(record):
            rare = sum(1 / (1 + support[head, value]) for head, value in record["labels"].items()
                       if head in ASPECTS and value not in (None, "not_mentioned"))
            return record["product_id"] not in products, rare

        row = max(candidates, key=priority)
        candidates.remove(row)
        products.add(row["product_id"])
        chosen.append(row)
        support.update(row["labels"].items())
    return chosen


def prepare(source, output, seed, audit_size):
    rows = read_source(source, seed)
    parts, groups = assign(connected_groups(rows, []), seed)
    output.mkdir()
    for name in PARTS:
        (output / f"{name}.jsonl").write_bytes(b"".join(json_line(row) for row in parts[name]))
        if name != "train":
            audit = review_order(parts[name], audit_size, seed)
            lines = [f"{row['id']} | {row['text']}" for row in audit]
            (output / f"{name}-audit.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("WB rows:", {name: len(parts[name]) for name in PARTS}, "groups:", dict(groups))


def records(path):
    selected = []
    for line, row, errors in validated_lines(path):
        if errors:
            raise ValueError(f"{path.name} line {line}: {', '.join(errors)}")
        selected.append(row)
    return selected


def audit_rows(path, specs):
    candidates = {row["id"]: row for row in records(path)}
    permitted = {line.split(" | ", 1)[0] for line in path.with_name(path.stem + "-audit.txt")
                 .read_text(encoding="utf-8").splitlines()}
    if specs.keys() != permitted:
        raise ValueError(f"audit missing or adds IDs for {path.name}")
    return apply_labels(candidates, specs)


def apply_labels(candidates, specs):
    result = []
    for record_id, values in specs.items():
        if len(values) != len(LABEL_VALUES):
            raise ValueError("invalid number of label fields")
        row = candidates[record_id]
        row["labels"] = dict(zip(LABEL_VALUES, values, strict=True))
        row["evidence"] = {}
        row["metadata"]["annotation_method"] = "llm"
        errors = validate_record(row)
        if errors:
            raise ValueError(f"{record_id}: {', '.join(errors)}")
        result.append(row)
    return result


def limit_background(rows, seed):
    rng = random.Random(seed)
    for head in ASPECTS:
        background = [row for row in rows if row["labels"].get(head) == "not_mentioned"]
        explicit = sum(row["labels"].get(head) not in (None, "not_mentioned") for row in rows)
        rng.shuffle(background)
        # Abundant weak absences otherwise overwhelm rare positive and negative aspect labels.
        for row in background[max(100, 2 * explicit):]:
            row["labels"][head] = None


def build(prepared, labels, synthetic, license_path, output, seed):
    if output.exists():
        raise ValueError("choose a fresh split directory")
    manual = json.loads(labels.read_text(encoding="utf-8"))
    real_train = records(prepared / "train.jsonl")
    limit_background(real_train, seed)
    fabricated = records(synthetic)
    parts = {"train": real_train + fabricated}
    for name in ("validation", "internal_test"):
        parts[name] = audit_rows(prepared / f"{name}.jsonl", manual[name])

    partition = {row["id"]: name for name, rows in parts.items() for row in rows}
    flat = [row for rows in parts.values() for row in rows]
    if len(flat) != len(partition):
        raise ValueError("duplicate IDs")
    groups = Counter()
    for group in connected_groups(flat, []):
        names = {partition[row["id"]] for row in group}
        if len(names) != 1:
            raise ValueError("product or duplicate overlap")
        groups[names.pop()] += 1
    manifest = {
        "algorithm": "reviewlens-group-split-v1", "schema_version": SCHEMA_VERSION,
        "scope": "wildberries_noncommercial_local", "seed": seed,
        "source_revision": REVISION, "source_sha256": SOURCE_SHA256, "license": "CC-BY-NC-SA-4.0",
        "real_train": len(real_train), "synthetic_train": len(fabricated),
        "manual_reference": "LLM-assisted annotation, no human verification", "ratings_used": False,
        "corpus_sha256": records_hash(sorted(flat, key=lambda row: row["id"])),
        "split_sha256": hashlib.sha256(json_line(partition)).hexdigest(), "splits": {},
    }
    publish(parts, manifest, groups, license_path, output)


def adapt(directory, labels, output):
    if output.exists():
        raise ValueError("choose a fresh adaptation directory")
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if manifest["scope"] != "wildberries_noncommercial_local":
        raise ValueError("expected WB pilot split")
    parts = {name: records(directory / f"{name}.jsonl") for name in PARTS}
    for name, rows in parts.items():
        if records_hash(rows) != manifest["splits"][name]["sha256"]:
            raise ValueError(f"{name} checksum mismatch")
    specs = json.loads(labels.read_text(encoding="utf-8"))
    real = {r["id"]: r for r in parts["train"] if r["source"] == "wildberries"}
    if not specs or specs.keys() - real.keys():
        raise ValueError("adaptation labels must reference only real train rows")
    parts["train"] = apply_labels(real, specs)
    partition = {row["id"]: name for name, rows in parts.items() for row in rows}
    flat = sorted((row for rows in parts.values() for row in rows), key=lambda row: row["id"])
    groups = Counter()
    for group in connected_groups(flat, []):
        names = {partition[row["id"]] for row in group}
        if len(names) != 1:
            raise ValueError("adaptation partition overlap")
        groups[names.pop()] += 1
    manifest.update(
        parent_split_sha256=manifest["split_sha256"], adapted_train=len(specs), real_train=len(specs),
        synthetic_train=0, corpus_sha256=records_hash(flat),
        split_sha256=hashlib.sha256(json_line(partition)).hexdigest(),
    )
    publish(parts, manifest, groups, directory / "LICENSE-DATA", output)


def publish(parts, manifest, groups, license_path, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "split"
        stage.mkdir()
        shutil.copyfile(license_path, stage / "LICENSE-DATA")
        for name, rows in parts.items():
            rows.sort(key=lambda row: row["id"])
            (stage / f"{name}.jsonl").write_bytes(b"".join(json_line(row) for row in rows))
            manifest["splits"][name] = {
                "records": len(rows), "groups": groups[name], "sha256": records_hash(rows),
                "distribution": distribution(rows),
            }
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                            encoding="utf-8")
        stage.rename(output)
    print("Final split:", {name: len(rows) for name, rows in parts.items()})


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_subparsers(dest="mode", required=True)
    prep = modes.add_parser("prepare")
    prep.add_argument("source", type=Path)
    prep.add_argument("output", type=Path)
    prep.add_argument("--audit-size", type=int, default=24)
    finalize = modes.add_parser("build")
    for field in ("prepared", "labels", "synthetic", "license", "output"):
        finalize.add_argument(field, type=Path)
    adapt_parser = modes.add_parser("adapt")
    for field in ("prepared", "labels", "output"):
        adapt_parser.add_argument(field, type=Path)
    args = cli.parse_args(argv)
    if args.mode == "prepare":
        prepare(args.source, args.output, 42, args.audit_size)
    elif args.mode == "build":
        build(args.prepared, args.labels, args.synthetic, args.license, args.output, 42)
    else:
        adapt(args.prepared, args.labels, args.output)


if __name__ == "__main__":
    main()
