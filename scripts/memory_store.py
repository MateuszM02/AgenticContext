#!/usr/bin/env python3
"""Shared CLI for reading and writing the AppForge/hippo Markdown memory store across Claude Code, Antigravity, Codex, Copilot, and Cursor."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.memory import (  # noqa: E402
    DEFAULT_MAX_ENTRIES,
    DEFAULT_MAX_MB,
    KINDS,
    audit_store,
    bm25_rank,
    calculate_strength,
    compute_stats,
    consolidate_store,
    feedback_entry,
    forget_entry,
    format_audit,
    load_entries,
    locate_id,
    public_item,
    resolve_default_memory_dir,
    resolve_store,
    sync_store,
    text_overlap,
    tokenize,
    update_entry,
    write_entry,
    write_index,
)
from agentic.yaml_frontmatter import dump_memory_md as dump_md  # noqa: E402
from agentic.yaml_frontmatter import parse_memory_md as parse_md  # noqa: E402

__all__ = [
    "calculate_strength",
    "dump_md",
    "load_entries",
    "parse_md",
    "resolve_default_memory_dir",
    "resolve_store",
    "sync_store",
    "text_overlap",
    "tokenize",
    "write_index",
]


def cmd_list(store: Path, args) -> None:
    items = sorted(load_entries(store, args.scope, args.project), key=lambda x: (-x["strength"], x["title"]))[: args.limit]
    if args.json:
        print(json.dumps([public_item(i) for i in items], indent=2))
    else:
        for i in items:
            pin = "; pinned" if i["pinned"] else ""
            where = "global" if i["scope"] == "global" else f"project {i['project']}"
            print(f"- [{i['kind']}] {i['title']}  (id {i['id']}; {where}; strength {i['strength']}{pin})")


def cmd_recall(store: Path, args) -> None:
    items = load_entries(store, args.scope, args.project)
    top = bm25_rank(items, args.query, limit=args.limit)
    if top:
        try:
            from agentic.memory.recall import record_recall_hits

            record_recall_hits(store, [i["id"] for i in top])
        except Exception:
            pass
    if args.json:
        print(json.dumps([public_item(i) for i in top], indent=2))
    else:
        for i in top:
            print(f"- [{i['kind']}] {i['title']} (id {i['id']}; strength {i['strength']})\n  {i['body'][:300]}")


def cmd_read(store: Path, args) -> None:
    it = locate_id(store, args.id)
    try:
        from agentic.memory.recall import record_recall_hits

        record_recall_hits(store, [it["id"]])
    except Exception:
        pass
    if args.json:
        print(json.dumps(public_item(it), indent=2))
    else:
        print(f"[{it['kind']}] {it['title']} ({it['id']})\n\n{it['body']}")


def cmd_write(store: Path, args) -> None:
    entry_id, merged = write_entry(
        store,
        kind=args.kind,
        raw_title=args.title,
        body=args.body,
        tags_raw=args.tags,
        scope=args.scope,
        project=args.project,
        pinned=bool(args.pinned),
        force=bool(getattr(args, "force", False)),
        cwd=Path.cwd(),
    )
    print(entry_id)
    if merged:
        print(f"merged with duplicate memory {entry_id}", file=sys.stderr)


def cmd_update(store: Path, args) -> None:
    entry_id = update_entry(store, args.id, args.title, args.body, args.tags, args.kind, args.pinned)
    print(entry_id)


def cmd_feedback(store: Path, args) -> None:
    print(feedback_entry(store, args.id, helpful=bool(args.helpful)))


def cmd_consolidate(store: Path, args) -> None:
    out = consolidate_store(store, max_entries=args.max_entries, max_mb=args.max_mb)
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        print(f"merged {len(out['merged'])}, evicted {len(out['evicted'])}")


def cmd_forget(store: Path, args) -> None:
    print(forget_entry(store, args.id))


def cmd_stats(store: Path, args) -> None:
    out = compute_stats(store)
    print(json.dumps(out, indent=2) if args.json else f"{out['entries']} entries ({out['textMB']} MB) in {store}")


def cmd_sync(store: Path, args) -> None:
    try:
        from agentic.memory.recall import flush_recall_hits

        flush_recall_hits(store)
    except Exception:
        pass
    res = sync_store(store)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"reconciled {res['reconciled']} conflicts; reindexed={res['reindexed']}")


MEMORY_HELP = """\
Usage: agent-memory [--store DIR] <command> [options]
Shared BM25 + decay Markdown memory store for Claude Code, Antigravity, Codex, Copilot, and Cursor.

  list [--scope all|global|project] [--project NAME] [--limit N] [--json]
                            list memories sorted by strength
  recall <query> [--scope ...] [--project NAME] [--limit N] [--json]
                            search active memories by BM25 relevance + strength
  read <id> [--json]        show full body of one memory entry
  write --kind KIND --title TITLE [--body TEXT] [--tags A,B] [--scope ...] [--project NAME] [--pinned] [--force]
                            create a new memory (merges near-duplicates unless --force)
  update <id> [--title ...] [--body ...] [--tags ...] [--kind KIND] [--pinned true|false]
                            modify an existing memory entry
  feedback <id> <--helpful|--wrong>
                            adjust memory strength based on usefulness
  forget <id>               move an entry to archive (soft delete)
  stats [--json]            show active entry count and store size
  consolidate [--max-entries N] [--max-mb N] [--json]
                            merge near-duplicates and evict weakest entries above caps
  sync [--json]             reconcile backup321 *.conflict* files and rebuild INDEX.md
  reindex                   rebuild INDEX.md without modifying entries

