"""PostToolUse hook (async) for AppForge memory_write/update/forget: commits the memory store folder.

Commits only paths under APPFORGE_MEMORY_DIR, never pushes, and does nothing during a merge or rebase. The guard
hook has already scanned the memory text for secrets. Always exits 0 and prints nothing, so it costs no tokens.
"""
import json
import os
import subprocess
import sys

try:
    store = os.environ.get("APPFORGE_MEMORY_DIR")
    event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    if store and os.path.isdir(store):
        def git(*a):
            return subprocess.run(["git", "-C", store, *a], capture_output=True, text=True, encoding="utf-8")

        git_dir = git("rev-parse", "--absolute-git-dir").stdout.strip()
        busy = any(os.path.exists(os.path.join(git_dir, n)) for n in ("MERGE_HEAD", "rebase-merge", "rebase-apply"))
        if git_dir and not busy:
            git("add", "-A", "--", ".")
            if git("diff", "--cached", "--quiet", "--", ".").returncode == 1:
                ti = event.get("tool_input") or {}
                what = event.get("tool_name", "").rsplit("memory_", 1)[-1]
                label = (ti.get("title") or ti.get("id") or "").strip()[:72]
                git("commit", "-q", "-m", f"Memory: {what} {label}".strip(), "--", ".")
except Exception:
    pass
