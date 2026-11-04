"""What a stored draft or cached AI result depends on, as one signature.

A draft made with another prompt, another model or other pipeline settings is not "the same inputs",
so reusing it would hide the change. `signature()` hashes every system prompt of the pipeline, the
model of every role, the pipeline variant and the settings that shape the result. It is stored in
the draft's state and compared by `create_draft`; the AI caches put the prompt hash in their key.
"""

import hashlib
import json

from app.config import CV_ROLES, CvConfig


def digest(*parts: object, size: int = 16) -> str:
    text = "\0".join(str(p) for p in parts)
    return hashlib.sha256(text.encode()).hexdigest()[:size]


def prompt_hashes() -> dict[str, str]:
    """A short hash of every AI stage's system prompt (imported here to avoid import cycles)."""
    from app.cv import brief, compose, edit, plan, review, strategy, write

    prompts = {
        "brief": brief._SYSTEM,
        "strategy": strategy._SYSTEM,
        "write": write._SYSTEM,
        "judge": plan._JUDGE_SYSTEM,
        "edit": edit._SYSTEM,
        "compose": compose._SYSTEM,
        "review": review._SYSTEM,
    }
    return {name: digest(text, size=12) for name, text in prompts.items()}


def signature(cfg: CvConfig, default_model: str, pipeline: str = "legacy") -> dict:
    """{'digest': ..., 'parts': {...}}: the digest is compared, the parts explain a mismatch."""
    parts = {
        "pipeline": pipeline,
        "prompts": prompt_hashes(),
        "models": {role: cfg.model_for(role) or default_model for role in CV_ROLES},
        "settings": {
            "max_projects": cfg.max_projects,
            "temperature": cfg.temperature,
            "ai_compose": cfg.ai_compose,
            "review": cfg.review,
            "max_repair_rounds": cfg.max_repair_rounds,
            "language": cfg.language,
            "max_output_tokens": cfg.max_output_tokens,
        },
    }
    return {"digest": digest(json.dumps(parts, sort_keys=True)), "parts": parts}
