"""Offline bilingual (EN/PL) heuristic & stylometric AI-writing detector (stdlib only)."""
from __future__ import annotations

import math
import re
import zlib
from collections import Counter

from agentic.ai_text_patterns import (
    BOLD_BULLET_RE,
    CODE_FENCE_RE,
    CONCRETE_SPECIFIC_RE,
    EN_CLOSER_RE,
    EN_CONTRAST_RE,
    EN_FUNC_WORDS,
    EN_HUMAN_CONTRACTIONS_RE,
    EN_HUMAN_MARKERS_RE,
    EN_LEXICAL_TELLS,
    EN_TRIAD_RE,
    INLINE_CODE_RE,
    PL_CLOSER_RE,
    PL_CONTRAST_RE,
    PL_DIACRITICS,
    PL_FUNC_WORDS,
    PL_HUMAN_MARKERS_RE,
    PL_LEXICAL_TELLS,
    PL_TRIAD_RE,
    SENT_SPLIT_RE,
    WORD_RE,
)

__all__ = [
    "BOLD_BULLET_RE",
    "CODE_FENCE_RE",
    "CONCRETE_SPECIFIC_RE",
    "EN_CLOSER_RE",
    "EN_CONTRAST_RE",
    "EN_FUNC_WORDS",
    "EN_HUMAN_CONTRACTIONS_RE",
    "EN_HUMAN_MARKERS_RE",
    "EN_LEXICAL_TELLS",
    "EN_TRIAD_RE",
    "INLINE_CODE_RE",
    "PL_CLOSER_RE",
    "PL_CONTRAST_RE",
    "PL_DIACRITICS",
    "PL_FUNC_WORDS",
    "PL_HUMAN_MARKERS_RE",
    "PL_LEXICAL_TELLS",
    "PL_TRIAD_RE",
    "SENT_SPLIT_RE",
    "WORD_RE",
    "analyze_text",
    "detect_language",
]


def _strip_code(text: str) -> str:
    return INLINE_CODE_RE.sub(" ", CODE_FENCE_RE.sub(" ", text))


def detect_language(text: str) -> str:
    """Detects whether prose is Polish ('pl') or English ('en')."""
    sample = _strip_code(text)
    if not sample.strip():
        return "en"
    diacritics = len(PL_DIACRITICS.findall(sample))
    words = [w.lower() for w in WORD_RE.findall(sample)]
    pl_hits = sum(1 for w in words if w in PL_FUNC_WORDS)
    en_hits = sum(1 for w in words if w in EN_FUNC_WORDS)
    if diacritics >= 2 or (pl_hits >= 3 and pl_hits >= en_hits):
        return "pl"
    if diacritics >= 1 and pl_hits >= en_hits:
        return "pl"
    return "en"


def _split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in SENT_SPLIT_RE.split(text.strip()) if p.strip()]
    return [p for p in parts if len(WORD_RE.findall(p)) >= 2]


def _mattr(words: list[str], window: int = 40) -> float:
    if not words:
        return 0.0
    if len(words) <= window:
        return len(set(words)) / len(words)
    scores = [len(set(words[i : i + window])) / window for i in range(0, len(words) - window + 1, 5)]
    return sum(scores) / len(scores)


def _repeated_trigram_rate(words: list[str]) -> float:
    if len(words) < 9:
        return 0.0
    grams = [tuple(words[i : i + 3]) for i in range(len(words) - 2)]
    counts = Counter(grams)
    return sum(c - 1 for c in counts.values() if c > 1) / max(1, len(grams))


def _compression_ratio(text: str) -> float:
    norm = re.sub(r"\s+", " ", text.strip().lower()).encode("utf-8")
    return 1.0 if len(norm) < 20 else len(zlib.compress(norm, 9)) / len(norm)


def _compute_prose_stats(prose: str) -> dict:
    raw_words = WORD_RE.findall(prose)
    words_low = [w.lower() for w in raw_words]
    sentences = _split_sentences(prose)
    sent_lengths = [len(WORD_RE.findall(s)) for s in sentences]
    sent_count = len(sentences)
    if sent_count:
        mean_len = sum(sent_lengths) / sent_count
        std_len = math.sqrt(sum((x - mean_len) ** 2 for x in sent_lengths) / sent_count)
        burstiness_cv = (std_len / mean_len) if mean_len > 0 else 0.0
    else:
        mean_len = std_len = burstiness_cv = 0.0
    openers = [ws[0].lower() for s in sentences if (ws := WORD_RE.findall(s))]
    opener_rep = (Counter(openers).most_common(1)[0][1] - 1) / len(openers) if len(openers) >= 4 else 0.0
    return {
        "word_count": len(raw_words),
        "sentences": sentences,
        "sent_count": sent_count,
        "mean_len": mean_len,
        "std_len": std_len,
        "burstiness_cv": burstiness_cv,
        "mattr": _mattr(words_low),
        "trigram_rep": _repeated_trigram_rate(words_low),
        "comp_ratio": _compression_ratio(prose),
        "openers": openers,
        "opener_rep": opener_rep,
        "scale": max(len(raw_words) / 100.0, 0.7),
    }


