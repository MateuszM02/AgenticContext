"""Memory store path resolution, backup321 detection, project validation, and DB invalidation."""
from __future__ import annotations

import datetime
import json
import os
import re
import sys
from pathlib import Path

from agentic import REPO
from agentic.common import write_lf


def now_iso() -> str:
    """Returns current UTC timestamp in millisecond ISO-8601 Z format."""
    t = datetime.datetime.now(datetime.timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def backup321_config_dir(home_path: Path, env: dict, plat: str) -> Path:
    """Returns platform config directory for backup321."""
    if env.get("BACKUP321_HOME"):
        return Path(env["BACKUP321_HOME"]).expanduser()
    if plat == "darwin":
        return home_path / "Library" / "Application Support" / "backup321"
    if plat.startswith("win"):
        local_app = env.get("LOCALAPPDATA") or str(home_path / "AppData" / "Local")
        return Path(local_app) / "backup321"
    return home_path / ".config" / "backup321"


def resolve_default_memory_dir(
    home: Path | None = None,
    env: dict | None = None,
    platform_name: str | None = None,
) -> Path:
    """Resolves the shared memory folder: env override > backup321 common/agentic-memory > repo store."""
    env = os.environ if env is None else env
    home_path = (home or Path.home()).resolve()
    plat = platform_name or sys.platform

    if env.get("APPFORGE_MEMORY_DIR"):
        return Path(env["APPFORGE_MEMORY_DIR"]).expanduser().resolve()
    if env.get("BACKUP321_COMMON_DIR"):
        return (Path(env["BACKUP321_COMMON_DIR"]).expanduser() / "agentic-memory").resolve()

    cfg_file = backup321_config_dir(home_path, env, plat) / "config.json"
    local_root = home_path / "backup321"
    if cfg_file.is_file():
        try:
            raw_root = json.loads(cfg_file.read_text(encoding="utf-8")).get("localRoot")
            if isinstance(raw_root, str) and raw_root.strip():
                s = raw_root.strip()
                if s == "~":
                    local_root = home_path
                elif s.startswith(("~/", "~\\")):
                    local_root = home_path / s[2:]
                else:
                    local_root = Path(s)
        except Exception:
            pass

    common_dir = local_root / "common"
    if common_dir.is_dir():
        return (common_dir / "agentic-memory").resolve()
    return (REPO / "memory-engine" / "store").resolve()


def resolve_store(arg: str | None) -> Path:
    """Resolves explicit CLI store path or falls back to resolve_default_memory_dir."""
    return Path(arg).expanduser().resolve() if arg else resolve_default_memory_dir()


def project_name(store: Path, key: str) -> str:
    """Reads friendly project display name from PROJECT.json, falling back to key."""
    pfile = store / "projects" / key / "PROJECT.json"
    if pfile.is_file():
        try:
            return json.loads(pfile.read_text(encoding="utf-8")).get("name") or key
        except ValueError:
            pass
    return key


def validate_project_key(store: Path, key: str) -> Path:
    """Validates a safe single-segment project directory key and returns its root path."""
    if not key or key in (".", "..") or not re.fullmatch(r"[A-Za-z0-9._-]+", key):
        sys.exit(f"invalid project key: {key!r}")
    projects_dir = (store / "projects").resolve()
    root = (projects_dir / key).resolve()
    if root.parent != projects_dir:
        sys.exit(f"invalid project key: {key!r}")
    return root


def ensure_project(store: Path, key: str) -> None:
    """Ensures PROJECT.json exists for a valid project key."""
    pfile = validate_project_key(store, key) / "PROJECT.json"
    if not pfile.is_file():
        write_lf(pfile, json.dumps({"key": key, "name": key, "dir": None, "remote": None}, indent=2) + "\n")


def invalidate_db(root: Path) -> None:
    """Deletes stale hippo.db* SQLite caches after Markdown edits."""
    for p in root.glob("hippo.db*"):
        if p.is_file():
            p.unlink()


def iter_roots(store: Path):
    """Yields (scope, project_key, root_path) tuples for global and all project roots."""
    g = store / "global"
    if g.is_dir():
        yield "global", None, g
    proj_dir = store / "projects"
    if proj_dir.is_dir():
        for p in sorted(proj_dir.iterdir()):
            if p.is_dir():
                yield "project", p.name, p
