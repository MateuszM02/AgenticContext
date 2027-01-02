"""Shared filesystem, JSON/JSONC, managed-block, and subprocess utilities."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

BACKUP_REPO = "MateuszM02/AgenticContext"
MANIFEST_REL = Path(".local") / "state" / "agentic-context" / "install-manifest.json"
SERVERS = {
    "typescript-language-server": "typescript-language-server",
    "pyright-langserver": "pyright",
}
ENV_KEYS = ("AGENTIC_CONTEXT_DIR", "CLAUDE_GLOBAL_DIR", "APPFORGE_MEMORY_DIR", "AGENTIC_LOCAL_GUARDS_FILE")
TOOL_NAMES = ("rtk", "trivy", "opengrep", "mcpls", "codebase-memory-mcp")
LAUNCHER_NAMES = (*SERVERS.keys(), "agentic-context", "security-scan", "agent-memory", "agentic-doctor", "ai-text-detect", "web-research")
MANAGED_MCP_NAMES = ("agensi", "mcpls", "context7", "chrome-devtools", "agentic-mcp")
RETIRED_SKILLS = ("security-triage",)
RETIRED_AGENTS = ("cross-os-installer-auditor.md", "powershell-compat-auditor.md")
MANAGED_HOOK_MARKERS = (
    "pretool.py",
    "dispatch.py",
    "commit_guard.py",
    "agy_guard.py",
    "memory_commit.py",
    "memory_recall.py",
    "precompact.py",
    "session_start.py",
    "session_end.py",
    "verify_stop.py",
    "drift_notify.py",
    "worktree_setup.py",
    "hook_adapter.py",
    "rtk hook claude",
)
STATUSLINE_MARKERS = ("scripts/statusline.py", "scripts\\statusline.py")
BLOCK_START = "# >>> AgenticContext >>>"
BLOCK_END = "# <<< AgenticContext <<<"


def ensure_homebrew_path() -> None:
    """Prepends standard macOS Homebrew binary directories to PATH when present."""
    if sys.platform != "darwin":
        return
    for p in ("/opt/homebrew/bin", "/usr/local/bin"):
        if os.path.isdir(p) and p not in os.environ.get("PATH", "").split(os.pathsep):
            os.environ["PATH"] = f"{p}{os.pathsep}{os.environ.get('PATH', '')}"


def run_cmd(*cmd, **kw):
    """Runs an executable located on PATH with check=True."""
    import shutil
    import subprocess

    exe = shutil.which(cmd[0]) or sys.exit(
        f"{cmd[0]} not found on PATH; run install.ps1 (Windows) or install.sh (macOS) first"
    )
    return subprocess.run([exe, *cmd[1:]], check=True, **kw)


def out_cmd(*cmd) -> str:
    """Runs a command and returns stripped UTF-8 stdout."""
    return run_cmd(*cmd, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def sha256(path, text: bool = False) -> str:
    """Computes SHA-256 hex digest, normalizing CRLF to LF when text=True."""
    import hashlib

    data = Path(path).read_bytes()
    return hashlib.sha256(data.replace(b"\r\n", b"\n") if text else data).hexdigest()


def write_lf(path: Path, text: str) -> None:
    """Atomically writes UTF-8 text with normalized LF line endings, fsync, mode preservation, and Windows retry."""
    import random
    import time

    path.parent.mkdir(parents=True, exist_ok=True)
    mode: int | None = None
    try:
        if path.exists():
            mode = path.stat().st_mode & 0o777
    except OSError:
        mode = None
    data = text.replace("\r\n", "\n").encode("utf-8")
    rand = f"{random.getrandbits(32):08x}"
    tmp = path.parent / f".{path.name}.tmp-{os.getpid()}-{rand}"
    fd = -1
    try:
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY  # type: ignore[attr-defined]
        open_mode = 0o666 if mode is None else mode
        fd = os.open(str(tmp), flags, open_mode)
        try:
            view = memoryview(data)
            written = 0
            while written < len(data):
                written += os.write(fd, view[written:])
            os.fsync(fd)
        finally:
            os.close(fd)
            fd = -1
        if mode is not None and os.name == "posix":
            try:
                os.chmod(str(tmp), mode)
            except OSError:
                pass
        max_attempts = 5 if os.name == "nt" else 1
        for attempt in range(1, max_attempts + 1):
            try:
                os.replace(str(tmp), str(path))
                break
            except OSError as exc:
                import errno

                retryable = isinstance(exc, PermissionError) or exc.errno in (errno.EACCES, errno.EPERM, errno.EBUSY)
                if attempt < max_attempts and retryable:
                    time.sleep(0.025 * attempt)
                    continue
                raise
    except Exception:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def is_safe_path_inside(base_dir: Path, candidate: Path) -> bool:
    """Returns True when `candidate` resolves strictly inside `base_dir` (case-insensitive on Windows)."""
    root = os.path.realpath(str(base_dir))
    prefix = root if root.endswith(os.sep) else (root + os.sep)
    resolved = os.path.realpath(str(candidate))
    if os.name == "nt":
        return resolved.lower().startswith(prefix.lower())
    return resolved.startswith(prefix)


_CORRUPT_SQLITE_RE = re.compile(
    r"SQLITE_CORRUPT|SQLITE_NOTADB|database disk image is malformed|not a database|file is not a database|"
    r"malformed inverted index|vtable constructor failed|database schema is malformed",
    re.IGNORECASE,
)


def is_sqlite_corruption_error(exc: BaseException) -> bool:
    """Returns True when an exception indicates a corrupted SQLite database file."""
    return bool(_CORRUPT_SQLITE_RE.search(str(exc)))


def quarantine_sqlite_db(db_path: Path) -> Path | None:
    """Moves a corrupt SQLite database and its `-wal`/`-shm` sidecars aside to `<db>.corrupt.<ts>`."""
    import datetime

    suffixes = ("", "-wal", "-shm")
    if not any(Path(f"{db_path}{s}").exists() for s in suffixes):
        return None
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H-%M-%S-%fZ")
    base_dest = Path(f"{db_path}.corrupt.{stamp}")
    main_exists = db_path.exists()
    main_moved = False
    moved = False
    for s in suffixes:
        src = Path(f"{db_path}{s}")
        if not src.exists():
            continue
        try:
            src.replace(Path(f"{base_dest}{s}"))
            moved = True
            if s == "":
                main_moved = True
        except OSError:
            pass
    if main_exists and not main_moved:
        print(f"[sqlite] warning: failed to quarantine locked/corrupt database {db_path}", file=sys.stderr)
        return None
    if moved:
        print(f"[sqlite] quarantined corrupt database {db_path} -> {base_dest}", file=sys.stderr)
        return base_dest
    return None


def _scan_jsonc_pass(text: str, strip_comments: bool) -> str:
    out: list[str] = []
    i, n = 0, len(text)
    in_str, esc = False, False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            i += 1
        elif c == '"':
            in_str = True
            out.append(c)
            i += 1
        elif strip_comments and text[i : i + 2] == "//":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
        elif strip_comments and text[i : i + 2] == "/*":
            i += 2
            while i < n and text[i : i + 2] != "*/":
                i += 1
            i += 2
        elif not strip_comments and c == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                i += 1
                continue
            out.append(c)
            i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def strip_jsonc(text: str) -> str:
    """Strips // line comments, /* */ block comments, and trailing commas outside JSON strings."""
    return _scan_jsonc_pass(_scan_jsonc_pass(text, strip_comments=True), strip_comments=False)


