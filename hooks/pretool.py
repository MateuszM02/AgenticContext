"""PreToolUse hook: safety guard plus a quiet wrapper for noisy test/build commands.

Denies (with a reason Claude sees): secrets in written content, commands, MCP writes and pending commits or pushes;
reads of secret files; recursive deletes of roots, home or variable paths; force push, reset --hard, clean -f,
discarding all changes, commits skipping hooks or with another author or email; overwriting benchmark results.
Allowed Bash commands that match a known noisy test/build command are rewritten to run through quiet.py.
Any internal error exits 2, so with "onFailure": "block" the guard fails closed.
"""
import json
import os
import re
import shlex
import subprocess
import sys

EMAIL = "96058912+MateuszM02@users.noreply.github.com"  # GitHub noreply: public repos don't show the real address
SECRETS = [  # from gitleaks default rules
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
]
SECRET_NAME = (r"\.env(?:\.(?:local|prod|production|dev|development|test|staging))?|github-recovery-codes\.txt"
               r"|\.git-credentials|\.netrc|id_(?:rsa|ed25519|ecdsa)|\.ssh|\.aws/credentials")
SECRET_PATH = re.compile(rf"(^|/)({SECRET_NAME})($|/)", re.I)
SECRET_ARG = re.compile(rf"(\b(cat|head|tail|less|more|source|cp|mv|scp|base64|xxd|strings|sed|awk|grep|type|Get-Content)\b"
                        rf"[^;&|]*|<\s*)(^|[\s'\"/=])({SECRET_NAME})(?=$|[\s'\";&|)])", re.I)
RESULTS = re.compile(r"llm-local-benchmark/results/[^/]+\.json$", re.I)
ROOTISH = re.compile(r"^(/|\\|~|\.|\.\.|\*|/\*|[a-z]:[/\\]?|/[a-z]/?|(/[a-z]|[a-z]:)[/\\]users([/\\][^/\\]*)?[/\\]?"
                     r"|~/?|\$\{?HOME\}?/?)\*?$", re.I)
DANGER = [
    (r"\bgit\b(\s+-[cC]\s+\S+)*\s+push\b.*(\s--force(?!-with-lease)\b|\s-f\b|\s\+\S+)", "force push"),
    (r"\bgit\b.*\breset\s+--hard\b", "git reset --hard"),
    (r"\bgit\b.*\bclean\s+-\w*f", "git clean -f"),
    (r"\bgit\b.*\b(checkout|restore)\s+(--\s+)?\.(\s|$)", "discarding all working-tree changes"),
    (r"\bgit\b.*\bcommit\b.*--no-verify", "a commit that skips git hooks"),
    (r"\bgit\b.*\bcommit\b.*--author", "a commit with another author"),
    (r"(?i)\bRemove-Item\b.*-Recurse|\brmdir\s+/s\b|\brd\s+/s\b|\bdel\s+/[sq]\b", "a recursive delete"),
]
# Only commands the RTK hook (`rtk hook claude`) leaves alone; it compresses npm run, tsc, pytest, git, grep and more.
NOISY = re.compile(r"^(npm (test|ci|install)|node (--test|scripts/smoke\.mjs)|py( -\d+)? -m pytest)\b")
QUIET = os.path.join(os.path.dirname(os.path.abspath(__file__)), "quiet.py").replace("\\", "/")


def deny(why):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": f"guard: {why}"}}))
    sys.exit(0)


def scan(text, where):
    for rx, name in SECRETS:
        if re.search(rx, text or ""):
            deny(f"{name} pattern in {where}. Keep secrets in env vars or an ignored .env.")


def norm(p):
    return os.path.normcase(os.path.abspath(p)).replace("\\", "/") if p else ""


