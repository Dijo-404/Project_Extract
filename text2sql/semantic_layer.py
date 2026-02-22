"""
Semantic layer — embeds distinct column values locally and provides
cosine-similarity search for entity resolution.

This solves the "police" problem: the user says "police" but the DB has
"Defence" or "Government Service". This module finds the closest matches.

Auto-detects GPU (CUDA) for faster embedding if available.
"""

import os
import pickle

import numpy as np
from sentence_transformers import SentenceTransformer

from text2sql import config
from text2sql.db import fetch_distinct_values


# Module-level cache so we only load the model once
_model: SentenceTransformer | None = None
_index: dict | None = None


def _detect_device() -> str:
    """Auto-detect the best available device for embeddings."""
    try:
        import torch
        if torch.cuda.is_available():
            print("[SemanticLayer] GPU detected (CUDA), using GPU for embeddings.")
            return "cuda"
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            print("[SemanticLayer] Apple Silicon detected (MPS), using GPU for embeddings.")
            return "mps"
    except ImportError:
        pass
    return "cpu"


def _get_model() -> SentenceTransformer:
    """Lazy-load the embedding model on the best available device."""
    global _model
    if _model is None:
        device = _detect_device()
        _model = SentenceTransformer(config.EMBEDDING_MODEL, device=device)
    return _model


def build_value_index(force_refresh: bool = False) -> dict:
    """
    Build (or load from cache) the semantic value index.
    Structure: {
        "applicant.occupations.name": {
            "values": ["Agriculture", "Business", ...],
            "embeddings": np.ndarray  # shape (N, dim)
        }, ...
    }
    """
    global _index
    cache_path = config.VALUE_INDEX_CACHE_PATH

    if not force_refresh and os.path.exists(cache_path):
        with open(cache_path, "rb") as f:
            _index = pickle.load(f)
        print(f"[SemanticLayer] Loaded cached index ({len(_index)} columns)")
        return _index

    print("[SemanticLayer] Building value index from database...")
    model = _get_model()
    _index = {}

    for schema, table, column in config.INDEXED_COLUMNS:
        key = f"{schema}.{table}.{column}"
        try:
            values = fetch_distinct_values(schema, table, column)
            if not values:
                continue
            # Embed all distinct values
            embeddings = model.encode(values, normalize_embeddings=True,
                                      show_progress_bar=False)
            _index[key] = {
                "values": values,
                "embeddings": np.array(embeddings),
            }
            print(f"  Indexed {key}: {len(values)} values")
        except Exception as e:
            print(f"  SKIP {key}: {e}")

    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    with open(cache_path, "wb") as f:
        pickle.dump(_index, f)

    print(f"[SemanticLayer] Index built: {len(_index)} columns cached.")
    return _index


def search_values(
    query: str,
    column_key: str | None = None,
    top_k: int | None = None,
) -> list[dict]:
    """
    Search for DB values semantically similar to `query`.

    Args:
        query: User's term (e.g., "police").
        column_key: If provided, search only this column (e.g., "applicant.occupations.name").
                     If None, search ALL indexed columns.
        top_k: Number of results to return per column.

    Returns: List of {"column": ..., "value": ..., "score": float}
    """
    global _index
    if _index is None:
        _index = build_value_index()

    model = _get_model()
    top_k = top_k or config.SEMANTIC_TOP_K
    query_embedding = model.encode([query], normalize_embeddings=True)[0]

    results = []
    search_targets = (
        {column_key: _index[column_key]} if column_key and column_key in _index
        else _index
    )

    for col_key, data in search_targets.items():
        # Cosine similarity (embeddings are already normalized)
        similarities = data["embeddings"] @ query_embedding
        top_indices = np.argsort(similarities)[::-1][:top_k]

        for idx in top_indices:
            score = float(similarities[idx])
            if score > 0.25:  # Minimum threshold
                results.append({
                    "column": col_key,
                    "value": data["values"][idx],
                    "score": round(score, 4),
                })

    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:top_k * 2]  # Return a reasonable number across all columns