Examples:
  agent-memory list --limit 10
  agent-memory recall "rclone exFAT"
  agent-memory write --kind pitfall --title "exFAT mtime" --body "Use --modify-window 2s"
  agent-memory sync
"""


def main() -> None:
    if len(sys.argv) == 1 or (len(sys.argv) == 2 and sys.argv[1] in ("-h", "--help", "help")):
        print(MEMORY_HELP, end="")
        return
    ap = argparse.ArgumentParser(
        prog="agent-memory",
        description=__doc__.splitlines()[0],
        epilog="Examples:\n  agent-memory list\n  agent-memory recall \"rclone exFAT\"\n  agent-memory sync",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--store", help="override APPFORGE_MEMORY_DIR")
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--store", default=argparse.SUPPRESS)

    p = sub.add_parser("list", parents=[common])
    p.add_argument("--scope", choices=("all", "global", "project"), default="all")
    p.add_argument("--project")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("recall", parents=[common])
    p.add_argument("query")
    p.add_argument("--scope", choices=("all", "global", "project"), default="all")
    p.add_argument("--project")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("read", parents=[common])
    p.add_argument("id")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("write", parents=[common])
    p.add_argument("--kind", choices=KINDS, required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--body", default="")
    p.add_argument("--tags", default="")
    p.add_argument("--scope", choices=("global", "project"))
    p.add_argument("--project")
    p.add_argument("--pinned", action="store_true")
    p.add_argument("--force", action="store_true")

    p = sub.add_parser("update", parents=[common])
    p.add_argument("id")
    p.add_argument("--title")
    p.add_argument("--body")
    p.add_argument("--tags")
    p.add_argument("--kind", choices=KINDS)
    p.add_argument("--pinned", choices=("true", "false"))

    p = sub.add_parser("feedback", parents=[common])
    p.add_argument("id")
    grp = p.add_mutually_exclusive_group(required=True)
    grp.add_argument("--helpful", action="store_true")
    grp.add_argument("--wrong", action="store_true")

    p = sub.add_parser("forget", parents=[common])
    p.add_argument("id")

    p = sub.add_parser("stats", parents=[common])
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("consolidate", parents=[common])
    p.add_argument("--max-entries", type=int, default=DEFAULT_MAX_ENTRIES)
    p.add_argument("--max-mb", type=float, default=DEFAULT_MAX_MB)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("sync", parents=[common])
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("audit", parents=[common])
    p.add_argument("--repo", type=Path, help="repo root to check cited file paths against")
    p.add_argument("--threshold", type=float, default=0.65, help="near-duplicate overlap threshold")
    p.add_argument("--json", action="store_true")

    sub.add_parser("reindex", parents=[common])

    args = ap.parse_args()
    store = resolve_store(args.store)

    def _cmd_audit(s: Path, a) -> None:
        rep = audit_store(s, repo_root=a.repo, dup_threshold=a.threshold)
        print(json.dumps(rep, indent=2) if a.json else format_audit(rep))

    handlers = {
        "list": cmd_list,
        "recall": cmd_recall,
        "read": cmd_read,
        "write": cmd_write,
        "update": cmd_update,
        "feedback": cmd_feedback,
        "forget": cmd_forget,
        "stats": cmd_stats,
        "consolidate": cmd_consolidate,
        "sync": cmd_sync,
        "audit": _cmd_audit,
        "reindex": lambda s, _: write_index(s),
    }
    handlers[args.cmd](store, args)


if __name__ == "__main__":
    main()
