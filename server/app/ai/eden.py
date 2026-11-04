"""Eden AI client built on the official OpenAI SDK (Eden AI is OpenAI-compatible) and Instructor.

- The OpenAI SDK does transport: timeouts, retries with backoff on 429 / 5xx / connection errors.
- Instructor does structured output: validates replies against a pydantic model and re-asks the
  model with the validation error when the reply is invalid.
- This module only maps their exceptions to one `AIError` and normalises results, so the rest of
  the app never imports either library.

Never logs prompts, completions or the API key: only model, token counts, cost and latency.
"""

import logging
import time
from dataclasses import dataclass
from typing import Literal, TypeVar

import httpx
import instructor
import openai
from instructor.core.exceptions import InstructorError
from pydantic import BaseModel

from app.config import AIConfig

log = logging.getLogger("app.ai")

# The OpenAI SDK logs full request bodies at DEBUG and Instructor logs model output in its error
# lines: both would put CV/profile text in the logs. Keep them quiet; this module logs its own
# safe summary (model, tokens, cost, latency) and AIError carries a safe message.
logging.getLogger("openai").setLevel(logging.WARNING)
logging.getLogger("instructor").setLevel(logging.CRITICAL)

T = TypeVar("T", bound=BaseModel)
Message = dict[str, str]  # {"role": "system"|"user"|"assistant", "content": "..."}

ErrorKind = Literal["not-configured", "auth", "rate-limit", "network", "http", "bad-response"]

_EMBED_BATCH = 32
_MODES = {
    "json": instructor.Mode.JSON,
    "md_json": instructor.Mode.MD_JSON,
    "tools": instructor.Mode.TOOLS,
}


_HINTS: dict[str, str] = {
    "not-configured": "Set EDENAI_API_KEY in server/.env, then restart the server.",
    "auth": "Check EDENAI_API_KEY in server/.env (wrong or revoked?), then restart the server.",
    "rate-limit": "Eden AI is rate-limiting requests: wait a minute and try again.",
    "network": "Eden AI could not be reached: check your internet connection and try again.",
    "bad-response": (
        "The model's answer was unusable: try again. If it keeps happening, change "
        "structured_mode or the model in config.yaml."
    ),
}


