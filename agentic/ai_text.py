"""Offline bilingual (EN/PL) heuristic & stylometric AI-writing detector (stdlib only)."""
from __future__ import annotations

import math
import re
import zlib
from collections import Counter

PL_DIACRITICS = re.compile(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]")
PL_FUNC_WORDS = {
    "się", "jest", "oraz", "który", "która", "które", "których", "przez", "można",
    "warto", "należy", "jednak", "ponieważ", "będzie", "tylko", "także", "również",
    "dla", "jako", "jego", "jej", "ich", "tym", "tego", "tej", "są", "nie", "ale",
    "więc", "czy", "jak", "że", "przy", "nad", "pod", "przed", "bez", "już",
}
EN_FUNC_WORDS = {
    "the", "and", "that", "with", "for", "this", "from", "are", "was", "were",
    "have", "has", "had", "not", "but", "what", "which", "when", "where", "your",
    "their", "they", "them", "will", "would", "could", "should", "into", "about",
    "been", "being", "than", "then", "also", "more", "some", "very", "just",
}

CODE_FENCE_RE = re.compile(r"```.*?```", re.S)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
WORD_RE = re.compile(r"[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]+(?:['’][A-Za-z]+)?")
SENT_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ\"'(\[])|\n{2,}")

# (pattern, label, hint)
EN_LEXICAL_TELLS: tuple[tuple[str, str, str], ...] = (
    (r"\bdelve(?:s|d|ing)?\b", "delve", "Replace with 'look at', 'check', or 'dig into'."),
    (r"\btapestry\b", "tapestry", "Replace with concrete nouns describing the actual parts."),
    (r"\btestament\b", "testament", "State the evidence directly instead of calling it a testament."),
    (r"\bpivotal\b", "pivotal", "Explain why it mattered instead of saying 'pivotal'."),
    (r"\bvibrant\b", "vibrant", "Describe specific details instead of 'vibrant'."),
    (r"\blandscape\b", "landscape", "Name the actual market, field, or stack."),
    (r"\bfoster(?:s|ed|ing)?\b", "foster", "Use a plain verb like 'build', 'encourage', or 'support'."),
    (r"\bunderscore(?:s|d|ing)?\b", "underscore", "Use 'shows' or let the fact speak for itself."),
    (r"\bbeacon\b", "beacon", "Cut the metaphor and state what it does."),
    (r"\brealm\b", "realm", "Replace with 'area', 'field', or drop it."),
    (r"\bnuanced\b", "nuanced", "Spell out the actual tradeoffs instead."),
    (r"\bmultifaceted\b", "multifaceted", "List the concrete aspects instead."),
    (r"\bsynerg(?:y|ies|istic)\b", "synergy", "Describe how the parts actually work together."),
    (r"\bleverag(?:e|es|ed|ing)\b", "leverage", "Replace with 'use'."),
    (r"\bseamlessly\b", "seamlessly", "Cut 'seamlessly' or describe what happens without friction."),
    (r"\bstreamlin(?:e|es|ed|ing)\b", "streamline", "Say what got simpler or faster."),
    (r"\bcomprehensive\b", "comprehensive", "Say what it covers instead of calling it comprehensive."),
    (r"\btransformative\b", "transformative", "Give the measurable change instead of 'transformative'."),
    (r"\brobust\b", "robust", "Specify what failure modes or load it handles."),
    (r"\bembark(?:s|ed|ing)?\b", "embark", "Replace with 'start' or 'begin'."),
    (r"\bever-evolving\b", "ever-evolving", "Replace with a concrete change or cut it."),
    (r"\bgroundbreaking\b", "groundbreaking", "Cut promotional wording; show what is new."),
    (r"\bgame-chang(?:er|ing)\b", "game-changer", "State the concrete impact instead."),
    (r"\bcrucial\b", "crucial", "Explain the consequence if skipped."),
    (r"\bmoreover\b", "moreover", "Cut or use a direct transition."),
    (r"\bfurthermore\b", "furthermore", "Cut or connect ideas naturally."),
    (r"\badditionally\b", "additionally", "Use 'also' or start directly with the point."),
    (r"\bit(?:'s| is) worth noting\b", "it is worth noting", "Delete the throat-clearing opener."),
    (r"\bit(?:'s| is) important to (?:note|remember)\b", "it is important to note", "State the point directly."),
    (r"\bin today's fast-paced\b", "in today's fast-paced", "Delete the generic era opener."),
    (r"\bin an era of\b", "in an era of", "Start with the specific subject."),
    (r"\bin conclusion\b", "in conclusion", "Cut the formulaic closer."),
    (r"\bultimately\b", "ultimately", "Cut unless comparing real outcomes."),
    (r"\ball in all\b", "all in all", "Cut the summary filler."),
    (r"\blet's dive in\b", "let's dive in", "Cut the staged run-up."),
    (r"\bat its core\b", "at its core", "State the core point directly."),
    (r"\bwhen it comes to\b", "when it comes to", "Replace with a direct subject."),
    (r"\bstands as a\b", "stands as a", "Use 'is' or name what it does."),
    (r"\b(?:certainly!|(?:here(?:'s| is) (?:a |the )?(?:revised|updated|polished)|hope this helps)\b)",
     "chatbot wrapper", "Remove chatbot residue."),
    (r"\bunlock(?:s|ed|ing)?\b", "unlock", "Use 'enable', 'allow', or state the outcome."),
    (r"\belevat(?:e|es|ed|ing)\b", "elevate", "Replace with a concrete verb."),
    (r"\bharness(?:es|ed|ing)?\b", "harness", "Replace with 'use'."),
    (r"\bnavigat(?:e|es|ed|ing)\s+the\s+complexit", "navigate the complexity", "Say what problem you handle."),
    (r"\bcutting-edge\b", "cutting-edge", "Name the actual version, method, or benchmark."),
    (r"\bholistic\b", "holistic", "Name which parts are included."),
    (r"\binnovative\b", "innovative", "Show what is actually new."),
    (r"\bempower(?:s|ed|ing)?\b", "empower", "Replace with 'let' or 'help'."),
    (r"\bcatalyst\b", "catalyst", "Say what caused the change."),
    (r"\bcornerstone\b", "cornerstone", "Say why it matters plainly."),
    (r"\bparamount\b", "paramount", "Replace with 'key' or state the risk."),
    (r"\bshowcas(?:e|es|ed|ing)\b", "showcase", "Replace with 'show'."),
)

