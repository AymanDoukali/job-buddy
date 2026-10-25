"""Embeddings with a persistent cache, and the semantic relevance between a job and profile items.

Semantic relevance answers one question: how close are the posting's topics and wording to parts
of the CV? It is NOT a probability of being a good match; it is one third of the evidence.
"""

import hashlib
import math
from array import array
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import EdenClient
from app.models import EmbeddingCache

# Qwen3-Embedding is trained to embed the *query* with an instruction in front of it and the
# documents as they are. Here the job is the query and the profile items are the documents.
JOB_INSTRUCTION = (
    "Instruct: Given a job posting, retrieve the parts of a candidate's CV that show they can do it"
    "\nQuery: "
)


@dataclass
class Embedded:
    vectors: list[list[float]]
    new_texts: int  # how many had to be computed (the rest came from the cache)
    cost: float | None


def _key(model: str, text: str) -> str:
    return hashlib.sha256(f"{model}\0{text}".encode()).hexdigest()


def _pack(vector: list[float]) -> bytes:
    return array("f", vector).tobytes()


def _unpack(blob: bytes) -> list[float]:
    arr = array("f")
    arr.frombytes(blob)
    return arr.tolist()


def embed_cached(db: Session, client: EdenClient, texts: list[str]) -> Embedded:
    """Vectors for `texts`, in order. Only texts never seen with this model call the provider."""
    model = client.cfg.embedding_model
    keys = [_key(model, t) for t in texts]
    cached = {
        row.key: row.vector
        for row in db.scalars(select(EmbeddingCache).where(EmbeddingCache.key.in_(set(keys))))
    }
    missing = {k: t for k, t in zip(keys, texts, strict=True) if k not in cached}
    cost: float | None = None
    if missing:
        result = client.embed(list(missing.values()), model=model)
        cost = result.cost
        for (key, _), vector in zip(missing.items(), result.vectors, strict=True):
            blob = _pack(vector)
            cached[key] = blob
            db.add(EmbeddingCache(key=key, model=model, dim=len(vector), vector=blob))
        db.commit()
    return Embedded([_unpack(cached[k]) for k in keys], len(missing), cost)


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def cosine_to_score(mean_top: float, low: float, high: float) -> int:
    """Linear map of the raw cosine from [low, high] to 0-100 (clamped)."""
    span = (mean_top - low) / (high - low)
    return round(100 * min(1.0, max(0.0, span)))


def saturation(mean_top: float, low: float, high: float) -> Literal["low", "high"] | None:
    """Whether the raw value fell outside the bounds, i.e. the score is clamped and hides detail.

    A job stuck at 100 may be much better than the bound, one stuck at 0 much worse: the raw
    cosine tells them apart, and many saturated scores mean the bounds need calibrating.
    """
    if mean_top >= high:
        return "high"
    if mean_top <= low:
        return "low"
    return None


def rank_items(
    job_vec: list[float], item_vecs: list[list[float]], ids: list[str]
) -> list[tuple[str, float]]:
    """Profile item ids with their cosine to the job, best first."""
    pairs = [(i, cosine(job_vec, v)) for i, v in zip(ids, item_vecs, strict=True)]
    return sorted(pairs, key=lambda p: p[1], reverse=True)
