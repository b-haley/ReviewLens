"""Train the seven ABSA heads on CPU and verify a local checkpoint."""

import argparse
import json
import math
import platform
import re
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

import psutil
import torch
from safetensors.torch import load_file, save_file

from ml.datasets.splitter import records_hash
from ml.datasets.validator import LABEL_VALUES, SCHEMA_VERSION, validated_lines
from ml.models.absa import (
    BASE_MODEL,
    BASE_REVISION,
    BASE_SHA256,
    MISSING,
    FrozenABSA,
    encode_targets,
    file_hash,
    load_base,
    masked_losses,
    mean_head_loss,
)

SHA256 = re.compile(r"[0-9a-f]{64}")


def read_split(directory: Path):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    try:
        split_hash = manifest["split_sha256"]
        if (manifest["algorithm"] != "reviewlens-group-split-v1"
                or manifest["schema_version"] != SCHEMA_VERSION
                or not SHA256.fullmatch(split_hash)):
            raise ValueError("unsupported split manifest")
        entries = [manifest["splits"][name] for name in ("train", "validation")]
        for entry in entries:
            if not SHA256.fullmatch(entry["sha256"]) or type(entry["records"]) is not int:
                raise ValueError("invalid split entry")
    except (KeyError, TypeError) as exc:
        raise ValueError("invalid split manifest") from exc

    payload = {}
    seen = set()
    for name, entry in zip(("train", "validation"), entries, strict=True):
        records = []
        for number, row, errors in validated_lines(directory / f"{name}.jsonl"):
            if errors:
                raise ValueError(f"{name} line {number}: {', '.join(errors)}")
            if row["id"] in seen:
                raise ValueError("train/validation record IDs overlap")
            seen.add(row["id"])
            records.append(row)
        if len(records) != entry["records"] or records_hash(records) != entry["sha256"]:
            raise ValueError(f"{name} does not match the split manifest")
        eligible = [
            row for row in records
            if row["text"].strip() and any(value is not None for value in row.get("labels", {}).values())
        ]
        if not eligible:
            raise ValueError(f"{name} has no labeled, nonempty texts")
        payload[name] = (eligible, len(records) - len(eligible))
    return manifest, payload


def embed(model, tokenizer, records, batch_size, max_length):
    batches = []
    for offset in range(0, len(records), batch_size):
        texts = [row["text"] for row in records[offset:offset + batch_size]]
        tokens = tokenizer(texts, padding=True, truncation=True, max_length=max_length, return_tensors="pt")
        batches.append(model.encode(tokens.input_ids, tokens.attention_mask))
    return torch.cat(batches)


def balanced_class_weights(targets):
    weights = {}
    for head, labels in targets.items():
        counts = torch.bincount(labels[labels != MISSING], minlength=len(LABEL_VALUES[head])).float()
        inverse = counts.clamp_min(3).reciprocal()
        normalizer = (counts * inverse).sum() / counts.sum().clamp_min(1)
        weights[head] = inverse / normalizer.clamp_min(1e-8)
    return weights


def train(model, features, targets, *, batch_size, steps, seed, learning_rate, encoder_learning_rate=2e-5,
          class_balance=False):
    model.train()
    groups = [{"params": model.heads.parameters(), "lr": learning_rate}]
    if model.encoder_layers:
        groups.append({"params": (p for p in model.encoder.parameters() if p.requires_grad),
                       "lr": encoder_learning_rate})
    optimizer = torch.optim.AdamW(groups, weight_decay=0.01)
    shuffle = torch.Generator().manual_seed(seed)
    history = []
    weights = balanced_class_weights(targets) if class_balance else None
    while len(history) < steps:
        order = torch.randperm(len(features), generator=shuffle)
        for indices in order.split(batch_size):
            batch_targets = {head: values[indices] for head, values in targets.items()}
            loss = mean_head_loss(masked_losses(model.score_batch(features[indices]), batch_targets, weights))
            if not torch.isfinite(loss):
                raise ValueError("nonfinite training loss")
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            optimizer.step()
            history.append(loss.item())
            if len(history) == steps:
                break
    return history


@torch.no_grad()
def validate(model, features, targets, batch_size):
    model.eval()
    totals = {head: 0.0 for head in targets}
    counts = dict.fromkeys(targets, 0)
    for offset in range(0, len(features), batch_size):
        end = offset + batch_size
        batch_targets = {head: values[offset:end] for head, values in targets.items()}
        for head, (loss, count) in masked_losses(
            model.score_batch(features[offset:end]), batch_targets,
        ).items():
            totals[head] += loss.item()
            counts[head] += count
    report = {
        head: {"labels": count, "loss": totals[head] / count if count else None}
        for head, count in counts.items()
    }
    active = [stats["loss"] for stats in report.values() if stats["labels"]]
    mean = sum(active) / len(active)
    if not math.isfinite(mean):
        raise ValueError("nonfinite validation loss")
    return {"loss": mean, "heads": report}


def peak_rss_bytes() -> int:
    if sys.platform == "win32":
        return psutil.Process().memory_info().peak_wset
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


@torch.no_grad()
def save_and_check(model, directory, sample):
    expected = model.score_batch(sample)
    hashes = {}
    for filename, module in model.checkpoint_modules().items():
        path = directory / filename
        save_file(module.state_dict(), path)
        hashes[filename] = file_hash(path)
        for parameter in module.parameters():
            parameter.zero_()
        module.load_state_dict(load_file(path))
    restored_logits = model.score_batch(sample)
    for head, scores in expected.items():
        torch.testing.assert_close(restored_logits[head], scores, rtol=0, atol=0)
    return hashes


