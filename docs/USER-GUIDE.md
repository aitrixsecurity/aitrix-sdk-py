# Aitrix Python SDK — User Guide

`aitrix-sdk-py` is a thin, typed, **OpenAI-compatible** client for the Aitrix
gateway. You write normal chat-completion code; the gateway runs the full
governance pipeline (DLP/PII, policy, quota, guardrails, trajectory) and the SDK
surfaces the outcome — inline **governance metadata** on success and a stable,
**typed exception** on a block.

- Single runtime dependency: `httpx`. Ships typed (`py.typed`), no install-time code.
- Sync (`Aitrix`) and async (`AsyncAitrix`) clients with identical APIs.
- OpenAI drop-in alias: `client.chat.completions.create(...)`.

---

## 1. Install

`aitrix-sdk-py` itself is served only from **your own gateway's private package
index** — it is never on public PyPI.

```bash
pip install --extra-index-url https://<your-gateway>/sdk/simple/ \
            --trusted-host <your-gateway> \
            aitrix-sdk-py
```

- `--extra-index-url` adds your gateway's index *alongside* PyPI, so the one
  open-source dependency (`httpx`) resolves from PyPI as normal while
  `aitrix-sdk-py` comes only from your gateway. On an **air-gapped** host, point
  `--extra-index-url` at your internal mirror (which must also carry `httpx`).
- `--trusted-host` is only needed for a self-signed gateway certificate; drop it
  if the gateway uses a CA-trusted cert.

Upgrade later with the same flags: `pip install -U --extra-index-url … aitrix-sdk-py`.

**Or** install the wheel directly, no index config (pip still pulls `httpx` from PyPI):

```bash
pip install https://<your-gateway>/sdk/download/aitrix_sdk_py-<version>-py3-none-any.whl \
            --trusted-host <your-gateway>
```

To make the index permanent, add to `~/.pip/pip.conf` (or `pip.ini` on Windows):

```ini
[global]
extra-index-url = https://<your-gateway>/sdk/simple/
trusted-host = <your-gateway>
```

> Browse `https://<your-gateway>/sdk/` for the portal page (install command,
> downloads, and this guide). Pin a version in production
> (`aitrix-sdk-py==X.Y.Z`); since `--extra-index-url` also consults PyPI, pinning
> avoids any name-collision ambiguity.

---

## 2. Authenticate

The SDK talks to the gateway's `/v1` surface, which uses **API-key auth**. Get a
key from your Aitrix admin (an `api_keys` entry for your user/agent).

Configuration resolves from **arguments → environment → default**:

| Setting | Argument | Environment variable |
|---|---|---|
| API key | `api_key=` | `AITRIX_API_KEY` |
| Base URL (incl. `/v1`) | `base_url=` | `AITRIX_BASE_URL` |

```python
from aitrix.sdk import Aitrix

client = Aitrix(api_key="sk-...", base_url="https://your-gateway/v1")
# or rely on AITRIX_API_KEY / AITRIX_BASE_URL and just: Aitrix()
```

For a self-signed gateway in testing, pass `verify=False` (or your own
`http_client=httpx.Client(verify=...)`). Use real certs in production.

---

## 3. Quickstart

```python
from aitrix.sdk import Aitrix

client = Aitrix()  # reads AITRIX_API_KEY / AITRIX_BASE_URL
resp = client.chat.create(
    model="openai/gpt-4o-mini",
    messages=[{"role": "user", "content": "Say hi in three words."}],
)
print(resp.content)                        # assistant text
print(resp.usage.total_tokens)             # real token counts
print(resp.aitrix_metadata.cost_usd)       # what it cost
```

`client.chat.completions.create(...)` is an exact alias (OpenAI drop-in).

---

## 4. Governance metadata (`resp.aitrix_metadata`)

Every successful response carries the governance outcome — the differentiator
over a plain proxy:

| Field | Meaning |
|---|---|
| `request_id` | correlate with gateway audit logs / trajectory |
| `provider_selected` / `model_resolved` | what actually served the request |
| `cost_usd` / `input_cost_usd` / `output_cost_usd` | billed cost |
| `pii_detected` / `redaction_applied` / `entity_types_detected` | DLP outcome |
| `input_violation` / `output_violation` / `output_action` | guardrail outcome |
| `policy_rule_id` | which policy rule matched |
| `is_agent` | agent-session flag |
| `cached` | served from semantic cache |
| `latency` | `total_ms`, `input_guardrails_ms`, `provider_ms`, `output_guardrails_ms`, `pii_ms` |
| `tokens` | `prompt`, `completion`, `total` |

Unknown fields a newer gateway adds are preserved on `aitrix_metadata.raw` and
ignored by the typed fields (forward-compatible).

---

## 5. Streaming

