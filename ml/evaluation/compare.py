"""Compare ReviewLens rules and a frozen ABSA checkpoint on a versioned split."""

import argparse
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import torch
from safetensors.torch import load_file

from ml.datasets.splitter import records_hash
from ml.datasets.validator import LABEL_VALUES, SCHEMA_VERSION, validated_lines
from ml.models.absa import (
    BASE_MODEL,
    BASE_REVISION,
    BASE_SHA256,
    FrozenABSA,
    file_hash,
    load_base,
)
from src.reviewlens.analysis.content_metrics import analyze_content

FLAGS = {
    "quality_issue": ("quality", {"negative", "mixed"}),
    "quality_positive": ("quality", {"positive", "mixed"}),
    "size_mismatch": ("size", {"runs_small", "runs_large", "mixed"}),
}


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def scores(truth, predicted, classes, *, exclude_from_macro=()):
    """Rows are actual classes, columns are predictions. None marks unknown or abstained."""
    matrix = [[0 for _ in classes] for _ in classes]
    support = Counter()
    for actual, guess in zip(truth, predicted, strict=True):
        if actual is not None:
            support[actual] += 1
            if guess is not None:
                matrix[classes.index(actual)][classes.index(guess)] += 1
    per_class = {}
    macro = []
    for i, label in enumerate(classes):
        n = sum(matrix[i])
        guessed = sum(row[i] for row in matrix)
        tp = matrix[i][i]
        f1 = ratio(2 * tp, n + guessed)
        if n and label not in exclude_from_macro:
            macro.append(f1)
        per_class[label] = {
            "support": support[label], "scored": n, "predicted": guessed,
            "precision": ratio(tp, guessed), "recall": ratio(tp, n), "f1": f1,
        }
    labeled = sum(support.values())
    scored = sum(map(sum, matrix))
    return {
        "labels": list(classes), "confusion_matrix": matrix, "per_class": per_class,
        "rows": len(truth), "labeled": labeled, "scored": scored,
        "coverage_of_labeled": ratio(scored, labeled), "coverage_of_all": ratio(scored, len(truth)),
        "macro_f1_supported": ratio(sum(macro), len(macro)),
    }


def rule_predictions(row, titles):
    revision = SimpleNamespace(text_normalized=None, text_original=row["text"])
    metrics = analyze_content(titles.get(row.get("product_id"), ""), [revision])
    values = (metrics.quality_issue_ratio, metrics.quality_positive_ratio, metrics.size_mismatch_ratio)
    return {flag: None if value is None else bool(value) for flag, value in zip(FLAGS, values, strict=True)}


def summarize(rows, predictions, titles):
    rules = [rule_predictions(row, titles) for row in rows]
    labels = [r.get("labels", {}) for r in rows]
    heads = {
        h: scores([row.get(h) for row in labels], [pred.get(h) for pred in predictions],
                  classes, exclude_from_macro=("not_mentioned",))
        for h, classes in LABEL_VALUES.items()
    }
    comparisons = {}
    for flag, (head, positive) in FLAGS.items():
        truth = []
        frozen = []
        baseline = []
        for record, pred, rule in zip(labels, predictions, rules, strict=True):
            actual = record.get(head)
            truth.append(None if actual is None else actual in positive)
            comparable = rule[flag] is not None and pred.get(head) is not None
            baseline.append(rule[flag] if comparable else None)
            frozen.append(pred[head] in positive if comparable else None)
        comparisons[flag] = {"rules": scores(truth, baseline, (False, True)),
                             "frozen": scores(truth, frozen, (False, True))}
    return {"frozen_heads": heads, "paired_flags": comparisons}


def load_inputs(split_dir, run_dir, partition):
    split = json.loads((split_dir / "manifest.json").read_text(encoding="utf-8"))
    run = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    expected = {name: split["splits"][name]["sha256"] for name in ("train", "validation")}
    if (split["algorithm"] != "reviewlens-group-split-v1" or run["checkpoint_version"] != 1
            or run["split_sha256"] != split["split_sha256"] or run["used_file_sha256"] != expected
            or split["schema_version"] != SCHEMA_VERSION or run["schema_version"] != SCHEMA_VERSION
            or run["labels"] != {h: list(v) for h, v in LABEL_VALUES.items()}
            or run["binary_positive_logit"] != {"contains_negative": True}
            or run["base"] != {"name": BASE_MODEL, "revision": BASE_REVISION, "sha256": BASE_SHA256}):
        raise ValueError("incompatible split or checkpoint manifest")
    if run["checkpoint_sha256"] != file_hash(run_dir / "heads.safetensors"):
        raise ValueError("checkpoint checksum mismatch")
    layers = run["config"].get("encoder_layers", 0)
    if type(layers) is not int or layers not in (0, 2):
        raise ValueError("unsupported encoder layer count")
    if layers and run["encoder_tail_sha256"] != file_hash(run_dir / "encoder_tail.safetensors"):
        raise ValueError("encoder tail checksum mismatch")
    if not layers and run.get("encoder_tail_sha256") is not None:
        raise ValueError("unexpected encoder tail")
    rows = []
    for number, row, errors in validated_lines(split_dir / f"{partition}.jsonl"):
        if errors:
            raise ValueError(f"{partition} line {number}: {', '.join(errors)}")
        rows.append(row)
    entry = split["splits"][partition]
    if entry["records"] != len(rows) or records_hash(rows) != entry["sha256"]:
        raise ValueError("evaluation partition checksum mismatch")
    return rows, run, entry


