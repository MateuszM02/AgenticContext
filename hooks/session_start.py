#!/usr/bin/env python3
"""SessionStart hook for Claude Code and Antigravity: injects active workspace handoff and shared memory index."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SECRETS = (
    r"sk-ant-(?:api03|admin01)-[\w-]{93}AA",
    r"gh[pousr]_[0-9A-Za-z]{36}",
    r"github_pat_\w{82}",
    r"\b(?:A3T[A-Z0-9]|AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16}\b",
    r"-----BEGIN[ A-Z0-9_-]{0,100}PRIVATE KEY(?: BLOCK)?-----",
    r"\bsk-(?:proj|svcacct|admin)-[\w-]{20,}",
    r"\bAIza[\w-]{35}\b",
    r"\bhf_[A-Za-z]{34}\b",
    r"xox[baprs]-[0-9A-Za-z-]{10,}",
    r"\b(?:sk|rk)_live_[A-Za-z0-9]{10,99}\b",
)


def has_secret(text: str) -> bool:
    return any(re.search(rx, text or "") for rx in SECRETS)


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
    scripts_dir = str(REPO / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import memory_store  # type: ignore

    store = memory_store.resolve_store(None)
    if not store.is_dir():
        return ""
    items = memory_store.load_entries(store)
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
    parts = [p for p in (read_handoff(cwd), mem_block) if p]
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
