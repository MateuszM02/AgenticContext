#!/usr/bin/env python3
"""Shared CLI for reading and writing the AppForge/hippo Markdown memory store across Claude, Antigravity, and Gemini."""
from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import re
import sys
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
KINDS = ("preference", "lesson", "decision", "fact", "pattern", "pitfall")
DEFAULT_GLOBAL_KINDS = {"preference", "lesson", "pattern", "pitfall"}
SECRETS = (
    (r"sk-ant-(?:api03|admin01)-[\w-]{93}AA", "Anthropic key"),
    (r"gh[pousr]_[0-9A-Za-z]{36}", "GitHub token"),
    (r"github_pat_\w{82}", "GitHub fine-grained token"),
    (r"\b(?:A3T[A-Z0-9]|AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16}\b", "AWS access key"),
    (r"-----BEGIN[ A-Z0-9_-]{0,100}PRIVATE KEY(?: BLOCK)?-----", "private key"),
    (r"\bsk-(?:proj|svcacct|admin)-[\w-]{20,}", "OpenAI key"),
    (r"\bAIza[\w-]{35}\b", "Google API key"),
    (r"\bhf_[A-Za-z]{34}\b", "Hugging Face token"),
    (r"xox[baprs]-[0-9A-Za-z-]{10,}", "Slack token"),
    (r"\b(?:sk|rk)_live_[A-Za-z0-9]{10,99}\b", "Stripe live key"),
)


def now_iso() -> str:
    t = datetime.datetime.now(datetime.timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def write_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))


def check_secrets(text: str) -> None:
    for rx, name in SECRETS:
        if re.search(rx, text or ""):
            sys.exit(f"refused: {name} pattern in memory text; never store secrets in memory")


def resolve_store(arg: str | None) -> Path:
    return Path(arg or os.environ.get("APPFORGE_MEMORY_DIR") or (REPO / "memory-engine" / "store")).resolve()


SCALAR_LOOKALIKE = re.compile(r"^(null|true|false|-?\d+(\.\d+)?)$")
UNESCAPES = {"\\": "\\", '"': '"', "n": "\n", "r": "\r"}


def escape_str(s: str) -> str:
    if re.search(r'[:#\[\]{},\n\r"\']', s) or s.strip() != s or s == "" or SCALAR_LOOKALIKE.match(s):
        escaped = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
        return f'"{escaped}"'
    return s


def unescape_quoted(body: str) -> str:
    return re.sub(r"\\([\s\S])", lambda m: UNESCAPES.get(m.group(1), m.group(0)), body)


def parse_str(raw: str) -> str:
    t = raw.strip()
    return unescape_quoted(t[1:-1]) if len(t) >= 2 and t.startswith('"') and t.endswith('"') else t


def split_inline_list(inner: str) -> list[str]:
    items, start, in_quotes, i, n = [], 0, False, 0, len(inner)
    while i < n:
        ch = inner[i]
        if in_quotes and ch == "\\":
            i += 2
            continue
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == "," and not in_quotes:
            items.append(inner[start:i])
            start = i + 1
        i += 1
    items.append(inner[start:])
    return [parse_str(x) for x in items]


def parse_val(raw: str):
    s = raw.strip()
    if s in ("null", "~", ""):
        return None
    if s == "true":
        return True
    if s == "false":
        return False
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        return split_inline_list(inner) if inner else []
    if len(s) >= 2 and s.startswith('"') and s.endswith('"'):
        return parse_str(s)
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    return s


def fmt_val(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)
    if isinstance(v, list):
        return "[]" if not v else "[" + ", ".join(escape_str(str(x)) for x in v) + "]"
    return escape_str(str(v))


def parse_md(path: Path) -> tuple[dict, str]:
    raw = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    parts = raw.split("---\n", 2)
    if len(parts) != 3:
        raise ValueError(f"invalid frontmatter in {path}")
    meta: dict = {}
    cur_list_key = None
    for line in parts[1].splitlines():
        if cur_list_key and line.startswith("  - "):
            meta[cur_list_key].append(parse_val(line[4:]))
            continue
        cur_list_key = None
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k = k.strip()
        if v.strip() == "":
            meta[k] = []
            cur_list_key = k
        else:
            meta[k] = parse_val(v)
    return meta, parts[2].strip()


def dump_md(meta: dict, title: str, body: str) -> str:
    lines = ["---"]
    for k, v in meta.items():
        lines.append(f"{k}: {fmt_val(v)}")
    lines.append("---")
    text = f"{title}\n\n{body}".strip() if body else title
    return "\n".join(lines) + f"\n\n{text}\n"


def project_name(store: Path, key: str) -> str:
    pfile = store / "projects" / key / "PROJECT.json"
    if pfile.is_file():
        try:
            return json.loads(pfile.read_text(encoding="utf-8")).get("name") or key
        except ValueError:
            pass
    return key


