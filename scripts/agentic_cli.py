#!/usr/bin/env python3
"""Unified CLI for AgenticContext: update, version, status, doctor, memory, security-scan, plugin, and completions."""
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

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.common import MANIFEST_REL, ensure_homebrew_path, read_json  # noqa: E402

ensure_homebrew_path()


def _read_version_fast(repo: Path = REPO) -> str:
    vf = repo / "VERSION"
    if vf.is_file():
        val = vf.read_text(encoding="utf-8", errors="replace").strip()
        if val:
            return val
    return "0.0.0"


USAGE_HELP = """\
Usage: agentic-context <command> [options]
Cross-agent setup for Claude Code, Google Antigravity, and Gemini (rules, skills, hooks, memory, and scanners).

  help [command]                 show this list (also: -h, --help)
  version [--json]               show VERSION, git commit/branch, and install manifest check
  update [--dry-run] [--force]   pull updates from git and re-run install.py
  status [--json]                show memory store, installed configs/plugins, git hook, and conflicts
  doctor [--fix] [--json]        run diagnostics (with --fix to auto-repair safe drift)
  budget [--bench] [--json]      measure startup token footprint and hook latency across 5 agents
  tools [list|enable|disable]    inspect or toggle optional plugins and MCP servers
  memory <args...>               manage shared memory store (delegates to agent-memory)
  scan [PATH] [--all]            run offline Trivy + Opengrep scan (delegates to security-scan)
  sync-prefs [--check|--write]   check or update chat/preferences.md from global.md
  build-plugin [args...]         build and validate Antigravity plugin bundle
  install [args...]              run install.py (--antigravity-plugin, --with-git-hook, --home DIR)
  uninstall [args...]            run interactive uninstaller (--yes, --keep-tools, --keep-system-deps)
  completion <zsh|bash|pwsh>     print shell tab-completion script

Global flags:
  -h, --help                     show this help message and exit
  --version                      show VERSION and exit

Examples:
  agentic-context status
  agentic-context doctor --fix
  agentic-context update --dry-run
  agentic-context memory recall "backup321"
  agentic-context scan .
"""


def _git_run(repo: Path, *args: str, timeout: int = 60) -> tuple[bool, str]:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_ASKPASS": "echo"}
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode == 0, out.strip()


def _run_install_py(repo: Path, extra_args: list[str] | None = None) -> int:
    cmd = [sys.executable, "-I", str(repo / "install.py"), *(extra_args or [])]
    return subprocess.run(cmd, cwd=repo).returncode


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
    sha_txt = _fmt_sha(git_info)
    print(f"agentic-context v{ver}{sha_txt}")
    print(f"  Repo:      {repo}")
    if manifest:
        inst_sha = f" ({manifest.get('commit')})" if manifest.get("commit") else ""
        print(f"  Installed: v{manifest.get('version') or '?'}{inst_sha}")
    else:
        print("  Installed: manifest not recorded yet (run install.py)")
    if mismatch:
        print(f"  [MISMATCH] {mismatch}")
    else:
        print("  Status:    up to date")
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


