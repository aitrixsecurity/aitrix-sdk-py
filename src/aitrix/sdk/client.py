"""Sync and async Aitrix clients.

Thin, OpenAI-compatible wrapper over the gateway's ``/v1`` surface. All
governance intelligence is server-side; this just types the request/response
contract and the error taxonomy.

    from aitrix.sdk import Aitrix
    client = Aitrix(api_key="sk-...", base_url="https://gateway.example/v1")
    resp = client.chat.create(model="openai/gpt-4o-mini",
                              messages=[{"role": "user", "content": "hi"}])
    print(resp.content)
    print(resp.aitrix_metadata.cost_usd, resp.aitrix_metadata.pii_detected)

``client.chat.completions.create(...)`` is a deliberate OpenAI drop-in alias.
"""

from __future__ import annotations

import json
import os
from typing import Any, Optional

import httpx

from ._version import __version__
from .exceptions import AitrixError, error_from_response
from .models import AitrixMetadata, ChatResponse, Model, Usage

DEFAULT_BASE_URL = "https://api.aitrix.ai/v1"
_CHAT_PATH = "/chat/completions"
_MODELS_PATH = "/models"


def _model_query(family, capability, provider) -> dict:
    return {k: v for k, v in (("family", family), ("capability", capability), ("provider", provider)) if v is not None}


def _models_from_body(body) -> list:
    if not isinstance(body, dict):
        return []
    return [Model.from_dict(m) for m in (body.get("data") or [])]


