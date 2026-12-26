"""Precision-gated Just-In-Time (JIT) memory recall and debounced retrieval-hit tracking."""
from __future__ import annotations

import json
import math
import os
import re
import tempfile
from pathlib import Path

from agentic.common import write_lf
from agentic.memory.paths import invalidate_db, now_iso
from agentic.memory.scoring import BM25_B, BM25_K1, calculate_strength, tokenize
from agentic.memory.store import load_entries, write_index
from agentic.security import has_secret
from agentic.yaml_frontmatter import dump_memory_md

STOPWORDS = frozenset({
    # English conversational / coding filler
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "have", "has", "had",
    "not", "but", "you", "your", "can", "could", "would", "should", "will", "just", "now", "how",
    "what", "when", "where", "why", "who", "which", "into", "onto", "over", "under", "about", "after",
    "before", "between", "through", "during", "then", "than", "also", "only", "some", "more", "most",
    "very", "too", "its", "our", "out", "all", "any", "one", "two", "use", "using", "used", "make",
    "made", "need", "needs", "want", "let", "lets", "run", "running", "fix", "fixed", "add", "added",
    "edit", "change", "changed", "update", "updated", "remove", "delete", "check", "show", "tell",
    "help", "please", "thanks", "thank", "yes", "nope", "okay", "sure", "good", "great", "fine",
    "file", "files", "code", "line", "lines", "repo", "project", "work", "working", "done", "test",
    "tests", "testing", "commit", "push", "pull", "git", "branch", "diff", "status", "error", "errors",
    "issue", "bug", "task", "step", "steps", "try", "tried", "see", "look", "find", "list", "get",
    "set", "new", "old", "same", "next", "last", "here", "there", "them", "they", "their", "been",
    "being", "does", "did", "doing", "dont", "cant", "wont", "isnt", "arent", "like", "give", "keep",
    "create", "created", "write", "written", "read", "rename", "move", "open", "close", "start", "stop",
    "format", "clean", "cleanly", "json", "string", "dict", "value", "values", "function", "variable",
    "explain", "returns", "return", "button", "color", "background", "typo", "helper", "unused",
    "complexity", "output", "input", "result", "results", "data", "text", "name", "type", "mode",
    # Polish conversational / coding filler
    "czy", "jak", "nie", "tak", "ale", "oraz", "lub", "dla", "bez", "pod", "nad", "przy", "przez",
    "jest", "są", "być", "był", "była", "było", "może", "można", "zrób", "pokaż", "sprawdź", "dodaj",
    "zmień", "usuń", "napraw", "proszę", "dzięki", "plik", "pliki", "kod", "tutaj", "teraz", "jeszcze",
    "już", "tylko", "też", "bardzo", "wszystko", "coś", "gdzie", "kiedy", "dlaczego", "ten", "tej", "tym",
})

_TECH_TOKEN_RE = re.compile(r"[-_./\d]")
_RAW_TOKEN_RE = re.compile(r"[A-Za-z0-9_./:-]+")


def matching_project_keys(store: Path, cwd: str) -> set[str]:
    """Returns project directory keys in `store/projects/` matching `cwd`."""
    keys: set[str] = set()
    proj_dir = store / "projects"
    if not proj_dir.is_dir() or not cwd:
        return keys
    try:
        abs_cwd = os.path.normcase(os.path.realpath(cwd))
        base = os.path.basename(abs_cwd).lower()
    except OSError:
        return keys
    for p in proj_dir.iterdir():
        if not p.is_dir():
            continue
        meta_file = p / "PROJECT.json"
        if meta_file.is_file():
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                pdir = meta.get("dir")
                if pdir and os.path.normcase(os.path.realpath(pdir)) == abs_cwd:
                    keys.add(p.name)
                    continue
                if base and (str(meta.get("name") or "").lower() == base or p.name.lower() == base):
                    keys.add(p.name)
                    continue
            except Exception:
                pass
        if base and p.name.lower() == base:
            keys.add(p.name)
    return keys


