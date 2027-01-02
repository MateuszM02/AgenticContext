"""Precision-gated Just-In-Time (JIT) memory recall and debounced retrieval-hit tracking."""
from __future__ import annotations

import json
import math
import os
import re
import tempfile
from pathlib import Path

from agentic.common import atomic_write_json as _atomic_write_json, write_lf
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
    # Generic prompt / meta words that dilute relevance on long requests
    "always", "never", "every", "sometimes", "instead", "better", "worse", "figure", "level",
    "limit", "limits", "measure", "example", "examples", "verify", "verified", "apply", "applied",
    "setting", "settings", "request", "naming", "minimal", "shown", "showing", "certain", "above",
    "below", "introduce", "relatively", "nonsense", "increase", "decrease", "couple", "cheap",
    "really", "actually", "seems", "think", "means", "rather", "without", "because", "still",
    "already", "currently", "default", "static", "dynamic", "amount", "number", "count", "small",
    "large", "simple", "basic", "works", "readme", "edits", "changes", "checks", "threshold",
    "relevance", "suboptimal", "yourself", "different", "several", "multiple", "general",
    "specific", "exact", "exactly", "properly", "correctly", "enough", "possible", "needed",
    "required", "following", "current", "existing", "recent", "latest", "review", "carefully",
    "covered", "consistent", "regressions", "cases", "edge", "something", "anything", "nothing",
    "everything", "however", "therefore", "though", "shouldnt", "those", "these", "know", "low",
    "high",
    # Polish conversational / coding filler
    "czy", "jak", "nie", "tak", "ale", "oraz", "lub", "dla", "bez", "pod", "nad", "przy", "przez",
    "jest", "są", "być", "był", "była", "było", "może", "można", "zrób", "pokaż", "sprawdź", "dodaj",
    "zmień", "usuń", "napraw", "proszę", "dzięki", "plik", "pliki", "kod", "tutaj", "teraz", "jeszcze",
    "już", "tylko", "też", "bardzo", "wszystko", "coś", "gdzie", "kiedy", "dlaczego", "ten", "tej", "tym",
})

DEFAULT_JIT_LIMIT = 10
DEFAULT_MIN_SCORE = 8.2
DEFAULT_ERROR_MIN_SCORE = 6.5
DEFAULT_REL_RATIO = 0.45
_REF_MAX_IDF = math.log((40 - 0.5) / 1.5 + 1.0)

_TECH_TOKEN_RE = re.compile(r"[-_./\d]")
_RAW_TOKEN_RE = re.compile(r"[A-Za-z0-9_./:-]+")


def _stem(tok: str) -> str:
    """Lightweight English plural stemmer so hook/hooks never double-count as distinct terms."""
    if len(tok) >= 5 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) >= 5 and tok.endswith("s") and not tok.endswith(("ss", "us", "is")):
        return tok[:-1]
    return tok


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
    """Extracts stem-deduplicated non-stopword tokens and tracks which raw tokens look technical."""
    raw_tech: set[str] = set()
    for raw in _RAW_TOKEN_RE.findall(query or ""):
        low = raw.lower().strip("._-:/")
        if len(low) >= 3 and _TECH_TOKEN_RE.search(low):
            for part in tokenize(low):
                st = _stem(part)
                if part not in STOPWORDS and st not in STOPWORDS:
                    raw_tech.add(part)
                    raw_tech.add(st)
            raw_tech.add(low)

    seen_stems: set[str] = set()
    tokens: list[str] = []
    for tok in tokenize(query):
        st = _stem(tok)
        if len(tok) < 3 or tok in STOPWORDS or st in STOPWORDS or st in seen_stems:
            continue
        seen_stems.add(st)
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


def _adaptive_body_chars(count: int) -> int:
    if count <= 3:
        return 200
    if count <= 6:
        return 140
    return 100


