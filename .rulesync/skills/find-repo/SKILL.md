---
name: find-repo
description: Find existing open-source projects on GitHub that do what the user needs (apps, libraries, CLIs, self-hosted tools, "an alternative to X"). Use when the user asks whether a tool exists, wants options or alternatives, or is about to build something that may already exist.
summary: Searches GitHub many ways from a plain-language need, then you pick the best 5-10 of about 300 candidates.
version: 0.4.0
license: MIT
tags: [github, open-source, search, research]
keywords: [find repository, open source alternative, library search, self-hosted, github search]
use_cases:
  - "Is there an open-source app that converts PDF to Word?"
  - "Find me a self-hosted alternative to Notion"
  - "Which Go library should I use to build a CLI?"
docs_url: https://github.com/MateuszM02/AppForge
---

# Find Repo

## Core Rules

- **Needs** — Python 3 and the GitHub CLI, logged in (`gh auth status`; if it fails, ask the user to run `gh auth login`). Only GitHub's API is contacted.
- **Plain need** — say what the project should do, not how it is built; keep the user's own key words; add filters only when the user gave them.
- **Field words** — always pass 3-6 one-word field terms with `--also` and 2-4 GitHub topics with `--topics`; they only add searches, the script's own still run.
- **Private list** — never show the 300-line list to the user.
- **Fit over order** — the list is ordered by word match and popularity, not by fit: read every line.

## Workflow

### 1. Search

```text
python scripts/search.py "<need>" --also <word> <word> <word> --topics <topic> <topic> [flags]
```

The script knows only the user's words; you know the field's. Write the `--also` words and `--topics` the way such projects describe themselves:

- **Field terms** — "archiver" and "bookmarks" for "save links so they don't disappear"; "leaderboard" and "benchmark" for "keeps track of the best models"; "bandwidth" for "which process uses my network". Projects rarely use the user's everyday words.
- **One word per search** — the field's most specific noun. GitHub ranks the best-known repositories for a single word first, and every extra word must also match. Never a generic or role word (app, tool, library, framework, manager, software, engine, data, best): alone it pulls in famous unrelated projects.
- **No verbs or languages** — no keep, track, find, make or use, and no language or platform names: put a language in `--language`.
- **Conversions** — pass the direction as a topic, with formats rather than apps: `pdf-to-docx`, not `word-to-pdf`.
- **Topics** — lowercase and hyphenated, as on GitHub (`read-it-later`, `web-archiving`, `pdf-to-text`). Prefer specific multi-word topics; never broad ones such as react, ai, llm, docker, self-hosted, cli, python.
- **No project names** — add projects you already know when judging (step 2).

Example:

```text
python scripts/search.py "save links and archive the pages, self-hosted" --also archiver bookmarks wayback --topics read-it-later web-archiving bookmark-manager
```

It takes 25-30 seconds and prints 300 candidates: 60 full lines (`rank. owner/name | stars | language | licence | last push | description | topics`), then 240 more as names and stars only. Lists, tutorials and courses are already left out.

#### Flags

Always:

- **`--also <word> ...`** — up to 6 more one-word searches; the words also count, at half weight, in the ranking. Pass 3-6 field words, as above.
- **`--topics <topic> ...`** — up to 6 GitHub topics to search. Pass 2-4 specific topics, as above.

When the user asks for it:

- **`--language Go`** — only repositories in that language (`javascript` also matches TypeScript). A language named in the need ("a Rust library for...") is picked up without it.
- **`--license MIT`** — only that licence, as an SPDX id; repeat it for several (`--license MIT --license Apache-2.0`). For example for commercial use.
- **`--min-stars 50`** — at least that many stars, for established projects.
- **`--pushed-within 365`** — pushed in the last that many days, for maintained projects.
- **`--small`** — no popularity bonus, so small projects rank as high as famous ones, for "little-known" or "small" projects.

Speed and list size:

- **`--no-refine`** — skips the last round of searches: about 6 seconds and 3 GitHub calls less, fewer niche finds. Use when speed matters and the need is common.
- **`--limit 60`** — how many candidates get full lines (about 35 tokens each).
- **`--names 240`** — how many more follow as names and stars only (about 7 tokens each).

### 2. Judge every line

The right projects are often far down: read all of the list, including the names-only part, where well-known projects with vague descriptions often are. Judge each candidate by what it does (description, topics, your own knowledge of the project):

- **Famous but vague** — "A black hole for Internet advertisements" is Pi-hole, a network-wide ad blocker. Keep a project you know fits, wherever it is in the list.
- **Missed by GitHub** — GitHub's word search misses about one right project in eight, often the best-known one (Vaultwarden, Chart.js, Ollama, Polars, nvm). Add well-known projects you are sure fit even when they are not listed, and check that they exist and are maintained with the check-repo skill.
- **Look-alikes** — drop projects that do something else: the wrong direction (images to PDF when the user wants PDF to text), a plugin for another product, a library when the user wants an app or the other way round.
- **Not projects** — drop curated lists, tutorials, courses, examples and dotfiles unless the user asked for them.
- **Alternatives** — for "alternative to X", leave X itself out.
- **Activity** — prefer projects pushed in the last year; mention archived or stale ones only when nothing else fits.

### 3. Search again if few fit

If fewer than about five candidates clearly fit, search once or twice more and merge what you find:

- with the words such projects use about themselves (for "keeps track of the best LLMs", try "LLM benchmark leaderboard" or "model evaluation");
- with a `--language` filter;
- with a narrower need.

### 4. Answer

1. Give the best 5-10, best first, each with `owner/name` (link `https://github.com/owner/name`), stars, last push, one line on why it fits, and a caveat if there is one (licence, inactive, platform).
2. Group apps and libraries if both appear.
3. If the user was about to build it, say whether to depend on the best one, fork it, borrow its approach or build anyway, and why.
4. Offer to check 2-3 of them in depth with the check-repo skill.

## Reference Index

- **`scripts/search.py`** — the search; `python scripts/search.py --help` lists every flag.
- **check-repo skill** — health and risk evidence for 1-5 repositories.

## When To Use This Skill

- The user asks whether an app, library, CLI or self-hosted tool exists.
- The user wants options or "an alternative to X".
- The user is about to build something that may already exist.
