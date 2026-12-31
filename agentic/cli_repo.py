"""CLI handler for `agentic-context repo <tree|read>`."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from agentic.extensions import get_installed_extensions
from agentic.extensions.sidecar import sidecar_install_dir
from agentic.github_client import GitHubError
from agentic.repo_inspect import repo_read_file, repo_tree


def _cmd_repo_ml(args: argparse.Namespace, home: Path) -> int:
    if "ml-repo-search" not in get_installed_extensions(home):
        print(
            "Install the 'ml-repo-search' extension first: agentic-context ext install ml-repo-search",
            file=sys.stderr,
        )
        return 2
    cli_js = sidecar_install_dir(home, "ml-repo-search") / "cli.mjs"
    node = shutil.which("node")
    if not cli_js.is_file() or not node:
        print("ml-repo-search sidecar runtime is missing; re-run: agentic-context ext install ml-repo-search", file=sys.stderr)
        return 2
    if args.action == "setup-models":
        prof = args.target or "balanced"
        return subprocess.run([node, str(cli_js), "setup-models", prof], check=False).returncode
    opts = {
        "profile": args.profile or "balanced",
        **({"language": args.language} if args.language else {}),
        **({"minStars": args.min_stars} if args.min_stars is not None else {}),
        **({"pushedWithinDays": args.pushed_within} if args.pushed_within is not None else {}),
    }
    return subprocess.run([node, str(cli_js), "ml-search", args.target, json.dumps(opts)], check=False).returncode


def _check_repos_ext(home: Path) -> bool:
    if "repos" in get_installed_extensions(home):
        return True
    print(
        "Install the 'repos' extension first: agentic-context ext install repos",
        file=sys.stderr,
    )
    return False


def cmd_repo(args: argparse.Namespace, home: Path | None = None) -> int:
    resolved_home = (home or Path.home()).resolve()
    if args.action in ("ml-search", "setup-models"):
        return _cmd_repo_ml(args, resolved_home)
    if not getattr(args, "no_ext_check", False) and not _check_repos_ext(resolved_home):
        return 2

    try:
        if args.action == "tree":
            data = repo_tree(
                args.target,
                subpath=args.path or "",
                ref=args.ref,
                recursive=bool(args.recursive),
                limit=args.limit,
            )
            if args.json:
                print(json.dumps(data, indent=2))
                return 0
            print(f"{data['repo']}@{data['sha'][:7]}/{data['path']}")
            for e in data["entries"]:
                kind = "dir " if e["type"] == "tree" else "file"
                size = f" ({e['size']} B)" if "size" in e else ""
                print(f"{kind} {e['path']}{size}")
            if data["truncated"]:
                print(f"... {data['total'] - len(data['entries'])} more (narrow with --path).")
            return 0

        if args.action == "read":
            if not args.file_path:
                print("Error: repo read requires <file_path>", file=sys.stderr)
                return 2
            data = repo_read_file(
                args.target,
                args.file_path,
                ref=args.ref,
                offset=args.offset,
                max_chars=args.max_chars,
            )
            if args.json:
                print(json.dumps(data, indent=2))
                return 0
            sys.stdout.write(data["content"])
            if data["remaining"] > 0:
                next_off = data["offset"] + len(data["content"])
                print(f"\n\n[{data['remaining']} more characters: call again with --offset {next_off}]")
            elif not data["content"].endswith("\n"):
                print()
            return 0
    except (ValueError, FileNotFoundError, GitHubError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Error: unknown repo action {args.action!r}", file=sys.stderr)
    return 2
