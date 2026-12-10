"""PreToolUse hook: safety guard plus a quiet wrapper for noisy test/build commands.

Denies (with a reason Claude or Antigravity sees): secrets in written content, commands, MCP writes and pending
commits or pushes; reads of secret files; edits/deletes of guard scripts and live settings; pipe-to-shell downloads;
recursive deletes of roots, home or variable paths; force push, reset --hard, clean -f, discarding all changes,
commits skipping hooks or with another author or email; overwriting benchmark results.
Allowed Bash / run_command calls that match a noisy test/build command are rewritten through quiet.py (or rtk).
Any internal error exits 2, so with failClosed the guard fails closed.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.guard import (  # noqa: E402
    GuardDeny,
    check_bash,
    check_file_access,
    quiet_rewrite_cmd,
    rtk_rewrite_cmd,
    scan_text,
)

READ_TOOLS = {"Read", "read_file", "view_file"}
WRITE_TOOLS = {
    "Edit",
    "Write",
    "MultiEdit",
    "NotebookEdit",
    "write_file",
    "write_to_file",
    "edit_file",
    "replace_file_content",
    "multi_replace_file_content",
}
CMD_TOOLS = {"Bash", "PowerShell", "Monitor", "run_command"}


def emit_deny(why: str, is_agy: bool) -> None:
    if is_agy:
        print(json.dumps({"decision": "deny", "reason": f"guard: {why}"}))
    else:
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": f"guard: {why}",
            }
        }))
    sys.exit(0)


def emit_rewrite(ti: dict, key: str, rewritten: str, is_agy: bool) -> None:
    if is_agy:
        print(json.dumps({"decision": "allow", "overwrite": {key: rewritten}}))
    else:
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "updatedInput": dict(ti, **{key: rewritten}),
            }
        }))


def main() -> None:
    d = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    is_agy = "toolCall" in d
    if is_agy:
        tc = d.get("toolCall") or {}
        tool, ti = tc.get("name", ""), tc.get("args") or {}
        cwd = ti.get("Cwd") or d.get("cwd") or "."
    else:
        tool, ti, cwd = d.get("tool_name", ""), d.get("tool_input") or {}, d.get("cwd") or "."

    try:
        if tool in READ_TOOLS or tool in WRITE_TOOLS:
            check_file_access(ti, cwd, is_write=tool in WRITE_TOOLS)
        elif tool in CMD_TOOLS:
            key = "CommandLine" if "CommandLine" in ti else "command"
            cmd = ti.get(key, "")
            check_bash(cmd, cwd)
            if tool in ("Bash", "run_command"):
                rewritten = quiet_rewrite_cmd(cmd, is_agy) or (rtk_rewrite_cmd(cmd, is_agy) if is_agy else None)
                if rewritten is not None:
                    emit_rewrite(ti, key, rewritten, is_agy)
                    return
        elif (tool.startswith("mcp") or is_agy) and re.search(r"write|edit|create|push|update|send|post", tool, re.I):
            scan_text(json.dumps(ti), tool)
    except GuardDeny as e:
        emit_deny(str(e), is_agy)

    if is_agy:
        print(json.dumps({"decision": "allow"}))


try:
    main()
except SystemExit:
    raise
except Exception as e:  # fail closed
    print(f"guard error: {e!r}", file=sys.stderr)
    sys.exit(2)
