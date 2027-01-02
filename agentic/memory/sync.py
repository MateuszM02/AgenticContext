"""Conflict reconciliation for backup321 *.conflict* files across shared memory stores."""
from __future__ import annotations

import json
import re
import sys
import uuid
from pathlib import Path

from agentic.common import write_lf
from agentic.memory.lock import with_memory_lock
from agentic.memory.paths import invalidate_db, iter_roots
from agentic.memory.scoring import calculate_strength, text_overlap
from agentic.memory.store import write_index
from agentic.yaml_frontmatter import dump_memory_md, parse_memory_md


def _load_json_dict(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def merge_stats_file(base: Path, conflict: Path) -> None:
    """Merges counters and consolidation run histories from a conflicted stats.json."""
    a, b = _load_json_dict(base), _load_json_dict(conflict)
    merged = {**a}
    for k, v in b.items():
        if k not in merged or merged[k] is None:
            merged[k] = v
    for int_k in ("total_remembered", "total_recalled", "total_forgotten"):
        merged[int_k] = max(int(a.get(int_k) or 0), int(b.get(int_k) or 0))
    runs: list = []
    seen_runs: set[str] = set()
    for item in [*(a.get("consolidation_runs") or []), *(b.get("consolidation_runs") or [])]:
        sig = json.dumps(item, sort_keys=True, ensure_ascii=False)
        if sig not in seen_runs:
            seen_runs.add(sig)
            runs.append(item)
    if "consolidation_runs" in a or "consolidation_runs" in b:
        merged["consolidation_runs"] = runs
    write_lf(base, json.dumps(merged, indent=2) + "\n")
    conflict.unlink(missing_ok=True)


def quarantine_conflict(store: Path, conflict: Path) -> None:
    """Moves an unparsed or unknown conflict file into archive/unparsed-conflicts/."""
    safe_name = re.sub(r"\.conflict", ".quarantined", conflict.name, count=1)
    dest = store / "archive" / "unparsed-conflicts" / safe_name
    dest.parent.mkdir(parents=True, exist_ok=True)
    conflict.replace(dest)


def _merge_overlapping_memory(
    base: Path,
    conflict: Path,
    meta_b: dict,
    text_b: str,
    meta_c: dict,
    text_c: str,
    title_c: str,
    body_c: str,
    root: Path,
) -> str:
    lines_b = text_b.splitlines()
    title_b = lines_b[0].strip() if lines_b else base.stem
    body_b = "\n".join(lines_b[1:]).strip()
    lr_b, lr_c = str(meta_b.get("last_retrieved") or ""), str(meta_c.get("last_retrieved") or "")
    cr_b, cr_c = str(meta_b.get("created") or ""), str(meta_c.get("created") or "")
    merged_meta = dict(meta_b)
    merged_meta["pinned"] = bool(meta_b.get("pinned")) or bool(meta_c.get("pinned"))
    for k in ("retrieval_count", "outcome_positive", "outcome_negative"):
        merged_meta[k] = max(int(meta_b.get(k) or 0), int(meta_c.get(k) or 0))
    merged_meta["tags"] = list(dict.fromkeys([*(meta_b.get("tags") or []), *(meta_c.get("tags") or [])]))
    if lr_c > lr_b:
        merged_meta["last_retrieved"] = lr_c
    if cr_c and (not cr_b or cr_c < cr_b):
        merged_meta["created"] = cr_c
    merged_meta["strength"] = round(calculate_strength(merged_meta), 2)
    keep_c = len(text_c) > len(text_b) or (len(text_c) == len(text_b) and lr_c > lr_b)
    write_lf(base, dump_memory_md(merged_meta, title_c if keep_c else title_b, body_c if keep_c else body_b))
    conflict.unlink(missing_ok=True)
    invalidate_db(root)
    return "merged"


def merge_conflict_memory(store: Path, base: Path, conflict: Path) -> str:
    """Reconciles a mem_*.md.conflict* file against its base file without dropping distinct content."""
    try:
        meta_c, text_c = parse_memory_md(conflict)
    except ValueError:
        quarantine_conflict(store, conflict)
        return "unparsed"

    lines_c = text_c.splitlines()
    title_c = lines_c[0].strip() if lines_c else base.stem
    body_c = "\n".join(lines_c[1:]).strip()
    root = conflict.parent.parent

    if not base.exists():
        write_lf(base, dump_memory_md(meta_c, title_c, body_c))
        conflict.unlink(missing_ok=True)
        invalidate_db(root)
        return "promoted"

    try:
        meta_b, text_b = parse_memory_md(base)
    except ValueError:
        write_lf(base, dump_memory_md(meta_c, title_c, body_c))
        conflict.unlink(missing_ok=True)
        invalidate_db(root)
        return "promoted"

    if text_overlap(text_b, text_c) >= 0.85:
        return _merge_overlapping_memory(base, conflict, meta_b, text_b, meta_c, text_c, title_c, body_c, root)

    new_id = f"mem_{uuid.uuid4().hex[:12]}"
    meta_c = dict(meta_c)
    meta_c["id"] = new_id
    write_lf(conflict.parent / f"{new_id}.md", dump_memory_md(meta_c, title_c, body_c))
    conflict.unlink(missing_ok=True)
    invalidate_db(root)
    return "distinct"


def merge_project_conflict(base: Path, conflict: Path) -> str:
    """Reconciles a PROJECT.json.conflict* file by filling missing metadata fields."""
    if not base.is_file():
        conflict.replace(base)
        return "promoted"
    try:
        a = _load_json_dict(base)
        b = _load_json_dict(conflict)
        for k, v in b.items():
            if not a.get(k) and v:
                a[k] = v
        write_lf(base, json.dumps(a, indent=2) + "\n")
        conflict.unlink(missing_ok=True)
    except Exception:
        return "error"
    return "merged"


def merge_archive_conflict(base: Path, conflict: Path) -> str:
    """Reconciles an archive/*.md.conflict* file by appending unseen ## sections."""
    if not base.is_file():
        conflict.replace(base)
        return "promoted"
    base_txt = base.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    conf_txt = conflict.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    existing_headings = {ln.strip() for ln in base_txt.splitlines() if ln.startswith("## ")}
    new_secs: list[str] = []
    for sec in re.split(r"(?=^## )", conf_txt, flags=re.M):
        if sec.startswith("## "):
            hd = sec.splitlines()[0].strip()
            if hd not in existing_headings:
                existing_headings.add(hd)
                new_secs.append(sec.strip())
    if new_secs:
        sep = "" if base_txt.endswith("\n\n") else ("\n" if base_txt.endswith("\n") else "\n\n")
        write_lf(base, base_txt + sep + "\n\n".join(new_secs) + "\n")
    conflict.unlink(missing_ok=True)
    return "merged"


def _reconcile_conflict(store: Path, cpath: Path, counts: dict) -> None:
    m = re.match(r"^(.+)\.conflict[^/]*$", cpath.name)
    if not m:
        return
    base = cpath.with_name(m.group(1))
    bname = base.name
    if bname == ".appforge-memory.lock" or bname.startswith(".appforge-memory.lock."):
        cpath.unlink(missing_ok=True)
        return
    if bname == "INDEX.md":
        cpath.unlink(missing_ok=True)
        counts["reindexed"] = True
    elif bname.startswith("hippo.db"):
        cpath.unlink(missing_ok=True)
        invalidate_db(cpath.parent)
        counts["invalidated_dbs"] += 1
    elif bname == "stats.json":
        merge_stats_file(base, cpath)
    elif bname == "PROJECT.json":
        if merge_project_conflict(base, cpath) == "promoted":
            counts["promoted"] += 1
    elif re.fullmatch(r"mem_.+\.md", bname):
        res = merge_conflict_memory(store, base, cpath)
        if res in counts:
            counts[res] += 1
    elif cpath.parent.name == "archive" and bname.endswith(".md"):
        counts[merge_archive_conflict(base, cpath)] += 1
    elif not base.exists():
        cpath.replace(base)
        counts["promoted"] += 1
    else:
        quarantine_conflict(store, cpath)
    counts["reconciled"] += 1


def _invalidate_stale_dbs(store: Path, counts: dict) -> float:
    newest_md = 0.0
    for _, _, root in iter_roots(store):
        root_md = 0.0
        for layer in ("buffer", "episodic", "semantic"):
            ldir = root / layer
            if ldir.is_dir():
                for mf in ldir.glob("mem_*.md"):
                    mt = mf.stat().st_mtime
                    root_md = max(root_md, mt)
                    newest_md = max(newest_md, mt)
        for db in root.glob("hippo.db*"):
            try:
                if db.is_file() and root_md > db.stat().st_mtime:
                    db.unlink(missing_ok=True)
                    counts["invalidated_dbs"] += 1
            except OSError as exc:
                print(f"[memory] warning: could not unlink stale {db}: {exc}", file=sys.stderr)
    return newest_md


def sync_store(store: Path) -> dict:
    """Reconciles backup321 *.conflict* files without losing distinct edits, invalidates stale DBs, refreshes INDEX.md."""
    counts = {"reconciled": 0, "merged": 0, "distinct": 0, "promoted": 0, "invalidated_dbs": 0, "reindexed": False}
    if not store.is_dir():
        return counts

    with with_memory_lock(store):
        quarantine_dir = (store / "archive" / "unparsed-conflicts").resolve()
        conflicts = sorted(
            p for p in store.rglob("*.conflict*")
            if p.is_file() and quarantine_dir not in p.resolve().parents
        )
        for cpath in conflicts:
            _reconcile_conflict(store, cpath, counts)

        newest_md = _invalidate_stale_dbs(store, counts)
        idx = store / "INDEX.md"
        if counts["reconciled"] or not idx.is_file() or (newest_md and newest_md > idx.stat().st_mtime):
            write_index(store)
            counts["reindexed"] = True
    return counts
