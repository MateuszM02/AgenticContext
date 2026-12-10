"""Shell command, pipeline, git commit/push, and file access safety rules."""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess

from agentic.guard.paths import PROTECTED_INLINE, GuardDeny, is_protected_path, norm
from agentic.security import EMAIL, RESULTS, SECRET_ARG, SECRET_PATH, find_secret

SHELL_RUNNERS = {"sh", "bash", "zsh", "dash", "ash", "ksh", "python", "python3", "py", "perl", "ruby", "node"}
FETCH_CMDS = {"curl", "wget", "fetch"}
MUTATORS = {"tee", "cp", "mv", "rm", "ln", "chmod", "truncate", "install", "dd"}
INTERPRETERS = {"python", "python3", "py", "node", "perl", "ruby", "php"}
WRAPPER_VAL_FLAGS = {
    "sudo": {
        "-u", "-g", "-h", "-p", "-r", "-t", "-U", "-C", "-D", "-R", "-T",
        "--user", "--group", "--host", "--prompt", "--role", "--type",
        "--other-user", "--close-from", "--chdir", "--chroot", "--command-timeout",
    },
    "env": {"-u", "-C", "--unset", "--chdir"},
    "nice": {"-n", "--adjustment"},
    "command": set(),
}
ROOTISH = re.compile(
    r"^(/|\\|~|\.|\.\.|\*|/\*|[a-z]:[/\\]?|/[a-z]/?|(/[a-z]|[a-z]:)[/\\]users([/\\][^/\\]*)?[/\\]?"
    r"|/(?:users|home)(?:/[^/]+)?/?|~/?|\$\{?HOME\}?/?)\*?$",
    re.I,
)
DANGER = (
    (r"\bgit\b(\s+-[cC]\s+\S+)*\s+push\b.*(\s--force(?!-with-lease)\b|\s-f\b|\s\+\S+)", "force push"),
    (r"\bgit\b.*\breset\s+--hard\b", "git reset --hard"),
    (r"\bgit\b.*\bclean\s+-\w*f", "git clean -f"),
    (r"\bgit\b.*\b(checkout|restore)\s+(--\s+)?\.(\s|$)", "discarding all working-tree changes"),
    (r"\bgit\b.*\bcommit\b.*--no-verify", "a commit that skips git hooks"),
    (r"\bgit\b.*\bcommit\b.*--author", "a commit with another author"),
    (r"(?i)\bRemove-Item\b.*-Recurse|\brmdir\s+/s\b|\brd\s+/s\b|\bdel\s+/[sq]\b", "a recursive delete"),
)


def scan_text(text: str, where: str) -> None:
    """Raises GuardDeny when text contains a recognized secret pattern."""
    name = find_secret(text)
    if name:
        raise GuardDeny(f"{name} pattern in {where}. Keep secrets in env vars or an ignored .env.")


def _split_env_payload(payload: str) -> list[str]:
    norm_p = re.sub(r"\\(?![\"'\\ ])", "/", payload)
    try:
        return shlex.split(norm_p, posix=True)
    except ValueError:
        return norm_p.split()


def strip_cmd_wrappers(words: list[str]) -> list[str]:
    """Strips env var assignments and command wrappers (sudo/env/nice/command + short/long flags and env -S)."""
    out = list(words)
    steps = 0
    while out and steps < 32:
        steps += 1
        head = out[0]
        if re.match(r"^[A-Za-z_]\w*=.*$", head):
            out = out[1:]
            continue
        base = os.path.basename(head).lower()
        if base not in WRAPPER_VAL_FLAGS:
            break
        val_flags = WRAPPER_VAL_FLAGS[base]
        out = out[1:]
        while out and out[0].startswith("-") and out[0] != "-":
            flag = out[0]
            out = out[1:]
            if flag == "--":
                break
            if base == "env" and flag.startswith("--split-string="):
                out = _split_env_payload(flag.split("=", 1)[1]) + out
                continue
            if base == "env" and flag == "--split-string":
                if out:
                    payload = out[0]
                    out = _split_env_payload(payload) + out[1:]
                continue
            if flag.startswith("--"):
                if "=" not in flag and flag in val_flags and out:
                    out = out[1:]
                continue
            for idx, ch in enumerate(flag[1:]):
                short = f"-{ch}"
                rest = flag[2 + idx :]
                if base == "env" and ch == "S":
                    if rest:
                        out = _split_env_payload(rest) + out
                    elif out:
                        payload = out[0]
                        out = _split_env_payload(payload) + out[1:]
                    break
                if short in val_flags:
                    if not rest and out:
                        out = out[1:]
                    break
    return out


