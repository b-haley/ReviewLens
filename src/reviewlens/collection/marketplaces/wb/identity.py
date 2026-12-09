import re
from urllib.parse import urlsplit


class WbSourceError(ValueError):
    """Source contract failed; never silently replace missing data."""


def parse_product_url(url: str) -> int:
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.netloc not in {
        "www.wildberries.ru", "wildberries.ru",
    } or parts.fragment):
        raise WbSourceError("Expected a Wildberries HTTPS product URL")
    match = re.fullmatch(r"/catalog/([1-9][0-9]*)/detail\.aspx/?", parts.path)
    if match is None:
        raise WbSourceError("Unsupported product URL")
    return int(match.group(1))


def fixture_id(kind: str, value: int | str) -> str:
    return f"synthetic:wb:{kind}:{value}"
