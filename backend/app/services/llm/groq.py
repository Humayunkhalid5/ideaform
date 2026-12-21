"""Hosted Groq provider (OpenAI-compatible chat completions).

The API key comes from settings, which reads it from ``.env``; it is never
logged, never echoed in errors, and never returned to a client.
"""

from __future__ import annotations

import logging
import random
import re
import threading
import time
from collections import deque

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

RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}
MAX_ATTEMPTS = 3
# 429s on the free tier mean "tokens per minute used up"; waiting for the window
# to reset is the only fix, so they get more attempts and honour Retry-After.
MAX_RATE_LIMIT_ATTEMPTS = 6
MAX_RETRY_AFTER_SECONDS = 65.0


def _json_generation_failed(response: httpx.Response) -> bool:
    """Groq's 400 for JSON mode output that did not parse ("json_validate_failed")."""
    if response.status_code != 400:
        return False
    body = response.text or ""
    return "json_validate_failed" in body or "Failed to generate JSON" in body


def _retry_after(response: httpx.Response) -> float | None:
    """Seconds to wait from ``Retry-After`` or Groq's reset header, if present."""
    for header in ("retry-after", "x-ratelimit-reset-tokens"):
        value = response.headers.get(header)
        if not value:
            continue
        try:
            return min(float(value), MAX_RETRY_AFTER_SECONDS)
        except ValueError:
            pass
        # Groq durations look like "7.66s", "1m26.4s" or "697ms"
        total, matched = 0.0, False
        for amount, unit in re.findall(r"([\d.]+)(ms|s|m|h)", value):
            matched = True
            total += float(amount) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[unit]
        if matched:
            return min(total, MAX_RETRY_AFTER_SECONDS)
    return None


MIN_COMPLETION_TOKENS = 1_200
_TPM = re.compile(r"Limit (\d+), Requested (\d+)")


def _fit_to_tpm(response: httpx.Response, payload: dict) -> int | None:
    """A smaller ``max_tokens`` that fits Groq's tokens-per-minute cap, from a 413 body.

    Groq counts the prompt plus ``max_tokens`` against the cap ("Limit 8000, Requested
    8264"). Returns None when the prompt alone is too big to leave a useful completion.
    """
    match = _TPM.search(GroqProvider._error_detail(response))
    if not match:
        return None
    limit, requested = int(match.group(1)), int(match.group(2))
    current = int(payload.get("max_tokens") or 0)
    shrunk = current - (requested - limit) - 150  # small margin for Groq's own estimate
    return shrunk if shrunk >= MIN_COMPLETION_TOKENS else None


def _daily_cap(response: httpx.Response) -> bool:
    """A 429 for the tokens-per-DAY limit (TPD), as opposed to the per-minute one."""
    detail = GroqProvider._error_detail(response).lower()
    return "tokens per day" in detail or "(tpd)" in detail


# ---- several API keys: (key, model) -> time until which it must not be used.
# Daily caps are per key and per model, so one key's exhausted model leaves the others usable.
_BLOCKED_UNTIL: dict[tuple[str, str], float] = {}
_ROTATION = [0]
DAILY_BLOCK_SECONDS = 6 * 3600  # Groq's daily window rolls; check the key again after a while
# 401/402/403: the key is invalid, revoked, out of credit or not allowed. That holds for every
# model, so the key is set aside (model "*") and the next key is tried at once.
KEY_FAILURE_STATUS = {401, 402, 403}
KEY_FAILURE_BLOCK_SECONDS = 24 * 3600
ANY_MODEL = "*"


# Parallel steps (side-by-side blueprint sections, one evaluation) may call Groq at the same
# time. The free tier counts tokens per minute per key, so the number of calls in flight is
# capped; the backoff below still handles whatever limit is left.
_SLOTS: threading.BoundedSemaphore | None = None
_SLOTS_LOCK = threading.Lock()


def _slots() -> threading.BoundedSemaphore:
    global _SLOTS
    if _SLOTS is None:
        with _SLOTS_LOCK:
            if _SLOTS is None:
                _SLOTS = threading.BoundedSemaphore(max(1, get_settings().llm_max_concurrency))
    return _SLOTS


def _all_keys(settings: Settings) -> list[str]:
    keys: list[str] = []
    for raw in [settings.groq_api_key or "", *(settings.groq_api_keys or "").split(",")]:
        key = raw.strip()
        if key and key not in keys:
            keys.append(key)
    return keys


def _usable_keys(keys: list[str], model: str) -> list[str]:
    """Keys not blocked for ``model``, starting from a rotating position to spread the load."""
    now = time.time()
    if not keys:
        return []
    start = _ROTATION[0] % len(keys)
    ordered = keys[start:] + keys[:start]
    return [
        k
        for k in ordered
        if _BLOCKED_UNTIL.get((k, model), 0) <= now and _BLOCKED_UNTIL.get((k, ANY_MODEL), 0) <= now
    ]


