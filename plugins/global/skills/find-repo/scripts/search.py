#!/usr/bin/env python3
"""Find GitHub projects that do what a need describes; prints 300 candidates for the agent to judge. Python 3.8+
standard library and the GitHub CLI (`gh auth login`).

  python search.py "self-hosted alternative to Notion" [--language Go] [--license MIT] [--min-stars 50]
                   [--pushed-within 365] [--limit 60] [--names 240] [--no-refine] [--also WORD ...] [--topics TOPIC ...]
"""
from __future__ import annotations

import argparse
import datetime
import json
import math
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, Tuple

Repo = Dict[str, Any]  # typing aliases: dict[...] outside annotations needs Python 3.9
Scored = Tuple[float, float, Repo]  # (blended score, word-match score, repo)

STOPWORDS = set("""a an and are as at be but by can do for from has have how i if in into is it its me my need no not of
on or our please should so some that the this to up use using want we what which with would you your also any best good
great new looking recommend suggest alternative alternatives open source opensource github repo repository project
something like way lets let help want wants i'm im""".split())
# Words any repo could use.
GENERIC = set("""app apps application tool tools software program utility service platform solution system convert
converts converter conversion find get simple easy free file files document documents data basic small lightweight
fast modern powerful awesome working support keep keeps track tracking manage managing nice best large medium big
category categories run running build building make making work works own my""".split())
# Narrow a search but never anchor one ("library sort:stars" is react).
ROLE = set("""library framework package module sdk toolkit component engine wrapper binding cli gui web desktop mobile
android ios linux windows macos self-hosted local locally cloud api plugin extension browser server python javascript
typescript java go rust""".split())
LANGUAGES = {"python": "python", "javascript": "javascript", "typescript": "typescript", "java": "java", "go": "go",
             "golang": "go", "rust": "rust", "kotlin": "kotlin", "swift": "swift", "ruby": "ruby", "php": "php",
             "c#": "c#", "csharp": "c#", "c++": "c++", "cpp": "c++", "dart": "dart", "elixir": "elixir",
             "scala": "scala", "haskell": "haskell", "lua": "lua", "zig": "zig"}
SYNONYMS = {"txt": ["text", "txt"], "text": ["text", "txt"], "word": ["docx", "word"], "doc": ["docx", "doc"],
            "excel": ["xlsx", "excel"], "xls": ["xlsx", "xls"], "powerpoint": ["pptx", "powerpoint"],
            "ppt": ["pptx", "ppt"], "image": ["image", "png"], "photo": ["photo", "image"], "jpeg": ["jpg", "jpeg"],
            "video": ["video", "mp4"], "movie": ["video", "movie"], "audio": ["audio", "mp3"],
            "music": ["music", "audio"], "ebook": ["ebook", "epub"], "md": ["markdown"], "email": ["email", "mail"],
            "k8s": ["kubernetes"], "db": ["database"], "todo": ["todo", "task"], "scrape": ["scraping", "scraper"],
            "scraping": ["scraper", "scraping"], "scraper": ["scraper", "scraping"], "crawl": ["crawler", "crawling"],
            "llms": ["llm"], "ai": ["ai", "llm"], "ads": ["ads", "adblock", "ad", "advertisement"],
            "ad": ["ad", "adblock", "ads", "advertisement"]}
NOISE_TOPICS = {"hacktoberfest", "awesome", "awesome-list", "list", "open-source", "opensource", "github", "free",
                "tool", "tools", "app", "application"}
# Topics on huge numbers of repos of every kind.
BROAD_TOPICS = set("""ai react reactjs vue nextjs nodejs node docker kubernetes-native machine-learning deep-learning
artificial-intelligence ml nlp llm llms gpt chatgpt openai javascript typescript python golang java rust cpp c csharp
php ruby swift kotlin android ios linux windows macos web webapp website frontend backend fullstack api rest
database sql json cli terminal gui desktop mobile self-hosted selfhosted docker-compose huggingface hacktoberfest2020
tutorial example examples template boilerplate starter""".split())
JUNK_TOPICS = {"awesome", "awesome-list", "tutorial", "course"}
SKIP_TOPICS = NOISE_TOPICS | BROAD_TOPICS | ROLE | set(LANGUAGES)

