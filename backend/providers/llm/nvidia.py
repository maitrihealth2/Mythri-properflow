"""
NVIDIA NIM LLM Provider — Used exclusively for background summary / analysis tasks.

Model priority:
  Primary   → qwen/qwen4-35b-a3b                  (fast, 0.99s verified on NVIDIA NIM)
  Fallback  → nvidia/nemotron-3.5-lightning-30b-a3b (fast, 1.39s verified on NVIDIA NIM)

Both models share the same NVIDIA NIM base URL and API key.
A single AsyncOpenAI client handles both — the model name is passed per call.

Automatic fallback chain:
  qwen4-35b-a3b → rate limit / timeout / empty → nemotron-3.5-lightning-30b-a3b → fail → raises ProviderError
  (LLMRouter.generate_summary() then falls back further to Sarvam → None)
"""
import json
import logging
import os
import re
import time
from typing import Any, Iterable, Optional

import httpx
from openai import AsyncOpenAI
from openai import APITimeoutError, APIConnectionError, APIStatusError

from providers.llm.config import PROVIDER_TIMEOUT
from providers.llm.exceptions import (
    ProviderConfigurationError,
    ProviderEmptyResponseError,
    ProviderError,
    ProviderNetworkError,
    ProviderRateLimitError,
    ProviderServerError,
    ProviderTimeoutError,
)
from providers.llm.provider_base import LLMProviderBase

NVIDIA_API_KEY  = os.getenv("NVIDIA_API_KEY")
NVIDIA_BASE_URL = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")

# Primary: Qwen4 35B A3B — verified live & fast (~1.0s) on NVIDIA NIM
NVIDIA_PRIMARY_MODEL  = "qwen/qwen4-35b-a3b"

# Fallback: NVIDIA Nemotron 3.5 Lightning 30B A3B — verified live & fast (~1.4s)
NVIDIA_FALLBACK_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"

# Background tasks can wait longer — not user-facing
NVIDIA_TIMEOUT = 45.0


logger = logging.getLogger(__name__)


def _log(msg: str) -> None:
    print(f"[NVIDIA_NIM] {msg}", flush=True)


def parse_structured_json(
    raw_text: Optional[str],
    required_keys: Optional[Iterable[str]] = None,
) -> Optional[dict[str, Any]]:
    """
    Safely extract and parse a structured JSON object from LLM output.

    Handles:
      - <think>...</think> reasoning blocks (case-insensitive)
      - Markdown code fences (```json ... ``` or ``` ... ```)
      - Leading prose and trailing commentary after the JSON object
      - Optional required_keys validation

    Returns the parsed dict on success, or None if empty, non-JSON,
    malformed, or missing any required key.
    """
    if not raw_text or not isinstance(raw_text, str):
        return None

    text = re.sub(
        r"<think>.*?</think>", "", raw_text,
        flags=re.DOTALL | re.IGNORECASE,
    ).strip()

    if not text:
        return None

    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text, flags=re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()
    else:
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE).strip()
        text = re.sub(r"\s*```$", "", text).strip()

    if not text:
        return None

    decoder = json.JSONDecoder()
    idx = 0
    while True:
        start = text.find("{", idx)
        if start == -1:
            return None
        try:
            parsed, _ = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            idx = start + 1
            continue

        if not isinstance(parsed, dict):
            idx = start + 1
            continue

        if required_keys is not None and not all(k in parsed for k in required_keys):
            return None

        return parsed


