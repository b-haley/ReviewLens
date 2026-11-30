import shutil
from pathlib import Path

import pytest

from reviewlens.domain.enums import Marketplace
from reviewlens.ui.service import AnalysisRequest, analyze_request


@pytest.fixture
def desktop_root(config_root: Path) -> Path:
    source = Path(__file__).resolve().parents[1] / "fixtures"
    shutil.copytree(source, config_root / "tests/fixtures")
    return config_root


@pytest.mark.asyncio
@pytest.mark.parametrize(("market", "query"), [(Marketplace.WB, "headphones"), (Marketplace.OZON, "speakers")])
async def test_desktop_collects_both_sources(desktop_root: Path, market: Marketplace, query: str) -> None:
    result = await analyze_request(desktop_root, AnalysisRequest(market, query, False, 1, 10))
    card, = result.cards
    assert card.reviews == 4
    assert card.result.unknown_reviews == 1
    assert [group.sample_size for group in card.result.groups] == [2, 1]
    assert card.result.score is None


@pytest.mark.asyncio
async def test_desktop_showcase(desktop_root: Path) -> None:
    result = await analyze_request(desktop_root, AnalysisRequest(Marketplace.WB, "headphones", False, 1, 60, True))
    card, = result.cards
    assert card.reviews == 60
    assert card.result.score is not None and card.result.score > 80


@pytest.mark.asyncio
async def test_desktop_limits_and_url(desktop_root: Path) -> None:
    with pytest.raises(ValueError):
        await analyze_request(desktop_root, AnalysisRequest(Marketplace.WB, "headphones", False, 0, 1))
    result = await analyze_request(desktop_root, AnalysisRequest(
        Marketplace.OZON, "https://www.ozon.ru/product/demo-speaker-930002/", True, 1, 2,
    ))
    assert result.cards[0].reviews == 2