# Tuned on AppForge's test needs (its scripts/eval-repo-finder.py overrides these).
TUNE = {"junk": True, "prf_docs": 50, "prf_terms": 12, "prf_weight": 0.4, "starred": 3, "rrf": 0.5, "refine": 3,
        "queries": 10, "round2": 5, "also": 0.5}

# Compiled once: they run for every word of every repository.
KEEP_ENDING = re.compile(r"(ss|us|is|os|ows)$")
ES_ENDING = re.compile(r"(sses|xes|ches|shes)$")
WORD = re.compile(r"[a-z0-9+#.]{2,}")
NEED_TOKEN = re.compile(r"[\w+#.-]+|\|")
NEED_SPLIT = re.compile(r"[/,;&]+|\bor\b|\band\b")
CONVERTS = re.compile(r"\bconver(t|ts|ter|sion)\b")
SPACE_OR_DASH = re.compile(r"[\s-]+")
SPACES = re.compile(r"\s+")
JUNK_NAME = re.compile(r"^awesome|\d+[-_]days|(^|[-_.])(tutorials?|courses?|homework|assignments?|dotfiles|examples?|"
                       r"demos?|starter|boilerplate|interview|cheatsheet|roadmap|notes|learn|learning|study)([-_.]|$)")
JUNK_TEXT = re.compile(r"\b(curated list|awesome list|a list of|collection of (resources|links|tools)|"
                       r"tutorials? (for|on)|course (on|for)|homework|my (notes|dotfiles))\b")
WANTS_JUNK = re.compile(r"awesome|list|tutorial|course|example|learn|starter|boilerplate|template|dotfile|track|"
                        r"resource|collection")

GH = shutil.which("gh")
SEARCH = """search(query: %s, type: REPOSITORY, first: 100) { nodes { ... on Repository {
  nameWithOwner description stargazerCount forkCount pushedAt isArchived isFork primaryLanguage { name }
  licenseInfo { spdxId } repositoryTopics(first: 8) { nodes { topic { name } } } } } }"""


def singular(word: str) -> str:
    """Plural to singular for the common English endings."""
    if len(word) <= 3 or KEEP_ENDING.search(word) or word == "kubernetes":
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if ES_ENDING.search(word):
        return word[:-2]
    return word[:-1] if word.endswith("s") else word


def content(token: str) -> bool:
    """Whether a token says something specific (not a stop word, generic word or separator)."""
    return (token != "|" and len(token) > 1 and token not in STOPWORDS and token not in GENERIC
            and singular(token) not in GENERIC)


