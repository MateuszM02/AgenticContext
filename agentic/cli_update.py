"""Update subcommand implementation for scripts/agentic_cli.py."""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

from agentic import REPO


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