def stage_exec(stage: str) -> str:
    """Extracts the effective lowercase executable basename for a pipeline stage."""
    try:
        words = shlex.split(stage.replace("\\", "/"), posix=True)
    except ValueError:
        words = stage.replace("\\", "/").split()
    words = strip_cmd_wrappers(words)
    return os.path.basename(words[0]).strip("\"'").lower() if words else ""


def has_pipe_to_shell(cmd: str) -> bool:
    """Detects piping fetched remote content directly into a shell or interpreter."""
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
            if ex in FETCH_CMDS or (
                re.search(r"(?i)\b(?:curl|wget|fetch)\b", st)
                and re.search(r"^(?:powershell|pwsh|sh|bash|zsh)\b", st, re.I)
            ):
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


def check_self_protect_shell(cmd: str, cwd: str) -> None:
    """Blocks shell commands that overwrite, delete, symlink, or rewrite protected guard/settings paths."""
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
                raise GuardDeny("modifying the guard hook or live agent settings via shell redirect is blocked; set AGENTIC_ALLOW_SELF_EDIT=1 if intended.")

        ex = os.path.basename(clean_words[0]).lower() if clean_words else ""
        is_mut = ex in MUTATORS or (ex == "sed" and any(w == "-i" or w.startswith("-i") for w in clean_words[1:]))
        if is_mut:
            for arg in clean_words[1:]:
                if arg.startswith("-"):
                    continue
                if is_protected_path(norm(arg, cur_cwd), arg, cur_cwd):
                    raise GuardDeny("modifying or linking the guard hook or live agent settings via shell is blocked; set AGENTIC_ALLOW_SELF_EDIT=1 if intended.")

        if ex in INTERPRETERS and any(w in ("-c", "-e") or w.startswith("-c") for w in clean_words[1:]):
            if PROTECTED_INLINE.search(s) or re.search(r"\bpretool\.py\b", s):
                raise GuardDeny("modifying the guard hook or live agent settings via inline interpreter is blocked; set AGENTIC_ALLOW_SELF_EDIT=1 if intended.")


def rm_targets(cmd: str):
    """Yields targets of recursive rm in each simple command, including inside bash/sh/zsh -c '...'."""
    for part in re.split(r"[;&|\n]+", cmd):
        norm_part = re.sub(r"\\(?![\"'\\ ])", "/", part)
        try:
            words = shlex.split(norm_part, posix=True)
        except ValueError:
            words = norm_part.split()
        words = strip_cmd_wrappers(words)
        if len(words) > 2 and os.path.basename(words[0]) in ("bash", "sh", "zsh") and words[1].startswith("-") and "c" in words[1]:
            yield from rm_targets(words[2])
        if words and os.path.basename(words[0]) == "rm":
            flags = [w for w in words[1:] if w.startswith("-")]
            if any(re.match(r"^-[a-zA-Z]*[rR]|^--recursive$", f) for f in flags):
                yield from (w for w in words[1:] if not w.startswith("-"))


def git_cwd(part: str, default_cwd: str) -> str:
    """Resolves git -C <dir> relative to default_cwd when present."""
    m = re.search(r"\bgit\b\s+-C\s+(\"([^\"]+)\"|'([^']+)'|(\S+))", part)
    if not m:
        return default_cwd
    target = os.path.expanduser(m.group(2) or m.group(3) or m.group(4))
    return os.path.join(default_cwd, target)


