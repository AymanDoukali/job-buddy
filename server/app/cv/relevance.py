"""Which of the candidate's facts answer THIS posting, by meaning (pipeline v2).

Words cannot rank them: the facts are in French, the posting may be in English, and a bullet about
"évaluation sur 60 questions (LLM-as-Judge), qualité, latence et coût" answers "evaluation suites
that gate every change (capability, regression, cost/latency)" without sharing a single word. The
matching score already embeds the profile and the job with a multilingual model; this reuses it
(`matching/embeddings.py`, cached by text, so only the posting and new facts cost anything) to rank
every fact by cosine to the posting.

The ranking is advice, never a filter: the positioner sees it next to the facts, and unplanned facts
(`plan.add_spares`) get a priority from it. If the embedding call fails the pipeline carries on as
before.
"""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.ai import EdenClient
from app.cv.facts import PoolEntry
from app.matching.embeddings import JOB_INSTRUCTION, cosine, embed_cached
from app.matching.texts import JOB_CHARS


@dataclass
class Relevance:
    score: dict[str, float]  # fact id -> cosine to the posting
    rank: dict[str, int]  # fact id -> 1 = the most relevant fact of the whole profile

    def tier(self, fact_id: str) -> int:
        """2 = top third of the profile's facts, 1 = middle third, 0 = the rest."""
        r = self.rank.get(fact_id)
        if r is None:
            return 0
        third = max(1, len(self.rank) / 3)
        return 2 if r <= third else (1 if r <= 2 * third else 0)

    def top(self, n: int = 12) -> list[str]:
        return [i for i, _ in sorted(self.rank.items(), key=lambda kv: kv[1])[:n]]


def rank_facts(
    db: Session, client: EdenClient, job_text: str, pool: list[PoolEntry]
) -> Relevance | None:
    """Rank every bullet fact of the pool against the posting. Raises AIError if embedding fails."""
    facts = [(f.id, f.text) for e in pool for f in e.facts if f.kind == "bullet" and f.text.strip()]
    if not facts:
        return None
    query = JOB_INSTRUCTION + job_text[:JOB_CHARS]
    emb = embed_cached(db, client, [query, *(t for _, t in facts)])
    job_vec, vectors = emb.vectors[0], emb.vectors[1:]
    scored = sorted(
        ((fid, cosine(job_vec, v)) for (fid, _), v in zip(facts, vectors, strict=True)),
        key=lambda p: p[1],
        reverse=True,
    )
    return Relevance(
        score={fid: round(s, 4) for fid, s in scored},
        rank={fid: n for n, (fid, _) in enumerate(scored, start=1)},
    )


def hints(rel: Relevance, pool: list[PoolEntry], n: int = 12) -> str:
    """The most relevant facts, as one line each, for the positioner."""
    by_id = {f.id: (e, f) for e in pool for f in e.facts}
    lines = []
    for fid in rel.top(n):
        entry, fact = by_id[fid]
        lines.append(f"#{rel.rank[fid]} {fid} ({entry.title[:40]}): {fact.text[:110]}")
    return "\n".join(lines)
