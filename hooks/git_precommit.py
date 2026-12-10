#!/usr/bin/env python3
"""Optional global git pre-commit hook: checks noreply author email, secret file paths, and staged secrets."""
from __future__ import annotations

import os
import re
import subprocess
import sys

EMAIL = "96058912+MateuszM02@users.noreply.github.com"
SECRETS = (
    (r"sk-ant-(?:api03|admin01)-[\w-]{93}AA", "Anthropic key"),
    (r"gh[pousr]_[0-9A-Za-z]{36}", "GitHub token"),
    (r"github_pat_\w{82}", "GitHub fine-grained token"),
    (r"\b(?:A3T[A-Z0-9]|AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16}\b", "AWS access key"),
    (r"-----BEGIN[ A-Z0-9_-]{0,100}PRIVATE KEY(?: BLOCK)?-----", "private key"),
    (r"\bsk-(?:proj|svcacct|admin)-[\w-]{20,}", "OpenAI key"),
    (r"\bAIza[\w-]{35}\b", "Google API key"),
    (r"\bhf_[A-Za-z]{34}\b", "Hugging Face token"),
    (r"xox[baprs]-[0-9A-Za-z-]{10,}", "Slack token"),
    (r"\b(?:sk|rk)_live_[A-Za-z0-9]{10,99}\b", "Stripe live key"),
)
SECRET_NAME = (
    r"\.env(?:\.(?:local|prod|production|dev|development|test|staging))?|github-recovery-codes\.txt"
    r"|\.git-credentials|\.netrc|id_(?:rsa|ed25519|ecdsa)|\.ssh|\.aws/credentials"
)
SECRET_PATH = re.compile(rf"(^|/)({SECRET_NAME})($|/)", re.I)


def git_out(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace").stdout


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
