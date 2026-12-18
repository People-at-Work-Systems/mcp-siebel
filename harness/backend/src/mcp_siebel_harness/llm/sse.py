"""Server-Sent Events parsing and HTTP error mapping shared by the adapters."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx2

from .types import LlmError


async def iter_sse(response: httpx2.Response) -> AsyncIterator[tuple[str, str]]:
    """Yield ``(event, data)`` for every SSE event of a streaming response.
    ``event`` is empty when the stream does not name events (OpenAI style)."""
    event = ""
    data: list[str] = []
    async for line in response.aiter_lines():
        if line == "":
            if data:
                yield event, "\n".join(data)
            event, data = "", []
        elif line.startswith(":"):
            continue  # comment / keep-alive
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
    if data:
        yield event, "\n".join(data)


def parse_json(data: str) -> dict[str, Any]:
    try:
        value = json.loads(data)
    except json.JSONDecodeError as exc:
        raise LlmError("protocol", "The model provider sent a response that could not be read.") from exc
    if not isinstance(value, dict):
        raise LlmError("protocol", "The model provider sent a response that could not be read.")
    return value


def error_for_status(status: int) -> LlmError:
    """Map an HTTP status to a fixed, key-free message."""
    if status in (401, 403):
        return LlmError("auth", "The model provider rejected the harness's API key.")
    if status == 429:
        return LlmError("rate_limit", "The model provider is rate-limiting requests. Please try again shortly.")
    if status in (400, 404, 413, 422):
        return LlmError("bad_request", "The model provider rejected the request.")
    return LlmError("unavailable", "The model provider is not available right now.")


def parse_arguments(raw: str) -> dict[str, Any]:
    """Tool-call arguments arrive as a JSON string; empty means no arguments."""
    if not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LlmError("protocol", "The model produced tool arguments that are not valid JSON.") from exc
    if not isinstance(value, dict):
        raise LlmError("protocol", "The model produced tool arguments that are not a JSON object.")
    return value
