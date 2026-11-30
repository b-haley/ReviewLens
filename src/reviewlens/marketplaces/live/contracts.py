"""Strict, deliberately conservative parsers for undocumented storefront JSON."""
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlencode, urlsplit

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from reviewlens.domain.enums import Marketplace
from reviewlens.marketplaces.ozon.identity import parse_product_url as ozon_id
from reviewlens.marketplaces.wb.identity import parse_product_url as wb_id


class LiveError(RuntimeError):
    """Safe user-facing error (never contains raw response or secrets)."""


class ContractError(LiveError):
    pass


class AccessDenied(LiveError):
    pass


class RateLimited(LiveError):
    pass


class TemporaryFailure(LiveError):
    pass


class LiveModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Product(LiveModel):
    marketplace: Marketplace
    sku: int = Field(gt=0)
    title: str = Field(min_length=1)
    path: str
    pool: int | None = None
    feedback_path: str | None = None
    brand: str | None = None
    total: int | None = Field(default=None, ge=0)


class RawReview(LiveModel):
    id: str = Field(min_length=1, max_length=250)
    sku: int | None = Field(default=None, gt=0)
    rating: int = Field(ge=1, le=5)
    published_at: AwareDatetime
    text: str | None = None
    photo_count: int | None = Field(default=None, ge=0)


class Batch(LiveModel):
    product: Product
    reviews: tuple[RawReview, ...]
    transport: str
    collected_at: AwareDatetime
    exhausted: bool = False
    stop_reason: str
    unattributed: int = 0
    other_sku: int = 0
    captcha_presentations: int = 0


@dataclass(frozen=True)
class ReviewPage:
    reviews: tuple[RawReview, ...]
    next_path: str | None = None
    exhausted: bool = False


def positive(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 19:
        return int(value) or None
    return None


def wb_feedback_path(value: str, sku: int) -> str | None:
    """Accept only the known storefront route, not an arbitrary supplied URL."""
    if not isinstance(value, str):
        return None
    url = urlsplit(value)
    if url.netloc and (url.scheme != "https" or url.netloc not in {"www.wildberries.ru", "wildberries.ru"}):
        return None
    if url.scheme and not url.netloc:
        return None
    if url.path.rstrip("/") != f"/catalog/{sku}/feedbacks" or url.fragment:
        return None
    ids = parse_qs(url.query).get("imtId", [])
    if len(ids) != 1 or positive(ids[0]) is None:
        return None
    return f"/catalog/{sku}/feedbacks?" + urlencode({"imtId": int(ids[0])})


def parse_input(market: Marketplace, value: str) -> tuple[Marketplace, int | None, str]:
    value = value.strip()
    if not value or len(value) > 2048:
        raise LiveError("Введите ссылку, артикул или запрос")
    if "://" in value:
        url = urlsplit(value)
        if url.scheme != "https":
            raise LiveError("Поддерживаются только HTTPS-ссылки")
        if url.netloc in {"www.wildberries.ru", "wildberries.ru"}:
            match = re.fullmatch(r"/catalog/([0-9]+)/feedbacks/?", url.path)
            if match:
                sku = positive(match.group(1))
                path = wb_feedback_path(value, sku) if sku is not None else None
                if path is None or sku is None:
                    raise LiveError("Некорректная ссылка WB на отзывы: требуется imtId")
                return Marketplace.WB, sku, path
            return Marketplace.WB, wb_id(value), url.path
        if url.netloc in {"www.ozon.ru", "ozon.ru"}:
            return Marketplace.OZON, ozon_id(value), url.path
        raise LiveError("Поддерживаются только прямые HTTPS-ссылки WB и Ozon")
    if value.isascii() and value.isdecimal():
        sku = positive(value)
        if sku is None:
            raise LiveError("Некорректный артикул")
        return market, sku, product_path(market, sku)
    return market, None, value


def product_path(market: Marketplace, sku: int) -> str:
    return f"/catalog/{sku}/detail.aspx" if market == Marketplace.WB else f"/product/{sku}/"


def object_list(value: object) -> list[dict]:
    if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
        raise ContractError("Неизвестный формат списка API")
    return value


def wb_products(data: dict) -> tuple[Product, ...]:
    inner = data.get("data", data)
    if not isinstance(inner, dict) or "products" not in inner:
        raise ContractError("WB: не найден список products")
    result = []
    for item in object_list(inner["products"]):
        sku, pool = positive(item.get("id")), positive(item.get("root"))
        title = item.get("name")
        if not sku or not isinstance(title, str) or not title.strip():
            raise ContractError("WB: неполная идентификация товара")
        total = item.get("feedbacks")
        result.append(Product(marketplace=Marketplace.WB, sku=sku, title=title,
                              path=product_path(Marketplace.WB, sku), pool=pool,
                              feedback_path=wb_feedback_path(item.get("feedback_path") or "", sku),
                              brand=item.get("brand") or None,
                              total=total if type(total) is int and total >= 0 else None))
    return tuple(result)


def timestamp(value: object) -> datetime:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value / 1000 if value > 10**12 else value, UTC)
    if isinstance(value, str):
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is not None:
            return dt
    raise ContractError("Отзыв не содержит дату с часовым поясом")


