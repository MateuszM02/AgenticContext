"""CRUD, indexing, deduplication, consolidation, and archiving for the Markdown memory store."""
from __future__ import annotations

import datetime
import math
import os
import sys
import uuid
from pathlib import Path

from agentic.common import write_lf
from agentic.memory.lock import with_memory_lock
from agentic.memory.paths import (
    ensure_project,
    invalidate_db,
    iter_roots,
    now_iso,
    project_name,
    resolve_project,
    validate_project_key,
)
from agentic.memory.scoring import calculate_strength, text_overlap, token_set_overlap, tokenize
from agentic.security import find_secret
from agentic.yaml_frontmatter import dump_memory_md, parse_memory_md

KINDS = ("preference", "lesson", "decision", "fact", "pattern", "pitfall")
DEFAULT_GLOBAL_KINDS = {"preference", "lesson", "pattern", "pitfall"}
DEFAULT_MAX_ENTRIES = int(os.environ.get("APPFORGE_MEMORY_MAX_ENTRIES") or 500)
DEFAULT_MAX_MB = float(os.environ.get("APPFORGE_MEMORY_MAX_MB") or 5.0)


def check_secrets(text: str) -> None:
    """Aborts via sys.exit if text matches any secret pattern."""
    name = find_secret(text)
    if name:
        sys.exit(f"refused: {name} pattern in memory text; never store secrets in memory")


def clean_title(raw: str) -> str:
    """Validates and normalizes a non-empty memory title up to 200 chars."""
    lines = raw.strip().splitlines()
    if not lines or not lines[0].strip():
        sys.exit("title cannot be empty")
    return lines[0].strip()[:200]


def default_meta(hippo_id: str, tags: list[str], pinned: bool, ts: str) -> dict:
    """Builds AppForge/hippo-compatible default frontmatter for a new memory entry."""
    return {
        "id": hippo_id,
        "created": ts,
        "last_retrieved": ts,
        "retrieval_count": 0,
        "strength": 1,
        "half_life_days": 365,
        "layer": "episodic",
        "tags": tags,
        "emotional_valence": "neutral",
        "schema_fit": 0.5,
        "source": "cli",
        "outcome_score": None,
        "outcome_positive": 0,
        "outcome_negative": 0,
        "conflicts_with": [],
        "pinned": pinned,
        "confidence": "verified",
        "parents": [],
        "starred": False,
        "trace_outcome": None,
        "source_session_id": None,
        "kind": "distilled",
        "scope": None,
        "owner": None,
        "artifact_ref": None,
        "valid_from": ts,
        "superseded_by": None,
        "extracted_from": None,
        "dag_level": 0,
        "dag_parent_id": None,
        "origin_project": "",
    }


def public_item(it: dict) -> dict:
    """Projects an internal entry dict to its public JSON-serializable fields."""
    return {
        k: it[k]
        for k in ("id", "scope", "project", "kind", "title", "body", "tags", "strength", "pinned", "created", "lastUsed", "uses", "file")
    }


def load_entries(store: Path, scope: str = "all", project_key: str | None = None) -> list[dict]:
    """Loads active memory entries from store filtered by optional scope and project_key."""
    items = []
    for sc, pk, root in iter_roots(store):
        if scope != "all" and sc != scope:
            continue
        if project_key and sc == "project" and pk != project_key:
            continue
        for layer in ("buffer", "episodic", "semantic"):
            ldir = root / layer
            if not ldir.is_dir():
                continue
            for f in sorted(ldir.glob("mem_*.md")):
                try:
                    meta, text = parse_memory_md(f)
                except (ValueError, OSError):
                    continue
                if meta.get("kind") in ("superseded", "archived") or meta.get("superseded_by"):
                    continue
                lines = text.splitlines()
                title = lines[0].strip() if lines else f.stem
                body = "\n".join(lines[1:]).strip()
                tags = list(meta.get("tags") or [])
                kind = next((t for t in tags if t in KINDS), "note")
                hippo_id = str(meta.get("id") or f.stem)
                full_id = f"global:{hippo_id}" if sc == "global" else f"project:{pk}:{hippo_id}"
                strength = calculate_strength(meta)
                items.append({
                    "id": full_id,
                    "hippo_id": hippo_id,
                    "scope": sc,
                    "project_key": pk,
                    "project": project_name(store, pk) if pk else None,
                    "kind": kind,
                    "title": title,
                    "body": body,
                    "tags": [t for t in tags if t != kind],
                    "all_tags": tags,
                    "strength": round(float(strength), 2),
                    "pinned": bool(meta.get("pinned")),
                    "created": meta.get("created"),
                    "lastUsed": meta.get("last_retrieved"),
                    "uses": int(meta.get("retrieval_count") or 0),
                    "file": f.relative_to(store).as_posix(),
                    "path": str(f),
                    "root": str(root),
                    "meta": meta,
                })
    return items


