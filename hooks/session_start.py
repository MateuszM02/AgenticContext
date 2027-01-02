#!/usr/bin/env python3
"""SessionStart hook for Claude Code, Antigravity, Codex, Copilot, and Cursor: injects workspace handoff and shared memory index."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.common import is_real_user_home as _is_real_user_home, is_temp_dir, strip_jsonc  # noqa: E402
from agentic.memory.paths import resolve_store  # noqa: E402
from agentic.memory.recall import _truncate_body, matching_project_keys  # noqa: E402
from agentic.memory.store import load_entries  # noqa: E402
from agentic.security import has_secret  # noqa: E402
from agentic.yaml_frontmatter import parse_memory_md, split_frontmatter  # noqa: E402

_OPTIONAL_CLIS = (
    ("codebase-memory-mcp", "code graph"),
    ("fast-anything", "profiler"),
    ("skillspector", "skill audit"),
    ("web-research", "clean web text"),
    ("ruff", "Python lint"),
    ("sqlite-utils", "SQLite CLI"),
    ("actionlint", "GHA lint"),
    ("sg", "AST search"),
    ("hurl", "HTTP tests"),
    ("agent-browser", "headless browser"),
    ("mcp2cli", "MCP/OpenAPI CLI"),
)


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


def _layer_is_stale(layer_dir: Path, idx_mtime: int) -> bool:
    if not layer_dir.is_dir():
        return False
    if layer_dir.stat().st_mtime_ns > idx_mtime:
        return True
    try:
        for entry in layer_dir.iterdir():
            if entry.suffix == ".md" and entry.stat().st_mtime_ns > idx_mtime:
                return True
    except OSError:
        return True
    return False


def _index_is_fresh(store: Path, idx_file: Path) -> bool:
    idx_mtime = idx_file.stat().st_mtime_ns
    for layer in ("episodic", "buffer", "semantic"):
        if _layer_is_stale(store / "global" / layer, idx_mtime):
            return False
    proj_root = store / "projects"
    if not proj_root.is_dir():
        return True
    if proj_root.stat().st_mtime_ns > idx_mtime:
        return False
    for p in proj_root.iterdir():
        if any(_layer_is_stale(p / layer, idx_mtime) for layer in ("episodic", "buffer", "semantic")):
            return False
    return True


def _parse_index_line(line: str, cur_scope: str) -> dict | None:
    if not line.startswith("- ["):
        return None
    body = line[2:]
    tail = [p.strip() for p in body.rsplit(" | ", 3)]
    if len(tail) < 4:
        return None
    # Handle optional "| pinned |" field without splitting titles that contain " | ".
    if tail[-2] == "pinned":
        tail = [p.strip() for p in body.rsplit(" | ", 4)]
        if len(tail) < 5:
            return None
        head, mem_id, strength_s, _, file_part = tail
        pinned = True
    else:
        head, mem_id, strength_s, file_part = tail
        pinned = False
    if "]" not in head or not head.startswith("["):
        return None
    kind, title = head[1:].split("]", 1)
    try:
        strength = float(strength_s)
    except ValueError:
        return None
    pk = None
    if cur_scope == "project" and mem_id.startswith("project:"):
        segs = mem_id.split(":", 2)
        pk = segs[1] if len(segs) == 3 else None
    return {
        "id": mem_id,
        "hippo_id": mem_id.split(":")[-1],
        "scope": cur_scope or ("global" if mem_id.startswith("global:") else "project"),
        "project_key": pk,
        "kind": kind.strip(),
        "title": title.strip(),
        "body": "",
        "file": file_part if file_part.endswith(".md") else "",
        "strength": strength,
        "pinned": pinned or file_part == "pinned",
    }


def _load_from_index(store: Path) -> list[dict] | None:
    """Fast-paths SessionStart memory summary from pre-built INDEX.md when present and fresh."""
    idx_file = store / "INDEX.md"
    if not idx_file.is_file():
        return None
    try:
        if not _index_is_fresh(store, idx_file):
            return None
        raw = idx_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    items: list[dict] = []
    cur_scope = ""
    for line in raw.splitlines():
        if line.startswith("## "):
            cur_scope = "global" if line[3:].strip() == "Global" else "project"
            continue
        parsed = _parse_index_line(line, cur_scope)
        if parsed is not None:
            items.append(parsed)
    return items


def _entry_snippet(store: Path, item: dict, max_chars: int = 120) -> str:
    body = str(item.get("body") or "")
    if not body and item.get("file"):
        fp = store / str(item["file"])
        try:
            if fp.is_file():
                _, body = parse_memory_md(fp)
                lines = body.splitlines()
                body = "\n".join(lines[1:]).strip() if len(lines) > 1 else ""
        except OSError:
            body = ""
    if not body or has_secret(body):
        return ""
    return _truncate_body(body, max_chars)


def memory_context_block(cwd: str) -> str:
    store = resolve_store(None)
    if not store.is_dir():
        return ""
    items = _load_from_index(store)
    if items is None:
        items = load_entries(store)
    if not items:
        return ""

    proj_keys = matching_project_keys(store, cwd)
    proj_items = [
        i for i in items
        if i["scope"] == "project" and i["project_key"] in proj_keys and not has_secret(i["title"])
    ]
    proj_items.sort(
        key=lambda x: (x["kind"] not in ("pitfall", "decision"), not x["pinned"], -x["strength"], x["title"])
    )
    proj_items = proj_items[:3]

    global_items = [i for i in items if i["scope"] == "global" and not has_secret(i["title"])]
    global_items.sort(key=lambda x: (not x["pinned"], -x["strength"], x["title"]))
    global_items = global_items[:2]

    lines = [
        f"Shared memory store: `{store.as_posix()}` ({len(items)} active; JIT recall active). "
        'Use `agent-memory recall "<query>"` / `agent-memory write --kind <kind> --title "..." --body "..."`.',
    ]
    if proj_items:
        formatted = []
        for i in proj_items:
            hid = i.get("hippo_id") or str(i.get("id") or "").split(":")[-1]
            snip = _entry_snippet(store, i, 120)
            label = f"[{i['kind']}] {i['title']} ({hid})" if hid else f"[{i['kind']}] {i['title']}"
            formatted.append(f"{label}: {snip}" if snip else label)
        lines.append("Project memories: " + "; ".join(formatted))
    if global_items:
        lines.append("Top global memories: " + "; ".join(f"[{i['kind']}] {i['title']}" for i in global_items))
    return "\n".join(lines)


def _parse_codex_toml_agent(path: Path) -> tuple[str, str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ("", "")
    import re

    m_name = re.search(r'(?m)^\s*name\s*=\s*"([^"]+)"', text)
    m_desc = re.search(r'(?m)^\s*description\s*=\s*"([^"]+)"', text)
    name = m_name.group(1) if m_name else path.stem
    desc = m_desc.group(1) if m_desc else ""
    return (name, desc)


def _resolve_agent_dirs(eff: str) -> tuple[list[Path], str]:
    if "AGENTIC_AGENTS_DIR" in os.environ:
        raw_dir = os.environ["AGENTIC_AGENTS_DIR"].strip()
        return ([Path(raw_dir)] if raw_dir else []), "*.md"
    home = Path(os.environ.get("HOME") or os.environ.get("USERPROFILE") or str(Path.home()))
    if eff == "codex":
        return [home / ".codex" / "agents"], "*.toml"
    if eff == "copilot":
        return [home / ".copilot" / "agents"], "*.agent.md"
    if eff == "cursor":
        return [home / ".cursor" / "agents"], "*.md"
    if eff != "agy":
        return [home / ".claude" / "agents"], "*.md"
    dirs = [home / ".gemini" / "config" / "agents"]
    plugins_dir = home / ".gemini" / "config" / "plugins"
    if plugins_dir.is_dir():
        for p in sorted(plugins_dir.glob("*/agents")):
            pj = p.parent / "plugin.json"
            if p.is_dir() and not _is_plugin_disabled(pj):
                dirs.append(p)
    return dirs, "*.md"


def _is_plugin_disabled(plugin_json: Path) -> bool:
    if not plugin_json.is_file():
        return False
    try:
        pmeta = json.loads(strip_jsonc(plugin_json.read_text(encoding="utf-8", errors="replace")))
        return isinstance(pmeta, dict) and pmeta.get("disabled") is True
    except Exception:
        return False


def _read_agent_summary(fpath: Path, pattern: str) -> tuple[str, str] | None:
    if pattern == "*.toml":
        raw_name, raw_desc = _parse_codex_toml_agent(fpath)
    else:
        try:
            fm, _ = split_frontmatter(fpath.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return None
        raw_name, raw_desc = str(fm.get("name") or ""), str(fm.get("description") or "")
    name, desc = " ".join(raw_name.split()), " ".join(raw_desc.split())
    if not name or not desc or has_secret(name) or has_secret(desc):
        return None
    return (name, desc[:87].rstrip() + "..." if len(desc) > 90 else desc)


def discover_agents(is_agy: bool, target: str = "") -> list[tuple[str, str]]:
    """Scans installed subagent files for the active runtime and returns sorted (name, description) pairs."""
    dirs, pattern = _resolve_agent_dirs(target or ("agy" if is_agy else "claude"))
    seen: set[str] = set()
    found: list[tuple[str, str]] = []
    for d in dirs:
        if not d.is_dir():
            continue
        for fpath in sorted(d.glob(pattern)):
            summary = _read_agent_summary(fpath, pattern)
            if summary and summary[0] not in seen:
                seen.add(summary[0])
                found.append(summary)
    found.sort(key=lambda pair: pair[0].lower())
    return found


def agents_context_block(is_agy: bool, target: str = "") -> str:
    """Formats installed subagents into a compact SessionStart directory block."""
    if os.environ.get("AGENTIC_DISABLE_AGENTS_HINT") == "1":
        return ""
    eff = target or ("agy" if is_agy else "claude")
    agents = discover_agents(is_agy, eff)
    if not agents:
        return ""
    hint_map = {
        "agy": "delegate via invoke_subagent",
        "claude": "delegate via Agent tool",
        "codex": "installed in ~/.codex/agents",
        "copilot": "installed in ~/.copilot/agents",
        "cursor": "installed in ~/.cursor/agents",
    }
    header = f"Available subagents ({hint_map.get(eff, 'delegate via subagent tool')}):"
    if eff in ("codex", "copilot", "cursor") and len(agents) > 5:
        return f"Available subagents ({hint_map[eff]}): {', '.join(n for n, _ in agents)}"
    if len(agents) > 8:
        rest = ", ".join(n for n, _ in agents[7:])
        lines = [header, *(f"- {n}: {d}" for n, d in agents[:7]), f"- ... (+{len(agents) - 7} more installed agents): {rest}"]
    else:
        lines = [header, *(f"- {n}: {d}" for n, d in agents)]
    return "\n".join(lines)


def _resolve_skill_dirs(eff: str) -> list[Path]:
    home = Path(os.environ.get("HOME") or os.environ.get("USERPROFILE") or str(Path.home()))
    if eff == "codex":
        return [home / ".agents" / "skills", home / ".codex" / "skills"]
    if eff == "copilot":
        return [home / ".copilot" / "skills"]
    if eff == "cursor":
        return [home / ".cursor" / "skills"]
    if eff != "agy":
        return [home / ".claude" / "skills"]
    dirs = [home / ".gemini" / "config" / "skills"]
    plugins_dir = home / ".gemini" / "config" / "plugins"
    if plugins_dir.is_dir():
        for p in sorted(plugins_dir.glob("*/skills")):
            if p.is_dir() and not _is_plugin_disabled(p.parent / "plugin.json"):
                dirs.append(p)
    return dirs


def discover_skills(is_agy: bool, target: str = "") -> list[str]:
    """Scans installed skill directories for the active runtime and returns sorted unique skill names."""
    seen: set[str] = set()
    for d in _resolve_skill_dirs(target or ("agy" if is_agy else "claude")):
        if not d.is_dir():
            continue
        for entry in sorted(d.iterdir()):
            skill_md = entry / "SKILL.md"
            if not entry.is_dir() or not skill_md.is_file():
                continue
            try:
                fm, _ = split_frontmatter(skill_md.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            name = " ".join(str(fm.get("name") or entry.name).split())
            desc = " ".join(str(fm.get("description") or "").split())
            if not name or has_secret(name) or has_secret(desc):
                continue
            seen.add(name)
    return sorted(seen, key=str.lower)


def skills_context_block(is_agy: bool, target: str = "") -> str:
    """Formats installed skills as one compact line for runtimes without native <skills> injection."""
    if os.environ.get("AGENTIC_DISABLE_SKILLS_HINT") == "1":
        return ""
    eff = target or ("agy" if is_agy else "claude")
    skills = discover_skills(is_agy, eff)
    if not skills:
        return ""
    hint_map = {
        "codex": "installed in ~/.agents/skills",
        "copilot": "installed in ~/.copilot/skills",
        "cursor": "installed in ~/.cursor/skills",
        "claude": "installed in ~/.claude/skills",
        "agy": "installed in ~/.gemini/config/skills",
    }
    return f"Available skills ({hint_map.get(eff, 'installed skills')}): {', '.join(skills)}"


def discover_optional_tools(is_agy: bool) -> tuple[list[tuple[str, str]], list[str]]:
    """Finds installed on-demand CLIs and disabled Antigravity plugins (0 startup tokens)."""
    if os.environ.get("AGENTIC_DISABLE_TOOLS_HINT") == "1":
        return ([], [])
    home = Path(os.environ.get("HOME") or os.environ.get("USERPROFILE") or str(Path.home()))
    is_real_home = _is_real_user_home(home)
    local_bin = home / ".local" / "bin"
    clis: list[tuple[str, str]] = []
    for name, role in _OPTIONAL_CLIS:
        local_hit = (local_bin / name).is_file() or (local_bin / f"{name}.exe").is_file() or (local_bin / f"{name}.cmd").is_file()
        if local_hit or (is_real_home and shutil.which(name)):
            clis.append((name, role))

    disabled_plugins: list[str] = []
    if is_agy:
        plugins_dir = home / ".gemini" / "config" / "plugins"
        if plugins_dir.is_dir():
            for pj in sorted(plugins_dir.glob("*/plugin.json")):
                try:
                    meta = json.loads(strip_jsonc(pj.read_text(encoding="utf-8", errors="replace")))
                except Exception:
                    continue
                if isinstance(meta, dict) and meta.get("disabled") is True:
                    disabled_plugins.append(pj.parent.name)
    return (clis, disabled_plugins)


def optional_tools_block(is_agy: bool) -> str:
    """Formats installed on-demand CLIs and disabled plugins as a single compact line."""
    clis, disabled_plugins = discover_optional_tools(is_agy)
    segs: list[str] = []
    if clis:
        segs.append("CLIs " + ", ".join(f"`{n}` ({r})" for n, r in clis))
    if disabled_plugins:
        segs.append("off plugins (toggle via customization://<dir>): " + ", ".join(disabled_plugins))
    if not segs:
        return ""
    return "On-demand tools (0-token until used): " + "; ".join(segs) + "."


def usage_context_block(
    target: str,
    ev: dict | None = None,
    cwd: str = "",
    *,
    allow_bg_refresh: bool | None = None,
    read_only: bool = False,
) -> str:
    """Returns compact subscription quota warning (0 tokens when healthy unless AGENTIC_USAGE_SHOW_HEALTHY=1)."""
    explicit_cache = bool(os.environ.get("AGENTIC_USAGE_CACHE_FILE", "").strip())
    eff_cwd = cwd or str((ev or {}).get("workspacePath") or (ev or {}).get("cwd") or "")
    if eff_cwd and not explicit_cache and is_temp_dir(eff_cwd, empty_is_temp=False):
        return ""
    from agentic.usage import evaluate_quota_guard, evaluate_usage_alert

    eff_bg = (target == "agy") if allow_bg_refresh is None else allow_bg_refresh
    guard = evaluate_quota_guard(target, ev=ev, allow_bg_refresh=eff_bg, read_only=read_only)
    if guard and guard["triggered"]:
        return guard["message"]
    alert = evaluate_usage_alert(target, ev=ev, allow_bg_refresh=eff_bg, read_only=read_only)
    if not alert:
        return ""
    if alert["level"] in ("warn", "critical"):
        return alert["message"]
    if alert["level"] == "ok" and os.environ.get("AGENTIC_USAGE_SHOW_HEALTHY") == "1":
        return alert["message"]
    return ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", choices=("auto", "claude", "agy"), default="auto")
    ap.add_argument("--target", choices=("auto", "claude", "agy", "codex", "copilot", "cursor"), default="auto")
    ap.add_argument("--no-agents-hint", action="store_true", help="omit subagent directory when runtime injects it natively")
    ap.add_argument("--no-skills-hint", action="store_true", help="omit skills directory line")
    args = ap.parse_args()

    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
        ev = json.loads(raw) if raw else {}
    except Exception:
        ev = {}
    if not isinstance(ev, dict):
        ev = {}

    is_agy = args.target == "agy" or args.format == "agy" or (
        args.target == "auto" and args.format == "auto" and any(k in ev for k in ("conversationId", "workspacePath", "agentId"))
    )
    if ev.get("agentId"):
        if is_agy:
            print("{}")
        return
    eff_target = args.target if args.target != "auto" else ("agy" if is_agy else "claude")
    cwd = ev.get("workspacePath") or (ev.get("workspacePaths") or [""])[0] or ev.get("cwd") or os.getcwd()

    try:
        mem_block = memory_context_block(cwd)
    except Exception:
        mem_block = ""
    if args.no_agents_hint:
        agents_block = ""
    else:
        try:
            agents_block = agents_context_block(is_agy, eff_target)
        except Exception:
            agents_block = ""
    if args.no_skills_hint or eff_target in ("claude", "agy"):
        skills_block = ""
    else:
        try:
            skills_block = skills_context_block(is_agy, eff_target)
        except Exception:
            skills_block = ""
    try:
        tools_block = optional_tools_block(is_agy)
    except Exception:
        tools_block = ""
    try:
        usage_block = usage_context_block(eff_target, ev, cwd=cwd)
    except Exception:
        usage_block = ""
    parts = [p for p in (read_handoff(cwd), mem_block, agents_block, skills_block, tools_block, usage_block) if p]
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
