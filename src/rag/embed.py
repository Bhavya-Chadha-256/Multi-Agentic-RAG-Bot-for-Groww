"""The embedding model: jinaai/jina-embeddings-v2-small-en through ONNX (fastembed), no PyTorch.

The same model embeds the index and every question, so their vectors are comparable. Vectors are
L2-normalised float32, so cosine similarity is a dot product.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from functools import lru_cache

import numpy as np

MODEL = "jinaai/jina-embeddings-v2-small-en"
DIMENSIONS = 512
EMBED_CHARS = 2000  # about 500 tokens: a chunk is embedded from its start; its full text is still stored
BATCH = 8


@lru_cache(maxsize=1)
def _model():  # noqa: ANN202 - fastembed's TextEmbedding
    from fastembed import TextEmbedding

    return TextEmbedding(MODEL, cache_dir=os.environ.get("FASTEMBED_CACHE"))


def embed(texts: Sequence[str]) -> np.ndarray:
    """One normalised float32 row per text."""
    if not texts:
        return np.zeros((0, DIMENSIONS), dtype=np.float32)
    order = sorted(range(len(texts)), key=lambda index: len(texts[index]))  # similar lengths batch together
    batch = [texts[index][:EMBED_CHARS] for index in order]
    embedded = np.array(list(_model().embed(batch, batch_size=BATCH)), dtype=np.float32)
    vectors = np.empty_like(embedded)
    vectors[order] = embedded
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)


def to_blob(vector: np.ndarray) -> bytes:
    return np.asarray(vector, dtype=np.float32).tobytes()


def from_blob(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)
