"""Offline tests against the exact contract verified live on LLM-1.

Uses httpx MockTransport so no gateway is required. The success-body fixture is
a trimmed copy of a real ``/v1`` response (Changes A/B), and the error fixtures
mirror ``GovernanceError.serialize()`` (Change C).
"""

import json

import httpx
import pytest

from aitrix.sdk import (
    Aitrix,
    AsyncAitrix,
    AuthenticationError,
    ModelNotFoundError,
    PermissionDeniedError,
    PolicyBlockError,
    QuotaExceededError,
)

BASE = "https://gw.test/v1"
KEY = "sk-test"

SUCCESS_BODY = {
    "id": "chatcmpl-abc",
    "object": "chat.completion",
    "created": 0,
    "model": "grok-4",
    "choices": [
        {"index": 0, "message": {"role": "assistant", "content": "Hi there friend"}, "finish_reason": "stop"}
    ],
    "usage": {"prompt_tokens": 168, "completion_tokens": 3, "total_tokens": 171},
    "_provider": "xai",
    "_internal_message_id": "4654",
    "aitrix_metadata": {
        "request_id": "req-1",
        "provider_selected": "xai",
        "model_resolved": "grok-4",
        "cached": False,
        "cost_usd": 0.000549,
        "input_cost_usd": 0.0004,
        "output_cost_usd": 0.0001,
        "pii_detected": False,
        "redaction_applied": False,
        "entity_types_detected": [],
        "input_violation": False,
        "output_violation": False,
        "output_action": "allow",
        "policy_rule_id": "269ba894",
        "is_agent": False,
        "latency": {"total_ms": 5461, "input_guardrails_ms": 1656, "provider_ms": 1849,
                    "output_guardrails_ms": 1956, "pii_ms": 0},
        "tokens": {"prompt": 168, "completion": 3, "total": 171},
        # a field the client doesn't know about yet — must be preserved, not crash
        "future_field": "ok",
    },
}


def _transport(status: int, body: dict) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=body)
    return httpx.MockTransport(handler)


def _client(status: int, body: dict) -> Aitrix:
    http = httpx.Client(transport=_transport(status, body))
    return Aitrix(api_key=KEY, base_url=BASE, http_client=http)


def test_success_parses_content_usage_and_metadata():
    c = _client(200, SUCCESS_BODY)
    resp = c.chat.create(model="grok/grok-4", messages=[{"role": "user", "content": "hi"}])
    assert resp.content == "Hi there friend"
    assert resp.usage.prompt_tokens == 168 and resp.usage.completion_tokens == 3
    m = resp.aitrix_metadata
    assert m.cost_usd == pytest.approx(0.000549)
    assert m.output_action == "allow"
    assert m.latency.total_ms == 5461 and m.latency.provider_ms == 1849
    assert m.tokens.total == 171
    # forward-compatibility: unknown key kept on .raw, didn't crash
    assert m.raw["future_field"] == "ok"


def test_openai_drop_in_alias():
    c = _client(200, SUCCESS_BODY)
    resp = c.chat.completions.create(model="grok/grok-4", messages=[{"role": "user", "content": "hi"}])
    assert resp.content == "Hi there friend"


def test_missing_key_raises():
    import os
    old = os.environ.pop("AITRIX_API_KEY", None)
    try:
        from aitrix.sdk import AitrixError
        with pytest.raises(AitrixError):
            Aitrix(api_key=None, base_url=BASE)
    finally:
        if old is not None:
            os.environ["AITRIX_API_KEY"] = old


def test_policy_block_from_integration_failure():
    body = {"error": "Request blocked: Guardrail integrations unavailable",
            "code": "INTEGRATION_FAILURE", "request_id": "r9",
            "_policy_result": {"action": "block"}}
    # /chat-style flat body also handled (error as string under "error")
    c = _client(503, {"error": {"message": body["error"], "code": "INTEGRATION_FAILURE",
                                "request_id": "r9", "_policy_result": {"action": "block"}}})
    with pytest.raises(PolicyBlockError) as ei:
        c.chat.create(model="x", messages=[])
    assert ei.value.code == "INTEGRATION_FAILURE"
    assert ei.value.request_id == "r9"
    assert ei.value.policy_result == {"action": "block"}


