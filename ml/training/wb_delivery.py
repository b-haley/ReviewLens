"""Active review selection and matched flat/cascaded delivery experiments."""

import argparse
import json
import shutil
import tempfile
from collections import Counter
from pathlib import Path

import torch
from safetensors.torch import load_file, save_file
from torch.nn import functional as F

from ml.datasets.splitter import connected_groups, json_line, records_hash
from ml.datasets.validator import validate_record
from ml.datasets.wb_pilot import SOURCE_SHA256, records
from ml.evaluation.compare import scores
from ml.inference import load_bundle
from ml.models.absa import BASE_SHA256, file_hash
from ml.models.delivery import ABSENT, CLASSES, DeliveryCascade, delivery_indices
from ml.training.frozen import embed

QUOTAS = {"mixed": 7, "negative": 16, "positive": 11, "neutral": 12, "packaging": 13, "boundary": 9}
PROBLEMS = frozenset(("negative", "mixed"))


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def second_head(base, alternative, module):
    original = read_json(base / "manifest.json")
    newer = read_json(alternative / "manifest.json")
    if (newer["base"] != original["base"]
            or newer.get("encoder_tail_sha256") != original.get("encoder_tail_sha256")
            or file_hash(alternative / "heads.safetensors") != newer["checkpoint_sha256"]):
        raise ValueError("comparison model uses a different encoder or a damaged checkpoint")
    weights = load_file(alternative / "heads.safetensors")
    result = torch.nn.Linear(module.in_features, module.out_features)
    result.load_state_dict({key: weights[f"delivery.{key}"] for key in ("weight", "bias")})
    return result.eval()


@torch.no_grad()
def embed_rows(model, tokenizer, rows, config):
    return embed(model, tokenizer, rows, config["batch_size"], config["max_length"])


def select(args):
    rows = records(args.prepared / "pool.jsonl")
    buckets = read_json(args.prepared / "pool-buckets.json")
    tokenizer, model, config = load_bundle(args.base)
    alternative = second_head(args.base, args.alternative, model.heads["delivery"])
    features = embed_rows(model, tokenizer, rows, config)
    with torch.no_grad():
        values = [head(features).softmax(-1) for head in (model.heads["delivery"], alternative)]
    indices = [p.argmax(-1).tolist() for p in values]
    top = [p.topk(2).values for p in values]
    margin = torch.minimum(top[0][:, 0] - top[0][:, 1], top[1][:, 0] - top[1][:, 1]).tolist()

    def priority(index):
        left, right = (labels[index] for labels in indices)
        cue = buckets[rows[index]["id"]]
        expected = "not_mentioned" if cue in {"boundary", "packaging"} else cue
        return (left != right, expected not in (CLASSES[left], CLASSES[right]), -margin[index])

    chosen = []
    provenance = {}
    for cue, quota in QUOTAS.items():
        candidates = [i for i, row in enumerate(rows) if buckets[row["id"]] == cue]
        for i in sorted(candidates, key=priority, reverse=True)[:quota]:
            row = rows[i]
            chosen.append(row)
            provenance[row["id"]] = {
                "bucket": cue, "v1": CLASSES[indices[0][i]], "v2": CLASSES[indices[1][i]],
                "minimum_margin": margin[i], "disagreement": indices[0][i] != indices[1][i],
            }
    args.output.mkdir()
    (args.output / "active.jsonl").write_bytes(b"".join(json_line(row) for row in chosen))
    (args.output / "active-audit.txt").write_text(
        "\n".join(f"{row['id']} | {row['text']}" for row in chosen) + "\n", encoding="utf-8",
    )
    (args.output / "selection.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    print("Selected", len(chosen), "reviews with", sum(row["disagreement"] for row in provenance.values()),
          "v1/v2 disagreements")


def annotate(rows, labels):
    if labels.keys() != {row["id"] for row in rows}:
        raise ValueError("reference IDs do not match review selection")
    result = []
    for row in rows:
        label = labels[row["id"]]
        row["labels"] = {"delivery": label}
        row["metadata"]["annotation_method"] = "llm"
        if validate_record(row):
            raise ValueError(f"{row['id']}: invalid delivery label")
        if label is not None:
            result.append(row)
    return result


def weight(labels, count):
    support = torch.bincount(labels, minlength=count).float()
    inverse = support.clamp_min(3).rsqrt()
    return inverse / ((inverse * support).sum() / support.sum())


def fit_model(model, features, labels, *, cascade, steps):
    optimizer = torch.optim.AdamW(model.parameters(), lr=8e-4, weight_decay=0.01)
    shuffle = torch.Generator().manual_seed(420)
    flat_weights = weight(labels, len(CLASSES))
    mention = labels != ABSENT
    gate_weights = weight(mention.long(), 2)
    polarity_weights = weight(labels[mention], ABSENT)
    history = []
    while len(history) < steps:
        for indices in torch.randperm(len(labels), generator=shuffle).split(8):
            targets = labels[indices]
            batch = features[indices]
            if cascade:
                logits, polarity = model.components(batch)
                mask = targets != ABSENT
                loss = F.binary_cross_entropy_with_logits(
                    logits, mask.float(), weight=gate_weights[mask.long()],
                )
                if mask.any():
                    loss = loss + F.cross_entropy(polarity[mask], targets[mask], weight=polarity_weights)
            else:
                loss = F.cross_entropy(model(batch), targets, weight=flat_weights)
            if not torch.isfinite(loss):
                raise ValueError("nonfinite delivery loss")
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            optimizer.step()
            history.append(loss.item())
            if len(history) == steps:
                break
    return history