def rm_targets(cmd):
    """Targets of recursive rm in each simple command, including inside bash -c '...'."""
    for part in re.split(r"[;&|\n]+", cmd):
        try:
            words = shlex.split(part, posix=True)
        except ValueError:
            words = part.split()
        if len(words) > 2 and words[0] in ("bash", "sh") and words[1].startswith("-") and "c" in words[1]:
            yield from rm_targets(words[2])
        while words and words[0] in ("sudo", "command", "nice", "env"):
            words = words[1:]
        if words and os.path.basename(words[0]) == "rm":
            flags = [w for w in words[1:] if w.startswith("-")]
            if any(re.match(r"^-[a-zA-Z]*[rR]|^--recursive$", f) for f in flags):
                yield from (w for w in words[1:] if not w.startswith("-"))


def check_bash(cmd, cwd):
    for t in rm_targets(cmd):
        if ROOTISH.match(t) or re.match(r"^\$\{?\w+\}?/|^\$\(", t):
            deny(f"recursive delete of {t!r}. Ask the user to run it themselves if it is really needed.")
    for part in re.split(r"[;&|\n]+", cmd):  # per simple command, so one command's flags never count for another
        for rx, name in DANGER:
            if re.search(rx, part):
                deny(f"{name}. Ask the user to run it themselves if it is really needed.")
    if SECRET_ARG.search(cmd):
        deny("the command reads or copies a secret file. Ask the user if it is really needed.")
    for m in re.finditer(r"(>>?|\btee\b|\bcp\b|\bmv\b)[^;&|]*?(\S*results/[^/\s'\"]+\.json)", cmd):
        if os.path.exists(os.path.join(cwd, m.group(2))) and RESULTS.search(norm(os.path.join(cwd, m.group(2)))):
            deny(f"{m.group(2)} exists; benchmark results are never overwritten")
    scan(cmd, "the command")

    def git(*a):
        return subprocess.run(["git", "-C", cwd, *a], capture_output=True, text=True, encoding="utf-8",
                              errors="replace").stdout

    if re.search(r"\bgit\b.*\bcommit\b", cmd):
        email = git("config", "user.email").strip()
        if email and email != EMAIL:
            deny(f"git user.email is {email}, expected {EMAIL}")
        scan(git("diff", "HEAD"), "the changes about to be committed")
        for f in git("ls-files", "--others", "--exclude-standard").splitlines():
            p = os.path.join(cwd, f)
            if os.path.getsize(p) < 1_000_000:
                with open(p, encoding="utf-8", errors="replace") as fh:
                    scan(fh.read(), f)
    if re.search(r"\bgit\b.*\bpush\b", cmd):
        scan(git("log", "-p", "@{u}..HEAD"), "the commits about to be pushed")


def quiet_rewrite(ti):
    """Wraps a known noisy command (optionally after `cd <dir> &&`) so only a summary reaches the context."""
    cmd = ti.get("command", "")
    m = re.match(r"^(cd\s+\S+\s*&&\s*)?(.+)$", cmd.strip(), re.S)
    prefix, rest = m.group(1) or "", m.group(2)
    if "# raw" in cmd or re.search(r"[|<>;&\n]|\$\(|`", rest) or not NOISY.match(rest):
        return
    new = dict(ti, command=f"{prefix}python -I {shlex.quote(QUIET)} {shlex.quote(rest)}")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": new}}))


def main():
    d = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    tool, ti, cwd = d.get("tool_name", ""), d.get("tool_input") or {}, d.get("cwd") or "."
    if tool in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit"):
        p = norm(ti.get("file_path") or ti.get("notebook_path") or "")
        if SECRET_PATH.search(p):
            deny(f"{p} is a secret file. Ask the user if it is really needed.")
        if tool != "Read" and RESULTS.search(p) and os.path.exists(p):
            deny(f"{p} exists; benchmark results are never overwritten")
        scan(ti.get("content") or ti.get("new_string") or json.dumps(ti.get("edits", "")), p)
    elif tool in ("Bash", "PowerShell", "Monitor"):
        check_bash(ti.get("command", ""), cwd)
        if tool == "Bash":
            quiet_rewrite(ti)
    elif tool.startswith("mcp__") and re.search(r"write|edit|create|push|update|send|post", tool, re.I):
        scan(json.dumps(ti), tool)


try:
    main()
except SystemExit:
    raise
except Exception as e:  # fail closed
    print(f"guard error: {e!r}", file=sys.stderr)
    sys.exit(2)
