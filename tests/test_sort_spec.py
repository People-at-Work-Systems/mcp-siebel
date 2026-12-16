"""sort_spec normalisation: Siebel REST honours only "Field:asc|desc" (and a
bare field). SQL-style forms were silently ignored, so "newest first" came back
oldest first. Verified against Siebel 26.x on 2026-12-16."""

from __future__ import annotations

import pytest

from mcp_siebel.siebel_client import _normalise_sort_spec, _query_params


@pytest.mark.parametrize(
    ("given", "sent"),
    [
        ("Created DESC", "Created:desc"),
        ("Created ASC", "Created:asc"),
        ("Created(DESCENDING)", "Created:desc"),
        ("Created (descending)", "Created:desc"),
        ("Created:DESCENDING", "Created:desc"),
        ("Account Status DESC, Name", "Account Status:desc,Name"),
        ("[Created]:desc", "Created:desc"),
        ("[Created] DESC", "Created:desc"),
        # Already in Siebel's form: unchanged.
        ("Created:desc", "Created:desc"),
        ("Created:DESC", "Created:DESC"),
        ("Status:asc,Name:desc", "Status:asc,Name:desc"),
        ("Name", "Name"),
        # A field whose name ends in "Desc" is not a sort direction.
        ("Short Desc", "Short Desc"),
        ("Short Desc:asc", "Short Desc:asc"),
    ],
)
def test_normalise_sort_spec(given: str, sent: str) -> None:
    assert _normalise_sort_spec(given) == sent


def test_query_params_sends_normalised_sortspec() -> None:
    params = _query_params(None, None, "Created DESC", 20, None)
    assert params["sortspec"] == "Created:desc"
