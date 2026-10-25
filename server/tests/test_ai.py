import json
import logging

import httpx
import pytest
from pydantic import BaseModel, ValidationError

from app.ai.eden import AIError, ChatResult, EdenClient, EmbedResult
from app.config import AIConfig

KEY = "sk-test-very-secret-key"
CFG = AIConfig(
    chat_model="azure/gpt-4o-mini", embedding_model="ovhcloud/Qwen3-Embedding-8B", max_retries=2
)
NO_RETRY = CFG.model_copy(update={"max_retries": 0})
FAST = {"retry-after-ms": "1"}  # makes the SDK's retry backoff instant in tests


def completion(text="pong", **extra):
    return {
        "id": "x",
        "object": "chat.completion",
        "created": 0,
        "model": "azure/gpt-4o-mini",
        "choices": [
            {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}
        ],
        "usage": {"prompt_tokens": 14, "completion_tokens": 2, "total_tokens": 16},
        "cost": 3.6e-06,
        **extra,
    }


def client_for(handler, cfg=CFG):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return EdenClient(cfg, KEY, http_client=http)


def test_chat_sends_key_model_and_returns_usage_and_cost():
    seen = {}

    def handler(req: httpx.Request):
        seen["auth"] = req.headers["authorization"]
        seen["path"] = req.url.path
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=completion())

    r = client_for(handler).chat([{"role": "user", "content": "hi"}], max_tokens=10)
    assert isinstance(r, ChatResult)
    assert (r.text, r.prompt_tokens, r.completion_tokens, r.cost) == ("pong", 14, 2, 3.6e-06)
    assert seen["auth"] == f"Bearer {KEY}"
    assert seen["path"] == "/v3/llm/chat/completions"
    assert seen["body"]["model"] == "azure/gpt-4o-mini" and seen["body"]["max_tokens"] == 10


def test_retries_on_429_then_succeeds():
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, json={"error": {"message": "slow down"}}, headers=FAST)
        return httpx.Response(200, json=completion())

    assert client_for(handler).chat([{"role": "user", "content": "a"}]).text == "pong"
    assert len(calls) == 3


def test_rate_limit_after_retries_is_a_clear_error():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(429, json={"error": {"message": "slow down"}}, headers=FAST)

    with pytest.raises(AIError) as e:
        client_for(handler).chat([{"role": "user", "content": "a"}])
    assert e.value.kind == "rate-limit" and len(calls) == 3  # 1 try + 2 retries


def test_server_errors_are_retried_then_reported():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503, json={"error": {"message": "down"}}, headers=FAST)

    with pytest.raises(AIError) as e:
        client_for(handler).chat([{"role": "user", "content": "a"}])
    assert e.value.kind == "http" and e.value.status == 503 and len(calls) == 3


def test_auth_error_is_not_retried_and_never_leaks_the_key():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    with pytest.raises(AIError) as e:
        client_for(handler).chat([{"role": "user", "content": "a"}])
    assert e.value.kind == "auth" and len(calls) == 1
    assert KEY not in e.value.message


def test_bad_request_carries_the_provider_message():
    def handler(req):
        return httpx.Response(400, json={"error": {"message": "model not found"}})

    with pytest.raises(AIError) as e:
        client_for(handler).chat([{"role": "user", "content": "a"}])
    assert e.value.kind == "http" and e.value.status == 400
    assert "model not found" in e.value.message


def test_network_errors_become_ai_errors():
    def handler(req):
        raise httpx.ConnectError("boom")

    with pytest.raises(AIError) as e:
        client_for(handler, NO_RETRY).chat([{"role": "user", "content": "a"}])
    assert e.value.kind == "network"


class Out(BaseModel):
    skills: list[str]


def test_chat_json_returns_a_validated_model_in_json_mode():
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json=completion('{"skills": ["Python", "SQL"]}'))

    out, res = client_for(handler).chat_json([{"role": "user", "content": "x"}], Out)
    assert out.skills == ["Python", "SQL"] and res.cost == 3.6e-06
    assert bodies[0]["response_format"] == {"type": "json_object"}


def test_chat_json_re_asks_with_the_validation_error_then_succeeds():
    replies = iter(['{"skills": "python"}', '{"skills": ["Python"]}'])
    sent = []

    def handler(req):
        sent.append(json.loads(req.content)["messages"])
        return httpx.Response(200, json=completion(next(replies)))

    out, _ = client_for(handler).chat_json([{"role": "user", "content": "x"}], Out)
    assert out.skills == ["Python"]
    assert len(sent) == 2
    # Instructor feeds the validation problem back to the model on the second attempt.
    assert "skills" in json.dumps(sent[1]) and len(sent[1]) > len(sent[0])


def test_chat_json_gives_up_after_the_retries_with_a_bad_response_error():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(200, json=completion("not json at all"))

    with pytest.raises(AIError) as e:
        client_for(handler).chat_json([{"role": "user", "content": "x"}], Out, retries=1)
    assert e.value.kind == "bad-response"
    assert len(calls) == 2  # first try + one re-ask


def test_chat_json_transport_errors_use_the_same_error_type():
    def handler(req):
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    with pytest.raises(AIError) as e:
        client_for(handler).chat_json([{"role": "user", "content": "x"}], Out)
    assert e.value.kind == "auth"


def embeddings_body(rows, cost=1e-07):
    return {
        "object": "list",
        "model": "ovhcloud/Qwen3-Embedding-8B",
        "data": [{"object": "embedding", "index": i, "embedding": v} for i, v in rows],
        "usage": {"prompt_tokens": 1, "total_tokens": 1},
        "cost": cost,
    }