def locate_id(store: Path, full_id: str) -> dict:
    """Finds an entry by full ID or hippo ID, exiting if not found."""
    for item in load_entries(store):
        if item["id"] == full_id or item["hippo_id"] == full_id:
            return item
    sys.exit(f"memory not found: {full_id}")


FORMAT_MD = """\
# AgenticContext / AppForge memory: file format

Plain-text long-term memory shared across AI coding agents. Readable directly or via `agent-memory` / MCP tools.

## Layout

- `INDEX.md`: one line per active memory: `[kind] title | id | strength | file`. Start here.
- `global/`: memories that apply to every project (preferences, general lessons).
- `projects/<key>/`: memories about one project; `PROJECT.json` names it (folder, normalized git remote).
- Inside each store: `buffer/`, `episodic/`, and `semantic/` hold one Markdown file per memory; `hippo.db` is a rebuildable SQLite search index.
- `archive/<yyyy-mm>.md`: evicted entries removed when size limits are reached (not searched).

## Memory File Format

YAML front matter, then text (first line is the title, remaining lines are the body):
- `tags`: first tag is the kind (`preference`, `lesson`, `decision`, `fact`, `pattern`, `pitfall`).
- `strength` (0-1): decays over `half_life_days`, rises on recall or helpful feedback, drops on wrong feedback.
- `pinned: true`: never evicted by size limits.

## Rules

- Keep each memory short and specific; one idea per memory.
- Never store secrets (passwords, tokens, API keys).
- Tune limits via `APPFORGE_MEMORY_MAX_ENTRIES` / `APPFORGE_MEMORY_MAX_MB` or `agent-memory consolidate`.
"""


def write_format_md(store: Path) -> Path:
    """Writes FORMAT.md into `store` if missing or outdated."""
    target = store / "FORMAT.md"
    if not target.is_file() or target.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n") != FORMAT_MD:
        write_lf(target, FORMAT_MD)
    return target


def write_index(store: Path) -> None:
    """Rebuilds store/INDEX.md sorted by strength descending and ensures FORMAT.md exists."""
    items = sorted(load_entries(store), key=lambda x: (-x["strength"], x["title"]))
    groups: dict[str, list[dict]] = {}
    for it in items:
        g = "Global" if it["scope"] == "global" else f"Project: {it['project']}"
        groups.setdefault(g, []).append(it)
    lines = [
        "# AppForge memory index",
        "",
        f"Generated {now_iso()}. {len(items)} active memories (limit {DEFAULT_MAX_ENTRIES} entries / {DEFAULT_MAX_MB:g} MB).",
        "Each line: [kind] title, id, strength (0-1), file. The format of the files is described in FORMAT.md.",
        "",
    ]
    for group, lst in groups.items():
        lines.extend([f"## {group}", ""])
        for it in lst:
            s = int(it["strength"]) if float(it["strength"]).is_integer() else it["strength"]
            pin = " | pinned" if it["pinned"] else ""
            lines.append(f"- [{it['kind']}] {it['title']} | {it['id']} | {s}{pin} | {it['file']}")
        lines.append("")
    write_lf(store / "INDEX.md", "\n".join(lines))
    write_format_md(store)


def archive_entry(store: Path, it: dict) -> Path:
    """Appends an evicted entry to archive/<yyyy-mm>.md."""
    now = datetime.datetime.now(datetime.timezone.utc)
    arch_file = store / "archive" / f"{now.strftime('%Y-%m')}.md"
    where = "global" if it["scope"] == "global" else f"project {it['project']}"
    block = "\n".join([
        f"## {it['title']}",
        "",
        f"- id: {it['id']} ({where}), kind: {it['kind']}, tags: {', '.join(it['tags']) or '-'}",
        f"- created {it['created']}, last used {it['lastUsed']}, uses {it['uses']}, strength {it['strength']}",
        f"- archived {now_iso()} because the memory limit was reached",
        "",
        it["body"],
        "",
    ])
    if not arch_file.is_file():
        header = "# Archived AppForge memories\n\nEvicted by the size limit; not searched. Restore one by writing it again with agent-memory write.\n\n"
        write_lf(arch_file, header + block + "\n")
    else:
        existing = arch_file.read_text(encoding="utf-8").replace("\r\n", "\n")
        write_lf(arch_file, existing + block + "\n")
    return arch_file


