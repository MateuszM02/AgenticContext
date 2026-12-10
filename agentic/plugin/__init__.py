"""Antigravity plugin builder and validator package."""
from __future__ import annotations

from agentic.plugin.builder import build_agent_markdown, build_plugin
from agentic.plugin.validator import (
    ALLOWED_PLUGIN_FIELDS,
    FLAT_HOOK_EVENTS,
    GROUPED_HOOK_EVENTS,
    MAX_RULES_BYTES,
    validate_plugin,
)

__all__ = [
    "ALLOWED_PLUGIN_FIELDS",
    "FLAT_HOOK_EVENTS",
    "GROUPED_HOOK_EVENTS",
    "MAX_RULES_BYTES",
    "build_agent_markdown",
    "build_plugin",
    "validate_plugin",
]
