#!/usr/bin/env python3
"""SessionEnd (Claude Code) and Stop (Claude Code + Antigravity) hook.

- Always reconciles cloud-sync conflicts, refreshes INDEX.md, and commits dirty store files.
- On normal turn-completion Stop events where meaningful non-trivial work occurred and memory
  was not already updated this turn, asks the agent once (`continuationActive` / `stop_hook_active`
  + per-turn watermark guard) to save any meaningful reusable learning before finishing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.memory.paths import resolve_store  # noqa: E402
from agentic.memory.sync import sync_store  # noqa: E402

REFLECT_REASON = (
    "End-of-turn memory check: if anything meaningful and reusable was learned this turn "
    "(bug root cause, project decision, tool/API pitfall, or user preference), save one concise entry "
    "with `agent-memory write` (or `memory_write`; general rules belong in "
    "`AgenticContext/.rulesync/rules/global.md`). If nothing meaningful was learned, finish directly "
    "without writing noise."
)

_MEMORY_WRITE_CLI_RE = re.compile(r"\bagent-memory\b.*\b(write|update|forget|feedback)\b")
def _watermark_file() -> Path:
    override = os.environ.get("AGENTIC_STOP_WATERMARK_FILE", "").strip()
    if override:
        return Path(override)
    state_root = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state")) / "agentic-context"
    try:
        state_root.mkdir(parents=True, exist_ok=True)
        return state_root / "stop-watermarks.json"
    except OSError:
        return Path(tempfile.gettempdir()) / "agentic-memory-stop-watermarks.json"


def _already_marked(turn_key: str) -> bool:
    wm = _watermark_file()
    try:
        data = json.loads(wm.read_text(encoding="utf-8")) if wm.is_file() else {}
        seen = data.get("keys") if isinstance(data, dict) else []
        if not isinstance(seen, list):
            seen = []
        if turn_key in seen:
            return True
        seen = [*seen[-199:], turn_key]
        wm.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=wm.parent, prefix=".wm-", delete=False) as tf:
            json.dump({"keys": seen}, tf)
            tmp_name = tf.name
        os.replace(tmp_name, wm)
        return False
    except Exception:
        return False
_SUBSTANTIVE_TOOLS = {
    "run_command",
    "Bash",
    "PowerShell",
    "edit_file",
    "write_file",
    "write_to_file",
    "replace_file_content",
    "multi_replace_file_content",
    "Edit",
    "Write",
    "MultiEdit",
    "NotebookEdit",
    "search_web",
    "call_mcp_tool",
}


def git_run(store: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(store), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=5,
    )


def sync_and_commit_store() -> None:
    store = resolve_store(None)
    if not store.is_dir():
        return
    sync_store(store)
    git_dir = git_run(store, "rev-parse", "--absolute-git-dir").stdout.strip()
    busy = git_dir and any(
        os.path.exists(os.path.join(git_dir, n)) for n in ("MERGE_HEAD", "rebase-merge", "rebase-apply")
    )
    if not git_dir or busy:
        return
    st = git_run(store, "status", "--porcelain", "--", ".").stdout
    dirty = [ln for ln in st.splitlines() if ln.strip()]
    non_index = [ln for ln in dirty if not ln.endswith(" INDEX.md") and not ln.endswith("/INDEX.md")]
    if non_index:
        git_run(store, "add", "-A", "--", ".")
        if git_run(store, "diff", "--cached", "--quiet", "--", ".").returncode == 1:
            git_run(store, "commit", "-q", "-m", "Memory: session sync", "--", ".")


def _is_temp_dir(path_str: str) -> bool:
    if not path_str:
        return False
    try:
        resolved = os.path.normcase(os.path.realpath(path_str))
        temp_root = os.path.normcase(os.path.realpath(tempfile.gettempdir()))
    except OSError:
        return False
    prefixes = [temp_root, "/tmp", "/private/tmp", "/var/folders", "/private/var/folders"]
    for prefix in prefixes:
        norm = prefix.rstrip("/\\")
        if resolved == norm or resolved.startswith(norm + os.sep):
            return True
    return False


def _read_tail_lines(path: Path, chunk_bytes: int = 131072, max_total_bytes: int = 1048576) -> list[dict]:
    """Reads transcript tail backwards in chunks until a human turn boundary or cap is reached."""
    try:
        size = path.stat().st_size
        pos = size
        raw_chunks: list[bytes] = []
        read_total = 0
        with path.open("rb") as f:
            while pos > 0 and read_total < max_total_bytes:
                to_read = min(chunk_bytes, pos, max_total_bytes - read_total)
                pos -= to_read
                f.seek(pos)
                chunk = f.read(to_read)
                raw_chunks.append(chunk)
                read_total += len(chunk)
                # Fast boundary check before reading older chunks
                if b'"USER_INPUT"' in chunk or b'"type": "user"' in chunk or b'"type":"user"' in chunk:
                    break
        raw_bytes = b"".join(reversed(raw_chunks))
        if pos > 0:
            nl = raw_bytes.find(b"\n")
            if nl != -1:
                raw_bytes = raw_bytes[nl + 1 :]
        raw = raw_bytes.decode("utf-8", errors="replace")
    except OSError:
        return []
    out: list[dict] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _is_claude_human_user(entry: dict) -> bool:
    if entry.get("type") != "user":
        return False
    msg = entry.get("message")
    if isinstance(msg, dict):
        content = msg.get("content")
        if isinstance(content, str) and content.strip():
            return True
        if isinstance(content, list):
            return any(isinstance(b, dict) and b.get("type") != "tool_result" for b in content)
        return False
    return bool(entry.get("content"))


def _extract_user_text(entry: dict) -> str:
    content = entry.get("content")
    if isinstance(content, str) and content.strip():
        return content.strip()
    msg = entry.get("message")
    if isinstance(msg, dict):
        mc = msg.get("content")
        if isinstance(mc, str):
            return mc.strip()
        if isinstance(mc, list):
            return " ".join(str(b.get("text") or "") for b in mc if isinstance(b, dict)).strip()
    return ""


def _inspect_turn_transcript(transcript_path: str, is_agy: bool) -> dict[str, object] | None:
    p = Path(transcript_path)
    if not transcript_path or not p.is_file():
        return None
    entries = _read_tail_lines(p)
    if not entries:
        return None

    last_user_idx = -1
    last_user_step: object = None
    last_user_text = ""
    for i, entry in enumerate(entries):
        is_user = (entry.get("type") == "USER_INPUT") if is_agy else _is_claude_human_user(entry)
        if is_user:
            last_user_idx = i
            last_user_step = entry.get("step_index", i)
            last_user_text = _extract_user_text(entry) or last_user_text

    turn_entries = entries[last_user_idx + 1 :] if last_user_idx >= 0 else entries
    wrote_memory = False
    tool_count = 0

    for entry in turn_entries:
        calls: list[tuple[str, dict]] = []
        if is_agy and entry.get("type") == "PLANNER_RESPONSE":
            for tc in entry.get("tool_calls") or []:
                if isinstance(tc, dict):
                    calls.append((str(tc.get("name") or ""), tc.get("args") if isinstance(tc.get("args"), dict) else {}))
        elif not is_agy and entry.get("type") == "assistant":
            msg = entry.get("message") or {}
            content = msg.get("content") if isinstance(msg, dict) else []
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        calls.append(
                            (str(block.get("name") or ""), block.get("input") if isinstance(block.get("input"), dict) else {})
                        )

        for name, args in calls:
            tool_count += 1 if name in _SUBSTANTIVE_TOOLS else 0
            args_path = str(args.get("Path") or args.get("TargetFile") or args.get("file_path") or "")
            cmd_str = str(args.get("CommandLine") or args.get("command") or "")
            if (
                "memory_write" in name
                or "memory_update" in name
                or "memory_forget" in name
                or "memory_feedback" in name
                or (name in ("run_command", "Bash", "PowerShell") and _MEMORY_WRITE_CLI_RE.search(cmd_str))
                or (".rulesync/rules/global.md" in args_path.replace("\\", "/"))
            ):
                wrote_memory = True

    return {
        "turn_marker": str(last_user_step if last_user_step is not None else "head"),
        "user_text": last_user_text,
        "tool_count": tool_count,
        "wrote_memory": wrote_memory,
    }


def should_prompt_memory_reflection(ev: dict, is_agy: bool) -> bool:
    if os.environ.get("AGENTIC_DISABLE_MEMORY_STOP") == "1":
        return False
    if ev.get("continuationActive") or ev.get("stop_hook_active"):
        return False
    if ev.get("fullyIdle") is False:
        return False
    if ev.get("agentId"):
        return False
    if is_agy and ev.get("terminationReason") != "NO_TOOL_CALL":
        return False

    cwd = str(ev.get("cwd") or (ev.get("workspacePaths") or [""])[0] or ev.get("workspacePath") or "")
    if _is_temp_dir(cwd):
        return False

    last_user = str(ev.get("lastUserInput") or "").strip()
    if last_user.startswith("SYSTEM INSTRUCTIONS:"):
        return False

    transcript = str(ev.get("transcriptPath") or ev.get("transcript_path") or "")
    info = _inspect_turn_transcript(transcript, is_agy=is_agy)
    if info is None or info["wrote_memory"]:
        return False

    user_text = last_user or str(info["user_text"] or "")
    if int(info["tool_count"]) == 0 and len(user_text) < 80:
        return False

    conv_id = str(ev.get("conversationId") or ev.get("session_id") or transcript)
    raw_key = f"{conv_id}|{info['turn_marker']}|{hashlib.sha256(user_text[:200].encode('utf-8')).hexdigest()[:12]}"
    turn_key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:20]
    return not _already_marked(turn_key)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", choices=("auto", "claude", "agy"), default="auto")
    ap.add_argument("--event", choices=("auto", "stop", "session_end"), default="auto")
    args = ap.parse_args()

    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
        ev = json.loads(raw) if raw else {}
    except Exception:
        ev = {}
    if not isinstance(ev, dict):
        ev = {}

    is_agy = args.format == "agy" or (
        args.format == "auto" and any(k in ev for k in ("conversationId", "terminationReason", "agentId"))
    )
    event_kind = args.event
    if event_kind == "auto":
        if is_agy or ev.get("hook_event_name") == "Stop" or ev.get("hookEventName") == "Stop" or "stop_hook_active" in ev:
            event_kind = "stop"
        else:
            event_kind = "session_end"

    try:
        sync_and_commit_store()
    except Exception:
        pass

    try:
        if event_kind == "stop" and should_prompt_memory_reflection(ev, is_agy=is_agy):
            decision = "continue" if is_agy else "block"
            print(json.dumps({"decision": decision, "reason": REFLECT_REASON}))
            return
    except Exception:
        pass

    if is_agy:
        print("{}")


if __name__ == "__main__":
    main()
    sys.exit(0)