def enforce_limits(
    store: Path,
    protect_ids: set[str] | None = None,
    max_entries: int = DEFAULT_MAX_ENTRIES,
    max_mb: float = DEFAULT_MAX_MB,
    keep_archive: bool = True,
) -> list[dict]:
    """Evicts lowest-value unpinned entries until both max_entries and max_mb are satisfied."""
    protect = set(protect_ids or ())
    max_bytes = max_mb * 1_048_576
    pool = []
    for it in load_entries(store):
        val = it["strength"] * (1 + math.log1p(it["uses"]))
        if "starter" in it["all_tags"]:
            val *= 0.5
        meta = it["meta"]
        if int(meta.get("outcome_negative") or 0) > int(meta.get("outcome_positive") or 0):
            val *= 0.5
        content = f"{it['title']}\n\n{it['body']}".strip() if it["body"] else it["title"]
        pool.append({"item": it, "value": val, "bytes": len(content.encode("utf-8"))})
    count = len(pool)
    total_bytes = sum(p["bytes"] for p in pool)
    if count <= max_entries and total_bytes <= max_bytes:
        return []
    victims = sorted(
        [p for p in pool if not p["item"]["pinned"] and p["item"]["id"] not in protect],
        key=lambda p: (p["value"], p["item"]["title"]),
    )
    evicted: list[dict] = []
    for v in victims:
        if count <= max_entries and total_bytes <= max_bytes:
            break
        it = v["item"]
        if keep_archive:
            archive_entry(store, it)
        Path(it["path"]).unlink(missing_ok=True)
        invalidate_db(Path(it["root"]))
        evicted.append({"id": it["id"], "title": it["title"]})
        count -= 1
        total_bytes -= v["bytes"]
    return evicted


def strengthen_entry(it: dict, positive: bool = True) -> dict:
    """Applies positive or negative feedback and recalculates entry strength."""
    meta = dict(it["meta"])
    key = "outcome_positive" if positive else "outcome_negative"
    meta[key] = int(meta.get(key) or 0) + 1
    meta["last_retrieved"] = now_iso()
    meta["retrieval_count"] = int(meta.get("retrieval_count") or 0) + 1
    meta["strength"] = round(calculate_strength(meta), 2)
    write_lf(Path(it["path"]), dump_memory_md(meta, it["title"], it["body"]))
    invalidate_db(Path(it["root"]))
    return meta


def write_entry(
    store: Path,
    kind: str,
    raw_title: str,
    body: str = "",
    tags_raw: str = "",
    scope: str | None = None,
    project: str | None = None,
    pinned: bool = False,
    force: bool = False,
    cwd: Path | None = None,
) -> tuple[str, bool]:
    """Creates or deduplicates a memory entry under a cross-process lock; returns (memory_id, was_merged)."""
    title = clean_title(raw_title)
    clean_body = body.strip()
    check_secrets(f"{title}\n{clean_body}")
    eff_scope = scope or ("global" if kind in DEFAULT_GLOBAL_KINDS else "project")
    proj_info: dict | None = None
    eff_project = project
    if eff_scope == "project":
        if not eff_project:
            if cwd is None:
                sys.exit("--project is required when scope is project")
            proj_info = resolve_project(None, cwd=cwd)
            eff_project = proj_info["key"]
        root = validate_project_key(store, str(eff_project))
    else:
        root = store / "global"

    with with_memory_lock(store):
        if eff_scope == "project":
            ensure_project(store, str(eff_project), info=proj_info)

        new_content = f"{title}\n\n{clean_body}".strip() if clean_body else title
        if not force and root.is_dir():
            for twin in load_entries(store, scope=eff_scope, project_key=eff_project if eff_scope == "project" else None):
                twin_content = f"{twin['title']}\n\n{twin['body']}".strip() if twin["body"] else twin["title"]
                if text_overlap(twin_content, new_content) >= 0.85:
                    strengthen_entry(twin, positive=True)
                    write_index(store)
                    return twin["id"], True

        hippo_id = f"mem_{uuid.uuid4().hex[:12]}"
        extra = [t.strip().lower() for t in (tags_raw or "").split(",") if t.strip()]
        tags = list(dict.fromkeys([kind, *extra]))
        meta = default_meta(hippo_id, tags, bool(pinned), now_iso())
        path = root / "episodic" / f"{hippo_id}.md"
        write_lf(path, dump_memory_md(meta, title, clean_body))
        invalidate_db(root)
        full_id = f"global:{hippo_id}" if eff_scope == "global" else f"project:{eff_project}:{hippo_id}"
        enforce_limits(store, protect_ids={full_id})
        write_index(store)
        return full_id, False