def stem(word: str) -> str:
    """For word matching only: scraper, scraping and scrape meet at scrap."""
    word = singular(word)
    for suffix in ("ings", "ing", "ers", "er", "ed", "es", "e"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def words_of(text: str | None) -> list[str]:
    """Stemmed words of a name or description."""
    return [stem(w) for w in WORD.findall((text or "").lower())]


def topic_names(repo: Repo) -> list[str]:
    """The repository's GitHub topics."""
    return [t["topic"]["name"] for t in (repo.get("repositoryTopics") or {}).get("nodes", [])]


def stars(count: int) -> str:
    """12345 -> 12.3k."""
    return f"{count / 1000:.1f}k" if count >= 1000 else str(count)


def extract_terms(need: str) -> dict:
    """Concepts (each with its spellings, most specific first), keywords, and "X to Y" and two-word phrases."""
    raw = NEED_TOKEN.findall(NEED_SPLIT.sub(" | ", need.lower()))
    tokens = [t for t in (r if r == "|" else singular(r.strip(".-")) for r in raw) if t]
    concepts: dict[str, list[str]] = {}
    for token in tokens:
        if content(token) and not any(token in spellings for spellings in concepts.values()):
            concepts[token] = SYNONYMS.get(token, [token])
    phrases = []
    converts = CONVERTS.search(need.lower())
    for i, token in enumerate(tokens):
        if token in ("to", "into") and i > 0 and content(tokens[i - 1]):
            source = concepts.get(tokens[i - 1], [tokens[i - 1]])[0]
            phrases.extend(_directed_phrases(tokens, i + 1, source, concepts))
            if converts:
                phrases.append(f"{source} converter")
        if i + 1 < len(tokens) and content(token) and content(tokens[i + 1]) and token != tokens[i + 1]:
            phrases.append(f"{token} {tokens[i + 1]}")
    ranked = sorted(concepts.items(), key=lambda kv: kv[0] in ROLE)
    return {"concepts": [v for _, v in ranked], "keywords": [v[0] for _, v in ranked],
            "phrases": list(dict.fromkeys(phrases))}


def _directed_phrases(tokens: list[str], start: int, source: str, concepts: dict[str, list[str]]) -> list[str]:
    """ "pdf to txt/word": pdf to text, pdf to txt, pdf to docx, pdf to word (targets joined by "|")."""
    phrases = []
    for j in range(start, len(tokens)):
        if tokens[j] == "|":
            continue
        if not content(tokens[j]):
            break
        phrases.extend(f"{source} to {target}" for target in concepts.get(tokens[j], [tokens[j]]))
        if j + 1 >= len(tokens) or tokens[j + 1] != "|":
            break
    return phrases


def qualifiers(args: argparse.Namespace) -> str:
    """GitHub search qualifiers from the filters."""
    parts = ["archived:false"]
    language = (args.language or "").strip().lower()
    if language:
        names = ["javascript", "typescript"] if language == "javascript" else [language]
        parts += [f'language:"{name}"' for name in names]
    parts += [f"license:{spdx.strip().lower()}" for spdx in (args.license or [])]
    if args.min_stars:
        parts.append(f"stars:>={args.min_stars}")
    if args.pushed_within:
        since = datetime.date.today() - datetime.timedelta(days=args.pushed_within)
        parts.append(f"pushed:>={since.isoformat()}")
    return " ".join(parts)


def build_queries(terms: dict, args: argparse.Namespace) -> list[str]:
    """The need's quoted phrases, its main word (and spellings) by stars, and the main word with each other word."""
    language = (args.language or "").lower()
    concepts = [c for c in terms["concepts"] if not (language and LANGUAGES.get(c[0]) == language)]
    if not concepts:
        return []
    anchor, others = concepts[0], concepts[1:]
    phrases = [f'"{p}"' for p in terms["phrases"]]
    raw = [" OR ".join(phrases[:6]), " OR ".join(phrases[6:12]), " OR ".join(anchor[:6]) + " sort:stars"]
    raw += [f"{anchor[0]} {spelling}" for other in others for spelling in other[:2]]
    suffix = qualifiers(args)
    return [f"{r} {suffix}" for r in dict.fromkeys(r for r in raw if r)][: TUNE["queries"]]


def gh(args: list[str], body: str | None = None) -> dict:
    """Runs the GitHub CLI and parses its JSON answer."""
    done = subprocess.run([GH, *args], input=body, capture_output=True, text=True, encoding="utf-8", timeout=90)
    try:
        return json.loads(done.stdout or "{}")
    except ValueError as exc:
        raise RuntimeError((done.stderr or done.stdout).strip()[:300]) from exc


def fetch(queries: list[str]) -> dict[str, list[Repo]]:
    """{query: first 100 repos}, one GraphQL search per call, ten at a time."""
    def run(query: str) -> tuple[str, list[Repo]]:
        """One search, retried once."""
        body = json.dumps({"query": "{ " + SEARCH % json.dumps(query) + " }"})
        for _ in range(2):
            try:
                found = (gh(["api", "graphql", "--input", "-"], body).get("data") or {}).get("search")
            except (RuntimeError, OSError, subprocess.TimeoutExpired):
                continue  # a failed search is retried once, then skipped: the others still count
            if found:
                return query, found.get("nodes") or []
        return query, []
    with ThreadPoolExecutor(10) as pool:
        return dict(pool.map(run, queries))


def pool_of(results: dict[str, list[Repo]], queries: list[str]) -> list[Repo]:
    """Unique repos in GitHub's order, no archived ones or forks; `_rrf` sums 1 / (60 + position) over searches."""
    pool: dict[str, Repo] = {}
    fusion: dict[str, float] = {}
    for query in queries:
        for position, repo in enumerate(results.get(query) or []):
            if repo and repo.get("nameWithOwner") and not repo["isArchived"] and not repo["isFork"]:
                key = repo["nameWithOwner"].lower()
                pool.setdefault(key, repo)
                fusion[key] = fusion.get(key, 0) + 1 / (60 + position)
    for key, repo in pool.items():
        repo["_rrf"] = fusion[key]
    return list(pool.values())


def junk(repo: Repo, need: str) -> bool:
    """Lists, tutorials, courses, dotfiles, unless the need asks for them."""
    name, text = repo["nameWithOwner"].split("/")[1].lower(), (repo.get("description") or "").lower()
    if not text and repo["stargazerCount"] < 20:
        return True
    hit = JUNK_NAME.search(name) or JUNK_TEXT.search(text) or JUNK_TOPICS & set(topic_names(repo))
    return bool(hit) and not WANTS_JUNK.search(need.lower())


def rank(pool: list[Repo], terms: dict, small: bool = False, need: str = "") -> list[Scored]:
    """Word match (BM25) plus words the best matches share, blended with GitHub's order and popularity."""
    if TUNE["junk"]:
        pool = [repo for repo in pool if not junk(repo, need)]
    query = {stem(w): TUNE["also"] for w in terms.get("also", ())}  # the agent's words count half
    query.update({stem(w): 1.0 for spellings in terms["concepts"] for s in spellings for w in SPACE_OR_DASH.split(s)})
    docs = []
    for repo in pool:
        name = words_of(repo["nameWithOwner"].split("/")[1].replace("-", " ").replace("_", " "))
        topics = [stem(w) for t in topic_names(repo) for w in t.split("-")]
        docs.append(name + name + words_of(repo.get("description")) + topics)
    bags = [set(doc) for doc in docs]
    doc_freq: dict[str, int] = {}
    for bag in bags:
        for word in bag:
            doc_freq[word] = doc_freq.get(word, 0) + 1
    avg_len = sum(map(len, docs)) / max(1, len(docs))

    def idf(word: str) -> float:
        """Rarer words weigh more."""
        df = doc_freq.get(word, 0)
        return math.log(1 + (len(docs) - df + 0.5) / (df + 0.5))

    def bm25(doc: list[str], weights: dict[str, float]) -> float:
        """Word-match score of one repository (BM25, k1 1.2, b 0.75)."""
        score = 0.0
        for word, weight in weights.items():
            tf = doc.count(word)
            if tf:
                score += weight * idf(word) * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * len(doc) / avg_len))
        return score

    def popularity(repo: Repo) -> tuple[float, float]:
        """(prominence, credibility) from stars and forks, each 0-1; flat with --small."""
        if small:
            return 0.8, 1
        prominence = math.log10(repo["stargazerCount"] + 1) / 5
        credibility = math.log10(repo["stargazerCount"] + 2 * repo["forkCount"] + 1) / 2.2
        return max(0.0, min(1.0, prominence)), max(0.0, min(1.0, credibility))

    fusion_top = max((repo.get("_rrf", 0) for repo in pool), default=0) or 1
    share = TUNE.get("rrf", 0)

    def position(i: int, repo: Repo) -> float:
        """How high GitHub ranked the repo: rank fusion over searches mixed with the pool order."""
        return share * repo.get("_rrf", 0) / fusion_top + (1 - share) * (1 - i / len(pool))

    def blend(weights: dict[str, float]) -> list[tuple[float, float, int]]:
        """(score, word match, pool index), best first."""
        matches = [bm25(doc, weights) for doc in docs]
        top = max(matches, default=0) or 1
        scored = []
        for i, (match, repo) in enumerate(zip(matches, pool)):
            prominence, credibility = popularity(repo)
            scored.append((0.35 * match / top + 0.3 * position(i, repo) + 0.2 * prominence + 0.15 * credibility,
                           match, i))
        return sorted(scored, key=lambda x: -x[0])

    scored = blend(query)
    if TUNE["prf_terms"]:
        learnt = _feedback_words(scored, bags, query, idf)
        if learnt:
            scored = blend({**query, **learnt})
    return [(score, match, pool[i]) for score, match, i in scored]


