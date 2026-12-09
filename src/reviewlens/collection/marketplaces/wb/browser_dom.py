"""Conservative extraction from a normal storefront page. No synthetic review IDs."""
import json
from urllib.parse import parse_qs, urlsplit

from reviewlens.collection.marketplaces.wb.contracts import positive, wb_feedback_path
from reviewlens.collection.marketplaces.wb.observations import product_metadata


async def wb_detail_dom(page, sku: int, hint: str | None = None) -> dict | None:
    url = urlsplit(page.url)
    if url.netloc not in {"www.wildberries.ru", "wildberries.ru"} or url.path != f"/catalog/{sku}/detail.aspx":
        return None
    headings = await page.locator("h1:visible").all_text_contents()
    title = next((h.strip() for h in headings if h.strip()), None)
    if not title:
        return None
    links = await page.locator('a[href*="/feedbacks"]').evaluate_all("els => els.map(a => a.href)")
    paths = {path for link in links if (path := wb_feedback_path(link, sku)) is not None}
    if len(paths) > 1:
        return None
    path = next(iter(paths), None)
    if path is None and hint is None:
        return None
    # A user-supplied path is only a navigation hint, not proof of pool membership.
    pool = int(parse_qs(urlsplit(path).query)["imtId"][0]) if path else None
    info = product_metadata(await page.content(), sku)
    return {"products": [{"id": sku, "root": pool, "name": title, "feedback_path": path,
                          "imageUrl": info.get('image_url'), "display_price": info.get('price'),
                          "display_variant": info.get('variant')}]}


def schema_reviews(documents: list[str], sku: int) -> dict | None:
    """Only explicit Review objects with stable identifier, SKU, rating and date."""
    found = {}
    for raw in documents:
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            continue
        nodes = data if isinstance(data, list) else [data]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            candidates = [node, *(node.get("@graph") or [])] if isinstance(node.get("@graph"), list) else [node]
            for item in candidates:
                if not isinstance(item, dict) or item.get("@type") != "Review":
                    continue
                reviewed = item.get("itemReviewed")
                rating = item.get("reviewRating")
                if not isinstance(reviewed, dict) or not isinstance(rating, dict):
                    continue
                rid = item.get("identifier")
                score = positive(rating.get("ratingValue"))
                date = item.get("datePublished")
                if (positive(reviewed.get("sku")) != sku or not isinstance(rid, str) or not rid.strip()
                        or len(rid) > 250 or score is None or score > 5 or not isinstance(date, str)):
                    continue
                # The existing contract validates timezone, rating and identifier.
                found[rid] = {"id": rid, "nmId": sku, "productValuation": score,
                              "createdDate": date, "text": item.get("reviewBody")}
    return {"feedbacks": list(found.values())} if found else None


async def wb_review_dom(page, sku: int) -> dict | None:
    if wb_feedback_path(page.url, sku) is None:
        return None
    documents = await page.locator('script[type="application/ld+json"]').all_text_contents()
    return schema_reviews(documents, sku)
