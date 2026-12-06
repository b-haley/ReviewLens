"""A delivery-mention gate followed by conditional sentiment."""

import torch
from torch import nn
from torch.nn import functional as F

from ml.datasets.validator import LABEL_VALUES
from ml.models.absa import FrozenABSA

CLASSES = LABEL_VALUES["delivery"]
ABSENT = CLASSES.index("not_mentioned")


class DeliveryCascade(nn.Module):
    def __init__(self, hidden_size):
        super().__init__()
        self.mention = nn.Linear(hidden_size, 1)
        self.polarity = nn.Linear(hidden_size, ABSENT)

    def components(self, features):
        return self.mention(features).squeeze(-1), self.polarity(features)

    def forward(self, features):
        gate, polarity = self.components(features)
        mentioned = F.logsigmoid(gate).unsqueeze(-1) + polarity.log_softmax(dim=-1)
        return torch.cat((mentioned, F.logsigmoid(-gate).unsqueeze(-1)), dim=-1)


def delivery_indices(logits, threshold=None):
    if threshold is None:
        return logits.argmax(dim=-1)
    mentioned = (1 - logits.softmax(dim=-1)[..., ABSENT]) >= threshold
    return torch.where(mentioned, logits[..., :ABSENT].argmax(dim=-1), ABSENT)


class CascadedABSA(FrozenABSA):
    def __init__(self, encoder, encoder_layers, threshold):
        super().__init__(encoder, encoder_layers=encoder_layers)
        self.delivery_cascade = DeliveryCascade(encoder.config.hidden_size)
        self.delivery_threshold = threshold

    def classify(self, features):
        logits = super().classify(features)
        logits["delivery"] = self.delivery_cascade(features)
        return logits
