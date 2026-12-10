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
DECAY_BASE = 0.5
REWARD_SLOPE = 0.5
RETRIEVAL_BOOST_SLOPE = 0.1
MAX_WRONG_HALVINGS = 3
EMOTIONAL_MULTIPLIERS = {"neutral": 1.0, "positive": 1.0, "negative": 2.0, "critical": 2.0}
BM25_K1 = 1.5
BM25_B = 0.75
DEFAULT_MAX_ENTRIES = int(os.environ.get("APPFORGE_MEMORY_MAX_ENTRIES") or 500)
DEFAULT_MAX_MB = float(os.environ.get("APPFORGE_MEMORY_MAX_MB") or 5.0)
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


def backup321_config_dir(home_path: Path, env: dict, plat: str) -> Path:
    if env.get("BACKUP321_HOME"):
        return Path(env["BACKUP321_HOME"]).expanduser()
    if plat == "darwin":
        return home_path / "Library" / "Application Support" / "backup321"
    if plat.startswith("win"):
        local_app = env.get("LOCALAPPDATA") or str(home_path / "AppData" / "Local")
        return Path(local_app) / "backup321"
    return home_path / ".config" / "backup321"


def resolve_default_memory_dir(
    home: Path | None = None,
    env: dict | None = None,
    platform_name: str | None = None,
) -> Path:
    """Resolves the shared memory folder: env override > backup321 common/agentic-memory > repo store."""
    env = os.environ if env is None else env
    home_path = (home or Path.home()).resolve()
    plat = platform_name or sys.platform

    if env.get("APPFORGE_MEMORY_DIR"):
        return Path(env["APPFORGE_MEMORY_DIR"]).expanduser().resolve()
    if env.get("BACKUP321_COMMON_DIR"):
        return (Path(env["BACKUP321_COMMON_DIR"]).expanduser() / "agentic-memory").resolve()

    cfg_file = backup321_config_dir(home_path, env, plat) / "config.json"
    local_root = home_path / "backup321"
    if cfg_file.is_file():
        try:
            raw_root = json.loads(cfg_file.read_text(encoding="utf-8")).get("localRoot")
            if isinstance(raw_root, str) and raw_root.strip():
                s = raw_root.strip()
                if s == "~":
                    local_root = home_path
                elif s.startswith(("~/", "~\\")):
                    local_root = home_path / s[2:]
                else:
                    local_root = Path(s)
        except Exception:
            pass

    common_dir = local_root / "common"
    if common_dir.is_dir():
        return (common_dir / "agentic-memory").resolve()
    return (REPO / "memory-engine" / "store").resolve()


def resolve_store(arg: str | None) -> Path:
    return Path(arg).expanduser().resolve() if arg else resolve_default_memory_dir()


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


def parse_iso(ts: str | None) -> datetime.datetime | None:
    if not ts or not isinstance(ts, str):
        return None
    try:
        s = ts.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.datetime.fromisoformat(s)
        return dt.replace(tzinfo=datetime.timezone.utc) if dt.tzinfo is None else dt
    except ValueError:
        return None


def tokenize(text: str) -> list[str]:
    cleaned = re.sub(r"[^\w\s]", " ", (text or "").lower())
    return [t for t in cleaned.split() if len(t) > 1]


