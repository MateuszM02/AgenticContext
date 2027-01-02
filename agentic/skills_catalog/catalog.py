"""SQLite FTS5 catalog backing skill/plugin discovery (pure stdlib, corruption-safe)."""
from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path

from agentic.common import is_sqlite_corruption_error, quarantine_sqlite_db, safe_home


def default_skills_db(home: Path | None = None) -> Path:
    base = home or safe_home(fallback_cwd=True) or Path.cwd()
    return base / ".cache" / "agentic-context" / "skills.db"


def _fts_query(raw: str) -> str:
    tokens = [t for t in re.findall(r"[A-Za-z0-9]+", raw or "") if len(t) >= 2]
    return " ".join(f"{t}*" for t in tokens[:12])


class SkillCatalog:
    """Persistent SQLite FTS5 catalog for agent skills, plugins, commands, agents, and MCP servers."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or default_skills_db()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.conn = self._open_and_init()
        except sqlite3.DatabaseError as exc:
            if not is_sqlite_corruption_error(exc):
                raise
            quarantine_sqlite_db(self.db_path)
            self.conn = self._open_and_init()

    def _open_and_init(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sources (
                    key TEXT PRIMARY KEY,
                    sha TEXT,
                    synced_at REAL,
                    error TEXT
                );
                CREATE TABLE IF NOT EXISTS items (
                    id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    plugin TEXT,
                    license TEXT,
                    homepage TEXT,
                    location_json TEXT,
                    extra_json TEXT
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
                    id UNINDEXED,
                    name,
                    description,
                    kind,
                    source,
                    plugin
                );
                """
            )
            conn.commit()
            return conn
        except Exception:
            conn.close()
            raise

    def _reset_corrupt_db(self) -> None:
        self.close()
        quarantine_sqlite_db(self.db_path)
        self.conn = self._open_and_init()

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass

    def _with_corrupt_retry(self, fn):
        for attempt in range(2):
            try:
                return fn()
            except sqlite3.DatabaseError as exc:
                if attempt == 0 and is_sqlite_corruption_error(exc):
                    self._reset_corrupt_db()
                    continue
                raise

    def source_state(self, key: str) -> dict:
        def _op() -> dict:
            row = self.conn.execute("SELECT key, sha, synced_at, error FROM sources WHERE key = ?", (key,)).fetchone()
            if not row:
                return {"key": key, "sha": None, "syncedAt": None, "error": None}
            return {"key": row["key"], "sha": row["sha"], "syncedAt": row["synced_at"], "error": row["error"]}

        return self._with_corrupt_retry(_op)

    def set_source_error(self, key: str, error: str) -> None:
        def _op() -> None:
            self.conn.execute(
                "INSERT OR REPLACE INTO sources (key, sha, synced_at, error) VALUES (?, "
                "(SELECT sha FROM sources WHERE key = ?), ?, ?)",
                (key, key, time.time(), error),
            )
            self.conn.commit()

        self._with_corrupt_retry(_op)

    def replace_source_items(self, key: str, sha: str, items: list[dict]) -> None:
        def _op() -> None:
            with self.conn:
                self.conn.execute("DELETE FROM items_fts WHERE id IN (SELECT id FROM items WHERE source = ?)", (key,))
                self.conn.execute("DELETE FROM items WHERE source = ?", (key,))
                for it in items:
                    self.conn.execute(
                        "INSERT OR REPLACE INTO items "
                        "(id, source, kind, name, description, plugin, license, homepage, location_json, extra_json) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            it["id"],
                            key,
                            it["kind"],
                            it["name"],
                            it.get("description") or "",
                            it.get("plugin"),
                            it.get("license"),
                            it.get("homepage"),
                            json.dumps(it.get("location")) if it.get("location") is not None else None,
                            json.dumps(it.get("extra") or {}),
                        ),
                    )
                    self.conn.execute("DELETE FROM items_fts WHERE id = ?", (it["id"],))
                    self.conn.execute(
                        "INSERT INTO items_fts (id, name, description, kind, source, plugin) VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            it["id"],
                            it["name"],
                            it.get("description") or "",
                            it["kind"],
                            key,
                            it.get("plugin") or "",
                        ),
                    )
                self.conn.execute(
                    "INSERT OR REPLACE INTO sources (key, sha, synced_at, error) VALUES (?, ?, ?, NULL)",
                    (key, sha, time.time()),
                )

        self._with_corrupt_retry(_op)

    def remove_source_data(self, key: str) -> None:
        def _op() -> None:
            with self.conn:
                self.conn.execute("DELETE FROM items_fts WHERE id IN (SELECT id FROM items WHERE source = ?)", (key,))
                self.conn.execute("DELETE FROM items WHERE source = ?", (key,))
                self.conn.execute("DELETE FROM sources WHERE key = ?", (key,))

        self._with_corrupt_retry(_op)

    def _row_to_item(self, row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "source": row["source"],
            "kind": row["kind"],
            "name": row["name"],
            "description": row["description"],
            "plugin": row["plugin"],
            "license": row["license"],
            "homepage": row["homepage"],
            "location": json.loads(row["location_json"]) if row["location_json"] else None,
            "extra": json.loads(row["extra_json"]) if row["extra_json"] else {},
        }

    def _query_rows(self, sql: str, params: tuple[object, ...]) -> list[sqlite3.Row]:
        return self._with_corrupt_retry(lambda: self.conn.execute(sql, params).fetchall())

    def get(self, item_id: str) -> dict | None:
        rows = self._query_rows("SELECT * FROM items WHERE id = ?", (item_id,))
        return self._row_to_item(rows[0]) if rows else None

    def by_name(self, name: str) -> list[dict]:
        rows = self._query_rows("SELECT * FROM items WHERE lower(name) = lower(?)", (name,))
        return [self._row_to_item(r) for r in rows]

    def search(
        self,
        query: str,
        *,
        kind: str | None = None,
        sources: list[str] | None = None,
        limit: int = 15,
    ) -> list[dict]:
        clauses: list[str] = []
        params: list[object] = []
        if kind:
            clauses.append("i.kind = ?")
            params.append(kind)
        if sources is not None:
            if not sources:
                return []
            placeholders = ",".join("?" for _ in sources)
            clauses.append(f"i.source IN ({placeholders})")
            params.extend(sources)

        fq = _fts_query(query)
        where = (" AND " + " AND ".join(clauses)) if clauses else ""
        if fq:
            sql = (
                "SELECT i.* FROM items_fts f JOIN items i ON i.id = f.id "
                f"WHERE items_fts MATCH ?{where} "
                "ORDER BY bm25(items_fts, 0.0, 10.0, 2.0, 1.0, 0.5, 1.0), i.name "
                "LIMIT ?"
            )
            rows = self._query_rows(sql, (fq, *params, max(1, min(100, int(limit)))))
        else:
            where_plain = ("WHERE " + " AND ".join(clauses)) if clauses else ""
            sql = f"SELECT i.* FROM items i {where_plain} ORDER BY i.name LIMIT ?"
            rows = self._query_rows(sql, (*params, max(1, min(100, int(limit)))))
        return [self._row_to_item(r) for r in rows]