def text_parts(*parts: object) -> str | None:
    return "\n".join(p.strip() for p in parts if isinstance(p, str) and p.strip()) or None


def wb_reviews(data: dict) -> ReviewPage:
    if "feedbacks" not in data:
        raise ContractError("WB: отсутствует поле feedbacks")
    result = []
    for item in object_list(data["feedbacks"]):
        detail = item.get("productDetails") or {}
        sku = positive(item.get("nmId")) or positive(detail.get("nmId"))
        photos = item.get("photoLinks")
        result.append(RawReview(id=item.get("id"), sku=sku, rating=item.get("productValuation"),
                                published_at=timestamp(item.get("createdDate")),
                                text=text_parts(item.get("text"), item.get("pros"), item.get("cons")),
                                photo_count=len(photos) if isinstance(photos, list) else None))
    # This legacy endpoint is capped; never assume the full marketplace pool was returned.
    return ReviewPage(tuple(result))


def widgets(data: dict, prefix: str) -> list[dict]:
    states = data.get("widgetStates")
    if not isinstance(states, dict):
        raise ContractError("Ozon: отсутствует widgetStates")
    result = []
    for key, value in states.items():
        if key.startswith(prefix):
            decoded = json.loads(value) if isinstance(value, str) else value
            if not isinstance(decoded, dict):
                raise ContractError("Ozon: изменился формат виджета")
            result.append(decoded)
    if not result:
        raise ContractError(f"Ozon: отсутствует виджет {prefix}")
    return result


def ozon_search(data: dict) -> tuple[Product, ...]:
    products = {}
    for widget in widgets(data, "tileGrid"):
        for item in object_list(widget.get("items")):
            link = (item.get("action") or {}).get("link")
            if not isinstance(link, str):
                continue
            path = urlsplit(link).path
            try:
                sku = ozon_id("https://www.ozon.ru" + path)
            except ValueError:
                continue
            if positive(item.get("sku") or item.get("id")) not in (None, sku):
                raise ContractError("Ozon: противоречивый SKU в поиске")
            title = None
            for atom in item.get("mainState") or []:
                if not isinstance(atom, dict):
                    continue
                text = atom.get("textDS") or {}
            if (
                (text.get("testInfo") or {}).get("automatizationId") == "tile-name"
                and isinstance(text.get("text"), str)
                and text["text"].strip()
            ):
                title = text["text"]
                break
            # Search tile names are optional; require the product heading before analysis.
            products[sku] = Product(marketplace=Marketplace.OZON, sku=sku,
                                    title=title or f"SKU {sku}", path=path)
    return tuple(products.values())


def ozon_product(data: dict, sku: int, path: str) -> Product:
    heading = widgets(data, "webProductHeading")[0].get("title")
    if not isinstance(heading, str) or not heading.strip():
        raise ContractError("Ozon: нет названия карточки")
    # The response must have a product URL consistent with the requested SKU when present.
    return Product(marketplace=Marketplace.OZON, sku=sku, title=heading, path=path)


def ozon_reviews(data: dict, requested_path: str | None = None) -> ReviewPage:
    result = []
    next_path = None
    for widget in widgets(data, "webListReviews"):
        for item in object_list(widget.get("reviews")):
            content = item.get("content") or {}
            product = item.get("product") or {}
            sku = positive(item.get("itemId")) or positive(item.get("sku")) or positive(product.get("sku"))
            photos = content.get("photos")
            result.append(RawReview(id=item.get("uuid") or item.get("id") or item.get("reviewId"), sku=sku,
                                    rating=content.get("score"),
                                    published_at=timestamp(item.get("publishedAt") or item.get("createdAt")),
                                    text=text_parts(content.get("comment"), content.get("positive"),
                                                    content.get("negative")),
                                    photo_count=len(photos) if isinstance(photos, list) else None))
        candidate = widget.get("nextPage")
        if isinstance(candidate, str) and candidate.startswith("/product/"):
            next_path = candidate
        elif requested_path and isinstance(widget.get("paging"), dict):
            paging = widget["paging"]
            if paging.get("nextButton"):
                parts = urlsplit(requested_path)
                params = parse_qs(parts.query)
                current = int(params.get("page", ["1"])[0])
                reported = positive(paging.get("page"))
                if reported is not None and reported != current:
                    raise ContractError("Ozon: источник вернул другую страницу")
                params["page"] = [str(current + 1)]
                next_path = parts.path + "?" + urlencode(params, doseq=True)
    # No documented exhaustion signal: absence of nextPage is not proof of completeness.
    return ReviewPage(tuple(result), next_path)


def safe_next(path: str, sku: int) -> str:
    parts = urlsplit(path)
    if parts.scheme or parts.netloc or not re.fullmatch(r"/product/[^/]+/reviews/?", parts.path):
        raise ContractError("Небезопасный или неизвестный курсор Ozon")
    base = parts.path.rsplit("/reviews", 1)[0] + "/"
    if ozon_id("https://www.ozon.ru" + base) != sku:
        raise ContractError("Курсор ведёт к другому товару")
    return path

# ReviewLens stage 10.1 patch applied