def _meaningful_query_tokens(query: str) -> tuple[list[str], set[str]]:
    """Extracts deduplicated non-stopword tokens and tracks which raw tokens look technical."""
    raw_tech: set[str] = set()
    for raw in _RAW_TOKEN_RE.findall(query or ""):
        low = raw.lower().strip("._-:/")
        if len(low) >= 3 and _TECH_TOKEN_RE.search(low):
            for part in tokenize(low):
                if part not in STOPWORDS:
                    raw_tech.add(part)
            if len(low) >= 3:
                raw_tech.add(low)

    seen: set[str] = set()
    tokens: list[str] = []
    for tok in tokenize(query):
        if len(tok) < 3 or tok in STOPWORDS or tok in seen:
            continue
        seen.add(tok)
        tokens.append(tok)
    return tokens, raw_tech


def _truncate_body(body: str, max_chars: int) -> str:
    flat = " ".join((body or "").split())
    if max_chars <= 0 or len(flat) <= max_chars:
        return flat
    cut = flat[: max_chars - 3].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return (cut or flat[: max_chars - 3]) + "..."


def _load_filtered_candidates(
    store: Path,
    cwd: str,
    exclude_ids: set[str] | frozenset[str] | tuple[str, ...],
    kinds: tuple[str, ...] | None,
) -> list[dict]:
    excluded = set(exclude_ids)
    items = load_entries(store, scope="global")
    for pk in sorted(matching_project_keys(store, cwd)):
        items.extend(load_entries(store, scope="project", project_key=pk))
    return [
        it for it in items
        if it["id"] not in excluded
        and it["hippo_id"] not in excluded
        and (kinds is None or it["kind"] in kinds)
        and not (has_secret(it["title"]) or has_secret(it["body"]))
    ]


def _score_candidate_bm25(
    it: dict,
    doc: list[str],
    tt_set: set[str],
    q_tokens: list[str],
    tech_tokens: set[str],
    df: dict[str, int],
    n_docs: int,
    avg_len: float,
    rare_cutoff: int,
) -> float | None:
    doc_len = len(doc)
    tf: dict[str, int] = {}
    for t in doc:
        tf[t] = tf.get(t, 0) + 1
    bm25 = 0.0
    matched_terms: list[str] = []
    matched_title_terms: list[str] = []
    for term in q_tokens:
        f = tf.get(term, 0)
        if f == 0:
            continue
        matched_terms.append(term)
        if term in tt_set:
            matched_title_terms.append(term)
        df_t = df.get(term, 0)
        idf = math.log((n_docs - df_t + 0.5) / (df_t + 0.5) + 1)
        denom = f + BM25_K1 * (1 - BM25_B + BM25_B * (doc_len / avg_len))
        bm25 += idf * ((f * (BM25_K1 + 1)) / denom)
    if not matched_terms:
        return None
    # Precision gate: require >=2 distinct hits OR 1 rare/technical term in title/tags.
    idf_scale = min(1.0, math.log(n_docs + 1.5) / math.log(20.0))
    strong_multi = len(matched_terms) >= 2 and bm25 >= 2.0 * idf_scale
    strong_single = any(
        t in tech_tokens or (len(t) >= 6 and df.get(t, 999) <= rare_cutoff)
        for t in matched_title_terms
    ) and bm25 >= 2.6 * idf_scale
    if not (strong_multi or strong_single):
        return None
    return bm25 * (0.5 + 0.5 * it["strength"]) * (1.25 if it["scope"] == "project" else 1.0)


