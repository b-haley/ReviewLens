"""Classify UTF-8 review text with a local ReviewLens ABSA bundle."""

import argparse
import json
import sys
from pathlib import Path

import torch
from safetensors.torch import load_file
from torch import nn

from ml.datasets.validator import LABEL_VALUES, SCHEMA_VERSION
from ml.models.absa import (
    BASE_MODEL,
    BASE_REVISION,
    BASE_SHA256,
    FrozenABSA,
    file_hash,
    load_base,
)
from ml.models.delivery import ABSENT, CascadedABSA, delivery_indices


class DeliveryAdvisory(nn.Module):
    def __init__(self, hidden_size, threshold):
        super().__init__()
        self.alternative = nn.Linear(hidden_size, len(LABEL_VALUES["delivery"]))
        self.mention = nn.Linear(hidden_size, 1)
        self.threshold = threshold

    def forward(self, features, primary):
        alternative = self.alternative(features)
        mention = self.mention(features).squeeze(-1)
        if not torch.isfinite(alternative).all() or not torch.isfinite(mention).all():
            raise ValueError("model returned nonfinite delivery advisory")
        disputed = (primary != ABSENT) & (alternative.argmax(dim=-1) != primary)
        return disputed & (mention.sigmoid() < self.threshold)


def load_bundle(directory: Path):
    run = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    config = run["config"]
    layers = config.get("encoder_layers", 0)
    if (run["checkpoint_version"] != 1 or run["schema_version"] != SCHEMA_VERSION
            or run["labels"] != {head: list(classes) for head, classes in LABEL_VALUES.items()}
            or run["binary_positive_logit"] != {"contains_negative": True}
            or run["base"] != {"name": BASE_MODEL, "revision": BASE_REVISION, "sha256": BASE_SHA256}
            or type(layers) is not int or layers not in (0, 2)):
        raise ValueError("incompatible model bundle")
    expected = {"heads.safetensors": run["checkpoint_sha256"]}
    cascade = run.get("delivery_cascade")
    if cascade is not None:
        threshold = cascade["threshold"]
        if type(threshold) not in (int, float) or not 0 < threshold < 1:
            raise ValueError("invalid delivery mention threshold")
        expected["delivery_cascade.safetensors"] = cascade["sha256"]
    advisory = run.get("delivery_advisory")
    if advisory is not None:
        advisory_threshold = advisory["threshold"]
        if cascade is not None or type(advisory_threshold) not in (int, float) or not 0 < advisory_threshold < 1:
            raise ValueError("invalid delivery advisory")
        expected["delivery_advisory.safetensors"] = advisory["sha256"]
    if layers:
        expected["encoder_tail.safetensors"] = run["encoder_tail_sha256"]
    for filename, digest in expected.items():
        if file_hash(directory / filename) != digest:
            raise ValueError(f"model file checksum mismatch: {filename}")
    torch.set_num_threads(config["threads"])
    tokenizer, encoder = load_base(directory / "base")
    model = (FrozenABSA(encoder, encoder_layers=layers) if cascade is None
             else CascadedABSA(encoder, layers, threshold)).eval()
    for filename, module in model.checkpoint_modules().items():
        module.load_state_dict(load_file(directory / filename))
    if cascade is not None:
        model.delivery_cascade.load_state_dict(load_file(directory / "delivery_cascade.safetensors"))
    if advisory is not None:
        model.delivery_advisory = DeliveryAdvisory(encoder.config.hidden_size, advisory_threshold).eval()
        model.delivery_advisory.load_state_dict(load_file(directory / "delivery_advisory.safetensors"))
    return tokenizer, model, config


@torch.inference_mode()
def classify_batch(texts, tokenizer, model, max_length):
    raw_ids = tokenizer(texts, truncation=False, verbose=False).input_ids
    batch = tokenizer(texts, padding=True, truncation=True, max_length=max_length, return_tensors="pt")
    features = model.encode(batch.input_ids, batch.attention_mask)
    logits = model.classify(features)
    if not all(torch.isfinite(values).all() for values in logits.values()):
        raise ValueError("model returned nonfinite logits")
    delivery = delivery_indices(logits["delivery"], getattr(model, "delivery_threshold", None))
    advisory = getattr(model, "delivery_advisory", None)
    disputed = advisory(features, delivery).tolist() if advisory is not None else [False] * len(texts)
    return [
        _prediction(logits, model, index, delivery[index].item(), len(ids) > max_length, disputed[index])
        for index, ids in enumerate(raw_ids)
    ]


def _prediction(logits, model, row, delivery_index, truncated, disputed):
    labels = {}
    scores = {}
    for head, classes in LABEL_VALUES.items():
        if head == "contains_negative":
            score = logits[head][row, 0].sigmoid().item()
            labels[head] = score >= 0.5
            scores[head] = {"true": score, "false": 1 - score}
        else:
            probabilities = logits[head][row].softmax(dim=0)
            index = delivery_index if head == "delivery" else probabilities.argmax().item()
            labels[head] = classes[index]
            scores[head] = dict(zip(classes, probabilities.tolist(), strict=True))
    uncertain = []
    for head, values in scores.items():
        best, second = sorted(values.values(), reverse=True)[:2]
        if best - second < 0.15 or (head == "delivery" and disputed):
            uncertain.append(head)
    result = {
        "status": "scored", "truncated": truncated,
        "labels": labels, "scores": scores, "uncertain": uncertain,
    }
    if isinstance(model, CascadedABSA):
        result["delivery_gate"] = {
            "mention_probability": 1 - scores["delivery"]["not_mentioned"],
            "threshold": model.delivery_threshold,
        }
    return result


def classify(text, tokenizer, model, max_length):
    if not text.strip():
        return {"status": "empty_text", "labels": {}, "scores": {}, "uncertain": []}
    return classify_batch([text], tokenizer, model, max_length)[0]


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("bundle", type=Path)
    cli.add_argument("review", type=Path, help="UTF-8 text file containing one review")
    cli.add_argument("--jsonl", action="store_true", help="read objects with id and text; emit JSONL")
    args = cli.parse_args(argv)
    try:
        tokenizer, model, config = load_bundle(args.bundle)
        max_length = config["max_length"]
        if args.jsonl:
            with args.review.open(encoding="utf-8-sig") as stream:
                for number, line in enumerate(stream, 1):
                    try:
                        row = json.loads(line)
                        review_id, text = row["id"], row["text"]
                        if not isinstance(review_id, str) or not isinstance(text, str):
                            raise TypeError("id and text must be strings")
                    except (KeyError, TypeError, ValueError) as exc:
                        raise ValueError(f"invalid input JSONL line {number}") from exc
                    result = {"id": review_id, **classify(text, tokenizer, model, max_length)}
                    print(json.dumps(result, ensure_ascii=True, allow_nan=False))
        else:
            text = args.review.read_text(encoding="utf-8-sig")
            print(json.dumps(classify(text, tokenizer, model, max_length), ensure_ascii=True,
                             indent=2, allow_nan=False))
    except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
        print(f"Inference failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
