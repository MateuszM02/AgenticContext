#!/usr/bin/env python3
"""Offline tests for Wave 1: atomic write_lf, SQLite quarantine, memory lock, project keying, FORMAT.md, and SSRF."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.common import is_safe_path_inside, is_sqlite_corruption_error, quarantine_sqlite_db, write_lf  # noqa: E402
from agentic.memory import (  # noqa: E402
    compute_stats,
    normalise_remote,
    resolve_project,
    with_memory_lock,
    write_entry,
)
from agentic.memory.lock import LOCK_NAME  # noqa: E402

sys.path.insert(0, str(REPO / "scripts"))
import web_research  # noqa: E402


def test_atomic_write_lf() -> None:
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "sub" / "sample.txt"
        write_lf(p, "line1\r\nline2\n")
        assert p.read_bytes() == b"line1\nline2\n"
        if os.name == "posix":
            os.chmod(p, 0o600)
        write_lf(p, "updated\n")
        assert p.read_text(encoding="utf-8") == "updated\n"
        if os.name == "posix":
            assert (p.stat().st_mode & 0o777) == 0o600
        leftovers = list(p.parent.glob(".sample.txt.tmp-*"))
        assert not leftovers, f"leftover temp files: {leftovers}"


def test_is_safe_path_inside() -> None:
    with tempfile.TemporaryDirectory() as d:
        base = Path(d) / "root"
        base.mkdir()
        assert is_safe_path_inside(base, base / "a" / "b.txt")
        assert not is_safe_path_inside(base, base)
        assert not is_safe_path_inside(base, base / ".." / "escape.txt")
        sibling = Path(d) / "root-evil" / "file.txt"
        assert not is_safe_path_inside(base, sibling)


def test_quarantine_sqlite_db() -> None:
    with tempfile.TemporaryDirectory() as d:
        db = Path(d) / "test.db"
        db.write_bytes(b"not a sqlite database")
        Path(f"{db}-wal").write_bytes(b"wal")
        Path(f"{db}-shm").write_bytes(b"shm")
        assert is_sqlite_corruption_error(sqlite3.DatabaseError("file is not a database"))
        assert not is_sqlite_corruption_error(RuntimeError("permission denied"))
        moved = quarantine_sqlite_db(db)
        assert moved is not None
        assert not db.exists() and not Path(f"{db}-wal").exists() and not Path(f"{db}-shm").exists()
        assert moved.is_file() and Path(f"{moved}-wal").is_file() and Path(f"{moved}-shm").is_file()
        assert quarantine_sqlite_db(db) is None


def test_memory_lock_stale_and_serialization() -> None:
    with tempfile.TemporaryDirectory() as d:
        store = Path(d) / "mem"
        store.mkdir()
        lock = store / LOCK_NAME
        # Dead PID should be reclaimed immediately.
        lock.write_text("99999999\n1000\n", encoding="utf-8")
        with with_memory_lock(store, timeout_s=2.0):
            assert lock.is_file()
        assert not lock.exists()

        # Concurrent threads must serialize without overlap.
        active = 0
        max_active = 0
        guard = threading.Lock()
        errors: list[Exception] = []

        def worker() -> None:
            nonlocal active, max_active
            try:
                with with_memory_lock(store, timeout_s=5.0):
                    with guard:
                        active += 1
                        max_active = max(max_active, active)
                    time.sleep(0.03)
                    with guard:
                        active -= 1
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not errors, errors
        assert max_active == 1, f"expected serialized lock, got max_active={max_active}"


def test_resolve_project_remotes_and_worktree() -> None:
    assert normalise_remote("git@github.com:Owner/MyRepo.git") == "github.com/owner/myrepo"
    assert normalise_remote("https://github.com/Owner/MyRepo/") == "github.com/owner/myrepo"
    r1 = resolve_project("git@github.com:MateuszM02/AgenticContext.git")
    r2 = resolve_project("https://github.com/MateuszM02/AgenticContext.git")
    assert r1["key"] == r2["key"] and r1["name"] == "agenticcontext"

    with tempfile.TemporaryDirectory() as d:
        repo = Path(d) / "demo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "https://github.com/octo/demo.git"], check=True)
        info = resolve_project(cwd=repo)
        assert info["remote"] == "github.com/octo/demo" and info["name"] == "demo"

        # Worktree-style .git file with commondir.
        wt = Path(d) / "demo-wt"
        wt.mkdir()
        wt_gitdir = repo / ".git" / "worktrees" / "wt1"
        wt_gitdir.mkdir(parents=True)
        (wt_gitdir / "commondir").write_text("../..\n", encoding="utf-8")
        (wt / ".git").write_text(f"gitdir: {wt_gitdir}\n", encoding="utf-8")
        wt_info = resolve_project(cwd=wt)
        assert wt_info["key"] == info["key"], (wt_info, info)

        plain = Path(d) / "non-git"
        plain.mkdir()
        p_info = resolve_project(cwd=plain)
        assert p_info["remote"] is None and p_info["name"] == "non-git"


def test_format_md_archive_stats_and_auto_project() -> None:
    with tempfile.TemporaryDirectory() as d:
        store = Path(d) / "store"
        proj = Path(d) / "my-app"
        proj.mkdir()
        eid, merged = write_entry(store, "fact", "Auto keyed fact", "body text", scope="project", cwd=proj)
        assert eid.startswith("project:my-app-") and not merged
        assert (store / "FORMAT.md").is_file()
        assert (store / "INDEX.md").is_file()
        arch = store / "archive" / "2026-12.md"
        arch.parent.mkdir(parents=True, exist_ok=True)
        arch.write_text("x" * 2048, encoding="utf-8")
        stats = compute_stats(store)
        for k in ("entries", "textMB", "archiveMB", "limits", "byScope", "pinned", "folder"):
            assert k in stats, f"missing stat key {k}"
        assert stats["entries"] == 1 and stats["archiveMB"] > 0
        pmeta = next((store / "projects").glob("*/PROJECT.json"))
        meta = json.loads(pmeta.read_text(encoding="utf-8"))
        assert meta["name"] == "my-app" and meta["dir"] == str(proj.resolve())


def test_web_research_ssrf_hardening() -> None:
    for bad in ("100.64.0.1", "100.127.255.254", "::ffff:169.254.169.254", "[::ffff:100.64.0.1]", "169.254.169.254", "fe80::1%en0"):
        assert web_research._is_disallowed_ip(bad), f"expected disallowed IP: {bad}"
    assert not web_research._is_disallowed_ip("93.184.216.34")
    for bad_url in (
        "http://metadata.google.internal./computeMetadata/v1/",
        "http://metadata.goog/computeMetadata/v1/",
        "http://100.64.0.1/admin",
        "http://[::ffff:169.254.169.254]/latest/meta-data/",
    ):
        err = web_research._check_public_host(bad_url)
        assert err is not None, f"expected SSRF block for {bad_url}"


def test_recall_flush_lock_token_and_conflict_safety() -> None:
    from unittest import mock

    from agentic.memory import paths as mpaths, recall as mrecall, sync as msync

    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        store = tmp / "store"
        eid, _ = write_entry(store, "lesson", "Lock safety", "body", scope="global")
        hf = tmp / "pending-recall-hits.json"
        mrecall.record_recall_hits(store, [eid], state_file=hf)

        # Simulate concurrent hit added while flush is in progress
        orig_write_index = mrecall.write_index

        def inject_hit(s: Path) -> None:
            mrecall.record_recall_hits(s, ["global:mem_concurrent"], state_file=hf)
            orig_write_index(s)

        with mock.patch.object(mrecall, "write_index", side_effect=inject_hit):
            assert mrecall.flush_recall_hits(store, state_file=hf) == 1
        rem = json.loads(hf.read_text(encoding="utf-8"))[store.resolve().as_posix()]
        assert "global:mem_concurrent" in rem and eid not in rem, rem

        # Token verification: exiting lock must not unlink a successor lock with a different token
        lock = store / LOCK_NAME
        with with_memory_lock(store, timeout_s=2.0):
            lock.write_text("999999:other-token\n1000\n", encoding="utf-8")
        assert lock.is_file(), "released lock deleted successor lock with different token"
        lock.unlink()

        # merge_project_conflict preserves conflict file when write_lf fails
        base = tmp / "PROJECT.json"
        conf = tmp / "PROJECT.json.conflict1"
        base.write_text('{"name":"a"}\n', encoding="utf-8")
        conf.write_text('{"remote":"r"}\n', encoding="utf-8")
        with mock.patch.object(msync, "write_lf", side_effect=OSError("disk full")):
            assert msync.merge_project_conflict(base, conf) == "error"
        assert conf.is_file(), "conflict file deleted after write failure"

        # _reconcile_conflict drops synced lockfile conflicts instead of promoting them
        lk_conf = store / f"{LOCK_NAME}.conflict1"
        lk_conf.write_text("123:abc\n", encoding="utf-8")
        counts = {"reconciled": 0, "promoted": 0, "invalidated_dbs": 0}
        msync._reconcile_conflict(store, lk_conf, counts)
        assert not lk_conf.exists() and not (store / LOCK_NAME).exists()

        # invalidate_db swallows PermissionError on locked hippo.db
        hdb = store / "global" / "hippo.db"
        hdb.write_bytes(b"db")
        with mock.patch.object(Path, "unlink", side_effect=PermissionError("locked")):
            mpaths.invalidate_db(store / "global")


def main() -> None:
    test_atomic_write_lf()
    test_is_safe_path_inside()
    test_quarantine_sqlite_db()
    test_memory_lock_stale_and_serialization()
    test_resolve_project_remotes_and_worktree()
    test_format_md_archive_stats_and_auto_project()
    test_web_research_ssrf_hardening()
    test_recall_flush_lock_token_and_conflict_safety()
    print("OK: 8 Wave 1 memory hardening & SSRF tests passed")


if __name__ == "__main__":
    main()