def test_embeddings_keep_input_order_batch_large_inputs_and_sum_cost():
    batches, paths = [], []

    def handler(req):
        paths.append(req.url.path)
        texts = json.loads(req.content)["input"]
        batches.append(len(texts))
        rows = [(i, [float(t.split("-")[1]), 0.5]) for i, t in enumerate(texts)]
        return httpx.Response(200, json=embeddings_body(list(reversed(rows))))  # shuffled

    texts = [f"t-{i}" for i in range(70)]
    res = client_for(handler).embed(texts)
    assert isinstance(res, EmbedResult)
    assert batches == [32, 32, 6] and set(paths) == {"/v3/embeddings"}
    assert [v[0] for v in res.vectors] == [float(i) for i in range(70)]
    assert res.cost == pytest.approx(3e-07)


def test_embeddings_reject_a_mismatched_response():
    c = client_for(lambda req: httpx.Response(200, json=embeddings_body([(0, [1.0])])))
    with pytest.raises(AIError) as e:
        c.embed(["a", "b"])
    assert e.value.kind == "bad-response"


def test_embedding_errors_use_the_same_error_type():
    c = client_for(lambda req: httpx.Response(401, json={"error": {"message": "bad key"}}))
    with pytest.raises(AIError) as e:
        c.embed(["a"])
    assert e.value.kind == "auth"


def test_logs_contain_no_prompt_completion_or_key(caplog):
    caplog.set_level(logging.DEBUG)
    client_for(lambda req: httpx.Response(200, json=completion("SECRET-COMPLETION"))).chat(
        [{"role": "user", "content": "SECRET-PROMPT"}]
    )
    logs = caplog.text
    assert "chat model=azure/gpt-4o-mini" in logs
    for secret in ("SECRET-PROMPT", "SECRET-COMPLETION", KEY):
        assert secret not in logs


def test_logs_contain_no_model_output_when_structured_output_fails(caplog):
    caplog.set_level(logging.DEBUG)
    c = client_for(lambda req: httpx.Response(200, json=completion("SECRET-OUTPUT not json")))
    with pytest.raises(AIError):
        c.chat_json([{"role": "user", "content": "SECRET-PROMPT"}], Out, retries=1)
    for secret in ("SECRET-OUTPUT", "SECRET-PROMPT", KEY):
        assert secret not in caplog.text


def test_structured_mode_is_validated():
    with pytest.raises(ValidationError):
        AIConfig(chat_model="a/b", embedding_model="c/d", structured_mode="magic")
    assert AIConfig(chat_model="a/b", embedding_model="c/d").structured_mode == "json"


# --- API endpoints ------------------------------------------------------------------------------
class FakeClient:
    def chat(self, messages, **kw):
        return ChatResult("pong", "azure/gpt-4o-mini", 1, 1, 0.0, 12)

    def embed(self, texts, **kw):
        return EmbedResult([[0.1] * 4096], "ovhcloud/Qwen3-Embedding-8B", 0.0, 9)


def test_ai_endpoints_require_token(client):
    assert client.get("/ai/status").status_code == 401
    assert client.post("/ai/ping").status_code == 401


def test_status_without_key_explains_why(client):
    body = client.get("/ai/status", headers=client.bearer).json()
    assert body["configured"] is False
    assert "EDENAI_API_KEY" in body["reason"]
    assert body["chat_model"] == "azure/gpt-4o-mini"
    assert body["embedding_model"] == "ovhcloud/Qwen3-Embedding-8B"
    assert "key" not in json.dumps({k: v for k, v in body.items() if k != "reason"}).lower()


def test_ping_without_key_reports_failure_without_calling_out(client):
    body = client.post("/ai/ping", headers=client.bearer).json()
    assert body["chat"]["ok"] is False and body["embedding"]["ok"] is False
    assert "EDENAI_API_KEY" in body["chat"]["detail"]


def test_ping_with_working_client(client):
    client.app.state.ai = FakeClient()
    client.app.state.ai_reason = None
    body = client.post("/ai/ping", headers=client.bearer).json()
    assert body["chat"] == {
        "ok": True,
        "model": "azure/gpt-4o-mini",
        "latency_ms": 12,
        "detail": "pong",
        "kind": None,
        "source": None,
        "hint": None,
    }
    assert body["embedding"]["detail"] == "4096 dimensions"


def test_ping_reports_one_model_failing_independently(client):
    class Half(FakeClient):
        def embed(self, texts, **kw):
            raise AIError("http", "Eden AI returned HTTP 400: model not found", 400)

    client.app.state.ai = Half()
    client.app.state.ai_reason = None
    body = client.post("/ai/ping", headers=client.bearer).json()
    assert body["chat"]["ok"] is True
    assert body["embedding"] == {
        "ok": False,
        "model": "ovhcloud/Qwen3-Embedding-8B",
        "latency_ms": None,
        "detail": "Eden AI returned HTTP 400: model not found",
        "kind": "http",
        "source": "ai",
        "hint": AIError("http", "x", 400).hint,
    }
    assert "config.yaml" in body["embedding"]["hint"]


def test_ping_without_key_carries_kind_and_hint(client):
    part = client.post("/ai/ping", headers=client.bearer).json()["chat"]
    assert part["kind"] == "not-configured" and "server/.env" in part["hint"]
    assert part["source"] == "server"  # our setup, not a provider failure
