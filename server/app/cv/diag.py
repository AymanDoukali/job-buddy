"""Instrumentation of the tailoring pipeline: which stage spent what.

A `Recorder` follows one run. It wraps the AI client (`wrap`) so that every call is logged with its
stage, model, tokens, cost and latency WITHOUT changing a single argument of the call, and it wraps
the XeLaTeX function (`counted`) so that every run is counted by kind. Stages follow each other:
`rec.mark("write")` ends the previous stage and starts this one; the writer threads share the stage
of the main thread, so their calls are attributed to it.

Nothing here keeps prompts or model output: only numbers, model names and schema names.
"""

import functools
import threading
import time
from collections.abc import Callable

from app.ai.eden import AIError
from app.cv.schemas import CallDiag, Diagnostics, Metrics, StageDiag


class RecordingClient:
    """The AI client, with every `chat` / `chat_json` call reported to the recorder."""

    def __init__(self, inner, recorder: "Recorder"):
        self._inner = inner
        self._rec = recorder

    def __getattr__(self, name):  # cfg, embed, anything else: the real client
        return getattr(self._inner, name)

    def chat_json(self, messages, schema, **kw):
        return self._rec.record(
            getattr(schema, "__name__", str(schema)), kw.get("model"), self._inner.chat_json,
            messages, schema, **kw,
        )  # fmt: skip

    def embed(self, texts, **kw):
        return self._rec.record("embed", kw.get("model"), self._inner.embed, texts, **kw)

    def chat(self, messages, **kw):
        return self._rec.record("text", kw.get("model"), self._inner.chat, messages, **kw)


class _Stage:
    def __init__(self, name: str, ai: bool):
        self.name = name
        self.ai = ai
        self.ms = 0
        self.counters: dict[str, int] = {}


class Recorder:
    def __init__(self, pipeline: str = "legacy", default_model: str = ""):
        self.pipeline = pipeline
        self._default_model = default_model
        self._lock = threading.Lock()
        self._stages: dict[str, _Stage] = {}
        self._order: list[str] = []
        self._calls: list[CallDiag] = []
        self._current = "setup"
        self._opened: tuple[_Stage, float] | None = None
        self._started = time.monotonic()
        self.compiles: dict[str, int] = {}
        self.fitted_by = ""

    # -- stages ----------------------------------------------------------------------------
    def _get(self, name: str, cacheable: bool = False) -> _Stage:
        st = self._stages.get(name)
        if st is None:
            st = self._stages[name] = _Stage(name, cacheable)
            self._order.append(name)
        st.ai = st.ai or cacheable
        return st

    def _close(self, now: float) -> None:
        if self._opened is not None:
            st, since = self._opened
            st.ms += int((now - since) * 1000)
            self._opened = None

    def mark(self, name: str, *, cacheable: bool = False) -> None:
        """Start stage `name` (the previous one ends here). `cacheable=True` marks a stage whose
        model call may be answered from the cache: with no call at all it is reported as cached."""
        now = time.monotonic()
        with self._lock:
            self._close(now)
            st = self._get(name, cacheable)
            self._current = name
            self._opened = (st, now)

    def count(self, key: str, n: int = 1, stage: str | None = None) -> None:
        """A counter of the current stage (or of `stage`): fallbacks, refusals..."""
        with self._lock:
            c = self._get(stage or self._current).counters
            c[key] = c.get(key, 0) + n

    # -- calls -----------------------------------------------------------------------------
    def wrap(self, client):
        return RecordingClient(client, self)

    def record(self, schema_name: str, asked_model: str | None, fn: Callable, /, *args, **kw):
        stage = self._current
        used = asked_model or self._default_model
        try:
            result = fn(*args, **kw)
        except AIError as e:
            self._add(CallDiag(stage=stage, model=used, schema_name=schema_name, error=e.kind))
            raise
        chat = result[1] if isinstance(result, tuple) else result
        self._add(
            CallDiag(
                stage=stage,
                model=getattr(chat, "model", None) or used,
                schema_name=schema_name,
                prompt_tokens=getattr(chat, "prompt_tokens", None),
                completion_tokens=getattr(chat, "completion_tokens", None),
                cost=getattr(chat, "cost", None),
                latency_ms=int(getattr(chat, "latency_ms", 0) or 0),
            )
        )
        return result

    def _add(self, call: CallDiag) -> None:
        with self._lock:
            self._calls.append(call)
            self._get(call.stage)

    # -- XeLaTeX ---------------------------------------------------------------------------
    def counted(self, kind: str) -> Callable[[Callable], Callable]:
        """Decorator for a compile function: adds one run of `kind` per call."""

        def decorate(fn: Callable) -> Callable:
            @functools.wraps(fn)
            def run(*args, **kw):
                self.add_compile(kind)
                return fn(*args, **kw)

            return run

        return decorate

    def add_compile(self, kind: str, n: int = 1) -> None:
        with self._lock:
            self.compiles[kind] = self.compiles.get(kind, 0) + n

    # -- result ----------------------------------------------------------------------------
    def finish(self, metrics: Metrics | None = None) -> Diagnostics:
        with self._lock:
            self._close(time.monotonic())
        stages = []
        for name in self._order:
            st = self._stages[name]
            calls = [c for c in self._calls if c.stage == name]
            stages.append(
                StageDiag(
                    name=name,
                    ms=st.ms,
                    calls=len(calls),
                    failed=sum(c.error is not None for c in calls),
                    prompt_tokens=sum(c.prompt_tokens or 0 for c in calls),
                    completion_tokens=sum(c.completion_tokens or 0 for c in calls),
                    cost=round(sum(c.cost or 0.0 for c in calls), 6),
                    cached=st.ai and not calls,
                    counters=dict(st.counters),
                )
            )
        return Diagnostics(
            pipeline=self.pipeline,
            fitted_by=self.fitted_by,
            total_ms=int((time.monotonic() - self._started) * 1000),
            calls=len(self._calls),
            prompt_tokens=sum(s.prompt_tokens for s in stages),
            completion_tokens=sum(s.completion_tokens for s in stages),
            cost=round(sum(s.cost for s in stages), 6),
            compiles=dict(self.compiles),
            stages=stages,
            call_log=list(self._calls),
            metrics=metrics,
        )
