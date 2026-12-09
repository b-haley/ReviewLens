"""JSON representation for API clients; excludes raw review evidence and predictions."""
from dataclasses import fields, is_dataclass
from datetime import date, datetime
from enum import Enum
from math import isfinite
from uuid import UUID

_PRIVATE = frozenset({"review_evidence", "review_model_decisions"})


def public_data(value):
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: public_data(getattr(value, f.name)) for f in fields(value) if f.name not in _PRIVATE}
    if isinstance(value, Enum):
        return public_data(value.value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise TypeError("Public mapping keys must be strings")
        return {key: public_data(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [public_data(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [public_data(item) for item in sorted(value, key=str)]
    if isinstance(value, float) and not isfinite(value):
        raise ValueError("Non-finite result")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"Unsupported public value: {type(value).__name__}")
