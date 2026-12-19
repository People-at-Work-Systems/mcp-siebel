"""Tool policy per role (PLAN.md section 8.5).

The harness only ever narrows what the server offers. A tool is allowed for
a person when one of their roles allows it and none of their roles denies
it — deny wins. A policy entry is either an annotation class or a tool name:

- ``read_only``    the tool says ``readOnlyHint: true``
- ``destructive``  the tool says ``destructiveHint: true``
- ``write``        everything else (changes data, but is not flagged destructive)
- any other string is matched against the tool's name.

``write`` therefore does not include destructive tools: a writer gets them
only when the policy names the ``destructive`` class or the tool explicitly.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from ..config import RolePolicy
from ..mcp_client import ToolInfo


def tool_class(tool: ToolInfo) -> str:
    if tool.destructive:
        return "destructive"
    if tool.read_only:
        return "read_only"
    return "write"


def known_roles(roles: Iterable[str], policies: Mapping[str, RolePolicy]) -> list[str]:
    """The person's roles that the configuration knows about."""
    return [role for role in roles if role in policies]


def _matches(entry: str, tool: ToolInfo) -> bool:
    return entry == tool.name or entry == tool_class(tool)


def is_allowed(tool: ToolInfo, roles: Iterable[str], policies: Mapping[str, RolePolicy]) -> bool:
    applicable = [policies[role] for role in known_roles(roles, policies)]
    if any(_matches(entry, tool) for policy in applicable for entry in policy.deny):
        return False
    return any(_matches(entry, tool) for policy in applicable for entry in policy.allow)


def filter_tools(tools: list[ToolInfo], roles: Iterable[str], policies: Mapping[str, RolePolicy]) -> list[ToolInfo]:
    roles = list(roles)
    return [tool for tool in tools if is_allowed(tool, roles, policies)]