def _handle_up_to_date(
    args: argparse.Namespace,
    repo: Path,
    resolved_home: Path,
    remote: str,
    branch: str,
    old_ver: str,
    head_sha: str,
    remote_sha: str,
    ahead: int,
    dirty: bool,
    install_flags: list[str],
    emit: Callable[[str], None],
    check_install_mismatch,
) -> int:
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
        return _run_install_py(repo, [*install_flags, "--quiet-notes"])
    mismatch = check_install_mismatch(repo=repo, home=resolved_home)
    if not args.force and not mismatch:
        emit(f"No need to update — already on newest version (v{old_ver}, commit {head_sha}).")
        return 0
    if args.dry_run:
        emit(f"dry-run: repo is at v{old_ver} ({head_sha}); would re-run install.py to refresh configs/launchers.")
        return 0
    emit(f"update: refreshing install at v{old_ver} ({head_sha})...")
    return _run_install_py(repo, install_flags)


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
) -> int:
    from agentic.installer.cli_meta import check_install_mismatch, parse_release_notes, read_git_head_info, read_version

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
    emit(f"update: checking {remote}/{branch} for updates...")
    ok_ft, ft_err = _git_run(repo, "fetch", "--quiet", remote, branch)
    if not ok_ft:
        emit(f"ERROR: Could not fetch {remote}/{branch}: {ft_err}")
        return 1

    _, head_sha = _git_run(repo, "rev-parse", "--short", "HEAD")
    _, remote_sha = _git_run(repo, "rev-parse", "--short", "FETCH_HEAD")
    ok_cnt, cnt_out = _git_run(repo, "rev-list", "--left-right", "--count", "HEAD...FETCH_HEAD")
    m = re.match(r"^(\d+)\s+(\d+)$", cnt_out) if ok_cnt else None
    ahead, behind = (int(m.group(1)), int(m.group(2))) if m else (0, 0)

    old_ver = read_version(repo)
    install_flags = [
        flag for flag, on in (("--antigravity-plugin", args.antigravity_plugin), ("--with-git-hook", args.with_git_hook)) if on
    ]
    if behind == 0:
        return _handle_up_to_date(
            args, repo, resolved_home, remote, branch, old_ver, head_sha, remote_sha,
            ahead, dirty, install_flags, emit, check_install_mismatch,
        )
    if ahead > 0 and not args.force:
        emit(f"ERROR: Local branch diverged from {remote}/{branch} ({ahead} ahead, {behind} behind). Resolve with git or pass --force.")
        return 1

    _, incoming = _git_run(repo, "log", "--format=  - %s (%h)", "HEAD..FETCH_HEAD")
    if args.dry_run:
        emit(f"dry-run: {behind} update(s) available ({head_sha} -> {remote_sha}):")
        if incoming:
            emit(incoming)
        emit("dry-run: would pull updates and run install.py (no files changed).")
        return 0

    emit(f"update: pulling {behind} update(s) ({head_sha} -> {remote_sha})...")
    pull_cmd = ("reset", "--hard", "FETCH_HEAD") if (args.force and (ahead > 0 or dirty)) else ("merge", "--ff-only", "FETCH_HEAD")
    ok_pull, pull_err = _git_run(repo, *pull_cmd)
    if not ok_pull:
        emit(f"ERROR: Failed to apply git update: {pull_err}")
        return 1

    new_ver = read_version(repo)
    _, new_sha = _git_run(repo, "rev-parse", "--short", "HEAD")
    rc = _run_install_py(repo, [*install_flags, "--quiet-notes"])
    if rc != 0:
        emit(f"ERROR: Pulled v{new_ver} ({new_sha}), but install.py exited {rc}.")
        return rc
    emit(f"Updated AgenticContext from v{old_ver} ({head_sha}) to v{new_ver} ({new_sha}).")
    _print_update_notes(repo, old_ver, new_ver, head_sha, new_sha, emit, parse_release_notes)
    return 0


def cmd_status(args: argparse.Namespace, repo: Path = REPO, home: Path | None = None) -> int:
    from agentic.installer.cli_meta import check_install_mismatch, read_git_head_info, read_version
    from agentic.memory import compute_stats, load_entries, resolve_default_memory_dir

    resolved_home = (home or Path.home()).resolve()
    ver = read_version(repo)
    git_info = read_git_head_info(repo)
    manifest = read_json(resolved_home / MANIFEST_REL)
    mismatch = check_install_mismatch(repo=repo, home=resolved_home)

    custom_home = home is not None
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

    payload = {
        "version": ver,
        "commit": git_info["commit"],
        "branch": git_info["branch"],
        "repo": str(repo),
        "installed_manifest": bool(manifest),
        "mismatch": mismatch,
        "memory": {
            "store": str(store),
            "exists": store.is_dir(),
            "entries": len(active_entries),
            "textMB": mem_stats["textMB"],
            "pendingConflicts": len(conflicts),
        },
        "targets": targets,
        "git_precommit_hook": git_hook_ok,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0

    sha_txt = _fmt_sha(git_info)
    print(f"AgenticContext v{ver}{sha_txt}  |  {repo}")
    print(f"Install state:  {'recorded' if manifest else 'not installed yet'}" + (f"  [MISMATCH: {mismatch}]" if mismatch else ""))
    sync_tag = "backup321 shared" if "backup321" in store.parts else "local repo store"
    print(f"Memory store:   {store} ({sync_tag})")
    print(f"  Entries:      {len(active_entries)} ({mem_stats['textMB']} MB), pending conflicts: {len(conflicts)}")
    installed_targets = [k for k, v in targets.items() if v]
    print(f"Targets:        {', '.join(installed_targets) if installed_targets else 'none found'}")
    print(f"Git hook:       {'enabled' if git_hook_ok else 'not enabled'}")
    return 0


def cmd_budget(args: argparse.Namespace, repo: Path = REPO, home: Path | None = None) -> int:
    from agentic.budget import compute_budget, format_budget

    resolved_home = (Path(args.home) if args.home else (home or Path.home())).resolve()
    report = compute_budget(resolved_home, repo=repo, run_bench=bool(args.bench))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_budget(report))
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
        state_lbl = "enabled" if res["enabled"] else "disabled"
        where = ", ".join(res["changed"]) if res["changed"] else "no matching config updated"
        print(f"{res['name']}: {state_lbl} ({where})")
    return 0


def cmd_completion(args: argparse.Namespace, repo: Path = REPO) -> int:
    from agentic.installer.cli_meta import COMPLETION_FILES

    path = repo / "completions" / COMPLETION_FILES[args.shell]
    if not path.is_file():
        print(f"Error: completion script not found at {path}", file=sys.stderr)
        return 1
    sys.stdout.write(path.read_text(encoding="utf-8"))
    return 0