# ---- counters for the QA & Status agent: when Groq answered 429, in this process
_RATE_LIMIT_EVENTS: deque[tuple[float, bool]] = deque(maxlen=2000)  # (time, daily cap?)
_CALLS = {"ok": 0, "failed": 0}


def _note_rate_limit(daily: bool) -> None:
    _RATE_LIMIT_EVENTS.append((time.time(), daily))


def rate_limit_stats() -> dict:
    """429s in the last hour and day, calls since start, and keys blocked right now."""
    now = time.time()
    hour = [daily for at, daily in _RATE_LIMIT_EVENTS if now - at <= 3600]
    day = [daily for at, daily in _RATE_LIMIT_EVENTS if now - at <= 86400]
    blocked = sum(1 for until in _BLOCKED_UNTIL.values() if until > now)
    return {
        "rate_limited_last_hour": len(hour),
        "rate_limited_last_24h": len(day),
        "daily_cap_hits_last_24h": sum(1 for daily in day if daily),
        "calls_ok": _CALLS["ok"],
        "calls_failed": _CALLS["failed"],
        "blocked_key_models": blocked,
    }


def _block(key: str, model: str, seconds: float) -> None:
    _BLOCKED_UNTIL[(key, model)] = max(_BLOCKED_UNTIL.get((key, model), 0), time.time() + seconds)