def metrics(rows, buckets, predictions):
    actual = [row["labels"]["delivery"] for row in rows]
    predictions = [CLASSES[index] for index in predictions.tolist()]
    classification = scores(actual, predictions, CLASSES, exclude_from_macro=("not_mentioned",))
    true_problem = [label in PROBLEMS for label in actual]
    predicted_problem = [label in PROBLEMS for label in predictions]
    problem_tp = sum(a and p for a, p in zip(true_problem, predicted_problem, strict=True))
    pack = [i for i, row in enumerate(rows)
            if buckets[row["id"]] == "packaging" and actual[i] == "not_mentioned"]
    mentioned = [label != "not_mentioned" for label in actual]
    predicted_mention = [label != "not_mentioned" for label in predictions]
    mention_tp = sum(a and p for a, p in zip(mentioned, predicted_mention, strict=True))
    return {
        "classification": classification,
        "problem": {
            "support": sum(true_problem), "predicted": sum(predicted_problem), "correct": problem_tp,
            "recall": problem_tp / sum(true_problem) if any(true_problem) else None,
            "precision": problem_tp / sum(predicted_problem) if any(predicted_problem) else None,
        },
        "mention": {
            "support": sum(mentioned), "predicted": sum(predicted_mention), "correct": mention_tp,
            "recall": mention_tp / sum(mentioned) if any(mentioned) else None,
            "precision": mention_tp / sum(predicted_mention) if any(predicted_mention) else None,
        },
        "packaging_only": {
            "support": len(pack), "false_delivery_mentions": sum(predicted_mention[i] for i in pack),
            "false_delivery_problems": sum(predicted_problem[i] for i in pack),
        },
    }


def objective(report):
    pack = report["packaging_only"]
    rate = pack["false_delivery_mentions"] / pack["support"] if pack["support"] else 0
    return report["classification"]["macro_f1_supported"] + 0.15 * (report["problem"]["recall"] or 0) - 0.15 * rate


def threshold(rows, buckets, logits):
    reports = [(value, metrics(rows, buckets, delivery_indices(logits, value)))
               for value in (0.50, 0.35, 0.65, 0.25, 0.75)]
    return max(reports, key=lambda pair: objective(pair[1]))


