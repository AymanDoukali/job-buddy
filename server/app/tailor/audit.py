"""Fact-checking the rewrites (one call) and deciding what the faithfulness level keeps.

The acceptance table of levels.md, as code: a text is kept when its label does not rank above what
the level permits. `addition` and `violation` never reach the CV; at `stretch`, additions are only
offered to the candidate as suggestions."""

from dataclasses import dataclass

from app.ai import EdenClient
from app.ai.eden import ChatResult
from app.config import Faithfulness, TailorConfig
from app.tailor.prompt import AuditItem, audit_messages
from app.tailor.schemas import AuditAnswer, TailorFlag, Verdict

RANK = {"faithful": 0, "emphasis": 1, "inference": 2, "addition": 3, "violation": 4}
KEEPS: dict[str, int] = {"strict": 0, "balanced": 1, "bold": 2, "stretch": 2}


@dataclass
class Decision:
    kept: bool
    flags: list[TailorFlag]  # what the kept text goes beyond the facts with
    problem: str | None  # why it was not kept
    audited: bool


def run_audit(
    client: EdenClient,
    items: list[AuditItem],
    level: Faithfulness,
    profile_facts: str,
    tcfg: TailorConfig,
) -> tuple[dict[str, Verdict], ChatResult]:
    answer, chat = client.chat_json(
        audit_messages(level, items, profile_facts),
        AuditAnswer,
        model=tcfg.audit_model,
        temperature=tcfg.temperature,
        timeout=tcfg.timeout_seconds,
        max_tokens=tcfg.max_output_tokens,
    )
    return {v.key: v for v in answer.results}, chat


def decide(level: Faithfulness, item: AuditItem, verdict: Verdict | None) -> Decision:
    """Keep or refuse one text. With no verdict (auditor off or down) the writer's own
    declaration is all there is, so anything it declared above the level is refused too."""
    declared = {c.kind for c in item.claims}
    if verdict is None:
        label = max((c.kind for c in item.claims), key=RANK.__getitem__, default="faithful")
        span = next((c.span for c in item.claims if c.kind == label), "")
        why = ""
        flags = [TailorFlag(kind=c.kind, span=c.span) for c in item.claims]
    else:
        label, span, why = verdict.label, verdict.span, verdict.why
        flags = []
        if label in ("emphasis", "inference", "addition"):
            flags = [TailorFlag(kind=label, span=span, why=why, declared=label in declared)]
    if RANK[label] <= KEEPS[level]:
        return Decision(True, flags, None, verdict is not None)
    problem = f"Not kept ({label})" + (f": “{span}”" if span else "") + (f" {why}" if why else "")
    return Decision(False, [], problem, verdict is not None)