def test_firewall_denial_maps_to_permission_denied():
    c = _client(403, {"error": {"message": "denied", "code": "IMPLICIT_DENY", "request_id": "r1"}})
    with pytest.raises(PermissionDeniedError) as ei:
        c.chat.create(model="x", messages=[])
    assert ei.value.code == "IMPLICIT_DENY"


def test_quota_and_auth_and_model_status_mapping():
    with pytest.raises(QuotaExceededError):
        _client(402, {"error": {"message": "no budget"}}).chat.create(model="x", messages=[])
    with pytest.raises(AuthenticationError):
        _client(401, {"error": {"message": "no key"}}).chat.create(model="x", messages=[])
    with pytest.raises(ModelNotFoundError):
        _client(404, {"error": {"message": "nope", "_requested_model": "foo"}}).chat.create(model="foo", messages=[])


def test_models_list_parses_and_sends_filters():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, json={"object": "list", "data": [
            {"id": "grok-4", "_provider": "grok", "_supports_thinking": True,
             "_context_window": 256000, "_input_cost_per_token": 1.25e-06, "_output_cost_per_token": 2.5e-06},
        ]})

    c = Aitrix(api_key=KEY, base_url=BASE, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    models = c.models.list(provider="xai", capability="thinking", family="grok")
    assert "provider=xai" in captured["url"] and "capability=thinking" in captured["url"] and "family=grok" in captured["url"]
    assert len(models) == 1
    m = models[0]
    assert m.id == "grok-4" and m.provider == "grok"
    assert m.supports_thinking is True
    assert m.context_window == 256000
    assert m.input_cost_per_token == pytest.approx(1.25e-06)


def test_streaming_yields_deltas_and_captures_metadata():
    sse = (
        'data: {"id":"c1","object":"chat.completion.chunk","choices":[{"index":0,"delta":{"role":"assistant"},"finish_reason":null}]}\n\n'
        'data: {"id":"c1","object":"chat.completion.chunk","choices":[{"index":0,"delta":{"content":"Hi "},"finish_reason":null}]}\n\n'
        'data: {"id":"c1","object":"chat.completion.chunk","choices":[{"index":0,"delta":{"content":"there"},"finish_reason":null}]}\n\n'
        'data: {"id":"c1","object":"chat.completion.chunk","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n'
        'data: {"id":"c1","object":"chat.completion.chunk","choices":[],"usage":{"prompt_tokens":5,"completion_tokens":2,"total_tokens":7},"aitrix_metadata":{"cost_usd":0.0003,"output_action":"allow"}}\n\n'
        'data: [DONE]\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["stream"] is True
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    c = Aitrix(api_key=KEY, base_url=BASE, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    stream = c.chat.create(model="grok/grok-4", messages=[{"role": "user", "content": "hi"}], stream=True)
    pieces = list(stream)
    assert pieces == ["Hi ", "there"]
    assert stream.content == "Hi there"
    assert stream.usage.total_tokens == 7
    assert stream.aitrix_metadata.cost_usd == pytest.approx(0.0003)
    assert stream.aitrix_metadata.output_action == "allow"


@pytest.mark.asyncio
async def test_async_success():
    http = httpx.AsyncClient(transport=_transport(200, SUCCESS_BODY))
    c = AsyncAitrix(api_key=KEY, base_url=BASE, http_client=http)
    resp = await c.chat.create(model="grok/grok-4", messages=[{"role": "user", "content": "hi"}])
    assert resp.content == "Hi there friend"
    assert resp.aitrix_metadata.cost_usd == pytest.approx(0.000549)
    await c.aclose()