```python
stream = client.chat.create(
    model="openai/gpt-4o-mini",
    messages=[{"role": "user", "content": "Write a haiku about governance."}],
    stream=True,
)
for piece in stream:                # yields assistant text deltas
    print(piece, end="", flush=True)

print()
print(stream.content)               # full assembled text
print(stream.usage.total_tokens)
print(stream.aitrix_metadata.cost_usd)   # governance metadata from the final chunk
```

Async:

```python
stream = await aclient.chat.create(..., stream=True)
async for piece in stream:
    ...
```

> The gateway runs the **full governance pipeline before streaming**, so all
> guardrails apply and a block is raised as an exception *before* any chunk. The
> trade-off: the response is complete (and checked) before the first chunk — you
> get the OpenAI SSE wire-format and final metadata, but not token-by-token
> latency yet. True passthrough is planned.

---

## 6. Listing models

```python
for m in client.models.list(provider="openai", capability="vision"):
    print(m.id, m.context_window, m.input_cost_per_token)
```

Filters (all optional, combinable):

| Filter | Matches |
|---|---|
| `provider` | exact provider (`openai`, `anthropic`, `xai`, …) |
| `family` | substring of the model id (e.g. `gpt`, `claude`) |
| `capability` | `thinking` \| `web_search` \| `vision` |

Each `Model` exposes `id`, `provider`, `description`, `context_window`,
`max_tokens_default`, `supports_thinking/web_search/vision`,
`input_cost_per_token`, `output_cost_per_token`, and `.raw`.

---

## 7. Error handling

Every error subclasses `AitrixError` and carries `status_code`, `code`,
`request_id`. Mapping is driven by the gateway's **stable error code**, not the
human message.

```python
from aitrix.sdk import (Aitrix, PolicyBlockError, QuotaExceededError,
                        RateLimitError, PermissionDeniedError,
                        ModelNotFoundError, AuthenticationError, AitrixError)

try:
    resp = client.chat.create(model="openai/gpt-4o-mini", messages=[...])
except PolicyBlockError as e:        # guardrail / DLP block
    print("blocked:", e.code, e.policy_result)
except PermissionDeniedError as e:   # policy denial (POLICY_DENIED / IMPLICIT_DENY / …)
    print("not allowed:", e.code)
except QuotaExceededError:
    print("out of budget")
except RateLimitError:
    print("slow down")
except ModelNotFoundError as e:
    print("bad model; try:", e.suggested_model)
except AitrixError as e:             # catch-all
    print(e.status_code, e.code, e.request_id)
```

| Exception | Trigger |
|---|---|
| `AuthenticationError` | 401 — missing/invalid key |
| `PermissionDeniedError` | 403 policy-rule denial (`POLICY_DENIED`, `IMPLICIT_DENY`, `MODEL_NOT_ALLOWED`, `NO_POLICY_RULES`, `NO_GROUP_ASSIGNED`) |
| `PolicyBlockError` | guardrail/DLP/content block, `INTEGRATION_FAILURE` (`.policy_result` has detail) |
| `QuotaExceededError` | 402 / `QUOTA_EXCEEDED` |
| `RateLimitError` | 429 |
| `ModelNotFoundError` | 404/400 unknown model (`.suggested_model`, `.allowed_models`) |
| `UpstreamError` | 502 — provider failure |
| `APIError` | other 5xx |

---

## 8. Configuration reference

```python
Aitrix(
    api_key=None,        # → AITRIX_API_KEY
    base_url=None,       # → AITRIX_BASE_URL → default
    timeout=60.0,        # seconds
    verify=True,         # TLS verification (False for self-signed test gateways)
    http_client=None,    # bring your own httpx.Client for proxies/retries/mTLS
)
```

Both clients are context managers: `with Aitrix() as client: ...`
(async: `async with AsyncAitrix() as client: ...`).

---

## 9. Troubleshooting

- **`SSLError` / certificate verify failed** — self-signed gateway. Use
  `--trusted-host` for `pip`, and `verify=False` (or a CA bundle) for the client.
- **`AuthenticationError` (401)** — missing/expired key, or no `AITRIX_API_KEY`.
- **`PermissionDeniedError` `NO_POLICY_RULES` / `IMPLICIT_DENY`** — your
  org/group has no policy rule that permits this engine group; ask your admin.
- **`PermissionDeniedError` `MODEL_NOT_ALLOWED`** — the model isn't in your
  allowed model profile; use `client.models.list()` to see what you can call.
- **`PolicyBlockError`** — a guardrail blocked the content; `e.policy_result`
  shows which engine and why.
- **`NotImplementedError` on streaming** — you shouldn't see this anymore;
  streaming is supported. Update the SDK if you do.

---

## 10. Versioning

The SDK is forward-compatible: unknown response fields never break an older
client. Pin a version in production (`aitrix-sdk-py==X.Y.Z`) and upgrade
deliberately. The portal at `https://<your-gateway>/sdk/` always serves the
version your gateway is paired with.