def _score_candidate_bm25(
    it: dict,
    doc_len: int,
    tf: dict[str, int],
    tt_set: set[str],
    q_tokens: list[str],
    tech_tokens: set[str],
    df: dict[str, int],
    n_docs: int,
    avg_len: float,
    rare_cutoff: int,
    idf_scale: float,
    eff_min: float,
) -> float | None:
    bm25 = 0.0
    matched_stems: list[str] = []
    matched_tt: list[str] = []
    for tok in q_tokens:
        st = _stem(tok)
        f = tf.get(st, 0)
        if f == 0:
            continue
        df_t = df.get(st, 0)
        idf = math.log((n_docs - df_t + 0.5) / (df_t + 0.5) + 1)
        denom = f + BM25_K1 * (1 - BM25_B + BM25_B * (doc_len / avg_len))
        term_bm25 = idf * ((f * (BM25_K1 + 1)) / denom)
        if st in tt_set:
            matched_tt.append(st)
            term_bm25 *= 1.35
        matched_stems.append(st)
        bm25 += term_bm25
    if not matched_stems:
        return None
    # Precision gate: multi-term hit (>=1 in title/tags or >=3 overall), or single tech/ultra-rare title/tag hit.
    has_tech_tt = any(st in tech_tokens for st in matched_tt)
    has_ultra_rare_tt = any(len(st) >= 6 and df.get(st, 999) <= min(2, rare_cutoff) for st in matched_tt)
    qualifies = (
        (len(matched_stems) >= 2 and (len(matched_tt) >= 1 or len(matched_stems) >= 3))
        or (len(matched_stems) == 1 and (has_tech_tt or has_ultra_rare_tt))
    )
    if not qualifies:
        return None
    norm_score = (bm25 / idf_scale) * (0.5 + 0.5 * it["strength"]) * (1.2 if it["scope"] == "project" else 1.0)
    if norm_score < eff_min:
        return None
    return norm_score


