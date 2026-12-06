"""Compare a size/delivery candidate with the WB bundle on common references."""

import argparse
import json
from pathlib import Path
from statistics import mean

from ml.datasets.splitter import records_hash
from ml.datasets.validator import LABEL_VALUES
from ml.datasets.wb_focus import FOCUS
from ml.datasets.wb_pilot import records
from ml.evaluation.compare import predict, scores
from ml.inference import load_bundle
from ml.models.absa import file_hash


def metric_table(rows, predictions):
    result = {
        head: scores([row["labels"].get(head) for row in rows], [pred.get(head) for pred in predictions],
                     LABEL_VALUES[head], exclude_from_macro=("not_mentioned",))
        for head in FOCUS
    }
    value = mean(metrics["macro_f1_supported"] for metrics in result.values()
                 if metrics["macro_f1_supported"] is not None)
    return {"objective": value, "heads": result}


def evaluate(bundle, split, part, output):
    if output.exists():
        raise ValueError("use a new report file")
    manifest = json.loads((split / "manifest.json").read_text(encoding="utf-8"))
    rows = records(split / f"{part}.jsonl")
    if (manifest["scope"] != "wildberries_targeted_llm_reference"
            or records_hash(rows) != manifest["splits"][part]["sha256"]
            or any(row["source"] != "wildberries" or row["metadata"]["annotation_method"] != "llm" for row in rows)):
        raise ValueError("unexpected focused reference")
    tokenizer, model, config = load_bundle(bundle)
    report = {
        "partition": part, "reference": "LLM-assisted annotations, not human verified",
        "partition_sha256": manifest["splits"][part]["sha256"],
        "checkpoint_sha256": file_hash(bundle / "heads.safetensors"),
        **metric_table(rows, predict(rows, tokenizer, model, config)),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2, allow_nan=False)
        file.write("\n")
    print(bundle.name, part, round(report["objective"], 4))


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("bundle", type=Path)
    cli.add_argument("split", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--partition", choices=("validation", "internal_test"), default="validation")
    args = cli.parse_args(argv)
    evaluate(args.bundle, args.split, args.partition, args.output)


if __name__ == "__main__":
    main()
