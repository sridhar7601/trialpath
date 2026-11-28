"""Text embeddings for trial search: all-MiniLM-L6-v2, 384 numbers, unit length.

The browser runs the same model (``Xenova/all-MiniLM-L6-v2``) on the patient's text, so a
query vector made there can be compared with the trial vectors made here.

Vectors are cached on disk per text, and exported as 8-bit integers with one scale factor:
that is a quarter of the size, and cosine similarity barely moves.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from numpy.typing import NDArray

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
DIMENSIONS = 384
# The model reads at most this many word pieces of a text; the rest is cut off.
MAX_TOKENS = 256

Matrix = NDArray[np.float32]


class Embedder(Protocol):
    """Turns texts into unit-length vectors, one row per text."""

    name: str

    def encode(self, texts: Sequence[str]) -> Matrix: ...


class MiniLMEmbedder:
    """The real model. Loaded on first use; runs on the CPU so results do not vary by GPU."""

    name = MODEL_NAME

    def __init__(self) -> None:
        self._model: Any = None

    def encode(self, texts: Sequence[str]) -> Matrix:
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(MODEL_NAME, device="cpu")
            self._model.max_seq_length = MAX_TOKENS
        vectors = self._model.encode(
            list(texts), batch_size=64, normalize_embeddings=True, show_progress_bar=False
        )
        return np.asarray(vectors, dtype=np.float32)


def _key(model: str, text: str) -> str:
    return hashlib.sha256(f"{model}\n{text}".encode()).hexdigest()


def embed_cached(texts: Sequence[str], embedder: Embedder, cache_dir: Path | None) -> Matrix:
    """Embed ``texts``, computing only those that are not in the cache yet."""
    if not texts:
        return np.zeros((0, DIMENSIONS), dtype=np.float32)
    keys = [_key(embedder.name, text) for text in texts]
    cached: dict[str, NDArray[np.float32]] = {}
    path = cache_dir / "embeddings.npz" if cache_dir else None
    if path is not None and path.exists():
        with np.load(path) as stored:
            cached = dict(zip(stored["keys"].tolist(), stored["vectors"], strict=True))

    missing = [i for i, key in enumerate(keys) if key not in cached]
    if missing:
        fresh = embedder.encode([texts[i] for i in missing])
        for i, vector in zip(missing, fresh, strict=True):
            cached[keys[i]] = vector
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            names = sorted(cached)
            part = path.with_name("embeddings.part.npz")
            np.savez(part, keys=np.array(names), vectors=np.stack([cached[n] for n in names]))
            part.replace(path)
    return np.stack([cached[key] for key in keys]).astype(np.float32)


def quantize(vectors: Matrix) -> tuple[NDArray[np.int8], float]:
    """Vectors as 8-bit integers plus the factor that turns them back: ``int8 * scale``."""
    largest = float(np.abs(vectors).max()) if vectors.size else 0.0
    scale = largest / 127 if largest > 0 else 1.0
    return np.clip(np.rint(vectors / scale), -127, 127).astype(np.int8), scale


def dequantize(values: Sequence[int], scale: float) -> list[float]:
    """One exported vector back as numbers the graph can index."""
    return [value * scale for value in values]
