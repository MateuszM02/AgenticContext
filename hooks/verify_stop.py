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
import time
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))
from _hook_io import atomic_write_json, is_temp_dir as _is_temp_dir, state_path  # noqa: E402

SOURCE_EXTS = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".rs", ".go", ".sh", ".ps1"}
SENTINEL_WINDOW_S = 60
MAX_BLOCKS_IN_WINDOW = 2


def _sentinel_path() -> Path:
    return state_path("verify-stop-state.json", "AGENTIC_VERIFY_SENTINEL_FILE", "agentic-verify-stop-state.json")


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
        atomic_write_json(_sentinel_path(), data, prefix=".vs-")
    except OSError:
        pass


def _has_dirty_source_files(root: Path) -> bool:
    r = subprocess.run(
        ["git", "-C", str(root), "-c", "core.quotepath=false", "status", "--porcelain", "-uall"],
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


def _split_cmd(raw: str, *, is_win: bool | None = None) -> list[str]:
    win = (os.name == "nt") if is_win is None else is_win
    if not win:
        return shlex.split(raw)  # cross-os-ok
    return [
        tok[1:-1] if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'") else tok
        for tok in shlex.split(raw, posix=False)
    ]


def _read_verify_config(root: Path) -> tuple[list[str], int] | None:
    env_cmd = os.environ.get("AGENTIC_VERIFY_CMD", "").strip()
    if env_cmd:
        return (_split_cmd(env_cmd), 45)
    cfg_file = root / ".agentic-verify.json"
    if not cfg_file.is_file():
        return None
    try:
        cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
        cmd = cfg.get("command")
        timeout = max(5, min(int(cfg.get("timeout", 45)), 55))
        if isinstance(cmd, list) and cmd and all(isinstance(x, str) for x in cmd):
            return (cmd, timeout)
        if isinstance(cmd, str) and cmd.strip():
            return (_split_cmd(cmd), timeout)
    except Exception:
        pass
    return None


def _detect_stack_verify_cmd(root: Path) -> tuple[list[str], int] | None:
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
            script = str((json.loads(pkg.read_text(encoding="utf-8")).get("scripts") or {}).get("test") or "")
            npm_bin = shutil.which("npm")
            if script and "no test specified" not in script.lower() and npm_bin:
                return ([npm_bin, "test", "--silent"], 45)
        except Exception:
            pass
    for manifest, bin_name, cmd in (
        ("Cargo.toml", "cargo", ["cargo", "test", "--quiet"]),
        ("go.mod", "go", ["go", "test", "./..."]),
    ):
        if (root / manifest).is_file() and shutil.which(bin_name):
            return (cmd, 45)
    tests_dir, ps_bin = root / "tests", (shutil.which("pwsh") or shutil.which("powershell"))
    if tests_dir.is_dir() and ps_bin:
        core_ps = tests_dir / "core.tests.ps1"
        ps_target = core_ps if core_ps.is_file() else next(iter(sorted(tests_dir.glob("*.tests.ps1"))), None)
        if ps_target is not None:
            return ([ps_bin, "-NoProfile", "-File", str(ps_target)], 45)
    return None


def _detect_verify_cmd(root: Path) -> tuple[list[str], int] | None:
    return _read_verify_config(root) or _detect_stack_verify_cmd(root)


def _should_skip(ev: dict, is_agy: bool) -> bool:
    return bool(
        os.environ.get("AGENTIC_DISABLE_VERIFY_STOP") == "1"
        or ev.get("continuationActive")
        or ev.get("stop_hook_active")
        or ev.get("fullyIdle") is False
        or ev.get("agentId")
        or (is_agy and ev.get("terminationReason") != "NO_TOOL_CALL")
    )


def _resolve_git_root(cwd: str) -> Path | None:
    if _is_temp_dir(cwd) and os.environ.get("AGENTIC_VERIFY_ALLOW_TEMP") != "1":
        return None
    if not cwd or not Path(cwd).is_dir():
        return None
    top = subprocess.run(
        ["git", "-C", cwd, "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=5,
    )
    return Path(top.stdout.strip()) if top.returncode == 0 else None


def _run_verify_cmd(cmd: list[str], root: Path, timeout: int, key: str, is_agy: bool) -> dict | None:
    decision = "continue" if is_agy else "block"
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
        return {
            "decision": decision,
            "reason": f"Verify-before-done timed out after {timeout}s (`{' '.join(cmd)}`).",
        }
    except OSError:
        return None

    if res.returncode == 0:
        return None

    _record_block(key)
    combined = "\n".join(ln for ln in (f"{res.stdout}\n{res.stderr}").splitlines() if ln.strip())
    tail = "\n".join(combined.splitlines()[-25:])
    return {
        "decision": decision,
        "reason": f"Verify-before-done failed (`{' '.join(cmd)}` exit {res.returncode}):\n{tail}",
    }


def evaluate(ev: dict, is_agy: bool) -> dict | None:
    """Evaluates verify-before-done Stop hook and returns decision payload or None."""
    if not isinstance(ev, dict):
        ev = {}
    if _should_skip(ev, is_agy):
        return None
    cwd = str(ev.get("cwd") or (ev.get("workspacePaths") or [""])[0] or ev.get("workspacePath") or "")
    root = _resolve_git_root(cwd)
    if root is None:
        return None
    key = os.path.normcase(os.path.realpath(str(root)))
    if _recent_block_count(key) >= MAX_BLOCKS_IN_WINDOW or not _has_dirty_source_files(root):
        return None
    detected = _detect_verify_cmd(root)
    if not detected:
        return None
    cmd, timeout = detected
    return _run_verify_cmd(cmd, root, timeout, key, is_agy)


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
    out = evaluate(ev, is_agy=is_agy)
    print(json.dumps(out) if out else "{}")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("{}")
    sys.exit(0)
