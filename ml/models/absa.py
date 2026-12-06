"""Frozen ModernBERT with seven ABSA heads and partial-label loss."""

import hashlib
from pathlib import Path

import torch
from torch import nn
from torch.nn import functional as F
from transformers import AutoModel, AutoTokenizer

from ml.datasets.validator import LABEL_VALUES

BASE_MODEL = "deepvk/RuModernBERT-small"
BASE_REVISION = "cdfe49388e1f5261c69e4b1c8c41fa9e60b9ebef"
BASE_SHA256 = {
    "config.json": "d4f8f0dfbd06ed043f375bc6a6e02fb152498801061039d60b02a0ee7ac6f85b",
    "model.safetensors": "158fd01b16ad1d8dfd9bb7c3cf5efd3ac1dd99ef52544e3d524cfbc2de29d230",
    "tokenizer.json": "a648622822a938fca174540ec4bf7753541cb4130aaf52b120b186d33fae6ee6",
    "tokenizer_config.json": "3abfa4d377bae0c112d08dc02d7705657704da4484dbb661e9a35c5155b8febc",
    "special_tokens_map.json": "2ea3c1eb27baf06d75115d453c067c1832d7101a97243b298a4af8d59c916d62",
}
BINARY_HEAD = "contains_negative"
MISSING = -1


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_base(model_dir: Path):
    for filename, expected in BASE_SHA256.items():
        if file_hash(model_dir / filename) != expected:
            raise ValueError(f"{filename} does not match the pinned RuModernBERT revision")
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True, trust_remote_code=False)
    encoder = AutoModel.from_pretrained(
        model_dir, local_files_only=True, trust_remote_code=False, use_safetensors=True,
        attn_implementation="sdpa", reference_compile=False,
    )
    return tokenizer, encoder


class FrozenABSA(nn.Module):
    def __init__(self, encoder: nn.Module, dropout: float = 0.1, *, encoder_layers: int = 0) -> None:
        super().__init__()
        self.encoder = encoder.requires_grad_(False)
        if encoder_layers < 0 or (encoder_layers and encoder_layers > len(encoder.layers)):
            raise ValueError("invalid number of trainable encoder layers")
        self.encoder_layers = encoder_layers
        if encoder_layers:
            for layer in self.encoder.layers[-encoder_layers:]:
                layer.requires_grad_(True)
        self.dropout = nn.Dropout(dropout)
        self.heads = nn.ModuleDict({
            head: nn.Linear(encoder.config.hidden_size, 1 if head == BINARY_HEAD else len(values))
            for head, values in LABEL_VALUES.items()
        })
        self.train()

    def train(self, mode: bool = True):
        super().train(mode)
        self.encoder.eval()
        if self.encoder_layers:
            for layer in self.encoder.layers[-self.encoder_layers:]:
                layer.train(mode)
        return self

    def encode(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> torch.Tensor:
        with torch.set_grad_enabled(torch.is_grad_enabled() and bool(self.encoder_layers)):
            states = self.encoder(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state
        mask = attention_mask.to(torch.bool).unsqueeze(-1)
        return states.masked_fill(~mask, 0).sum(dim=1) / mask.sum(dim=1).clamp_min(1)

    def classify(self, features: torch.Tensor) -> dict[str, torch.Tensor]:
        features = self.dropout(features)
        return {head: layer(features) for head, layer in self.heads.items()}

    def score_batch(self, batch: torch.Tensor) -> dict[str, torch.Tensor]:
        if self.encoder_layers:
            return self(batch[:, 0], batch[:, 1])
        return self.classify(batch)

    def checkpoint_modules(self) -> dict[str, nn.Module]:
        modules = {"heads.safetensors": self.heads}
        if self.encoder_layers:
            modules["encoder_tail.safetensors"] = self.encoder.layers[-self.encoder_layers:]
        return modules

    def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> dict[str, torch.Tensor]:
        return self.classify(self.encode(input_ids, attention_mask))


def encode_targets(records: list[dict]) -> dict[str, torch.Tensor]:
    targets = {}
    for head, classes in LABEL_VALUES.items():
        labels = [record.get("labels", {}).get(head) for record in records]
        if head == BINARY_HEAD:
            indices = [MISSING if value is None else int(value) for value in labels]
        else:
            indices = [MISSING if value is None else classes.index(value) for value in labels]
        targets[head] = torch.tensor(indices, dtype=torch.long)
    return targets


def masked_losses(logits: dict[str, torch.Tensor], targets: dict[str, torch.Tensor], class_weights=None):
    """Return summed losses and counts for heads with at least one known label."""
    losses = {}
    for head, labels in targets.items():
        keep = labels != MISSING
        count = int(keep.sum())
        if not count:
            continue
        scores, known = logits[head][keep], labels[keep]
        weights = None if class_weights is None else class_weights[head]
        if head == BINARY_HEAD:
            loss = F.binary_cross_entropy_with_logits(
                scores.squeeze(-1), known.to(scores.dtype), reduction="sum",
                weight=weights[known] if weights is not None else None,
            )
        else:
            loss = F.cross_entropy(scores, known, weight=weights, reduction="sum")
        losses[head] = loss, count
    return losses


def mean_head_loss(losses) -> torch.Tensor:
    return torch.stack([loss / count for loss, count in losses.values()]).mean()
