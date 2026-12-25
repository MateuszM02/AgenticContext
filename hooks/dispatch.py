#!/usr/bin/env python3
"""Unified in-process PreToolUse dispatcher for Claude, Antigravity, Codex, Copilot, and Cursor.

Runs agentic.guard (mirroring pretool.py fail-closed rules), commit_guard, and agy_guard in a single
Python VM instead of 3-6 serial subprocesses. Leaves hooks/pretool.py untouched.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))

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
_MCP_WRITE_RE = re.compile(r"write|edit|create|push|update|send|post", re.I)


def _format_decision(target: str, decision: str, reason: str, updated: tuple[dict, str, str] | None = None) -> str:
    if target == "agy":
        if updated is not None:
            _, key, rewritten = updated
            return json.dumps({"decision": "allow", "overwrite": {key: rewritten}})
        out: dict[str, str] = {"decision": decision}
        if reason:
            out["reason"] = reason
        return json.dumps(out)
    if target == "copilot":
        out_cp: dict[str, str] = {"permissionDecision": decision}
        if reason:
            out_cp["permissionDecisionReason"] = reason
        return json.dumps(out_cp)
    if target == "cursor":
        out_cu: dict[str, str] = {"permission": decision}
        if reason:
            out_cu["user_message"] = reason
            out_cu["agent_message"] = reason
        return json.dumps(out_cu)
    # claude / codex
    if updated is not None:
        ti, key, rewritten = updated
        return json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "updatedInput": dict(ti, **{key: rewritten}),
            }
        })
    if decision in ("deny", "ask"):
        return json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        })
    return ""


def evaluate_pretool(ev: dict, target: str = "auto") -> tuple[str, str]:
    """Evaluates PreToolUse guards in-process and returns (effective_target, json_stdout)."""
    if target in ("codex", "copilot", "cursor"):
        import hook_adapter  # noqa: E402

        canon = hook_adapter.translate_input(ev, target, "pre")
        is_agy = False
        eff_target = target
        tool = str(canon.get("tool_name") or "")
        ti = canon.get("tool_input") if isinstance(canon.get("tool_input"), dict) else {}
        cwd = str(canon.get("cwd") or ".")
    else:
        is_agy = target == "agy" or (target == "auto" and "toolCall" in ev)
        eff_target = "agy" if is_agy else "claude"
        if is_agy:
            tc = ev.get("toolCall") or {}
            tool = str(tc.get("name") or "")
            ti = tc.get("args") if isinstance(tc.get("args"), dict) else {}
            cwd = str(ti.get("Cwd") or ev.get("cwd") or ".")
        else:
            tool = str(ev.get("tool_name") or "")
            ti = ev.get("tool_input") if isinstance(ev.get("tool_input"), dict) else {}
            cwd = str(ev.get("cwd") or ".")

    # 1. Core security guard (fail-closed on unexpected errors, matching pretool.py)
    updated: tuple[dict, str, str] | None = None
    try:
        if tool in READ_TOOLS or tool in WRITE_TOOLS:
            check_file_access(ti, cwd, is_write=tool in WRITE_TOOLS)
        elif tool in CMD_TOOLS:
            key = "CommandLine" if "CommandLine" in ti else "command"
            cmd = str(ti.get(key) or "")
            check_bash(cmd, cwd)
            if tool in ("Bash", "run_command") and eff_target in ("claude", "agy"):
                rewritten = quiet_rewrite_cmd(cmd, is_agy) or (rtk_rewrite_cmd(cmd, is_agy) if is_agy else None)
                if rewritten is not None:
                    updated = (ti, key, rewritten)
        elif (tool.startswith("mcp") or is_agy) and _MCP_WRITE_RE.search(tool):
            scan_text(json.dumps(ti), tool)
    except GuardDeny as e:
        return eff_target, _format_decision(eff_target, "deny", f"guard: {e}")

    # 2. Commit guard (fast-skip unless tool is a command containing 'commit')
    if tool in CMD_TOOLS:
        cmd_s = str(ti.get("CommandLine") if "CommandLine" in ti else ti.get("command") or "")
        if "commit" in cmd_s:
            try:
                import commit_guard  # noqa: E402

                hit = commit_guard.check_payload(tool, ti, cwd)
                if hit:
                    return eff_target, _format_decision(eff_target, hit[0], f"commit-guard: {hit[1]}")
            except Exception:
                pass

    # 3. AGY guard (command flags, legacy Gemini <=3 slugs, LLM eval prompt)
    if tool in CMD_TOOLS or tool in WRITE_TOOLS:
        try:
            import agy_guard  # noqa: E402

            hit = agy_guard.check_payload(tool, ti, cwd)
            if hit:
                return eff_target, _format_decision(eff_target, hit[0], f"agy-guard: {hit[1]}")
        except Exception:
            pass

    if updated is not None:
        return eff_target, _format_decision(eff_target, "allow", "", updated=updated)
    return eff_target, _format_decision(eff_target, "allow", "")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Unified in-process PreToolUse dispatcher.")
    ap.add_argument("--target", choices=("auto", "claude", "agy", "codex", "copilot", "cursor"), default="auto")
    ap.add_argument("--event", choices=("pre",), default="pre")
    args = ap.parse_args(argv)

    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
    ev = json.loads(raw) if raw else {}
    if not isinstance(ev, dict):
        ev = {}
    _, out = evaluate_pretool(ev, args.target)
    if out:
        print(out)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:  # fail closed like pretool.py
        print(f"guard error: {e!r}", file=sys.stderr)
        sys.exit(2)
