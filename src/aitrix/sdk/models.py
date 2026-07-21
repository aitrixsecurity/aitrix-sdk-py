"""Typed response models for the Aitrix SDK.

The gateway returns an OpenAI-shaped body plus one extra ``aitrix_metadata``
object (PLAN-AITRIX-SDK Changes A/B). These dataclasses lift that into typed
objects. ``from_dict`` filters unknown keys so a newer server that adds fields
never breaks an older client (forward-compatible).
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import Any, List, Optional


def _only_known(cls, d: dict) -> dict:
    """Keep only keys that are declared fields of ``cls``."""
    known = {f.name for f in fields(cls)}
    return {k: v for k, v in (d or {}).items() if k in known}


@dataclass
class Latency:
    total_ms: Optional[int] = None
    input_guardrails_ms: Optional[int] = None
    provider_ms: Optional[int] = None
    output_guardrails_ms: Optional[int] = None
    pii_ms: Optional[int] = None

    @classmethod
    def from_dict(cls, d: Optional[dict]) -> "Latency":
        return cls(**_only_known(cls, d or {}))


@dataclass
class Tokens:
    prompt: Optional[int] = None
    completion: Optional[int] = None
    total: Optional[int] = None

    @classmethod
    def from_dict(cls, d: Optional[dict]) -> "Tokens":
        return cls(**_only_known(cls, d or {}))


@dataclass
class AitrixMetadata:
    """Inline governance metadata — the differentiator vs. a plain proxy."""

    request_id: Optional[str] = None
    provider_selected: Optional[str] = None
    model_resolved: Optional[str] = None
    cached: bool = False
    cost_usd: float = 0.0
    input_cost_usd: float = 0.0
    output_cost_usd: float = 0.0
    pii_detected: bool = False
    redaction_applied: bool = False
    entity_types_detected: List[str] = field(default_factory=list)
    input_violation: bool = False
    output_violation: bool = False
    output_action: Optional[str] = None
    policy_rule_id: Optional[str] = None
    is_agent: bool = False
    latency: Optional[Latency] = None
    tokens: Optional[Tokens] = None
    raw: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: Optional[dict]) -> "AitrixMetadata":
        d = d or {}
        kw = _only_known(cls, d)
        kw["latency"] = Latency.from_dict(d.get("latency"))
        kw["tokens"] = Tokens.from_dict(d.get("tokens"))
        kw["raw"] = dict(d)
        return cls(**kw)


@dataclass
class Model:
    """A model entry from GET /v1/models (OpenAI fields + Aitrix extensions)."""

    id: Optional[str] = None
    provider: Optional[str] = None
    description: Optional[str] = None
    context_window: Optional[int] = None
    max_tokens_default: Optional[int] = None
    supports_thinking: bool = False
    supports_web_search: bool = False
    supports_vision: bool = False
    input_cost_per_token: Optional[float] = None
    output_cost_per_token: Optional[float] = None
    raw: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: Optional[dict]) -> "Model":
        d = d or {}
        return cls(
            id=d.get("id"),
            provider=d.get("_provider") or d.get("owned_by"),
            description=d.get("_description"),
            context_window=d.get("_context_window"),
            max_tokens_default=d.get("_max_tokens_default"),
            supports_thinking=bool(d.get("_supports_thinking")),
            supports_web_search=bool(d.get("_supports_web_search")),
            supports_vision=bool(d.get("_supports_vision")),
            input_cost_per_token=d.get("_input_cost_per_token"),
            output_cost_per_token=d.get("_output_cost_per_token"),
            raw=dict(d),
        )


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    @classmethod
    def from_dict(cls, d: Optional[dict]) -> "Usage":
        return cls(**_only_known(cls, d or {}))


@dataclass
class ChatResponse:
    """An OpenAI-compatible chat completion, plus typed Aitrix metadata.

    Convenience: ``resp.content`` returns the assistant text;
    ``resp.aitrix_metadata`` the governance object; ``resp.raw`` the full body.
    """

    id: Optional[str] = None
    model: Optional[str] = None
    content: Optional[str] = None
    finish_reason: Optional[str] = None
    usage: Usage = field(default_factory=Usage)
    aitrix_metadata: AitrixMetadata = field(default_factory=AitrixMetadata)
    provider: Optional[str] = None
    raw: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, body: dict) -> "ChatResponse":
        body = body or {}
        choices = body.get("choices") or []
        first = choices[0] if choices else {}
        message = (first or {}).get("message") or {}
        return cls(
            id=body.get("id"),
            model=body.get("model"),
            content=message.get("content"),
            finish_reason=first.get("finish_reason"),
            usage=Usage.from_dict(body.get("usage")),
            aitrix_metadata=AitrixMetadata.from_dict(body.get("aitrix_metadata")),
            provider=body.get("_provider"),
            raw=dict(body),
        )
