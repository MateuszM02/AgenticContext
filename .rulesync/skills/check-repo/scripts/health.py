#!/usr/bin/env python3
"""Health and risk evidence for 1-5 GitHub repositories, in one GraphQL call through the GitHub CLI (`gh auth login`).
Python 3.8+ standard library only.

  python health.py owner/name [owner/name ...] [--readme 1500]

Prints, per repository: what it is, activity (commits in the last 90 days, last push, latest release), community
(contributors, open and closed issues and pull requests), licence, and flags for the usual risks: archived, a fork,
no licence or a copyleft one, no commit for a year, a single maintainer, an issue backlog, no release.
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import shutil
import subprocess
import sys
from typing import Any, Dict

Repo = Dict[str, Any]

MAX_REPOS = 5
FIELDS = """nameWithOwner description url homepageUrl stargazerCount forkCount isArchived isFork pushedAt createdAt
primaryLanguage { name } licenseInfo { spdxId name } repositoryTopics(first: 8) { nodes { topic { name } } }
releases(first: 1, orderBy: {field: CREATED_AT, direction: DESC}) { totalCount nodes { tagName publishedAt } }
openIssues: issues(states: OPEN) { totalCount } closedIssues: issues(states: CLOSED) { totalCount }
openPRs: pullRequests(states: OPEN) { totalCount } mergedPRs: pullRequests(states: MERGED) { totalCount }
mentionableUsers { totalCount }
defaultBranchRef { target { ... on Commit { recent: history(since: "%s") { totalCount } } } }
readmeUpper: object(expression: "HEAD:README.md") { ... on Blob { text } }
readmeLower: object(expression: "HEAD:readme.md") { ... on Blob { text } }"""
COPYLEFT = {"GPL-2.0", "GPL-3.0", "AGPL-3.0", "LGPL-2.1", "LGPL-3.0", "MPL-2.0", "EUPL-1.2", "SSPL-1.0"}
URL_PARTS = re.compile(r"^(https?://github\.com/)|(\.git)?/?$")
# A README's start is often HTML, badge images and entities; links keep their text.
MARKUP = re.compile(r"<[^>]+>|!\[[^\]]*\]\([^)]*\)|&[a-z]+;")
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def months_since(iso: str | None) -> float | None:
    """Months between an ISO timestamp and now, or None without one."""
    if not iso:
        return None
    then = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return (datetime.datetime.now(datetime.timezone.utc) - then).days / 30.4


def repo_names(given: list[str]) -> list[str]:
    """owner/name for each argument (GitHub URLs accepted), at most MAX_REPOS."""
    names = [URL_PARTS.sub("", r.strip()) for r in given][:MAX_REPOS]
    for name in names:
        if "/" not in name:
            raise ValueError(f"Not owner/name: {name}")
    return names


def fetch_repos(gh: str, names: list[str]) -> dict[str, Repo]:
    """{"r0": repo, ...} for all names in one GraphQL request; a missing key means not found."""
    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
    parts = []
    for i, full_name in enumerate(names):
        owner, name = full_name.split("/", 1)
        parts.append(f"r{i}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{ {FIELDS % since} }}")
    body = json.dumps({"query": "{ " + " ".join(parts) + " }"})
    done = subprocess.run([gh, "api", "graphql", "--input", "-"], input=body, capture_output=True, text=True,
                          encoding="utf-8", timeout=90)
    try:
        return json.loads(done.stdout or "{}").get("data") or {}
    except ValueError as exc:
        raise RuntimeError((done.stderr or done.stdout).strip()[:300]) from exc


def risk_flags(repo: Repo, licence: str, recent_commits: int) -> list[str]:
    """The usual reasons to hesitate before depending on a repository."""
    flags = []
    if repo["isArchived"]:
        flags.append("ARCHIVED: read-only, no fixes coming")
    if repo["isFork"]:
        flags.append("a fork: check whether the original is the one to use")
    if licence in ("none", "NOASSERTION"):
        flags.append("no standard licence: reuse is legally unclear, read the LICENSE file")
    elif licence in COPYLEFT:
        flags.append(f"{licence} is copyleft: linking or shipping it can oblige you to share your code")
    idle = months_since(repo.get("pushedAt"))
    if idle is not None and idle > 12:
        flags.append(f"no push for {idle:.0f} months")
    elif recent_commits == 0:
        flags.append("no commits on the default branch in 90 days")
    if repo["mentionableUsers"]["totalCount"] <= 2:
        flags.append("one or two people can push: bus factor")
    open_issues, closed_issues = repo["openIssues"]["totalCount"], repo["closedIssues"]["totalCount"]
    if open_issues > 50 and open_issues > closed_issues:
        flags.append(f"more open issues ({open_issues}) than closed ({closed_issues}): backlog")
    if not repo["releases"]["totalCount"]:
        flags.append("no releases: you pin a commit, not a version")
    return flags


def readme_start(readme: str, chars: int) -> str:
    """The README's first `chars` characters of readable text."""
    text = LINK.sub(r"\1", MARKUP.sub("", readme))
    lines = (line.rstrip() for line in text.splitlines() if line.strip(" #-*|"))
    return "\n".join(lines).strip()[:chars]


