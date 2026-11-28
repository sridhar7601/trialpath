"""Embeddings: the cache, and the 8-bit export that the seed carries."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from pipeline.embed import DIMENSIONS, dequantize, embed_cached, quantize
from tests.conftest import FakeEmbedder


def test_vectors_are_unit_length_and_one_per_text(embedder: FakeEmbedder) -> None:
    vectors = embed_cached(["a", "b", "a"], embedder, None)

    assert vectors.shape == (3, DIMENSIONS)
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-5)
    assert np.array_equal(vectors[0], vectors[2])


def test_cache_computes_each_text_once(embedder: FakeEmbedder, tmp_path: Path) -> None:
    first = embed_cached(["a", "b"], embedder, tmp_path)
    second = embed_cached(["b", "c", "a"], embedder, tmp_path)

    assert embedder.calls == 3  # a and b, then only c
    assert np.array_equal(second[2], first[0])
    assert np.array_equal(second[0], first[1])


def test_no_texts_gives_an_empty_matrix(embedder: FakeEmbedder) -> None:
    assert embed_cached([], embedder, None).shape == (0, DIMENSIONS)


def test_8_bit_export_keeps_cosine_similarity(embedder: FakeEmbedder) -> None:
    vectors = embedder.encode([f"text {i}" for i in range(20)])
    packed, scale = quantize(vectors)

    assert packed.dtype == np.int8
    for original, stored in zip(vectors, packed, strict=True):
        restored = np.array(dequantize(stored.tolist(), scale))
        cosine = float(original @ restored / np.linalg.norm(restored))
        assert cosine > 0.999
