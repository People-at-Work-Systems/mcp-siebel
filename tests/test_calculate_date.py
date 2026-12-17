"""calculate_date (CR-7): every form the description names resolves.

Fixed "today": Wednesday 2026-12-16. Week starts Monday unless stated.
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from mcp_siebel.config import AppSettings
from mcp_siebel.handlers.util import _calculate_date, resolve_date_expression

TODAY = date(2026, 12, 16)  # a Wednesday


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("today", (date(2026, 12, 16), None)),
        ("tomorrow", (date(2026, 12, 17), None)),
        ("yesterday", (date(2026, 12, 15), None)),
        ("next Monday", (date(2026, 12, 21), None)),
        ("next Wednesday", (date(2026, 12, 23), None)),
        ("last Friday", (date(2026, 12, 11), None)),
        ("last Wednesday", (date(2026, 12, 9), None)),
        ("this Monday", (date(2026, 12, 14), None)),
        ("this Sunday", (date(2026, 12, 20), None)),
        ("this week", (date(2026, 12, 14), date(2026, 12, 20))),
        ("next week", (date(2026, 12, 21), date(2026, 12, 27))),
        ("last week", (date(2026, 12, 7), date(2026, 12, 13))),
        ("this month", (date(2026, 12, 1), date(2026, 12, 31))),
        ("next month", (date(2027, 1, 1), date(2027, 1, 31))),
        ("last month", (date(2026, 11, 1), date(2026, 11, 30))),
        ("this quarter", (date(2026, 10, 1), date(2026, 12, 31))),
        ("next quarter", (date(2027, 1, 1), date(2027, 3, 31))),
        ("last quarter", (date(2026, 7, 1), date(2026, 9, 30))),
        ("this year", (date(2026, 1, 1), date(2026, 12, 31))),
        ("start of this week", (date(2026, 12, 14), None)),
        ("end of this week", (date(2026, 12, 20), None)),
        ("start of week", (date(2026, 12, 14), None)),
        ("end of month", (date(2026, 12, 31), None)),
        ("end of quarter", (date(2026, 12, 31), None)),
        ("end of next quarter", (date(2027, 3, 31), None)),
        ("beginning of the year", (date(2026, 1, 1), None)),
        ("end of last month", (date(2026, 11, 30), None)),
        ("in 30 days", (date(2027, 1, 15), None)),
        ("in 2 weeks", (date(2026, 12, 30), None)),
        ("in 2 months", (date(2027, 2, 16), None)),
        ("30 days ago", (date(2026, 11, 16), None)),
        ("1 year ago", (date(2025, 12, 16), None)),
    ],
)
def test_resolves(expr, expected) -> None:
    assert resolve_date_expression(expr, TODAY) == expected


def test_week_starting_sunday() -> None:
    assert resolve_date_expression("this week", TODAY, week_start=6) == (date(2026, 12, 13), date(2026, 12, 19))


def test_month_end_clamping() -> None:
    assert resolve_date_expression("in 1 month", date(2027, 1, 31)) == (date(2027, 2, 28), None)


@pytest.mark.parametrize("expr", ["someday", "this fortnight", "end of", "in many days", ""])
def test_not_understood(expr) -> None:
    assert resolve_date_expression(expr, TODAY) is None


@pytest.mark.asyncio
async def test_error_lists_supported_forms() -> None:
    ctx = SimpleNamespace(settings=AppSettings())
    resp = await _calculate_date({"expression": "someday"}, ctx)  # type: ignore[arg-type]
    assert resp["isError"] is True
    assert "this/next/last week|month|quarter|year" in resp["content"][0]["text"]


@pytest.mark.asyncio
async def test_range_answer_has_searchspec_hint() -> None:
    ctx = SimpleNamespace(settings=AppSettings())
    resp = await _calculate_date({"expression": "this week"}, ctx)  # type: ignore[arg-type]
    text = resp["content"][0]["text"]
    assert "From " in text
    assert '23:59:59"' in text
    # Placeholder, not a field-like name; double quotes like get_query_syntax.
    assert "[FIELD_NAME] >= \"" in text
    assert "[Field]" not in text and "'" not in text