def select_rows(rows, fixture, llm_reference=False):
    selected = []
    for row in rows:
        meta = row["metadata"]
        synthetic = row["source"] == "synthetic" or meta["annotation_method"] == "synthetic_llm"
        verified = not synthetic and (
            meta["annotation_method"] == "llm" if llm_reference else meta["human_verified"]
        )
        if (fixture and synthetic) or (not fixture and verified):
            selected.append(row)
    if not any(any(v is not None for v in row.get("labels", {}).values()) for row in selected):
        raise ValueError("no eligible labeled records for the selected evaluation mode")
    return selected


@torch.inference_mode()
def predict(rows, tokenizer, model, config):
    predictions = [{} for _ in rows]
    indices = [i for i, row in enumerate(rows) if row["text"].strip()]
    for offset in range(0, len(indices), config["batch_size"]):
        batch = indices[offset:offset + config["batch_size"]]
        tokens = tokenizer([rows[i]["text"] for i in batch], padding=True, truncation=True,
                           max_length=config["max_length"], return_tensors="pt")
        logits = model(tokens.input_ids, tokens.attention_mask)
        for head, classes in LABEL_VALUES.items():
            values = logits[head]
            if not torch.isfinite(values).all():
                raise ValueError("nonfinite model prediction")
            if head == "contains_negative":
                guesses = (values[:, 0] >= 0).tolist()
            else:
                guesses = [classes[i] for i in values.argmax(1).tolist()]
            for i, guess in zip(batch, guesses, strict=True):
                predictions[i][head] = guess
    return predictions


def evaluate(args):
    if args.output.exists():
        raise ValueError("output exists; choose a fresh report directory")
    all_rows, run, entry = load_inputs(args.split_dir, args.run_dir, args.partition)
    llm_reference = getattr(args, "llm_reference", False)
    rows = select_rows(all_rows, args.fixture, llm_reference)
    titles = json.loads(args.titles.read_text(encoding="utf-8")) if args.titles else {}
    if not isinstance(titles, dict) or not all(isinstance(v, str) for v in titles.values()):
        raise ValueError("titles must map product IDs to title strings")
    config = run["config"]
    if min(config["batch_size"], config["threads"], config["max_length"]) < 1:
        raise ValueError("invalid inference configuration")
    torch.set_num_threads(config["threads"])
    tokenizer, encoder = load_base(args.model_dir)
    layers = config.get("encoder_layers", 0)
    model = FrozenABSA(encoder, encoder_layers=layers).eval()
    for filename, module in model.checkpoint_modules().items():
        module.load_state_dict(load_file(args.run_dir / filename))
    mode = "llm_reference" if llm_reference else "synthetic_fixture" if args.fixture else "human_verified"
    report = {
        "evaluation_version": 1, "mode": mode,
        "partition": args.partition, "partition_sha256": entry["sha256"], "split_sha256": run["split_sha256"],
        "checkpoint_sha256": run["checkpoint_sha256"], "base_revision": BASE_REVISION,
        "encoder_layers": layers, "encoder_tail_sha256": run.get("encoder_tail_sha256"),
        "rules_sha256": file_hash(Path(__file__).resolve().parents[2] / "src/reviewlens/analysis/content_metrics.py"),
        "titles_sha256": file_hash(args.titles) if args.titles else None,
        "partition_rows": len(all_rows), "eligible_provenance_rows": len(rows),
        "nonempty_texts": sum(bool(r["text"].strip()) for r in rows),
        **summarize(rows, predict(rows, tokenizer, model, config), titles),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
        stage = Path(tmp) / "report"
        stage.mkdir()
        (stage / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
                                           + "\n", encoding="utf-8")
        stage.rename(args.output)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split_dir", type=Path)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--partition", choices=("validation", "internal_test"), default="internal_test")
    parser.add_argument("--model-dir", type=Path, default=Path(".venv-ml/model"))
    reference = parser.add_mutually_exclusive_group()
    reference.add_argument("--fixture", action="store_true", help="evaluate synthetic labels only")
    reference.add_argument("--llm-reference", action="store_true", help="evaluate LLM-annotated real references (not human verified)")
    parser.add_argument("--titles", type=Path, help="optional JSON map of product IDs to actual titles")
    args = parser.parse_args(argv)
    try:
        report = evaluate(args)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        print(f"Evaluation failed: {exc}", file=sys.stderr)
        return 1
    print(report["mode"], report["partition"], report["eligible_provenance_rows"], "eligible records")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
