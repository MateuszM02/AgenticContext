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
import shutil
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
PROTECTED_PATH = re.compile(
    r"(?:/hooks/pretool\.py|/\.claude/settings(?:\.local)?\.json|/\.gemini/config/hooks\.json"
    r"|/\.gemini/antigravity-cli/settings\.json|/\.gemini/config/plugins/agentic-context/hooks\.json)$",
    re.I,
)
PROTECTED_INLINE = re.compile(
    r"(?:hooks[/\\]pretool\.py|\.claude[/\\]settings(?:\.local)?\.json"
    r"|\.gemini[/\\]config[/\\]hooks\.json|\.gemini[/\\]antigravity-cli[/\\]settings\.json"
    r"|plugins[/\\]agentic-context[/\\]hooks\.json)",
    re.I,
)
SHELL_RUNNERS = {"sh", "bash", "zsh", "dash", "ash", "ksh", "python", "python3", "py", "perl", "ruby", "node"}
FETCH_CMDS = {"curl", "wget", "fetch"}
MUTATORS = {"tee", "cp", "mv", "rm", "ln", "chmod", "truncate", "install", "dd"}
INTERPRETERS = {"python", "python3", "py", "node", "perl", "ruby", "php"}
ROOTISH = re.compile(r"^(/|\\|~|\.|\.\.|\*|/\*|[a-z]:[/\\]?|/[a-z]/?|(/[a-z]|[a-z]:)[/\\]users([/\\][^/\\]*)?[/\\]?"
                     r"|/(?:users|home)(?:/[^/]+)?/?|~/?|\$\{?HOME\}?/?)\*?$", re.I)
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
IS_AGY = False
READ_TOOLS = {"Read", "read_file", "view_file"}
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "write_file", "write_to_file",
               "edit_file", "replace_file_content", "multi_replace_file_content"}
CMD_TOOLS = {"Bash", "PowerShell", "Monitor", "run_command"}


def deny(why):
    if IS_AGY:
        print(json.dumps({"decision": "deny", "reason": f"guard: {why}"}))
    else:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": f"guard: {why}"}}))
    sys.exit(0)


def allow(overwrite=None):
    out = {"decision": "allow"}
    if overwrite:
        out["overwrite"] = overwrite
    print(json.dumps(out))


def scan(text, where):
    for rx, name in SECRETS:
        if re.search(rx, text or ""):
            deny(f"{name} pattern in {where}. Keep secrets in env vars or an ignored .env.")


def expand_norm_base(p, cwd=None):
    exp = os.path.expanduser(p.replace("\\", "/"))
    if cwd and not os.path.isabs(exp):
        exp = os.path.join(cwd, exp)
    return exp


def norm(p, cwd=None):
    if not p:
        return ""
    return os.path.normcase(os.path.abspath(expand_norm_base(p, cwd))).replace("\\", "/")


def real_norm(p, cwd=None):
    if not p:
        return ""
    return os.path.normcase(os.path.realpath(os.path.abspath(expand_norm_base(p, cwd)))).replace("\\", "/")


def is_protected_path(p, raw_p=None, cwd=None):
    if os.environ.get("AGENTIC_ALLOW_SELF_EDIT") == "1":
        return False
    for cand in (p, real_norm(raw_p if raw_p is not None else p, cwd)):
        if cand and PROTECTED_PATH.search(cand):
            return True
    return False


def strip_cmd_wrappers(words):
    while words and (words[0] in ("sudo", "command", "nice", "env") or re.match(r"^[A-Za-z_]\w*=.*$", words[0])):
        words = words[1:]
    return words


def stage_exec(stage):
    try:
        words = shlex.split(stage.replace("\\", "/"), posix=True)
    except ValueError:
        words = stage.replace("\\", "/").split()
    words = strip_cmd_wrappers(words)
    return os.path.basename(words[0]).strip("\"'").lower() if words else ""


def has_pipe_to_shell(cmd):
    if re.search(r"(?i)\b(?:ba|z|da|a|k)?sh\b[^\n]*(?:<\(\s*(?:curl|wget|fetch)\b|-c\s+[\"']?\$\(\s*(?:curl|wget|fetch)\b)", cmd):
        return True
    for pipeline in re.split(r"(?:&&|\|\||[;\n])+", cmd):
        if "|" not in pipeline:
            continue
        stages = [s.strip() for s in pipeline.split("|")]
        saw_fetch = False
        saw_ps_fetch = False
        for st in stages:
            ex = stage_exec(st)
            if ex in FETCH_CMDS or (re.search(r"(?i)\b(?:curl|wget|fetch)\b", st) and re.search(r"^(?:powershell|pwsh|sh|bash|zsh)\b", st, re.I)):
                saw_fetch = True
                continue
            if re.search(r"(?i)\b(?:irm|iwr|invoke-restmethod|invoke-webrequest)\b", st):
                saw_ps_fetch = True
                continue
            if saw_fetch and ex in SHELL_RUNNERS:
                return True
            if saw_ps_fetch and (ex in ("iex", "invoke-expression") or re.match(r"^(?:iex|invoke-expression)\b", st.strip("\"'"), re.I)):
                return True
    return False


