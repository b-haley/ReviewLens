import hashlib
import json
from typing import Any


def build_coverage_key(parameters: dict[str, Any]) -> str:
    """Callers include source, sort, scope and adapter version; not requested limit."""
    raw = json.dumps(parameters, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
