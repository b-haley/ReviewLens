"""Build a targeted WB dataset for size and delivery adaptation."""

import argparse
import csv
import hashlib
import json
import random
import re
from collections import Counter
from pathlib import Path

from ml.datasets.splitter import connected_groups, json_line, records_hash
from ml.datasets.validator import SCHEMA_VERSION, validate_record
from ml.datasets.wb_pilot import SOURCE_SHA256, privacy_filter, publish, records, sha

FOCUS = ("size", "delivery")
CUES = {
    "size_mixed": r"(?=.*(?:талии|поясе|плечах|рукав\w*|груди))(?=.*(?:тесн\w*|жм[её]т|коротк\w*|узк\w*))"
                  r"(?=.*(?:широк\w*|свободн\w*|длинн\w*|болта\w*))",
    "size_large": r"большемер|великоват|мне велик|утонула|на размер меньше(?: взять| заказ)|"
                  r"велика в|слишком широк",
    "size_small": r"маломер|маловат|мне мал|на размер больше(?: взять| заказ)|слишком тесн|"
                  r"узковат|не налез|еле застег",
    "size_fits": r"в размер|размер подош[её]л|сел\w* идеально|идеально сел|точно по размеру",
    "size_neutral": r"(?:брала|взяла|купила|заказывала|указан) размер|"
                    r"размер (?:на ярлыке|на этикетке|указан)|размер \d+",
    "delivery_mixed": r"(?=.*(?:опозд|задерж|перенос|перенес|не тот пункт|трек не|позже срока|долг\w* достав))"
                      r"(?=.*(?:вовремя|быстро|в срок|раньше|к сроку|удобно|всё-таки привезли))",
    "delivery_negative": r"задерж(?:к|ал|ив)|опозда|перен(?:[её]с|ос)|долгая достав|"
                         r"достав.{0,30}долг|долго.{0,25}(?:ш[её]л|жда|ехал|достав)|позже срока|"
                         r"не привез|не приехал|не довез|не достав|позже обещ|"
                         r"курьер.{0,25}(?:не звон|не выш|не приш)|позже указанн|"
                         r"достав.{0,15}не вовремя|привезли не в тот|не приш[её]л в срок",
    "delivery_positive": r"быстр\w* достав|достав\w* быстр|привезли вовремя|доставили вовремя|"
                         r"приш[её]л\w* быстр|пришл\w* быстр|раньше срока|в срок|доставили на следующий день",
    "delivery_neutral": r"доставк\w* (?:курьер|в пункт)|прив[её]з\w* курьер|"
                        r"приш[её]л через|пришл\w* через|доставили через|получил[аи]? в пункт",
    "boundary": r"долго выбира|упаковк\w* (?:цел|не повреж)|размер\w* упаковки|"
                r"размер коробки|не тот цвет|картон\w* коробк|в пункте выдачи",
}
CUES = {key: re.compile(pattern, re.IGNORECASE) for key, pattern in CUES.items()}
PARTITIONS = ("train", "validation", "internal_test")


def original_ids(directory):
    rows = {name: records(directory / f"{name}.jsonl") for name in PARTITIONS}
    return rows, {name: {r["product_id"] for r in part} for name, part in rows.items()}


def load_candidates(source, previous, excluded):
    if sha(source) != SOURCE_SHA256:
        raise ValueError("unexpected source hash")
    known_rows, products = original_ids(previous)
    old_products = set.union(*products.values())
    accepted = privacy_filter()
    pool = {}
    raw_ids = set(excluded)
    with source.open(encoding="utf-8-sig", newline="") as stream:
        for item in csv.DictReader(stream):
            record_id = f"wb-{int(item['review_id'])}"
            if record_id in raw_ids:
                continue
            product = f"wb-group-{int(item['product_id'])}"
            if product in (products["validation"] | products["internal_test"]):
                continue
            text = ". ".join(part for key in ("text", "pros", "cons")
                             if (part := " ".join(item[key].split()).strip(" .")))
            if not 30 <= len(text) <= 400:
                continue
            cues = [bucket for bucket, pattern in CUES.items() if pattern.search(text)]
            if not cues or not accepted(text):
                continue
            pool[record_id] = ({
                "id": record_id, "source": "wildberries", "product_id": product, "text": text,
                "category": item["category"], "metadata": {
                    "schema_version": SCHEMA_VERSION, "annotation_method": "unannotated",
                    "human_verified": False,
                },
            }, cues)
    # Include the parent corpus as an anchor. Repeated SKU and near-duplicate links
    # to its holdout exclude a candidate, while links to its train keep it in train.
    unique = {row["id"]: row for rows in known_rows.values() for row in rows}
    unique.update({k: row for k, (row, _) in pool.items()})
    return pool, list(unique.values()), known_rows, old_products


