"""Path normalization and guard/settings self-protection helpers."""
from __future__ import annotations

import os
import re

PROTECTED_PATH = re.compile(
    r"(?:/hooks/pretool\.py|/hooks/?$|/agentic/__init__\.py|/agentic/?$|/agentic/guard/[^/]+\.py|/agentic/guard/?$"
    r"|/agentic/security\.py|/\.claude/settings(?:\.local)?\.json"
    r"|/\.gemini/config/hooks\.json|/\.gemini/antigravity-cli/settings\.json|/\.gemini/config/plugins/agentic-context/hooks\.json)$",
    re.I,
)
PROTECTED_INLINE = re.compile(
    r"(?:hooks[/\\]pretool\.py|agentic[/\\]__init__\.py|agentic[/\\]guard(?:[/\\][^/\\]+\.py|\b)|agentic[/\\]security\.py"
    r"|\.claude[/\\]settings(?:\.local)?\.json|\.gemini[/\\]config[/\\]hooks\.json"
    r"|\.gemini[/\\]antigravity-cli[/\\]settings\.json|plugins[/\\]agentic-context[/\\]hooks\.json)",
    re.I,
)


class GuardDeny(Exception):
    """Raised when a PreToolUse guard rule blocks a tool call."""


def expand_norm_base(p: str, cwd: str | None = None) -> str:
    """Normalizes slashes, expands user home, and resolves relative paths against cwd."""
    exp = os.path.expanduser(p.replace("\\", "/"))
    if cwd and not os.path.isabs(exp):
        exp = os.path.join(cwd, exp)
    return exp


def norm(p: str, cwd: str | None = None) -> str:
    """Returns normalized absolute path with forward slashes."""
    if not p:
        return ""
    return os.path.normcase(os.path.abspath(expand_norm_base(p, cwd))).replace("\\", "/")


def real_norm(p: str, cwd: str | None = None) -> str:
    """Returns symlink-resolved normalized path with forward slashes."""
    if not p:
        return ""
    return os.path.normcase(os.path.realpath(os.path.abspath(expand_norm_base(p, cwd)))).replace("\\", "/")


def is_protected_path(p: str, raw_p: str | None = None, cwd: str | None = None) -> bool:
    """Returns True if logical or symlink-resolved path points to guard code or live agent config."""
    if os.environ.get("AGENTIC_ALLOW_SELF_EDIT") == "1":
        return False
    for cand in (p, real_norm(raw_p if raw_p is not None else p, cwd)):
        if cand and PROTECTED_PATH.search(cand):
            return True
    return False
