#!/usr/bin/env python3
"""Unified in-process PreToolUse and Stop dispatcher for Claude, Antigravity, Codex, Copilot, and Cursor.

For PreToolUse, runs agentic.guard (mirroring pretool.py fail-closed rules), commit_guard, and
agy_guard in a single Python VM instead of 3-6 serial subprocesses. For Stop, runs
verify_stop.evaluate() first and skips session_end.evaluate() reflection when tests fail or time out.
Leaves hooks/pretool.py, standalone hooks/verify_stop.py, and hooks/session_end.py untouched/usable.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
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
    norm,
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
_HYGIENE_SKIP_EXTS = {".md", ".txt", ".json", ".jsonc", ".toml", ".yaml", ".yml"}
_HARDCODED_HOME_RE = re.compile(r"(?<![A-Za-z0-9_])(?:/Users/[A-Za-z0-9._-]+/|C:\\Users\\[A-Za-z0-9._-]+\\)")
_PY310_TOMLLIB_RE = re.compile(r"(?m)^import\s+tomllib\b")
_PY310_MATCH_RE = re.compile(r"(?m)^[ \t]*match\s+[^:\n]+:\s*$")
_LIVE_DATA_RE = re.compile(
    r"(?:/library/application support/backup321(?:/|$)|/appdata/local/backup321(?:/|$)"
    r"|%localappdata%[/\\]backup321(?:[/\\]|$)|(?:^|/)(?:users/[^/]+|home/[^/]+)/backup321(?:/|$))",
    re.I,
)
_LIVE_DATA_CMD_RE = re.compile(
    r"(?:(?:^|\s)(?:>>?|tee|cp|mv|rm|remove-item|set-content)\b|\bsed\s+-i)",
    re.I,
)
_LIVE_DATA_PATH_RE = re.compile(
    r"(?:library[/\\]application support[/\\]backup321|appdata[/\\]local[/\\]backup321"
    r"|%localappdata%[/\\]backup321|(?:~|\$HOME|\$\{HOME\}|/users/[^/\s'\"]+|/home/[^/\s'\"]+)[/\\]backup321)",
    re.I,
)
_SHARED_MEMORY_SUB = re.compile(r"backup321[/\\]common[/\\]agentic-memory(?:[/\\]|$)", re.I)


def _extract_target_and_text(ti: dict) -> tuple[str, str]:
    raw_p = str(
        ti.get("file_path")
        or ti.get("notebook_path")
        or ti.get("Path")
        or ti.get("AbsolutePath")
        or ti.get("TargetFile")
        or ""
    )
    chunks: list[str] = []
    for k in ("content", "new_string", "Content", "CodeContent", "Replacement", "ReplacementContent"):
        v = ti.get(k)
        if isinstance(v, str) and v:
            chunks.append(v)
    for k in ("edits", "ReplacementChunks"):
        v = ti.get(k)
        if isinstance(v, list):
            for item in v:
                if isinstance(item, dict):
                    for sk in ("new_string", "ReplacementContent", "Replacement"):
                        sv = item.get(sk)
                        if isinstance(sv, str) and sv:
                            chunks.append(sv)
    return raw_p, "\n".join(chunks)


def _find_repo_lint_cfg(target_path: str, cwd: str) -> Path | None:
    starts: list[Path] = []
    if target_path:
        starts.append(Path(norm(target_path, cwd)).parent)
    if cwd:
        starts.append(Path(norm(cwd)))
    seen: set[Path] = set()
    for start in starts:
        cur = start
        for _ in range(6):
            if cur in seen:
                break
            seen.add(cur)
            cand = cur / ".agentic-lint.json"
            if cand.is_file():
                return cand
            if (cur / ".git").exists():
                break
            if cur.parent == cur:
                break
            cur = cur.parent
    return None


def _check_write_hygiene(ti: dict, cwd: str) -> str | None:
    raw_p, text = _extract_target_and_text(ti)
    if not raw_p or not text:
        return None
    p = norm(raw_p, cwd)
    p_low = p.lower()
    base = os.path.basename(p_low)
    ext = os.path.splitext(base)[1]
    is_test = base.startswith(("test_", "verify_")) or base.endswith("_test.py")

    if os.environ.get("AGENTIC_ALLOW_HOME_PATHS") != "1" and ext not in _HYGIENE_SKIP_EXTS and not is_test:
        if _HARDCODED_HOME_RE.search(text):
            return f"hardcoded user home path in {base}; use Path.home()/os.path.expanduser (or set AGENTIC_ALLOW_HOME_PATHS=1)."

    if os.environ.get("AGENTIC_ALLOW_PY310") != "1" and ext == ".py":
        repo_low = norm(str(REPO)).lower().rstrip("/")
        is_py39_dir = (
            "/agenticcontext/scripts/" in p_low
            or ("/agenticcontext/.rulesync/skills/" in p_low and "/scripts/" in p_low)
            or p_low.startswith(f"{repo_low}/scripts/")
            or (p_low.startswith(f"{repo_low}/.rulesync/skills/") and "/scripts/" in p_low)
        )
        if is_py39_dir:
            if _PY310_TOMLLIB_RE.search(text) and "try:" not in text:
                return f"unguarded `import tomllib` in Python 3.9-compatible {base}; guard with try/except (or set AGENTIC_ALLOW_PY310=1)."
            if _PY310_MATCH_RE.search(text):
                return f"Python 3.10+ match/case in Python 3.9-compatible {base} (or set AGENTIC_ALLOW_PY310=1)."

    cfg_path = _find_repo_lint_cfg(raw_p, cwd)
    if cfg_path is not None:
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            rules = cfg.get("rules") if isinstance(cfg, dict) else None
            if isinstance(rules, list):
                for rule in rules:
                    if not isinstance(rule, dict):
                        continue
                    glob_pat = str(rule.get("glob") or "*")
                    pat = str(rule.get("pattern") or "")
                    if pat and (fnmatch.fnmatch(base, glob_pat.lower()) or fnmatch.fnmatch(p_low, glob_pat.lower())):
                        if re.search(pat, text):
                            msg = str(rule.get("message") or f"matched repo lint rule {pat!r}")
                            return f"{base}: {msg}"
        except Exception:
            pass
    return None


def _is_protected_live_data(path_str: str) -> bool:
    if not path_str or _SHARED_MEMORY_SUB.search(path_str):
        return False
    return bool(_LIVE_DATA_RE.search(path_str))


def _check_live_personal_data(tool: str, ti: dict, cwd: str) -> str | None:
    if os.environ.get("AGENTIC_ALLOW_LIVE_DATA") == "1":
        return None
    if tool in WRITE_TOOLS:
        raw_p, _ = _extract_target_and_text(ti)
        p = norm(raw_p, cwd)
        if _is_protected_live_data(p):
            return f"writing to live personal data dir ({p}) is blocked; set AGENTIC_ALLOW_LIVE_DATA=1 if intended."
        return None
    if tool in CMD_TOOLS:
        cmd = str(ti.get("CommandLine") if "CommandLine" in ti else ti.get("command") or "")
        for seg in re.split(r"(?:&&|\|\||[;|\n])+", cmd):
            if not _LIVE_DATA_CMD_RE.search(seg) or not _LIVE_DATA_PATH_RE.search(seg):
                continue
            # Allow mutations targeting the shared agentic-memory store explicitly.
            cleaned = _SHARED_MEMORY_SUB.sub("", seg)
            if _LIVE_DATA_PATH_RE.search(cleaned):
                return "modifying live backup321 personal data dir via shell is blocked; set AGENTIC_ALLOW_LIVE_DATA=1 if intended."
    return None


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

    # 1b. Live personal-data-dir guard (backup321, excluding shared agentic-memory store)
    live_hit = _check_live_personal_data(tool, ti, cwd)
    if live_hit:
        return eff_target, _format_decision(eff_target, "deny", f"guard: {live_hit}")

    # 1c. Deterministic in-process write hygiene lint (hardcoded homes, py3.9 compat, .agentic-lint.json)
    if tool in WRITE_TOOLS:
        hyg_hit = _check_write_hygiene(ti, cwd)
        if hyg_hit:
            return eff_target, _format_decision(eff_target, "deny", f"hygiene: {hyg_hit}")

    # 2. Commit guard (fast-skip unless tool is a command containing 'commit')
    if tool in CMD_TOOLS:
        cmd_s = str(ti.get("CommandLine") if "CommandLine" in ti else ti.get("command") or "")
        if "commit" in cmd_s:
            try:
                import commit_guard  # noqa: E402

                hit = commit_guard.check_payload(tool, ti, cwd)
                if hit:
                    return eff_target, _format_decision(eff_target, hit[0], f"commit-guard: {hit[1]}")
            except Exception as e:
                print(f"commit-guard error: {e!r}", file=sys.stderr)

    # 3. AGY guard (command flags, legacy Gemini <=3 slugs, LLM eval prompt)
    if tool in CMD_TOOLS or tool in WRITE_TOOLS:
        try:
            import agy_guard  # noqa: E402

            hit = agy_guard.check_payload(tool, ti, cwd)
            if hit:
                return eff_target, _format_decision(eff_target, hit[0], f"agy-guard: {hit[1]}")
        except Exception as e:
            print(f"agy-guard error: {e!r}", file=sys.stderr)

    if updated is not None:
        return eff_target, _format_decision(eff_target, "allow", "", updated=updated)
    return eff_target, _format_decision(eff_target, "allow", "")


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
    ev = json.loads(raw) if raw else {}
    if not isinstance(ev, dict):
        ev = {}
    _, out = evaluate_pretool(ev, args.target)
    if out:
        print(out)


if __name__ == "__main__":
    is_stop = "--event" in sys.argv and "stop" in sys.argv
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:  # PreToolUse fails closed like pretool.py; Stop fails open
        if is_stop:
            print(f"stop error: {e!r}", file=sys.stderr)
            if "claude" not in sys.argv:
                print("{}")
            sys.exit(0)
        print(f"guard error: {e!r}", file=sys.stderr)
        sys.exit(2)
