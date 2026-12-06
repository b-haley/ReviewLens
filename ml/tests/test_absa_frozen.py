from types import SimpleNamespace

import pytest
import torch
from torch import nn
from torch.nn import functional as F

from ml.models.absa import FrozenABSA, encode_targets, masked_losses, mean_head_loss


class TinyEncoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.config = SimpleNamespace(hidden_size=3)
        self.embeddings = nn.Embedding(10, 3)

    def forward(self, input_ids, attention_mask):
        return SimpleNamespace(last_hidden_state=self.embeddings(input_ids))


def test_shapes_pooling_and_backward():
    model = FrozenABSA(TinyEncoder(), dropout=0)
    model.train()
    assert model.heads.training and not model.encoder.training
    ids = torch.tensor([[2, 1, 0], [3, 0, 0], [0, 0, 0]])
    mask = (ids != 0).long()
    pooled = model.encode(ids, mask)
    with torch.no_grad():
        assert torch.allclose(pooled[0], model.encoder.embeddings(ids[0, :2]).mean(0))
        assert torch.equal(pooled[2], torch.zeros(3))
    assert not pooled.requires_grad
    logits = model(ids, mask)
    assert {head: tuple(scores.shape) for head, scores in logits.items()} == {
        "sentiment": (3, 4), "contains_negative": (3, 1), "quality": (3, 5),
        "size": (3, 6), "completeness": (3, 6), "delivery": (3, 5), "packaging": (3, 5),
    }
    targets = encode_targets([
        {"labels": {"sentiment": "negative", "contains_negative": True}},
        {"labels": {"sentiment": None, "contains_negative": False, "quality": "not_mentioned"}},
        {},
    ])
    for scores in logits.values():
        scores.retain_grad()
    losses = masked_losses(logits, targets)
    assert {head: count for head, (_, count) in losses.items()} == {
        "sentiment": 1, "contains_negative": 2, "quality": 1,
    }
    expected_bce = F.binary_cross_entropy_with_logits(
        logits["contains_negative"][:2, 0], torch.tensor([1.0, 0.0]),
    )
    expected_ce = F.cross_entropy(logits["sentiment"][:1], torch.tensor([1]))
    expected_quality = F.cross_entropy(logits["quality"][1:2], torch.tensor([4]))
    loss = mean_head_loss(losses)
    assert loss.item() == pytest.approx((expected_bce + expected_ce + expected_quality).item() / 3)
    loss.backward()
    assert not logits["sentiment"].grad[1:].any()
    assert not logits["quality"].grad[[0, 2]].any()
    assert not logits["contains_negative"].grad[2].any()
    assert logits["size"].grad is None
    assert all(not parameter.requires_grad and parameter.grad is None for parameter in model.encoder.parameters())
    assert all(parameter.grad is None for parameter in model.heads["packaging"].parameters())


def test_no_labels_produces_no_loss():
    model = FrozenABSA(TinyEncoder())
    logits = model(torch.tensor([[1]]), torch.tensor([[1]]))
    assert masked_losses(logits, encode_targets([{}])) == {}


def test_partial_encoder_updates_only_final_two_layers():
    class LayeredEncoder(TinyEncoder):
        def __init__(self):
            super().__init__()
            self.layers = nn.ModuleList(nn.Linear(3, 3) for _ in range(3))

        def forward(self, input_ids, attention_mask):
            hidden = self.embeddings(input_ids)
            for layer in self.layers:
                hidden = layer(hidden)
            return SimpleNamespace(last_hidden_state=hidden)

    encoder = LayeredEncoder()
    model = FrozenABSA(encoder, encoder_layers=2).train()
    logits = model.score_batch(torch.tensor([[[1, 2], [1, 1]]]))
    logits["sentiment"].sum().backward()
    assert [layer.training for layer in encoder.layers] == [False, True, True]
    assert encoder.embeddings.weight.grad is None
    assert encoder.layers[0].weight.grad is None
    assert all(layer.weight.grad is not None for layer in encoder.layers[1:])
    assert len(model.checkpoint_modules()["encoder_tail.safetensors"]) == 2
    model.eval()
    assert not any(layer.training for layer in encoder.layers)
