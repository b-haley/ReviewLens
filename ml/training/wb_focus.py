"""Tune only size and delivery heads over embeddings from a verified WB bundle."""

import argparse
import json
import shutil
import tempfile
from pathlib import Path
from time import perf_counter

import torch
from safetensors.torch import load_file, save_file

from ml.datasets.wb_focus import FOCUS
from ml.inference import load_bundle
from ml.models.absa import encode_targets, file_hash, masked_losses, mean_head_loss
from ml.training.frozen import balanced_class_weights, embed, peak_rss_bytes, read_split


def tune(args):
    started = perf_counter()
    if args.output.exists() or args.steps < 1:
        raise ValueError("use a new run directory and positive steps")
    split, data = read_split(args.split)
    if split["focus"] != list(FOCUS):
        raise ValueError("expected focused size and delivery data")
    torch.manual_seed(args.seed)
    tokenizer, model, config = load_bundle(args.base)
    model.requires_grad_(False)
    for head in FOCUS:
        model.heads[head].requires_grad_(True)
    train, skipped = data["train"]
    validation, val_skipped = data["validation"]
    with torch.no_grad():
        features = embed(model, tokenizer, train, config["batch_size"], config["max_length"])
        validation_features = embed(model, tokenizer, validation, config["batch_size"], config["max_length"])
        old_logits = model.classify(validation_features)

    parameters = [parameter for head in FOCUS for parameter in model.heads[head].parameters()]
    optimizer = torch.optim.AdamW(parameters, lr=9e-4, weight_decay=0.01)
    targets = {head: values for head, values in encode_targets(train).items() if head in FOCUS}
    weights = balanced_class_weights(targets)
    shuffle = torch.Generator().manual_seed(args.seed)
    losses = []
    model.dropout.train()
    while len(losses) < args.steps:
        for indices in torch.randperm(len(features), generator=shuffle).split(8):
            batch_targets = {head: values[indices] for head, values in targets.items()}
            terms = masked_losses(model.classify(features[indices]), batch_targets, weights)
            if not terms:
                continue
            loss = mean_head_loss(terms)
            if not torch.isfinite(loss):
                raise ValueError("nonfinite focused training loss")
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            optimizer.step()
            losses.append(loss.item())
            if len(losses) == args.steps:
                break

    model.eval()
    with torch.no_grad():
        predicted = model.classify(validation_features)
        for head in old_logits.keys() - set(FOCUS):
            torch.testing.assert_close(predicted[head], old_logits[head], atol=0, rtol=0)
        validation_targets = {head: values for head, values in encode_targets(validation).items() if head in FOCUS}
        terms = masked_losses(predicted, validation_targets)
        validation_report = {head: {"labels": n, "loss": value.item() / n}
                             for head, (value, n) in terms.items()}

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
        stage = Path(temp) / "run"
        stage.mkdir()
        save_file(model.heads.state_dict(), stage / "heads.safetensors")
        model.heads.load_state_dict(load_file(stage / "heads.safetensors"))
        with torch.no_grad():
            restored = model.classify(validation_features)
        for head, expected in predicted.items():
            torch.testing.assert_close(restored[head], expected, atol=0, rtol=0)
        run = json.loads((args.base / "manifest.json").read_text(encoding="utf-8"))
        if model.encoder_layers:
            shutil.copyfile(args.base / "encoder_tail.safetensors", stage / "encoder_tail.safetensors")
            if file_hash(stage / "encoder_tail.safetensors") != run["encoder_tail_sha256"]:
                raise ValueError("encoder tail changed")
        run.update(
            checkpoint_sha256=file_hash(stage / "heads.safetensors"),
            checkpoint_reload_verified=True,
            split_sha256=split["split_sha256"],
            used_file_sha256={part: split["splits"][part]["sha256"] for part in ("train", "validation")},
            focused_training={
                "heads": list(FOCUS), "encoder_frozen": True, "steps": args.steps, "seed": args.seed,
                "variant": split["variant"], "base_manifest_sha256": file_hash(args.base / "manifest.json"),
                "other_heads_logits_exact": True, "learning_rate": 9e-4,
            },
            data={"train": {"used": len(train), "skipped": skipped},
                  "validation": {"used": len(validation), "skipped": val_skipped}},
            train_step_losses=losses,
            validation={"loss": sum(row["loss"] for row in validation_report.values()) / len(validation_report),
                        "heads": validation_report},
            timing_seconds=perf_counter() - started,
            peak_rss_bytes=peak_rss_bytes(),
        )
        (stage / "manifest.json").write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
        stage.rename(args.output)
    print(split["variant"], args.steps, "steps, loss", round(run["validation"]["loss"], 4),
          "time", round(run["timing_seconds"], 2), "s, reload OK")


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("split", "base", "output"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--steps", type=int, default=160)
    cli.add_argument("--seed", type=int, default=42)
    tune(cli.parse_args(argv))


if __name__ == "__main__":
    main()