class AIError(Exception):
    """Any failure talking to the AI provider, normalised.

    `message` is always safe to show (no key, prompt or completion); `hint` says what to do about
    it; `retryable` says whether trying again can help.
    """

    def __init__(self, kind: ErrorKind, message: str, status: int | None = None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status = status

    @property
    def retryable(self) -> bool:
        if self.kind in ("rate-limit", "network", "bad-response"):
            return True
        return self.kind == "http" and (self.status or 0) >= 500

    @property
    def source(self) -> Literal["ai", "server"]:
        """Where the failure came from: the AI provider/model, or our own setup.

        A missing key or config is our server's problem to fix; everything else (key rejected,
        rate limit, provider unreachable, provider error, unusable output) happened upstream.
        """
        return "server" if self.kind == "not-configured" else "ai"

    @property
    def hint(self) -> str:
        if self.kind == "http":
            if (self.status or 0) in (400, 404, 422):
                return "Check the model names in config.yaml (provider/model), then restart."
            return "Eden AI had a problem: try again shortly."
        return _HINTS[self.kind]


@dataclass
class ChatResult:
    text: str
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None
    cost: float | None
    latency_ms: int


@dataclass
class EmbedResult:
    vectors: list[list[float]]
    model: str
    cost: float | None
    latency_ms: int


def _extra_cost(obj: object) -> float | None:
    """Eden AI adds a USD `cost` field to responses; the SDK keeps unknown fields in model_extra."""
    extra = getattr(obj, "model_extra", None) or {}
    cost = extra.get("cost")
    return float(cost) if isinstance(cost, int | float) else None


def _root_api_error(e: BaseException) -> openai.OpenAIError | None:
    """Instructor wraps API failures (e.g. a bad key) in its own exception: look through it."""
    seen: set[int] = set()
    while e is not None and id(e) not in seen:
        if isinstance(e, openai.OpenAIError):
            return e
        seen.add(id(e))
        e = e.__cause__ or e.__context__
    return None


def _to_ai_error(e: Exception) -> AIError:
    """One error type, with messages that never contain the key, prompts or completions."""
    root = _root_api_error(e)
    if root is not None:
        e = root
    if isinstance(e, openai.AuthenticationError | openai.PermissionDeniedError):
        return AIError("auth", "Eden AI rejected the API key.", e.status_code)
    if isinstance(e, openai.RateLimitError):
        return AIError("rate-limit", "Eden AI rate limit reached (retries exhausted).", 429)
    if isinstance(e, openai.APITimeoutError):
        return AIError("network", "Eden AI did not answer in time.")
    if isinstance(e, openai.APIConnectionError):
        return AIError("network", "Could not reach Eden AI.")
    if isinstance(e, openai.APIStatusError):
        return AIError(
            "http", f"Eden AI returned HTTP {e.status_code}: {_detail(e)}", e.status_code
        )
    if isinstance(e, InstructorError):
        # The reply never validated, even after Instructor re-asked the model.
        return AIError("bad-response", "The model did not return valid structured output.")
    return AIError("bad-response", f"Unexpected AI error: {type(e).__name__}")


def _detail(e: openai.APIStatusError) -> str:
    body = e.body
    msg = body.get("message") if isinstance(body, dict) else None
    return (str(msg) if msg else e.message)[:300]


class EdenClient:
    def __init__(self, cfg: AIConfig, api_key: str, *, http_client: httpx.Client | None = None):
        self.cfg = cfg
        base = cfg.base_url.rstrip("/")
        common = {
            "api_key": api_key,
            "timeout": cfg.timeout_seconds,
            "max_retries": cfg.max_retries,
            "http_client": http_client,
        }
        # Chat lives under /v3/llm, embeddings under /v3 (as documented by Eden AI).
        self._chat = openai.OpenAI(base_url=f"{base}/llm", **common)
        self._embed = openai.OpenAI(base_url=base, **common)
        self._structured = instructor.from_openai(self._chat, mode=_MODES[cfg.structured_mode])

    # -- chat -----------------------------------------------------------------------------------
    def chat(
        self,
        messages: list[Message],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> ChatResult:
        model = model or self.cfg.chat_model
        started = time.monotonic()
        try:
            completion = self._chat.chat.completions.create(
                model=model, messages=messages, temperature=temperature, max_tokens=max_tokens
            )
        except openai.OpenAIError as e:
            raise _to_ai_error(e) from e
        return self._result(completion, model, started)

    def chat_json(
        self,
        messages: list[Message],
        schema: type[T],
        *,
        model: str | None = None,
        retries: int = 2,
        temperature: float | None = 0.0,
        timeout: float | None = None,
        max_tokens: int | None = None,
    ) -> tuple[T, ChatResult]:
        """Structured output validated against `schema`; Instructor re-asks up to `retries` times.

        Transport problems (bad key, rate limit...) raise the usual AIError kinds; `bad-response`
        means the model never produced output that validates. `temperature=None` leaves the
        parameter out (some models only accept their default); `timeout` overrides the client's
        for this call (strong models can be slow).
        """
        model = model or self.cfg.chat_model
        options: dict[str, float] = {}
        if temperature is not None:
            options["temperature"] = temperature
        if timeout is not None:
            options["timeout"] = timeout
        if max_tokens is not None:
            options["max_tokens"] = max_tokens  # a bound on the answer: a runaway reply costs money
        started = time.monotonic()
        try:
            parsed, completion = self._structured.chat.completions.create_with_completion(
                model=model,
                messages=messages,
                response_model=schema,
                max_retries=retries,
                **options,
            )
        except (openai.OpenAIError, InstructorError) as e:
            raise _to_ai_error(e) from e
        return parsed, self._result(completion, model, started)

    def _result(self, completion, model: str, started: float) -> ChatResult:
        latency = int((time.monotonic() - started) * 1000)
        try:
            text = completion.choices[0].message.content or ""
        except (AttributeError, IndexError):
            raise AIError("bad-response", "Unexpected chat response shape.") from None
        usage = getattr(completion, "usage", None)
        result = ChatResult(
            text=text,
            model=model,
            prompt_tokens=getattr(usage, "prompt_tokens", None),
            completion_tokens=getattr(usage, "completion_tokens", None),
            cost=_extra_cost(completion),
            latency_ms=latency,
        )
        log.info(
            "chat model=%s prompt_tokens=%s completion_tokens=%s cost=%s latency_ms=%d",
            model,
            result.prompt_tokens,
            result.completion_tokens,
            result.cost,
            latency,
        )
        return result

    # -- embeddings -----------------------------------------------------------------------------
    def embed(self, texts: list[str], *, model: str | None = None) -> EmbedResult:
        model = model or self.cfg.embedding_model
        started = time.monotonic()
        vectors: list[list[float]] = []
        cost = 0.0
        for i in range(0, len(texts), _EMBED_BATCH):
            batch = texts[i : i + _EMBED_BATCH]
            try:
                res = self._embed.embeddings.create(
                    model=model, input=batch, encoding_format="float"
                )
            except openai.OpenAIError as e:
                raise _to_ai_error(e) from e
            rows = sorted(res.data, key=lambda r: r.index)
            if len(rows) != len(batch):
                raise AIError("bad-response", "Embeddings count does not match the input.")
            vectors.extend([float(x) for x in r.embedding] for r in rows)
            cost += _extra_cost(res) or 0.0
        latency = int((time.monotonic() - started) * 1000)
        log.info("embed model=%s texts=%d cost=%s latency_ms=%d", model, len(texts), cost, latency)
        return EmbedResult(vectors=vectors, model=model, cost=cost or None, latency_ms=latency)