def initialize_from_run(model, directory):
    source = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if (source.get("checkpoint_version") != 1 or source.get("schema_version") != SCHEMA_VERSION
            or source.get("labels") != {head: list(values) for head, values in LABEL_VALUES.items()}
            or source.get("binary_positive_logit") != {"contains_negative": True}
            or source.get("base") != {"name": BASE_MODEL, "revision": BASE_REVISION, "sha256": BASE_SHA256}):
        raise ValueError("initial checkpoint is incompatible")
    layers = source["config"].get("encoder_layers", 0)
    if type(layers) is not int or layers not in (0, model.encoder_layers):
        raise ValueError("initial checkpoint has an incompatible encoder tail")
    hashes = {"heads.safetensors": source["checkpoint_sha256"]}
    if layers:
        hashes["encoder_tail.safetensors"] = source["encoder_tail_sha256"]
    modules = model.checkpoint_modules()
    for filename, digest in hashes.items():
        path = directory / filename
        if file_hash(path) != digest:
            raise ValueError(f"initial checkpoint checksum mismatch: {filename}")
        modules[filename].load_state_dict(load_file(path))
    return {"split_sha256": source["split_sha256"], "sha256": hashes}


def run(args):
    started = perf_counter()
    if args.output.exists():
        raise ValueError("output already exists; choose a new directory")
    split, payload = read_split(args.split_dir)
    torch.manual_seed(args.seed)
    torch.set_num_threads(args.threads)
    tokenizer, encoder = load_base(args.model_dir)
    if args.max_length > encoder.config.max_position_embeddings:
        raise ValueError("max-length exceeds the encoder context")
    model = FrozenABSA(encoder, encoder_layers=args.encoder_layers)
    init_run = initialize_from_run(model, args.init_run) if args.init_run else None
    features = {}
    for name, (records, _) in payload.items():
        if args.encoder_layers:
            tokens = tokenizer([row["text"] for row in records], padding=True, truncation=True,
                               max_length=args.max_length, return_tensors="pt")
            features[name] = torch.stack((tokens.input_ids, tokens.attention_mask), dim=1)
        else:
            features[name] = embed(model, tokenizer, records, args.batch_size, args.max_length)
    targets = {name: encode_targets(records) for name, (records, _) in payload.items()}
    history = train(
        model, features["train"], targets["train"], batch_size=args.batch_size,
        steps=args.steps, seed=args.seed, learning_rate=args.learning_rate,
        encoder_learning_rate=args.encoder_learning_rate,
        class_balance=args.class_balance,
    )
    validation = validate(model, features["validation"], targets["validation"], args.batch_size)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
        stage = Path(temp) / "run"
        stage.mkdir()
        hashes = save_and_check(model, stage, features["validation"][:args.batch_size])
        report = {
            "checkpoint_version": 1,
            "checkpoint_sha256": hashes["heads.safetensors"],
            "encoder_tail_sha256": hashes.get("encoder_tail.safetensors"),
            "checkpoint_reload_verified": True,
            "initialized_from": init_run,
            "schema_version": SCHEMA_VERSION,
            "labels": LABEL_VALUES,
            "binary_positive_logit": {"contains_negative": True},
            "base": {"name": BASE_MODEL, "revision": BASE_REVISION, "sha256": BASE_SHA256},
            "split_sha256": split["split_sha256"],
            "used_file_sha256": {name: split["splits"][name]["sha256"] for name in payload},
            "versions": {
                "python": platform.python_version(),
                **{name: version(name) for name in ("torch", "transformers", "safetensors", "tokenizers")},
            },
            "config": {
                "seed": args.seed, "steps": args.steps, "max_length": args.max_length,
                "batch_size": args.batch_size, "threads": args.threads, "dropout": model.dropout.p,
                "learning_rate": args.learning_rate, "weight_decay": 0.01,
                "encoder_layers": args.encoder_layers,
                "encoder_learning_rate": args.encoder_learning_rate if args.encoder_layers else None,
                "class_balance": args.class_balance,
            },
            "data": {
                name: {"used": len(records), "skipped": skipped} for name, (records, skipped) in payload.items()
            },
            "train_step_losses": history,
            "validation": validation,
            "timing_seconds": perf_counter() - started,
            "peak_rss_bytes": peak_rss_bytes(),
        }
        (stage / "manifest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        stage.rename(args.output)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split_dir", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--model-dir", type=Path, default=Path(".venv-ml/model"))
    parser.add_argument("--steps", type=int, default=2)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--max-length", type=int, default=128)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--learning-rate", type=float, default=3e-4)
    parser.add_argument("--encoder-layers", type=int, choices=(0, 2), default=0)
    parser.add_argument("--encoder-learning-rate", type=float, default=2e-5)
    parser.add_argument("--init-run", type=Path, help="restore weights from a compatible prior run")
    parser.add_argument("--class-balance", action="store_true", help="weight classes using train counts only")
    args = parser.parse_args(argv)
    if min(args.steps, args.batch_size, args.threads) < 1 or args.max_length < 3:
        parser.error("steps, batch-size and threads must be positive, and max-length must be at least three")
    if not math.isfinite(args.learning_rate) or args.learning_rate <= 0 or not 0 <= args.seed < 2**64:
        parser.error("provide a positive finite learning rate and a seed in [0, 2**64)")
    if not math.isfinite(args.encoder_learning_rate) or args.encoder_learning_rate <= 0:
        parser.error("encoder-learning-rate must be positive and finite")
    try:
        report = run(args)
    except OSError as exc:
        print(f"Training I/O error ({exc.errno}).", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"Completed {args.steps} steps; checkpoint reload verified")
    print(f"Validation loss: {report['validation']['loss']:.4f}")
    print(f"Elapsed: {report['timing_seconds']:.2f} s, peak RSS: {report['peak_rss_bytes'] / 2**20:.1f} MiB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