def _score_lexical_and_structure(prose: str, lang: str, stats: dict, signals: list[dict]) -> tuple[float, int]:
    score = 0.0
    scale = stats["scale"]
    word_count = stats["word_count"]
    sentences = stats["sentences"]

    catalog = PL_LEXICAL_TELLS if lang == "pl" else EN_LEXICAL_TELLS
    lex_hits: list[str] = []
    for pat, label, _hint in catalog:
        found = re.findall(pat, prose, flags=re.I)
        if found:
            lex_hits.extend([label] * len(found))
    if lex_hits:
        pts = min(46.0, round((len(lex_hits) / scale) * 8.5 + len(set(lex_hits)) * 2.5, 1))
        score += pts
        signals.append({
            "id": "lexical_ai_tells",
            "category": "lexical",
            "points": pts,
            "matches": [k for k, _ in Counter(lex_hits).most_common(6)],
            "hint": "Replace stock AI buzzwords/calques with plain, concrete words.",
        })

    contrast_re = PL_CONTRAST_RE if lang == "pl" else EN_CONTRAST_RE
    contrasts = [re.sub(r"\s+", " ", m.group(0))[:80] for m in contrast_re.finditer(prose)]
    if contrasts:
        pts = min(18.0, round(len(contrasts) * 8.0, 1))
        score += pts
        signals.append({
            "id": "not_x_but_y",
            "category": "structure",
            "points": pts,
            "matches": contrasts[:3],
            "hint": "Cut the staged negative half and state the positive point directly.",
        })

    triad_re = PL_TRIAD_RE if lang == "pl" else EN_TRIAD_RE
    triads = [re.sub(r"\s+", " ", m.group(0))[:60] for m in triad_re.finditer(prose)]
    if len(triads) >= 2 or (word_count < 140 and len(triads) == 1):
        pts = min(14.0, round((len(triads) / scale) * 5.0, 1))
        if pts >= 3.0:
            score += pts
            signals.append({
                "id": "forced_triads",
                "category": "rhythm",
                "points": pts,
                "matches": triads[:3],
                "hint": "Break predictable three-item lists; use one, two, or concrete examples.",
            })

    dashes = len(re.findall(r"[—–]", prose))
    dash_rate = (dashes / max(word_count, 1)) * 150.0
    if dashes >= 2 and dash_rate >= 1.8:
        pts = min(12.0, round(min(dashes, 6) * 2.4, 1))
        score += pts
        signals.append({
            "id": "em_dash_overuse",
            "category": "formatting",
            "points": pts,
            "matches": [f"{dashes} dashes ({dash_rate:.1f}/150w)"],
            "hint": "Replace most em-dashes with periods, commas, or parentheses.",
        })

    bold_bullets = [m.group(0).strip()[:60] for m in BOLD_BULLET_RE.finditer(prose)]
    if len(bold_bullets) >= 2:
        pts = min(12.0, round(len(bold_bullets) * 3.0, 1))
        score += pts
        signals.append({
            "id": "bold_label_bullets",
            "category": "formatting",
            "points": pts,
            "matches": bold_bullets[:3],
            "hint": "Turn decorative bold-label lists into plain sentences or short bullets.",
        })

    if sentences and (PL_CLOSER_RE if lang == "pl" else EN_CLOSER_RE).match(sentences[-1].strip()):
        score += 10.0
        signals.append({
            "id": "summary_closer",
            "category": "structure",
            "points": 10.0,
            "matches": [sentences[-1].strip()[:80]],
            "hint": "Cut the moralizing or summarizing last sentence; end on a concrete detail.",
        })
    return score, len(lex_hits)