def _feedback_words(scored: list[tuple[float, float, int]], bags: list[set[str]], query: dict[str, float],
                    idf: Callable[[str], float]) -> dict[str, float]:
    """Words at least 3 of the best matches share that the need does not use (vault and keepass for "password
    manager"), weighted for a second ranking pass (pseudo-relevance feedback)."""
    best = [x for x in scored[: TUNE["prf_docs"]] if x[1] > 0]
    weight: dict[str, float] = {}
    for score, _, i in best:
        for word in bags[i]:
            if (word not in query and len(word) > 2 and word not in STOPWORDS and singular(word) not in GENERIC
                    and not word.isdigit()):
                weight[word] = weight.get(word, 0) + score
    common = [w for w in weight if sum(1 for _, _, i in best if w in bags[i]) >= 3]
    common = sorted(common, key=lambda w: -weight[w] * idf(w))[: TUNE["prf_terms"]]
    if not common:
        return {}
    top = max(weight[w] * idf(w) for w in common)
    return {w: TUNE["prf_weight"] * weight[w] * idf(w) / top for w in common}


def shared_topics(scored: list[Scored], searched: list[str], least: int, pool: list[Repo] | None = None) -> list[str]:
    """Unsearched topics at least `least` of the scored repos carry, most shared first, or with `pool` by lift (how
    much more often they carry them than the pool does)."""
    seen = {t.replace("-", "") for t in searched}
    counts: dict[str, float] = {}
    for _, _, repo in scored:
        for topic in set(topic_names(repo)):
            if topic.replace("-", "") not in seen and topic not in SKIP_TOPICS:
                counts[topic] = counts.get(topic, 0) + 1
    counts = {t: c for t, c in counts.items() if c >= least}
    if pool:
        counts = {t: c * math.log(len(pool) / sum(1 for r in pool if t in topic_names(r))) for t, c in counts.items()}
    return sorted(counts, key=lambda t: -counts[t])


