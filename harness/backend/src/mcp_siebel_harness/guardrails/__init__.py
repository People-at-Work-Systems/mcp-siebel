"""The harness's extended guardrails (PLAN.md section 8.5): tool policy per
role, topic filter, rate limit. The system prompt is loaded in ``chat`` and the
audit log lives in ``audit``."""

from .limits import RateLimiter
from .policy import filter_tools, is_allowed, known_roles, tool_class
from .topic import TopicFilter, TopicRules, llm_classifier

__all__ = [
    "RateLimiter",
    "TopicFilter",
    "TopicRules",
    "filter_tools",
    "is_allowed",
    "known_roles",
    "llm_classifier",
    "tool_class",
]
