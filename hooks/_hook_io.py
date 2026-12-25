"""Shared pure-stdlib I/O helpers for standalone hook scripts."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def read_stdin_json() -> dict:
    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    return data if isinstance(data, dict) else {}


def is_temp_dir(path_str: str, empty_is_temp: bool = True) -> bool:
    if not path_str:
        return empty_is_temp
    try:
        resolved = os.path.normcase(os.path.realpath(path_str))
        temp_root = os.path.normcase(os.path.realpath(tempfile.gettempdir()))
    except OSError:
        return empty_is_temp
    for prefix in (temp_root, "/tmp", "/private/tmp", "/var/folders", "/private/var/folders"):
        norm = prefix.rstrip("/\\")
        if resolved == norm or resolved.startswith(norm + os.sep):
            return True
    return False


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


def atomic_write_json(path: Path, data: object, prefix: str = ".state-") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=prefix, delete=False) as tf:
        json.dump(data, tf)
        tmp_name = tf.name
    os.replace(tmp_name, path)