def read_json(path: Path) -> dict:
    """Reads a JSON or JSONC file as a top-level dict, or returns {} if absent or empty."""
    if not path.exists():
        return {}
    stripped = strip_jsonc(path.read_text(encoding="utf-8-sig"))
    if not stripped.strip():
        return {}
    try:
        data = json.loads(stripped)
    except ValueError as e:
        sys.exit(f"{path}: invalid JSON/JSONC ({e})")
    if not isinstance(data, dict):
        sys.exit(f"{path}: expected a top-level JSON object")
    return data


def write_json(path: Path, data: dict) -> None:
    """Serializes a dict as formatted UTF-8 JSON with LF line endings."""
    write_lf(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def mcp_servers_of(data: dict, path: Path) -> dict:
    """Extracts the validated mcpServers mapping from a parsed config dict."""
    servers = data.get("mcpServers")
    if servers is None:
        return {}
    if not isinstance(servers, dict):
        sys.exit(f"{path}: expected 'mcpServers' to be an object")
    return servers


def deep_merge(base: dict, extra: dict) -> dict:
    """Recursively merges extra into base, appending unseen items for list values."""
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            deep_merge(base[k], v)
        elif isinstance(v, list) and isinstance(base.get(k), list):
            base[k] += [x for x in v if x not in base[k]]
        else:
            base[k] = v
    return base


def upsert_managed_block(path: Path, body: str, start: str = BLOCK_START, end: str = BLOCK_END) -> Path:
    """Writes or updates a managed AgenticContext block in a line-based file while preserving user lines."""
    trimmed = body.strip()
    block = f"{start}\n{trimmed}\n{end}" if trimmed else f"{start}\n{end}"
    existing = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n") if path.exists() else ""
    pattern = re.compile(rf"{re.escape(start)}\n(?:.*?\n)?{re.escape(end)}", re.S)
    if pattern.search(existing):
        updated = pattern.sub(lambda _: block, existing, count=1)
    else:
        sep = "" if not existing or existing.endswith("\n") else "\n"
        updated = f"{existing}{sep}{block}\n"
    if not updated.endswith("\n"):
        updated += "\n"
    write_lf(path, updated)
    return path


def strip_managed_block(path: Path, start: str = BLOCK_START, end: str = BLOCK_END) -> bool:
    """Removes the managed AgenticContext block from a file if present; returns True when updated."""
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    pattern = re.compile(rf"\n?{re.escape(start)}\n(?:.*?\n)?{re.escape(end)}\n?", re.S)
    updated = pattern.sub("\n", text)
    if updated == text:
        return False
    updated = updated.lstrip("\n")
    if updated and not updated.endswith("\n"):
        updated += "\n"
    write_lf(path, updated)
    return True


def remove_if_empty(path: Path) -> None:
    """Removes an empty directory, ignoring non-empty or missing directory errors."""
    try:
        path.rmdir()
    except OSError:
        pass


def atomic_write_json(path: Path, data: object, prefix: str = ".tmp-") -> None:
    """Atomically writes JSON to `path`, cleaning up the temp file on failure."""
    import tempfile

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = ""
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=prefix, delete=False) as tf:
            tmp_name = tf.name
            json.dump(data, tf)
        os.replace(tmp_name, path)
    except Exception:
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        raise