def validate_project_key(store: Path, key: str) -> Path:
    if not key or key in (".", "..") or not re.fullmatch(r"[A-Za-z0-9._-]+", key):
        sys.exit(f"invalid project key: {key!r}")
    projects_dir = (store / "projects").resolve()
    root = (projects_dir / key).resolve()
    if root.parent != projects_dir:
        sys.exit(f"invalid project key: {key!r}")
    return root


def ensure_project(store: Path, key: str) -> None:
    pfile = validate_project_key(store, key) / "PROJECT.json"
    if not pfile.is_file():
        write_lf(pfile, json.dumps({"key": key, "name": key, "dir": None, "remote": None}, indent=2) + "\n")


def invalidate_db(root: Path) -> None:
    for p in root.glob("hippo.db*"):
        if p.is_file():
            p.unlink()


def iter_roots(store: Path):
    g = store / "global"
    if g.is_dir():
        yield "global", None, g
    proj_dir = store / "projects"
    if proj_dir.is_dir():
        for p in sorted(proj_dir.iterdir()):
            if p.is_dir():
                yield "project", p.name, p


def load_entries(store: Path, scope: str = "all", project_key: str | None = None) -> list[dict]:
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
                meta, text = parse_md(f)
                if meta.get("kind") in ("superseded", "archived") or meta.get("superseded_by"):
                    continue
                lines = text.splitlines()
                title = lines[0].strip() if lines else f.stem
                body = "\n".join(lines[1:]).strip()
                tags = list(meta.get("tags") or [])
                kind = next((t for t in tags if t in KINDS), "note")
                hippo_id = str(meta.get("id") or f.stem)
                full_id = f"global:{hippo_id}" if sc == "global" else f"project:{pk}:{hippo_id}"
                strength = meta.get("strength", 1)
                items.append({
                    "id": full_id, "hippo_id": hippo_id, "scope": sc, "project_key": pk,
                    "project": project_name(store, pk) if pk else None,
                    "kind": kind, "title": title, "body": body,
                    "tags": [t for t in tags if t != kind], "all_tags": tags,
                    "strength": round(float(strength), 2) if isinstance(strength, (int, float)) else 1.0,
                    "pinned": bool(meta.get("pinned")), "created": meta.get("created"),
                    "lastUsed": meta.get("last_retrieved"), "uses": int(meta.get("retrieval_count") or 0),
                    "file": f.relative_to(store).as_posix(), "path": str(f), "root": str(root), "meta": meta,
                })
    return items


def locate_id(store: Path, full_id: str) -> dict:
    for item in load_entries(store):
        if item["id"] == full_id or item["hippo_id"] == full_id:
            return item
    sys.exit(f"memory not found: {full_id}")