def _delegate(script_rel: str, forward_args: list[str], cwd: Path | None = None) -> int:
    return subprocess.run(
        [sys.executable, "-I", str(REPO / script_rel), *forward_args],
        cwd=str(cwd or Path.cwd()),
    ).returncode


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if not raw or raw[0] in ("-h", "--help"):
        print(f"agentic-context v{_read_version_fast(REPO)}\n{USAGE_HELP}", end="")
        return 0
    if raw[0] == "--version":
        print(f"agentic-context v{_read_version_fast(REPO)}")
        return 0

    subcmd = raw[0]
    rest = raw[1:]

    # Transparent pass-through subcommands keep all target flags intact.
    if subcmd == "memory":
        return _delegate("scripts/memory_store.py", rest)
    if subcmd == "scan":
        return _delegate("scripts/scan.py", rest)
    if subcmd == "doctor":
        return _delegate("scripts/doctor.py", rest)
    if subcmd == "sync-prefs":
        return _delegate("scripts/sync_chat_prefs.py", rest or ["--check"])
    if subcmd == "install":
        return _delegate("install.py", rest, cwd=REPO)
    if subcmd == "uninstall":
        if any(a in ("-h", "--help") for a in rest):
            print(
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
            return 0
        if "--home" in rest or any(a.startswith("--home=") for a in rest):
            return _delegate("uninstall.py", rest, cwd=REPO)
        if os.name == "nt":
            flag_map = {
                "-y": "-Yes",
                "--yes": "-Yes",
                "--keep-tools": "-KeepTools",
                "--keep-node-modules": "-KeepNodeModules",
                "--keep-system-deps": "-KeepSystemDeps",
            }
            ps_args = [flag_map.get(a, a) for a in rest]
            return subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(REPO / "uninstall.ps1"), *ps_args],
                cwd=REPO,
            ).returncode
        return subprocess.run(["bash", str(REPO / "uninstall.sh"), *rest], cwd=REPO).returncode
    if subcmd == "build-plugin":
        if "--out" not in rest and not any(a.startswith("--out=") for a in rest) and "-h" not in rest and "--help" not in rest:
            rest = ["--out", str(Path.home() / ".gemini" / "config" / "plugins" / "agentic-context"), "--validate", *rest]
        return _delegate("scripts/build_plugin.py", rest, cwd=REPO)
    if subcmd == "help":
        if not rest:
            print(f"agentic-context v{_read_version_fast(REPO)}\n{USAGE_HELP}", end="")
            return 0
        topic = rest[0]
        if topic in ("memory", "scan", "doctor", "sync-prefs", "build-plugin", "install", "uninstall"):
            return main([topic, "--help"])
        if topic in ("version", "update", "status", "budget", "tools", "completion"):
            return main([topic, "--help"])
        return main(["-h"])

    ap = argparse.ArgumentParser(prog="agentic-context")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ver = sub.add_parser("version")
    p_ver.add_argument("--json", action="store_true")

    p_upd = sub.add_parser("update")
    p_upd.add_argument("--dry-run", action="store_true")
    p_upd.add_argument("--force", action="store_true")
    p_upd.add_argument("--antigravity-plugin", action="store_true")
    p_upd.add_argument("--with-git-hook", action="store_true")

    p_st = sub.add_parser("status")
    p_st.add_argument("--json", action="store_true")

    p_bg = sub.add_parser("budget")
    p_bg.add_argument("--home", type=Path, help="inspect configs under this folder instead of HOME")
    p_bg.add_argument("--bench", action="store_true", help="run 3-iteration median hook latency benchmark")
    p_bg.add_argument("--json", action="store_true")

    p_tl = sub.add_parser("tools")
    p_tl.add_argument("action", nargs="?", choices=("list", "enable", "disable"), default="list")
    p_tl.add_argument("name", nargs="?", help="tool/plugin/MCP name for enable/disable")
    p_tl.add_argument("--agent", choices=("all", "agy", "claude", "codex", "copilot", "cursor"), default="all")
    p_tl.add_argument("--home", type=Path, help="manage configs under this folder instead of HOME")
    p_tl.add_argument("--json", action="store_true")

    p_comp = sub.add_parser("completion")
    p_comp.add_argument("shell", choices=("zsh", "bash", "pwsh"))

    args = ap.parse_args(raw)
    if args.cmd == "version":
        return cmd_version(args)
    if args.cmd == "update":
        return cmd_update(args)
    if args.cmd == "status":
        return cmd_status(args)
    if args.cmd == "budget":
        return cmd_budget(args)
    if args.cmd == "tools":
        return cmd_tools(args)
    if args.cmd == "completion":
        return cmd_completion(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
