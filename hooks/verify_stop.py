#!/usr/bin/env python3
"""Change-gated Stop hook: runs repo's fast offline tests when source files changed."""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SOURCE_EXTS = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".rs", ".go", ".sh", ".ps1"}
SENTINEL_WINDOW_S = 60
MAX_BLOCKS_IN_WINDOW = 2


def _sentinel_path() -> Path:
    override = os.environ.get("AGENTIC_VERIFY_SENTINEL_FILE", "").strip()
    if override:
        return Path(override)
    state_root = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state")) / "agentic-context"
    try:
        state_root.mkdir(parents=True, exist_ok=True)
        return state_root / "verify-stop-state.json"
    except OSError:
        return Path(tempfile.gettempdir()) / "agentic-verify-stop-state.json"


def _load_sentinel() -> dict[str, list[float]]:
    sp = _sentinel_path()
    try:
        data = json.loads(sp.read_text(encoding="utf-8")) if sp.is_file() else {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _recent_block_count(key: str) -> int:
    now = time.time()
    hits = [float(t) for t in (_load_sentinel().get(key) or []) if now - float(t) < SENTINEL_WINDOW_S]
    return len(hits)


def _record_block(key: str) -> None:
    now = time.time()
    data = _load_sentinel()
    hits = [float(t) for t in (data.get(key) or []) if now - float(t) < SENTINEL_WINDOW_S]
    hits.append(now)
    data[key] = hits[-5:]
    try:
        sp = _sentinel_path()
        sp.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=sp.parent, prefix=".vs-", delete=False) as tf:
            json.dump(data, tf)
            tmp_name = tf.name
        os.replace(tmp_name, sp)
    except OSError:
        pass


def _is_temp_dir(path_str: str) -> bool:
    if not path_str:
        return True
    try:
        resolved = os.path.normcase(os.path.realpath(path_str))
        temp_root = os.path.normcase(os.path.realpath(tempfile.gettempdir()))
    except OSError:
        return True
    for prefix in (temp_root, "/tmp", "/private/tmp", "/var/folders", "/private/var/folders"):
        norm = prefix.rstrip("/\\")
        if resolved == norm or resolved.startswith(norm + os.sep):
            return True
    return False


def _has_dirty_source_files(root: Path) -> bool:
    r = subprocess.run(
        ["git", "-C", str(root), "-c", "core.quotepath=false", "status", "--porcelain"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=5,
    )
    if r.returncode != 0:
        return False
    for line in r.stdout.splitlines():
        if len(line) < 4:
            continue
        path_part = line[3:].strip()
        if " -> " in path_part:
            path_part = path_part.split(" -> ", 1)[1].strip()
        path_part = path_part.strip('"')
        if Path(path_part).suffix.lower() in SOURCE_EXTS:
            return True
    return False


def _detect_verify_cmd(root: Path) -> tuple[list[str], int] | None:
    env_cmd = os.environ.get("AGENTIC_VERIFY_CMD", "").strip()
    if env_cmd:
        return (shlex.split(env_cmd), 45)

    cfg_file = root / ".agentic-verify.json"
    if cfg_file.is_file():
        try:
            cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
            cmd = cfg.get("command")
            timeout = int(cfg.get("timeout", 45))
            if isinstance(cmd, list) and cmd and all(isinstance(x, str) for x in cmd):
                return (cmd, max(5, min(timeout, 55)))
            if isinstance(cmd, str) and cmd.strip():
                return (shlex.split(cmd), max(5, min(timeout, 55)))
        except Exception:
            pass

    if (root / "pyproject.toml").is_file() and (root / "tests").is_dir():
        uv_bin = shutil.which("uv")
        if uv_bin and (root / "uv.lock").is_file():
            return ([uv_bin, "run", "--offline", "--extra", "dev", "pytest", "-q", "--tb=short"], 45)
        for cand in (root / ".venv" / "bin" / "pytest", root / ".venv" / "Scripts" / "pytest.exe"):
            if cand.is_file():
                return ([str(cand), "-q", "--tb=short"], 45)

    if (root / "hooks" / "test_hooks.py").is_file():
        return ([sys.executable, "-I", "hooks/test_hooks.py"], 30)

    pkg = root / "package.json"
    if pkg.is_file() and (root / "node_modules").is_dir():
        try:
            test_script = str((json.loads(pkg.read_text(encoding="utf-8")).get("scripts") or {}).get("test") or "")
            if test_script and "no test specified" not in test_script.lower():
                npm_bin = shutil.which("npm")
                if npm_bin:
                    return ([npm_bin, "test", "--silent"], 45)
        except Exception:
            pass

    if (root / "Cargo.toml").is_file() and shutil.which("cargo"):
        return (["cargo", "test", "--quiet"], 45)

    if (root / "go.mod").is_file() and shutil.which("go"):
        return (["go", "test", "./..."], 45)

    return None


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

    if (
        os.environ.get("AGENTIC_DISABLE_VERIFY_STOP") == "1"
        or ev.get("continuationActive")
        or ev.get("stop_hook_active")
        or ev.get("fullyIdle") is False
        or ev.get("agentId")
        or (is_agy and ev.get("terminationReason") != "NO_TOOL_CALL")
    ):
        print("{}")
        return

    cwd = str(ev.get("cwd") or (ev.get("workspacePaths") or [""])[0] or ev.get("workspacePath") or "")
    if _is_temp_dir(cwd) and os.environ.get("AGENTIC_VERIFY_ALLOW_TEMP") != "1":
        print("{}")
        return
    if not cwd or not Path(cwd).is_dir():
        print("{}")
        return

    top = subprocess.run(
        ["git", "-C", cwd, "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=5,
    )
    if top.returncode != 0:
        print("{}")
        return
    root = Path(top.stdout.strip())
    key = os.path.normcase(os.path.realpath(str(root)))

    if _recent_block_count(key) >= MAX_BLOCKS_IN_WINDOW:
        print("{}")
        return
    if not _has_dirty_source_files(root):
        print("{}")
        return

    detected = _detect_verify_cmd(root)
    if not detected:
        print("{}")
        return
    cmd, timeout = detected

    try:
        res = subprocess.run(
            cmd,
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        _record_block(key)
        decision = "continue" if is_agy else "block"
        print(json.dumps({
            "decision": decision,
            "reason": f"Verify-before-done timed out after {timeout}s (`{' '.join(cmd)}`).",
        }))
        return
    except OSError:
        print("{}")
        return

    if res.returncode == 0:
        print("{}")
        return

    _record_block(key)
    combined = "\n".join(ln for ln in (f"{res.stdout}\n{res.stderr}").splitlines() if ln.strip())
    tail = "\n".join(combined.splitlines()[-25:])
    decision = "continue" if is_agy else "block"
    print(json.dumps({
        "decision": decision,
        "reason": f"Verify-before-done failed (`{' '.join(cmd)}` exit {res.returncode}):\n{tail}",
    }))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("{}")
    sys.exit(0)