class NvidiaProvider(LLMProviderBase):
    """
    NVIDIA NIM LLM provider for background summary/analysis tasks.

    Uses a single shared AsyncOpenAI client for both primary and fallback models.
    The model name is specified per call — no need for two separate clients.
    """

    def __init__(self) -> None:
        if not NVIDIA_API_KEY:
            raise ProviderConfigurationError(
                "NVIDIA_API_KEY is not set. Add it to .env.local to enable NVIDIA NIM."
            )
        limits = httpx.Limits(
            max_keepalive_connections=10,
            max_connections=20,
            keepalive_expiry=30.0,
        )
        self._http_client = httpx.AsyncClient(limits=limits, timeout=NVIDIA_TIMEOUT)
        self._client = AsyncOpenAI(
            api_key=NVIDIA_API_KEY,
            base_url=NVIDIA_BASE_URL,
            http_client=self._http_client,
            max_retries=0,  # We handle retries ourselves with model fallback
        )

    @property
    def name(self) -> str:
        return "NvidiaNIM"

    @property
    def model(self) -> str:
        return NVIDIA_PRIMARY_MODEL

    async def _call_model(
        self,
        model: str,
        api_messages: list[dict],
        max_tokens: int,
        temperature: float,
        require_json: bool = True,
    ) -> str:
        """
        Non-streaming call to a NVIDIA NIM model.
        Strips <think>...</think> blocks (reasoning model output) and, when
        require_json=True, validates/normalizes structured JSON output.
        Maps OpenAI SDK errors to our ProviderError hierarchy.
        """
        # Clamp max_tokens to a safe range for NIM
        safe_tokens = min(max(max_tokens, 512), 4096)

        try:
            response = await self._client.chat.completions.create(
                model=model,
                messages=api_messages,
                max_tokens=safe_tokens,
                temperature=temperature,
                stream=False,
                extra_body={"chat_template_kwargs": {"enable_thinking": False}},
            )

            if not response.choices:
                raise ProviderEmptyResponseError(f"[{model}] returned no choices")

            message = response.choices[0].message
            text = (message.content if message else None) or ""

            # Strip chain-of-thought reasoning blocks if present
            text = re.sub(
                r"<think>.*?</think>", "", text,
                flags=re.DOTALL | re.IGNORECASE
            ).strip()

            if not text:
                raise ProviderEmptyResponseError(f"[{model}] returned empty content after stripping")

            if require_json:
                parsed = parse_structured_json(text)
                if parsed is None:
                    raise ProviderEmptyResponseError(
                        f"[{model}] returned non-JSON or malformed structured content"
                    )
                text = json.dumps(parsed)

            usage = response.usage
            _log(
                f"model={model} "
                f"prompt_tokens={usage.prompt_tokens if usage else '?'} "
                f"completion_tokens={usage.completion_tokens if usage else '?'}"
            )
            return text

        except APITimeoutError as e:
            raise ProviderTimeoutError(f"[{model}] timeout: {e}") from e
        except APIConnectionError as e:
            raise ProviderNetworkError(f"[{model}] network error: {e}") from e
        except APIStatusError as e:
            if e.status_code == 429:
                raise ProviderRateLimitError(f"[{model}] rate limit (429): {e}") from e
            if e.status_code >= 500:
                raise ProviderServerError(f"[{model}] server error ({e.status_code}): {e}") from e
            raise ProviderError(f"[{model}] HTTP {e.status_code}: {e}") from e
        except (ProviderEmptyResponseError, ProviderConfigurationError):
            raise  # Propagate our own errors unchanged
        except Exception as e:
            raise ProviderError(f"[{model}] unexpected error: {e}") from e

    async def generate(
        self,
        api_messages: list[dict],
        max_tokens: int = 1500,
        temperature: float = 0.2,
        require_json: bool = True,
    ) -> str:
        """
        Generate with automatic model fallback:
          1. Try primary model (NVIDIA_PRIMARY_MODEL)
          2. On rate-limit / timeout / server error / empty / non-JSON -> try fallback (NVIDIA_FALLBACK_MODEL)
          3. If fallback also fails -> raise ProviderError (LLMRouter catches this
             and falls through to Sarvam)

        Note: temperature=0.2 default is intentional for structured JSON output.
        """
        t0 = time.perf_counter()

        # ── Attempt 1: Primary model ──────────────────────────────────────────
        try:
            result = await self._call_model(
                NVIDIA_PRIMARY_MODEL,
                api_messages,
                max_tokens,
                temperature,
                require_json=require_json,
            )
            _log(f"PRIMARY_SUCCESS model={NVIDIA_PRIMARY_MODEL}")
            return result

        except ProviderConfigurationError:
            raise  # Config errors propagate immediately — no point retrying

        except ProviderError as e:
            latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            reason = type(e).__name__
            fallback_msg = (
                f"[FALLBACK_TRIGGER] primary={NVIDIA_PRIMARY_MODEL} "
                f"fallback={NVIDIA_FALLBACK_MODEL} reason={reason} "
                f"latency_ms={latency_ms}"
            )
            _log(fallback_msg)
            logger.warning(fallback_msg)

        # ── Attempt 2: Fallback model ─────────────────────────────────────────
        try:
            result = await self._call_model(
                NVIDIA_FALLBACK_MODEL,
                api_messages,
                max_tokens,
                temperature,
                require_json=require_json,
            )
            _log(f"FALLBACK_SUCCESS model={NVIDIA_FALLBACK_MODEL}")
            return result

        except ProviderError as e:
            _log(
                f"FALLBACK_FAIL model={NVIDIA_FALLBACK_MODEL} "
                f"reason={type(e).__name__}: {e}"
            )
            # Re-raise so LLMRouter.generate_summary() can fall through to Sarvam
            raise ProviderError(
                f"NVIDIA NIM: both {NVIDIA_PRIMARY_MODEL} and {NVIDIA_FALLBACK_MODEL} failed. "
                f"Last: {e}"
            ) from e

    async def stream(
        self,
        api_messages: list[dict],
        max_tokens: int = 1500,
        temperature: float = 0.2,
    ):
        """
        Streaming not used for summary tasks.
        Satisfies LLMProviderBase interface by yielding the generate() result.
        """
        result = await self.generate(api_messages, max_tokens, temperature)
        yield result

    async def close(self) -> None:
        """Release HTTP connections gracefully."""
        try:
            await self._http_client.aclose()
        except Exception:
            pass