def collect(args: argparse.Namespace, terms: dict) -> tuple[list[Repo], int, list[str]]:
    """All the searches: (pool, searches run, topics searched). The agent's searches only add repos."""
    suffix = qualifiers(args)
    queries = build_queries(terms, args)
    added = [f"{w} {suffix}" for w in args.also[:6]] + [f"topic:{t.lower()} {suffix}" for t in args.topics[:6]]
    agent = [x for x in dict.fromkeys(added) if x not in queries]
    if not queries + agent:
        raise ValueError("No searchable words in the need; describe what the project should do.")
    results = fetch(queries + agent)
    # Round 2: topics the 30 best so far share (scrapy for "scrape")
    best = rank(pool_of(results, queries), terms, args.small, args.need)[:30]
    expansion = shared_topics(best, terms["keywords"], 3)[: TUNE["round2"]]
    round2 = [f"topic:{t} {suffix}" for t in expansion]
    results.update(fetch([x for x in round2 if x not in results]))  # an agent topic is not searched twice
    queries += round2
    if args.refine:  # round 3: most-starred repos under topics the 50 best share (bandwhich for bandwidth)
        pool = pool_of(results, queries)
        extra = shared_topics(rank(pool, terms, args.small, args.need)[:50], expansion, 3, pool)[: TUNE["refine"]]
        round3 = [f"topic:{t} sort:stars {suffix}" for t in extra]
        results.update(fetch(round3))
        queries, expansion = queries + round3, expansion + extra
    terms["also"] = [w for p in args.also + args.topics for w in SPACE_OR_DASH.split(p.lower()) if content(w)]
    return pool_of(results, queries + agent), len(results), args.topics + expansion