PL_LEXICAL_TELLS: tuple[tuple[str, str, str], ...] = (
    (r"\bwarto zauważyć\b", "warto zauważyć", "Usuń zapowiedź i przejdź od razu do faktu."),
    (r"\bnależy podkreślić\b", "należy podkreślić", "Napisz wprost bez urzędowego wstępu."),
    (r"\b(?:odgrywa\s+)?kluczow[aąey]\s+rol[ęe]\b", "odgrywa kluczową rolę", "Opisz konkretnie, co to zmienia."),
    (r"\bw dzisiejszym dynamicznie zmieniającym się\b", "w dzisiejszym dynamicznie zmieniającym się",
     "Wytnij ogólny wstęp o zmieniającym się świecie."),
    (r"\bw dobie\b", "w dobie", "Zacznij od konkretnego tematu."),
    (r"\bpodsumowując\b", "podsumowując", "Wytnij szablonowe zakończenie."),
    (r"\breasumując\b", "reasumując", "Wytnij szablonowe zakończenie."),
    (r"\bco więcej\b", "co więcej", "Połącz zdania naturalniej lub usuń łącznik."),
    (r"\bponadto\b", "ponadto", "Użyj prostszego 'też' albo zacznij od razu od myśli."),
    (r"\bniemniej jednak\b", "niemniej jednak", "Zastąp krótkim 'ale' lub 'jednak'."),
    (r"\bniezwykle istotn\w*", "niezwykle istotny", "Usuń przymiotnikową przesadę; pokaż konkret."),
    (r"\bkompleksow\w*", "kompleksowy", "Wymień, co dokładnie obejmuje rozwiązanie."),
    (r"\binnowacyjn\w*", "innowacyjny", "Pokaż, co jest faktycznie nowe."),
    (r"\btransformacyjn\w*", "transformacyjny", "Podaj mierzalną zmianę zamiast ogólnika."),
    (r"\bwielowymiarow\w*", "wielowymiarowy", "Nazwij konkretne aspekty."),
    (r"\bsynergi\w*", "synergia", "Opisz, jak elementy realnie współpracują."),
    (r"\bkrajobraz\w*", "krajobraz", "Nazwij konkretną branżę lub środowisko."),
    (r"\bkatalizator\w*", "katalizator", "Powiedz wprost, co wywołało zmianę."),
    (r"\bstanowi świadectwo\b", "stanowi świadectwo", "Podaj sam fakt bez patosu."),
    (r"\botwiera nowe możliwości\b", "otwiera nowe możliwości", "Wymień konkretnie, co można teraz zrobić."),
    (r"\bprzełomow\w*", "przełomowy", "Pokaż konkretny wynik zamiast oceny."),
    (r"\bbezproblemow\w*", "bezproblemowy", "Opisz, jaki problem zniknął."),
    (r"\bzoptymalizować\b", "zoptymalizować", "Napisz, co dokładnie przyspieszysz lub uprościsz."),
    (r"\bw rezultacie\b", "w rezultacie", "Użyj 'dlatego' lub 'w efekcie'."),
    (r"\bostatecznie\b", "ostatecznie", "Wytnij, jeśli to tylko zapychacz puenty."),
    (r"\bz jednej strony\b[^.!?\n]{5,120}\bz drugiej strony\b", "z jednej/drugiej strony",
     "Zamiast symetrycznej kliszy podaj obie myśli wprost."),
    (r"\bniezależnie od tego\b", "niezależnie od tego", "Skróć przejście."),
    (r"\bw kontekście\b", "w kontekście", "Zastąp krótszym 'w' lub 'przy'."),
    (r"\bzapewni(?:a|ając|enie)\b[^.!?\n]{1,30}\b(?:najwyższ|skuteczn|efektywn)\w*", "zapewnia najwyższą/skuteczną",
     "Zastąp konkretnym wynikiem lub liczbą."),
    (r"\bkluczow(?:y|a|e|ych|ymi)\b", "kluczowy", "Ogranicz nadużycie słowa 'kluczowy'."),
    (r"\bwarto również pamiętać\b", "warto również pamiętać", "Usuń wstęp i podaj samą informację."),
    (r"\bz całą pewnością\b", "z całą pewnością", "Zastąp prostym twierdzeniem."),
    (r"\bw dzisiejszych czasach\b", "w dzisiejszych czasach", "Wytnij ogólny wstęp."),
    (r"\bogólnie rzecz biorąc\b", "ogólnie rzecz biorąc", "Usuń zapychacz podsumowania."),
)

