"""Optional local Ollama (qwen3.5:4b) enrichment adapter with strict schema validation."""
from __future__ import annotations

import json
import math
from typing import Any, Callable
import urllib.error
import urllib.request

from .config import TriageConfig
from .models import LLMAdvisory

ALLOWED_INTENTS = frozenset(
    {"invoice_posting", "billing_dispute", "bank_update", "general_inquiry", "other"}
)

TRIAGE_LLM_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": sorted(ALLOWED_INTENTS)},
        "summary": {"type": "string"},
        "suggested_next_step": {"type": "string"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
    "required": ["intent", "summary", "suggested_next_step", "confidence"],
}

LLMTransport = Callable[[str], dict[str, Any]]


def validate_llm_advisory(raw_advisory: Any) -> tuple[LLMAdvisory | None, str | None]:
    """
    Validate raw JSON returned by the local LLM against TRIAGE_LLM_JSON_SCHEMA.
    Returns (LLMAdvisory, None) on success or (None, error_reason) on failure.
    """
    if not isinstance(raw_advisory, dict):
        return None, "LLM output is not a JSON object"

    intent = raw_advisory.get("intent")
    if not isinstance(intent, str) or intent not in ALLOWED_INTENTS:
        return None, f"LLM output has invalid intent '{intent}'"

    summary = raw_advisory.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        return None, "LLM output missing non-empty summary"

    next_step = raw_advisory.get("suggested_next_step")
    if not isinstance(next_step, str) or not next_step.strip():
        return None, "LLM output missing non-empty suggested_next_step"

    confidence = raw_advisory.get("confidence")
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or not math.isfinite(float(confidence))
        or not (0.0 <= float(confidence) <= 1.0)
    ):
        return None, "LLM output confidence must be a finite number in [0.0, 1.0]"

    return (
        LLMAdvisory(
            intent=intent,
            summary=summary.strip()[:500],
            suggested_next_step=next_step.strip()[:500],
            confidence=round(float(confidence), 4),
        ),
        None,
    )


class OllamaEnrichmentAdapter:
    """
    Safe local Ollama HTTP adapter using Python stdlib urllib.
    Receives ONLY redacted text and never mutates deterministic math or quarantine state.
    """

    def __init__(
        self,
        config: TriageConfig,
        transport: LLMTransport | None = None,
    ) -> None:
        self.config = config
        self._transport = transport or self._http_ollama_chat

    def _http_ollama_chat(self, redacted_prompt: str) -> dict[str, Any]:
        endpoint = f"{self.config.ollama_base_url.rstrip('/')}/api/chat"
        body = {
            "model": self.config.ollama_model,
            "stream": False,
            "think": False,
            "format": TRIAGE_LLM_JSON_SCHEMA,
            "options": {"temperature": 0.1, "num_ctx": 4096},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You classify PII-redacted Nordic B2B accounting and support intake text. "
                        "Return strict JSON matching the provided schema. Never invent financial amounts "
                        "or override approval requirements."
                    ),
                },
                {"role": "user", "content": redacted_prompt[:2000]},
            ],
        }
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.config.ollama_timeout_seconds) as resp:
            envelope = json.loads(resp.read().decode("utf-8"))
        content = envelope.get("message", {}).get("content", "")
        if isinstance(content, dict):
            return content
        return json.loads(str(content))

    def enrich(self, redacted_text: str) -> tuple[LLMAdvisory | None, str | None]:
        """Invoke transport on strictly redacted text and return validated advisory or fallback reason."""
        try:
            raw = self._transport(redacted_text)
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            return None, f"Local Ollama adapter unavailable ({type(exc).__name__}: {exc})"
        except Exception as exc:  # noqa: BLE001 — fail-safe deterministic fallback
            return None, f"Local Ollama adapter error ({type(exc).__name__}: {exc})"

        advisory, err = validate_llm_advisory(raw)
        if err:
            return None, f"Local Ollama advisory rejected by schema validator ({err})"
        return advisory, None