def jit_recall(
    store: Path,
    query: str,
    cwd: str = "",
    *,
    exclude_ids: set[str] | frozenset[str] | tuple[str, ...] = (),
    kinds: tuple[str, ...] | None = None,
    limit: int = DEFAULT_JIT_LIMIT,
    max_body_chars: int | None = None,
    min_score: float = DEFAULT_MIN_SCORE,
    rel_ratio: float = DEFAULT_REL_RATIO,
) -> list[dict]:
    """Returns 0..`limit` (capped at 10) scale-invariant relevance-gated memory matches for `query`."""
    eff_limit = max(0, min(int(limit), DEFAULT_JIT_LIMIT))
    if not store.is_dir() or not (query or "").strip() or eff_limit <= 0:
        return []
    q_tokens, tech_tokens = _meaningful_query_tokens(query)
    if not q_tokens:
        return []
    candidates = _load_filtered_candidates(store, cwd, exclude_ids, kinds)
    if not candidates:
        return []

    docs = [tokenize(" ".join([it["title"], it["body"], *it["all_tags"]])) for it in candidates]
    tt_docs = [tokenize(" ".join([it["title"], *it["all_tags"]])) for it in candidates]
    n_docs = len(docs)
    avg_len = max(1.0, sum(len(d) for d in docs) / n_docs) if n_docs else 1.0
    df: dict[str, int] = {}
    doc_stem_tfs: list[dict[str, int]] = []
    tt_stem_sets: list[set[str]] = []
    for doc, ttd in zip(docs, tt_docs):
        tf: dict[str, int] = {}
        for t in doc:
            st = _stem(t)
            tf[st] = tf.get(st, 0) + 1
        doc_stem_tfs.append(tf)
        for st in tf:
            df[st] = df.get(st, 0) + 1
        tt_stem_sets.append({_stem(t) for t in ttd})

    max_idf = math.log((max(1, n_docs) - 0.5) / 1.5 + 1.0)
    idf_scale = max(0.05, max_idf / _REF_MAX_IDF)
    rare_cutoff = max(2, n_docs // 15)
    len_mult = 1.0 + max(0, len(q_tokens) - 8) * 0.05
    eff_min = float(min_score) * len_mult

    scored: list[tuple[float, dict]] = []
    for it, doc, tf, tt_set in zip(candidates, docs, doc_stem_tfs, tt_stem_sets):
        val = _score_candidate_bm25(
            it, len(doc), tf, tt_set, q_tokens, tech_tokens, df, n_docs, avg_len, rare_cutoff, idf_scale, eff_min
        )
        if val is not None:
            scored.append((val, it))
    if not scored:
        return []
    scored.sort(key=lambda x: (-x[0], -x[1]["strength"], x[1]["title"]))
    floor = scored[0][0] * float(rel_ratio)
    selected = [(s, it) for s, it in scored if s >= floor][:eff_limit]
    body_cap = _adaptive_body_chars(len(selected)) if max_body_chars is None else max_body_chars
    return [
        {
            "id": it["id"],
            "hippo_id": it["hippo_id"],
            "scope": it["scope"],
            "kind": it["kind"],
            "title": it["title"],
            "body": _truncate_body(it["body"], body_cap),
            "strength": it["strength"],
            "score": round(score, 2),
        }
        for score, it in selected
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


def record_recall_hits(store: Path, entry_ids: list[str] | tuple[str, ...], state_file: Path | None = None) -> int:
    """Debounces recall/read hits into an external state file without mutating the memory store mid-turn."""
    if os.environ.get("AGENTIC_DISABLE_RECALL_TRACKING") == "1" or not entry_ids:
        return 0
    try:
        from agentic.memory.lock import with_file_lock

        hf = _hits_file(state_file)
        with with_file_lock(hf.with_suffix(".lock"), timeout_s=5.0):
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
                _atomic_write_json(hf, data, prefix=".rh-")
            return added
    except Exception:
        return 0


def _read_pending_hits(hf: Path, hits_lock: Path, store_key: str) -> dict:
    from agentic.memory.lock import with_file_lock

    try:
        with with_file_lock(hits_lock, timeout_s=5.0):
            if not hf.is_file():
                return {}
            data = json.loads(hf.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {}
            raw_pending = data.get(store_key)
            return dict(raw_pending) if isinstance(raw_pending, dict) else {}
    except Exception:
        return {}


def _clear_flushed_hits(hf: Path, hits_lock: Path, store_key: str, pending: dict) -> None:
    from agentic.memory.lock import with_file_lock

    try:
        with with_file_lock(hits_lock, timeout_s=5.0):
            if not hf.is_file():
                return
            cur = json.loads(hf.read_text(encoding="utf-8"))
            if not isinstance(cur, dict):
                return
            cur_bucket = cur.get(store_key)
            if not isinstance(cur_bucket, dict):
                return
            for eid, ts in pending.items():
                if cur_bucket.get(eid) == ts:
                    cur_bucket.pop(eid, None)
            if cur_bucket:
                cur[store_key] = cur_bucket
            else:
                cur.pop(store_key, None)
            _atomic_write_json(hf, cur, prefix=".rh-")
    except Exception:
        pass


def flush_recall_hits(store: Path, state_file: Path | None = None) -> int:
    """Flushes debounced retrieval hits for `store`, updating retrieval_count, last_retrieved, strength, and INDEX.md."""
    if not store.is_dir():
        return 0
    from agentic.memory.lock import with_memory_lock

    hf = _hits_file(state_file)
    hits_lock = hf.with_suffix(".lock")
    store_key = store.resolve().as_posix()
    pending = _read_pending_hits(hf, hits_lock, store_key)
    if not pending:
        return 0

    updated = 0
    with with_memory_lock(store):
        items = load_entries(store)
        by_id = {it["id"]: it for it in items}
        by_hippo = {it["hippo_id"]: it for it in items}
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

    _clear_flushed_hits(hf, hits_lock, store_key, pending)
    return updated