EN_CONTRAST_RE = re.compile(
    r"(?:\bnot\s+(?:just|only|merely)\b[^.!?]{2,80}\bbut\b"
    r"|\bit(?:'s| is)\s+not\s+[^.!?,]{2,60}[.,;—–]\s*(?:it(?:'s| is)\b)"
    r"|\bless\s+about\b[^.!?]{2,60}\bmore\s+about\b"
    r"|\brather\s+than\s+simply\b)",
    re.I,
)
PL_CONTRAST_RE = re.compile(
    r"(?:\bnie\s+(?:tylko|chodzi\s+jedynie|jest\s+to\s+tylko)\b[^.!?]{2,90}\b(?:ale|lecz)\b"
    r"|\bto\s+nie\s+[^.!?,]{2,60}[.,;—–]\s*to\b)",
    re.I,
)

EN_TRIAD_RE = re.compile(
    r"\b(?!(?:at|in|on|by|to|for|with|from|after|before|when|while|where|that|which|who)\b)"
    r"[a-z]+(?:-[a-z]+)?,\s+"
    r"(?!(?:mostly|usually|often|mainly|actually|especially|including|sometimes|really|simply)\b)"
    r"[a-z]+(?:-[a-z]+)?,?\s+and\s+[a-z]+(?:-[a-z]+)?\b",
    re.I,
)
PL_TRIAD_RE = re.compile(
    r"\b(?!(?:w|na|po|do|od|dla|przy|przed|gdy|kiedy|który|która|które)\b)"
    r"[a-ząćęłńóśźż]+(?:-[a-ząćęłńóśźż]+)?,\s+"
    r"[a-ząćęłńóśźż]+(?:-[a-ząćęłńóśźż]+)?\s+(?:i|oraz)\s+[a-ząćęłńóśźż]+(?:-[a-ząćęłńóśźż]+)?\b",
    re.I,
)
BOLD_BULLET_RE = re.compile(r"^\s*[-*•]\s+\*\*[^*\n]{2,50}\*\*\s*[:—–-]", re.M)
EN_CLOSER_RE = re.compile(
    r"^\s*(?:Ultimately|In conclusion|Overall|In summary|All in all|This underscores|That is the real|Taken together)\b",
    re.I,
)
PL_CLOSER_RE = re.compile(
    r"^\s*(?:Podsumowując|Reasumując|Ostatecznie|Ogólnie rzecz biorąc|Wszystko to pokazuje|W rezultacie)\b",
    re.I,
)

