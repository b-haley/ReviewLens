"""Bounded local diagnostics: no query strings, cookies, credentials or response bodies."""
import hashlib
import json
import logging
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

_LOCK = threading.Lock()


def safe_url(value: str) -> str:
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
        return f"{parsed.hostname or ''}{parsed.path}"[:300]
    except ValueError:
        return "<invalid-url>"


class LiveDiagnostics:
    def __init__(self, root: Path | None, market: str, mode: str):
        self.market = market
        self.mode = mode
        self.trace_id = uuid4().hex[:12]
        self.logger = None
        if root is None:
            return
        path = root.resolve() / "var/logs/live-collection.log"
        name = "reviewlens.live.diagnostics." + hashlib.sha256(str(path).encode()).hexdigest()
        with _LOCK:
            logger = logging.getLogger(name)
            if not logger.handlers:
                path.parent.mkdir(parents=True, exist_ok=True)
                handler = RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
                handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
                logger.addHandler(handler)
                logger.setLevel(logging.INFO)
                logger.propagate = False
            self.logger = logger

    def record(self, event: str, **fields):
        if self.logger is not None:
            payload = {"trace": self.trace_id, "market": self.market, "mode": self.mode, "event": event, **fields}
            self.logger.info(json.dumps(payload, ensure_ascii=False))

# ReviewLens stage 10.2 diagnostics applied
