"""PreToolUse safety guard and command rewriting package."""
from __future__ import annotations

from agentic.guard.paths import GuardDeny, is_protected_path, norm, real_norm
from agentic.guard.rewrite import quiet_rewrite_cmd, rtk_rewrite_cmd
from agentic.guard.shell import check_bash, check_file_access, has_pipe_to_shell, scan_text, strip_cmd_wrappers

__all__ = [
    "GuardDeny",
    "check_bash",
    "check_file_access",
    "has_pipe_to_shell",
    "is_protected_path",
    "norm",
    "quiet_rewrite_cmd",
    "real_norm",
    "rtk_rewrite_cmd",
    "scan_text",
    "strip_cmd_wrappers",
]
