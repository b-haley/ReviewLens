import json
import logging
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from reviewlens.config.schemas import LoggingConfig


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # Log event names and safe metadata only, never source payloads or secrets.
        return json.dumps({"timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
                           "level": record.levelname, "logger": record.name,
                           "event": getattr(record, "event", "message"),
                           "message": record.getMessage()}, ensure_ascii=False)


def configure_logging(directory: Path, config: LoggingConfig) -> logging.Logger:
    directory.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("reviewlens")
    logger.setLevel(config.level)
    logger.propagate = False
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger.addHandler(console)
    for filename, level in (("app.log", config.level), ("errors.log", "ERROR")):
        handler = RotatingFileHandler(directory / filename, maxBytes=config.max_bytes,
                                      backupCount=config.backup_count, encoding="utf-8")
        handler.setLevel(level)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    return logger
