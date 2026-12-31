"""CLI handler for `agentic-context browser <open|snapshot|act|navigate|extract|tabs|cookies|stop>`."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from agentic.extensions import get_installed_extensions
from agentic.extensions.sidecar import sidecar_install_dir


def cmd_browser(args: argparse.Namespace, home: Path | None = None) -> int:
    resolved_home = (home or Path.home()).resolve()
    if "stealth-browser" not in get_installed_extensions(resolved_home):
        print(
            "Install the 'stealth-browser' extension first: agentic-context ext install stealth-browser",
            file=sys.stderr,
        )
        return 2
    cli_js = sidecar_install_dir(resolved_home, "stealth-browser") / "cli.mjs"
    if not cli_js.is_file():
        print(
            "stealth-browser sidecar runtime is missing; re-run: agentic-context ext install stealth-browser",
            file=sys.stderr,
        )
        return 2
    node = shutil.which("node")
    if not node:
        print("Error: Node.js is required for stealth-browser", file=sys.stderr)
        return 2
    return subprocess.run([node, str(cli_js), args.action, *list(args.args or ())], check=False).returncode
