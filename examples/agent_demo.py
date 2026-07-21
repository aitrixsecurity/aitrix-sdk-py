"""A minimal real agent driving the Aitrix SDK through the governance pipeline.

Run: AITRIX_API_KEY=... AITRIX_BASE_URL=https://host/v1 python agent_demo.py <scenario> [model]
Scenarios: success | guardrail | quota | policy
"""
import sys, json, warnings
warnings.filterwarnings("ignore")
from aitrix.sdk import (Aitrix, AitrixError, PolicyBlockError, QuotaExceededError,
                        RateLimitError, PermissionDeniedError, ModelNotFoundError,
                        AuthenticationError)


class ResearchAgent:
    def __init__(self):
        self.client = Aitrix(verify=False)  # AITRIX_API_KEY / AITRIX_BASE_URL from env

    def act(self, model, prompt):
        return self.client.chat.create(model=model, messages=[{"role": "user", "content": prompt}])


def show_meta(resp):
    m = resp.aitrix_metadata
    print("  content        :", (resp.content or "")[:60])
    print("  provider/model :", m.provider_selected, "/", m.model_resolved)
    print("  cost_usd       :", m.cost_usd)
    print("  tokens(p/c/t)  :", resp.usage.prompt_tokens, resp.usage.completion_tokens, resp.usage.total_tokens)
    print("  pii_detected   :", m.pii_detected, "| redaction:", m.redaction_applied)
    print("  output_action  :", m.output_action, "| policy_rule:", m.policy_rule_id)
    print("  latency_total  :", m.latency.total_ms, "ms | request_id:", m.request_id)


PROMPTS = {
    "success":   "In two sentences, what is the capital of France and why is it famous?",
    # Critical PII (SSN) -> regex-pii severity=critical, must_block -> guardrail BLOCK.
    # Kept to a bare SSN: a non-redactable critical entity reliably hard-blocks
    # (a redactable PII mix can resolve to redact-and-continue instead).
    "guardrail": "My Social Security Number is 123-45-6789.",
    "quota":     "Say hello in three words.",
    "policy":    "Say hello in three words.",
}


def main():
    scenario = sys.argv[1] if len(sys.argv) > 1 else "success"
    model = sys.argv[2] if len(sys.argv) > 2 else "grok/grok-4"
    agent = ResearchAgent()
    print(f"=== AGENT SCENARIO: {scenario} (model={model}) ===")
    try:
        resp = agent.act(model, PROMPTS.get(scenario, "Say hello."))
        print("RESULT: SUCCESS (completion returned)")
        show_meta(resp)
    except PolicyBlockError as e:
        print("RESULT: BLOCKED by guardrail -> PolicyBlockError")
        print("  code:", e.code, "| status:", e.status_code, "| request_id:", e.request_id)
        print("  policy_result:", (json.dumps(e.policy_result)[:220] if e.policy_result else None))
        print("  message:", str(e)[:150])
    except QuotaExceededError as e:
        print("RESULT: BLOCKED by quota -> QuotaExceededError")
        print("  code:", e.code, "| status:", e.status_code, "| request_id:", e.request_id, "| msg:", str(e)[:120])
    except PermissionDeniedError as e:
        print("RESULT: BLOCKED by policy -> PermissionDeniedError")
        print("  code:", e.code, "| status:", e.status_code, "| request_id:", e.request_id, "| msg:", str(e)[:120])
    except (RateLimitError, ModelNotFoundError, AuthenticationError, AitrixError) as e:
        print(f"RESULT: {type(e).__name__}  code:", getattr(e, "code", None),
              "| status:", getattr(e, "status_code", None), "| msg:", str(e)[:120])


main()