def is_temp_dir(path_str: str, empty_is_temp: bool = False) -> bool:
    """Returns True when `path_str` resolves inside the system temp directory."""
    if not path_str:
        return empty_is_temp
    import tempfile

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


def env_float(name: str, default: float, lo: float, hi: float) -> float:
    """Reads a finite float env var clamped to [lo, hi], falling back to `default`."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    import math

    try:
        val = float(raw)
        return max(lo, min(hi, val)) if math.isfinite(val) else default
    except ValueError:
        return default


def safe_is_file(path: Path) -> bool:
    """Returns True if `path` is a regular file, treating OSError as False."""
    try:
        return path.is_file()
    except OSError:
        return False


def safe_home(fallback_cwd: bool = False) -> Path | None:
    """Returns HOME/USERPROFILE or Path.home(), guarding RuntimeError/OSError on headless Windows."""
    raw = os.environ.get("HOME") or os.environ.get("USERPROFILE")
    if raw:
        return Path(raw)
    try:
        return Path.home()
    except (RuntimeError, OSError):
        return Path.cwd() if fallback_cwd else None


def find_bash(*, is_win: bool | None = None) -> str | None:
    """Returns a POSIX bash executable path, skipping Windows WSL System32/Sysnative stubs."""
    import shutil

    bash_bin = shutil.which("bash")
    win = (os.name == "nt") if is_win is None else is_win
    if not win:
        return bash_bin
    if bash_bin and not bash_bin.replace("\\", "/").lower().endswith(("system32/bash.exe", "sysnative/bash.exe")):
        return bash_bin
    candidates: list[Path] = []
    git_bin = shutil.which("git")
    if git_bin:
        git_dir = Path(git_bin).resolve().parent
        for rel in ("../../bin/bash.exe", "../../usr/bin/bash.exe", "../bin/bash.exe", "../usr/bin/bash.exe"):
            candidates.append(git_dir / rel)
    pf = os.environ.get("ProgramFiles") or r"C:\Program Files"
    candidates.extend([Path(pf) / "Git" / "bin" / "bash.exe", Path(pf) / "Git" / "usr" / "bin" / "bash.exe"])
    for cand in candidates:
        if safe_is_file(cand):
            return str(cand)
    return None


def is_real_user_home(home: Path) -> bool:
    """Returns True when `home` matches the current OS user's real home directory."""
    try:
        if os.name == "posix":
            import pwd

            real = pwd.getpwuid(os.getuid()).pw_dir
            return os.path.normcase(os.path.realpath(str(home))) == os.path.normcase(os.path.realpath(real))
        resolved = os.path.normcase(os.path.realpath(str(home)))
        if is_temp_dir(resolved):
            return False
        real = os.environ.get("USERPROFILE") or str(Path.home())
        return resolved == os.path.normcase(os.path.realpath(real))
    except Exception:
        return False
