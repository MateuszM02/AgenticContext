"""Single source of truth for author identity, secret regexes, and sensitive path matchers."""
from __future__ import annotations

import re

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
SECRET_ARG = re.compile(
    rf"(\b(cat|head|tail|less|more|source|cp|mv|scp|base64|xxd|strings|sed|awk|grep|type|Get-Content)\b"
    rf"[^;&|]*|<\s*)(^|[\s'\"/=])({SECRET_NAME})(?=$|[\s'\";&|)])",
    re.I,
)
RESULTS = re.compile(r"llm-local-benchmark/results/[^/]+\.json$", re.I)


def find_secret(text: str) -> str | None:
    """Returns the label of the first matching secret pattern in text, or None."""
    body = text or ""
    for rx, name in SECRETS:
        if re.search(rx, body):
            return name
    return None


def has_secret(text: str) -> bool:
    """Returns True when text matches any configured secret pattern."""
    return find_secret(text) is not None
