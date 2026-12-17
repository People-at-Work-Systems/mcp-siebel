"""Siebel errors the model can act on get a specific (still masked) text.
Bodies are as Siebel 26.x returned them on 2026-12-16."""

from __future__ import annotations

import logging

import pytest

from mcp_siebel.common import _error_result
from mcp_siebel.siebel_client import SiebelError

_PREFIX = "[INTERNAL - do not display verbatim] "


def test_error_log_is_masked_and_truncated(caplog: pytest.LogCaptureFixture) -> None:
    """The logged Siebel error body is redacted (Bearer/Basic) and truncated —
    no token material reaches the log, and a long body is cut off."""
    token = "S3cret-Do-Not-Print-0002"
    body = "Authorization: Bearer " + token + " " + "filler text " * 60
    with caplog.at_level(logging.ERROR, logger="mcp-siebel"):
        result = _error_result(SiebelError("x", 500, body), "query_data")
    assert result["isError"] is True
    joined = "\n".join(record.getMessage() for record in caplog.records)
    assert token not in joined
    assert "Bearer <redacted>" in joined
    assert len(joined) < len(body)  # truncated, not the whole body


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            '{"ERROR":"Business Object Details is not enabled for access via REST.(SBL-EAI-50297)"}',
            "not enabled for REST access",
        ),
        (
            "{\"ERROR\":\"Invalid search specification '[F] IN ('A')'.(SBL-DAT-00501)(SBL-EAI-04376)\"}",
            "there is no IN, NOT IN or !=",
        ),
        (
            '{"ERROR":"No field matches identifier \'NoSuchField\'.(SBL-DAT-00416)(SBL-EAI-04376)"}',
            "field list",
        ),
    ],
)
def test_actionable_siebel_errors(body: str, expected: str) -> None:
    result = _error_result(SiebelError("x", 500, body))
    text = result["content"][0]["text"]
    assert result["isError"] is True
    assert text.startswith(_PREFIX)
    assert expected in text
    assert "SBL-" not in text


def test_other_errors_stay_generic() -> None:
    result = _error_result(SiebelError("x", 500, '{"ERROR":"something else (SBL-XYZ-00001)"}'))
    assert result["content"][0]["text"] == _PREFIX + "The Siebel operation could not be completed."
