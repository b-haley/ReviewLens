import json

import pytest

from ml.datasets.validator import main, validate_record


@pytest.fixture
def review():
    return {
        "id": "test-01",
        "source": "synthetic",
        "text": "📦 Упаковка целая, но товар сломан.",
        "labels": {"sentiment": "mixed", "contains_negative": True, "size": None},
        "metadata": {"schema_version": "1.0", "annotation_method": "human", "human_verified": True},
    }


@pytest.mark.parametrize("size", [None, "not_mentioned", "neutral", "mixed", "runs_small"])
def test_distinct_labels_and_missing_tasks(review, size):
    review["labels"]["size"] = size
    assert validate_record(review) == []


@pytest.mark.parametrize(
    ("head", "value"),
    [("size", "uncertain"), ("size", ["fits"]), ("sentiment", "not_mentioned"),
     ("contains_negative", 0), ("contains_negative", "false"), ("other", "positive")],
)
def test_invalid_labels(review, head, value):
    review["labels"][head] = value
    assert any(error.startswith("labels") for error in validate_record(review))


def test_exact_python_unicode_offsets(review):
    review["labels"]["packaging"] = "positive"
    span = {"start": 2, "end": 16, "text": "Упаковка целая"}
    review["evidence"] = {"packaging": [span]}
    assert validate_record(review) == []
    span["start"] += 1
    assert any("exact text slice" in error for error in validate_record(review))
    span["start"] = True
    assert any("invalid Unicode offsets" in error for error in validate_record(review))


def test_evidence_without_annotated_mention(review):
    review["labels"]["packaging"] = "not_mentioned"
    review["evidence"] = {"packaging": [{"start": 2, "end": 16, "text": "Упаковка целая"}]}
    assert any("annotated mention" in error for error in validate_record(review))


def test_blank_is_not_neutral(review):
    review["text"] = " \t"
    review["labels"] = {"sentiment": "neutral"}
    assert any("blank text" in error for error in validate_record(review))
    review["labels"]["sentiment"] = None
    review["metadata"].update(annotation_method="unannotated", human_verified=False)
    assert validate_record(review) == []


def test_provenance(review):
    review["metadata"]["annotation_method"] = "weak_rating"
    assert any("human verification" in error for error in validate_record(review))
    review["metadata"].update(annotation_method="unannotated", human_verified=False)
    assert any("unannotated" in error for error in validate_record(review))
    review["metadata"]["schema_version"] = "2.0"
    assert any("schema_version" in error for error in validate_record(review))


def test_cli_counts_invalid_lines_without_echoing_text(review, tmp_path, capsys):
    path = tmp_path / "input.jsonl"
    row = json.dumps(review, ensure_ascii=False)
    path.write_bytes(row.encode("utf-8-sig") + b"\n")
    assert main([str(path)]) == 0
    assert "valid: 1; invalid: 0" in capsys.readouterr().out
    with path.open("ab") as stream:
        stream.write(row.encode("utf-8") + b"\n")
        stream.write(b'{"id":"x","id":"y"}\n{"text":NaN}\n\xff\n')
    assert main([str(path)]) == 1
    output = capsys.readouterr()
    assert "line 2: duplicate record id" in output.err
    assert "valid: 1; invalid: 4" in output.out
    assert review["text"] not in output.err


def test_empty_or_unreadable_file(tmp_path):
    path = tmp_path / "empty.jsonl"
    assert main([str(path)]) == 2
    path.touch()
    assert main([str(path)]) == 1
