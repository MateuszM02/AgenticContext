---
name: sqlite-sync-safe
description: "Expert SQLite safety recipes: WAL-safe Connection.backup(), read-only conflict URI merges, corrupt-DB quarantine, busy_timeout, and migrations."
---
# SQLite Sync-Safe Patterns

Use whenever touching SQLite databases inside cloud-synced folders (`backup321`, Drive, OneDrive, iCloud), shared caches, or multi-process apps.

## 1. Never Raw-Copy an Open WAL Database
A raw `shutil.copy2("app.db", "bak.db")` misses uncommitted frames sitting in `app.db-wal` / `app.db-shm` and silently produces corrupt or stale snapshots.

```python
# ❌ Bad: drops -wal frames or copies mid-checkpoint torn pages
shutil.copy2(src_db, dst_db)

# ✅ Good: SQLite online backup API produces one self-contained consistent file
import sqlite3
from pathlib import Path

def backup_sqlite_wal_safe(src_db: Path, dst_db: Path) -> None:
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst_db.with_suffix(dst_db.suffix + ".tmp")
    with sqlite3.connect(str(src_db), timeout=10.0) as src, sqlite3.connect(str(tmp)) as dst:
        src.backup(dst)
    tmp.replace(dst_db)
```

## 2. Read Sync `*.conflict*` Copies Strictly Read-Only
Opening a conflict copy in default read-write mode creates `-wal`/`-shm` sidecars and modifies sync evidence. Use a properly escaped SQLite URI (`mode=ro&immutable=1` avoids lock/sidecar writes even on read-only or synced folders):

```python
from urllib.parse import quote

def open_readonly_sqlite(path: Path) -> sqlite3.Connection:
    # Works on POSIX and Windows (as_posix handles drive letters)
    uri = f"file:{quote(path.resolve().as_posix(), safe='/:')}?mode=ro&immutable=1"
    return sqlite3.connect(uri, uri=True, timeout=5.0)
```

## 3. Quarantine & Rebuild Corrupt Databases
Never silently delete a corrupt DB (data loss) and never crash on startup when a sync glitch truncates a file:

```python
import time

def open_or_recover_db(db_path: Path, init_schema) -> sqlite3.Connection:
    try:
        conn = sqlite3.connect(str(db_path), timeout=10.0)
        conn.execute("PRAGMA quick_check").fetchone()
        init_schema(conn)
        return conn
    except sqlite3.DatabaseError:
        ts = int(time.time())
        for suffix in ("", "-wal", "-shm"):
            p = Path(f"{db_path}{suffix}")
            if p.exists():
                p.replace(Path(f"{db_path}.corrupt.{ts}{suffix}"))
        conn = sqlite3.connect(str(db_path), timeout=10.0)
        init_schema(conn)
        return conn
```

## 4. Concurrency, Locking & Derived Caches
- Configure connections consistently: `sqlite3.connect(path, timeout=10.0)` plus `PRAGMA busy_timeout = 10000;` and `PRAGMA journal_mode = WAL;` (only on local non-network filesystems; avoid WAL on SMB/NFS/exFAT).
- Use `BEGIN IMMEDIATE` for read-modify-write transactions so two writers do not deadlock upgrading `SHARED` -> `RESERVED`.
- **Never hold a write transaction open across HTTP, Playwright, subprocess, or LLM calls.** Compute outside, write in milliseconds.
- Treat derived indexes (like `hippo.db*`) as disposable caches: unlink `db`, `db-wal`, `db-shm` whenever authoritative Markdown/JSON files change so they rebuild cleanly.

## 5. Idempotent Transactional Schema Migrations
- Track version with `PRAGMA user_version` (integer). Run each migration inside `with conn:` and bump `user_version` atomically as the last statement.
- Never silently swallow `sqlite3.OperationalError` during migrations except verified `duplicate column name` legacy upgrades.

## 6. Required Regression Tests
1. **WAL backup**: write rows with `journal_mode=WAL` without checkpointing, call backup, delete `-wal`/`-shm` on copy, assert all rows survive.
2. **Conflict merge**: merge two DBs where one has `*.conflict*` containing distinct + overlapping rows; assert union preserved and no sidecar created on conflict copy.
3. **Corrupt recovery**: write garbage bytes to temp `.db`, assert quarantined to `.corrupt.*` and fresh DB initialized cleanly.
4. **Migration**: apply migrations to v0 empty DB and re-run on latest DB (assert idempotent no-op).