def write_index(store: Path) -> None:
    items = sorted(load_entries(store), key=lambda x: (-x["strength"], x["title"]))
    groups: dict[str, list[dict]] = {}
    for it in items:
        g = "Global" if it["scope"] == "global" else f"Project: {it['project']}"
        groups.setdefault(g, []).append(it)
    lines = [
        "# AppForge memory index",
        "",
        f"Generated {now_iso()}. {len(items)} active memories (limit 500 entries / 5 MB).",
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


def default_meta(hippo_id: str, tags: list[str], pinned: bool, ts: str) -> dict:
    return {
        "id": hippo_id, "created": ts, "last_retrieved": ts, "retrieval_count": 0, "strength": 1,
        "half_life_days": 365, "layer": "episodic", "tags": tags, "emotional_valence": "neutral",
        "schema_fit": 0.5, "source": "cli", "outcome_score": None, "outcome_positive": 0,
        "outcome_negative": 0, "conflicts_with": [], "pinned": pinned, "confidence": "verified",
        "parents": [], "starred": False, "trace_outcome": None, "source_session_id": None,
        "kind": "distilled", "scope": None, "owner": None, "artifact_ref": None, "valid_from": ts,
        "superseded_by": None, "extracted_from": None, "dag_level": 0, "dag_parent_id": None,
        "origin_project": "",
    }


def public_item(it: dict) -> dict:
    return {k: it[k] for k in ("id", "scope", "project", "kind", "title", "body", "tags",
                                "strength", "pinned", "created", "lastUsed", "uses", "file")}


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
    q_tokens = re.findall(r"[a-z0-9_]+", args.query.lower())
    items = load_entries(store, args.scope, args.project)
    scored = []
    for it in items:
        hay = " ".join([it["title"], it["body"], *it["all_tags"]]).lower()
        h_tokens = set(re.findall(r"[a-z0-9_]+", hay))
        hits = sum(1 for t in q_tokens if t in h_tokens or t in hay)
        if hits:
            score = (hits / max(1, len(q_tokens))) * (1 + math.log1p(it["strength"]))
            scored.append((score, it))
    scored.sort(key=lambda x: -x[0])
    top = [it for _, it in scored[: args.limit]]
    if args.json:
        print(json.dumps([public_item(i) for i in top], indent=2))
    else:
        for i in top:
            print(f"- [{i['kind']}] {i['title']} (id {i['id']}; strength {i['strength']})\n  {i['body'][:300]}")


def cmd_read(store: Path, args) -> None:
    it = locate_id(store, args.id)
    if args.json:
        print(json.dumps(public_item(it), indent=2))
    else:
        print(f"[{it['kind']}] {it['title']} ({it['id']})\n\n{it['body']}")


def clean_title(raw: str) -> str:
    lines = raw.strip().splitlines()
    if not lines or not lines[0].strip():
        sys.exit("title cannot be empty")
    return lines[0].strip()[:200]


def cmd_write(store: Path, args) -> None:
    title = clean_title(args.title)
    check_secrets(f"{title}\n{args.body}")
    scope = args.scope or ("global" if args.kind in DEFAULT_GLOBAL_KINDS else "project")
    if scope == "project" and not args.project:
        sys.exit("--project is required when scope is project")
    root = store / "global" if scope == "global" else validate_project_key(store, args.project)
    if scope == "project":
        ensure_project(store, args.project)
    hippo_id = f"mem_{uuid.uuid4().hex[:12]}"
    extra = [t.strip().lower() for t in (args.tags or "").split(",") if t.strip()]
    tags = list(dict.fromkeys([args.kind, *extra]))
    meta = default_meta(hippo_id, tags, bool(args.pinned), now_iso())
    path = root / "episodic" / f"{hippo_id}.md"
    write_lf(path, dump_md(meta, title, args.body.strip()))
    invalidate_db(root)
    write_index(store)
    full_id = f"global:{hippo_id}" if scope == "global" else f"project:{args.project}:{hippo_id}"
    print(full_id)


def cmd_update(store: Path, args) -> None:
    it = locate_id(store, args.id)
    meta = dict(it["meta"])
    title = clean_title(args.title) if args.title is not None else it["title"]
    body = args.body.strip() if args.body is not None else it["body"]
    check_secrets(f"{title}\n{body}")
    kind = args.kind or it["kind"]
    if kind == "note":
        kind = "fact"
    if args.tags is not None:
        extra = [t.strip().lower() for t in args.tags.split(",") if t.strip()]
    else:
        extra = it["tags"]
    meta["tags"] = list(dict.fromkeys([kind, *extra]))
    if args.pinned is not None:
        meta["pinned"] = args.pinned == "true"
    write_lf(Path(it["path"]), dump_md(meta, title, body))
    invalidate_db(Path(it["root"]))
    write_index(store)
    print(it["id"])


def cmd_feedback(store: Path, args) -> None:
    it = locate_id(store, args.id)
    meta = dict(it["meta"])
    key = "outcome_positive" if args.helpful else "outcome_negative"
    meta[key] = int(meta.get(key) or 0) + 1
    cur = float(meta.get("strength") or 1.0)
    delta = 0.05 if args.helpful else -0.15
    meta["strength"] = round(max(0.05, min(1.0, cur + delta)), 2)
    meta["last_retrieved"] = now_iso()
    meta["retrieval_count"] = int(meta.get("retrieval_count") or 0) + 1
    write_lf(Path(it["path"]), dump_md(meta, it["title"], it["body"]))
    invalidate_db(Path(it["root"]))
    write_index(store)
    print(it["id"])


def cmd_forget(store: Path, args) -> None:
    it = locate_id(store, args.id)
    Path(it["path"]).unlink()
    invalidate_db(Path(it["root"]))
    write_index(store)
    print(it["id"])


def cmd_stats(store: Path, args) -> None:
    items = load_entries(store)
    total_bytes = sum(len(i["title"].encode("utf-8")) + len(i["body"].encode("utf-8")) for i in items)
    by_scope: dict[str, int] = {}
    for i in items:
        k = "global" if i["scope"] == "global" else f"project {i['project']}"
        by_scope[k] = by_scope.get(k, 0) + 1
    out = {
        "entries": len(items),
        "textMB": round(total_bytes / 1_048_576, 3),
        "byScope": by_scope,
        "pinned": sum(1 for i in items if i["pinned"]),
        "folder": str(store),
    }
    print(json.dumps(out, indent=2) if args.json else f"{out['entries']} entries ({out['textMB']} MB) in {store}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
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

    sub.add_parser("reindex", parents=[common])

    args = ap.parse_args()
    store = resolve_store(args.store)
    handlers = {
        "list": cmd_list, "recall": cmd_recall, "read": cmd_read, "write": cmd_write,
        "update": cmd_update, "feedback": cmd_feedback, "forget": cmd_forget, "stats": cmd_stats,
        "reindex": lambda s, _: write_index(s),
    }
    handlers[args.cmd](store, args)


if __name__ == "__main__":
    main()
