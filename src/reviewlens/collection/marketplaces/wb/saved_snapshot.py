"""Read an explicitly requested historical WB snapshot, without network access."""
import json
from datetime import datetime
from pathlib import Path

from reviewlens.collection.marketplaces.wb.contracts import LiveError


def saved_snapshot(root: Path, sku: int, limit: int) -> dict:
    best = None
    for folder, pattern in ((root / "var/cache/dom-pools", f"v1-wb-{sku}-*.json"),
                            (root / "var/diagnostics/dom-pools", f"wb-{sku}-*.json")):
        for path in folder.glob(pattern):
            try:
                if path.is_symlink() or path.stat().st_size > 32_000_000:
                    continue
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                rows = data.get("reviews")
                stamp = datetime.fromisoformat(data["observed_at"])
                if (data.get("schema_version") != 1 or data.get("observation_version") != 4
                        or data.get("marketplace") != "wb" or data.get("page_sku") != sku
                        or data.get("scope") != "wb_all" or data.get("variant_sku") is not None
                        or data.get("sort_policy") != "page_default" or stamp.tzinfo is None
                        or not isinstance(data.get("title"), str) or not data["title"].strip()
                        or not isinstance(rows, list) or not rows or len(rows) != data.get("count")
                        or not all(isinstance(row, dict) for row in rows)):
                    continue
                if best is None or stamp > best[0]:
                    best = (stamp, data)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                continue
    if best is None:
        raise LiveError("Нет сохранённой общей DOM-выборки для этого артикула; сеть не использовалась.")
    _, data = best
    rows = data["reviews"][:limit]
    return {**data, "reviews": rows, "count": len(rows), "coverage_confirmed": False,
            "stop_reason": "saved_snapshot"}
