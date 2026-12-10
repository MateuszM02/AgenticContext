#!/usr/bin/env python3
"""Optional global git pre-commit hook: checks noreply author email, secret file paths, and staged secrets."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.security import EMAIL, SECRETS, SECRET_PATH  # noqa: E402


def git_out(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout


def main() -> int:
    email = os.environ.get("GIT_AUTHOR_EMAIL") or git_out("config", "user.email").strip()
    if email and email != EMAIL:
        print(f"git pre-commit blocked: user.email is {email}, expected {EMAIL}", file=sys.stderr)
        return 1

    staged_files = git_out("-c", "core.quotepath=false", "diff", "--cached", "--name-only", "--diff-filter=ACMR").splitlines()
    for raw_path in staged_files:
        norm_p = raw_path.strip().replace("\\", "/")
        if norm_p and SECRET_PATH.search(norm_p):
            print(f"git pre-commit blocked: staged secret file path {raw_path}", file=sys.stderr)
            return 1

    diff = git_out("diff", "--cached", "--unified=0")
    added = "\n".join(ln[1:] for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++ "))
    for rx, name in SECRETS:
        if re.search(rx, added):
            print(f"git pre-commit blocked: {name} pattern found in added lines", file=sys.stderr)
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