def _resolve(api_key: Optional[str], base_url: Optional[str]) -> tuple[str, str]:
    api_key = api_key or os.environ.get("AITRIX_API_KEY")
    if not api_key:
        raise AitrixError(
            "Missing API key. Pass api_key=... or set AITRIX_API_KEY."
        )
    base_url = (base_url or os.environ.get("AITRIX_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
    return api_key, base_url


def _headers(api_key: str, conversation_id: Optional[str] = None) -> dict:
    h = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": f"aitrix-python/{__version__}",
    }
    # One id across an agent's calls (LLM here + MCP tool calls) stitches the
    # steps into a SINGLE Aitrix trajectory. Sent only when set.
    if conversation_id:
        h["X-Aitrix-Conversation-Id"] = conversation_id
    return h


def _payload(model: str, messages: list, kwargs: dict) -> dict:
    # Pass through the standard OpenAI knobs plus any extra kwargs, dropping
    # None values so we never send nulls the server has to interpret.
    body: dict[str, Any] = {"model": model, "messages": messages}
    body.update({k: v for k, v in kwargs.items() if v is not None})
    return body


def _sse_payload(line: str) -> Optional[str]:
    """Return the data payload of an SSE line, or None for non-data lines."""
    if not line:
        return None
    if line.startswith("data:"):
        return line[len("data:"):].strip()
    return None


class ChatStream:
    """Iterator over streamed content deltas (sync).

    Yields assistant text pieces. After iteration completes, ``aitrix_metadata``
    and ``usage`` hold the governance metadata from the final chunk, and
    ``content`` is the full assembled text.
    """

    def __init__(self, http: httpx.Client, url: str, headers: dict, payload: dict) -> None:
        self._http, self._url, self._headers, self._payload = http, url, headers, payload
        self.aitrix_metadata: Optional[AitrixMetadata] = None
        self.usage: Optional[Usage] = None
        self.content: str = ""

    def __iter__(self):
        try:
            with self._http.stream("POST", self._url, json=self._payload, headers=self._headers) as resp:
                if resp.status_code >= 400:
                    resp.read()
                    try:
                        body = resp.json()
                    except ValueError:
                        body = {}
                    raise error_from_response(resp.status_code, body)
                for line in resp.iter_lines():
                    data = _sse_payload(line)
                    if data is None:
                        continue
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if chunk.get("aitrix_metadata"):
                        self.aitrix_metadata = AitrixMetadata.from_dict(chunk["aitrix_metadata"])
                    if chunk.get("usage"):
                        self.usage = Usage.from_dict(chunk["usage"])
                    for ch in (chunk.get("choices") or []):
                        piece = (ch.get("delta") or {}).get("content")
                        if piece:
                            self.content += piece
                            yield piece
        except httpx.HTTPError as e:
            raise AitrixError(f"Request failed: {e}") from e


class AsyncChatStream:
    """Async iterator over streamed content deltas. See :class:`ChatStream`."""

    def __init__(self, http: httpx.AsyncClient, url: str, headers: dict, payload: dict) -> None:
        self._http, self._url, self._headers, self._payload = http, url, headers, payload
        self.aitrix_metadata: Optional[AitrixMetadata] = None
        self.usage: Optional[Usage] = None
        self.content: str = ""

    async def __aiter__(self):
        try:
            async with self._http.stream("POST", self._url, json=self._payload, headers=self._headers) as resp:
                if resp.status_code >= 400:
                    await resp.aread()
                    try:
                        body = resp.json()
                    except ValueError:
                        body = {}
                    raise error_from_response(resp.status_code, body)
                async for line in resp.aiter_lines():
                    data = _sse_payload(line)
                    if data is None:
                        continue
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if chunk.get("aitrix_metadata"):
                        self.aitrix_metadata = AitrixMetadata.from_dict(chunk["aitrix_metadata"])
                    if chunk.get("usage"):
                        self.usage = Usage.from_dict(chunk["usage"])
                    for ch in (chunk.get("choices") or []):
                        piece = (ch.get("delta") or {}).get("content")
                        if piece:
                            self.content += piece
                            yield piece
        except httpx.HTTPError as e:
            raise AitrixError(f"Request failed: {e}") from e


def _to_response(status_code: int, body: Any) -> ChatResponse:
    if status_code >= 400:
        raise error_from_response(status_code, body)
    if not isinstance(body, dict):
        raise AitrixError(f"Unexpected non-JSON response (HTTP {status_code})", status_code=status_code)
    return ChatResponse.from_dict(body)


# --------------------------------------------------------------------------- #
# Sync
# --------------------------------------------------------------------------- #
class _Chat:
    def __init__(self, client: "Aitrix") -> None:
        self._client = client

    def create(self, *, model: str, messages: list, stream: bool = False, **kwargs: Any):
        """Create a completion. Returns ChatResponse, or a ChatStream if stream=True."""
        payload = _payload(model, messages, kwargs)
        if stream:
            payload["stream"] = True
            return self._client._stream_chat(payload)
        return self._client._post_chat(payload)

    @property
    def completions(self) -> "_Chat":
        # OpenAI drop-in: client.chat.completions.create == client.chat.create
        return self


class _Models:
    def __init__(self, client: "Aitrix") -> None:
        self._client = client

    def list(self, *, family: Optional[str] = None, capability: Optional[str] = None,
             provider: Optional[str] = None) -> list:
        """List available models, optionally filtered. Returns list[Model]."""
        return self._client._get_models(_model_query(family, capability, provider))


class Aitrix:
    """Synchronous client. Usable as a context manager."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        *,
        conversation_id: Optional[str] = None,
        timeout: float = 60.0,
        verify: bool = True,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        self.api_key, self.base_url = _resolve(api_key, base_url)
        # Optional trajectory-correlation id sent on every request (see _headers).
        self.conversation_id = conversation_id
        self._owns_client = http_client is None
        self._http = http_client or httpx.Client(timeout=timeout, verify=verify)
        self.chat = _Chat(self)
        self.models = _Models(self)

    def _post_chat(self, payload: dict) -> ChatResponse:
        try:
            resp = self._http.post(self.base_url + _CHAT_PATH, json=payload, headers=_headers(self.api_key, self.conversation_id))
        except httpx.HTTPError as e:  # transport-level (DNS, connect, timeout)
            raise AitrixError(f"Request failed: {e}") from e
        try:
            body = resp.json()
        except ValueError:
            body = {}
        return _to_response(resp.status_code, body)

    def _stream_chat(self, payload: dict) -> ChatStream:
        return ChatStream(self._http, self.base_url + _CHAT_PATH, _headers(self.api_key, self.conversation_id), payload)

    def _get_models(self, query: dict) -> list:
        try:
            resp = self._http.get(self.base_url + _MODELS_PATH, params=query, headers=_headers(self.api_key, self.conversation_id))
        except httpx.HTTPError as e:
            raise AitrixError(f"Request failed: {e}") from e
        try:
            body = resp.json()
        except ValueError:
            body = {}
        if resp.status_code >= 400:
            raise error_from_response(resp.status_code, body)
        return _models_from_body(body)

    def close(self) -> None:
        if self._owns_client:
            self._http.close()

    def __enter__(self) -> "Aitrix":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


# --------------------------------------------------------------------------- #
# Async
# --------------------------------------------------------------------------- #
class _AsyncChat:
    def __init__(self, client: "AsyncAitrix") -> None:
        self._client = client

    async def create(self, *, model: str, messages: list, stream: bool = False, **kwargs: Any):
        """Create a completion. Returns ChatResponse, or an AsyncChatStream if stream=True
        (await the call, then `async for` the stream)."""
        payload = _payload(model, messages, kwargs)
        if stream:
            payload["stream"] = True
            return self._client._stream_chat(payload)
        return await self._client._post_chat(payload)

    @property
    def completions(self) -> "_AsyncChat":
        return self


class _AsyncModels:
    def __init__(self, client: "AsyncAitrix") -> None:
        self._client = client

    async def list(self, *, family: Optional[str] = None, capability: Optional[str] = None,
                   provider: Optional[str] = None) -> list:
        return await self._client._get_models(_model_query(family, capability, provider))


class AsyncAitrix:
    """Asynchronous client. Usable as an async context manager."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        *,
        conversation_id: Optional[str] = None,
        timeout: float = 60.0,
        verify: bool = True,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.api_key, self.base_url = _resolve(api_key, base_url)
        self.conversation_id = conversation_id
        self._owns_client = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout, verify=verify)
        self.chat = _AsyncChat(self)
        self.models = _AsyncModels(self)

    async def _post_chat(self, payload: dict) -> ChatResponse:
        try:
            resp = await self._http.post(self.base_url + _CHAT_PATH, json=payload, headers=_headers(self.api_key, self.conversation_id))
        except httpx.HTTPError as e:
            raise AitrixError(f"Request failed: {e}") from e
        try:
            body = resp.json()
        except ValueError:
            body = {}
        return _to_response(resp.status_code, body)

    def _stream_chat(self, payload: dict) -> AsyncChatStream:
        return AsyncChatStream(self._http, self.base_url + _CHAT_PATH, _headers(self.api_key, self.conversation_id), payload)

    async def _get_models(self, query: dict) -> list:
        try:
            resp = await self._http.get(self.base_url + _MODELS_PATH, params=query, headers=_headers(self.api_key, self.conversation_id))
        except httpx.HTTPError as e:
            raise AitrixError(f"Request failed: {e}") from e
        try:
            body = resp.json()
        except ValueError:
            body = {}
        if resp.status_code >= 400:
            raise error_from_response(resp.status_code, body)
        return _models_from_body(body)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._http.aclose()

    async def __aenter__(self) -> "AsyncAitrix":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.aclose()
