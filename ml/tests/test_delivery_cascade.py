import math

import torch

from ml.models.delivery import ABSENT, DeliveryCascade, delivery_indices


def test_cascade_separates_mention_threshold_from_polarity():
    cascade = DeliveryCascade(2)
    with torch.no_grad():
        cascade.mention.weight.zero_()
        cascade.mention.bias.fill_(math.log(0.6 / 0.4))
        cascade.polarity.weight.zero_()
        cascade.polarity.bias.zero_()
    logits = cascade(torch.zeros((2, 2)))
    probabilities = logits.exp()
    torch.testing.assert_close(probabilities.sum(1), torch.ones(2))
    torch.testing.assert_close(probabilities[:, ABSENT], torch.full((2,), 0.4))
    assert delivery_indices(logits, 0.50).tolist() == [0, 0]
    assert delivery_indices(logits, 0.65).tolist() == [ABSENT, ABSENT]
    assert delivery_indices(logits).tolist() == [ABSENT, ABSENT]