def jit_recall(
    store: Path,
    query: str,
    cwd: str = "",
    *,
    exclude_ids: set[str] | frozenset[str] | tuple[str, ...] = (),
    kinds: tuple[str, ...] | None = None,
    limit: int = 2,
    max_body_chars: int = 220,
) -> list[dict]:
    """Returns up to `limit` high-precision memory matches for `query`, or [] for 0-token silence."""
    if not store.is_dir() or not (query or "").strip() or limit <= 0:
        return []
    q_tokens, tech_tokens = _meaningful_query_tokens(query)
    if not q_tokens:
        return []
    candidates = _load_filtered_candidates(store, cwd, exclude_ids, kinds)
    if not candidates:
        return []

    docs = [tokenize(" ".join([it["title"], it["body"], *it["all_tags"]])) for it in candidates]
    title_tag_sets = [set(tokenize(" ".join([it["title"], *it["all_tags"]]))) for it in candidates]
    n_docs = len(docs)
    avg_len = max(1.0, sum(len(d) for d in docs) / n_docs) if n_docs else 1.0
    df: dict[str, int] = {}
    for doc in docs:
        for term in set(doc):
            df[term] = df.get(term, 0) + 1
    rare_cutoff = max(3, n_docs // 10)

    scored: list[tuple[float, dict]] = []
    for it, doc, tt_set in zip(candidates, docs, title_tag_sets):
        val = _score_candidate_bm25(it, doc, tt_set, q_tokens, tech_tokens, df, n_docs, avg_len, rare_cutoff)
        if val is not None:
            scored.append((val, it))
    scored.sort(key=lambda x: (-x[0], -x[1]["strength"], x[1]["title"]))
    return [
        {
            "id": it["id"],
            "hippo_id": it["hippo_id"],
            "scope": it["scope"],
            "kind": it["kind"],
            "title": it["title"],
            "body": _truncate_body(it["body"], max_body_chars),
            "strength": it["strength"],
            "score": round(score, 2),
        }
        for score, it in scored[:limit]
    ]


def format_recall_block(entries: list[dict], header: str = "Relevant memory (JIT):") -> str:
    """Formats JIT recall entries as a compact multi-line block with short IDs."""
    if not entries:
        return ""
    lines = [header]
    for it in entries:
        body = f": {it['body']}" if it.get("body") else ""
        lines.append(f"- [{it['kind']}] {it['title']} ({it['hippo_id']}){body}")
    return "\n".join(lines)


def _hits_file(state_file: Path | None = None) -> Path:
    if state_file is not None:
        return state_file
    override = os.environ.get("AGENTIC_RECALL_HITS_FILE", "").strip()
    if override:
        return Path(override)
    state_root = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state")) / "agentic-context"
    try:
        state_root.mkdir(parents=True, exist_ok=True)
        return state_root / "pending-recall-hits.json"
    except OSError:
        return Path(tempfile.gettempdir()) / "agentic-pending-recall-hits.json"


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=".rh-", delete=False) as tf:
        json.dump(data, tf)
        tmp_name = tf.name
    os.replace(tmp_name, path)


def record_recall_hits(store: Path, entry_ids: list[str] | tuple[str, ...], state_file: Path | None = None) -> int:
    """Debounces recall/read hits into an external state file without mutating the memory store mid-turn."""
    if os.environ.get("AGENTIC_DISABLE_RECALL_TRACKING") == "1" or not entry_ids:
        return 0
    try:
        hf = _hits_file(state_file)
        data = json.loads(hf.read_text(encoding="utf-8")) if hf.is_file() else {}
        if not isinstance(data, dict):
            data = {}
        store_key = store.resolve().as_posix()
        bucket = data.get(store_key)
        if not isinstance(bucket, dict):
            bucket = {}
        ts = now_iso()
        added = 0
        for eid in entry_ids:
            if not eid:
                continue
            bucket[str(eid)] = ts
            added += 1
        if added:
            data[store_key] = bucket
            _atomic_write_json(hf, data)
        return added
    except Exception:
        return 0


def flush_recall_hits(store: Path, state_file: Path | None = None) -> int:
    """Flushes debounced retrieval hits for `store`, updating retrieval_count, last_retrieved, strength, and INDEX.md."""
    if not store.is_dir():
        return 0
    try:
        hf = _hits_file(state_file)
        if not hf.is_file():
            return 0
        data = json.loads(hf.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return 0
        store_key = store.resolve().as_posix()
        pending = data.get(store_key)
        if not isinstance(pending, dict) or not pending:
            return 0
    except Exception:
        return 0

    items = load_entries(store)
    by_id = {it["id"]: it for it in items}
    by_hippo = {it["hippo_id"]: it for it in items}
    updated = 0
    touched_roots: set[Path] = set()

    for eid, ts in list(pending.items()):
        it = by_id.get(eid) or by_hippo.get(eid)
        if not it:
            continue
        meta = dict(it["meta"])
        meta["retrieval_count"] = int(meta.get("retrieval_count") or 0) + 1
        meta["last_retrieved"] = str(ts or now_iso())
        meta["strength"] = round(calculate_strength(meta), 2)
        try:
            write_lf(Path(it["path"]), dump_memory_md(meta, it["title"], it["body"]))
            touched_roots.add(Path(it["root"]))
            updated += 1
        except OSError:
            continue

    if updated:
        for root in touched_roots:
            invalidate_db(root)
        write_index(store)

    try:
        data.pop(store_key, None)
        _atomic_write_json(hf, data)
    except Exception:
        pass
    return updated
