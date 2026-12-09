"""Run-scoped bounded cache, keyed by actual text and pinned model configuration."""

import hashlib
import json
from collections import OrderedDict
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from pathlib import Path
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

from reviewlens.analysis.semantic.model_loader import load_model
from reviewlens.config.schemas import Settings


class Encoder(Protocol):
    def encode(self, sentences: Sequence[str], **kwargs: object) -> object: ...


WARM_ENCODER: ContextVar[tuple[Path, Settings, Encoder] | None] = ContextVar("warm_encoder", default=None)


def _noop() -> None:
    pass


class EmbeddingService:
    def __init__(
        self, root: Path, settings: Settings, *, encoder: Encoder | None = None,
        checkpoint: Callable[[], None] = _noop,
    ) -> None:
        self.root = root
        self.settings = settings
        self.encoder = encoder
        if self.encoder is None and (warm := WARM_ENCODER.get()) is not None:
            warm_root, warm_settings, warm_encoder = warm
            if (warm_root == root and warm_settings.app.var_dir == settings.app.var_dir
                    and warm_settings.semantic.model == settings.semantic.model):
                self.encoder = warm_encoder
        self.checkpoint = checkpoint
        payload = settings.semantic.model.model_dump(mode="json")
        payload["normalization_version"] = settings.app.normalization_version
        self.model_key = hashlib.sha256(json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
        ).encode()).hexdigest()
        self.cache: OrderedDict[tuple[str, str], NDArray[np.float64]] = OrderedDict()

    def vectors(self, texts: Sequence[str]) -> NDArray[np.float64]:
        cfg = self.settings.semantic
        if len(texts) > cfg.limits.max_reviews:
            raise ValueError("Semantic review limit exceeded")
        if not texts:
            return np.empty((0, cfg.model.dimensions), dtype=np.float64)
        keys = [(hashlib.sha256(text.encode()).hexdigest(), self.model_key) for text in texts]
        unique = dict(zip(keys, texts, strict=True))
        result = {}
        for key in unique:
            if key in self.cache:
                result[key] = self.cache[key]
                self.cache.move_to_end(key)
        missing = [key for key in unique if key not in result]
        for start in range(0, len(missing), cfg.model.batch_size):
            self.checkpoint()
            if self.encoder is None:
                self.encoder = load_model(self.root, self.settings)
            batch = missing[start:start + cfg.model.batch_size]
            vectors = np.asarray(self.encoder.encode(
                [unique[key] for key in batch], batch_size=cfg.model.batch_size,
                convert_to_numpy=True, normalize_embeddings=cfg.model.normalize_embeddings,
                show_progress_bar=False,
            ), dtype=np.float64)
            if vectors.shape != (len(batch), cfg.model.dimensions) or not np.isfinite(vectors).all():
                raise ValueError("Invalid semantic embedding matrix")
            norms = np.linalg.norm(vectors, axis=1)
            if not np.isfinite(norms).all() or np.any(norms <= 0):
                raise ValueError("Invalid semantic embedding norm")
            # Cosine distance always uses normalized vectors, even when encoder does not.
            for key, vector in zip(batch, vectors / norms[:, None], strict=True):
                result[key] = vector
                if self.settings.cache.embedding_cache_enabled:
                    self.cache[key] = vector.copy()
                    while len(self.cache) > cfg.limits.max_reviews:
                        self.cache.popitem(last=False)
            self.checkpoint()
        return np.stack([result[key] for key in keys])
