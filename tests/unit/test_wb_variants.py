from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from bs4 import BeautifulSoup

from reviewlens.domain.enums import Marketplace
from reviewlens.marketplaces.live import dom_pool
from reviewlens.marketplaces.live.contracts import ContractError
from reviewlens.marketplaces.live.transport import LiveConfig
from reviewlens.marketplaces.live.wb_fast import ITEM
from reviewlens.marketplaces.live.wb_variants import (
    ACTIVE,
    ReviewVariant,
    choose_variant,
    selector,
    variants_on_page,
)


async def test_variant_options_require_a_wb_image_and_sku():
    page = Mock()
    page.locator.return_value.evaluate_all = AsyncMock(return_value=[
        {"title": "Синий", "alt": "", "image": "https://basket-01.wbbasket.ru/vol1/part2/42/images/c246x328/1.webp"},
        {"title": "Дубликат", "alt": "", "image": "https://basket-02.wbbasket.ru/vol1/part2/42/images/c246x328/1.webp"},
        {"title": "Красный", "alt": "", "image": "https://foreign.test/44/images/c246x328/1.webp"},
        {"title": "", "alt": "Product image", "image": "https://basket-01.wbbasket.ru/vol1/part2/45/images/c246x328/1.webp"},
    ])
    assert [(item.sku, item.title) for item in await variants_on_page(page)] == [(42, "Синий"), (45, "Нет описания")]


def test_aggregate_wb_swatch_is_not_an_individual_variant():
    html = """<div class="swiper-wrapper">
        <div class="swiper-slide"><div class="feedbacksColorsItem--Lb7LN isAll--fGF5V isActive--fGLwD">
            <img data-src-pb="https://basket-15.wbbasket.ru/vol2282/part228248/228248354/images/c246x328/1.webp">
            <img data-src-pb="https://basket-15.wbbasket.ru/vol2282/part228252/228252852/images/c246x328/1.webp">
            <p>Все</p>
        </div></div>
        <div class="swiper-slide"><div class="feedbacksColorsItem--Lb7LN">
            <img data-src-pb="https://basket-15.wbbasket.ru/vol2282/part228248/228248354/images/c246x328/1.webp">
            <p>темно-синий</p>
        </div></div>
    </div>"""
    page = BeautifulSoup(html, "html.parser")
    assert [node.get_text(strip=True) for node in page.select(selector(None))] == ["Все"]
    assert [node.get_text(strip=True) for node in page.select(selector(228248354))] == ["темно-синий"]
    assert not page.select(selector(228248354) + ACTIVE)


async def test_variant_click_waits_for_active_filter_and_changed_rows():
    target = Mock(count=AsyncMock(return_value=1), click=AsyncMock())
    active = Mock(count=AsyncMock(side_effect=[0, 1, 1]))
    reviews = Mock(evaluate_all=AsyncMock(side_effect=[["old"], ["old"], ["new"], ["new"]]))
    page = SimpleNamespace(locator={selector(42): target, selector(42) + ACTIVE: active, ITEM: reviews}.__getitem__)
    await choose_variant(page, 42, guard=lambda: None, timeout=3)
    target.click.assert_awaited_once()
    assert reviews.evaluate_all.await_count == 4


async def test_variant_does_not_accept_the_old_review_list():
    target = Mock(count=AsyncMock(return_value=1), click=AsyncMock())
    active = Mock(count=AsyncMock(side_effect=[0, 1]))
    reviews = Mock(evaluate_all=AsyncMock(return_value=["old"]))
    page = SimpleNamespace(locator={selector(42): target, selector(42) + ACTIVE: active, ITEM: reviews}.__getitem__)
    with pytest.raises(ContractError, match="не подтвердил"):
        await choose_variant(page, 42, guard=lambda: None, timeout=.1)


async def test_selected_variant_photo_replaces_pool_photo(config_root, monkeypatch):
    photo = "https://basket-01.wbbasket.ru/vol1/part2/43/images/c246x328/1.webp"
    variant = ReviewVariant(43, "Синий", photo)

    async def browser(_self, url, _match, **kwargs):
        return await kwargs["dom_session"](SimpleNamespace(url=url), lambda: None)

    async def render(*args, variant_sku, **kwargs):
        assert variant_sku == 43
        return {"product_metadata": {"image_url": "old-photo", "title": "Товар"}, "count": 1,
                "scope": "wb_variant", "stop_reason": "requested_limit"}

    monkeypatch.setattr(dom_pool.Transport, "browser", browser)
    monkeypatch.setattr(dom_pool, "collect_rendered", render)
    monkeypatch.setattr(dom_pool, "save_snapshot", lambda root, snapshot: root / "snapshot.json")
    snapshot = await dom_pool.collect_pool(
        config_root, LiveConfig.load(config_root), Marketplace.WB, 42, "42", None,
        lambda _: None, prepare=AsyncMock(return_value=(variant, 1)),
    )
    assert snapshot["product_metadata"] == {"image_url": photo, "title": "Товар"}


