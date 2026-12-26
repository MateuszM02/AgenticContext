"""Regex patterns and lexical tell catalogs for EN/PL AI-writing detection (stdlib only)."""
from __future__ import annotations

import re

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