def fit(args):
    if args.output.exists() or args.split_output.exists() or args.steps <= 0:
        raise ValueError("choose a new output and positive steps")
    references = read_json(args.labels)
    active = annotate(records(args.active / "active.jsonl"), references["train"])
    validation, test = (
        annotate(records(args.prepared / f"{name}.jsonl"), references[name])
        for name in ("validation", "internal_test")
    )
    replay = [row for row in records(args.replay) if row["labels"].get("delivery") is not None]
    partitions = {"train": replay + active, "validation": validation, "internal_test": test}
    membership = {row["id"]: name for name, rows in partitions.items() for row in rows}
    corpus = [row for rows in partitions.values() for row in rows]
    if len(corpus) != len(membership) or any(
        len({membership[row["id"]] for row in group}) != 1 for group in connected_groups(corpus, [])
    ):
        raise ValueError("product, review or duplicate overlap detected")

    torch.manual_seed(42)
    tokenizer, model, config = load_bundle(args.base)
    v1 = model.heads["delivery"]
    v2 = second_head(args.base, args.alternative, v1)
    flat = torch.nn.Linear(v1.in_features, v1.out_features)
    flat.load_state_dict(v1.state_dict())
    cascade = DeliveryCascade(v1.in_features)
    with torch.no_grad():
        cascade.mention.weight.copy_(v1.weight[:ABSENT].mean(0) - v1.weight[ABSENT])
        cascade.mention.bias.copy_((v1.bias[:ABSENT].mean() - v1.bias[ABSENT]).reshape(1))
        cascade.polarity.weight.copy_(v1.weight[:ABSENT])
        cascade.polarity.bias.copy_(v1.bias[:ABSENT])

    train = partitions["train"]
    features = embed_rows(model, tokenizer, train, config)
    targets = torch.tensor([CLASSES.index(row["labels"]["delivery"]) for row in train])
    losses = {
        "flat": fit_model(flat, features, targets, cascade=False, steps=args.steps),
        "cascade": fit_model(cascade, features, targets, cascade=True, steps=args.steps),
    }
    heads = {"v1": v1, "v2": v2, "flat": flat, "cascade": cascade}
    validation_buckets = read_json(args.prepared / "validation-buckets.json")
    test_buckets = read_json(args.prepared / "internal_test-buckets.json")
    validation_features = embed_rows(model, tokenizer, validation, config)
    validation_report = {}
    thresholds = {}
    with torch.no_grad():
        for name, head in heads.items():
            logits = head(validation_features)
            if name in losses:
                thresholds[name], validation_report[name] = threshold(validation, validation_buckets, logits)
            else:
                validation_report[name] = metrics(validation, validation_buckets, delivery_indices(logits))
        # Thresholds are fixed before encoding and scoring the held-out test.
        print("Thresholds selected on validation:", thresholds, flush=True)
        test_features = embed_rows(model, tokenizer, test, config)
        test_report = {
            name: metrics(test, test_buckets, delivery_indices(head(test_features), thresholds.get(name)))
            for name, head in heads.items()
        }

    report = {
        "reference": "LLM-assisted annotations on new product groups, no human verification",
        "scope": "enriched WB delivery challenge",
        "source_sha256": SOURCE_SHA256,
        "source_revision": read_json(args.base / "release.json")["source_revision"],
        "train": {"active": len(active), "replay": len(replay), "steps": args.steps,
                  "distribution": dict(Counter(row["labels"]["delivery"] for row in train))},
        "validation": validation_report, "test": test_report, "thresholds": thresholds,
        "partition_sha256": {name: records_hash(rows) for name, rows in partitions.items()},
        "source_heldout_groups_prepared": True,
    }
    package(args, cascade, thresholds["cascade"], report)
    args.split_output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.split_output.parent) as temp:
        split_stage = Path(temp) / "split"
        split_stage.mkdir()
        for name, rows in partitions.items():
            (split_stage / f"{name}.jsonl").write_bytes(b"".join(json_line(row) for row in rows))
        (split_stage / "manifest.json").write_text(json.dumps({
            "schema": "wb-delivery-v3", "source_sha256": SOURCE_SHA256,
            "partitions": report["partition_sha256"], "counts": {name: len(rows) for name, rows in partitions.items()},
        }, indent=2) + "\n", encoding="utf-8")
        split_stage.rename(args.split_output)
    print("Held-out results:")
    for name, result in test_report.items():
        print(name, "Macro F1", round(result["classification"]["macro_f1_supported"], 4),
              "problem", result["problem"], "packaging", result["packaging_only"])


def package(args, cascade, cutoff, report):
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
        stage = Path(temp) / "bundle"
        base = stage / "base"
        base.mkdir(parents=True)
        manifest = read_json(args.base / "manifest.json")
        for filename, expected in BASE_SHA256.items():
            shutil.copyfile(args.base / "base" / filename, base / filename)
            if file_hash(base / filename) != expected:
                raise ValueError("base file checksum mismatch")
        unchanged = {"heads.safetensors": manifest["checkpoint_sha256"],
                     "encoder_tail.safetensors": manifest["encoder_tail_sha256"]}
        for filename, expected in unchanged.items():
            shutil.copyfile(args.base / filename, stage / filename)
            if file_hash(stage / filename) != expected:
                raise ValueError("base weights changed")
        for filename in ("LICENSE-WB-DATA.txt", "LICENSE-BASE.txt"):
            shutil.copyfile(args.base / filename, stage / filename)
        save_file(cascade.state_dict(), stage / "delivery_cascade.safetensors")
        restored = DeliveryCascade(cascade.mention.in_features)
        restored.load_state_dict(load_file(stage / "delivery_cascade.safetensors"))
        for key, tensor in restored.state_dict().items():
            torch.testing.assert_close(tensor, cascade.state_dict()[key], rtol=0, atol=0)
        manifest["delivery_cascade"] = {
            "threshold": cutoff, "sha256": file_hash(stage / "delivery_cascade.safetensors"),
            "parent": args.base.name, "steps": args.steps, "data_sha256": report["partition_sha256"],
        }
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        (stage / "evaluation.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n",
                                              encoding="utf-8")
        release = {
            "id": args.output.name, "scope": "local_noncommercial_pilot",
            "source": "Hplss/wb-review-dataset", "source_license": "CC-BY-NC-SA-4.0", "parent": args.base.name,
            "evaluation_sha256": file_hash(stage / "evaluation.json"), "other_weights_exact": True,
        }
        (stage / "release.json").write_text(json.dumps(release, indent=2) + "\n", encoding="utf-8")
        (stage / "example.txt").write_text(
            "Упаковка целая, но заказ доставили на три дня позже обещанного срока.", encoding="utf-8",
        )
        stage.rename(args.output)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_subparsers(dest="mode", required=True)
    selection = modes.add_parser("select")
    for field in ("prepared", "base", "alternative", "output"):
        selection.add_argument(field, type=Path)
    training = modes.add_parser("fit")
    for field in ("prepared", "active", "labels", "replay", "base", "alternative", "output", "split_output"):
        training.add_argument(field, type=Path)
    training.add_argument("--steps", type=int, default=160)
    args = cli.parse_args(argv)
    (select if args.mode == "select" else fit)(args)


if __name__ == "__main__":
    main()
