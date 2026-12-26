#!/usr/bin/env python3
"""Claude Code WorktreeCreate hook: hydrates or hints .venv from the main git worktree (fail-open)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def _common_repo_root(cwd: Path) -> Path | None:
    try:
        r = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r.returncode != 0 or not r.stdout.strip():
            return None
        gd = Path(r.stdout.strip())
        if not gd.is_absolute():
            gd = (cwd / gd).resolve()
        else:
            gd = gd.resolve()
        return gd.parent if gd.name == ".git" else None
    except Exception:
        return None


def main() -> None:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
        ev = json.loads(raw) if raw else {}
    except Exception:
        ev = {}
    if not isinstance(ev, dict):
        ev = {}

    cwd_str = str(ev.get("cwd") or ev.get("worktree_path") or os.getcwd())
    cwd = Path(cwd_str)
    if not cwd.is_dir() or (cwd / ".venv").exists():
        return

    parent_repo = _common_repo_root(cwd)
    if not parent_repo or parent_repo == cwd.resolve():
        return
    src_venv = parent_repo / ".venv"
    if not src_venv.is_dir():
        return

    if os.environ.get("AGENTIC_WORKTREE_LINK_VENV") == "1":
        try:
            (cwd / ".venv").symlink_to(src_venv)
            print(f"worktree_setup: linked .venv -> {src_venv}")
            return
        except OSError:
            pass
    print(f"worktree_setup: parent repo has `.venv` at `{src_venv}`; set AGENTIC_WORKTREE_LINK_VENV=1 or symlink it.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
