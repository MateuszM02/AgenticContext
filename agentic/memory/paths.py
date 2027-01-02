"""Memory store path resolution, backup321 detection, project validation, and DB invalidation."""
from __future__ import annotations

import datetime
import hashlib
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


def ensure_project(store: Path, key: str, info: dict | None = None) -> None:
    """Ensures PROJECT.json exists (merging known metadata) for a valid project key."""
    pfile = validate_project_key(store, key) / "PROJECT.json"
    if not pfile.is_file():
        meta = {
            "key": key,
            "name": (info or {}).get("name") or key,
            "dir": (info or {}).get("dir"),
            "remote": (info or {}).get("remote"),
        }
        write_lf(pfile, json.dumps(meta, indent=2) + "\n")
    elif info:
        try:
            cur = json.loads(pfile.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(cur, dict):
            return
        changed = False
        for k in ("name", "dir", "remote"):
            if not cur.get(k) and info.get(k):
                cur[k] = info[k]
                changed = True
        if changed:
            write_lf(pfile, json.dumps(cur, indent=2) + "\n")


def normalise_remote(url: str) -> str:
    """Normalizes SSH/HTTPS git remote URLs into lowercase `host/owner/repo`."""
    s = (url or "").strip()
    s = re.sub(r"^git@([^:]+):", r"\1/", s)
    s = re.sub(r"^[a-z+]+://", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^[^@/]+@", "", s)
    s = re.sub(r"\.git$", "", s)
    s = re.sub(r"/+$", "", s)
    return s.lower()


def _slug(s: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:40]
    return out or "project"


def _hash8(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:8]


def _find_git_root(start: Path) -> Path | None:
    cur = start.resolve()
    while True:
        if (cur / ".git").exists():
            return cur
        if cur.parent == cur:
            return None
        cur = cur.parent


def _read_git_origin(repo_dir: Path) -> str | None:
    try:
        git_path = repo_dir / ".git"
        git_dir = git_path
        if git_path.is_file():
            raw_git = git_path.read_text(encoding="utf-8", errors="replace")
            m_dir = re.search(r"gitdir:\s*(.+)", raw_git)
            if not m_dir:
                return None
            resolved = (repo_dir / m_dir.group(1).strip()).resolve()
            common_file = resolved / "commondir"
            if (resolved / "config").is_file():
                git_dir = resolved
            elif common_file.is_file():
                git_dir = (resolved / common_file.read_text(encoding="utf-8").strip()).resolve()
            else:
                git_dir = resolved.parent.parent
        cfg = (git_dir / "config").read_text(encoding="utf-8", errors="replace")
        m_url = re.search(r'\[remote "origin"\][^[]*?url\s*=\s*(\S+)', cfg)
        return normalise_remote(m_url.group(1)) if m_url else None
    except OSError:
        return None


def project_from_dir(directory: Path) -> dict:
    """Computes a stable project ref dict from a folder, keyed by normalized git remote when present."""
    git_root = _find_git_root(directory)
    base = git_root if git_root is not None else directory.resolve()
    remote = _read_git_origin(git_root) if git_root is not None else None
    name = remote.split("/")[-1] if remote else base.name
    identity = remote if remote else str(base).lower().replace("\\", "/")
    return {"key": f"{_slug(name)}-{_hash8(identity)}", "name": name, "dir": str(base), "remote": remote}


def resolve_project(explicit: str | None = None, cwd: Path | None = None) -> dict:
    """Resolves project identity from explicit path/remote/name or current working directory."""
    if explicit and explicit.strip():
        raw = explicit.strip()
        cand = Path(raw).expanduser()
        if cand.exists():
            return project_from_dir(cand)
        if re.search(r"github\.com[/:]", raw, re.IGNORECASE):
            remote = normalise_remote(raw)
            name = remote.split("/")[-1]
            return {"key": f"{_slug(name)}-{_hash8(remote)}", "name": name, "dir": None, "remote": remote}
        return {"key": f"{_slug(raw)}-{_hash8(raw.lower())}", "name": raw, "dir": None, "remote": None}
    return project_from_dir(cwd or Path.cwd())


def invalidate_db(root: Path) -> None:
    """Deletes stale hippo.db* SQLite caches after Markdown edits."""
    for p in root.glob("hippo.db*"):
        if p.is_file():
            try:
                p.unlink()
            except OSError as exc:
                print(f"[memory] warning: could not unlink stale {p}: {exc}", file=sys.stderr)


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
