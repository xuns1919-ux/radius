"""Embedding: the single place Radius talks to an embedding model.

Spec v0.3 section 10. Vector cosine similarity only. No lexical / TF-IDF /
keyword / edit-distance fallback anywhere in this module. If the model is
not configured or a call fails, this fails closed with an explicit error.

Credentials (URL / API key) are read from the process environment only
(SELF_STATE_FEELING_EMBEDDING_URL / _API_KEY, as already used by the
original emotion system on this server). They are never written to a file,
never logged, and never appear in config.json, which only holds
model / provider. The key is optional: local endpoints that need no
authentication (for example a locally running Ollama) work with the key
left empty, in which case no Authorization header is sent. Any
OpenAI-compatible embeddings endpoint works here; no single provider
is assumed.
"""

from __future__ import annotations

import json
import math
import os
import urllib.request

ENV_URL = "SELF_STATE_FEELING_EMBEDDING_URL"
ENV_PROVIDER = "SELF_STATE_FEELING_EMBEDDING_PROVIDER"
ENV_MODEL = "SELF_STATE_FEELING_EMBEDDING_MODEL"
ENV_KEY = "SELF_STATE_FEELING_EMBEDDING_API_KEY"
# Server-side env file Read server-side only,
# values stay in memory, never logged or written out.
ENV_FILE = os.environ.get("RADIUS_ENV_FILE", "/etc/radius.env")


class EmbeddingUnavailableError(RuntimeError):
    """Embedding is not configured or the call failed. Fail closed."""


def _load_env_file(path: str) -> dict:
    values: dict = {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                values[key.strip()] = val.strip().strip('"').strip("'")
    except OSError:
        pass
    return values


def _env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if value:
        return value
    return _load_env_file(ENV_FILE).get(name, "").strip()


def cosine(a: list, b: list) -> float:
    if len(a) != len(b) or not a:
        raise ValueError("cosine: vectors must be non-empty and same length")
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        raise ValueError("cosine: zero vector")
    return max(-1.0, min(1.0, dot / (na * nb)))


class EmbeddingClient:
    """One embedding client for the whole system.

    vector_fn is dependency injection for tests: a callable
    (texts: list[str]) -> list[list[float]] returning precomputed
    fixture vectors. Production never passes it.
    """

    def __init__(self, model: str | None = None, provider: str | None = None,
                 url: str | None = None, api_key: str | None = None,
                 vector_fn=None):
        self.model = (model or _env(ENV_MODEL) or "").strip() or None
        self.provider = (provider or _env(ENV_PROVIDER) or "").strip() or None
        self.url = (url or _env(ENV_URL) or "").strip() or None
        self._api_key = api_key if api_key is not None else _env(ENV_KEY)
        self._vector_fn = vector_fn

    def _require_configured(self):
        if not self.model:
            raise EmbeddingUnavailableError(
                "embedding model is not configured: set "
                "config.json embedding.model, or "
                "SELF_STATE_FEELING_EMBEDDING_MODEL. Any OpenAI-compatible "
                "embeddings endpoint works (a local Ollama, a free tier, "
                "or a paid provider); recall / duplicate check is "
                "unavailable, refusing to fall back to any lexical "
                "similarity")
        if self._vector_fn is None and not self.url:
            raise EmbeddingUnavailableError(
                "embedding endpoint URL is not configured; recall / "
                "duplicate check is unavailable")

    def embed(self, texts: list) -> list:
        self._require_configured()
        if self._vector_fn is not None:
            try:
                vectors = self._vector_fn(list(texts))
            except Exception as exc:  # noqa: BLE001 - fail closed, keep cause
                raise EmbeddingUnavailableError(
                    f"embedding fixture call failed: {exc}") from exc
            if len(vectors) != len(texts):
                raise EmbeddingUnavailableError(
                    "embedding fixture returned wrong vector count")
            return vectors
        payload = json.dumps({"model": self.model, "input": list(texts)}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        req = urllib.request.Request(
            self.url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise EmbeddingUnavailableError(
                f"embedding call failed ({type(exc).__name__}); recall / "
                "duplicate check is unavailable") from exc
        data = body.get("data") or []
        if len(data) != len(texts):
            raise EmbeddingUnavailableError(
                "embedding response was incomplete; recall / duplicate "
                "check is unavailable")
        vectors = []
        for item in data:
            vec = item.get("embedding") or []
            if not vec:
                raise EmbeddingUnavailableError(
                    "embedding response contained an empty vector")
            vectors.append([float(x) for x in vec])
        return vectors

    def embed_one(self, text: str) -> list:
        return self.embed([text])[0]

    def field_similarity(self, a: str, b: str) -> float:
        """Cosine similarity of two texts via the embedding model."""
        va, vb = self.embed([a, b])
        return cosine(va, vb)
