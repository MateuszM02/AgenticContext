"""Read-only memory store auditor: near-duplicates, stale entries, and missing repo path refs."""
from __future__ import annotations

import datetime
import re
from pathlib import Path

from agentic.memory.scoring import parse_iso, text_overlap
from agentic.memory.store import load_entries

_REPO_PATH_RE = re.compile(r"(?<![A-Za-z0-9_./-])((?:scripts|hooks|agentic|\.github|\.rulesync)/[A-Za-z0-9_./-]+\.[A-Za-z0-9]+)")


def audit_store(
    store: Path,
    *,
    repo_root: Path | None = None,
    dup_threshold: float = 0.65,
    stale_days: int = 180,
    min_strength: float = 0.35,
    now: datetime.datetime | None = None,
) -> dict[str, object]:
    """Audits active memory entries without modifying or deleting anything."""
    ts = now or datetime.datetime.now(datetime.timezone.utc)
    entries = load_entries(store, "all", None)
    texts = [f"{e.get('title', '')} {e.get('body', '')}" for e in entries]

    near_dups: list[dict[str, object]] = []
    for i in range(len(entries)):
        for j in range(i + 1, len(entries)):
            score = text_overlap(texts[i], texts[j])
            if score >= dup_threshold:
                near_dups.append({
                    "a": entries[i]["id"],
                    "b": entries[j]["id"],
                    "title_a": entries[i]["title"],
                    "title_b": entries[j]["title"],
                    "overlap": round(score, 3),
                })
    near_dups.sort(key=lambda x: float(x["overlap"]), reverse=True)  # type: ignore[arg-type]

    stale: list[dict[str, object]] = []
    missing_refs: list[dict[str, object]] = []
    root = repo_root.resolve() if repo_root else None
    for entry, blob in zip(entries, texts):
        strength = float(entry.get("strength") or 0.0)
        rc = int(entry.get("retrieval_count") or 0)
        created = parse_iso(str(entry.get("created") or ""))
        age_days = (ts - created).days if created else 0
        if not entry.get("pinned") and (strength < min_strength or (age_days > stale_days and rc == 0)):
            stale.append({
                "id": entry["id"],
                "title": entry["title"],
                "strength": round(strength, 3),
                "age_days": age_days,
                "retrieval_count": rc,
            })
        if root and root.is_dir():
            for m in _REPO_PATH_RE.finditer(blob):
                rel = m.group(1).rstrip(".,);:")
                if "*" in rel or not (root / rel).exists():
                    if "*" not in rel:
                        missing_refs.append({"id": entry["id"], "title": entry["title"], "path": rel})

    return {
        "entries": len(entries),
        "near_duplicates": near_dups,
        "stale_candidates": stale,
        "missing_path_refs": missing_refs,
    }


def format_audit(report: dict[str, object]) -> str:
    lines = [
        f"Memory audit: {report['entries']} entries | "
        f"{len(report['near_duplicates'])} duplicate pair(s) | "  # type: ignore[arg-type]
        f"{len(report['stale_candidates'])} stale | "  # type: ignore[arg-type]
        f"{len(report['missing_path_refs'])} missing path ref(s)"  # type: ignore[arg-type]
    ]
    for d in report["near_duplicates"][:10]:  # type: ignore[index]
        lines.append(f"  [DUP {d['overlap']}] {d['a']} ({d['title_a']}) <-> {d['b']} ({d['title_b']})")
    for s in report["stale_candidates"][:10]:  # type: ignore[index]
        lines.append(f"  [STALE] {s['id']} strength={s['strength']} age={s['age_days']}d hits={s['retrieval_count']} {s['title']}")
    for r in report["missing_path_refs"][:10]:  # type: ignore[index]
        lines.append(f"  [MISSING] {r['id']} -> {r['path']} ({r['title']})")
    return "\n".join(lines)
