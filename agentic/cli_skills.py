"""CLI handler for `agentic-context skills <sync|list|search|get|install|lint|sources>`."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from agentic.extensions import get_installed_extensions
from agentic.github_client import gh_raw, parse_repo
from agentic.skills_catalog import (
    SkillCatalog,
    install_skill_item,
    lint_skill_path,
    load_sources_config,
    save_sources_config,
    sync_source,
)
from agentic.skills_catalog.sync import sync_community_catalog


def _check_skills_ext(home: Path) -> bool:
    if "skills-hub" in get_installed_extensions(home):
        return True
    print("Install the 'skills-hub' extension first: agentic-context ext install skills-hub", file=sys.stderr)
    return False


def _cmd_sources(args: argparse.Namespace, home: Path, catalog: SkillCatalog) -> int:
    cfg = load_sources_config(home)
    sub = args.args[0] if args.args else "list"
    if sub == "list":
        data = {"sources": cfg["sources"], "community": cfg["community"]}
        print(json.dumps(data, indent=2) if args.json else "\n".join(
            [*(f"- {s['key']} ({s['kind']}): {s['owner']}/{s['repo']} [{'on' if s.get('enabled', True) else 'off'}]" for s in cfg["sources"]),
             f"- community: [{'on' if cfg['community'] else 'off'}]"]
        ))
        return 0
    if len(args.args) < 2:
        print(f"Error: skills sources {sub} requires a key", file=sys.stderr)
        return 2
    key = args.args[1]
    if key == "community":
        enable = sub in ("add", "enable")
        cfg["community"] = enable
        save_sources_config(cfg, home)
        if not enable:
            catalog.remove_source_data("community")
        print(f"community catalog {'enabled' if enable else 'disabled'}.")
        return 0
    sources = list(cfg["sources"])
    idx = next((i for i, s in enumerate(sources) if s.get("key") == key), -1)
    if sub == "add":
        if len(args.args) < 3:
            print("Error: skills sources add requires <key> <owner/repo> [skills|marketplace]", file=sys.stderr)
            return 2
        if idx >= 0:
            print(f"Error: source {key!r} already exists", file=sys.stderr)
            return 1
        owner, repo = parse_repo(args.args[2])
        kind = args.args[3] if len(args.args) >= 4 else "skills"
        if kind not in ("skills", "marketplace"):
            print(f"Error: invalid source kind {kind!r}", file=sys.stderr)
            return 2
        sources.append({"key": key, "owner": owner, "repo": repo, "kind": kind, "enabled": True})
    elif sub in ("enable", "disable", "remove"):
        if idx < 0:
            print(f"Error: unknown source {key!r}", file=sys.stderr)
            return 1
        if sub == "remove":
            sources.pop(idx)
            catalog.remove_source_data(key)
        else:
            sources[idx]["enabled"] = (sub == "enable")
            if sub == "disable":
                catalog.remove_source_data(key)
    else:
        print(f"Error: unknown sources action {sub!r}", file=sys.stderr)
        return 2
    cfg["sources"] = sources
    save_sources_config(cfg, home)
    print(f"Updated sources ({len(sources)} configured).")
    return 0


def _resolve_item(catalog: SkillCatalog, ident: str) -> dict | None:
    item = catalog.get(ident)
    if item:
        return item
    matches = catalog.by_name(ident)
    return matches[0] if matches else None


def _cmd_lint(args: argparse.Namespace, _home: Path, _catalog: SkillCatalog) -> int:
    if not args.args:
        print("Error: skills lint requires <path>", file=sys.stderr)
        return 2
    rep = lint_skill_path(Path(args.args[0]))
    text = json.dumps(rep, indent=2) if args.json else f"{rep['file']}: score={rep['score']}/100 flags={rep['securityFlags']} problems={rep['problems']}"
    print(text)
    return 1 if rep["problems"] else 0


def _cmd_sync(args: argparse.Namespace, home: Path, catalog: SkillCatalog) -> int:
    cfg = load_sources_config(home)
    reports = [sync_source(catalog, s, force=bool(args.force)) for s in cfg["sources"]]
    if cfg["community"]:
        reports.append(sync_community_catalog(catalog))
    if args.json:
        print(json.dumps(reports, indent=2))
    else:
        for r in reports:
            items = f" ({r.get('items')} items)" if "items" in r else ""
            err = f" [{r.get('error')}]" if r.get("error") else ""
            print(f"{r['source']}: {r['status']}{items}{err}")
    return 0


def _cmd_list_search(args: argparse.Namespace, _home: Path, catalog: SkillCatalog) -> int:
    q = " ".join(args.args) if args.action == "search" else ""
    hits = catalog.search(q, kind=args.kind, sources=[args.source] if args.source else None, limit=args.limit)
    if args.json:
        print(json.dumps(hits, indent=2))
    else:
        lines = [f"- [{h['kind']}] {h['name']} ({h['id']}): {h['description'][:140]}" for h in hits]
        print("\n".join(lines) if lines else "No matching items.")
    return 0


def _cmd_get(args: argparse.Namespace, _home: Path, catalog: SkillCatalog) -> int:
    if not args.args:
        print("Error: skills get requires <id-or-name>", file=sys.stderr)
        return 2
    item = _resolve_item(catalog, args.args[0])
    if not item:
        print(f"Error: item {args.args[0]!r} not found", file=sys.stderr)
        return 1
    out = dict(item)
    loc = item.get("location")
    if item["kind"] == "skill" and isinstance(loc, dict):
        prefix = f"{loc['path']}/" if loc.get("path") else ""
        out["content"] = gh_raw(loc["owner"], loc["repo"], loc["ref"], f"{prefix}SKILL.md")
    print(json.dumps(out, indent=2) if args.json else (out.get("content") or out.get("description") or item["name"]))
    return 0


def _cmd_install(args: argparse.Namespace, home: Path, catalog: SkillCatalog) -> int:
    if not args.args:
        print("Error: skills install requires <id-or-name>", file=sys.stderr)
        return 2
    item = _resolve_item(catalog, args.args[0])
    if not item:
        print(f"Error: item {args.args[0]!r} not found", file=sys.stderr)
        return 1
    res = install_skill_item(
        item,
        client=args.client,
        scope=args.scope,
        home=home,
        project_dir=Path.cwd() if args.scope == "project" else None,
        overwrite=bool(args.overwrite),
        accept_risks=bool(args.accept_risks),
    )
    print(json.dumps(res, indent=2))
    return 0 if res.get("installed") or res.get("instructions") else 1


_ACTION_HANDLERS = {
    "sources": _cmd_sources,
    "lint": _cmd_lint,
    "sync": _cmd_sync,
    "list": _cmd_list_search,
    "search": _cmd_list_search,
    "get": _cmd_get,
    "install": _cmd_install,
}


def cmd_skills(args: argparse.Namespace, home: Path | None = None) -> int:
    resolved_home = (home or Path.home()).resolve()
    if not getattr(args, "no_ext_check", False) and not _check_skills_ext(resolved_home):
        return 2
    handler = _ACTION_HANDLERS.get(args.action)
    if handler is None:
        return 2
    catalog = SkillCatalog(resolved_home / ".cache" / "agentic-context" / "skills.db")
    try:
        return handler(args, resolved_home, catalog)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        catalog.close()
