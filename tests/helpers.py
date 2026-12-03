"""Shared test helpers: a fixture embedding provider.

The fixture returns precomputed vectors for registered texts and
deterministic hash-seeded unit vectors for anything else. The production
algorithm (vector cosine, in embedding.py / similarity.py) is unchanged;
only the vector source is swapped by dependency injection, as spec 10
allows for offline tests.
"""

from __future__ import annotations

import hashlib
import math
import random
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from embedding import EmbeddingClient  # noqa: E402


def unit(vec):
    n = math.sqrt(sum(x * x for x in vec))
    return [x / n for x in vec]


class FakeEmbedding:
    """vector_fn(texts) -> vectors, with a registry of fixed vectors."""

    def __init__(self, registry=None):
        # Pad every registered vector to a common dimension (8), like a
        # real embedding model which always returns one fixed dimension.
        self.registry = {}
        for text, vec in (registry or {}).items():
            v = list(vec) + [0.0] * max(0, 8 - len(vec))
            self.registry[text] = v[:8]

    def __call__(self, texts):
        out = []
        for text in texts:
            if text in self.registry:
                out.append(list(self.registry[text]))
            else:
                seed = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)
                rng = random.Random(seed)
                out.append(unit([rng.uniform(-1, 1) for _ in range(8)]))
        return out


def fake_client(registry=None, model="fixture-model", provider="fixture"):
    return EmbeddingClient(model=model, provider=provider,
                           url="fixture://test", api_key="fixture",
                           vector_fn=FakeEmbedding(registry))


def load_config():
    import json
    with open(os.path.join(os.path.dirname(__file__), "..", "config.json"),
              encoding="utf-8") as fh:
        return json.load(fh)
