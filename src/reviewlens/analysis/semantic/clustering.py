"""Complete-linkage cosine clustering within an already isolated ProductGroup."""

from collections import Counter

import numpy as np
from numpy.typing import NDArray
from scipy.cluster.hierarchy import fcluster, linkage

from reviewlens.analysis.semantic.embedding_service import EmbeddingService
from reviewlens.analysis.statistical import Feature, ratio
from reviewlens.domain.entities.review import ReviewRevision


def cluster_members(
    vectors: NDArray[np.float64], *, threshold: float, min_size: int,
) -> tuple[tuple[int, ...], ...]:
    if not 0 <= threshold <= 1 or min_size < 2:
        raise ValueError("Invalid semantic clustering parameters")
    if vectors.ndim != 2 or not np.isfinite(vectors).all():
        raise ValueError("Invalid embedding matrix")
    if len(vectors) < min_size:
        return ()
    norms = np.linalg.norm(vectors, axis=1)
    if not np.isfinite(norms).all() or np.any(norms <= 0):
        raise ValueError("Invalid embedding norm")
    unit = vectors / norms[:, None]
    distances = np.clip(1.0 - unit @ unit.T, 0.0, 2.0)
    upper = distances[np.triu_indices(len(unit), k=1)]
    tree = linkage(upper, method="complete")
    labels = fcluster(tree, t=1.0 - threshold + 1e-12, criterion="distance")
    counts = Counter(labels)
    groups = {key: [] for key, count in counts.items() if count >= min_size}
    for i, key in enumerate(labels):
        if key in groups:
            groups[key].append(i)
    return tuple(tuple(group) for group in groups.values())


def cluster_sizes(vectors: NDArray[np.float64], *, threshold: float, min_size: int) -> tuple[int, ...]:
    return tuple(sorted((len(group) for group in cluster_members(vectors, threshold=threshold, min_size=min_size)), reverse=True))


def semantic_features(
    revisions: tuple[ReviewRevision, ...], embeddings: EmbeddingService, *, members=None,
) -> dict[str, Feature]:
    cfg = embeddings.settings.semantic
    rows = sorted(((r.text_normalized.strip(), i) for i, r in enumerate(revisions)
                   if r.text_normalized and r.text_normalized.strip()
                   and r.text_lexical
                   and len(r.text_lexical.split()) >= cfg.limits.min_informative_tokens))
    texts = [text for text, _ in rows]
    # Do not silently sample over-limit groups or label tiny samples as low risk.
    if len(texts) < cfg.clustering.min_cluster_size or len(texts) > cfg.limits.max_reviews:
        return {"semantic_cluster_ratio": Feature(None), "semantic_cluster_count": Feature(None)}
    vectors = embeddings.vectors(texts)
    embeddings.checkpoint()
    clusters = cluster_members(vectors, threshold=cfg.clustering.similarity_threshold,
                               min_size=cfg.clustering.min_cluster_size)
    sizes = tuple(len(cluster) for cluster in clusters)
    if members is not None:
        indices = sorted(rows[i][1] for cluster in clusters for i in cluster)
        members['semantic_cluster_ratio'] = tuple(revisions[i] for i in indices)
    embeddings.checkpoint()
    return {"semantic_cluster_ratio": ratio(sum(sizes), len(texts)),
            "semantic_cluster_count": Feature(float(len(sizes)))}
