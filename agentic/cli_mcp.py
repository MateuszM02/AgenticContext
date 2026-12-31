"""CLI handler for `agentic-context mcp serve`."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from agentic.extensions import get_installed_extensions
from agentic.mcp_server import serve_stdio


def cmd_mcp(args: argparse.Namespace, home: Path | None = None) -> int:
    resolved_home = (Path(args.home) if args.home else (home or Path.home())).resolve()
    allow_all = bool(getattr(args, "no_ext_check", False))
    if not allow_all and "mcp-bridge" not in get_installed_extensions(resolved_home):
        print(
            "Install the 'mcp-bridge' extension first: agentic-context ext install mcp-bridge",
            file=sys.stderr,
        )
        return 2
    if args.action == "serve":
        return serve_stdio(home=resolved_home, allow_all=allow_all)
    print(f"Error: unknown mcp action {args.action!r}", file=sys.stderr)
    return 2