def report(repo: Repo, readme_chars: int) -> list[str]:
    """The printed lines for one repository."""
    licence = (repo.get("licenseInfo") or {}).get("spdxId") or "none"
    releases = repo["releases"]
    latest = (releases.get("nodes") or [None])[0]
    recent = ((repo.get("defaultBranchRef") or {}).get("target") or {}).get("recent", {}).get("totalCount", 0)
    language = (repo.get("primaryLanguage") or {}).get("name", "-")
    site = f"; site {repo['homepageUrl']}" if repo.get("homepageUrl") else ""
    release = (f"{releases['totalCount']} releases, latest {latest['tagName']} on {(latest['publishedAt'] or '-')[:10]}"
               if latest else "no releases")
    lines = [
        f"## {repo['nameWithOwner']}  ({repo['url']})",
        repo.get("description") or "(no description)",
        f"- {repo['stargazerCount']:,} stars, {repo['forkCount']:,} forks; {language}; licence {licence}; "
        f"created {repo['createdAt'][:10]}{site}",
        f"- activity: {recent} commits in 90 days, last push {(repo.get('pushedAt') or '-')[:10]}; {release}",
        f"- community: {repo['mentionableUsers']['totalCount']} people with push or mention access; "
        f"issues {repo['openIssues']['totalCount']} open / {repo['closedIssues']['totalCount']} closed; "
        f"pull requests {repo['openPRs']['totalCount']} open / {repo['mergedPRs']['totalCount']} merged",
    ]
    topics = ", ".join(t["topic"]["name"] for t in repo["repositoryTopics"]["nodes"])
    if topics:
        lines.append(f"- topics: {topics}")
    flags = risk_flags(repo, licence, recent)
    lines.append("- flags: " + ("; ".join(flags) if flags else "none"))
    readme = (repo.get("readmeUpper") or repo.get("readmeLower") or {}).get("text") or ""
    if readme_chars and readme:
        lines.append(f"- README start:\n{readme_start(readme, readme_chars)}")
    return lines


def main() -> None:
    """Fetches the repositories and prints a report for each."""
    ap = argparse.ArgumentParser(description="Health and risk evidence for GitHub repositories.")
    ap.add_argument("repos", nargs="+", help=f"owner/name or GitHub URLs, up to {MAX_REPOS}")
    ap.add_argument("--readme", type=int, default=1500, help="characters of README to show (0 = none)")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # READMEs carry emoji; Windows consoles don't
    gh = shutil.which("gh")
    if not gh:
        sys.exit("The GitHub CLI is needed: install it from https://cli.github.com and run `gh auth login`.")
    try:
        names = repo_names(args.repos)
        data = fetch_repos(gh, names)
    except (ValueError, RuntimeError) as exc:
        sys.exit(str(exc))
    for i, name in enumerate(names):
        repo = data.get(f"r{i}")
        lines = report(repo, args.readme) if repo else [f"## {name}", "Not found (renamed, private or misspelled)."]
        print("\n".join(lines))
        print()


if __name__ == "__main__":
    main()
