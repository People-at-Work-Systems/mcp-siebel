"""LLM access: a small provider protocol with two adapters (OpenAI-compatible
``/chat/completions`` and the Anthropic Messages API), chosen by configuration."""

from __future__ import annotations

import os

import httpx2

from ..config import LlmConfig
from .anthropic import AnthropicProvider
from .openai_compat import OpenAICompatProvider
from .types import (
    Finished,
    LlmError,
    LlmEvent,
    LlmProvider,
    Message,
    TextDelta,
    ToolCall,
    ToolCallReady,
    ToolDef,
)


def build_provider(config: LlmConfig, *, transport: httpx2.AsyncBaseTransport | None = None) -> LlmProvider:
    """The provider named in the configuration. The API key is read from the
    environment variable the configuration names — never from the file."""
    api_key = os.environ.get(config.api_key_env, "")
    common = {"max_tokens": config.max_tokens, "temperature": config.temperature, "transport": transport}
    if config.provider == "anthropic":
        return AnthropicProvider(config.base_url, config.model, api_key, **common)  # type: ignore[arg-type]
    if not config.base_url:
        raise ValueError("llm.base_url is required for the openai_compat provider")
    return OpenAICompatProvider(config.base_url, config.model, api_key, **common)  # type: ignore[arg-type]


__all__ = [
    "Finished",
    "LlmError",
    "LlmEvent",
    "LlmProvider",
    "Message",
    "TextDelta",
    "ToolCall",
    "ToolCallReady",
    "ToolDef",
    "build_provider",
]
