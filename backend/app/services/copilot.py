"""Context-aware supply assistant powered by Google Gemini, with a deterministic fallback.

The assistant answers natural-language questions ("Why will North Valley run out of
insulin?", "What should I do next?") grounded strictly in the current analysis and
scoped to the caller's role and facility. When Gemini is not configured or fails,
``rules_answer`` answers from the same data, so the feature always works.

Configuration (see ``app.core.config``):
* ``GEMINI_API_KEY`` - Gemini Developer API key, or
* ``GOOGLE_GENAI_USE_VERTEXAI=true`` + ``GOOGLE_CLOUD_PROJECT`` - Vertex AI via the
  Cloud Run service account (no key material in the container).
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from typing import Any

from app.core.config import Settings
from app.models import AssistantContext, CopilotResponse, NetworkAnalysisResponse
from app.services.assistant import resolve_context
from app.services.prompting import SYSTEM_INSTRUCTION, build_context, sanitize_question
from app.services.rule_engine import rules_answer

logger = logging.getLogger("medsupply.copilot")
TEMPERATURE = 0.2
MAX_OUTPUT_TOKENS = 700


class CopilotService:
    """Answers questions with Gemini when configured, otherwise with ``rules_answer``."""

    def __init__(self, settings: Settings, client_factory: Callable[[], Any] | None = None) -> None:
        self._settings = settings
        self._client_factory = client_factory or self._default_client
        self._client: Any | None = None
        self._lock = threading.Lock()

    @property
    def backend(self) -> str:
        return "gemini" if self._settings.gemini_enabled else "rules"

    def _default_client(self) -> Any:
        from google import genai  # lazy import keeps cold start fast when unused
        from google.genai import types

        http_options = types.HttpOptions(timeout=self._settings.gemini_timeout_ms)
        if self._settings.gemini_api_key:
            return genai.Client(api_key=self._settings.gemini_api_key, http_options=http_options)
        return genai.Client(
            vertexai=True,
            project=self._settings.google_cloud_project,
            location=self._settings.google_cloud_location,
            http_options=http_options,
        )

    @property
    def client(self) -> Any:
        """Lazily created, then reused, Gemini client."""
        with self._lock:
            if self._client is None:
                self._client = self._client_factory()
            return self._client

    def _ask_gemini(self, question: str, context: dict[str, Any]) -> str:
        from google.genai import types

        prompt = (
            "Current supply-network snapshot (JSON):\n"
            f"{json.dumps(context, separators=(',', ':'))}\n\n"
            f"Question from authorised staff:\n<question>{question}</question>"
        )
        response = self.client.models.generate_content(
            model=self._settings.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                temperature=TEMPERATURE,
                max_output_tokens=MAX_OUTPUT_TOKENS,
            ),
        )
        return (getattr(response, "text", None) or "").strip()

    def answer(
        self,
        question: str,
        analysis: NetworkAnalysisResponse,
        context: AssistantContext | None = None,
    ) -> CopilotResponse:
        clean = sanitize_question(question)
        ctx = resolve_context(context, analysis)
        if self._settings.gemini_enabled:
            context_json = build_context(analysis, ctx)
            try:
                text = self._ask_gemini(clean, context_json)
            except Exception:  # network, quota, safety block... never break the UI
                logger.warning("gemini_request_failed", exc_info=True)
            else:
                if text:
                    grounded = [t["id"] for t in context_json["transfers"]] + [
                        p["id"] for p in context_json["purchase_orders"]
                    ]
                    return CopilotResponse(
                        answer=text,
                        source="gemini",
                        model=self._settings.gemini_model,
                        grounded_on=grounded,
                        context_label=ctx.label,
                    )
        return rules_answer(clean, analysis, ctx)