def _score_cadence_and_repetition(stats: dict, signals: list[dict]) -> float:
    score = 0.0
    sent_count = stats["sent_count"]
    cv = stats["burstiness_cv"]
    mean_len = stats["mean_len"]
    opener_rep = stats["opener_rep"]
    trigram_rep = stats["trigram_rep"]
    comp_ratio = stats["comp_ratio"]

    if sent_count >= 4:
        if cv < 0.28 and mean_len >= 12.0:
            pts = round(min(18.0, (0.28 - cv) * 75.0 + 4.0), 1)
            score += pts
            signals.append({
                "id": "low_burstiness",
                "category": "cadence",
                "points": pts,
                "matches": [f"cv={cv:.2f}, mean={mean_len:.1f}w"],
                "hint": "Mix short punchy sentences (5-8w) with longer ones (20+w).",
            })
        elif cv >= 0.42:
            score -= 8.0
            signals.append({
                "id": "natural_burstiness",
                "category": "human_counter",
                "points": -8.0,
                "matches": [f"cv={cv:.2f}, mean={mean_len:.1f}w"],
                "hint": "Sentence-length variation looks natural.",
            })

    if sent_count >= 4 and opener_rep >= 0.3:
        pts = min(10.0, round(opener_rep * 18.0, 1))
        score += pts
        top_word = Counter(stats["openers"]).most_common(1)[0][0]
        signals.append({
            "id": "repeated_openers",
            "category": "cadence",
            "points": pts,
            "matches": [f"'{top_word}' ({opener_rep:.0%} repeats)"],
            "hint": "Vary how consecutive sentences start.",
        })

    if stats["word_count"] >= 80 and (trigram_rep >= 0.04 or comp_ratio < 0.43):
        pts = min(10.0, round(trigram_rep * 90.0 + (max(0.0, 0.43 - comp_ratio) * 60.0), 1))
        if pts >= 2.0:
            score += pts
            signals.append({
                "id": "high_compressibility",
                "category": "repetition",
                "points": pts,
                "matches": [f"comp={comp_ratio:.2f}, 3gram_rep={trigram_rep:.2f}"],
                "hint": "Trim repeated phrasing and template transitions.",
            })
    return score


def _score_human_counters(prose: str, lang: str, scale: float, lex_count: int, signals: list[dict]) -> float:
    score = 0.0
    if lang == "pl":
        pl_h = PL_HUMAN_MARKERS_RE.findall(prose)
        human_hits = len(pl_h)
        human_matches = [m.lower() for m in pl_h[:4]]
    else:
        en_c = EN_HUMAN_CONTRACTIONS_RE.findall(prose)
        en_h = EN_HUMAN_MARKERS_RE.findall(prose)
        human_hits = len(en_c) + len(en_h)
        human_matches = [m.lower() for m in (en_c[:3] + en_h[:3])]
    if human_hits >= 2:
        ded = -min(12.0, round((human_hits / max(scale, 0.9)) * 2.4, 1))
        score += ded
        signals.append({
            "id": "human_voice_markers",
            "category": "human_counter",
            "points": ded,
            "matches": human_matches[:5],
            "hint": "Concrete/conversational voice markers reduce AI-likeness.",
        })

    specifics = CONCRETE_SPECIFIC_RE.findall(prose)
    if len(specifics) >= 2 and lex_count <= 1:
        ded = -min(8.0, round(len(specifics) * 2.0, 1))
        score += ded
        signals.append({
            "id": "concrete_specifics",
            "category": "human_counter",
            "points": ded,
            "matches": [s.strip() for s in specifics[:4]],
            "hint": "Specific counts, versions, dates, or paths without buzzwords.",
        })
    return score


def analyze_text(text: str, lang: str = "auto") -> dict:
    """Scores EN/PL prose for AI-writing patterns and returns explainable JSON-safe diagnostics."""
    prose = _strip_code(text or "").strip()
    detected_lang = detect_language(prose) if lang == "auto" else lang
    if detected_lang not in ("en", "pl"):
        detected_lang = detect_language(prose)

    stats = _compute_prose_stats(prose)
    signals: list[dict] = []
    lex_score, lex_count = _score_lexical_and_structure(prose, detected_lang, stats, signals)
    cad_score = _score_cadence_and_repetition(stats, signals)
    hum_score = _score_human_counters(prose, detected_lang, stats["scale"], lex_count, signals)

    score = int(max(0, min(100, round(lex_score + cad_score + hum_score))))
    wc = stats["word_count"]
    caveats = ["Heuristic/stylometric estimate — not proof of authorship."]
    if wc == 0:
        caveats.append("Input text is empty after removing code blocks.")
    elif wc < 80:
        caveats.append(f"Short sample ({wc} words < 80); score is noisy — prefer longer prose.")

    signals.sort(key=lambda x: (-abs(x["points"]), x["id"]))
    return {
        "score": score,
        "verdict": "ai-likely" if score >= 60 else "mixed" if score >= 35 else "human",
        "confidence": "low" if wc < 80 else "medium" if wc < 180 else "high",
        "language": detected_lang,
        "word_count": wc,
        "sentence_count": stats["sent_count"],
        "metrics": {
            "mean_sentence_words": round(stats["mean_len"], 2),
            "sentence_std_words": round(stats["std_len"], 2),
            "burstiness_cv": round(stats["burstiness_cv"], 3),
            "mattr": round(stats["mattr"], 3),
            "compression_ratio": round(stats["comp_ratio"], 3),
            "trigram_repeat_rate": round(stats["trigram_rep"], 3),
            "opener_repeat_rate": round(stats["opener_rep"], 3),
            "lexical_tell_count": lex_count,
        },
        "signals": signals,
        "caveats": caveats,
    }
