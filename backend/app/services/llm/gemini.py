"""Hosted Google Gemini provider (REST ``generateContent``), used next to Groq.

The key comes from settings (``GEMINI_API_KEY`` in ``.env``) and is sent in the
``x-goog-api-key`` header, never in the URL. It is never logged, echoed in errors or
returned to a client. Current Gemini models reject the old sampling parameters
(temperature, top_p, top_k), so none are sent.
"""

from __future__ import annotations

import logging
import time

import httpx

from app.config import Settings, get_settings
from app.services.llm.base import (
    ChatMessage,
    LLMError,
    LLMNotConfigured,
    LLMProvider,
    LLMResult,
    LLMTier,
)

logger = logging.getLogger(__name__)

RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}
MAX_ATTEMPTS = 2


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.fast_model = self.settings.gemini_model_fast
        self.strong_model = self.settings.gemini_model_strong
        self.base_url = self.settings.gemini_base_url.rstrip("/")

    @property
    def configured(self) -> bool:
        return bool((self.settings.gemini_api_key or "").strip())

    def complete(
        self,
        messages: list[ChatMessage],
        *,
        tier: LLMTier = LLMTier.STRONG,
        temperature: float | None = None,  # noqa: ARG002 - not supported by current models
        max_tokens: int | None = None,
        json_mode: bool = False,
        reasoning_effort: str | None = None,  # noqa: ARG002
    ) -> LLMResult:
        key = (self.settings.gemini_api_key or "").strip()
        if not key:
            raise LLMNotConfigured("Gemini is not configured: set GEMINI_API_KEY in .env.")
        model = self.model_for(tier)
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        contents = [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
            for m in messages
            if m.role != "system"
        ]
        payload: dict = {"contents": contents, "generationConfig": {}}
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        if max_tokens:
            payload["generationConfig"]["maxOutputTokens"] = int(max_tokens)
        if json_mode:
            payload["generationConfig"]["responseMimeType"] = "application/json"

        url = f"{self.base_url}/models/{model}:generateContent"
        headers = {"x-goog-api-key": key, "Content-Type": "application/json"}
        started = time.monotonic()
        last = "no response"
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = httpx.post(url, json=payload, headers=headers,
                                      timeout=self.settings.llm_request_timeout)
            except httpx.HTTPError as exc:
                last = type(exc).__name__
                continue
            if response.status_code in RETRYABLE_STATUS and attempt < MAX_ATTEMPTS:
                last = f"HTTP {response.status_code}"
                time.sleep(1.5 * attempt)
                continue
            if response.status_code >= 400:
                raise LLMError(f"Gemini returned HTTP {response.status_code}: {self._error_detail(response)}")
            body = response.json()
            text = "".join(
                part.get("text", "")
                for candidate in (body.get("candidates") or [])[:1]
                for part in ((candidate.get("content") or {}).get("parts") or [])
                if not part.get("thought")
            ).strip()
            if not text:
                raise LLMError("Gemini returned an empty answer.")
            usage = body.get("usageMetadata") or {}
            return LLMResult(
                text=text,
                model=body.get("modelVersion") or model,
                tokens_in=int(usage.get("promptTokenCount") or 0),
                tokens_out=int(usage.get("candidatesTokenCount") or 0)
                + int(usage.get("thoughtsTokenCount") or 0),
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        raise LLMError(f"Gemini could not be reached ({last}).")

    def health(self) -> tuple[bool, str]:
        return (True, "configured") if self.configured else (False, "GEMINI_API_KEY is not set")

    @staticmethod
    def _error_detail(response: httpx.Response) -> str:
        try:
            message = (response.json().get("error") or {}).get("message") or ""
        except ValueError:
            message = ""
        return (message or response.reason_phrase or "error")[:300]
