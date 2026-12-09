"""Conservative observations of product metadata and review dates/media."""

import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

MONTHS = dict(zip(('января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'), range(1, 13), strict=True))
MOSCOW = timezone(timedelta(hours=3))
IMAGE_DOMAINS = ('wbbasket.ru', 'wb.ru', 'wildberries.ru', 'wbstatic.net', 'wbcontent.net')


def visible_day(text, observed):
    if not isinstance(text, str):
        return None
    text = ' '.join(text.casefold().split())
    day = observed.astimezone(MOSCOW).date()
    if re.match(r'^сегодня\b', text):
        return datetime.combine(day, datetime.min.time(), MOSCOW)
    if re.match(r'^вчера\b', text):
        return datetime.combine(day - timedelta(days=1), datetime.min.time(), MOSCOW)
    match = re.search(r'\b(\d{1,2})\s+(' + '|'.join(MONTHS) + r')(?:\s+(\d{4}))?\b', text)
    numeric = re.search(r'\b(\d{1,2})[./](\d{1,2})[./](\d{4})\b', text)
    try:
        if match:
            d, m, y = match.groups()
            result = datetime(int(y or day.year), MONTHS[m], int(d), tzinfo=MOSCOW)
            if not y and result.date() > day:
                result = result.replace(year=day.year - 1)
            return result if result.date() <= day else None
        if numeric:
            d, m, y = numeric.groups()
            result = datetime(int(y), int(m), int(d), tzinfo=MOSCOW)
            return result if result.date() <= day else None
    except ValueError:
        return None
    return None


def safe_image(value):
    if not isinstance(value, str):
        return None
    if value.startswith('//'):
        value = 'https:' + value
    try:
        url = urlsplit(value)
        host = url.hostname or ''
        if url.scheme == 'https' and not url.username and not url.password and url.port is None and any(host == d or host.endswith('.' + d) for d in IMAGE_DOMAINS):
            return value
    except ValueError:
        pass
    return None


def product_metadata(html, sku):
    soup = BeautifulSoup(html, 'html.parser')
    # Product JSON-LD with a matching SKU takes precedence. Do not select an arbitrary offer.
    result = {}
    for node in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(node.get_text())
        except (ValueError, TypeError):
            continue
        for obj in (data if isinstance(data, list) else [data]):
            if not isinstance(obj, dict) or obj.get('@type') != 'Product' or str(obj.get('sku')) != str(sku):
                continue
            if isinstance(obj.get('name'), str):
                result['title'] = obj['name']
            image = obj.get('image')
            if isinstance(image, list):
                image = next((item for item in image if safe_image(item)), None)
            result['image_url'] = safe_image(image)
            offers = obj.get('offers')
            if isinstance(offers, dict) and offers.get('price') is not None and offers.get('priceCurrency'):
                result['price'] = f"{offers['price']} {offers['priceCurrency']}"
            if isinstance(obj.get('size'), str):
                result['variant'] = obj['size']
            break
    # WB feedback header observed in saved markup. Match the article link before reading.
    wb_name = soup.select_one('[data-testid="product-line-name"]')
    if wb_name and urlsplit(str(wb_name.get('href', ''))).path == f'/catalog/{sku}/detail.aspx':
        result['title'] = wb_name.get_text(' ', strip=True)
        photo = soup.select_one('[class*="productLineImg--"] img')
        if photo:
            for attribute in ('src', 'data-src-pb', 'data-src'):
                if image := safe_image(photo.get(attribute)):
                    result['image_url'] = image
                    break
        price = soup.select_one('[class*="productLinePriceNow--"]')
        if price:
            result['price'] = price.get_text(' ', strip=True)
        # The "All" feedback filter is not a selected product variant. Identify the actual SKU by the observed swatch URL.
        for swatch in soup.select('[class*="feedbacksColorsItem--"]'):
            img = swatch.select_one('img[data-src-pb]')
            if img and f'/{sku}/images/' in str(img.get('data-src-pb', '')):
                result['image_url'] = result.get('image_url') or safe_image(img.get('data-src-pb'))
                result['variant'] = swatch.get_text(' ', strip=True)
                break
    return {key: value for key, value in result.items() if value}


def wb_metadata(item):
    result = {'image_url': safe_image(item.get('imageUrl') or item.get('image')),
              'price': item.get('display_price'), 'variant': item.get('display_variant')}
    sizes = item.get('sizes')
    if isinstance(sizes, list):
        selected = [s for s in sizes if isinstance(s, dict) and s.get('isSelected') is True]
        if not selected and len(sizes) == 1 and isinstance(sizes[0], dict):
            selected = sizes
        if len(selected) == 1:
            size = selected[0]
            result['variant'] = size.get('name') or size.get('origName')
            price = size.get('price')
            if isinstance(price, dict) and type(price.get('product')) is int:
                result['price'] = f"{price['product'] / 100:.2f} ₽"
    if not result.get('price') and type(item.get('salePriceU')) is int:
        result['price'] = f"{item['salePriceU'] / 100:.2f} ₽"
    return {key: value for key, value in result.items() if isinstance(value, str) and value}


def visible_photo(node):
    """Detect attachments inside an individual rendered WB review, not avatars."""
    photo = node.select_one(
        '[data-testid="feedbacks-list-photo-viewer-trigger"], '
        '[data-testid="feedback-media-swiper-photo"], '
        '[class*="mediaGallery--"] [class*="photo--"] img, '
        '[class*="mediaGallery--"] img[alt="photo preview"], '
        '[data-testid*="feedback-photo"], [data-testid*="review-photo"], '
        '[class*="photoList--"] img, [class*="photosList--"] img, '
        '[class*="photoItem--"] img, [class*="photoWrapper--"] img'
    )
    if photo is not None:
        return True
    gallery = node.select_one('[class*="mediaGallery--"]')
    if gallery is not None:
        # Unrecognized gallery content is not proof of no photos.
        if gallery.select_one('[class*="video--"], [data-testid*="video-viewer"]') is None:
            return None
        if gallery.select_one('img:not([alt="video preview"])') is not None:
            return None
    if node.select_one('.stars-line') is not None and node.select_one('[class*="itemDateWrapper--"]') is not None:
        return False
    return None