EN_HUMAN_CONTRACTIONS_RE = re.compile(
    r"\b(?:I'm|I've|I'd|I'll|don't|can't|won't|didn't|doesn't|isn't|aren't|wasn't|weren't|we're|we've|we'll|you're|you've|that's|there's|let's|couldn't|wouldn't|shouldn't|it's(?!\s+(?:worth|important|not\b)))\b",
    re.I,
)
EN_HUMAN_MARKERS_RE = re.compile(
    r"\b(?:honestly|tbh|actually|yesterday|last week|turned out|fixed it|broke|stuck|weird|annoying|forgot|checked|restarted|grabbed|shipped|ran into|figured out|kind of|sort of|guess|yeah|nope|still|weirdly)\b",
    re.I,
)
PL_HUMAN_MARKERS_RE = re.compile(
    r"\b(?:w sumie|szczerze|no i|trochę|chyba|u mnie|sprawdziłem|sprawdziłam|zrobiłem|zrobiłam|okazało się|"
    r"wysłałem|wysłałam|widzę|muszę|wczoraj|dzisiaj|dziś|nadal|ciągle|serio|słabo|fajnie|spoko|dobra|"
    r"naprawiłem|naprawiłam|puściłem|wrzuciłem|ok|jakoś|wyszło|nie działa|sypie się|zostało|miałem|miałam|"
    r"wiem|myślę|używam|trzymam|próbowałem|próbowałam|dzięki|hej|czyli|bo)\b",
    re.I,
)
CONCRETE_SPECIFIC_RE = re.compile(
    r"(?:\bv?\d+\.\d+(?:\.\d+)?\b|\b\d{4}-\d{2}-\d{2}\b|--[a-z][a-z0-9-]{2,}|/[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+|\b\d+\s*(?:ms|s|min|MB|GB|KB|%|px|zł|PLN|USD|EUR|lines?|files?|days?|hours?|lat|dni|godz)\b)",
    re.I,
)


def _strip_code(text: str) -> str:
    cleaned = CODE_FENCE_RE.sub(" ", text)
    return INLINE_CODE_RE.sub(" ", cleaned)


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
    scores = []
    for i in range(0, len(words) - window + 1, 5):
        chunk = words[i : i + window]
        scores.append(len(set(chunk)) / window)
    return sum(scores) / len(scores)


def _repeated_trigram_rate(words: list[str]) -> float:
    if len(words) < 9:
        return 0.0
    grams = [tuple(words[i : i + 3]) for i in range(len(words) - 2)]
    counts = Counter(grams)
    repeated = sum(c - 1 for c in counts.values() if c > 1)
    return repeated / max(1, len(grams))


def _compression_ratio(text: str) -> float:
    norm = re.sub(r"\s+", " ", text.strip().lower()).encode("utf-8")
    if len(norm) < 20:
        return 1.0
    return len(zlib.compress(norm, 9)) / len(norm)


