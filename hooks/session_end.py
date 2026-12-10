#!/usr/bin/env python3
"""SessionEnd (Claude Code) and Stop (Antigravity) backstop: reconciles conflicts, refreshes INDEX.md, and commits."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.memory.paths import resolve_store  # noqa: E402
from agentic.memory.sync import sync_store  # noqa: E402


def git_run(store: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(store), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=5,
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", choices=("auto", "claude", "agy"), default="auto")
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

    try:
        store = resolve_store(None)
        if store.is_dir():
            sync_store(store)
            git_dir = git_run(store, "rev-parse", "--absolute-git-dir").stdout.strip()
            busy = git_dir and any(
                os.path.exists(os.path.join(git_dir, n)) for n in ("MERGE_HEAD", "rebase-merge", "rebase-apply")
            )
            if git_dir and not busy:
                st = git_run(store, "status", "--porcelain", "--", ".").stdout
                dirty = [ln for ln in st.splitlines() if ln.strip()]
                non_index = [ln for ln in dirty if not ln.endswith(" INDEX.md") and not ln.endswith("/INDEX.md")]
                if non_index:
                    git_run(store, "add", "-A", "--", ".")
                    if git_run(store, "diff", "--cached", "--quiet", "--", ".").returncode == 1:
                        git_run(store, "commit", "-q", "-m", "Memory: session sync", "--", ".")
    except Exception:
        pass
    finally:
        if is_agy:
            print("{}")


if __name__ == "__main__":
    main()
    sys.exit(0)
