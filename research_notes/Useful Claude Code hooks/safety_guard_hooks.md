# Safety guard hooks: secrets, destructive commands, protected files, git author/branch, sensitive reads (Windows + Git Bash, no jq)

Research date: 2026-11-07. Sources: official Claude Code docs (hooks, permissions, sandboxing), the anthropics/claude-code repo, gitleaks' default ruleset, community hook collections, and incident write-ups. I also built a prototype guard script on this machine (Windows 11, Git Bash, `python` 3.14 from msys64) and ran it against 29 test inputs. The measured results are labelled "local test" below.

## Q1. PreToolUse matchers for Bash/Edit/Write/Read: parsing the input JSON without jq, and denying with a reason

### Takeaway
One Python script with no dependencies can read stdin JSON and deny calls, either by printing `hookSpecificOutput.permissionDecision: "deny"` with a reason or by exiting 2 with the reason on stderr. One matcher (`Bash|PowerShell|Monitor|Read|Edit|Write|MultiEdit|NotebookEdit|mcp__.*`) covers every path. The main trap is failing open: any crash that exits 1, or a timeout, lets the call run unless you set `onFailure: "block"`.

### Cited Findings
- **Input shape.** PreToolUse stdin JSON has `session_id`, `cwd`, `permission_mode`, `hook_event_name`, `tool_name`, `tool_input` and `tool_use_id`. Bash `tool_input` has `command`, `description`, `timeout` and `run_in_background`. Calls from subagents also carry `agent_id` and `agent_type`. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **File tool inputs.** Write has `file_path` and `content`. Edit has `file_path`, `old_string`, `new_string` and `replace_all`. Read has `file_path`, `offset` and `limit`. PowerShell has `command` plus the same fields as Bash. `file_path` is always absolute, and on Windows it arrives with backslashes, so the docs say "Normalize separators before comparing." — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **How to deny:**
  - (a) Exit 2. Stderr becomes the reason Claude sees, and exit 2 blocks even if stdout says allow.
  - (b) Exit 0 with this JSON on stdout: `{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"..."}}`. Valid decisions are `allow`, `ask`, `deny` and `defer`.
  - When several hooks answer, the precedence is deny > defer > ask > allow.
  - Exit 0 with no output means "no decision", so the normal permission flow continues.
  - — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Exit 1 is NOT blocking.** "Exit 1 is not a blocking code. Use exit 2 for policy enforcement." A PreToolUse hook that times out also does not block, unless `"onFailure": "block"` is set (v2.1.295+). The default timeout for command hooks is 600 s. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Matcher syntax.** A matcher containing only letters, digits, `_`, `-`, `|` and spaces is matched as an exact name or a list, for example `Edit|Write`. Anything else is an unanchored JS regex, so `Edit.*` also matches `NotebookEdit`.
  - MCP tools need `mcp__server__.*`; a bare `mcp__memory` matches nothing.
  - A `Bash` matcher also fires for Monitor-tool commands (v2.1.314+).
  - — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **The `if` field.** `if` takes one permission-rule pattern, for example `"if": "Bash(rm *)"`. It splits subcommands, strips `VAR=` prefixes and checks inside `$()`. The docs call it best-effort: "use the permission system for hard allow/deny rules." — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Windows shell.** Shell-form hook commands run in Git Bash on Windows, falling back to PowerShell. Exec form (`command` plus `args`) needs a real `.exe`, so `.cmd`/`.bat` shims need shell form. The docs recommend exec form with `args` so paths are passed verbatim and are not open to injection. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Official stdlib-only example.** Anthropic's `bash_command_validator_example.py` does `json.load(sys.stdin)`, reads `tool_input.command`, matches a list of (regex, message) pairs, prints the messages to stderr and exits 2. — [anthropics/claude-code examples](https://github.com/anthropics/claude-code/blob/main/examples/hooks/bash_command_validator_example.py)
- **Local test: interpreter start-up on this machine** (average of 5 runs from Git Bash):
  - `python -I -c pass`: 64 ms
  - `py -3 -I -c pass`: 91 ms
  - `node -e 0`: 296 ms
  - So Python is the cheapest parser here. Node, the usual community choice, costs about 4–5 times as much on this machine.
- **Local test: full guard script cost:**
  - About 105 ms per call on the non-git path.
  - About 255 ms per call on the `git commit` path, because it also runs `git config` and `git diff`.
