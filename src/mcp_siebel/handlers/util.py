"""Utility handlers: date arithmetic, web search. The query-syntax reference
moved to a ``static_text`` spec entry (see tool_specs.json)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

import httpx

from ..common import _error, _text

if TYPE_CHECKING:
    from ..tools import ToolContext


# Replaced by the resolver below (CR-7): this version knew only today,
# tomorrow, yesterday, next <weekday>, in N days and end of month, while the
# tool description promised more ("end of quarter"); "this week" failed.
#
# async def _calculate_date(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
#     expr = str(args.get("expression", "")).strip().lower()
#     today = date.today()
#     weekdays = {"sunday": 6, "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5}
#     result: date | None = None
#     if expr == "today":
#         result = today
#     elif expr == "tomorrow":
#         result = today + timedelta(days=1)
#     elif expr == "yesterday":
#         result = today - timedelta(days=1)
#     elif expr.startswith("next "):
#         target = weekdays.get(expr.removeprefix("next "))
#         if target is not None:
#             result = today + timedelta(days=((target - today.weekday()) % 7) or 7)
#     elif expr.startswith("in ") and expr.endswith(" days"):
#         result = today + timedelta(days=int(expr.split()[1]))
#     elif expr == "end of month":
#         result = (today.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
#     if result is None:
#         return _error(f'Could not parse date expression: "{args.get("expression")}".')
#     return _text(result.strftime("%m/%d/%Y (%A)"))

_WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}
_PERIODS = ("week", "month", "quarter", "year")
_UNITS = {"day": "day", "days": "day", "week": "week", "weeks": "week", "month": "month", "months": "month",
          "year": "year", "years": "year"}  # fmt: skip

# Shown in the description's spirit and returned on a parse error, so the model
# can retry once with a form that works.
SUPPORTED_DATE_EXPRESSIONS = (
    "today, tomorrow, yesterday; "
    "this/next/last <weekday> (e.g. 'next Monday', 'last Friday'); "
    "this/next/last week|month|quarter|year (returns a from/to range); "
    "start of / end of this/next/last week|month|quarter|year ('end of month' = this month); "
    "in N days|weeks|months|years; N days|weeks|months|years ago"
)


def _add_months(d: date, months: int) -> date:
    """Same day N months later, clamped to the month's last day."""
    total = d.year * 12 + (d.month - 1) + months
    year, month = divmod(total, 12)
    month += 1
    last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(d.day, last))


