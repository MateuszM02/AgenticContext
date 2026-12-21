#!/usr/bin/env python3
"""SessionStart hook for Claude Code and Antigravity: injects active workspace handoff and shared memory index."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.memory.paths import resolve_store  # noqa: E402
from agentic.memory.store import load_entries  # noqa: E402
from agentic.security import has_secret  # noqa: E402
from agentic.yaml_frontmatter import split_frontmatter  # noqa: E402


def read_handoff(cwd: str) -> str:
    root = Path(cwd)
    for rel in (".agentic-handoff.md", "HANDOFF.md", ".claude/HANDOFF.md", ".gemini/HANDOFF.md"):
        p = root / rel
        if not p.is_file():
            continue
        try:
            txt = p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").strip()
        except OSError:
            continue
        if not txt:
            continue
        if has_secret(txt):
            return f"Workspace handoff ({rel}) omitted because it matched a secret pattern."
        lines = txt.splitlines()[:20]
        snippet = "\n".join(lines)[:1200]
        return f"Active workspace handoff ({rel}):\n{snippet}"
    return ""


def matching_project_keys(store: Path, cwd: str) -> set[str]:
    keys: set[str] = set()
    proj_dir = store / "projects"
    if not proj_dir.is_dir():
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


def memory_context_block(cwd: str) -> str:
    store = resolve_store(None)
    if not store.is_dir():
        return ""
    items = load_entries(store)
    if not items:
        return ""

    proj_keys = matching_project_keys(store, cwd)
    proj_items = sorted(
        [i for i in items if i["scope"] == "project" and i["project_key"] in proj_keys],
        key=lambda x: (not x["pinned"], -x["strength"], x["title"]),
    )[:4]
    global_items = sorted(
        [i for i in items if i["scope"] == "global"],
        key=lambda x: (not x["pinned"], -x["strength"], x["title"]),
    )[:4]

    lines = [
        f"Shared memory store: `{store.as_posix()}` ({len(items)} active). "
        'Use `agent-memory recall "<query>"` / `agent-memory write --kind <kind> --title "..." --body "..."`.',
    ]
    if proj_items:
        lines.append("Project memories: " + "; ".join(f"[{i['kind']}] {i['title']}" for i in proj_items))
    if global_items:
        lines.append("Top global memories: " + "; ".join(f"[{i['kind']}] {i['title']}" for i in global_items))
    return "\n".join(lines)


def discover_agents(is_agy: bool) -> list[tuple[str, str]]:
    """Scans installed subagent Markdown files and returns sorted (name, description) pairs."""
    if "AGENTIC_AGENTS_DIR" in os.environ:
        raw_dir = os.environ["AGENTIC_AGENTS_DIR"].strip()
        dirs = [Path(raw_dir)] if raw_dir else []
    else:
        home = Path(os.environ.get("HOME") or os.environ.get("USERPROFILE") or str(Path.home()))
        if is_agy:
            dirs = [home / ".gemini" / "config" / "agents"]
            plugins_dir = home / ".gemini" / "config" / "plugins"
            if plugins_dir.is_dir():
                dirs.extend(sorted(p for p in plugins_dir.glob("*/agents") if p.is_dir()))
        else:
            dirs = [home / ".claude" / "agents"]

    seen: set[str] = set()
    found: list[tuple[str, str]] = []
    for d in dirs:
        if not d.is_dir():
            continue
        for md in sorted(d.glob("*.md")):
            try:
                fm, _ = split_frontmatter(md.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            name = " ".join(str(fm.get("name") or "").split())
            desc = " ".join(str(fm.get("description") or "").split())
            if not name or not desc or name in seen:
                continue
            if has_secret(name) or has_secret(desc):
                continue
            if len(desc) > 135:
                desc = desc[:132].rstrip() + "..."
            seen.add(name)
            found.append((name, desc))
    found.sort(key=lambda pair: pair[0].lower())
    return found


def agents_context_block(is_agy: bool) -> str:
    """Formats installed subagents into a compact SessionStart directory block."""
    agents = discover_agents(is_agy)
    if not agents:
        return ""
    header = (
        "Available subagents (delegate via invoke_subagent):"
        if is_agy
        else "Available subagents (delegate via Agent tool):"
    )
    if len(agents) > 8:
        lines = [header, *(f"- {n}: {d}" for n, d in agents[:7]), f"- ... (+{len(agents) - 7} more installed agents)"]
    else:
        lines = [header, *(f"- {n}: {d}" for n, d in agents)]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", choices=("auto", "claude", "agy"), default="auto")
    args = ap.parse_args()

    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
        ev = json.loads(raw) if raw else {}
    except Exception:
        ev = {}
    if not isinstance(ev, dict):
        ev = {}

    is_agy = args.format == "agy" or (
        args.format == "auto" and any(k in ev for k in ("conversationId", "workspacePath", "agentId"))
    )
    cwd = ev.get("workspacePath") or ev.get("cwd") or os.getcwd()

    try:
        mem_block = memory_context_block(cwd)
    except Exception:
        mem_block = ""
    try:
        agents_block = agents_context_block(is_agy)
    except Exception:
        agents_block = ""
    parts = [p for p in (read_handoff(cwd), mem_block, agents_block) if p]
    msg = "\n\n".join(parts)

    if is_agy:
        out = {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]} if msg else {}
        print(json.dumps(out))
    elif msg:
        print(msg)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        if any(a == "--format=agy" for a in sys.argv) or ("--format" in sys.argv and "agy" in sys.argv):
            print("{}")
    sys.exit(0)