def check_bash(cmd: str, cwd: str) -> None:
    """Validates a shell command string against destructive, supply-chain, secret, and git rules."""
    for t in rm_targets(cmd):
        if ROOTISH.match(t) or re.match(r"^\$\{?\w+\}?/|^\$\(", t):
            raise GuardDeny(f"recursive delete of {t!r}. Ask the user to run it themselves if it is really needed.")
    parts = re.split(r"[;&|\n]+", cmd)
    if has_pipe_to_shell(cmd):
        raise GuardDeny("piping remote content directly to a shell or interpreter. Inspect the script first or ask the user.")
    check_self_protect_shell(cmd, cwd)
    for part in parts:
        for rx, name in DANGER:
            if re.search(rx, part):
                raise GuardDeny(f"{name}. Ask the user to run it themselves if it is really needed.")
    if SECRET_ARG.search(cmd):
        raise GuardDeny("the command reads or copies a secret file. Ask the user if it is really needed.")
    for m in re.finditer(r"(>>?|\btee\b|\bcp\b|\bmv\b)[^;&|]*?(\S*results/[^/\s'\"]+\.json)", cmd):
        if os.path.exists(os.path.join(cwd, m.group(2))) and RESULTS.search(norm(os.path.join(cwd, m.group(2)))):
            raise GuardDeny(f"{m.group(2)} exists; benchmark results are never overwritten")
    scan_text(cmd, "the command")

    def git(repo_cwd: str, *a: str):
        return subprocess.run(["git", "-C", repo_cwd, *a], capture_output=True, text=True, encoding="utf-8", errors="replace")

    for part in parts:
        repo_cwd = git_cwd(part, cwd)
        if re.search(r"\bgit\b.*\bcommit\b", part):
            email = git(repo_cwd, "config", "user.email").stdout.strip()
            if email and email != EMAIL:
                raise GuardDeny(f"git user.email is {email}, expected {EMAIL}")
            scan_text(git(repo_cwd, "diff", "--cached").stdout, "the staged changes about to be committed")
            scan_text(git(repo_cwd, "diff", "HEAD").stdout, "the changes about to be committed")
            for f in git(repo_cwd, "-c", "core.quotepath=false", "ls-files", "--others", "--exclude-standard").stdout.splitlines():
                p = os.path.join(repo_cwd, f)
                if os.path.isfile(p) and os.path.getsize(p) < 1_000_000:
                    with open(p, encoding="utf-8", errors="replace") as fh:
                        scan_text(fh.read(), f)
        if re.search(r"\bgit\b.*\bpush\b", part):
            has_upstream = git(repo_cwd, "rev-parse", "--verify", "--quiet", "@{u}").returncode == 0
            log_args = ("log", "-p", "@{u}..HEAD") if has_upstream else ("log", "-p", "HEAD", "--not", "--remotes")
            scan_text(git(repo_cwd, *log_args).stdout, "the commits about to be pushed")


def check_file_access(ti: dict, cwd: str, is_write: bool) -> None:
    """Validates Read/Write/Edit tool inputs against secret files, self-protection, and benchmark overwrites."""
    raw_p = (
        ti.get("file_path")
        or ti.get("notebook_path")
        or ti.get("Path")
        or ti.get("AbsolutePath")
        or ti.get("TargetFile")
        or ""
    )
    p = norm(raw_p, cwd)
    if SECRET_PATH.search(p):
        raise GuardDeny(f"{p} is a secret file. Ask the user if it is really needed.")
    if not is_write:
        return
    if is_protected_path(p, raw_p, cwd):
        raise GuardDeny(f"{p} is guard/settings protected. Ask the user or set AGENTIC_ALLOW_SELF_EDIT=1.")
    if RESULTS.search(p) and os.path.exists(p):
        raise GuardDeny(f"{p} exists; benchmark results are never overwritten")
    for k in ("content", "new_string", "edits", "Content", "CodeContent", "Replacement", "ReplacementContent", "ReplacementChunks"):
        val = ti.get(k)
        if val:
            scan_text(val if isinstance(val, str) else json.dumps(val), p)
