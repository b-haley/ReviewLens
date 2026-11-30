from dataclasses import replace
from uuid import uuid4

import pytest

from reviewlens.domain.entities.card import Card
from reviewlens.domain.entities.job import JobSpec
from reviewlens.domain.entities.product_group import ProductGroup
from reviewlens.domain.entities.review import ReviewRevision
from reviewlens.domain.entities.run import Run
from reviewlens.domain.entities.snapshot import Snapshot
from reviewlens.domain.entities.variant import Variant
from reviewlens.domain.enums import (
    AnalysisProfile,
    CacheMode,
    CardSort,
    GroupingStatus,
    InputType,
    Marketplace,
    ReviewSort,
    RunStatus,
)
from reviewlens.domain.exceptions import DomainError
from reviewlens.domain.value_objects import CardIdentity, JobLimits


def test_job_limits() -> None:
    spec = JobSpec((Marketplace.WB,), InputType.QUERY, "test", 10, 200, 30,
                   CardSort.RELEVANCE, ReviewSort.NEWEST, AnalysisProfile.STANDARD, CacheMode.AUTO)
    limits = JobLimits(100, 5000)
    spec.validate(limits)
    with pytest.raises(DomainError):
        replace(spec, min_reviews=201).validate(limits)
    with pytest.raises(DomainError):
        replace(spec, marketplaces=(Marketplace.WB, Marketplace.OZON),
                input_type=InputType.PRODUCT_URL).validate(limits)


def test_run_state_machine() -> None:
    pending = Run(uuid4(), 1, "test", "digest")
    running = pending.transition(RunStatus.RUNNING)
    complete = running.transition(RunStatus.COMPLETED)
    assert pending.status == RunStatus.PENDING
    assert running.started_at is not None and complete.finished_at is not None
    with pytest.raises(DomainError):
        complete.transition(RunStatus.RUNNING)


def test_group_membership() -> None:
    card = Card(CardIdentity(Marketplace.WB, "1"), "Synthetic", "")
    variant = Variant(Marketplace.WB, "2", card.id, "Synthetic")
    group = ProductGroup(card.id, uuid4(), "model", (variant.id,), GroupingStatus.CONFIRMED, 1)
    group.validate_membership(card, (variant,))
    with pytest.raises(DomainError):
        group.validate_membership(card, (replace(variant, marketplace=Marketplace.OZON),))


def test_review_rating_and_snapshot_uniqueness() -> None:
    with pytest.raises(DomainError):
        ReviewRevision(uuid4(), 1, uuid4(), "hash", "test", rating=6)
    revision = uuid4()
    with pytest.raises(DomainError):
        Snapshot(uuid4(), uuid4(), (revision, revision), ReviewSort.NEWEST, "hash")
