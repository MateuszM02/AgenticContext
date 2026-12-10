"""Machine rule and cross-platform hook command generators."""
from __future__ import annotations

import os
import shlex
import shutil
import sys

from agentic import REPO


def render_machine_rules(platform_name: str | None = None, which_fn=shutil.which) -> str:
    """Generates OS-accurate machine.md facts and local PATH tool inventory."""
    plat = platform_name or sys.platform
    tools = ("rg", "jq", "uv", "pwsh", "prettier", "ruff", "rtk", "gh", "node", "python3", "python")
    present = [f"`{c}`" for c in tools if which_fn(c)]
    missing = [f"`{c}`" for c in tools if not which_fn(c)]
    inv = "; ".join(
        p
        for p in (
            f"On PATH: {', '.join(present)}" if present else "",
            f"Not on PATH: {', '.join(missing)}" if missing else "",
        )
        if p
    )

    lines = ["---", "root: false", "description: Facts about this machine", "---", "# This machine", ""]
    if plat == "darwin":
        lines.extend([
            "- macOS. Default shell is zsh; Homebrew binaries live under `/opt/homebrew/bin` or `/usr/local/bin`.",
            "- Terminal and Python/Node tooling use UTF-8 natively.",
            "- Quote paths with spaces and use forward slashes in Python and Node code; avoid hard-coding `/Users/<name>`.",
        ])
    elif plat.startswith("win"):
        lines.extend([
            "- Windows 11. Claude's shell tool is Git Bash; for cmdlets run `powershell -NoProfile -Command \"...\"`.",
            "- The console code page is not UTF-8. Set `PYTHONIOENCODING=utf-8` when Python reads or prints non-ASCII text.",
            "- Quote paths with spaces. Use forward slashes in Node and Python code, and never hard-code `C:\\Users\\<name>`.",
        ])
    else:
        lines.extend([
            "- Linux / POSIX. Default shell is POSIX sh/bash; user binaries live in `~/.local/bin`.",
            "- Quote paths with spaces and use forward slashes in Python and Node code.",
        ])
    if inv:
        lines.append(f"- {inv}.")
    return "\n".join(lines) + "\n"


def hook_command(script_name: str, fallback_json: str, extra_args: tuple[str, ...] = ()) -> str:
    """Builds a cross-platform shell command invoking hooks/<script_name> with a fail-open fallback."""
    py = sys.executable.replace("\\", "/")
    extra = (" " + " ".join(extra_args)) if extra_args else ""
    if os.name == "nt":
        win_script = str(REPO / "hooks" / script_name)
        return f'if exist "{win_script}" ("{sys.executable}" -I "{win_script}"{extra}) else (echo {fallback_json})'
    return (
        f'd="${{AGENTIC_CONTEXT_DIR:-${{CLAUDE_GLOBAL_DIR:-{REPO.as_posix()}}}}}/hooks/{script_name}"; '
        f'if [ -f "$d" ]; then {shlex.quote(py)} -I "$d"{extra}; else echo \'{fallback_json}\'; fi'
    )
