"""The writer's prompt: prompts/tailor.md with its blanks filled. The file is read on every run,
so it can be tuned without restarting the server; a changed prompt makes a new draft."""

import hashlib
import re
from pathlib import Path

from app.config import TailorConfig
from app.tailor.document import Material

PROMPT = Path(__file__).parent / "prompts" / "tailor.md"
LANGUAGES = {"fr": "French", "en": "English"}


def fill(template: str, **values: object) -> str:
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", str(value))
    left = sorted(set(re.findall(r"\{\{(\w+)\}\}", template)))
    if left:
        raise ValueError(f"Unfilled placeholders in the prompt: {left}")
    return template


def messages(m: Material, posting: str, language: str, max_projects: int) -> list[dict[str, str]]:
    system = fill(
        PROMPT.read_text(encoding="utf-8"),
        language=LANGUAGES.get(language, "French"),
        budget=m.budget,
        max_projects=max_projects,
    )
    user = f"<posting>\n{posting.strip()}\n</posting>\n\n<candidate>\n{m.document}\n</candidate>"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def signature(tcfg: TailorConfig, language: str, max_projects: int) -> str:
    """Changes whenever the prompt, the model or a setting that shapes the result changes."""
    parts = [PROMPT.read_text(encoding="utf-8"), language, str(max_projects)]
    parts += [tcfg.model or "", str(tcfg.temperature)]
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:16]
