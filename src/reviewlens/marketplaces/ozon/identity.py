import re
from urllib.parse import urlsplit


class OzonSourceError(ValueError):
    """Synthetic source contract failed."""


def parse_product_url(url: str) -> int:
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.netloc not in {"www.ozon.ru", "ozon.ru"}
            or parts.fragment):
        raise OzonSourceError("Expected an Ozon HTTPS product URL")
    # Only the supported canonical numeric or slug-ID path; no network resolution.
    match = re.fullmatch(r"/product/(?:[A-Za-z0-9_-]+-)?([1-9][0-9]*)/?", parts.path)
    if match is None:
        raise OzonSourceError("Unsupported product URL")
    return int(match.group(1))


def fixture_id(kind: str, value: int | str) -> str:
    return f"synthetic:ozon:{kind}:{value}"
