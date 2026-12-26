"""PostToolUse hook (async) for AppForge MCP memory tools and `agent-memory` CLI writes: commits the store folder.

Commits only paths under APPFORGE_MEMORY_DIR, never pushes, and does nothing during a merge or rebase.
Unrelated Bash / run_command calls return immediately with zero git subprocesses. Always exits 0.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys

CLI_MUTATE = re.compile(r"\bagent-memory\b.*\b(write|update|forget|feedback|consolidate|sync)\b")


def extract_cli_action(cmd: str) -> tuple[str | None, str]:
    m = CLI_MUTATE.search(cmd or "")
    if not m:
        return None, ""
    what = m.group(1)
    label = ""
    try:
        tokens = shlex.split(cmd, posix=True)
    except ValueError:
        tokens = (cmd or "").split()
    for i, tok in enumerate(tokens):
        if tok == "--title" and i + 1 < len(tokens):
            label = tokens[i + 1]
            break
        if tok.startswith("--title="):
            label = tok.split("=", 1)[1]
            break
    return what, label[:72]


def handle_event(event: dict) -> bool:
    """Commits the memory store when event represents a successful memory write. Returns is_agy."""
    is_agy = "toolCall" in event
    try:
        default_store = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "memory-engine", "store")
        store = (
            os.environ.get("APPFORGE_MEMORY_DIR")
            or (os.path.join(os.path.expanduser(os.environ["BACKUP321_COMMON_DIR"]), "agentic-memory")
                if os.environ.get("BACKUP321_COMMON_DIR") else None)
            or default_store
        )
        if is_agy:
            tc = event.get("toolCall") or {}
            tool_name, ti = str(tc.get("name") or ""), tc.get("args") or {}
            failed = bool(event.get("error"))
        else:
            tool_name, ti, failed = str(event.get("tool_name") or ""), event.get("tool_input") or {}, False

        what, label = None, ""
        if "memory_" in tool_name:
            what = tool_name.rsplit("memory_", 1)[-1]
            label = (ti.get("title") or ti.get("id") or "").strip()[:72]
        elif tool_name in ("Bash", "run_command", "PowerShell"):
            cmd = ti.get("CommandLine") or ti.get("command") or ""
            what, label = extract_cli_action(cmd)

        if what and not failed and store and os.path.isdir(store):
            def git(*a: str) -> subprocess.CompletedProcess:
                return subprocess.run(["git", "-C", store, *a], capture_output=True, text=True, encoding="utf-8")

            git_dir = git("rev-parse", "--absolute-git-dir").stdout.strip()
            busy = any(os.path.exists(os.path.join(git_dir, n)) for n in ("MERGE_HEAD", "rebase-merge", "rebase-apply"))
            if git_dir and not busy:
                git("add", "-A", "--", ".")
                if git("diff", "--cached", "--quiet", "--", ".").returncode == 1:
                    git("commit", "-q", "-m", f"Memory: {what} {label}".strip(), "--", ".")
    except Exception:
        pass
    return is_agy


if __name__ == "__main__":
    _is_agy = False
    try:
        ev = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        _is_agy = handle_event(ev if isinstance(ev, dict) else {})
    except Exception:
        pass
    finally:
        if _is_agy:
            print("{}")