class GroqProvider(LLMProvider):
    name = "groq"

    def __init__(self, settings: Settings) -> None:
        self.fast_model = settings.llm_model_fast
        self.strong_model = settings.llm_model_strong
        self._base_url = settings.groq_base_url.rstrip("/")
        self._keys = _all_keys(settings)
        self._api_key = self._keys[0] if self._keys else None
        self._timeout = settings.llm_request_timeout
        self._temperature = settings.llm_temperature
        self._max_tokens = settings.llm_max_tokens

    def _headers(self, key: str | None = None) -> dict[str, str]:
        key = key or self._api_key
        if not key:
            raise LLMNotConfigured(
                "GROQ_API_KEY is not set. Put it in .env (never in code or in a commit)."
            )
        return {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }

    def _payload(
        self,
        messages: list[ChatMessage],
        model: str,
        temperature: float | None,
        max_tokens: int | None,
        json_mode: bool,
        reasoning_effort: str | None = None,
    ) -> dict:
        payload: dict = {
            "model": model,
            "messages": [m.model_dump() for m in messages],
            "temperature": self._temperature if temperature is None else temperature,
            "max_tokens": self._max_tokens if max_tokens is None else max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        # gpt-oss models spend completion tokens on hidden reasoning; "low" keeps
        # long structured outputs inside the free tier's per-minute token budget
        if reasoning_effort and "gpt-oss" in model:
            payload["reasoning_effort"] = reasoning_effort
        return payload

    @staticmethod
    def _error_detail(response: httpx.Response) -> str:
        try:
            error = response.json().get("error")
        except (ValueError, AttributeError):
            return response.text[:300]
        if isinstance(error, dict):
            error = error.get("message", error)
        return str(error or response.text)[:300]

    def complete(
        self,
        messages: list[ChatMessage],
        *,
        tier: LLMTier = LLMTier.STRONG,
        temperature: float | None = None,
        max_tokens: int | None = None,
        json_mode: bool = False,
        reasoning_effort: str | None = None,
    ) -> LLMResult:
        if not messages:
            raise LLMError("At least one message is required.")

        model = self.model_for(tier)
        payload = self._payload(
            messages, model, temperature, max_tokens, json_mode, reasoning_effort
        )
        url = f"{self._base_url}/chat/completions"
        started = time.perf_counter()
        last_error = "unknown error"

        attempt, rate_limited, fell_back = 0, 0, False
        _ROTATION[0] += 1
        while True:
            attempt += 1
            wait: float | None = None
            usable = _usable_keys(self._keys, payload["model"])
            if not usable and self._keys and all(
                _BLOCKED_UNTIL.get((k, ANY_MODEL), 0) > time.time() for k in self._keys
            ):
                _CALLS["failed"] += 1
                raise LLMError(
                    "Groq rejected every configured API key. "
                    "Check GROQ_API_KEY and GROQ_API_KEYS in .env."
                )
            key = usable[0] if usable else self._api_key
            try:
                with _slots(), httpx.Client(timeout=self._timeout) as client:
                    response = client.post(url, headers=self._headers(key), json=payload)
            except httpx.HTTPError as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                logger.warning("groq transport error (attempt %s/%s)", attempt, MAX_ATTEMPTS)
            else:
                if response.status_code == 200:
                    _CALLS["ok"] += 1
                    return self._parse(response, model, started)
                if response.status_code == 429:
                    _note_rate_limit(_daily_cap(response))
                last_error = f"HTTP {response.status_code}: {self._error_detail(response)}"
                shrunk = _fit_to_tpm(response, payload) if response.status_code == 413 else None
                if shrunk is not None and attempt < MAX_ATTEMPTS:
                    # the prompt plus max_tokens is over the per-minute cap: ask for fewer
                    # output tokens instead of failing the whole step
                    logger.warning("groq 413 over the TPM cap: max_tokens %s -> %s",
                                   payload["max_tokens"], shrunk)
                    payload = {**payload, "max_tokens": shrunk}
                    continue
                if _json_generation_failed(response) and attempt < MAX_ATTEMPTS:
                    # JSON mode: the model sampled invalid JSON. Another sample (slightly
                    # warmer, so it differs) almost always works; failing would lose the step
                    logger.warning("groq could not generate valid JSON (attempt %s); retrying", attempt)
                    payload = {**payload, "temperature": min(1.0, float(payload.get("temperature") or 0) + 0.15)}
                    continue
                if response.status_code in KEY_FAILURE_STATUS and key:
                    # this key cannot be used (bad, revoked or out of quota): try the next one
                    _block(key, ANY_MODEL, KEY_FAILURE_BLOCK_SECONDS)
                    if _usable_keys(self._keys, payload["model"]):
                        logger.warning("groq key rejected (HTTP %s); switching to the next key",
                                       response.status_code)
                        attempt -= 1
                        continue
                    _CALLS["failed"] += 1
                    raise LLMError(
                        f"Groq rejected every configured API key ({last_error[:160]}). "
                        "Check GROQ_API_KEY and GROQ_API_KEYS in .env."
                    )
                if response.status_code not in RETRYABLE_STATUS:
                    _CALLS["failed"] += 1
                    raise LLMError(f"Groq request failed ({last_error})")
                if response.status_code == 429 and _daily_cap(response) and key:
                    _block(key, payload["model"], DAILY_BLOCK_SECONDS)
                    if _usable_keys(self._keys, payload["model"]):
                        # another key still has today's budget for this model: use it at once
                        logger.warning("groq daily token cap on one key; switching to the next key")
                        attempt -= 1
                        continue
                if response.status_code == 429 and _daily_cap(response):
                    # tokens-per-DAY cap: waiting a minute cannot help. Use the fast model,
                    # which has its own daily budget, once; otherwise fail at once
                    if payload["model"] != self.fast_model and not fell_back:
                        logger.warning("groq daily token cap on %s; falling back to %s",
                                       payload["model"], self.fast_model)
                        payload = {**payload, "model": self.fast_model}
                        model, fell_back = self.fast_model, True
                        continue
                    _CALLS["failed"] += 1
                    raise LLMError(
                        "Groq's daily token limit is used up on every configured API key "
                        f"({last_error[:160]}). It resets within 24 hours; try again later."
                    )
                if response.status_code == 429:
                    rate_limited += 1
                    wait = _retry_after(response)
                    if key:
                        _block(key, payload["model"], wait or 20)
                        if _usable_keys(self._keys, payload["model"]):
                            # per-minute limit on this key: another key answers without waiting
                            logger.warning("groq rate limit on one key; switching to the next key")
                            continue
                logger.warning(
                    "groq retryable error %s (attempt %s), waiting %s s",
                    response.status_code,
                    attempt,
                    round(wait, 1) if wait is not None else "backoff",
                )

            limit = MAX_RATE_LIMIT_ATTEMPTS if rate_limited else MAX_ATTEMPTS
            if attempt >= limit:
                break
            if wait is None:
                wait = min(2 ** (attempt - 1) + random.random(), 8)
            time.sleep(wait + random.random() * 0.5)

        _CALLS["failed"] += 1
        raise LLMError(f"Groq request failed after {attempt} attempts ({last_error})")

    def _parse(self, response: httpx.Response, model: str, started: float) -> LLMResult:
        try:
            body = response.json()
            choice = body["choices"][0]
            text = (choice["message"].get("content") or "").strip()
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Unexpected Groq response shape: {exc}") from exc

        if not text:
            raise LLMError("Groq returned an empty completion.")
        if choice.get("finish_reason") == "length":
            logger.warning("completion truncated at max_tokens=%s", self._max_tokens)

        usage = body.get("usage") or {}
        return LLMResult(
            text=text,
            model=body.get("model", model),
            tokens_in=int(usage.get("prompt_tokens") or 0),
            tokens_out=int(usage.get("completion_tokens") or 0),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    def health(self) -> tuple[bool, str]:
        if not self._api_key:
            return False, "GROQ_API_KEY missing"
        try:
            with httpx.Client(timeout=5) as client:
                response = client.get(f"{self._base_url}/models", headers=self._headers())
        except httpx.HTTPError as exc:
            return False, type(exc).__name__
        return (True, "ok") if response.status_code == 200 else (False, f"HTTP {response.status_code}")
