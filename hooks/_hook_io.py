"""Shared pure-stdlib I/O helpers for standalone hook scripts."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

_REPO = str(Path(__file__).resolve().parent.parent)
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

from agentic.common import atomic_write_json, is_temp_dir  # noqa: E402, F401


def read_stdin_json() -> dict:
    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    return data if isinstance(data, dict) else {}


def git_run(repo: Path, *args: str, timeout: int = 5, text: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=text,
        encoding="utf-8" if text else None,
        errors="replace" if text else None,
        timeout=timeout,
    )


def state_path(filename: str, env_override: str = "", temp_fallback_name: str = "") -> Path:
    if env_override:
        override = os.environ.get(env_override, "").strip()
        if override:
            return Path(override)
    state_root = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state")) / "agentic-context"
    try:
        state_root.mkdir(parents=True, exist_ok=True)
        return state_root / filename
    except OSError:
        return Path(tempfile.gettempdir()) / (temp_fallback_name or filename)
