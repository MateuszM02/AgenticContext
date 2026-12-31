#!/usr/bin/env python3
"""Unified in-process PreToolUse and Stop dispatcher for Claude, Antigravity, Codex, Copilot, and Cursor.

For PreToolUse, runs agentic.guard (mirroring pretool.py fail-closed rules), commit_guard, and
agy_guard in a single Python VM instead of 3-6 serial subprocesses. For Stop, runs
verify_stop.evaluate() first and skips session_end.evaluate() reflection when tests fail or time out.
Leaves hooks/pretool.py, standalone hooks/verify_stop.py, and hooks/session_end.py untouched/usable.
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

_MCP_WRITE_RE = re.compile(r"write|edit|create|push|update|send|post|upload|submit|delete|remove|reply|set_|review", re.I)

__all__ = [
    "_check_live_personal_data",
    "_check_scope_lock",
    "_check_write_hygiene",
    "evaluate_pretool",
    "evaluate_stop",
    "main",
]


def _cmd_str(ti: dict) -> str:
    val = ti.get("CommandLine") if ti.get("CommandLine") is not None else ti.get("command")
    return str(val) if val is not None else ""


def _check_live_personal_data(tool: str, ti: dict, cwd: str) -> str | None:
    from _dispatch_guards import check_live_personal_data

    return check_live_personal_data(tool, ti, cwd)


def _check_privacy_leak(ti: dict, cwd: str) -> str | None:
    from _dispatch_guards import check_privacy_leak

    return check_privacy_leak(ti, cwd)


def _check_scope_lock(ti: dict, cwd: str) -> tuple[str, str] | None:
    from _dispatch_guards import check_scope_lock

    return check_scope_lock(ti, cwd)


def _check_write_hygiene(ti: dict, cwd: str, *, is_full_write: bool = True) -> str | None:
    from _dispatch_guards import check_write_hygiene

    return check_write_hygiene(ti, cwd, REPO, is_full_write=is_full_write)


def _format_decision(
    target: str,
    decision: str,
    reason: str,
    updated: tuple[dict, str, str] | None = None,
    extra_context: str = "",
) -> str:
    if target == "agy":
        if updated is not None:
            return json.dumps({"decision": "allow", "overwrite": {updated[1]: updated[2]}})
        return json.dumps({"decision": decision, **({"reason": reason} if reason else {})})
    if target == "copilot":
        return json.dumps({"permissionDecision": decision, **({"permissionDecisionReason": reason} if reason else {})})
    if target == "cursor":
        return json.dumps({"permission": decision, **({"user_message": reason, "agent_message": reason} if reason else {})})
    out: dict = {"hookEventName": "PreToolUse"}
    if updated is not None:
        ti, key, rewritten = updated
        out["updatedInput"] = dict(ti, **{key: rewritten})
    elif decision in ("deny", "ask"):
        out["permissionDecision"] = decision
        out["permissionDecisionReason"] = reason
    if extra_context and decision != "deny":
        out["additionalContext"] = extra_context
    if len(out) == 1:
        return ""
    return json.dumps({"hookSpecificOutput": out})


def _parse_pretool_event(ev: dict, target: str) -> tuple[str, bool, str, dict, str]:
    if target in ("codex", "copilot", "cursor"):
        import hook_adapter  # noqa: E402

        canon = hook_adapter.translate_input(ev, target, "pre")
        ti = canon.get("tool_input") if isinstance(canon.get("tool_input"), dict) else {}
        return target, False, str(canon.get("tool_name") or ""), ti, str(canon.get("cwd") or ".")
    is_agy = target == "agy" or (target == "auto" and "toolCall" in ev)
    if is_agy:
        tc = ev.get("toolCall") or {}
        ti = tc.get("args") if isinstance(tc.get("args"), dict) else {}
        return "agy", True, str(tc.get("name") or ""), ti, str(ti.get("Cwd") or ev.get("cwd") or ".")
    ti = ev.get("tool_input") if isinstance(ev.get("tool_input"), dict) else {}
    return "claude", False, str(ev.get("tool_name") or ""), ti, str(ev.get("cwd") or ".")


def _run_core_guard(eff_target: str, is_agy: bool, tool: str, ti: dict, cwd: str) -> tuple[str | None, tuple[dict, str, str] | None]:
    updated: tuple[dict, str, str] | None = None
    try:
        if tool in READ_TOOLS or tool in WRITE_TOOLS:
            check_file_access(ti, cwd, is_write=tool in WRITE_TOOLS)
        elif tool in CMD_TOOLS:
            key = "CommandLine" if ti.get("CommandLine") is not None else "command"
            cmd = _cmd_str(ti)
            check_bash(cmd, cwd)
            if tool in ("Bash", "run_command") and eff_target in ("claude", "agy"):
                rewritten = quiet_rewrite_cmd(cmd, is_agy) or (rtk_rewrite_cmd(cmd, is_agy) if is_agy else None)
                if rewritten is not None:
                    updated = (ti, key, rewritten)
        elif (tool.startswith("mcp") or is_agy) and _MCP_WRITE_RE.search(tool):
            scan_text(json.dumps(ti), tool)
    except GuardDeny as e:
        return f"guard: {e}", None
    return None, updated


_AGY_PREFILTER_MARKERS = ("agy", "antigravity", "gemini", "agentmode", "run_eval", "pytest", "claude")


def _needs_agy_guard(tool: str, ti: dict) -> bool:
    if tool in CMD_TOOLS:
        hay = _cmd_str(ti).lower()
    elif tool in WRITE_TOOLS:
        parts = [str(ti.get(k) or "") for k in ("file_path", "notebook_path", "path", "filePath", "Path", "AbsolutePath", "TargetFile")]
        parts.extend(str(ti.get(k) or "") for k in ("content", "new_string", "new_source", "Content", "CodeContent", "Replacement", "ReplacementContent"))
        for k in ("edits", "ReplacementChunks"):
            v = ti.get(k)
            if isinstance(v, list):
                for item in v:
                    if isinstance(item, dict):
                        parts.extend(str(item.get(sk) or "") for sk in ("new_string", "ReplacementContent", "Replacement"))
        hay = "\n".join(parts).lower()
    else:
        return False
    return any(m in hay for m in _AGY_PREFILTER_MARKERS)


def _run_secondary_guards(tool: str, ti: dict, cwd: str, asks: list[str]) -> str | None:
    if tool in CMD_TOOLS and "commit" in _cmd_str(ti):
        try:
            import commit_guard  # noqa: E402

            hit = commit_guard.check_payload(tool, ti, cwd)
            if hit:
                msg = f"commit-guard: {hit[1]}"
                if hit[0] == "deny":
                    return msg
                if msg not in asks:
                    asks.append(msg)
        except Exception as e:
            print(f"commit-guard error: {e!r}", file=sys.stderr)
    if (tool in CMD_TOOLS or tool in WRITE_TOOLS) and _needs_agy_guard(tool, ti):
        try:
            import agy_guard  # noqa: E402

            hit = agy_guard.check_payload(tool, ti, cwd)
            if hit:
                msg = f"agy-guard: {hit[1]}"
                if hit[0] == "deny":
                    return msg
                if msg not in asks:
                    asks.append(msg)
        except Exception as e:
            print(f"agy-guard error: {e!r}", file=sys.stderr)
    return None


def _eval_single_target(eff_target: str, is_agy: bool, tool: str, ti: dict, cwd: str, asks: list[str]) -> tuple[str | None, tuple[dict, str, str] | None]:
    guard_err, updated = _run_core_guard(eff_target, is_agy, tool, ti, cwd)
    if guard_err:
        return guard_err, None
    if tool in WRITE_TOOLS or tool in CMD_TOOLS:
        live_hit = _check_live_personal_data(tool, ti, cwd)
        if live_hit:
            return f"guard: {live_hit}", None
    if tool in WRITE_TOOLS:
        hyg_hit = _check_write_hygiene(ti, cwd, is_full_write=(tool in ("Write", "write_file", "write_to_file")))
        if hyg_hit:
            return f"hygiene: {hyg_hit}", None
        scope_hit = _check_scope_lock(ti, cwd)
        if scope_hit:
            msg = f"scope-lock: {scope_hit[1]}"
            if scope_hit[0] == "deny":
                return msg, None
            if msg not in asks:
                asks.append(msg)
        priv_hit = _check_privacy_leak(ti, cwd)
        if priv_hit:
            msg = f"privacy: {priv_hit}"
            if msg not in asks:
                asks.append(msg)
    sec_deny = _run_secondary_guards(tool, ti, cwd, asks)
    if sec_deny:
        return sec_deny, None
    return None, updated


def _check_quota_guard_pretool(eff_target: str, ev: dict, tool: str, cwd: str) -> tuple[str | None, str]:
    """Checks off-by-default quota guard on write/shell tools (read-only cache check, 0 overhead when off)."""
    if tool not in WRITE_TOOLS and tool not in CMD_TOOLS:
        return None, ""
    import os

    from _hook_io import atomic_write_json, is_temp_dir, state_path

    if cwd and is_temp_dir(cwd, empty_is_temp=False) and not os.environ.get("AGENTIC_USAGE_CACHE_FILE", "").strip():
        return None, ""
    try:
        from agentic.usage import evaluate_quota_guard

        guard = evaluate_quota_guard(eff_target, ev=ev, allow_bg_refresh=False, read_only=True)
    except Exception:
        return None, ""
    if not guard or not guard["triggered"]:
        return None, ""
    if guard["mode"] == "ask":
        return f"quota-guard: {guard['message']}", ""
    if eff_target not in ("claude", "codex"):
        return None, ""
    conv_id = str(ev.get("conversationId") or ev.get("session_id") or ev.get("transcriptPath") or ev.get("transcript_path") or "default")
    dedup_path = state_path("recall-dedup.json", "AGENTIC_RECALL_DEDUP_FILE", "agentic-recall-dedup.json")
    try:
        dedup_data = json.loads(dedup_path.read_text(encoding="utf-8")) if dedup_path.is_file() else {}
        if not isinstance(dedup_data, dict):
            dedup_data = {}
    except Exception:
        dedup_data = {}
    conv_state = dedup_data.get(conv_id) if isinstance(dedup_data.get(conv_id), dict) else {}
    cur_pct = float(guard["min_tripped_pct"])
    prev_pct = conv_state.get("quota_stop_pretool_pct")
    if isinstance(prev_pct, (int, float)) and cur_pct > float(prev_pct) - 2.0:
        return None, ""
    conv_state = dict(conv_state, quota_stop_pretool_pct=cur_pct)
    dedup_data[conv_id] = conv_state
    try:
        atomic_write_json(dedup_path, dedup_data, prefix=".rd-")
    except OSError:
        pass
    return None, guard["message"]


def evaluate_pretool(ev: dict, target: str = "auto") -> tuple[str, str]:
    """Evaluates PreToolUse guards in-process and returns (effective_target, json_stdout)."""
    eff_target, is_agy, tool, ti, cwd = _parse_pretool_event(ev, target)
    patch_files = ti.get("_patch_files") if tool in WRITE_TOOLS else None
    targets = (
        ([dict(ti, file_path=fp) for fp in patch_files if isinstance(fp, str) and fp.strip()] or [ti])
        if isinstance(patch_files, list) and len(patch_files) > 1
        else [ti]
    )
    asks: list[str] = []
    updated: tuple[dict, str, str] | None = None
    for sub_ti in targets:
        deny_msg, sub_updated = _eval_single_target(eff_target, is_agy, tool, sub_ti, cwd, asks)
        if deny_msg:
            return eff_target, _format_decision(eff_target, "deny", deny_msg)
        if sub_updated is not None and updated is None:
            updated = sub_updated
    qg_ask, qg_ctx = _check_quota_guard_pretool(eff_target, ev, tool, cwd)
    if qg_ask:
        asks.append(qg_ask)
    if asks:
        return eff_target, _format_decision(eff_target, "ask", "; ".join(asks), extra_context=qg_ctx)
    return eff_target, _format_decision(eff_target, "allow", "", updated=updated, extra_context=qg_ctx)


def _format_stop_decision(target: str, payload: dict | None) -> str:
    if not payload:
        return "" if target == "claude" else "{}"
    if target == "cursor" and payload.get("decision") == "block":
        return json.dumps({"followup_message": str(payload.get("reason") or "")})
    return json.dumps(payload)


def evaluate_stop(ev: dict, target: str = "auto") -> tuple[str, str]:
    """Evaluates Stop hooks in-process: verify_stop first, then session_end reflection if passing."""
    if not isinstance(ev, dict):
        ev = {}
    if target in ("codex", "copilot", "cursor"):
        import hook_adapter  # noqa: E402

        payload = hook_adapter.translate_input(ev, target, "stop")
        is_agy = False
        eff_target = target
    else:
        is_agy = target == "agy" or (
            target == "auto" and any(k in ev for k in ("conversationId", "terminationReason", "agentId"))
        )
        eff_target = "agy" if is_agy else "claude"
        payload = ev

    try:
        import verify_stop  # noqa: E402

        hit = verify_stop.evaluate(payload, is_agy=is_agy)
        if hit:
            return eff_target, _format_stop_decision(eff_target, hit)
    except Exception as e:
        print(f"verify-stop error: {e!r}", file=sys.stderr)

    try:
        import session_end  # noqa: E402

        hit = session_end.evaluate(payload, is_agy=is_agy, event_kind="stop")
        if hit:
            return eff_target, _format_stop_decision(eff_target, hit)
    except Exception as e:
        print(f"session-end error: {e!r}", file=sys.stderr)

    return eff_target, _format_stop_decision(eff_target, None)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Unified in-process PreToolUse and Stop dispatcher.")
    ap.add_argument("--target", choices=("auto", "claude", "agy", "codex", "copilot", "cursor"), default="auto")
    ap.add_argument("--event", choices=("pre", "stop"), default="pre")
    args = ap.parse_args(argv)

    if args.event == "stop":
        try:
            raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
            ev = json.loads(raw) if raw else {}
        except Exception as e:
            print(f"stop stdin error: {e!r}", file=sys.stderr)
            ev = {}
        if not isinstance(ev, dict):
            ev = {}
        try:
            _, out = evaluate_stop(ev, args.target)
        except Exception as e:
            print(f"stop error: {e!r}", file=sys.stderr)
            out = "" if args.target == "claude" else "{}"
        if out:
            print(out)
        return

    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
    try:
        ev = json.loads(raw) if raw else {}
    except ValueError as e:
        print(f"guard stdin error: {e!r}", file=sys.stderr)
        sys.exit(2)
    if not isinstance(ev, dict):
        ev = {}
    _, out = evaluate_pretool(ev, args.target)
    if out:
        print(out)


if __name__ == "__main__":
    is_stop = ("--event=stop" in sys.argv) or any(
        sys.argv[i] == "--event" and i + 1 < len(sys.argv) and sys.argv[i + 1] == "stop"
        for i in range(len(sys.argv))
    )
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:  # PreToolUse fails closed like pretool.py; Stop fails open
        if is_stop:
            print(f"stop error: {e!r}", file=sys.stderr)
            is_claude = "--target=claude" in sys.argv or any(
                sys.argv[i] == "--target" and i + 1 < len(sys.argv) and sys.argv[i + 1] == "claude"
                for i in range(len(sys.argv))
            )
            if not is_claude:
                print("{}")
            sys.exit(0)
        print(f"guard error: {e!r}", file=sys.stderr)
        sys.exit(2)