def test_variant_picker_adapts_to_the_available_width(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from reviewlens.ui.variant_picker import VariantPicker

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    picker = VariantPicker()
    monkeypatch.setattr(picker, "_thumbnail", lambda *args: None)
    variants = [ReviewVariant(sku, str(sku), "") for sku in (43, 44, 45)]
    picker.resize(600, 100)
    picker.show()
    picker.set_variants(variants)
    app.processEvents()
    assert picker.grid.itemAtPosition(0, 3).widget().text() == "45"
    assert picker.grid.itemAtPosition(0, 0).widget().text() == "Все"
    picker.resize(315, 100)
    picker.set_compact()
    app.processEvents()
    picker.grid.itemAtPosition(1, 0).widget().click()
    assert picker.selected_sku() == 44
    picker.set_variants(variants)
    app.processEvents()
    assert picker.selected_sku() == 44
    assert sum(button.text() == "Все" for button in picker.buttons.buttons()) == 1
    picker.close()


def test_variant_view_stays_visible_when_options_arrive(config_root, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from reviewlens.ui.app import MainWindow

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    window = MainWindow(config_root)
    monkeypatch.setattr(window.variants, "_thumbnail", lambda *args: None)
    window.resize(1150, 760)
    window.show()
    app.processEvents()
    try:
        for values in ([ReviewVariant(sku, str(sku), "") for sku in range(42, 49)], ()):
            window.variants.set_variants(values)
            app.processEvents()
            first = window.variants.grid.itemAtPosition(0, 0).widget()
            assert window.variant_view.viewport().height() >= first.height()
            assert not first.visibleRegion().isEmpty()
        window.compact_analysis_layout()
        window.variants.set_variants([ReviewVariant(42, "Синий", "")])
        app.processEvents()
        first = window.variants.grid.itemAtPosition(0, 0).widget()
        assert not first.visibleRegion().isEmpty()
    finally:
        window.close()


def test_variant_grid_limits_each_row_and_separates_photo_and_caption(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from reviewlens.ui.variant_picker import VariantPicker

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    picker = VariantPicker()
    monkeypatch.setattr(picker, "_thumbnail", lambda *args: None)
    picker.resize(1500, 400)
    picker.show()
    long_title = "Молочный с контрастным принтом " + "СверхдлинныйАртикулБезПробелов" * 3
    picker.set_variants([ReviewVariant(sku, long_title, "") for sku in range(10, 20)])
    app.processEvents()
    try:
        assert picker.grid.itemAtPosition(0, 7) is not None
        assert picker.grid.itemAtPosition(0, 8) is None
        assert picker.grid.itemAtPosition(1, 0) is not None
        card = picker.grid.itemAtPosition(0, 1).widget()
        assert card.height() > card.width()
        assert card.photo.geometry().bottom() < card.caption.geometry().top()
        assert card.caption.wordWrap()
        assert card.caption.document.size().height() <= card.caption.height()
        assert card.caption.geometry().bottom() < card.height()
        assert card.caption.geometry().right() < card.width()
    finally:
        picker.close()


def test_single_variant_shows_product_photo_on_all_and_note_on_right(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from reviewlens.ui.variant_picker import VariantPicker

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    picker = VariantPicker()
    thumbnail = Mock()
    monkeypatch.setattr(picker, "_thumbnail", thumbnail)
    picker.resize(420, 200)
    picker.show()
    try:
        image = 'https://basket-01.wbbasket.ru/main.webp'
        picker.set_variants([ReviewVariant(42, "Синий", "other")], image)
        app.processEvents()
        all_card = picker.grid.itemAtPosition(0, 0).widget()
        note = picker.grid.itemAtPosition(0, 1).widget()
        thumbnail.assert_called_once_with(image, all_card, picker.generation)
        assert all_card.text() == 'Все' and picker.selected_sku() is None
        assert len(picker.buttons.buttons()) == 1
        assert note.isVisible() and note.x() > all_card.geometry().right()
        assert note.text() == 'В карточке товара доступен только 1 вариант'
    finally:
        picker.close()
