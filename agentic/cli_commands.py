"""Subcommand implementations for scripts/agentic_cli.py (facade re-exporting cli_update and cli_env)."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from agentic import REPO
from agentic.cli_browser import cmd_browser
from agentic.cli_coverage import cmd_coverage
from agentic.cli_env import _env_edit_interactive, _env_list_rows, _env_reload_hint, cmd_env
from agentic.cli_extensions import cmd_extensions
from agentic.cli_log import cmd_log
from agentic.cli_mcp import cmd_mcp
from agentic.cli_repo import cmd_repo
from agentic.cli_skills import cmd_skills
from agentic.cli_update import (
    _fetch_repo_state,
    _git_run,
    _handle_up_to_date,
    _print_update_notes,
    _resolve_upstream,
    _run_install_py,
    cmd_update,
)
from agentic.common import MANIFEST_REL, read_json

UNINSTALL_HELP = (
    "Usage: agentic-context uninstall [options]\n"
    "Removes AgenticContext configs, hooks, rules, skills, subagents, completions, launchers, and caches.\n"
    "Prompts (Enter = yes) before removing shared CLI tools or tracked Homebrew/winget packages.\n\n"
    "  -y, --yes               answer yes to every prompt\n"
    "  --keep-tools            keep shared CLI tools and optional CLIs\n"
    "  --keep-node-modules     keep repo node_modules/\n"
    "  --keep-system-deps      keep tracked Homebrew/winget packages\n"
    "  --home DIR              operate on DIR instead of $HOME (non-interactive)\n\n"
    "Env: AGENTIC_CONTEXT_AUTO_UNINSTALL=1 answers yes to every prompt automatically."
)
_WIN_UNINSTALL_FLAGS = {
    "-y": "-Yes",
    "--yes": "-Yes",
    "--keep-tools": "-KeepTools",
    "--keep-node-modules": "-KeepNodeModules",
    "--keep-system-deps": "-KeepSystemDeps",
}

__all__ = [
    "UNINSTALL_HELP",
    "_env_edit_interactive",
    "_env_list_rows",
    "_env_reload_hint",
    "_fetch_repo_state",
    "_git_run",
    "_handle_up_to_date",
    "_print_update_notes",
    "_resolve_upstream",
    "_run_install_py",
    "cmd_browser",
    "cmd_budget",
    "cmd_completion",
    "cmd_coverage",
    "cmd_env",
    "cmd_extensions",
    "cmd_harden_repo",
    "cmd_impact",
    "cmd_lint_os",
    "cmd_log",
    "cmd_mcp",
    "cmd_repo",
    "cmd_skills",
    "cmd_status",
    "cmd_tools",
    "cmd_update",
    "cmd_usage",
    "cmd_version",
    "run_uninstall_subcmd",
]


def _fmt_sha(git_info: dict[str, str]) -> str:
    if not git_info.get("commit"):
        return ""
    br = f", {git_info['branch']}" if git_info.get("branch") else ""
    return f" ({git_info['commit']}{br})"


def cmd_version(args: argparse.Namespace, repo: Path = REPO, home: Path | None = None) -> int:
    from agentic.installer.cli_meta import check_install_mismatch, read_git_head_info, read_version

    resolved_home = (home or Path.home()).resolve()
    ver = read_version(repo)
    git_info = read_git_head_info(repo)
    manifest = read_json(resolved_home / MANIFEST_REL)
    mismatch = check_install_mismatch(repo=repo, home=resolved_home)
    payload = {
        "version": ver,
        "commit": git_info["commit"],
        "branch": git_info["branch"],
        "repo": str(repo),
        "installed_version": str(manifest.get("version") or ""),
        "installed_commit": str(manifest.get("commit") or ""),
        "mismatch": mismatch,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0
    print(f"agentic-context v{ver}{_fmt_sha(git_info)}")
    print(f"  Repo:      {repo}")
    if manifest:
        inst_sha = f" ({manifest.get('commit')})" if manifest.get("commit") else ""
        print(f"  Installed: v{manifest.get('version') or '?'}{inst_sha}")
    else:
        print("  Installed: manifest not recorded yet (run install.py)")
    print(f"  [MISMATCH] {mismatch}" if mismatch else "  Status:    up to date")
    return 0


def _collect_memory_status(resolved_home: Path, custom_home: bool) -> dict:
    from agentic.memory import compute_stats, load_entries, resolve_default_memory_dir

    env = (
        {k: v for k, v in os.environ.items() if k not in ("APPFORGE_MEMORY_DIR", "BACKUP321_COMMON_DIR")}
        if custom_home
        else None
    )
    store = resolve_default_memory_dir(home=resolved_home, env=env)
    mem_stats = compute_stats(store) if store.is_dir() else {"entries": 0, "textMB": 0.0}
    quarantine = (store / "archive" / "unparsed-conflicts").resolve()
    conflicts = (
        [p for p in store.rglob("*.conflict*") if p.is_file() and quarantine not in p.resolve().parents]
        if store.is_dir()
        else []
    )
    active_entries = load_entries(store) if store.is_dir() else []
    return {
        "store": str(store),
        "exists": store.is_dir(),
        "entries": len(active_entries),
        "textMB": mem_stats["textMB"],
        "pendingConflicts": len(conflicts),
        "sync_tag": "backup321 shared" if "backup321" in store.parts else "local repo store",
    }


def _collect_target_status(resolved_home: Path) -> tuple[dict[str, bool], bool]:
    targets = {
        "claude_md": (resolved_home / ".claude" / "CLAUDE.md").is_file(),
        "claude_settings": (resolved_home / ".claude" / "settings.json").is_file(),
        "gemini_md": (resolved_home / ".gemini" / "GEMINI.md").is_file(),
        "gemini_mcp": (resolved_home / ".gemini" / "config" / "mcp_config.json").is_file(),
        "gemini_hooks": (resolved_home / ".gemini" / "config" / "hooks.json").is_file(),
        "antigravity_cli_settings": (resolved_home / ".gemini" / "antigravity-cli" / "settings.json").is_file(),
        "antigravity_plugin": (resolved_home / ".gemini" / "config" / "plugins" / "agentic-context").is_dir(),
    }
    git_hook_ok = False
    gitconfig = resolved_home / ".gitconfig"
    if gitconfig.is_file() and shutil.which("git"):
        r_hk = subprocess.run(
            ["git", "config", "--file", str(gitconfig), "core.hooksPath"],
            capture_output=True, text=True, check=False,
        )
        git_hook_ok = r_hk.returncode == 0 and bool(r_hk.stdout.strip())
    return targets, git_hook_ok


def cmd_status(args: argparse.Namespace, repo: Path = REPO, home: Path | None = None) -> int:
    from agentic.installer.cli_meta import check_install_mismatch, read_git_head_info, read_version

    resolved_home = (home or Path.home()).resolve()
    ver = read_version(repo)
    git_info = read_git_head_info(repo)
    manifest = read_json(resolved_home / MANIFEST_REL)
    mismatch = check_install_mismatch(repo=repo, home=resolved_home)
    mem = _collect_memory_status(resolved_home, custom_home=home is not None)
    targets, git_hook_ok = _collect_target_status(resolved_home)

    payload = {
        "version": ver,
        "commit": git_info["commit"],
        "branch": git_info["branch"],
        "repo": str(repo),
        "installed_manifest": bool(manifest),
        "mismatch": mismatch,
        "memory": {k: v for k, v in mem.items() if k != "sync_tag"},
        "targets": targets,
        "git_precommit_hook": git_hook_ok,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0
    print(f"AgenticContext v{ver}{_fmt_sha(git_info)}  |  {repo}")
    print(f"Install state:  {'recorded' if manifest else 'not installed yet'}" + (f"  [MISMATCH: {mismatch}]" if mismatch else ""))
    print(f"Memory store:   {mem['store']} ({mem['sync_tag']})")
    print(f"  Entries:      {mem['entries']} ({mem['textMB']} MB), pending conflicts: {mem['pendingConflicts']}")
    installed = [k for k, v in targets.items() if v]
    print(f"Targets:        {', '.join(installed) if installed else 'none found'}")
    print(f"Git hook:       {'enabled' if git_hook_ok else 'not enabled'}")
    return 0


def cmd_budget(args: argparse.Namespace, repo: Path = REPO, home: Path | None = None) -> int:
    from agentic.budget import compute_budget, format_budget

    resolved_home = (Path(args.home) if args.home else (home or Path.home())).resolve()
    report = compute_budget(resolved_home, repo=repo, run_bench=bool(args.bench))
    print(json.dumps(report, indent=2) if args.json else format_budget(report))
    return 0


def cmd_tools(args: argparse.Namespace, home: Path | None = None) -> int:
    from agentic.tools_mgr import format_tools, list_tools, set_tool_state

    resolved_home = (Path(args.home) if args.home else (home or Path.home())).resolve()
    bin_dir = resolved_home / ".local" / "bin"
    action = args.action or "list"
    if action == "list":
        items = list_tools(resolved_home, bin_dir=bin_dir)
        print(json.dumps(items, indent=2) if args.json else format_tools(items))
        return 0
    if not args.name:
        print(f"ERROR: `agentic-context tools {action}` requires a tool name.", file=sys.stderr)
        return 2
    try:
        res = set_tool_state(args.name, action == "enable", resolved_home, bin_dir=bin_dir, agent=args.agent)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        where = ", ".join(res["changed"]) if res["changed"] else "no matching config updated"
        print(f"{res['name']}: {'enabled' if res['enabled'] else 'disabled'} ({where})")
    return 0


def _cmd_usage_guard(args: argparse.Namespace, home: Path | None = None) -> int:
    from agentic.usage import load_quota_guard_config, save_quota_guard_config

    resolved_home = (Path(args.home) if getattr(args, "home", None) else home)
    gact = getattr(args, "guard_action", None) or "status"
    try:
        if gact == "enable":
            cfg = save_quota_guard_config(
                enabled=True,
                weekly_pct=getattr(args, "weekly", None),
                session_pct=getattr(args, "session", None),
                mode=getattr(args, "mode", None),
                home=resolved_home,
            )
        elif gact == "disable":
            cfg = save_quota_guard_config(enabled=False, home=resolved_home)
        else:
            cfg = load_quota_guard_config(home=resolved_home)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(cfg, indent=2))
        return 0
    state = "enabled" if cfg["enabled"] else "disabled"
    print(
        f"quota guard: {state} "
        f"(weekly < {cfg['weekly_pct']:g}%, session/5h < {cfg['session_pct']:g}%, mode={cfg['mode']})"
    )
    return 0


def cmd_usage(args: argparse.Namespace, home: Path | None = None) -> int:
    resolved_home = home or (Path(args.home).expanduser().resolve() if getattr(args, "home", None) else None)
    if getattr(args, "action", None) == "guard":
        return _cmd_usage_guard(args, home=resolved_home)
    from agentic.usage import evaluate_usage_alert, get_provider_usage, refresh_agy_usage

    providers = ("agy", "claude", "codex", "cursor") if args.provider == "all" else (args.provider,)
    if args.refresh and "agy" in providers:
        refresh_agy_usage(sync=True)

    rows: dict[str, dict] = {}
    for prov in providers:
        snap = get_provider_usage(prov, home=resolved_home, allow_bg_refresh=False)
        if prov == "agy":
            gem = evaluate_usage_alert("agy", active_pool="gemini", home=resolved_home, allow_bg_refresh=False, snap=snap)
            tp = evaluate_usage_alert("agy", active_pool="3p", home=resolved_home, allow_bg_refresh=False, snap=snap)
            rows[prov] = {
                "available": bool(gem or tp),
                "pools": {
                    "gemini": gem,
                    "3p": {**tp, "note": "do not invoke/switch (extremely low 3p quota)"} if tp else None,
                },
            }
        else:
            alert = evaluate_usage_alert(prov, home=resolved_home, allow_bg_refresh=False, snap=snap)
            rows[prov] = {"available": bool(alert), "alert": alert}

    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    for prov in providers:
        info = rows[prov]
        if prov == "agy":
            gem = info["pools"]["gemini"]
            tp = info["pools"]["3p"]
            if not gem and not tp:
                print("agy: unavailable (run `agentic-context usage --refresh` while signed in)")
                continue
            if gem:
                print(f"agy (gemini): [{gem['level']}] {gem['summary']}")
            if tp:
                print(f"agy (3p):     [{tp['level']}] {tp['summary']} — do not invoke Claude/GPT in Antigravity")
        elif info["alert"]:
            al = info["alert"]
            print(f"{prov}: [{al['level']}] {al['summary']}")
        elif prov == "cursor":
            print("cursor: unavailable (no official CLI/hook quota source)")
        else:
            print(f"{prov}: unavailable (no cached quota snapshot yet)")
    return 0


def cmd_harden_repo(args: argparse.Namespace) -> int:
    from agentic.repo_harden import detect_current_repo, harden_repo, list_owned_repos

    if args.all:
        try:
            targets = list_owned_repos(visibility=args.visibility)
        except RuntimeError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
    elif args.repo:
        targets = [args.repo]
    else:
        cur = detect_current_repo(Path.cwd())
        if not cur:
            print("Error: could not detect GitHub repo from current directory; pass OWNER/REPO or --all", file=sys.stderr)
            return 1
        targets = [cur]

    results = [harden_repo(r, dry_run=args.dry_run) for r in targets]
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for res in results:
            extra = f" | collabs: {', '.join(res['extra_collaborators'])}" if res.get("extra_collaborators") else ""
            if res["status"] in ("skipped (archived)", "skipped (empty)", "error"):
                detail = f" ({res.get('error', '')})" if res.get("error") else ""
                print(f"{res['repo']}: {res['status']}{detail}")
            else:
                print(
                    f"{res['repo']} ({res.get('branch', 'main')}): [{res['status']}] "
                    f"protection={res['protection']} actions={res['actions']} settings={res['repo_settings']}{extra}"
                )
    return 1 if any(r["status"] in ("error", "partial") for r in results) else 0


def cmd_lint_os(args: argparse.Namespace, repo: Path = REPO) -> int:
    from agentic.cross_os_lint import lint_paths

    del repo
    targets = [Path(p) for p in (args.paths or [str(Path.cwd())])]
    findings = lint_paths(targets, root=Path.cwd())
    want_shells = bool(getattr(args, "shells", False))
    want_completions = bool(getattr(args, "completions", False))
    if want_shells or want_completions:
        from agentic.shell_lint import lint_shell_paths

        findings.extend(
            lint_shell_paths(
                targets,
                root=Path.cwd(),
                check_shells=want_shells,
                check_completions=want_completions,
            )
        )
    if args.json:
        print(json.dumps(findings, indent=2))
    else:
        for item in findings:
            print(f"{item['file']}:{item['line']} [{item['rule']}] {item['message']}")
        if not findings:
            print("OK: no cross-OS lint findings.")
    return 1 if findings else 0


def cmd_impact(args: argparse.Namespace, repo: Path = REPO) -> int:
    from agentic.impact import analyze_impact, format_impact

    report = analyze_impact(repo, list(args.paths))
    print(json.dumps(report, indent=2) if args.json else format_impact(report))
    return 0


def cmd_completion(args: argparse.Namespace, repo: Path = REPO) -> int:
    from agentic.installer.cli_meta import COMPLETION_FILES

    path = repo / "completions" / COMPLETION_FILES[args.shell]
    if not path.is_file():
        print(f"Error: completion script not found at {path}", file=sys.stderr)
        return 1
    sys.stdout.write(path.read_text(encoding="utf-8"))
    return 0


def run_uninstall_subcmd(rest: list[str], repo: Path = REPO) -> int:
    if any(a in ("-h", "--help") for a in rest):
        print(UNINSTALL_HELP)
        return 0
    if "--home" in rest or any(a.startswith("--home=") for a in rest):
        py_args = [a for a in rest if a not in ("-y", "--yes", "--keep-system-deps")]
        return subprocess.run([sys.executable, "-I", str(repo / "uninstall.py"), *py_args], cwd=repo).returncode
    if os.name == "nt":
        ps_args = [_WIN_UNINSTALL_FLAGS.get(a, a) for a in rest]
        return subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(repo / "uninstall.ps1"), *ps_args],
            cwd=repo,
        ).returncode
    from agentic.common import find_bash

    return subprocess.run([find_bash() or "bash", str(repo / "uninstall.sh"), *rest], cwd=repo).returncode
