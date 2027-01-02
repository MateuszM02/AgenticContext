#!/usr/bin/env python3
"""Cross-agent hook payload adapter for Codex, GitHub Copilot, and Cursor.

Translates native stdin JSON into the canonical Claude-style payload expected by
hooks/pretool.py, commit_guard.py, agy_guard.py, memory_commit.py, session_start.py,
session_end.py, and verify_stop.py, then translates stdout/exit codes back cleanly.
Does not modify pretool.py or agentic/guard/*.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

_TOOL_MAP = {
    "bash": "Bash",
    "shell": "Bash",
    "powershell": "PowerShell",
    "run_in_terminal": "Bash",
    "run_shell_command": "Bash",
    "run_command": "Bash",
    "terminal": "Bash",
    "execute_command": "Bash",
    "exec_command": "Bash",
    "apply_patch": "Edit",
    "edit": "Edit",
    "edit_file": "Edit",
    "replace_in_file": "Edit",
    "str_replace": "Edit",
    "strreplace": "Edit",
    "write": "Write",
    "write_file": "Write",
    "create_file": "Write",
    "read": "Read",
    "read_file": "Read",
    "view_file": "Read",
}


def _parse_args_obj(raw: object) -> dict:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {"command": raw}
    return {}


def _canonical_tool_name(name: str) -> str:
    low = (name or "").strip().lower()
    if low in _TOOL_MAP:
        return _TOOL_MAP[low]
    if low.startswith("mcp") or "memory_" in low:
        return name
    if re.search(r"shell|bash|terminal|exec", low):
        return "Bash"
    if re.search(r"patch|replace|edit", low):
        return "Edit"
    if re.search(r"write|create", low):
        return "Write"
    if re.search(r"read|view", low):
        return "Read"
    return name


def _first_str(src: dict, keys: tuple[str, ...]) -> str | None:
    for k in keys:
        if k in src and isinstance(src[k], str):
            return src[k]
    return None


def _extract_patch_file(ti: dict) -> None:
    if "file_path" in ti:
        return
    patch_txt = str(ti.get("patch") or ti.get("input") or "")
    matches = [m.strip() for m in re.findall(r"\*\*\*\s+(?:Update File|Add File|Delete File|Move to):\s+(.+)", patch_txt) if m.strip()]
    if matches:
        ti["file_path"] = matches[0]
        if len(matches) > 1:
            ti["_patch_files"] = matches
    if "new_string" not in ti and patch_txt:
        ti["new_string"] = patch_txt


def _normalize_tool_input(tool: str, args: dict, raw_ev: dict) -> dict:
    ti = dict(args)
    if tool == "Bash" and "command" not in ti:
        cmd = _first_str(ti, ("CommandLine", "cmd", "script")) or _first_str(raw_ev, ("command",))
        if cmd is not None:
            ti["command"] = cmd
    if tool in ("Read", "Write", "Edit") and "file_path" not in ti:
        fp = _first_str(ti, ("path", "Path", "filePath", "TargetFile", "AbsolutePath", "file")) or _first_str(raw_ev, ("file_path",))
        if fp is not None:
            ti["file_path"] = fp
        _extract_patch_file(ti)
    if tool == "Write" and "content" not in ti and "Content" in ti:
        ti["content"] = ti["Content"]
    if tool == "Edit" and "new_string" not in ti:
        ns = _first_str(ti, ("newString", "new_str", "Replacement", "content", "Content"))
        if ns is not None:
            ti["new_string"] = ns
    return ti


def _infer_cursor_tool(ev: dict, raw_args: dict) -> str:
    raw_name = str(ev.get("tool_name") or "")
    if raw_name:
        return raw_name
    if "command" in ev:
        return "Bash"
    if "file_path" not in ev and "path" not in ev:
        return ""
    for k in ("file_path", "path", "content", "Content", "new_string", "newString", "new_str", "old_string", "edits"):
        if k in ev and k not in raw_args:
            raw_args[k] = ev[k]
    ev_name = str(ev.get("hook_event_name") or "").lower()
    is_write_like = any(k in raw_args for k in ("content", "Content", "new_string", "newString", "new_str", "edits"))
    if ev_name == "beforereadfile" and not is_write_like:
        return "Read"
    if any(k in raw_args for k in ("new_string", "newString", "new_str", "old_string", "edits")):
        return "Edit"
    return "Write"


def translate_input(ev: dict, target: str, event: str) -> dict:
    cwd = str(ev.get("cwd") or (ev.get("workspace_roots") or [""])[0] or ".")
    if event in ("start", "stop"):
        out = dict(ev)
        out.setdefault("cwd", cwd)
        return out

    if target == "copilot":
        raw_name = str(ev.get("toolName") or ev.get("tool_name") or "")
        raw_args = _parse_args_obj(ev.get("toolArgs") if "toolArgs" in ev else ev.get("tool_input"))
    elif target == "cursor":
        raw_args = _parse_args_obj(ev.get("tool_input"))
        raw_name = _infer_cursor_tool(ev, raw_args)
        if not raw_args and "command" in ev:
            raw_args = {"command": ev["command"]}
        elif not raw_args and "file_path" in ev:
            raw_args = {"file_path": ev["file_path"]}
    else:  # codex
        raw_name = str(ev.get("tool_name") or "")
        raw_args = _parse_args_obj(ev.get("tool_input"))

    tool = _canonical_tool_name(raw_name)
    ti = _normalize_tool_input(tool, raw_args, ev)
    out = {
        "tool_name": tool,
        "tool_input": ti,
        "cwd": cwd,
    }
    if ev.get("transcript_path"):
        out["transcript_path"] = ev["transcript_path"]
    if ev.get("session_id"):
        out["session_id"] = ev["session_id"]
    return out


def _translate_pre_output(target: str, txt: str) -> str:
    decision = "allow"
    reason = ""
    if txt:
        try:
            data = json.loads(txt)
        except ValueError:
            data = {}
        if isinstance(data, dict):
            raw_hso = data.get("hookSpecificOutput")
            hso = raw_hso if isinstance(raw_hso, dict) else data
            dec = str(hso.get("permissionDecision") or hso.get("decision") or "").lower()
            if dec in ("deny", "ask", "allow"):
                decision = dec
            reason = str(hso.get("permissionDecisionReason") or hso.get("reason") or "")

    if target == "copilot":
        out: dict[str, str] = {"permissionDecision": decision}
        if reason:
            out["permissionDecisionReason"] = reason
        return json.dumps(out)
    if target == "cursor":
        out_c: dict[str, str] = {"permission": decision}
        if reason:
            out_c["user_message"] = reason
            out_c["agent_message"] = reason
        return json.dumps(out_c)
    if decision in ("deny", "ask"):
        return json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        })
    return txt or "{}"


def translate_output(target: str, event: str, stdout_text: str) -> str:
    txt = stdout_text.strip()
    if event == "start":
        if not txt:
            return "{}" if target in ("copilot", "cursor") else ""
        return json.dumps({"additionalContext": txt}) if target in ("copilot", "cursor") else txt
    if event == "stop":
        if not txt:
            return "{}"
        try:
            data = json.loads(txt)
        except ValueError:
            return "{}"
        if not isinstance(data, dict):
            return "{}"
        if target == "cursor" and data.get("decision") == "block":
            return json.dumps({"followup_message": str(data.get("reason") or "")})
        return json.dumps(data)
    if event == "post":
        return "{}"
    return _translate_pre_output(target, txt)


def _fast_inprocess_dispatch(script_name: str, event: str, target: str, ev: dict, canonical: dict) -> bool:
    hooks_dir = str(REPO / "hooks")
    if hooks_dir not in sys.path:
        sys.path.insert(0, hooks_dir)
    if script_name == "pretool.py" and event == "pre":
        try:
            import dispatch  # noqa: E402

            _, out = dispatch.evaluate_pretool(ev, target)
        except Exception as e:
            print(f"guard error: {e!r}", file=sys.stderr)
            sys.exit(2)
        if out:
            print(out)
        return True
    if script_name == "memory_commit.py" and event == "post":
        ctool = str(canonical.get("tool_name") or "")
        if ctool not in ("Bash", "PowerShell", "run_command") and "memory_" not in ctool:
            print("{}")
            return True
        try:
            import memory_commit  # noqa: E402

            memory_commit.handle_event(canonical)
        except Exception:
            pass
        print("{}")
        return True
    if script_name == "session_start.py" and event == "start":
        try:
            import session_start  # noqa: E402

            if ev.get("agentId"):
                print("{}" if target in ("copilot", "cursor") else "")
                return True
            cwd = str(canonical.get("cwd") or os.getcwd())
            parts: list[str] = []
            for fn in (
                lambda: session_start.read_handoff(cwd),
                lambda: session_start.memory_context_block(cwd),
                lambda: session_start.agents_context_block(False, target),
                lambda: session_start.skills_context_block(False, target),
                lambda: session_start.optional_tools_block(False),
                lambda: session_start.usage_context_block(target, ev, cwd=cwd),
            ):
                try:
                    val = fn()
                    if val:
                        parts.append(val)
                except Exception:
                    pass
            out = translate_output(target, "start", "\n\n".join(parts))
            if out:
                print(out)
            return True
        except Exception:
            return False
    return False


def _default_extra_args(script_name: str, target: str, extra: list[str]) -> list[str]:
    out = list(extra)
    if script_name == "session_start.py":
        if "--format" not in out:
            out.extend(["--format", "claude"])
        if "--target" not in out:
            out.extend(["--target", target])
    elif script_name == "session_end.py" and "--format" not in out:
        out.extend(["--format", "claude", "--event", "stop"])
    elif script_name == "verify_stop.py" and "--format" not in out:
        out.extend(["--format", "claude"])
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0] if __doc__ else "Hook adapter")
    ap.add_argument("--target", choices=("codex", "copilot", "cursor"), required=True)
    ap.add_argument("--script", required=True, help="Hook script basename under hooks/")
    ap.add_argument("--event", choices=("pre", "post", "start", "stop"), default="pre")
    ap.add_argument("extra", nargs="*", help="Extra args forwarded to the hook script (after --).")
    args = ap.parse_args()

    script_name = Path(args.script).name
    script_path = REPO / "hooks" / script_name
    if not script_path.is_file():
        print("{}")
        return
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
        ev = json.loads(raw) if raw else {}
    except Exception as exc:
        if args.event == "pre":
            print(f"hook_adapter: invalid JSON on PreToolUse stdin: {exc}", file=sys.stderr)
            sys.exit(2)
        ev = {}
    if not isinstance(ev, dict):
        if args.event == "pre":
            print("hook_adapter: PreToolUse stdin must be a JSON object", file=sys.stderr)
            sys.exit(2)
        ev = {}

    canonical = translate_input(ev, args.target, args.event)
    if _fast_inprocess_dispatch(script_name, args.event, args.target, ev, canonical):
        return
    extra = _default_extra_args(script_name, args.target, args.extra)
    res = subprocess.run(
        [sys.executable, "-I", str(script_path), *extra],
        input=json.dumps(canonical).encode("utf-8"),
        capture_output=True,
        timeout=58 if args.event == "stop" else 28,
    )
    if res.returncode != 0:
        if res.stderr:
            sys.stderr.buffer.write(res.stderr)
        sys.exit(res.returncode)
    out = translate_output(args.target, args.event, res.stdout.decode("utf-8", errors="replace"))
    if out:
        print(out)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"hook_adapter error: {e!r}", file=sys.stderr)
        sys.exit(2)