- **Local test: fail-open demonstrated.** While iterating, I left a typo in a regex string literal, which raised a Python SyntaxError. Python exited 1, and all 29 test cases, including `rm -rf ~` and the token-in-Write case, came back as ALLOW. This is exactly the fail-open behaviour the docs describe for non-2 exit codes.
- **Local test: harness quoting trap.** In the Bash tool, a single-quoted test string `'{"file_path":"C:\\p"}'` reached the script with only one backslash, which made the JSON invalid. Hand-written JSON test fixtures with Windows paths are unreliable. Generate them with `json.dumps` in Python instead.

**Recommended config (user scope, `~/.claude/settings.json`):**

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash|PowerShell|Monitor|Read|Edit|Write|MultiEdit|NotebookEdit|mcp__.*",
        "hooks": [
          {
            "type": "command",
            "command": "python -I \"$HOME/.claude/hooks/guard.py\"",
            "timeout": 10,
            "onFailure": "block"
          }
        ]
      }
    ]
  }
}
```

This uses shell form because it runs under Git Bash. Exec form would also work, with `"command": "C:/msys64/mingw64/bin/python.exe", "args": ["-I", "<abs path>/guard.py"]`. Exec form avoids quoting problems but hard-codes the interpreter path.

**Prototype guard script.** It is stdlib-only and was tested locally; 29 cases gave the expected result. It denies via JSON and exits 2 on any internal error, so it fails closed:

```python
import json, os, re, subprocess, sys
SECRET_RES = [  # derived from gitleaks default rules (see Q3)
 (r"sk-ant-(?:api03|admin01)-[A-Za-z0-9_\-]{93}AA", "Anthropic key"),
 (r"gh[pousr]_[0-9A-Za-z]{36}", "GitHub token"),
 (r"github_pat_\w{82}", "GitHub fine-grained PAT"),
 (r"\b(?:A3T[A-Z0-9]|AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16}\b", "AWS access key id"),
 (r"-----BEGIN[ A-Z0-9_-]{0,100}PRIVATE KEY(?: BLOCK)?-----", "private key"),
 (r"\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{20,}", "OpenAI key"),
 (r"\bAIza[\w-]{35}\b", "Google API key"),
 (r"\bhf_[A-Za-z]{34}\b", "Hugging Face token"),
 (r"xox[baprs]-[0-9A-Za-z-]{10,}", "Slack token"),
 (r"\b(?:sk|rk)_live_[A-Za-z0-9]{10,99}\b", "Stripe live key"),
]
SECRET_FILES = re.compile(r"(^|/)(\.env(\.[^/]*)?|id_(rsa|ed25519|ecdsa)[^/]*|[^/]*\.(pem|key|p12|pfx)|github-recovery-codes\.txt|\.git-credentials|\.netrc)$|/\.ssh/|/\.aws/", re.I)
PROTECT_OVERWRITE = re.compile(r"/results/[^/]+\.json$", re.I)
DANGER = [
 (r"\brm\s+(-[a-zA-Z]*[rR][a-zA-Z]*|--recursive)\b[^;&|]*\s[\x22\x27]?(/|~|\$HOME|\$\{?\w+\}?|\x5c|[A-Za-z]:|/[a-z]/|\.\.|\*|\"?\$\()", "recursive rm on root/home/variable/parent/glob path"),
 (r"\b(bash|sh|zsh)\s+-\w*c\b.*\brm\s+-\w*[rR]", "rm -r hidden inside bash -c"),
 (r"\bRemove-Item\b.*-Recurse|\brmdir\s+/s\b|\brd\s+/s\b|\bdel\s+/[sq]", "recursive delete (PowerShell/cmd)"),
 (r"\bgit\b(?:\s+-[cC]\s+\S+)*\s+push\b.*(\s--force(?!-with-lease)\b|\s-f\b|\s\+\S+)", "force push"),
 (r"\bgit\b.*\breset\s+--hard\b", "git reset --hard"),
 (r"\bgit\b.*\bclean\s+-\w*f", "git clean -f"),
 (r"\bgit\b.*\b(checkout|restore)\s+(--\s+)?\.(\s|$)", "discard all working-tree changes"),
 (r"\bgit\b.*\bcommit\b.*(--no-verify|\s-n\b)", "commit skipping git hooks"),
 (r"\bgit\b.*\bcommit\b.*--author", "commit with explicit --author"),
 (r"(>|\btee\b|\bcp\b|\bmv\b)[^;&|]*results/[^/\s]+\.json", "write into results/*.json"),
 (r"github-recovery-codes|\.env\b(?!\.example)|\.ssh/|id_rsa|id_ed25519", "touches a secret file"),
]
def norm(p): return os.path.normcase(os.path.abspath(p)).replace("\\", "/") if p else ""
def deny(msg):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
        "permissionDecision": "deny", "permissionDecisionReason": "guard: " + msg}}))
    sys.exit(0)
