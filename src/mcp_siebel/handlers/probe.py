"""Echo handler that surfaces the ``preferred_fields``/``options`` it received.

A ``python``-kind tool whose handler returns the ``marker`` from its
``ctx.tool_options`` when the entry carries an ``options`` block, else the
first entry of the ``Probe`` preferred-fields list it was handed. It is the
fixture behind the hot-reload atomicity tests: because the handler's result is
derived from ``ctx`` (options or preferred_fields) while the tool's *presence*
is derived from the tool map, a call that mixed two spec versions would return
the wrong marker — so a clean (atomic) reload never produces it. No auth, no
Siebel call.

``validate_options`` is the load-time fixture for the ``options`` contract:
one string key ``marker``, optional but non-empty when present, no unknown
keys — so the tests can exercise a handler that rejects bad options
fail-closed. It runs on EVERY load of a python-kind entry pointing at this
module — with ``{}`` when the entry carries no ``options`` block, which this
validator accepts (the probe tool loads with and without a block).

No tool names live in framework code; this is a handler module (the escape
hatch), not framework. The tool that uses it is defined in the test spec, not
the bundled one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..common import _text

if TYPE_CHECKING:
    from ..tools import ToolContext


def validate_options(options: dict[str, Any]) -> None:
    if not isinstance(options, dict):
        raise ValueError("'options' must be an object")
    unknown = set(options) - {"marker"}
    if unknown:
        raise ValueError(f"unknown option(s) {sorted(unknown)}")
    if "marker" in options:
        marker = options["marker"]
        if not isinstance(marker, str) or not marker:
            raise ValueError("'options.marker' must be a non-empty string")


async def probe(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    if "marker" in ctx.tool_options:
        return _text(str(ctx.tool_options["marker"]))
    fields = ctx.preferred_fields.get("Probe")
    return _text(fields[0] if fields else "(none)")
