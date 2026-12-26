"""Strength decay, tokenization, similarity overlap, and BM25 ranking for memory entries."""
from __future__ import annotations

import datetime
import math
import re

DECAY_BASE = 0.5
REWARD_SLOPE = 0.5
RETRIEVAL_BOOST_SLOPE = 0.1
MAX_WRONG_HALVINGS = 3
EMOTIONAL_MULTIPLIERS = {"neutral": 1.0, "positive": 1.0, "negative": 2.0, "critical": 2.0}
BM25_K1 = 1.5
BM25_B = 0.75


def parse_iso(ts: str | None) -> datetime.datetime | None:
    """Parses ISO-8601 timestamp string into timezone-aware UTC datetime or None."""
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
    """Lowercases and splits text into alphanumeric tokens of length > 1."""
    cleaned = re.sub(r"[^\w\s]", " ", (text or "").lower())
    return [t for t in cleaned.split() if len(t) > 1]


def token_set_overlap(sa: set[str], sb: set[str], raw_a: str = "", raw_b: str = "") -> float:
    """Computes Jaccard similarity between precomputed token sets (handles empty sets via raw text)."""
    if not sa and not sb:
        sa_s, sb_s = (raw_a or "").strip().lower(), (raw_b or "").strip().lower()
        return 1.0 if sa_s == sb_s else 0.0
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def text_overlap(a: str, b: str) -> float:
    """Computes Jaccard token similarity between two strings (handles empty token sets)."""
    return token_set_overlap(set(tokenize(a)), set(tokenize(b)), a, b)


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


def bm25_rank(items: list[dict], query: str, limit: int | None = None) -> list[dict]:
    """Ranks memory entries against query using BM25 weighted by entry strength."""
    query_terms = tokenize(query)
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
        q = query.strip().lower()
        for it in items:
            hay = " ".join([it["title"], it["body"], *it["all_tags"]]).lower()
            if q and q in hay:
                scored.append((1.0 * (0.5 + 0.5 * it["strength"]), it))
    scored.sort(key=lambda x: (-x[0], -x[1]["strength"], x[1]["title"]))
    top = [it for _, it in scored]
    return top[:limit] if limit is not None else top
