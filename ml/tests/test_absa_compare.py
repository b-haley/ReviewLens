import pytest

from ml.evaluation.compare import scores, select_rows, summarize


def test_counts_macro_and_missing():
    result = scores(["mixed", "positive", None, "not_mentioned", "positive"],
                    ["positive", "positive", "mixed", "not_mentioned", None],
                    ("positive", "mixed", "negative", "not_mentioned"), exclude_from_macro=("not_mentioned",))
    assert result["labeled"] == 4 and result["scored"] == 3
    assert result["coverage_of_all"] == 3 / 5
    assert result["coverage_of_labeled"] == 3 / 4
    assert result["per_class"]["positive"]["support"] == 2
    assert result["per_class"]["mixed"]["recall"] == 0
    assert result["per_class"]["negative"]["f1"] is None
    assert result["macro_f1_supported"] == pytest.approx((2 / 3) / 2)


def test_paired_rows_and_mixed():
    rows = [
        {"text": "Ровные швы, но ткань порвалась. Маломерит.", "product_id": "p",
         "labels": {"quality": "mixed", "size": "runs_small"}},
        {"text": "Странный размер", "labels": {"size": "neutral"}},
        {"text": "", "labels": {}},
    ]
    predictions = [{"quality": "mixed", "size": "runs_large"}, {"size": "neutral"}, {}]
    result = summarize(rows, predictions, {"p": "Платье"})
    size = result["paired_flags"]["size_mismatch"]
    for entry in size.values():
        assert entry["scored"] == 1 and entry["labeled"] == 2
        assert entry["confusion_matrix"] == [[0, 0], [0, 1]]
    for flag in ("quality_issue", "quality_positive"):
        assert result["paired_flags"][flag]["frozen"]["per_class"][True]["recall"] == 1
    assert result["frozen_heads"]["size"]["scored"] == 2


def test_provenance_filters():
    records = [
        {"source": source, "metadata": {"annotation_method": method, "human_verified": verified},
         "labels": {"contains_negative": False}}
        for source, method, verified in [
            ("synthetic", "synthetic_llm", False), ("wb", "llm", False), ("wb", "human", True),
        ]
    ]
    assert select_rows(records, True) == [records[0]]
    assert select_rows(records, False) == [records[2]]
    with pytest.raises(ValueError, match="no eligible"):
        select_rows(records[:2], False)