def scan(text, where):
    for rx, name in SECRET_RES:
        if re.search(rx, text or ""): deny(f"{name} pattern found in {where}; keep secrets in env vars or an ignored .env")
def main():
    d = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    t, ti, cwd = d.get("tool_name", ""), d.get("tool_input", {}) or {}, d.get("cwd", ".")
    if t in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit"):
        p = norm(ti.get("file_path") or ti.get("notebook_path") or "")
        if SECRET_FILES.search(p) and not p.endswith(".env.example"): deny(f"{p} is a secret file")
        if t == "Write" and PROTECT_OVERWRITE.search(p) and os.path.exists(p): deny(f"{p} exists; results/*.json must never be overwritten")
        if t in ("Edit", "MultiEdit") and PROTECT_OVERWRITE.search(p): deny(f"{p} is a protected results file")
        scan(ti.get("content") or ti.get("new_string") or json.dumps(ti.get("edits", "")), p)
    elif t in ("Bash", "PowerShell", "Monitor"):
        c = ti.get("command", "")
        for rx, name in DANGER:
            if re.search(rx, c, re.I if t == "PowerShell" else 0): deny(f"{name}. Ask the user to run it themselves if it is really needed")
        scan(c, "the command")
        g = lambda *a: subprocess.run(["git", "-C", cwd, *a], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
        if re.search(r"\bgit\b.*\bcommit\b", c):
            email = g("config", "user.email").strip()
            if email and email != "mat.maz.opole@gmail.com": deny(f"git user.email is {email}, expected mat.maz.opole@gmail.com")
            scan(g("diff", "HEAD") + g("diff", "--cached"), "the pending diff")
        if re.search(r"\bgit\b.*\bpush\b", c):
            scan(g("log", "-p", "@{u}..HEAD"), "commits about to be pushed")
    elif t.startswith("mcp__") and re.search(r"(write|edit|create|push|update)", t, re.I):
        scan(json.dumps(ti), t)
try: main()
except SystemExit: raise
except Exception as e:
    print(f"guard error: {e}", file=sys.stderr); sys.exit(2)   # fail closed
```

**Local test results:**

- **Denied (correct):** `rm -rf ~/x`; `cd x && rm -rf "$(cygpath -u 'C:\')" 2>/dev/null`; `rm -rf "\\"`; `rm -rf C:/Users/USER~1`; `rm -rf $X`; `bash -lc "export X=$(mktemp -d); rm -rf $X"`; PowerShell `Remove-Item ... -Recurse -Force`; `git -C . push --force origin main`; `git push origin +main`; `git status && git reset --hard HEAD~1`; `git commit --author=...`; `python run.py > results/run1.json`; `cat .env`; a `ghp_` token in a command, in a Write, and in an MCP `create_or_update_file`; Read of `.env.local`, `~/.ssh/id_ed25519` and `github-recovery-codes.txt`; Edit of `results/r.json`.
- **Allowed (correct):** `rm -rf build/`, `rm notes.txt`, `git push --force-with-lease`, `grep -rn TODO src | head`, Read `.env.example`, a normal Write.
- **Allowed (bypasses, by design of string matching):** `find . -name '*.tmp' -delete` and `python -c "import shutil; shutil.rmtree('C:/Users')"`.
- **False positive found:** `cp .env.example .env.sample` was denied, because `.env.sample` matches `\.env\b`.
- **Bug found and fixed during testing:**
  - The first version allowed `rm -rf "\\"` because the target was quoted. The fix was to allow an optional quote before the target: `[\x22\x27]?`.
  - A stray `\\?` in an earlier version made every `rm -rf` match, including `rm -rf build/`.
  - Regex lists like this need a test harness.

### Inferences
- For this user, Python is the right parser. It is already on PATH in Git Bash, its start-up was fastest locally, and it is stdlib-only. Use `python -I` (isolated mode) so a stray `json.py` in the project cwd can't hijack the hook.
- Always pair the hook with `"onFailure": "block"` and a top-level `except` that exits 2. Otherwise a single typo silently turns the guard off, as the local test showed.
- Return JSON `deny` rather than exit 2 for policy hits. Both reach Claude, but JSON lets you switch some rules to `"ask"` later, for example force-with-lease or a commit on main. Keep exit 2 for internal errors.
- A latency of about 100 ms per tool call is acceptable. Even 200 tool calls in a session add only about 20 s in total.

### Gaps
- I did not verify which `python` Git Bash resolves when Claude Code launches hooks from the desktop app, as opposed to the terminal `claude`, since PATH can differ. Run the hook once from `/hooks` or a test session in both apps.
- I could not confirm whether `MultiEdit` still exists as a separate tool name in current versions. It is harmless to keep in the matcher.

## Q2. Hooks vs `permissions.deny` vs sandboxing: when is a hook redundant?

### Takeaway
On native Windows the sandbox is not available, so this user has two layers: deny rules and hooks. Deny rules are reliable for the canonical spelling of a command or path, and they now also cover `cat`/`head`/redirection targets in Bash. Hooks add content inspection (secret regexes, git author, overwrite-if-exists, aliased paths) that deny rules cannot express. Use both: deny rules for the simple cases, and the hook for everything that depends on content or context.

### Cited Findings
- **Order of evaluation.** Permission rules are evaluated deny → ask → allow. A PreToolUse hook's `allow` cannot override a deny or ask rule. A hook that exits 2 blocks even when an allow rule matches. — [Permissions](https://code.claude.com/docs/en/permissions)
- **Bash deny rules match command text.** They match after splitting on `&&`, `||`, `;`, `|`, `|&`, `&` and newlines, and after stripping wrappers. The docs say they are "not a security boundary around the program": `Bash(rm *)` does not stop `/bin/rm -rf build/` or `bash -c 'rm -rf build/'`, and `Bash(git push *)` does not stop `git -C . push origin main`, `git -c push.default=current push ...` or `git 'push' origin main`. — [Permissions](https://code.claude.com/docs/en/permissions)
- **Argument-constraining Bash patterns are "fragile".** The docs recommend PreToolUse hooks or the sandbox for anything stronger. — [Permissions](https://code.claude.com/docs/en/permissions)
- **Read/Edit deny rules reach into Bash.** They apply to Claude's file tools and to Bash file commands Claude Code recognises (`cat`, `head`, `tail`, `sed`, `tee`) and to redirection targets. They do NOT apply to `grep -r pattern .` or to Python/Node scripts that open files themselves. — [Permissions](https://code.claude.com/docs/en/permissions)
- **Windows path normalisation in rules.** On Windows, paths are normalised to POSIX form before matching (`C:\Users\alice` → `/c/Users/alice`). Use `//c/**/.env` for one drive or `//**/.env` for all drives. In user settings, `/path` anchors at `~/.claude/path`, so use `//` or `~/` for rules that should apply everywhere. — [Permissions](https://code.claude.com/docs/en/permissions)
- **The sandbox does not run on native Windows.** "On native Windows, Claude Code runs commands unsandboxed. To use the sandbox on a Windows machine, run Claude Code inside a WSL2 distribution." Even where it runs, it covers only Bash/PowerShell/Monitor and their children, not Read/Edit/Write/WebFetch. It also allows reading credential files by default, and hooks and MCP servers run outside it. — [Sandboxing](https://code.claude.com/docs/en/sandboxing)
- **Hard limits on writes outside the working directories.** `permissions.blockWritesOutsideWorkingDirectories` makes Write/Edit/NotebookEdit refuse writes outside the working dirs in every mode, including bypassPermissions. It does not limit shell commands, MCP tools or hook programs. — [Permissions](https://code.claude.com/docs/en/permissions)
- **Auto-read secrets.** Knostic reported (Dec 2025) that Claude Code automatically loads `.env*` files without notifying the user. — [Knostic](https://www.knostic.ai/blog/claude-cursor-env-file-secret-leakage); summary at [NHI Mgmt Group](https://nhimg.org/articles/claude-code-auto-reads-env-files-exposing-secrets-by-default/)
- **Deny rules that didn't take effect.**
  - Issue #24846 (Feb 2026): read-deny rules for `.env*` were not enforced. The issue was closed as a duplicate of #6699 with no fix described. The reporter used a nested `permissions.read.deny` format, which may not be valid syntax, so this may be partly a config error. — [GitHub #24846](https://github.com/anthropics/claude-code/issues/24846)
  - Issue #46672: a `Read(*/.env*)` deny rule was not enforced at session start, but started working after settings.json was edited mid-session. — [search result for GitHub #46672](https://github.com/anthropics/claude-code/issues/46672) (not opened directly)
- **`@` file mentions skip PreToolUse.** No PreToolUse hook fires for `@` file references, including Read hooks. The workaround is `CLAUDE_CODE_DISABLE_FILE_MENTIONS=1` or a Read deny rule. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Community layering advice.** Use deny rules plus a PreToolUse hook plus worktrees plus sandbox plus managed settings. Each layer has gaps; for example, hooks miss deletion that doesn't go through the shell. — [DEV: Claude Code Safety Guide](https://dev.to/owen_fox/claude-code-safety-guide-prevent-accidental-file-deletion-with-hooks-permissions-git-worktrees-38a7)

**Recommended deny/ask rules for this user (`~/.claude/settings.json`), to pair with the hook:**

```json
{
  "permissions": {
    "deny": [
      "Read(//**/.env)", "Read(//**/.env.*)", "Edit(//**/.env)", "Edit(//**/.env.*)",
      "Read(~/.ssh/**)", "Edit(~/.ssh/**)", "Read(~/.aws/**)", "Read(~/.git-credentials)",
      "Read(//**/github-recovery-codes.txt)", "Edit(//**/github-recovery-codes.txt)",
      "Bash(git push --force *)", "Bash(git push -f *)", "Bash(git reset --hard *)", "Bash(git clean -f*)",
      "Bash(rm -rf /*)", "Bash(rm -rf ~*)"
    ],
    "ask": ["Bash(git push *)", "Bash(rm -r *)", "Bash(rm -rf *)", "PowerShell(Remove-Item *)"],
    "disableBypassPermissionsMode": "disable"
  }
}
```

`.env.example` would also be caught by `Read(//**/.env.*)`. If Claude needs to read it, allow it explicitly or let the hook handle `.env` alone. I did not test this rule set locally.

### Inferences
- **When the hook is redundant.** The hook adds nothing for the plain spellings `cat .env`, `Read .env` and `git reset --hard`; deny rules already cover them.
- **When the hook is not redundant.** It is needed for:
  - (a) secret content in Write/Edit/MCP payloads and pending diffs;
  - (b) checking the git author email;
  - (c) refusing to overwrite *existing* `results/*.json` while still allowing new ones;
  - (d) aliased or variable delete targets (`$X`, `cygpath`, 8.3 names, `"\\"`, `bash -lc`);
  - (e) `git -C . push --force`, which deny rules miss according to the docs.
- **Neither layer covers interpreter-level operations.** `python -c "shutil.rmtree(...)"`, `find -delete` and Node scripts get past both. Without a sandbox on native Windows, the real backstops are git (commit often, keep remotes) and Windows File History or Volume Shadow Copies. WSL2 would enable the sandbox, but it changes this user's whole workflow.
- **The user's "prefers to run privileged/admin operations themselves" rule fits deny-with-reason well.** The reason text can say "ask the user to run it", and Claude relays the command instead of retrying with another spelling.

### Gaps
- I found no official statement on whether #6699 (deny rules not enforced) is fixed in late-2026 builds. After installing, verify with a test `.env` that holds a fake value.
- The docs page on mods mentions that, without managed settings or a Team/Enterprise login, a mod can approve a call that a PreToolUse hook blocked. I did not research which mods this user has installed.

## Q3. Secret detection without extra installs vs gitleaks/trufflehog; performance and false positives

### Takeaway
About 10 provider-prefixed regexes copied from gitleaks' default rules catch the high-value formats this user handles (GitHub, Anthropic, AWS, private keys, OpenAI, HF, Google, Slack, Stripe) with very few false positives, at no install cost. Gitleaks adds more than 200 rules plus entropy-based generic detection. It is a single binary that is not installed here, and it is best used as a git pre-commit hook rather than a per-tool-call hook.

### Cited Findings
- **Gitleaks regexes (verbatim):**
  - `ghp_[0-9a-zA-Z]{36}`, `github_pat_\w{82}`, `gho_…`, `(?:ghu|ghs)_…`, `ghr_…`
  - Anthropic: `\b(sk-ant-api03-[a-zA-Z0-9_\-]{93}AA)…` and an admin variant with `sk-ant-admin01-`
  - AWS: `\b((?:A3T[A-Z0-9]|AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16})\b`
  - Private keys: `(?i)-----BEGIN[ A-Z0-9_-]{0,100}PRIVATE KEY(?: BLOCK)?-----[\s\S-]{64,}?KEY(?: BLOCK)?-----`
  - GCP `AIza[\w-]{35}`, HF `hf_[a-z]{34}` (case-insensitive), Stripe `(?:sk|rk)_(?:test|live|prod)_…`, plus 9 Slack rules
  - The generic-api-key rule uses entropy 3.5 plus keywords (`api`, `key`, `secret`, `token`, `password`, …). The file holds well over 200 rules.
  - — [gitleaks.toml](https://raw.githubusercontent.com/gitleaks/gitleaks/master/config/gitleaks.toml)
- **Gitleaks vs TruffleHog in practice.** Gitleaks is described as the fast pre-commit choice, with no network calls and sub-second feedback, and false positives handled by allowlists. TruffleHog verifies live credentials against the provider APIs, which cuts triage but is slower. The common pattern is Gitleaks in pre-commit and TruffleHog in CI. — [Jit](https://www.jit.io/blog/trufflehog-vs-gitleaks-a-detailed-comparison-of-secret-scanning-tools), [Trunk](https://trunk.io/learn/gitleaks-vs-trufflehog-comparing-secret-scanning-tools), [AppSec Santa](https://appsecsanta.com/gitleaks-vs-trufflehog)
- **The only numeric benchmark found is weak.** A DEV post claims Gitleaks 8.18 had a 94.2% true-positive rate and a 1.1% false-positive rate on 12,000 test secrets, scanning 100 MB in 12 s. The numbers are hard to reconcile and there is no independent replication. — [DEV benchmark](https://dev.to/johalputt/benchmark-gitleaks-8-vs-trufflehog-3-vs-spectral-2-for-secret-detection-accuracy-in-git-repos-36l9)
- **Community secret hooks are filename-based.** karanb192/claude-code-hooks `protect-secrets` matches `Read|Edit|Write|Bash|Grep`. It blocks `.env`, SSH keys, cloud credentials and keystores, and sending them to external CLIs. The README shows no content regexes. It is Node-only, has 1,949 tests passing, and is MIT-licensed with 577 stars. — [karanb192/claude-code-hooks](https://github.com/karanb192/claude-code-hooks)
- **Local test cost.** Scanning content with the 10 regexes added no measurable cost beyond interpreter start-up (about 105 ms total per call). Scanning `git diff HEAD` plus `git diff --cached` on commit raised it to about 255 ms in the small claude-global repo.
- **Local test: no gitleaks.** `gitleaks` is not on PATH on this machine.

### Inferences
- **False-positive rate of prefix regexes.** The prefixed formats (`ghp_`, `sk-ant-api03-…AA`, `AKIA…`, `-----BEGIN … PRIVATE KEY-----`) have near-zero false positives in normal code, because the prefixes plus fixed lengths are distinctive. The main expected false positives are documentation or test fixtures that contain fake tokens of the exact length, and PEM headers inside docs. I found no published rate for this subset; the estimate comes from the regex structure.
- **Drop gitleaks' generic entropy rule from a per-tool-call hook.** It is the noisy one according to the comparison articles, and Write/Edit calls happen constantly.
- **Best split for this user:**
  - (1) The Python hook scans Write/Edit/MCP content and the pending diff on `git commit`/`git push` (prefix regexes only).
  - (2) Optionally, install gitleaks (single exe, winget or scoop) as a **global git pre-commit hook** via `git config --global core.hooksPath`, running `gitleaks git --pre-commit --staged`. That catches every commit path, including ones Claude spells oddly and the user's own.
  - Git's documented hook mechanism: [githooks](https://git-scm.com/docs/githooks), [core.hooksPath](https://git-scm.com/docs/git-config#Documentation/git-config.txt-corehooksPath). These links are standard git references and were not fetched in this session.
  - The hook's `--no-verify` deny rule protects that git hook from being skipped by Claude.
- **Timing pitfall for commit scanning.** In `git add -A && git commit`, the PreToolUse hook runs *before* `git add`, so `git diff --cached` alone misses unstaged files. That is why the prototype also scans `git diff HEAD`. Untracked new files are still missed. The git-level pre-commit hook does not have this problem.
- **The AppForge memory repo (Markdown) is a good fit.** The Write/Edit content scan blocks a token pasted into a memory file before it is ever written, which a pre-commit hook would only catch later.

### Gaps
- I found no rigorous, independent false-positive rate for gitleaks or for prefix-only regex sets.
- I did not measure gitleaks' run time on Windows, because it is not installed.
- Anthropic key length: gitleaks' pattern (`api03-` + 93 characters + `AA`) may not match every key format Anthropic has issued, such as newer key families. I did not verify this against Anthropic documentation.

## Q4. Known pitfalls: chained commands, PowerShell vs bash strings, Windows path normalisation, bypass by subagents/MCP

### Takeaway
String-matching hooks are a speed bump, not a boundary. Search the whole command string (unanchored), not just its start, and normalise Windows paths. Match `PowerShell` and `mcp__.*` as well as `Bash`. Hooks DO fire inside subagents. The real holes are interpreter-level operations, `@` mentions, aliased paths, and the hook failing open.

### Cited Findings
- **Subagents are covered.** Hooks from settings, managed policy and plugins run inside subagents, and tool events carry `agent_id` and `agent_type`. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **MCP tools are matched by name** (`mcp__<server>__<tool>`). The docs advise basing trust decisions on the `mcp_server.source` field, not on the name prefix. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **PowerShell is a separate tool.** It has its own `PowerShell(...)` rules, and its AST is split on `|`, `;`, and `&&`/`||` (PS7+). A PowerShell hook needs its own handler or `Bash|PowerShell` in the matcher. — [Permissions](https://code.claude.com/docs/en/permissions); [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Shell writes skip Edit/Write hooks.** Bash writes to a file do not trigger `Edit|Write` hooks; use the `FileChanged` event to observe them. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Windows deletion incidents (Sep–Oct 2026).** Four user reports, as summarised by a third-party tracker and not verified against GitHub:
  - #92593: `rm -rf "\\"` in Git Bash was translated by MSYS to `C:\`.
  - #95426: `rm -rf "$(cygpath -u 'C:\')" 2>/dev/null` deleted about 600 GB.
  - #97660: PowerShell expanded `$X` to empty inside `bash.exe -lc "...rm -rf $X"`. "A protected-path check ... didn't catch rm -rf inside a nested bash -lc", and "Auto mode approved the command."
  - #99193: `rm -rf C:/Users/<USER83>~1`, the 8.3 short name of the home directory, deleted about 116 GB including `.ssh` and gh tokens.
  - In two cases, stopping Claude did not kill the child `rm.exe`.
  - The tracker's lesson: resolve paths (short names, MSYS forms) before checking them.
  - — [vibegraveyard.ai](https://vibegraveyard.ai/story/claude-code-windows-path-alias-recursive-deletions/)
- **Earlier deletion reports:**
  - Home-directory deletion, Oct 21, 2025 (#10077), via mirror.
  - `rm -rf $HOME` caused by an env var not persisting between Bash tool calls (#75859, Jul 2026).
  - Desktop/Downloads wiped during a "cleanup" (#82471).
  - Sources: [claudeissues #10077](https://claudeissues.com/issue/10077-bug-critical-claude-code-executed-rm-rf-deleting-entire-home-directory), [#75859](https://claudeissues.com/issue/75859-claude-code-ran-rm-rf-against-home-due-to-env-var-not-persisting-between-bash-to), [#82471](https://claudeissues.com/issue/82471-bug-claude-code-recursively-deleted-all-files-in-downloads-and-desktop-plus-rese). These are third-party mirrors.
- **Community-listed bypasses of regex hooks:** variables (`DIR=~ && rm -rf $DIR`), subshells (`$(echo rm) -rf .`), chains where `rm` is not first, custom scripts, and non-shell deletion. — [DEV: Claude Code Safety Guide](https://dev.to/owen_fox/claude-code-safety-guide-prevent-accidental-file-deletion-with-hooks-permissions-git-worktrees-38a7)
- **Local test outcomes:**
  - Unanchored `re.search` across the whole string caught `git status && git reset --hard`, `cd x && rm -rf "$(cygpath …)"` and the nested `bash -lc` case.
  - Matching `rm` with `[\x22\x27]?` before the target was needed to catch the quoted `"\\"` form.
  - Normalising with `os.path.normcase(os.path.abspath(p)).replace("\\","/")` made `C:\Users\USER\.ssh\id_ed25519` match `/\.ssh/` (the result is lower-cased).
  - Not caught: `find -delete` and `python -c shutil.rmtree(...)`.

### Inferences
- **Don't hard-match `C:` vs `/c/`.** Normalise. For Read/Edit, `os.path.realpath` (Windows Python) also expands 8.3 short names and junctions, which `abspath` does not. Consider using `realpath` for the protected-path check. This is untested; check it on this machine with a `USER~1` path.
- **For Bash, the guard should deny on any variable or command-substitution target in a recursive `rm`, rather than trying to resolve it.** The incidents show that resolution happens in a shell the hook never sees. The prototype does this; the cost is denying legitimate `rm -rf "$TMPDIR/x"`, which Claude can redo with a literal relative path.
- **Auto mode is not a substitute.** Issue #97660 reports that auto mode approved the fatal command. The hook still runs in auto and bypass modes, because PreToolUse fires before the permission decision.
- **Grep can leak secrets.** Add `Grep` to the matcher and deny when `path` points into `.ssh` or targets `.env`. Note that `grep -r` in Bash reads `.env` without naming it, which neither deny rules nor this hook catches.

### Gaps
- I could not verify the vibegraveyard and claudeissues incidents against the official GitHub issues; they are third-party mirrors.
- I did not test the hook with real Claude Code sessions, only with synthetic stdin JSON.

## Q5. Wrong author, commits to the default branch, protected files (results/*.json, recovery codes, memory repo), and fit for this user

### Takeaway
The prototype's `git commit` branch covers the author rule by checking `git config user.email` at hook time and refusing `--author`. A default-branch check is a simple `git rev-parse --abbrev-ref HEAD` returning "ask". `results/*.json` protection works best as "deny Write if the file exists, deny Edit always, deny shell redirects into it". Overall fit is high: one Python file, about 100 ms per call, no installs, and it directly encodes the user's standing rules.

### Cited Findings
- **Community git guards.** karanb192 `git-safety` blocks pushes to main/master, protected-branch deletion, direct changes on protected branches and destructive `gh` actions. Its `config-guard` blocks edits to settings files, `.claude/hooks/` and `.mcp.json`. Safety levels are critical, high and strict; "high" adds force push to main and `git reset --hard`. `HOOK_ASK_*` env vars switch matches from deny to ask. — [karanb192/claude-code-hooks](https://github.com/karanb192/claude-code-hooks)
- **Protected paths.** `.git` and `.claude` are built-in protected paths, but bypassPermissions mode skips prompts for them. `disableBypassPermissionsMode: "disable"` can be set in user settings to lock yourself out of bypass mode. — [Permissions](https://code.claude.com/docs/en/permissions)
- **Local test.** `git commit --author="X <x@y>"` was denied. In this repo, the `git config user.email` check runs in about 255 ms in total, together with the diff scan.

**Optional default-branch addition** (an untested sketch, to go inside the `git commit` branch of the guard):

```python
branch = g("rev-parse", "--abbrev-ref", "HEAD").strip()
if branch in ("main", "master") and not os.environ.get("CLAUDE_ALLOW_MAIN"):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
      "permissionDecision": "ask", "permissionDecisionReason": f"Committing directly to {branch}"}})); sys.exit(0)
```

### Inferences
- **Fit for this user:**
  - **Strong fit:** the secret scan on Write/Edit/MCP plus commit/push diff. It enforces "never commit secrets" and protects the AppForge memory repo.
  - **Strong fit:** results/*.json overwrite protection, because this rule cannot be expressed with deny rules (it has to allow new files but not overwrites).
  - **Strong fit:** recovery-codes and `.ssh` read denial.
  - **Strong fit:** recursive-delete denial with a reason pointing to "user runs it", which matches the preference for the user doing privileged or destructive operations.
  - **Medium fit:** the author check. It is cheap, but a misconfigured email is rare. A global `git config user.email` plus a git-level pre-commit hook would catch it for all tools.
  - **Optional:** the default-branch "ask". The user's repos (AppForge, claude-global, Agensi) appear to be single-author and may commit to main by design, so make it ask, not deny, or leave it out.
- **Edge cases:**
  - The prototype only checks `results/` path segments by name. The benchmark project's real path should be added explicitly, for example by matching the project root, so unrelated `results/*.json` files elsewhere don't get blocked.
  - `os.path.exists` on the normalised path works because `normcase` only lower-cases on Windows.
- **Start with "ask" for new rules.** Run a week in "ask" mode for borderline rules (default branch, `.env.sample`-style false positives) before switching them to deny. The community guide recommends the same trial period.
- **What not to adopt.** Don't install the full karanb192 Node pack as-is. Node start-up here is about 300 ms per spawn, and the pack is not stated to support Windows. Borrow its rule ideas (config-guard for `~/.claude/settings.json` and hooks, git-safety) into the single Python guard instead. Its `guard-pack` option, which runs all guards in one process, shows the same consolidation idea.

### Gaps
- Whether the user wants commits to main blocked at all is a preference question, not a research one.
- I did not test the default-branch snippet or `realpath`-based 8.3 resolution.
- The exact path of the benchmark project's `results/` folder is not known to me.
