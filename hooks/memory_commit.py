"""PostToolUse hook (async) for AppForge memory_write/update/forget: commits the memory store folder.

Commits only paths under APPFORGE_MEMORY_DIR, never pushes, and does nothing during a merge or rebase. The guard
hook has already scanned the memory text for secrets. Always exits 0 and prints nothing, so it costs no tokens.
"""
import json
import os
import subprocess
import sys

is_agy = False
try:
    default_store = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "memory-engine", "store")
    store = os.environ.get("APPFORGE_MEMORY_DIR") or default_store
    event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    is_agy = "toolCall" in event
    if is_agy:
        tc = event.get("toolCall") or {}
        tool_name, ti = tc.get("name", ""), tc.get("args") or {}
        failed = bool(event.get("error"))
    else:
        tool_name, ti, failed = event.get("tool_name", ""), event.get("tool_input") or {}, False
    if not failed and store and os.path.isdir(store):
        def git(*a):
            return subprocess.run(["git", "-C", store, *a], capture_output=True, text=True, encoding="utf-8")

        git_dir = git("rev-parse", "--absolute-git-dir").stdout.strip()
        busy = any(os.path.exists(os.path.join(git_dir, n)) for n in ("MERGE_HEAD", "rebase-merge", "rebase-apply"))
        if git_dir and not busy:
            git("add", "-A", "--", ".")
            if git("diff", "--cached", "--quiet", "--", ".").returncode == 1:
                what = tool_name.rsplit("memory_", 1)[-1]
                label = (ti.get("title") or ti.get("id") or "").strip()[:72]
                git("commit", "-q", "-m", f"Memory: {what} {label}".strip(), "--", ".")
except Exception:
    pass
finally:
    if is_agy:
        print("{}")