def _period(today: date, period: str, offset: int, week_start: int) -> tuple[date, date]:
    """First and last day of the week/month/quarter/year ``offset`` periods
    from the one containing ``today``."""
    if period == "week":
        start = today - timedelta(days=(today.weekday() - week_start) % 7) + timedelta(weeks=offset)
        return start, start + timedelta(days=6)
    if period == "month":
        start = _add_months(today.replace(day=1), offset)
        return start, _add_months(start, 1) - timedelta(days=1)
    if period == "quarter":
        first_month = 3 * ((today.month - 1) // 3) + 1
        start = _add_months(date(today.year, first_month, 1), 3 * offset)
        return start, _add_months(start, 3) - timedelta(days=1)
    start = date(today.year + offset, 1, 1)
    return start, date(today.year + offset, 12, 31)


def _shift(today: date, n: int, unit: str) -> date:
    if unit == "day":
        return today + timedelta(days=n)
    if unit == "week":
        return today + timedelta(weeks=n)
    if unit == "month":
        return _add_months(today, n)
    return _add_months(today, 12 * n)


def resolve_date_expression(expression: str, today: date, week_start: int = 0) -> tuple[date, date | None] | None:
    """Resolve a date expression to ``(date, None)`` or a range ``(start, end)``.
    ``week_start`` is 0 for Monday, 6 for Sunday. Returns None if not understood."""
    words = expression.strip().lower().replace(",", " ").split()
    text = " ".join(words)
    if text in ("today", "now"):
        return today, None
    if text == "tomorrow":
        return today + timedelta(days=1), None
    if text == "yesterday":
        return today - timedelta(days=1), None

    offsets = {"this": 0, "current": 0, "next": 1, "last": -1, "previous": -1}

    # "end of month" / "start of quarter" (no qualifier = this one)
    for edge in ("start of", "beginning of", "end of"):
        if text.startswith(edge + " "):
            rest = text[len(edge) + 1 :].split()
            if rest and rest[0] == "the":
                rest = rest[1:]
            offset = 0
            if len(rest) == 2 and rest[0] in offsets:
                offset, rest = offsets[rest[0]], rest[1:]
            if len(rest) == 1 and rest[0] in _PERIODS:
                start, end = _period(today, rest[0], offset, week_start)
                return (end if edge == "end of" else start), None
            return None

    if len(words) == 2 and words[0] in offsets:
        qualifier, noun = words
        if noun in _PERIODS:
            start, end = _period(today, noun, offsets[qualifier], week_start)
            return start, end
        if noun in _WEEKDAYS:
            target = _WEEKDAYS[noun]
            if qualifier == "next":
                return today + timedelta(days=((target - today.weekday()) % 7) or 7), None
            if qualifier in ("last", "previous"):
                return today - timedelta(days=((today.weekday() - target) % 7) or 7), None
            # "this <weekday>": that day in the current week
            week_first, _ = _period(today, "week", 0, week_start)
            return week_first + timedelta(days=(target - week_start) % 7), None

    # "in 3 days", "in 2 weeks"
    if len(words) == 3 and words[0] == "in" and words[1].isdigit() and words[2] in _UNITS:
        return _shift(today, int(words[1]), _UNITS[words[2]]), None
    # "30 days ago"
    if len(words) == 3 and words[2] == "ago" and words[0].isdigit() and words[1] in _UNITS:
        return _shift(today, -int(words[0]), _UNITS[words[1]]), None
    return None


def _fmt(d: date) -> str:
    return d.strftime("%m/%d/%Y (%A)")


async def _calculate_date(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    expression = str(args.get("expression", ""))
    week_start = _WEEKDAYS.get(str(ctx.settings.week_start).lower(), 0)
    resolved = resolve_date_expression(expression, date.today(), week_start)
    if resolved is None:
        return _error(f'Could not parse date expression: "{expression}". Supported: {SUPPORTED_DATE_EXPRESSIONS}.')
    start, end = resolved
    if end is None:
        return _text(_fmt(start))
    # return _text(
    #     f"From {_fmt(start)} to {_fmt(end)}. "
    #     f"In a searchspec: [Field] >= '{start:%m/%d/%Y}' AND [Field] <= '{end:%m/%d/%Y} 23:59:59'"
    # )
    # Same placeholder and quoting as the query syntax reference: "[Field]" read
    # like a real field name, and single quotes contradicted it.
    return _text(
        f"From {_fmt(start)} to {_fmt(end)}. In a searchspec, with FIELD_NAME replaced by the real date field: "
        f'[FIELD_NAME] >= "{start:%m/%d/%Y}" AND [FIELD_NAME] <= "{end:%m/%d/%Y} 23:59:59"'
    )


async def _web_search(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    if not ctx.settings.brave_search_api_key:
        return _error("Web search is not configured. Set BRAVE_SEARCH_API_KEY.")
    # async with httpx.AsyncClient(timeout=20) as client:
    async with httpx.AsyncClient(timeout=ctx.settings.web_search_timeout_ms / 1000) as client:
        response = await client.get(
            "https://api.search.brave.com/res/v1/web/search",
            params={"q": args["query"], "count": int(args.get("count") or 5)},
            headers={"Accept": "application/json", "X-Subscription-Token": ctx.settings.brave_search_api_key},
        )
    if response.status_code >= 400:
        return _error(f"Brave Search API error: {response.status_code}")
    results = (response.json().get("web") or {}).get("results") or []
    lines = []
    for item in results:
        lines.extend([f"**{item.get('title')}**", f"URL: {item.get('url')}", str(item.get("description") or ""), ""])
    return _text("\n".join(lines) or f'No results found for: "{args["query"]}"')
