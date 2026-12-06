"""Mine new WB product groups for delivery and packaging reference annotation."""

import argparse
import csv
import json
import random
import re
from collections import Counter
from pathlib import Path

from ml.datasets.splitter import connected_groups, json_line
from ml.datasets.validator import SCHEMA_VERSION
from ml.datasets.wb_pilot import CONTACT, SOURCE_SHA256, privacy_filter, records, sha

NEG = (
    r"достав\w*.{0,26}(?:задерж|опозд|поздно|перенос|долг|платн)|"
    r"(?:долгая|долгой|долгую|платная) достав|(?:привез|приш[её]л|пришл[аио]|достав)\w*.{0,19}"
    r"(?:с задерж|позже|с опозд|не в срок)|(?:заказ|посылк\w*|дату|сроки?) (?:задерж|перенес|перенос)|"
    r"курьер\w*.{0,28}(?:опозд|не приех|не доех|не выход|не приш|перенес)|"
    r"позже обещ|после обещан|срок доставки перен|не успел\w* к сроку|"
    r"(?:заказ|посылк\w*|доставк\w*).{0,26}(?:до сих пор нет|так и не приш|не дождал)|"
    r"\b(?:курьер|доставка|заказ)\w*.{0,25}(?:не предупред|не отслед|не дозвон|"
    r"отменил\w*|перен[её]сл\w*|задерж\w*)|\b(?:перенесли|задержали)\b.{0,19}(?:заказ|срок|доставку)"
)
POS = (
    r"быстр\w* достав|достав\w* быстр|оперативн\w* достав|"
    r"(?:привез|приш[её]л|пришл[аио]|достав)\w*.{0,13}(?:быстро|вовремя|в срок|раньше срока)|"
    r"раньше обещан|доставк\w* (?:на высоте|отличная|порадовала)"
)
NEUTRAL = (
    r"(?:доставил\w*|привез\w*|прив[её]з\w*|привезли) (?:курьер|в пункт|домой)|"
    r"прив[её]з\w* курьер|(?:приш[её]л|пришл[аио]|доставил\w*) (?:через|за) "
    r"(?:\d{1,2}|два|две|три|четыре|пять|шесть|семь|восемь|недел\w*)|"
    r"доставк\w* курьер|курьером до двери|забрал\w* в пункте|"
    r"доставил\w* (?:утром|вечером|дн[её]м)|(?:получила|забрала|привезли) (?:сегодня|вчера|в субботу|в пятницу)"
)
PACK = (
    r"(?:коробк\w*|упаковк\w*|пакет\w*).{0,24}(?:порван|помят|цел\w*|мят\w*|разорван|"
    r"без поврежден)|(?:мят\w*|рван\w*|цел\w*|плотн\w*) (?:коробк\w*|упаковк\w*|пакет\w*)|"
    r"упакова\w* (?:отлично|хорошо|плохо|над[её]жно|аккуратно)|плох\w* упаковк"
)
BOUNDARY = r"долго выбира|долго не мог\w* выбра|долго (?:искал|думал)|в пункте выдачи.{0,30}(?:провер|посмотр)|долго держ"
PATTERNS = {name: re.compile(value, re.IGNORECASE) for name, value in {
    "negative": NEG, "positive": POS, "neutral": NEUTRAL, "packaging": PACK, "boundary": BOUNDARY,
}.items()}
QUOTAS = {
    "internal_test": {"mixed": 7, "negative": 25, "positive": 15, "neutral": 13, "packaging": 20, "boundary": 12},
    "validation": {"mixed": 4, "negative": 10, "positive": 8, "neutral": 7, "packaging": 8, "boundary": 5},
    "pool": {"mixed": 22, "negative": 64, "positive": 65, "neutral": 65, "packaging": 65, "boundary": 65},
}


def category(text):
    cues = {name for name, pattern in PATTERNS.items() if pattern.search(text)}
    if "negative" in cues and "positive" in cues:
        return "mixed"
    return next((name for name in PATTERNS if name in cues), None)


def reserve_candidates(source, old_directories):
    if sha(source) != SOURCE_SHA256:
        raise ValueError("unexpected review corpus hash")
    anchors = {}
    for directory in old_directories:
        for part in ("train", "validation", "internal_test"):
            for row in records(directory / f"{part}.jsonl"):
                anchors[row["id"]] = row
    used_products = {row.get("product_id") for row in anchors.values()}
    accepted = privacy_filter()
    pool = {}
    with source.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            record_id = f"wb-{int(row['review_id'])}"
            product_id = f"wb-group-{int(row['product_id'])}"
            if product_id in used_products:
                continue
            text = ". ".join(part for key in ("text", "pros", "cons")
                             if (part := " ".join(row[key].split()).strip(" .")))
            if not 30 <= len(text) <= 750 or CONTACT.search(text):
                continue
            text = re.sub(r"[A-Za-z]+(?:[-_][A-Za-z]+)*", "товар", text)
            bucket = category(text)
            if bucket is None or not accepted(text):
                continue
            pool[record_id] = (
                {
                    "id": record_id, "source": "wildberries", "product_id": product_id,
                    "category": row["category"], "text": text,
                    "metadata": {"schema_version": SCHEMA_VERSION, "annotation_method": "unannotated",
                                 "human_verified": False},
                },
                bucket,
            )
    groups = []
    anchored = anchors.keys()
    for group in connected_groups(list(anchors.values()) + [row for row, _ in pool.values()], []):
        if not any(row["id"] in anchored for row in group):
            groups.append([pool[row["id"]] for row in group])
    return groups


def prepare(source, prior_v1, prior_v2, output):
    groups = reserve_candidates(source, (prior_v1, prior_v2))
    random.Random(8201).shuffle(groups)
    output.mkdir()
    used = set()
    assignments = {part: [] for part in QUOTAS}
    for bucket in QUOTAS["internal_test"]:
        eligible = [(index, row) for index, group in enumerate(groups) if index not in used
                    for row, key in group if key == bucket]
        unique = dict(reversed(eligible))
        total = min(len(unique), sum(quotas[bucket] for quotas in QUOTAS.values()))
        # Share scarce classes before sampling abundant ones. Every group is assigned once.
        total_train = min(QUOTAS["pool"][bucket], max(total // 3, total - 50))
        total_val = min(QUOTAS["validation"][bucket], max((total - total_train) // 3, total - total_train - 25))
        total_test = min(QUOTAS["internal_test"][bucket], total - total_train - total_val)
        picks = list(unique.items())
        for part, count in (("internal_test", total_test), ("validation", total_val), ("pool", total_train)):
            for index, row in picks[:count]:
                assignments[part].append((row, bucket))
                used.add(index)
            picks = picks[count:]
    for part, chosen in assignments.items():
        counts = Counter(bucket for _, bucket in chosen)
        # The reference readout hides weak cue classifications.
        (output / f"{part}.jsonl").write_bytes(b"".join(json_line(row) for row, _ in chosen))
        (output / f"{part}-audit.txt").write_text(
            "\n".join(f"{row['id']} | {row['text']}" for row, _ in chosen) + "\n", encoding="utf-8",
        )
        (output / f"{part}-buckets.json").write_text(
            json.dumps({row["id"]: bucket for row, bucket in chosen}, indent=2) + "\n", encoding="utf-8",
        )
        print(part, len(chosen), dict(counts), flush=True)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "prior_v1", "prior_v2", "output"):
        cli.add_argument(name, type=Path)
    prepare(**vars(cli.parse_args(argv)))


if __name__ == "__main__":
    main()
