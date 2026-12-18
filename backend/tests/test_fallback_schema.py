"""
Unit tests for standardized model fallback schema, structured JSON parsing,
and [FALLBACK_TRIGGER] telemetry in providers/llm/nvidia.py and router.py.
"""
import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from providers.llm.exceptions import ProviderError, ProviderTimeoutError
from providers.llm.nvidia import (
    NVIDIA_FALLBACK_MODEL,
    NVIDIA_PRIMARY_MODEL,
    NvidiaProvider,
    parse_structured_json,
)
from providers.llm.router import LLMRouter


def _make_completion(content: str):
    """Build a minimal OpenAI-compatible chat completion response object."""
    usage = SimpleNamespace(prompt_tokens=12, completion_tokens=24)
    message = SimpleNamespace(content=content)
    choice = SimpleNamespace(message=message)
    return SimpleNamespace(choices=[choice], usage=usage)


class TestParseStructuredJson:
    def test_strips_think_blocks_including_nested_braces(self):
        raw = (
            "<THINK>\nDrafting thoughts {not: valid json} here\n</THINK>\n"
            '{"summary": "Session went well", "outcome": "calmer"}'
        )
        parsed = parse_structured_json(raw, required_keys=["summary", "outcome"])
        assert parsed == {"summary": "Session went well", "outcome": "calmer"}

    def test_parses_fenced_json_with_leading_and_trailing_text(self):
        raw = (
            "Here is the structured summary:\n"
            "```json\n"
            '{"main_topics": ["sleep", "work"], "session_outcome": "hopeful"}\n'
            "```\n"
            "Let me know if you need anything else."
        )
        parsed = parse_structured_json(raw, required_keys=["main_topics"])
        assert parsed == {
            "main_topics": ["sleep", "work"],
            "session_outcome": "hopeful",
        }

    def test_strips_trailing_text_without_fences(self):
        raw = 'Output: {"status": "ok", "count": 2} — end of response.'
        parsed = parse_structured_json(raw)
        assert parsed == {"status": "ok", "count": 2}

    def test_returns_none_for_empty_or_think_only(self):
        assert parse_structured_json("") is None
        assert parse_structured_json("   \n\t ") is None
        assert parse_structured_json("<think>Only internal reasoning</think>   ") is None
        assert parse_structured_json(None) is None

    def test_returns_none_for_malformed_or_missing_required_keys(self):
        assert parse_structured_json("Not JSON at all") is None
        assert parse_structured_json('{"summary": "unterminated') is None
        assert parse_structured_json("[1, 2, 3]") is None
        assert parse_structured_json('{"summary": "ok"}', required_keys=["summary", "missing"]) is None


class TestNvidiaProviderFallback:
    def _build_provider(self, side_effects):
        with patch("providers.llm.nvidia.NVIDIA_API_KEY", "test-key"):
            provider = NvidiaProvider()
        provider._client = MagicMock()
        provider._client.chat.completions.create = AsyncMock(side_effect=side_effects)
        return provider

    def test_empty_after_think_strip_falls_back_to_secondary_model(self, caplog):
        provider = self._build_provider([
            _make_completion("<think>Internal reasoning only</think>   "),
            _make_completion('```json\n{"summary": "recovered"}\n```'),
        ])

        with caplog.at_level(logging.WARNING, logger="providers.llm.nvidia"):
            result = asyncio.run(
                provider.generate([{"role": "user", "content": "Summarize"}])
            )

        assert json.loads(result) == {"summary": "recovered"}
        assert provider._client.chat.completions.create.call_count == 2
        calls = provider._client.chat.completions.create.call_args_list
        assert calls[0].kwargs["model"] == NVIDIA_PRIMARY_MODEL
        assert calls[1].kwargs["model"] == NVIDIA_FALLBACK_MODEL
        assert any(
            "[FALLBACK_TRIGGER]" in rec.message
            and f"primary={NVIDIA_PRIMARY_MODEL}" in rec.message
            and f"fallback={NVIDIA_FALLBACK_MODEL}" in rec.message
            and "reason=ProviderEmptyResponseError" in rec.message
            and "latency_ms=" in rec.message
            for rec in caplog.records
        )

    def test_non_json_primary_falls_back_to_secondary_model(self, caplog):
        provider = self._build_provider([
            _make_completion("I cannot provide a JSON summary right now."),
            _make_completion('<think>ok</think>{"summary": "fallback ok"} Trailing note.'),
        ])

        with caplog.at_level(logging.WARNING, logger="providers.llm.nvidia"):
            result = asyncio.run(
                provider.generate([{"role": "user", "content": "Summarize"}])
            )

        assert json.loads(result) == {"summary": "fallback ok"}
        assert provider._client.chat.completions.create.call_count == 2
        assert any("[FALLBACK_TRIGGER]" in rec.message for rec in caplog.records)

    def test_both_models_malformed_raises_provider_error(self):
        provider = self._build_provider([
            _make_completion("not json"),
            _make_completion("{broken json"),
        ])

        with pytest.raises(ProviderError):
            asyncio.run(provider.generate([{"role": "user", "content": "Summarize"}]))


