import hashlib
import json
from pathlib import Path

import pytest

from ml.datasets.splitter import build, main
from ml.datasets.validator import validated_lines

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "absa"
CORPUS = FIXTURES / "split_corpus.jsonl"
HOLDOUT = FIXTURES / "split_holdout.jsonl"


def rows(path):
    validated = list(validated_lines(path))
    assert all(not errors for _, _, errors in validated)
    return [record for _, record, _ in validated]


def write(path, records):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in records),
                    encoding="utf-8")
    return path


def test_reproducible_outputs_and_transitive_links(tmp_path):
    output = tmp_path / "out"
    manifest = build(CORPUS, output, gold_path=HOLDOUT)
    assignment = {}
    for name, stats in manifest["splits"].items():
        path = output / f"{name}.jsonl"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == stats["sha256"]
        result = rows(path)
        assert len(result) == stats["records"] > 0
        assert sum(stats["distribution"]["labels"]["size"].values()) == len(result)
        for row in result:
            assert row["id"] not in assignment
            assignment[row["id"]] = name
    assert set(assignment) == {row["id"] for row in rows(CORPUS)}
    assert assignment["r01"] == assignment["r02"] == assignment["r03"]
    assert sum(s["groups"] for s in manifest["splits"].values()) == 10
    assert manifest["external_gold"]["checked"]
    shuffled = write(tmp_path / "reversed.jsonl", reversed(rows(CORPUS)))
    repeat = tmp_path / "repeat"
    assert build(shuffled, repeat, gold_path=HOLDOUT) == manifest
    assert all(path.read_bytes() == (repeat / path.name).read_bytes() for path in output.iterdir())
    before = (output / "manifest.json").read_bytes()
    with pytest.raises(ValueError, match="already exists"):
        build(CORPUS, output)
    assert (output / "manifest.json").read_bytes() == before


@pytest.mark.parametrize("reason", ["id", "product_id", "normalized text", "near-duplicate text",
                                    "template_id", "duplicate_group_id"])
def test_gold_conflict_aborts_before_publication(tmp_path, reason):
    corpus = rows(CORPUS)
    external, = rows(HOLDOUT)
    reference = corpus[0]
    if reason in {"id", "product_id"}:
        external[reason] = reference[reason]
    elif reason == "normalized text":
        external["text"] = reference["text"].upper() + "!"
    elif reason == "near-duplicate text":
        reference["text"] = "Доставили посылку вовремя, швы ровные, упаковка целая и все пуговицы на месте."
        external["text"] = reference["text"].replace("посылку", "посылки")
    else:
        external["metadata"][reason] = reference["metadata"][reason] = "shared"
    output = tmp_path / "result"
    with pytest.raises(ValueError, match=f"external gold overlap: {reason}"):
        build(write(tmp_path / "corpus", corpus), output, gold_path=write(tmp_path / "gold", [external]))
    assert not output.exists()


def test_template_duplicate_group_and_near_duplicate_chain(tmp_path):
    corpus = rows(CORPUS)
    for row in corpus[:2]:
        row["product_id"] = None
        row["metadata"]["template_id"] = "template-A"
    corpus[0]["text"] = "Рукава немного разной длины, но сама куртка тёплая, мягкая, носить удобно"
    corpus[3]["text"] = corpus[0]["text"] + "!"
    corpus[4]["text"] = corpus[0]["text"] + " да"
    for row in corpus[4:6]:
        row["metadata"]["duplicate_group_id"] = "cluster-B"
    out = tmp_path / "grouped"
    report = build(write(tmp_path / "corpus", corpus), out)
    assert not report["external_gold"]["checked"]
    group = {"r01", "r02", "r03", "r04", "r05", "r06"}
    assert any(group <= {row["id"] for row in rows(path)} for path in out.glob("*.jsonl"))


def test_shortage_invalid_input_and_unknown_products(tmp_path):
    records = rows(CORPUS)
    path, out = tmp_path / "input", tmp_path / "output"
    with pytest.raises(ValueError, match="three independent groups"):
        build(write(path, records[:3]), out)
    records[0]["product_id"] = None
    records[0]["source"] = "rureviews"
    with pytest.raises(ValueError, match="missing product_id"):
        build(write(path, records), out)
    path.write_text("invalid\n", encoding="utf-8")
    assert main([str(path), str(out)]) == 1
    assert not out.exists()


def test_blank_reviews_and_seed(tmp_path):
    records = rows(CORPUS)[2:]
    for row in records:
        row["text"] = ""
    path = write(tmp_path / "blanks", records)
    a = build(path, tmp_path / "a", seed=1)
    b = build(path, tmp_path / "b", seed=2)
    assert [a["splits"][name]["records"] for name in ("train", "validation", "internal_test")] == [8, 1, 1]
    assert a["split_sha256"] != b["split_sha256"]
