#!/usr/bin/env python3
"""Antigravity PostInvocation hook: zero-token inline notice when workspace drift is detected."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))
from _hook_io import atomic_write_json, is_temp_dir as _is_temp_dir, state_path  # noqa: E402

_SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", "dist", "build", ".pytest_cache"}


def _state_file() -> Path:
    return state_path("drift-notify.json", "AGENTIC_DRIFT_STATE_FILE", "agentic-drift-notify.json")


def _load_state() -> dict:
    sf = _state_file()
    try:
        data = json.loads(sf.read_text(encoding="utf-8")) if sf.is_file() else {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _within_ttl(conv_id: str, root: Path) -> bool:
    if os.environ.get("AGENTIC_DRIFT_ALLOW_TEMP") == "1":
        return False
    raw_ttl = os.environ.get("AGENTIC_DRIFT_TTL_S", "300").strip()
    try:
        ttl = int(raw_ttl)
    except ValueError:
        ttl = 300
    if ttl <= 0:
        return False
    key = f"{conv_id}|{os.path.normcase(os.path.realpath(str(root)))}"
    now = time.time()
    data = _load_state()
    checked = data.get("checked") if isinstance(data.get("checked"), dict) else {}
    last = checked.get(key)
    try:
        if last is not None and (now - float(last)) < ttl:
            return True
    except (TypeError, ValueError):
        pass
    checked[key] = now
    if len(checked) > 100:
        items = sorted(checked.items(), key=lambda kv: float(kv[1]) if isinstance(kv[1], (int, float)) else 0.0)
        checked = dict(items[-100:])
    data["checked"] = checked
    try:
        atomic_write_json(_state_file(), data, prefix=".dn-")
    except Exception:
        pass
    return False


def _already_sent(digest: str) -> bool:
    sf = _state_file()
    try:
        data = _load_state()
        seen = data.get("keys")
        if not isinstance(seen, list):
            seen = []
        if digest in seen:
            return True
        data["keys"] = [*seen[-199:], digest]
        atomic_write_json(sf, data, prefix=".dn-")
        return False
    except Exception:
        return False


def _git_head(repo: Path) -> str:
    try:
        r = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _find_conflicts(root: Path, max_depth: int = 3) -> list[str]:
    hits: list[str] = []
    root_depth = len(root.parts)
    for cur, dirs, files in os.walk(root):
        cur_p = Path(cur)
        depth = len(cur_p.parts) - root_depth
        dirs[:] = [d for d in sorted(dirs) if d not in _SKIP_DIRS] if depth < max_depth else []
        for f in sorted(files):
            if ".conflict" in f:
                hits.append((cur_p / f).relative_to(root).as_posix())
                if len(hits) >= 10:
                    return hits
    return hits


def _max_mtime(directory: Path) -> float:
    latest = 0.0
    if not directory.is_dir():
        return latest
    for cur, dirs, files in os.walk(directory):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        for f in files:
            try:
                mt = (Path(cur) / f).stat().st_mtime
                if mt > latest:
                    latest = mt
            except OSError:
                pass
    return latest


def _check_lockfile_drift(root: Path) -> list[str]:
    notes: list[str] = []
    pairs = (("pyproject.toml", "uv.lock"), ("package.json", "package-lock.json"))
    dirty_manifests: set[str] | None = None
    for manifest, lock in pairs:
        mp, lp = root / manifest, root / lock
        if not (mp.is_file() and lp.is_file()):
            continue
        try:
            if mp.stat().st_mtime - lp.stat().st_mtime <= 60:
                continue
        except OSError:
            continue
        if dirty_manifests is None:
            try:
                r = subprocess.run(
                    ["git", "-C", str(root), "status", "--porcelain", "--", "pyproject.toml", "package.json"],
                    capture_output=True,
                    text=True,
                    timeout=2,
                )
                dirty_manifests = {ln[3:].strip() for ln in r.stdout.splitlines() if len(ln) >= 4}
            except Exception:
                dirty_manifests = set()
        if manifest in dirty_manifests:
            notes.append(f"`{manifest}` is newer than `{lock}` — consider refreshing the lockfile.")
    return notes


def collect_findings(root: Path) -> list[str]:
    notes: list[str] = []

    conflicts = _find_conflicts(root)
    if conflicts:
        shown = ", ".join(f"`{c}`" for c in conflicts[:3])
        extra = f" (+{len(conflicts) - 3} more)" if len(conflicts) > 3 else ""
        notes.append(f"{len(conflicts)} sync conflict file(s) found: {shown}{extra}.")

    for container in ("dependencies", "vendor"):
        cdir = root / container
        if not cdir.is_dir():
            continue
        for child in sorted(cdir.iterdir()):
            if not (child.is_dir() and (child / ".git").exists()):
                continue
            sibling = root.parent / child.name
            if not (sibling.is_dir() and (sibling / ".git").exists()):
                continue
            h1, h2 = _git_head(child), _git_head(sibling)
            if h1 and h2 and h1 != h2:
                notes.append(
                    f"Nested clone `{container}/{child.name}` (`{h1}`) differs from sibling `../{child.name}` (`{h2}`)."
                )

    home = Path(os.environ.get("HOME") or os.environ.get("USERPROFILE") or str(Path.home()))
    manifest_file = home / ".local" / "state" / "agentic-context" / "install-manifest.json"
    if (root / ".rulesync").is_dir() and manifest_file.is_file():
        try:
            manifest_mt = manifest_file.stat().st_mtime
            src_mt = max(_max_mtime(root / ".rulesync"), _max_mtime(root / "hooks"))
            if src_mt - manifest_mt > 5:
                notes.append("`.rulesync/` or `hooks/` changed since last `install.py` run.")
        except OSError:
            pass

    notes.extend(_check_lockfile_drift(root))
    return notes


def main() -> None:
    if os.environ.get("AGENTIC_DISABLE_DRIFT_NOTIFY") == "1":
        print("{}")
        return
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
        ev = json.loads(raw) if raw else {}
    except Exception:
        ev = {}
    if not isinstance(ev, dict):
        ev = {}

    cwd = str(ev.get("cwd") or (ev.get("workspacePaths") or [""])[0] or ev.get("workspacePath") or "")
    if _is_temp_dir(cwd) and os.environ.get("AGENTIC_DRIFT_ALLOW_TEMP") != "1":
        print("{}")
        return
    root = Path(cwd)
    if not root.is_dir():
        print("{}")
        return

    conv_id = str(ev.get("conversationId") or "")
    if _within_ttl(conv_id, root):
        print("{}")
        return

    findings = collect_findings(root)
    if not findings:
        print("{}")
        return

    body = "\n".join(f"- {f}" for f in findings)
    digest = hashlib.sha256(f"{conv_id}|{os.path.normcase(os.path.realpath(str(root)))}|{body}".encode("utf-8")).hexdigest()[:20]
    if _already_sent(digest):
        print("{}")
        return

    md = "**Workspace drift detected**\n" + body
    print(json.dumps({
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": "",
                    "metadata": {"user_markdown": md},
                }
            }
        ]
    }))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("{}")
    sys.exit(0)
