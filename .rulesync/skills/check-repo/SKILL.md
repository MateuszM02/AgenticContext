---
name: check-repo
description: Check the health and risks of 1-5 GitHub repositories before the user depends on one (activity, releases, maintainers, issue backlog, licence) and compare them. Use when the user is choosing between projects or asks whether a repository is maintained or safe to use.
summary: Activity, releases, community and licence evidence for up to five repositories, with risk flags and a comparison.
version: 0.2.0
license: MIT
tags: [github, open-source, due-diligence, licensing]
keywords: [repository health, is it maintained, compare libraries, open source risk, license check]
use_cases:
  - "Is pdfplumber still maintained?"
  - "Compare Prisma, Drizzle and TypeORM"
  - "Which of these three should I use?"
docs_url: https://github.com/MateuszM02/AppForge
---

# Check Repo

## Core Rules

- **Needs** — Python 3 and the GitHub CLI, logged in (`gh auth status`; if it fails, ask the user to run `gh auth login`).
- **Up to five** — up to five repositories per run, checked in one GitHub call.
- **Evidence first** — base the verdict on the printed facts and flags, not on how famous the project is.

## Workflow

### 1. Run the check

```text
python scripts/health.py owner/name [owner/name ...] [--readme 1500]
```

- **`owner/name ...`** — up to five repositories, as `owner/name` or GitHub URLs.
- **`--readme 1500`** — how many characters of each README to show (default 1500); `--readme 0` leaves the README out, about 400 tokens less per repository. Use it when comparing projects you already know.

For each repository it prints what the project is (stars, forks, language, licence, creation date, website), activity (commits in the last 90 days, last push, latest release), community (people with push access, issues open against closed, pull requests open against merged), topics, risk flags, and the start of the README.

### 2. Read the evidence

- **Flags** — the usual reasons to hesitate: archived, a fork, no standard licence, a copyleft licence (GPL, AGPL: shipping or linking it can oblige the user to share their code), no push for a year or no commits in 90 days, one or two people with push access, a backlog (over 50 open issues and more open than closed), no releases.
- **Quiet is not dead** — a quiet but finished library (few commits, issues answered, recent release) is fine; a popular project with a growing backlog and no release for a year is a risk.
- **Licence fit** — check the licence against the user's plan: permissive (MIT, Apache-2.0, BSD) for closed or commercial use.

### 3. Answer

- **Two or more** — give a short table (stars, last push, latest release, licence, flags) and a recommendation with the reason in one or two sentences.
- **One** — say whether it is safe to depend on and what to watch.

## Reference Index

- **`scripts/health.py`** — the check; `python scripts/health.py --help` lists its arguments.
- **find-repo skill** — finds the candidates to check.

## When To Use This Skill

- The user is choosing between projects.
- The user asks whether a repository is maintained or safe to use.
- find-repo added a project from memory that needs confirming.