def select(pool: list[Repo], terms: dict, args: argparse.Namespace) -> list[Repo]:
    """Best matches first, then the most-starred that match a word (famous projects describe themselves vaguely)."""
    scored = rank(pool, terms, args.small, args.need)
    total = min(args.limit + args.names, len(scored))
    share = total // TUNE["starred"] if TUNE["starred"] else 0
    head = scored[: total - share]
    starred = sorted((s for s in scored[total - share:] if s[1] > 0), key=lambda s: -s[2]["stargazerCount"])[:share]
    return [repo for _, _, repo in head + starred]


def render(shown: list[Repo], limit: int) -> str:
    """Full lines for the first `limit`, then names and stars only, ten to a line."""
    out = ["rank. owner/name | stars | language | licence | last push | description | topics"]
    for i, repo in enumerate(shown[:limit], 1):
        language = (repo.get("primaryLanguage") or {}).get("name", "-")
        licence = (repo.get("licenseInfo") or {}).get("spdxId") or "-"
        description = SPACES.sub(" ", repo.get("description") or "")[:70]
        out.append(f"{i}. {repo['nameWithOwner']} | {stars(repo['stargazerCount'])} | {language} | {licence} | "
                   f"{(repo.get('pushedAt') or '-')[:7]} | {description} | {', '.join(topic_names(repo)[:2])}")
    rest = shown[limit:]
    if rest:
        out.append(f"More matches, name and stars only ({limit + 1}-{len(shown)}):")
        out += ["; ".join(f"{r['nameWithOwner']} {stars(r['stargazerCount'])}" for r in rest[j:j + 10])
                for j in range(0, len(rest), 10)]
    return "\n".join(out)


def parser() -> argparse.ArgumentParser:
    """The command line."""
    ap = argparse.ArgumentParser(description="Find open-source projects on GitHub by what they do.")
    ap.add_argument("need", help="what the project should do, in plain words")
    ap.add_argument("--language")
    ap.add_argument("--license", action="append", help="SPDX id, repeatable (MIT, Apache-2.0)")
    ap.add_argument("--min-stars", type=int)
    ap.add_argument("--pushed-within", type=int, help="days")
    ap.add_argument("--small", action="store_true", help="little-known projects: no popularity bonus")
    ap.add_argument("--limit", type=int, default=60, help="full lines")
    ap.add_argument("--names", type=int, default=240, help="further repos as names and stars only")
    ap.add_argument("--refine", action="store_true", default=True, help="one more round on topics the best share")
    ap.add_argument("--no-refine", dest="refine", action="store_false")
    ap.add_argument("--also", nargs="*", default=[], help="up to 6 field words to search")
    ap.add_argument("--topics", nargs="*", default=[], help="up to 6 GitHub topics to search")
    return ap


def main() -> None:
    """Searches, ranks and prints the list."""
    args = parser().parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # descriptions carry emoji; Windows consoles don't
    if not GH:
        sys.exit("The GitHub CLI is needed: install it from https://cli.github.com and run `gh auth login`.")
    if not args.language:
        args.language = next((LANGUAGES[t] for t in re.findall(r"[\w+#]+", args.need.lower()) if t in LANGUAGES), None)
    terms = extract_terms(args.need)
    try:
        pool, searches, searched = collect(args, terms)
    except ValueError as exc:
        sys.exit(str(exc))
    print(f"Need: {args.need}\n{len(pool)} repositories from {searches} GitHub searches "
          f"(topics: {', '.join(searched) or 'none'}).")
    print(render(select(pool, terms, args), args.limit))


if __name__ == "__main__":
    main()
