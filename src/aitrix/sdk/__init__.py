"""Aitrix Python SDK.

    from aitrix.sdk import Aitrix
    client = Aitrix(api_key="sk-...", base_url="https://gateway.example/v1")
    resp = client.chat.create(model="openai/gpt-4o-mini",
                              messages=[{"role": "user", "content": "hi"}])
    print(resp.content)
    print(resp.aitrix_metadata.cost_usd)
"""

from ._version import __version__
from .client import Aitrix, AsyncAitrix, AsyncChatStream, ChatStream
from .models import AitrixMetadata, ChatResponse, Latency, Model, Tokens, Usage
from .exceptions import (
    AitrixError,
    APIError,
    AuthenticationError,
    ModelNotFoundError,
    PermissionDeniedError,
    PolicyBlockError,
    QuotaExceededError,
    RateLimitError,
    UpstreamError,
)

__all__ = [
    "__version__",
    "Aitrix",
    "AsyncAitrix",
    "ChatStream",
    "AsyncChatStream",
    "AitrixMetadata",
    "ChatResponse",
    "Latency",
    "Model",
    "Tokens",
    "Usage",
    "AitrixError",
    "APIError",
    "AuthenticationError",
    "ModelNotFoundError",
    "PermissionDeniedError",
    "PolicyBlockError",
    "QuotaExceededError",
    "RateLimitError",
    "UpstreamError",
]
