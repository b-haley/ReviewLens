"""Explicit preparation and offline loading of a pinned CPU embedding model."""

import argparse
import re
from pathlib import Path

import numpy as np

from reviewlens.config.loader import load_settings
from reviewlens.config.schemas import Settings
from reviewlens.domain.exceptions import ConfigurationError


class SemanticModelUnavailable(ValueError):
    """Model is missing, invalid or incompatible with the local environment."""


def load_model(root: Path, settings: Settings, *, download: bool = False):
    cfg = settings.semantic.model
    if not re.fullmatch(r"[0-9a-f]{40}", cfg.revision):
        raise SemanticModelUnavailable("Set an immutable 40-character model commit in models.yaml")
    cache = (root / settings.app.var_dir / "models").resolve()
    if not cache.is_relative_to((root / "var").resolve()):
        raise SemanticModelUnavailable("Model cache must remain in var/")
    try:
        from sentence_transformers import SentenceTransformer

        model = SentenceTransformer(
            cfg.name, revision=cfg.revision, device=cfg.device,
            cache_folder=str(cache), trust_remote_code=False,
            local_files_only=not download, model_kwargs={"use_safetensors": True},
        )
        dimension = model.get_sentence_embedding_dimension()
    except (ImportError, OSError, RuntimeError, ValueError, TypeError) as exc:
        raise SemanticModelUnavailable(
            "Install semantic dependencies and prepare the pinned model with --download",
        ) from exc
    if dimension != cfg.dimensions:
        raise SemanticModelUnavailable("Configured embedding dimensions do not match model")
    return model


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare or verify the pinned semantic model")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--download", action="store_true", help="Explicitly allow model download")
    parser.add_argument("--compare", action="store_true", help="Compare three synthetic phrases")
    args = parser.parse_args()
    try:
        settings = load_settings(args.root)
        model = load_model(args.root, settings, download=args.download)
        phrases = (
            ["The headphones sound clear and the bass is deep",
             "The earphones have crisp audio with strong low frequencies",
             "The delivery box was damaged and the package arrived late"]
            if args.compare else ["ReviewLens local model check"]
        )
        vectors = np.asarray(model.encode(phrases, convert_to_numpy=True,
                                          normalize_embeddings=True, show_progress_bar=False))
        if vectors.shape != (len(phrases), settings.semantic.model.dimensions) or not np.isfinite(vectors).all():
            raise SemanticModelUnavailable("Unexpected embedding matrix")
        if args.compare:
            print(f"Related phrases cosine: {float(vectors[0] @ vectors[1]):.4f}")
            print(f"Unrelated phrases cosine: {float(vectors[0] @ vectors[2]):.4f}")
    except (ConfigurationError, OSError, RuntimeError, ValueError):
        print("MODEL ERROR: check dependencies, pinned revision and local model cache")
        return 1
    print("SEMANTIC MODEL OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