def text_overlap(a: str, b: str) -> float:
    sa, sb = set(tokenize(a)), set(tokenize(b))
    if not sa and not sb:
        sa_s, sb_s = (a or "").strip().lower(), (b or "").strip().lower()
        return 1.0 if sa_s == sb_s else 0.0
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def calculate_strength(meta: dict, now: datetime.datetime | None = None) -> float:
    """Matches hippo-memory calculateStrength: exponential decay * retrieval boost * emotional multiplier * wrongPenalty."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    pos = int(meta.get("outcome_positive") or 0)
    neg = int(meta.get("outcome_negative") or 0)
    net_wrong = max(0, neg - pos)
    wrong_penalty = DECAY_BASE ** min(net_wrong, MAX_WRONG_HALVINGS)
    if meta.get("pinned"):
        return wrong_penalty

    last_dt = parse_iso(meta.get("last_retrieved")) or parse_iso(meta.get("created"))
    if last_dt is None:
        raw = meta.get("strength", 1.0)
        return float(raw) if isinstance(raw, (int, float)) else 1.0

    days_since = max(0.0, (now - last_dt).total_seconds() / 86400.0)
    reward_factor = 1.0 if (pos == 0 and neg == 0) else 1.0 + REWARD_SLOPE * ((pos - neg) / (pos + neg + 1))
    raw_hl = meta.get("half_life_days")
    eff_hl = (365.0 if raw_hl is None else float(raw_hl)) * reward_factor
    if eff_hl <= 0:
        return 0.0
    decay = DECAY_BASE ** (days_since / eff_hl)
    uses = max(0, int(meta.get("retrieval_count") or 0))
    retrieval_boost = 1.0 if net_wrong > 0 else (1.0 + RETRIEVAL_BOOST_SLOPE * math.log2(uses + 1))
    emo = EMOTIONAL_MULTIPLIERS.get(str(meta.get("emotional_valence") or "neutral"), 1.0)
    clamped = min(1.0, max(0.0, decay * retrieval_boost * emo))
    return clamped * wrong_penalty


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
                try:
                    meta, text = parse_md(f)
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
                    "id": full_id, "hippo_id": hippo_id, "scope": sc, "project_key": pk,
                    "project": project_name(store, pk) if pk else None,
                    "kind": kind, "title": title, "body": body,
                    "tags": [t for t in tags if t != kind], "all_tags": tags,
                    "strength": round(float(strength), 2),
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
    query_terms = tokenize(args.query)
    items = load_entries(store, args.scope, args.project)
    scored: list[tuple[float, dict]] = []
    if query_terms:
        docs = [tokenize(" ".join([it["title"], it["body"], *it["all_tags"]])) for it in items]
        n_docs = len(docs)
        avg_len = (sum(len(d) for d in docs) / n_docs) if n_docs else 1.0
        if avg_len <= 0:
            avg_len = 1.0
        df: dict[str, int] = {}
        for doc in docs:
            for term in set(doc):
                df[term] = df.get(term, 0) + 1
        for it, doc in zip(items, docs):
            doc_len = len(doc)
            tf: dict[str, int] = {}
            for t in doc:
                tf[t] = tf.get(t, 0) + 1
            bm25 = 0.0
            for term in query_terms:
                f = tf.get(term, 0)
                if f == 0:
                    continue
                df_t = df.get(term, 0)
                idf = math.log((n_docs - df_t + 0.5) / (df_t + 0.5) + 1)
                denom = f + BM25_K1 * (1 - BM25_B + BM25_B * (doc_len / avg_len))
                bm25 += idf * ((f * (BM25_K1 + 1)) / denom)
            if bm25 > 0:
                score = bm25 * (0.5 + 0.5 * it["strength"])
                scored.append((score, it))
    else:
        q = args.query.strip().lower()
        for it in items:
            hay = " ".join([it["title"], it["body"], *it["all_tags"]]).lower()
            if q and q in hay:
                scored.append((1.0 * (0.5 + 0.5 * it["strength"]), it))
    scored.sort(key=lambda x: (-x[0], -x[1]["strength"], x[1]["title"]))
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


def archive_entry(store: Path, it: dict) -> Path:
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


def enforce_limits(store: Path, protect_ids: set[str] | None = None,
                   max_entries: int = DEFAULT_MAX_ENTRIES, max_mb: float = DEFAULT_MAX_MB,
                   keep_archive: bool = True) -> list[dict]:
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
    meta = dict(it["meta"])
    key = "outcome_positive" if positive else "outcome_negative"
    meta[key] = int(meta.get(key) or 0) + 1
    meta["last_retrieved"] = now_iso()
    meta["retrieval_count"] = int(meta.get("retrieval_count") or 0) + 1
    meta["strength"] = round(calculate_strength(meta), 2)
    write_lf(Path(it["path"]), dump_md(meta, it["title"], it["body"]))
    invalidate_db(Path(it["root"]))
    return meta


def cmd_write(store: Path, args) -> None:
    title = clean_title(args.title)
    body = args.body.strip()
    check_secrets(f"{title}\n{body}")
    scope = args.scope or ("global" if args.kind in DEFAULT_GLOBAL_KINDS else "project")
    if scope == "project" and not args.project:
        sys.exit("--project is required when scope is project")
    root = store / "global" if scope == "global" else validate_project_key(store, args.project)
    if scope == "project":
        ensure_project(store, args.project)

    new_content = f"{title}\n\n{body}".strip() if body else title
    if not getattr(args, "force", False) and root.is_dir():
        for twin in load_entries(store, scope=scope, project_key=args.project if scope == "project" else None):
            twin_content = f"{twin['title']}\n\n{twin['body']}".strip() if twin["body"] else twin["title"]
            if text_overlap(twin_content, new_content) >= 0.85:
                strengthen_entry(twin, positive=True)
                write_index(store)
                print(twin["id"])
                print(f"merged with duplicate memory {twin['id']}", file=sys.stderr)
                return

    hippo_id = f"mem_{uuid.uuid4().hex[:12]}"
    extra = [t.strip().lower() for t in (args.tags or "").split(",") if t.strip()]
    tags = list(dict.fromkeys([args.kind, *extra]))
    meta = default_meta(hippo_id, tags, bool(args.pinned), now_iso())
    path = root / "episodic" / f"{hippo_id}.md"
    write_lf(path, dump_md(meta, title, body))
    invalidate_db(root)
    full_id = f"global:{hippo_id}" if scope == "global" else f"project:{args.project}:{hippo_id}"
    enforce_limits(store, protect_ids={full_id})
    write_index(store)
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
    strengthen_entry(it, positive=bool(args.helpful))
    write_index(store)
    print(it["id"])


def cmd_consolidate(store: Path, args) -> None:
    items = load_entries(store)
    groups: dict[tuple[str, str | None], list[dict]] = {}
    for it in items:
        groups.setdefault((it["scope"], it["project_key"]), []).append(it)

    merged: list[dict] = []
    for _, lst in groups.items():
        gone: set[str] = set()
        for i in range(len(lst)):
            for j in range(i + 1, len(lst)):
                a, b = lst[i], lst[j]
                if a["id"] in gone or b["id"] in gone:
                    continue
                ca = f"{a['title']}\n\n{a['body']}".strip() if a["body"] else a["title"]
                cb = f"{b['title']}\n\n{b['body']}".strip() if b["body"] else b["title"]
                if text_overlap(ca, cb) < 0.85:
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

    evicted = enforce_limits(store, max_entries=args.max_entries, max_mb=args.max_mb)
    write_index(store)
    out = {"merged": merged, "evicted": evicted}
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        print(f"merged {len(merged)}, evicted {len(evicted)}")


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


def merge_stats_file(base: Path, conflict: Path) -> None:
    def load_json_dict(p: Path) -> dict:
        if not p.is_file():
            return {}
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except ValueError:
            return {}

    a, b = load_json_dict(base), load_json_dict(conflict)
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
    safe_name = re.sub(r"\.conflict", ".quarantined", conflict.name, count=1)
    dest = store / "archive" / "unparsed-conflicts" / safe_name
    dest.parent.mkdir(parents=True, exist_ok=True)
    conflict.replace(dest)


def merge_conflict_memory(store: Path, base: Path, conflict: Path) -> str:
    try:
        meta_c, text_c = parse_md(conflict)
    except ValueError:
        quarantine_conflict(store, conflict)
        return "unparsed"

    lines_c = text_c.splitlines()
    title_c = lines_c[0].strip() if lines_c else base.stem
    body_c = "\n".join(lines_c[1:]).strip()
    root = conflict.parent.parent

    if not base.exists():
        write_lf(base, dump_md(meta_c, title_c, body_c))
        conflict.unlink(missing_ok=True)
        invalidate_db(root)
        return "promoted"

    try:
        meta_b, text_b = parse_md(base)
    except ValueError:
        write_lf(base, dump_md(meta_c, title_c, body_c))
        conflict.unlink(missing_ok=True)
        invalidate_db(root)
        return "promoted"

    if text_overlap(text_b, text_c) >= 0.85:
        lines_b = text_b.splitlines()
        title_b = lines_b[0].strip() if lines_b else base.stem
        body_b = "\n".join(lines_b[1:]).strip()
        lr_b = str(meta_b.get("last_retrieved") or "")
        lr_c = str(meta_c.get("last_retrieved") or "")
        cr_b = str(meta_b.get("created") or "")
        cr_c = str(meta_c.get("created") or "")
        merged_meta = dict(meta_b)
        merged_meta["pinned"] = bool(meta_b.get("pinned")) or bool(meta_c.get("pinned"))
        merged_meta["retrieval_count"] = max(int(meta_b.get("retrieval_count") or 0), int(meta_c.get("retrieval_count") or 0))
        merged_meta["outcome_positive"] = max(int(meta_b.get("outcome_positive") or 0), int(meta_c.get("outcome_positive") or 0))
        merged_meta["outcome_negative"] = max(int(meta_b.get("outcome_negative") or 0), int(meta_c.get("outcome_negative") or 0))
        merged_meta["tags"] = list(dict.fromkeys([*(meta_b.get("tags") or []), *(meta_c.get("tags") or [])]))
        if lr_c > lr_b:
            merged_meta["last_retrieved"] = lr_c
        if cr_c and (not cr_b or cr_c < cr_b):
            merged_meta["created"] = cr_c
        merged_meta["strength"] = round(calculate_strength(merged_meta), 2)
        keep_c = len(text_c) > len(text_b) or (len(text_c) == len(text_b) and lr_c > lr_b)
        write_lf(base, dump_md(merged_meta, title_c if keep_c else title_b, body_c if keep_c else body_b))
        conflict.unlink(missing_ok=True)
        invalidate_db(root)
        return "merged"

    new_id = f"mem_{uuid.uuid4().hex[:12]}"
    meta_c = dict(meta_c)
    meta_c["id"] = new_id
    write_lf(conflict.parent / f"{new_id}.md", dump_md(meta_c, title_c, body_c))
    conflict.unlink(missing_ok=True)
    invalidate_db(root)
    return "distinct"


def sync_store(store: Path) -> dict:
    """Reconciles backup321 *.conflict* files without losing distinct edits, invalidates stale DBs, refreshes INDEX.md."""
    counts = {"reconciled": 0, "merged": 0, "distinct": 0, "promoted": 0, "dropped": 0, "invalidated_dbs": 0, "reindexed": False}
    if not store.is_dir():
        return counts

    quarantine_dir = (store / "archive" / "unparsed-conflicts").resolve()
    conflicts = sorted(
        p for p in store.rglob("*.conflict*")
        if p.is_file() and quarantine_dir not in p.resolve().parents
    )
    for cpath in conflicts:
        m = re.match(r"^(.+)\.conflict[^/]*$", cpath.name)
        if not m:
            continue
        base = cpath.with_name(m.group(1))
        bname = base.name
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
            if not base.is_file():
                cpath.replace(base)
                counts["promoted"] += 1
            else:
                try:
                    a = json.loads(base.read_text(encoding="utf-8"))
                    b = json.loads(cpath.read_text(encoding="utf-8"))
                    for k, v in b.items():
                        if not a.get(k) and v:
                            a[k] = v
                    write_lf(base, json.dumps(a, indent=2) + "\n")
                except Exception:
                    pass
                cpath.unlink(missing_ok=True)
        elif re.fullmatch(r"mem_.+\.md", bname):
            res = merge_conflict_memory(store, base, cpath)
            if res in counts:
                counts[res] += 1
        elif cpath.parent.name == "archive" and bname.endswith(".md"):
            if not base.is_file():
                cpath.replace(base)
                counts["promoted"] += 1
            else:
                base_txt = base.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
                conf_txt = cpath.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
                existing_headings = {ln.strip() for ln in base_txt.splitlines() if ln.startswith("## ")}
                secs = re.split(r"(?=^## )", conf_txt, flags=re.M)
                new_secs = []
                for s in secs:
                    if s.startswith("## "):
                        hd = s.splitlines()[0].strip()
                        if hd not in existing_headings:
                            existing_headings.add(hd)
                            new_secs.append(s.strip())
                if new_secs:
                    sep = "" if base_txt.endswith("\n\n") else ("\n" if base_txt.endswith("\n") else "\n\n")
                    write_lf(base, base_txt + sep + "\n\n".join(new_secs) + "\n")
                cpath.unlink(missing_ok=True)
                counts["merged"] += 1
        else:
            if not base.exists():
                cpath.replace(base)
                counts["promoted"] += 1
            else:
                quarantine_conflict(store, cpath)
        counts["reconciled"] += 1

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
            if db.is_file() and root_md > db.stat().st_mtime:
                db.unlink(missing_ok=True)
                counts["invalidated_dbs"] += 1

    idx = store / "INDEX.md"
    if counts["reconciled"] or not idx.is_file() or (newest_md and newest_md > idx.stat().st_mtime):
        write_index(store)
        counts["reindexed"] = True
    return counts


def cmd_sync(store: Path, args) -> None:
    res = sync_store(store)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"reconciled {res['reconciled']} conflicts; reindexed={res['reindexed']}")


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

    sub.add_parser("reindex", parents=[common])

    args = ap.parse_args()
    store = resolve_store(args.store)
    handlers = {
        "list": cmd_list, "recall": cmd_recall, "read": cmd_read, "write": cmd_write,
        "update": cmd_update, "feedback": cmd_feedback, "forget": cmd_forget, "stats": cmd_stats,
        "consolidate": cmd_consolidate, "sync": cmd_sync,
        "reindex": lambda s, _: write_index(s),
    }
    handlers[args.cmd](store, args)


if __name__ == "__main__":
    main()