def check_self_protect_shell(cmd, cwd):
    if os.environ.get("AGENTIC_ALLOW_SELF_EDIT") == "1":
        return
    cur_cwd = cwd
    for seg in re.split(r"(?:&&|\|\||[;|\n])+", cmd):
        s = seg.strip()
        if not s:
            continue
        try:
            words = shlex.split(s.replace("\\", "/"), posix=True)
        except ValueError:
            words = s.replace("\\", "/").split()
        clean_words = strip_cmd_wrappers(words)
        if clean_words and clean_words[0] == "cd" and len(clean_words) > 1:
            cur_cwd = norm(clean_words[1], cur_cwd)
            continue

        for m in re.finditer(r"(?:^|\s)\d?>>?\s*(\"([^\"]+)\"|'([^']+)'|([^\s;&|]+))", s):
            target = (m.group(2) or m.group(3) or m.group(4) or "").replace("\\", "/")
            if is_protected_path(norm(target, cur_cwd), target, cur_cwd):
                deny("modifying the guard hook or live agent settings via shell redirect is blocked; set AGENTIC_ALLOW_SELF_EDIT=1 if intended.")

        ex = os.path.basename(clean_words[0]).lower() if clean_words else ""
        is_mut = ex in MUTATORS or (ex == "sed" and any(w == "-i" or w.startswith("-i") for w in clean_words[1:]))
        if is_mut:
            for arg in clean_words[1:]:
                if arg.startswith("-"):
                    continue
                if is_protected_path(norm(arg, cur_cwd), arg, cur_cwd):
                    deny("modifying or linking the guard hook or live agent settings via shell is blocked; set AGENTIC_ALLOW_SELF_EDIT=1 if intended.")

        if ex in INTERPRETERS and any(w in ("-c", "-e") or w.startswith("-c") for w in clean_words[1:]):
            if PROTECTED_INLINE.search(s) or re.search(r"\bpretool\.py\b", s):
                deny("modifying the guard hook or live agent settings via inline interpreter is blocked; set AGENTIC_ALLOW_SELF_EDIT=1 if intended.")


def rm_targets(cmd):
    """Targets of recursive rm in each simple command, including inside bash/sh/zsh -c '...'."""
    for part in re.split(r"[;&|\n]+", cmd):
        try:
            words = shlex.split(part, posix=True)
        except ValueError:
            words = part.split()
        while words and (words[0] in ("sudo", "command", "nice", "env") or re.match(r"^[A-Za-z_]\w*=.*$", words[0])):
            words = words[1:]
        if len(words) > 2 and os.path.basename(words[0]) in ("bash", "sh", "zsh") and words[1].startswith("-") and "c" in words[1]:
            yield from rm_targets(words[2])
        if words and os.path.basename(words[0]) == "rm":
            flags = [w for w in words[1:] if w.startswith("-")]
            if any(re.match(r"^-[a-zA-Z]*[rR]|^--recursive$", f) for f in flags):
                yield from (w for w in words[1:] if not w.startswith("-"))


def git_cwd(part, default_cwd):
    m = re.search(r"\bgit\b\s+-C\s+(\"([^\"]+)\"|'([^']+)'|(\S+))", part)
    if not m:
        return default_cwd
    target = os.path.expanduser(m.group(2) or m.group(3) or m.group(4))
    return os.path.join(default_cwd, target)


def check_bash(cmd, cwd):
    for t in rm_targets(cmd):
        if ROOTISH.match(t) or re.match(r"^\$\{?\w+\}?/|^\$\(", t):
            deny(f"recursive delete of {t!r}. Ask the user to run it themselves if it is really needed.")
    parts = re.split(r"[;&|\n]+", cmd)
    if has_pipe_to_shell(cmd):
        deny("piping remote content directly to a shell or interpreter. Inspect the script first or ask the user.")
    check_self_protect_shell(cmd, cwd)
    for part in parts:  # per simple command, so one command's flags never count for another
        for rx, name in DANGER:
            if re.search(rx, part):
                deny(f"{name}. Ask the user to run it themselves if it is really needed.")
    if SECRET_ARG.search(cmd):
        deny("the command reads or copies a secret file. Ask the user if it is really needed.")
    for m in re.finditer(r"(>>?|\btee\b|\bcp\b|\bmv\b)[^;&|]*?(\S*results/[^/\s'\"]+\.json)", cmd):
        if os.path.exists(os.path.join(cwd, m.group(2))) and RESULTS.search(norm(os.path.join(cwd, m.group(2)))):
            deny(f"{m.group(2)} exists; benchmark results are never overwritten")
    scan(cmd, "the command")

    def git(repo_cwd, *a):
        return subprocess.run(["git", "-C", repo_cwd, *a], capture_output=True, text=True, encoding="utf-8",
                              errors="replace")

    for part in parts:
        repo_cwd = git_cwd(part, cwd)
        if re.search(r"\bgit\b.*\bcommit\b", part):
            email = git(repo_cwd, "config", "user.email").stdout.strip()
            if email and email != EMAIL:
                deny(f"git user.email is {email}, expected {EMAIL}")
            scan(git(repo_cwd, "diff", "--cached").stdout, "the staged changes about to be committed")
            scan(git(repo_cwd, "diff", "HEAD").stdout, "the changes about to be committed")
            for f in git(repo_cwd, "-c", "core.quotepath=false", "ls-files", "--others", "--exclude-standard").stdout.splitlines():
                p = os.path.join(repo_cwd, f)
                if os.path.isfile(p) and os.path.getsize(p) < 1_000_000:
                    with open(p, encoding="utf-8", errors="replace") as fh:
                        scan(fh.read(), f)
        if re.search(r"\bgit\b.*\bpush\b", part):
            has_upstream = git(repo_cwd, "rev-parse", "--verify", "--quiet", "@{u}").returncode == 0
            log_args = ("log", "-p", "@{u}..HEAD") if has_upstream else ("log", "-p", "HEAD", "--not", "--remotes")
            scan(git(repo_cwd, *log_args).stdout, "the commits about to be pushed")