def update_entry(
    store: Path,
    entry_id: str,
    raw_title: str | None = None,
    raw_body: str | None = None,
    tags_raw: str | None = None,
    kind: str | None = None,
    pinned: bool | str | None = None,
) -> str:
    """Updates an existing entry's title, body, tags, kind, or pinned status."""
    with with_memory_lock(store):
        it = locate_id(store, entry_id)
        meta = dict(it["meta"])
        title = clean_title(raw_title) if raw_title is not None else it["title"]
        body = raw_body.strip() if raw_body is not None else it["body"]
        check_secrets(f"{title}\n{body}")
        eff_kind = kind or it["kind"]
        if eff_kind == "note":
            eff_kind = "fact"
        extra = [t.strip().lower() for t in tags_raw.split(",") if t.strip()] if tags_raw is not None else it["tags"]
        meta["tags"] = list(dict.fromkeys([eff_kind, *extra]))
        if pinned is not None:
            meta["pinned"] = pinned if isinstance(pinned, bool) else str(pinned).strip().lower() == "true"
        write_lf(Path(it["path"]), dump_memory_md(meta, title, body))
        invalidate_db(Path(it["root"]))
        write_index(store)
        return it["id"]


def feedback_entry(store: Path, entry_id: str, helpful: bool) -> str:
    """Records helpful/wrong feedback on an entry and updates INDEX.md."""
    with with_memory_lock(store):
        it = locate_id(store, entry_id)
        strengthen_entry(it, positive=bool(helpful))
        write_index(store)
        return it["id"]


def forget_entry(store: Path, entry_id: str) -> str:
    """Deletes an entry file, invalidates its DB cache, and updates INDEX.md."""
    with with_memory_lock(store):
        it = locate_id(store, entry_id)
        Path(it["path"]).unlink()
        invalidate_db(Path(it["root"]))
        write_index(store)
        return it["id"]


def consolidate_store(store: Path, max_entries: int = DEFAULT_MAX_ENTRIES, max_mb: float = DEFAULT_MAX_MB) -> dict:
    """Merges near-duplicate entries within each scope/project and enforces store limits."""
    with with_memory_lock(store):
        items = load_entries(store)
        groups: dict[tuple[str, str | None], list[dict]] = {}
        for it in items:
            groups.setdefault((it["scope"], it["project_key"]), []).append(it)

        merged: list[dict] = []
        for _, lst in groups.items():
            gone: set[str] = set()
            raws = [f"{it['title']}\n\n{it['body']}".strip() if it["body"] else it["title"] for it in lst]
            tok_sets = [set(tokenize(c)) for c in raws]
            for i in range(len(lst)):
                a = lst[i]
                if a["id"] in gone:
                    continue
                for j in range(i + 1, len(lst)):
                    b = lst[j]
                    if a["id"] in gone or b["id"] in gone:
                        continue
                    if token_set_overlap(tok_sets[i], tok_sets[j], raws[i], raws[j]) < 0.85:
                        continue
                    keep, drop = (a, b) if (a["pinned"] or a["strength"] >= b["strength"]) else (b, a)
                    if drop["pinned"]:
                        continue
                    Path(drop["path"]).unlink(missing_ok=True)
                    invalidate_db(Path(drop["root"]))
                    keep["meta"] = strengthen_entry(keep, positive=True)
                    keep["strength"] = keep["meta"]["strength"]
                    gone.add(drop["id"])
                    merged.append({"removed": drop["id"], "kept": keep["id"]})

        evicted = enforce_limits(store, max_entries=max_entries, max_mb=max_mb)
        write_index(store)
        return {"merged": merged, "evicted": evicted}


def _archive_bytes(store: Path) -> int:
    arch = store / "archive"
    if not arch.is_dir():
        return 0
    total = 0
    for f in arch.rglob("*.md"):
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            pass
    return total


def compute_stats(store: Path) -> dict:
    """Computes summary counts, archive size, limits, and storage size for active entries."""
    items = load_entries(store)
    total_bytes = sum(len(i["title"].encode("utf-8")) + len(i["body"].encode("utf-8")) for i in items)
    by_scope: dict[str, int] = {}
    for i in items:
        k = "global" if i["scope"] == "global" else f"project {i['project']}"
        by_scope[k] = by_scope.get(k, 0) + 1
    return {
        "entries": len(items),
        "textMB": round(total_bytes / 1_048_576, 3),
        "archiveMB": round(_archive_bytes(store) / 1_048_576, 3),
        "limits": {"maxEntries": DEFAULT_MAX_ENTRIES, "maxMB": DEFAULT_MAX_MB},
        "byScope": by_scope,
        "pinned": sum(1 for i in items if i["pinned"]),
        "folder": str(store),
    }
