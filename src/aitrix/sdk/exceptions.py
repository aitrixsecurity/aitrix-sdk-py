"""Typed exception taxonomy for the Aitrix SDK.

Maps the gateway's stable error contract — produced once by
``GovernanceError.serialize()`` and surfaced identically on ``/chat`` and
``/v1`` (PLAN-AITRIX-SDK Change C) — onto Python exceptions. The error body
shape is::

    { "error": { "message", "type", "code", "request_id",
                 "_suggestion"?, "_requested_model"?, "_allowed_models"?,
                 "_policy_result"? } }

All exceptions subclass :class:`AitrixError`, so callers can catch broadly or
narrowly. Mapping is driven by the stable ``code`` first, then HTTP status —
never by the human ``message`` (which is not a contract).
"""

from __future__ import annotations

from typing import Any, Optional


class AitrixError(Exception):
    """Base for every error raised by the SDK."""

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        code: Optional[str] = None,
        request_id: Optional[str] = None,
        body: Optional[dict] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.request_id = request_id
        self.body = body or {}


class AuthenticationError(AitrixError):
    """Missing/invalid API key (HTTP 401)."""


class PermissionDeniedError(AitrixError):
    """Authenticated but not allowed — policy-rule denial (HTTP 403).

    Carries the firewall-style code (``POLICY_DENIED``, ``IMPLICIT_DENY``,
    ``MODEL_NOT_ALLOWED``, ``NO_POLICY_RULES``, ``NO_GROUP_ASSIGNED``).
    """


class PolicyBlockError(AitrixError):
    """Request/response blocked by a guardrail — DLP/PII, content, injection,
    or an integration fail-closed (``INTEGRATION_FAILURE``).

    ``policy_result`` holds the engine-level detail when present.
    """

    def __init__(self, *args: Any, policy_result: Optional[dict] = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.policy_result = policy_result


class QuotaExceededError(AitrixError):
    """Budget/quota exhausted (HTTP 402, or 429 with a quota code)."""


class RateLimitError(AitrixError):
    """Too many requests (HTTP 429)."""


class ModelNotFoundError(AitrixError):
    """Requested model is unknown or unavailable (HTTP 404/400)."""

    def __init__(
        self,
        *args: Any,
        suggested_model: Optional[str] = None,
        allowed_models: Optional[list] = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.suggested_model = suggested_model
        self.allowed_models = allowed_models


class UpstreamError(AitrixError):
    """The upstream provider failed (HTTP 502)."""


class APIError(AitrixError):
    """Unexpected server error (HTTP 5xx) or otherwise unclassified."""


# Codes that mean "blocked by a guardrail" regardless of HTTP status.
_POLICY_CODES = {"INTEGRATION_FAILURE", "pii_policy_violation", "content_filter"}
# Codes that mean "policy-rule denial".
_FIREWALL_CODES = {
    "POLICY_DENIED",
    "IMPLICIT_DENY",
    "MODEL_NOT_ALLOWED",
    "NO_POLICY_RULES",
    "NO_GROUP_ASSIGNED",
}
_QUOTA_CODES = {"QUOTA_EXCEEDED", "BUDGET_EXHAUSTED", "insufficient_quota"}
_MODEL_CODES = {"MODEL_NOT_FOUND", "model_not_found", "model_not_available"}


def error_from_response(status_code: int, body: Any) -> AitrixError:
    """Build the most specific exception for an error response."""
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, str):
        err = {"message": err}
    if not isinstance(err, dict):
        err = {}

    message = err.get("message") or f"Aitrix API error (HTTP {status_code})"
    code = err.get("code")
    request_id = err.get("request_id")
    common = dict(status_code=status_code, code=code, request_id=request_id, body=body if isinstance(body, dict) else {})

    # 1) Map by stable code first (status-independent).
    if code in _FIREWALL_CODES:
        return PermissionDeniedError(message, **common)
    if code in _POLICY_CODES:
        return PolicyBlockError(message, policy_result=err.get("_policy_result"), **common)
    if code in _QUOTA_CODES:
        return QuotaExceededError(message, **common)
    if code in _MODEL_CODES:
        return ModelNotFoundError(
            message,
            suggested_model=err.get("_requested_model") or err.get("suggested_model"),
            allowed_models=err.get("_allowed_models") or err.get("allowed_models"),
            **common,
        )

    # 2) Fall back to HTTP status.
    if status_code == 401:
        return AuthenticationError(message, **common)
    if status_code == 402:
        return QuotaExceededError(message, **common)
    if status_code == 429:
        return RateLimitError(message, **common)
    if status_code == 403:
        if err.get("_policy_result") or err.get("type") == "content_filter":
            return PolicyBlockError(message, policy_result=err.get("_policy_result"), **common)
        return PermissionDeniedError(message, **common)
    if status_code in (400, 404):
        if err.get("_policy_result") or err.get("type") == "content_filter":
            return PolicyBlockError(message, policy_result=err.get("_policy_result"), **common)
        return ModelNotFoundError(
            message,
            suggested_model=err.get("_requested_model"),
            allowed_models=err.get("_allowed_models"),
            **common,
        ) if status_code == 404 else AitrixError(message, **common)
    if status_code == 502:
        return UpstreamError(message, **common)
    if status_code >= 500:
        return APIError(message, **common)
    return AitrixError(message, **common)