def quiet_rewrite(ti, key="command"):
    """Wraps a known noisy command (optionally after `cd <dir> &&`) so only a summary reaches the context."""
    if IS_AGY and os.name == "nt":
        return False
    cmd = ti.get(key, "")
    m = re.match(r"^(cd\s+\S+\s*&&\s*)?(.+)$", cmd.strip(), re.S)
    if not m:
        return False
    prefix, rest = m.group(1) or "", m.group(2)
    if "# raw" in cmd or re.search(r"[|<>;&\n]|\$\(|`", rest) or not NOISY.match(rest):
        return False
    py = shlex.quote(sys.executable.replace("\\", "/"))
    rewritten = f"{prefix}{py} -I {shlex.quote(QUIET)} {shlex.quote(rest)}"
    if IS_AGY:
        allow({key: rewritten})
    else:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": dict(ti, **{key: rewritten})}}))
    return True


def rtk_rewrite(ti, key="command"):
    """Rewrites Antigravity POSIX shell commands through `rtk rewrite` when quiet.py did not handle them."""
    if not IS_AGY or os.name == "nt" or os.environ.get("AGENTIC_DISABLE_RTK") == "1":
        return False
    cmd = (ti.get(key) or "").strip()
    if not cmd or "# raw" in cmd or cmd.startswith("rtk "):
        return False
    rtk_bin = shutil.which("rtk")
    if not rtk_bin:
        return False
    try:
        r = subprocess.run([rtk_bin, "rewrite", cmd], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=3)
    except Exception:
        return False
    # rtk >= 1.2 exits 3 when no allow-rule matches while still printing the rewritten command
    if r.returncode not in (0, 3):
        return False
    rewritten = r.stdout.strip()
    if not rewritten or rewritten == cmd:
        return False
    allow({key: rewritten})
    return True


def main():
    global IS_AGY
    d = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    IS_AGY = "toolCall" in d
    if IS_AGY:
        tc = d.get("toolCall") or {}
        tool, ti = tc.get("name", ""), tc.get("args") or {}
        cwd = ti.get("Cwd") or d.get("cwd") or "."
    else:
        tool, ti, cwd = d.get("tool_name", ""), d.get("tool_input") or {}, d.get("cwd") or "."

    if tool in READ_TOOLS or tool in WRITE_TOOLS:
        raw_p = ti.get("file_path") or ti.get("notebook_path") or ti.get("Path") or ti.get("AbsolutePath") or ti.get("TargetFile") or ""
        p = norm(raw_p, cwd)
        if SECRET_PATH.search(p):
            deny(f"{p} is a secret file. Ask the user if it is really needed.")
        if tool in WRITE_TOOLS:
            if is_protected_path(p, raw_p, cwd):
                deny(f"{p} is guard/settings protected. Ask the user or set AGENTIC_ALLOW_SELF_EDIT=1.")
            if RESULTS.search(p) and os.path.exists(p):
                deny(f"{p} exists; benchmark results are never overwritten")
            for k in ("content", "new_string", "edits", "Content", "CodeContent", "Replacement", "ReplacementContent", "ReplacementChunks"):
                val = ti.get(k)
                if val:
                    scan(val if isinstance(val, str) else json.dumps(val), p)
    elif tool in CMD_TOOLS:
        key = "CommandLine" if "CommandLine" in ti else "command"
        check_bash(ti.get(key, ""), cwd)
        if tool in ("Bash", "run_command"):
            if quiet_rewrite(ti, key):
                return
            if IS_AGY and rtk_rewrite(ti, key):
                return
    elif (tool.startswith("mcp") or IS_AGY) and re.search(r"write|edit|create|push|update|send|post", tool, re.I):
        scan(json.dumps(ti), tool)

    if IS_AGY:
        allow()


try:
    main()
except SystemExit:
    raise
except Exception as e:  # fail closed
    print(f"guard error: {e!r}", file=sys.stderr)
    sys.exit(2)
