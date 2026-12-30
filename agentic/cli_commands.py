"""Subcommand implementations for scripts/agentic_cli.py."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

from agentic import REPO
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


def _git_run(repo: Path, *args: str, timeout: int = 60) -> tuple[bool, str]:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_ASKPASS": "echo"}
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    return proc.returncode == 0, ((proc.stdout or "") + (proc.stderr or "")).strip()


def _run_install_py(repo: Path, extra_args: list[str] | None = None) -> int:
    return subprocess.run([sys.executable, "-I", str(repo / "install.py"), *(extra_args or [])], cwd=repo).returncode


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


def _resolve_upstream(repo: Path, read_git_head_info) -> tuple[str, str]:
    ok_up, up_out = _git_run(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if ok_up and "/" in up_out:
        remote, branch = up_out.split("/", 1)
        return remote, branch
    head_info = read_git_head_info(repo)
    if head_info["branch"] and head_info["branch"] != "detached":
        return "origin", head_info["branch"]
    return "origin", "main"


def _fetch_repo_state(repo: Path, remote: str, branch: str, emit: Callable[[str], None]) -> dict | None:
    emit(f"update: checking {remote}/{branch} for updates...")
    ok_ft, ft_err = _git_run(repo, "fetch", "--quiet", remote, branch)
    if not ok_ft:
        emit(f"ERROR: Could not fetch {remote}/{branch}: {ft_err}")
        return None
    _, head_sha = _git_run(repo, "rev-parse", "--short", "HEAD")
    _, remote_sha = _git_run(repo, "rev-parse", "--short", "FETCH_HEAD")
    ok_cnt, cnt_out = _git_run(repo, "rev-list", "--left-right", "--count", "HEAD...FETCH_HEAD")
    m = re.match(r"^(\d+)\s+(\d+)$", cnt_out) if ok_cnt else None
    ahead, behind = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    return {"head_sha": head_sha, "remote_sha": remote_sha, "ahead": ahead, "behind": behind}


def _handle_up_to_date(
    args: argparse.Namespace,
    repo: Path,
    resolved_home: Path,
    remote: str,
    branch: str,
    old_ver: str,
    state: dict,
    dirty: bool,
    install_flags: list[str],
    emit: Callable[[str], None],
    check_install_mismatch,
    run_install: Callable[[Path, list[str] | None], int],
) -> int:
    head_sha, remote_sha, ahead = state["head_sha"], state["remote_sha"], state["ahead"]
    if ahead > 0 and not args.force:
        emit(f"No need to update — already on newest version (v{old_ver}, commit {head_sha}; {ahead} unpushed commit(s)).")
        return 0
    if args.force and (ahead > 0 or dirty):
        if args.dry_run:
            emit(f"dry-run: would reset {repo} to {remote}/{branch} ({remote_sha}) and re-run install.py.")
            return 0
        emit(f"update: resetting {repo} to {remote}/{branch} ({remote_sha}) (--force)...")
        ok_rs, rs_err = _git_run(repo, "reset", "--hard", "FETCH_HEAD")
        if not ok_rs:
            emit(f"ERROR: git reset failed: {rs_err}")
            return 1
        return run_install(repo, [*install_flags, "--quiet-notes"])
    if not args.force and not check_install_mismatch(repo=repo, home=resolved_home):
        emit(f"No need to update — already on newest version (v{old_ver}, commit {head_sha}).")
        return 0
    if args.dry_run:
        emit(f"dry-run: repo is at v{old_ver} ({head_sha}); would re-run install.py to refresh configs/launchers.")
        return 0
    emit(f"update: refreshing install at v{old_ver} ({head_sha})...")
    return run_install(repo, install_flags)


def _print_update_notes(repo: Path, old_ver: str, new_ver: str, head_sha: str, new_sha: str, emit, parse_release_notes) -> None:
    notes = parse_release_notes(repo / "CHANGELOG.md", old_ver, new_ver)
    if not notes and head_sha and new_sha and head_sha != new_sha:
        _, log_txt = _git_run(repo, "log", "--format=%s (%h)", f"{head_sha}..HEAD")
        notes = [ln.strip() for ln in log_txt.splitlines() if ln.strip()]
    if notes:
        emit("What's new:")
        for item in notes:
            emit(f"  - {item}")


def cmd_update(
    args: argparse.Namespace,
    repo: Path = REPO,
    home: Path | None = None,
    emit: Callable[[str], None] = print,
    run_install: Callable[[Path, list[str] | None], int] | None = None,
) -> int:
    from agentic.installer.cli_meta import check_install_mismatch, parse_release_notes, read_git_head_info, read_version

    installer_fn = run_install or _run_install_py
    resolved_home = (home or Path.home()).resolve()
    if not (repo / ".git").exists() or not shutil.which("git"):
        emit("ERROR: Repository has no .git folder or git is not installed; pull manually and run install.py.")
        return 1
    ok_dirty, dirty_out = _git_run(repo, "status", "--porcelain")
    dirty = bool(dirty_out) if ok_dirty else False
    if dirty and not args.force:
        emit(f"ERROR: Local uncommitted changes found in {repo}. Commit or stash them first, or pass --force to reset.")
        return 1

    remote, branch = _resolve_upstream(repo, read_git_head_info)
    state = _fetch_repo_state(repo, remote, branch, emit)
    if state is None:
        return 1
    old_ver = read_version(repo)
    install_flags = [
        flag for flag, on in (
            ("--antigravity-plugin", args.antigravity_plugin),
            ("--with-git-hook", args.with_git_hook),
            ("--defaults", getattr(args, "defaults", False)),
        ) if on
    ]
    if state["behind"] == 0:
        return _handle_up_to_date(
            args, repo, resolved_home, remote, branch, old_ver, state, dirty,
            install_flags, emit, check_install_mismatch, installer_fn,
        )
    if state["ahead"] > 0 and not args.force:
        emit(f"ERROR: Local branch diverged from {remote}/{branch} ({state['ahead']} ahead, {state['behind']} behind). Resolve with git or pass --force.")
        return 1

    _, incoming = _git_run(repo, "log", "--format=  - %s (%h)", "HEAD..FETCH_HEAD")
    if args.dry_run:
        emit(f"dry-run: {state['behind']} update(s) available ({state['head_sha']} -> {state['remote_sha']}):")
        if incoming:
            emit(incoming)
        emit("dry-run: would pull updates and run install.py (no files changed).")
        return 0

    emit(f"update: pulling {state['behind']} update(s) ({state['head_sha']} -> {state['remote_sha']})...")
    pull_cmd = ("reset", "--hard", "FETCH_HEAD") if (args.force and (state["ahead"] > 0 or dirty)) else ("merge", "--ff-only", "FETCH_HEAD")
    ok_pull, pull_err = _git_run(repo, *pull_cmd)
    if not ok_pull:
        emit(f"ERROR: Failed to apply git update: {pull_err}")
        return 1

    new_ver = read_version(repo)
    _, new_sha = _git_run(repo, "rev-parse", "--short", "HEAD")
    rc = installer_fn(repo, [*install_flags, "--quiet-notes"])
    if rc != 0:
        emit(f"ERROR: Pulled v{new_ver} ({new_sha}), but install.py exited {rc}.")
        return rc
    emit(f"Updated AgenticContext from v{old_ver} ({state['head_sha']}) to v{new_ver} ({new_sha}).")
    _print_update_notes(repo, old_ver, new_ver, state["head_sha"], new_sha, emit, parse_release_notes)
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


def cmd_usage(args: argparse.Namespace, home: Path | None = None) -> int:
    from agentic.usage import evaluate_usage_alert, get_provider_usage, refresh_agy_usage

    providers = ("agy", "claude", "codex", "cursor") if args.provider == "all" else (args.provider,)
    if args.refresh and "agy" in providers:
        refresh_agy_usage(sync=True)

    rows: dict[str, dict] = {}
    for prov in providers:
        snap = get_provider_usage(prov, home=home, allow_bg_refresh=False)
        if prov == "agy":
            gem = evaluate_usage_alert("agy", active_pool="gemini", home=home, allow_bg_refresh=False, snap=snap)
            tp = evaluate_usage_alert("agy", active_pool="3p", home=home, allow_bg_refresh=False, snap=snap)
            rows[prov] = {
                "available": bool(gem or tp),
                "pools": {
                    "gemini": gem,
                    "3p": {**tp, "note": "do not invoke/switch (extremely low 3p quota)"} if tp else None,
                },
            }
        else:
            alert = evaluate_usage_alert(prov, home=home, allow_bg_refresh=False, snap=snap)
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

    targets = [Path(p) for p in (args.paths or [str(Path.cwd())])]
    findings = lint_paths(targets, root=Path.cwd())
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


def _env_reload_hint(home: Path, print_fn: Callable[[str], None]) -> None:
    if os.name == "nt":
        print_fn("Saved to Windows User environment variables. Restart terminals and agents to pick up changes.")
    else:
        prof = ".zshrc" if (sys.platform == "darwin" or "zsh" in os.environ.get("SHELL", "")) else ".bashrc"
        print_fn(f"Saved. Run `source {home / prof}` and restart agents to pick up changes.")


def _env_list_rows(home: Path, repo: Path, is_temp_home: bool) -> list[dict[str, object]]:
    from agentic.installer.env_picker import MANAGED_ENV_SPECS, default_env_map, discover_local_env

    existing = discover_local_env(home, repo, include_process_env=not is_temp_home)
    defaults = default_env_map(home, repo, is_temp_home=is_temp_home)
    rows: list[dict[str, object]] = []
    for spec in MANAGED_ENV_SPECS:
        k = spec["key"]
        cur = existing.get(k) or ""
        dflt = defaults[k]
        effective = cur or dflt
        rows.append({
            "key": k,
            "kind": spec["kind"],
            "description": spec["description"],
            "value": cur,
            "default": dflt,
            "configured": bool(cur),
            "exists": Path(effective).expanduser().exists(),
        })
    return rows


def _env_edit_interactive(
    home: Path,
    repo: Path,
    target_var: str | None,
    *,
    is_temp_home: bool,
    input_fn: Callable[[str], str],
    print_fn: Callable[[str], None],
    picker_fn,
) -> int:
    from agentic.installer.env_picker import (
        ENV_SPEC_BY_KEY,
        MANAGED_ENV_SPECS,
        apply_env_vars,
        default_env_value,
        discover_local_env,
        pick_path_in_explorer,
        prompt_env_var,
    )

    use_picker = picker_fn or pick_path_in_explorer
    existing = discover_local_env(home, repo, include_process_env=not is_temp_home)
    if target_var:
        if target_var not in ENV_SPEC_BY_KEY:
            print_fn(f"Error: unknown env var '{target_var}'. Valid: {', '.join(ENV_SPEC_BY_KEY)}")
            return 1
        dflt = default_env_value(target_var, home, repo, resolved=existing, is_temp_home=is_temp_home)
        new_val = prompt_env_var(
            ENV_SPEC_BY_KEY[target_var],
            dflt,
            current_val=existing.get(target_var),
            input_fn=input_fn,
            print_fn=print_fn,
            picker_fn=use_picker,
        )
        apply_env_vars(home, {target_var: new_val}, is_temp_home=is_temp_home, repo=repo, seed_memory=(target_var == "APPFORGE_MEMORY_DIR"))
        print_fn(f"Updated {target_var}={new_val}")
        _env_reload_hint(home, print_fn)
        return 0

    keys = [s["key"] for s in MANAGED_ENV_SPECS]
    updates: dict[str, str] = {}
    while True:
        merged = {**existing, **updates}
        print_fn("\nManaged AgenticContext environment variables:")
        for idx, spec in enumerate(MANAGED_ENV_SPECS, 1):
            k = spec["key"]
            cur = merged.get(k) or "(not set)"
            print_fn(f"  {idx}) {k} = {cur}")
        print_fn("  a) Edit all")
        print_fn("  q) Save and quit" if updates else "  q) Quit")
        try:
            choice = input_fn("Select [q]: ").strip().lower() or "q"
        except (EOFError, KeyboardInterrupt):
            print_fn("")
            break
        if choice == "q":
            break
        targets = keys if choice == "a" else ([keys[int(choice) - 1]] if choice.isdigit() and 1 <= int(choice) <= len(keys) else [])
        if not targets:
            print_fn("  Invalid selection.")
            continue
        for k in targets:
            dflt = default_env_value(k, home, repo, resolved=merged, is_temp_home=is_temp_home)
            val = prompt_env_var(
                ENV_SPEC_BY_KEY[k],
                dflt,
                current_val=merged.get(k),
                input_fn=input_fn,
                print_fn=print_fn,
                picker_fn=use_picker,
            )
            updates[k] = val
            merged[k] = val
    if updates:
        apply_env_vars(home, updates, is_temp_home=is_temp_home, repo=repo, seed_memory=("APPFORGE_MEMORY_DIR" in updates))
        _env_reload_hint(home, print_fn)
    return 0


def cmd_env(
    args: argparse.Namespace,
    repo: Path = REPO,
    home: Path | None = None,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[[str], None] = print,
    picker_fn=None,
) -> int:
    from agentic.installer.env_picker import (
        ENV_SPEC_BY_KEY,
        apply_env_vars,
        default_env_map,
        default_env_value,
        discover_local_env,
        pick_path_in_explorer,
    )

    is_temp_home = bool(getattr(args, "home", None)) or home is not None
    target_home = (getattr(args, "home", None) or home or Path.home()).resolve()
    action = getattr(args, "action", None) or "list"
    var = getattr(args, "var", None)
    value = getattr(args, "value", None)

    if action == "list":
        rows = _env_list_rows(target_home, repo, is_temp_home)
        if getattr(args, "json", False):
            print_fn(json.dumps(rows, indent=2))
            return 0
        for row in rows:
            status = "set" if row["configured"] else "default"
            exists = "exists" if row["exists"] else "missing"
            cur = row["value"] or f"(unset; default: {row['default']})"
            print_fn(f"{row['key']}: {cur} [{status}, {exists}]")
        return 0

    if action == "edit":
        return _env_edit_interactive(
            target_home, repo, var, is_temp_home=is_temp_home, input_fn=input_fn, print_fn=print_fn, picker_fn=picker_fn,
        )

    if action == "set":
        if not var or var not in ENV_SPEC_BY_KEY:
            print_fn(f"Error: set requires a valid variable name: {', '.join(ENV_SPEC_BY_KEY)}")
            return 1
        use_browse = bool(getattr(args, "browse", False))
        use_default = bool(getattr(args, "use_default", False))
        modes = sum((value is not None, use_browse, use_default))
        if modes != 1:
            print_fn("Error: specify exactly one of VALUE, --browse, or --default.")
            return 1
        existing = discover_local_env(target_home, repo, include_process_env=not is_temp_home)
        dflt = default_env_value(var, target_home, repo, resolved=existing, is_temp_home=is_temp_home)
        if use_default:
            new_val = dflt
        elif use_browse:
            use_picker = picker_fn or pick_path_in_explorer
            spec = ENV_SPEC_BY_KEY[var]
            picked, err = use_picker(f"Select {var} — {spec['description']}", kind=spec["kind"], initial=Path(existing.get(var) or dflt))
            if not picked:
                print_fn(f"Error: file explorer did not select a path ({err or 'cancelled'}).")
                return 1
            new_val = str(Path(picked).expanduser().resolve())
        else:
            new_val = str(Path(str(value)).expanduser().resolve())
        apply_env_vars(target_home, {var: new_val}, is_temp_home=is_temp_home, repo=repo, seed_memory=(var == "APPFORGE_MEMORY_DIR"))
        print_fn(f"Updated {var}={new_val}")
        _env_reload_hint(target_home, print_fn)
        return 0

    if action == "reset":
        defaults = default_env_map(target_home, repo, is_temp_home=is_temp_home)
        if var:
            if var not in ENV_SPEC_BY_KEY:
                print_fn(f"Error: unknown env var '{var}'. Valid: {', '.join(ENV_SPEC_BY_KEY)}")
                return 1
            updates = {var: defaults[var]}
        else:
            updates = defaults
        apply_env_vars(target_home, updates, is_temp_home=is_temp_home, repo=repo, seed_memory=("APPFORGE_MEMORY_DIR" in updates))
        for k, v in updates.items():
            print_fn(f"Reset {k}={v}")
        _env_reload_hint(target_home, print_fn)
        return 0

    print_fn(f"Error: unknown env action '{action}'.")
    return 1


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
