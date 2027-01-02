"""Stale-safe cross-process lockfile helper for shared AppForge/AgenticContext memory stores."""
from __future__ import annotations

import errno
import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

LOCK_NAME = ".appforge-memory.lock"
STALE_SECONDS = 30.0


def _pid_is_dead(pid: int) -> bool:
    if pid <= 0 or pid == os.getpid():
        return False
    if os.name == "posix":
        try:
            os.kill(pid, 0)
            return False
        except OSError as exc:
            return exc.errno == errno.ESRCH
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return True
        code = ctypes.c_ulong()
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return bool(ok and code.value != 259)  # STILL_ACTIVE == 259
    except Exception:
        return False


def _try_reclaim_stale(lock_file: Path, stale_seconds: float) -> bool:
    try:
        st = lock_file.stat()
        raw = lock_file.read_text(encoding="utf-8", errors="replace")
        first = raw.splitlines()[0].strip() if raw.splitlines() else ""
        pid_part = first.split(":", 1)[0]
        pid = int(pid_part) if pid_part.isdigit() else 0
    except OSError:
        return True
    dead = _pid_is_dead(pid) if pid > 0 else False
    if dead or (time.time() - st.st_mtime) > stale_seconds:
        reclaim_path = lock_file.with_name(f"{lock_file.name}.reclaim-{os.getpid()}-{os.urandom(4).hex()}")
        try:
            lock_file.rename(reclaim_path)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        try:
            reclaim_path.unlink(missing_ok=True)
        except OSError:
            pass
        return True
    return False


@contextmanager
def with_file_lock(
    lock_file: Path,
    timeout_s: float = 10.0,
    stale_seconds: float = STALE_SECONDS,
) -> Iterator[None]:
    """Acquires a token-verified lockfile, reclaiming locks from dead PIDs or >stale_seconds age."""
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    token = f"{os.getpid()}:{os.urandom(8).hex()}"
    deadline = time.monotonic() + timeout_s
    acquired = False
    while not acquired:
        try:
            fd = os.open(str(lock_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                payload = f"{token}\n{int(time.time() * 1000)}\n".encode("utf-8")
                os.write(fd, payload)
            finally:
                os.close(fd)
            acquired = True
        except FileExistsError:
            if _try_reclaim_stale(lock_file, stale_seconds):
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError(f"timed out waiting for memory lock {lock_file}") from None
            time.sleep(0.02)
    try:
        yield
    finally:
        try:
            if lock_file.is_file():
                first = lock_file.read_text(encoding="utf-8", errors="replace").splitlines()
                if first and first[0].strip() == token:
                    lock_file.unlink(missing_ok=True)
        except OSError:
            pass


@contextmanager
def with_memory_lock(
    store_dir: Path,
    timeout_s: float = 10.0,
    stale_seconds: float = STALE_SECONDS,
) -> Iterator[None]:
    """Acquires `<store_dir>/.appforge-memory.lock`, reclaiming locks from dead PIDs or >30s age."""
    with with_file_lock(store_dir / LOCK_NAME, timeout_s=timeout_s, stale_seconds=stale_seconds):
        yield
