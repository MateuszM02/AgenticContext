---
name: sqlite-sync-safe
description: Patterns for WAL-safe SQLite backups, cloud-sync conflict merges, corrupt-DB recovery, and lock handling.
---
# SQLite Sync-Safe Patterns

Use when touching SQLite databases that live in cloud-synced folders, caches, or multi-process apps.

## Rules
1. **Never raw-copy an open WAL DB**: copy using `sqlite3.Connection.backup(dst)` so `-wal`/`-shm` frames are flushed consistently into a single self-contained file.
2. **Read conflict copies read-only**: open `*.conflict*` files via URI `f"file:{quote(str(path))}?mode=ro"` (`uri=True`) so you never create sidecar files or mutate sync evidence while merging rows.
3. **Quarantine & rebuild corrupt DBs**: catch `sqlite3.DatabaseError`, move the corrupt file (and `-wal`/`-shm`) to a timestamped `.corrupt.<ts>` backup, and rebuild cleanly from authoritative sources or schema.
4. **Concurrency & locking**: set `timeout=10.0` (and `PRAGMA busy_timeout=10000;`) on connections; keep write transactions short; avoid holding connections open across network/LLM calls.
5. **Derived caches**: treat rebuildable indexes (like `hippo.db*`) as disposable — invalidate/unlink them whenever Markdown or JSON source files change.
6. **Idempotent migrations**: track `PRAGMA user_version` or `schema_migrations`, wrap DDL in a transaction, and add regression tests covering v0 -> latest and duplicate conflict rows.