class TestRouterFallbackLogging:
    def test_logs_fallback_trigger_when_primary_fails(self, caplog):
        with patch("providers.llm.router.SarvamProvider") as mock_sarvam_cls:
            mock_sarvam = MagicMock()
            mock_sarvam.generate = AsyncMock(
                return_value='```json\n{"summary": "sarvam fallback"}\n```'
            )
            mock_sarvam_cls.return_value = mock_sarvam

            router = LLMRouter()
            mock_nvidia = MagicMock()
            mock_nvidia.generate = AsyncMock(
                side_effect=ProviderTimeoutError("NIM timed out")
            )
            router._summary_provider = mock_nvidia

            with caplog.at_level(logging.WARNING, logger="providers.llm.router"):
                result = asyncio.run(
                    router.generate_summary(
                        [{"role": "user", "content": "Summarize"}],
                        task_name="session_summary",
                        required_keys=["summary"],
                    )
                )

        assert result is not None
        assert json.loads(result) == {"summary": "sarvam fallback"}
        assert any(
            "[FALLBACK_TRIGGER]" in rec.message
            and "primary=NvidiaNIM" in rec.message
            and "fallback=Sarvam" in rec.message
            and "reason=Timeout" in rec.message
            and "latency_ms=" in rec.message
            for rec in caplog.records
        )

    def test_malformed_json_from_primary_triggers_sarvam_fallback(self, caplog):
        with patch("providers.llm.router.SarvamProvider") as mock_sarvam_cls:
            mock_sarvam = MagicMock()
            mock_sarvam.generate = AsyncMock(
                return_value='<think>ok</think>{"summary": "valid from sarvam"}'
            )
            mock_sarvam_cls.return_value = mock_sarvam

            router = LLMRouter()
            mock_nvidia = MagicMock()
            mock_nvidia.generate = AsyncMock(return_value="Not valid JSON")
            router._summary_provider = mock_nvidia

            with caplog.at_level(logging.WARNING, logger="providers.llm.router"):
                result = asyncio.run(
                    router.generate_summary(
                        [{"role": "user", "content": "Summarize"}],
                        task_name="master_synthesizer",
                        required_keys=["summary"],
                    )
                )

        assert result is not None
        assert json.loads(result) == {"summary": "valid from sarvam"}
        assert any(
            "[FALLBACK_TRIGGER]" in rec.message
            and "reason=InvalidStructuredJSON" in rec.message
            for rec in caplog.records
        )

    def test_both_providers_malformed_returns_none(self):
        with patch("providers.llm.router.SarvamProvider") as mock_sarvam_cls:
            mock_sarvam = MagicMock()
            mock_sarvam.generate = AsyncMock(return_value="{still broken")
            mock_sarvam_cls.return_value = mock_sarvam

            router = LLMRouter()
            mock_nvidia = MagicMock()
            mock_nvidia.generate = AsyncMock(return_value="not json")
            router._summary_provider = mock_nvidia

            result = asyncio.run(
                router.generate_summary(
                    [{"role": "user", "content": "Summarize"}],
                    task_name="session_summary",
                )
            )

        assert result is None