def select_groups(pool, records_to_group, known_rows, old_products, seed):
    in_train = {row["id"] for row in known_rows["train"]}
    in_holdout = {row["id"] for name in ("validation", "internal_test") for row in known_rows[name]}
    rng = random.Random(seed)
    allocations = {name: [] for name in PARTITIONS}
    groups = connected_groups(records_to_group, [])
    rng.shuffle(groups)
    for group in groups:
        ids = {row["id"] for row in group}
        if ids & in_holdout:
            continue
        eligible = [(row, cues) for record_id in sorted(ids & pool.keys()) for row, cues in (pool[record_id],)]
        if not eligible:
            continue
        is_seen = bool(ids & in_train or any(row["product_id"] in old_products for row in group))
        allocations["train" if is_seen else rng.choices(PARTITIONS, (5, 2, 3))[0]].append(eligible)
    return allocations


def sample_groups(groups, quota, seed):
    rng = random.Random(seed)
    rng.shuffle(groups)
    taken = set()
    selected = []
    # Pick contradictory size/delivery signals before one-sided matches.
    for cue in CUES:
        count = 0
        for index, group in enumerate(groups):
            if index in taken:
                continue
            matches = [row for row, cues in group if cue in cues]
            if not matches:
                continue
            row = rng.choice(matches)
            selected.append((cue, row))
            taken.add(index)
            count += 1
            if count == quota:
                break
    return selected


def prepare(source, previous, exclusions, output):
    excluded = json.loads(exclusions.read_text(encoding="utf-8"))
    pool, rows, known, products = load_candidates(source, previous, excluded)
    allocations = select_groups(pool, rows, known, products, 718)
    output.mkdir()
    for part, quota in zip(PARTITIONS, (8, 3, 5), strict=True):
        selected = sample_groups(allocations[part], quota, 719)
        (output / f"{part}.jsonl").write_bytes(b"".join(json_line(row) for _, row in selected))
        (output / f"{part}-audit.txt").write_text(
            "\n".join(f"{row['id']} | {row['text']}" for _, row in selected) + "\n", encoding="utf-8",
        )
        print(part, len(selected), dict(Counter(cue for cue, _ in selected)), flush=True)


def apply_focus(rows, annotations):
    known = {row["id"]: row for row in rows}
    if known.keys() != annotations.keys():
        raise ValueError("annotation IDs do not match selected records")
    for record_id, labels in annotations.items():
        row = known[record_id]
        row["labels"] = dict(zip(FOCUS, labels, strict=True))
        row["metadata"]["annotation_method"] = "llm"
        if validate_record(row):
            raise ValueError(f"{record_id}: invalid labels")
    return rows


def build(prepared, annotations, synthetic, replay, license_file, output):
    annotations = json.loads(annotations.read_text(encoding="utf-8"))
    common = {name: apply_focus(records(prepared / f"{name}.jsonl"), annotations[name]) for name in PARTITIONS}
    real = common.pop("train")
    prior = records(replay)
    for row in prior:
        row["labels"] = {head: value for head, value in row["labels"].items() if head in FOCUS}
        row["evidence"] = {}
        row["metadata"].pop("review_notes", None)
    invented = records(synthetic)
    variants = {"targeted": real, "contrast": invented, "combined": real + invented}
    output.mkdir()
    for mode, added in variants.items():
        partitions = {"train": prior + added, **common}
        membership = {row["id"]: name for name, part in partitions.items() for row in part}
        flat = sorted((row for part in partitions.values() for row in part), key=lambda row: row["id"])
        if len(flat) != len(membership):
            raise ValueError("overlapping IDs")
        groups = Counter()
        for group in connected_groups(flat, []):
            names = {membership[row["id"]] for row in group}
            if len(names) != 1:
                raise ValueError("product or duplicate crossed partitions")
            groups[names.pop()] += 1
        manifest = {
            "algorithm": "reviewlens-group-split-v1", "schema_version": SCHEMA_VERSION,
            "scope": "wildberries_targeted_llm_reference", "focus": list(FOCUS),
            "source_sha256": SOURCE_SHA256, "seed": 718, "variant": mode, "replay": len(prior),
            "corpus_sha256": records_hash(flat), "split_sha256": hashlib.sha256(json_line(membership)).hexdigest(),
            "added": len(added), "splits": {},
        }
        publish(partitions, manifest, groups, license_file, output / mode)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_subparsers(dest="mode", required=True)
    prep = modes.add_parser("prepare")
    for field in ("source", "previous", "exclusions", "output"):
        prep.add_argument(field, type=Path)
    final = modes.add_parser("build")
    for field in ("prepared", "annotations", "synthetic", "replay", "license_file", "output"):
        final.add_argument(field, type=Path)
    args = vars(cli.parse_args(argv))
    mode = args.pop("mode")
    (prepare if mode == "prepare" else build)(**args)


if __name__ == "__main__":
    main()