def analyze_text(text: str, lang: str = "auto") -> dict:
    """Scores EN/PL prose for AI-writing patterns and returns explainable JSON-safe diagnostics."""
    prose = _strip_code(text or "").strip()
    detected_lang = detect_language(prose) if lang == "auto" else lang
    if detected_lang not in ("en", "pl"):
        detected_lang = detect_language(prose)

    raw_words = WORD_RE.findall(prose)
    words_low = [w.lower() for w in raw_words]
    word_count = len(raw_words)
    sentences = _split_sentences(prose)
    sent_lengths = [len(WORD_RE.findall(s)) for s in sentences]
    sent_count = len(sentences)

    if sent_count:
        mean_len = sum(sent_lengths) / sent_count
        variance = sum((x - mean_len) ** 2 for x in sent_lengths) / sent_count
        std_len = math.sqrt(variance)
        burstiness_cv = (std_len / mean_len) if mean_len > 0 else 0.0
    else:
        mean_len = std_len = burstiness_cv = 0.0

    mattr = _mattr(words_low)
    trigram_rep = _repeated_trigram_rate(words_low)
    comp_ratio = _compression_ratio(prose)

    openers = []
    for s in sentences:
        ws = WORD_RE.findall(s)
        if ws:
            openers.append(ws[0].lower())
    opener_rep = 0.0
    if len(openers) >= 4:
        top_opener = Counter(openers).most_common(1)[0][1]
        opener_rep = (top_opener - 1) / len(openers)

    signals: list[dict] = []
    raw_score = 0.0
    scale = max(word_count / 100.0, 0.7)

    # 1. Lexical AI tells
    catalog = PL_LEXICAL_TELLS if detected_lang == "pl" else EN_LEXICAL_TELLS
    lex_hits: list[str] = []
    for pat, label, _hint in catalog:
        found = re.findall(pat, prose, flags=re.I)
        if found:
            lex_hits.extend([label] * len(found))
    if lex_hits:
        density = len(lex_hits) / scale
        pts = min(46.0, round(density * 8.5 + len(set(lex_hits)) * 2.5, 1))
        raw_score += pts
        top_labels = [k for k, _ in Counter(lex_hits).most_common(6)]
        signals.append({
            "id": "lexical_ai_tells",
            "category": "lexical",
            "points": pts,
            "matches": top_labels,
            "hint": "Replace stock AI buzzwords/calques with plain, concrete words.",
        })

    # 2. Structural contrasts (not X but Y / nie tylko ... ale także)
    contrast_re = PL_CONTRAST_RE if detected_lang == "pl" else EN_CONTRAST_RE
    contrasts = [re.sub(r"\s+", " ", m.group(0))[:80] for m in contrast_re.finditer(prose)]
    if contrasts:
        pts = min(18.0, round(len(contrasts) * 8.0, 1))
        raw_score += pts
        signals.append({
            "id": "not_x_but_y",
            "category": "structure",
            "points": pts,
            "matches": contrasts[:3],
            "hint": "Cut the staged negative half and state the positive point directly.",
        })

    # 3. Forced triads
    triad_re = PL_TRIAD_RE if detected_lang == "pl" else EN_TRIAD_RE
    triads = [re.sub(r"\s+", " ", m.group(0))[:60] for m in triad_re.finditer(prose)]
    if len(triads) >= 2 or (word_count < 140 and len(triads) == 1):
        triad_rate = len(triads) / scale
        pts = min(14.0, round(triad_rate * 5.0, 1))
        if pts >= 3.0:
            raw_score += pts
            signals.append({
                "id": "forced_triads",
                "category": "rhythm",
                "points": pts,
                "matches": triads[:3],
                "hint": "Break predictable three-item lists; use one, two, or concrete examples.",
            })

    # 4. Em/en-dash overuse
    dashes = len(re.findall(r"[—–]", prose))
    dash_rate = (dashes / max(word_count, 1)) * 150.0
    if dashes >= 2 and dash_rate >= 1.8:
        pts = min(12.0, round(min(dashes, 6) * 2.4, 1))
        raw_score += pts
        signals.append({
            "id": "em_dash_overuse",
            "category": "formatting",
            "points": pts,
            "matches": [f"{dashes} dashes ({dash_rate:.1f}/150w)"],
            "hint": "Replace most em-dashes with periods, commas, or parentheses.",
        })

    # 5. Bold-label Markdown bullets
    bold_bullets = [m.group(0).strip()[:60] for m in BOLD_BULLET_RE.finditer(prose)]
    if len(bold_bullets) >= 2:
        pts = min(12.0, round(len(bold_bullets) * 3.0, 1))
        raw_score += pts
        signals.append({
            "id": "bold_label_bullets",
            "category": "formatting",
            "points": pts,
            "matches": bold_bullets[:3],
            "hint": "Turn decorative bold-label lists into plain sentences or short bullets.",
        })

    # 6. Formulaic summary closer
    if sentences:
        closer_re = PL_CLOSER_RE if detected_lang == "pl" else EN_CLOSER_RE
        last_sent = sentences[-1].strip()
        if closer_re.match(last_sent):
            pts = 10.0
            raw_score += pts
            signals.append({
                "id": "summary_closer",
                "category": "structure",
                "points": pts,
                "matches": [last_sent[:80]],
                "hint": "Cut the moralizing or summarizing last sentence; end on a concrete detail.",
            })

    # 7. Cadence / low burstiness
    if sent_count >= 4:
        if burstiness_cv < 0.28 and mean_len >= 12.0:
            pts = round(min(18.0, (0.28 - burstiness_cv) * 75.0 + 4.0), 1)
            raw_score += pts
            signals.append({
                "id": "low_burstiness",
                "category": "cadence",
                "points": pts,
                "matches": [f"cv={burstiness_cv:.2f}, mean={mean_len:.1f}w"],
                "hint": "Mix short punchy sentences (5-8w) with longer ones (20+w).",
            })
        elif burstiness_cv >= 0.42:
            ded = -8.0
            raw_score += ded
            signals.append({
                "id": "natural_burstiness",
                "category": "human_counter",
                "points": ded,
                "matches": [f"cv={burstiness_cv:.2f}, mean={mean_len:.1f}w"],
                "hint": "Sentence-length variation looks natural.",
            })

    # 8. Repeated sentence openers
    if sent_count >= 4 and opener_rep >= 0.3:
        pts = min(10.0, round(opener_rep * 18.0, 1))
        raw_score += pts
        top_word = Counter(openers).most_common(1)[0][0]
        signals.append({
            "id": "repeated_openers",
            "category": "cadence",
            "points": pts,
            "matches": [f"'{top_word}' ({opener_rep:.0%} repeats)"],
            "hint": "Vary how consecutive sentences start.",
        })

    # 9. Repetition / compression proxy
    if word_count >= 80 and (trigram_rep >= 0.04 or comp_ratio < 0.43):
        pts = min(10.0, round(trigram_rep * 90.0 + (max(0.0, 0.43 - comp_ratio) * 60.0), 1))
        if pts >= 2.0:
            raw_score += pts
            signals.append({
                "id": "high_compressibility",
                "category": "repetition",
                "points": pts,
                "matches": [f"comp={comp_ratio:.2f}, 3gram_rep={trigram_rep:.2f}"],
                "hint": "Trim repeated phrasing and template transitions.",
            })

    # 10. Human authenticity counter-signals (bounded)
    human_hits = 0
    human_matches: list[str] = []
    if detected_lang == "pl":
        pl_h = PL_HUMAN_MARKERS_RE.findall(prose)
        human_hits += len(pl_h)
        human_matches.extend([m.lower() for m in pl_h[:4]])
    else:
        en_c = EN_HUMAN_CONTRACTIONS_RE.findall(prose)
        en_h = EN_HUMAN_MARKERS_RE.findall(prose)
        human_hits += len(en_c) + len(en_h)
        human_matches.extend([m.lower() for m in (en_c[:3] + en_h[:3])])
    if human_hits >= 2:
        ded = -min(12.0, round((human_hits / max(scale, 0.9)) * 2.4, 1))
        raw_score += ded
        signals.append({
            "id": "human_voice_markers",
            "category": "human_counter",
            "points": ded,
            "matches": human_matches[:5],
            "hint": "Concrete/conversational voice markers reduce AI-likeness.",
        })

    specifics = CONCRETE_SPECIFIC_RE.findall(prose)
    if len(specifics) >= 2 and len(lex_hits) <= 1:
        ded = -min(8.0, round(len(specifics) * 2.0, 1))
        raw_score += ded
        signals.append({
            "id": "concrete_specifics",
            "category": "human_counter",
            "points": ded,
            "matches": [s.strip() for s in specifics[:4]],
            "hint": "Specific counts, versions, dates, or paths without buzzwords.",
        })

    score = int(max(0, min(100, round(raw_score))))
    verdict = "ai-likely" if score >= 60 else "mixed" if score >= 35 else "human"
    confidence = "low" if word_count < 80 else "medium" if word_count < 180 else "high"

    caveats = ["Heuristic/stylometric estimate — not proof of authorship."]
    if word_count == 0:
        caveats.append("Input text is empty after removing code blocks.")
    elif word_count < 80:
        caveats.append(f"Short sample ({word_count} words < 80); score is noisy — prefer longer prose.")

    signals.sort(key=lambda x: (-abs(x["points"]), x["id"]))
    return {
        "score": score,
        "verdict": verdict,
        "confidence": confidence,
        "language": detected_lang,
        "word_count": word_count,
        "sentence_count": sent_count,
        "metrics": {
            "mean_sentence_words": round(mean_len, 2),
            "sentence_std_words": round(std_len, 2),
            "burstiness_cv": round(burstiness_cv, 3),
            "mattr": round(mattr, 3),
            "compression_ratio": round(comp_ratio, 3),
            "trigram_repeat_rate": round(trigram_rep, 3),
            "opener_repeat_rate": round(opener_rep, 3),
            "lexical_tell_count": len(lex_hits),
        },
        "signals": signals,
        "caveats": caveats,
    }
