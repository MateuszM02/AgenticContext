# Cheap Python guards beat clever LLM hooks

Five hooks are clearly worth installing for you, and four more are worth a trial. All of them are deterministic command hooks written in stdlib Python, and nearly all of them add **zero tokens** to the context unless they catch a problem. In ranked order:

1. One PreToolUse safety guard covering secrets, recursive deletes, secret-file reads, `--no-verify`/`--author` and the commit email.
2. A guard that stops anything overwriting existing benchmark `results/*.json` files.
3. An async auto-commit of the AppForge memory store after each `memory_write`.
4. An AppForge commit gate that checks the version bump.
5. A filter that shrinks the output of known noisy test and build commands.

The trial tier is a change-gated "verify before done" Stop hook, PreCompact summarizer guidance, a plugin-rebuild reminder, and a toast for terminal `claude` only.

The case rests on three facts:

- **Hooks enforce rules that CLAUDE.md text only suggests.** One practitioner found a "run black" instruction was followed about 80% of the time before moving it into a hook ([Crosley](https://blakecrosley.com/blog/claude-code-hooks-tutorial)).
- **Command hooks cost latency, not tokens.** On most events, success output goes to the debug log rather than the model ([Hooks reference](https://code.claude.com/docs/en/hooks)).
- **Python is the cheapest interpreter on this machine.** Measured locally, `python -I` starts in about 64 ms, `py` in 91 ms and `node` in about 296 ms.

On placement: put stable cross-project guards in user settings first, and move them into the account plugin only once they stop changing, because every plugin edit means a rebuild and re-upload. Project rules go in each project's `.claude/settings.json`. Machine-specific chores stay in user settings. Do not use `prompt`/`agent` hooks, auto-formatters, per-edit type checks or per-prompt context injectors. They either spend model calls (which conflicts with your "ask before LLM-based tests, newest Haiku only" rule) or fight your toolchain.

## Nine hooks ranked by value per millisecond

The ranking weighs how directly a hook enforces one of your standing rules against what it costs. Latencies below are local measurements from this research unless cited. Token costs come from the documented rule that `additionalContext`, exit-2 stderr and blocking `reason` text reach Claude, while `systemMessage` is shown only to the user ([Hooks reference](https://code.claude.com/docs/en/hooks)).

| # | Hook (event) | Rule it enforces | Where it lives | Latency | Tokens |
|---|---|---|---|---|---|
| 1 | Safety guard (PreToolUse, `Bash\|PowerShell\|Monitor\|Read\|Edit\|Write\|NotebookEdit\|mcp__.*`) | Never commit secrets; user runs destructive/admin ops; commit as MateuszM02 | User settings now, account plugin once stable | ~105 ms per matched call, ~255 ms on `git commit` | 0, or a one-line deny reason |
| 2 | Results overwrite guard (PreToolUse) | Benchmark `results/*.json` never overwritten | Benchmark project `.claude/settings.json` | ~100 ms on Edit/Write/Bash in that repo | 0 unless denied |
| 3 | Memory-store auto-commit (PostToolUse on `mcp__.*memory_write`, async; SessionEnd backstop) | Commit after every `memory_write` | User settings (machine-specific path) | 0 perceived (async) | 0, and it saves Claude's own git calls |
| 4 | AppForge version gate (PreToolUse, `if: "Bash(git commit*)"`) | Version-bump rule | AppForge `.claude/settings.json` | ~0.2–0.3 s, commits only | 0 unless blocked |
| 5 | Noisy-command output filter (PreToolUse `updatedInput`) | Token economy | Per project, scoped to known commands | ~0.1 s on matched commands | Negative: thousands saved per run |
| 6 | Change-gated verify (Stop) | Verify before done | Per project, AppForge first | Build + test time, only on turns that changed files | 0 when green; ~200–500 plus a fix turn on failure |
| 7 | Summarizer guidance (PreCompact) | Keep task state across compaction | Account plugin, next to the rules hook | ~0.1 s, compaction only | 0 in main context |
| 8 | Plugin-rebuild reminder (Stop, sync, `systemMessage`) | Rebuild and re-upload after plugin changes | claude-global project settings | ~0.1–0.3 s per turn end | 0 (shown to user only) |
| 9 | Input-needed toast (Notification) | None; convenience for terminal `claude` | User settings | ~0.5–1 s, async | 0 |

Hook 1 earns the top slot because it enforces three of your rules at once at roughly 20 s of total overhead across a 200-tool-call session. Hook 3 ranks above the version gate because it turns a rule Claude must remember on every `memory_write` into something that simply happens, and each skipped manual `git add`/`git commit` is a tool round trip saved. Hooks 6–9 are real but conditional wins, discussed below.

## One Python guard covers secrets, deletions and authorship

Native Windows leaves you only two defensive layers. The sandbox "runs commands unsandboxed" on native Windows and needs WSL2 ([Sandboxing](https://code.claude.com/docs/en/sandboxing)), so you are left with permission rules and hooks. Permission deny rules handle the canonical spellings well, and on Windows they normalise paths to `//c/...` form. The docs nonetheless say Bash rules are "not a security boundary": `Bash(git push *)` misses `git -C . push`, and Read/Edit deny rules miss `grep -r` and scripts that open files themselves ([Permissions](https://code.claude.com/docs/en/permissions)).

The hook covers what rules cannot express:

- **Secret content in Write/Edit/MCP payloads.** About ten provider-prefixed regexes adapted from gitleaks' default rules: GitHub, Anthropic, AWS, private keys, OpenAI, Google, Hugging Face, Slack and Stripe ([gitleaks.toml](https://raw.githubusercontent.com/gitleaks/gitleaks/master/config/gitleaks.toml)).
- **The pending diff on `git commit`, and outgoing commits on `git push`.**
- **The `git config user.email` check, and refusal of `--author` and `--no-verify`.**
- **Recursive deletes aimed at variables, `$(...)`, `~`, drive roots, quoted backslashes or 8.3 short names.**

The deletion patterns come from real incidents. Third-party trackers describe Windows wipes caused by `rm -rf "\\"`, `rm -rf "$(cygpath -u 'C:\')"`, a variable that expanded to nothing inside `bash -lc`, and an 8.3 home path; in one of them, auto mode approved the fatal command ([vibegraveyard](https://vibegraveyard.ai/story/claude-code-windows-path-alias-recursive-deletions/)). A hook's deny holds even in bypass mode, because PreToolUse fires before any permission-mode check ([Hooks guide](https://code.claude.com/docs/en/hooks-guide)).

The deny reason should say "ask the user to run it themselves". That fits your admin-operations rule: Claude hands you the command instead of retrying a different spelling. Pair the guard with `permissions.deny` entries for `.env`, `~/.ssh`, the recovery-codes file and `git reset --hard`, so the cheap layer catches the obvious cases.

A prototype of this guard passed 29 synthetic cases locally. It also exposed the single most important implementation detail: a typo raised a Python SyntaxError, the script exited 1, and **every dangerous case was silently allowed**. Exit 1 is non-blocking by design, and "Use `exit 2` for policy enforcement" ([Hooks reference](https://code.claude.com/docs/en/hooks)). The guard therefore needs both of the following:

- `"onFailure": "block"` in its config.
- A top-level `except` that exits 2.

The configuration is short:

```json
{"hooks":{"PreToolUse":[{"matcher":"Bash|PowerShell|Monitor|Read|Edit|Write|NotebookEdit|mcp__.*",
  "hooks":[{"type":"command","command":"python -I \"$HOME/.claude/hooks/guard.py\"","timeout":10,"onFailure":"block"}]}]}}
```

The guard's honest limits matter. It cannot see `find -delete`, `python -c "shutil.rmtree(...)"` or `grep -r` reading `.env`, and `@` file mentions skip PreToolUse entirely ([Hooks reference](https://code.claude.com/docs/en/hooks)). Treat it as a speed bump plus a secret scanner, not a boundary.

For commits you make yourself, the stronger complement is gitleaks as a global git pre-commit hook. It is not installed today, and installing it is your call. With it in place, the guard's `--no-verify` block keeps Claude from skipping it.

## Project rules belong in project settings, not the plugin

Rules that only make sense in one repository should live in that repository's `.claude/settings.json`. That keeps them from false-firing elsewhere. It is also the only hook location that reaches cloud sessions, which ignore `~/.claude/settings.json` and `settings.local.json` ([Settings](https://code.claude.com/docs/en/settings)).

**Benchmark results.** Protect `results/*.json` with three checks: deny Write when the file already exists, deny Edit always, and deny shell redirects, `cp`, `mv` or `tee` into that folder. This is a rule permission syntax cannot express, because it must allow new files while forbidding overwrites. Scope it to the benchmark repo rather than matching every `results/` folder on disk. Committing results and setting them read-only remain the real backstop against interpreter-level writes.

**AppForge version gate.** A PreToolUse hook with `if: "Bash(git commit*)"` reads the staged `package.json` and plugin manifest via `git show :path` and blocks with exit 2 when code changed without a version bump, or when the two versions disagree. This is a design sketch, not a published pattern. Adapt it to the exact wording of your rule, and also filter `git -C ... commit` inside the script, because `if` is best-effort ([Hooks reference](https://code.claude.com/docs/en/hooks)).

**Output filter.** The token-saving hook with the best official backing rewrites known noisy commands through `updatedInput`. Official guidance says filtering test output can cut context "from tens of thousands of tokens to hundreds" ([Costs](https://code.claude.com/docs/en/costs)). Limit it to `pytest`, `npm test`, the AppForge build and the benchmark runner. It should write the full log to disk, print failure lines plus a tail, and preserve the exit code, so nothing is hidden that Claude cannot Read on demand. rtk does this generically and claims 60–90% smaller Bash output, but its own README warns that figure "is not the same as cutting your bill" ([rtk](https://github.com/rtk-ai/rtk)). A ten-line filter you control is the safer first step.

**Change-gated Stop verification.** This is the contested item. Your research notes disagree on it, and both sides have a point:

- **Against:** a blocking Stop hook makes Claude continue, re-sending context, up to eight consecutive times ([Hooks reference](https://code.claude.com/docs/en/hooks)). There is also a known bug where `stop_hook_active` stayed false across re-fires, closed as stale without a fix ([#54360](https://github.com/anthropics/claude-code/issues/54360)).
- **For:** it is the only mechanism that makes "done means a check passed" deterministic.

The resolution is to gate it hard:

- Exit immediately if `stop_hook_active` is set.
- Exit if a 60-second sentinel file shows two recent blocks.
- Exit if `git status --porcelain` shows no source changes, which covers chat-only turns, the common case.
- Otherwise run the build and tests, and block only with a trimmed reason on real failure.

Gated this way, it costs nothing on green or chat-only turns. A failure costs one fix turn you would have needed anyway. Practitioner experience adds a warning: over-blocking on irrelevant turns "trains people to ignore it" ([Kothari](https://amitkoth.com/claude-code-stop-hooks)). Pilot it on AppForge only.

Hooks 5 and 6 share a Node trap. Hooks inherit PATH, where `node` is v21.7.1, while AppForge needs Node 22+. Any hook running the AppForge build must call the private Node 24 binary by absolute path. That makes the AppForge hooks machine-specific, so put them in `settings.local.json`, or have the script find Node 24 itself, if you want the shared file portable.

## Workflow hooks that remove chores at zero tokens

**Memory-store auto-commit.** Your rule that the AppForge memory store must be committed after each `memory_write` maps directly onto an async PostToolUse hook matching `mcp__.*memory_write`. Check the exact tool name in `/hooks`; a bare `mcp__memory` prefix matches nothing ([Hooks reference](https://code.claude.com/docs/en/hooks)). The script should:

- Stage and commit only the store path, using explicit `git add -- <store>` and `git commit -- <store>`, so unrelated work in claude-global is never swept in.
- Skip the commit during a merge or conflict.
- Reuse the guard's secret regexes on the staged diff.
- Never push.

Triggering per write rather than per turn gives one commit per memory entry, which matches your "one logical change per commit" rule. The memory key can go in the commit message. Git config supplies the MateuszM02 author.

Add a SessionEnd backstop with an explicit `timeout` of about 15 seconds. SessionEnd hooks share a 1.5-second budget by default, and plugin hook timeouts do not raise it ([Hooks reference](https://code.claude.com/docs/en/hooks)), so this backstop must live in user settings. Whether SessionEnd fires when a desktop session is archived rather than exited is unverified.

**Plugin-rebuild reminder.** A Stop hook in the claude-global repo compares the plugin and store sources against a stamp written by the build script. When they differ, it emits a `systemMessage` such as "plugin changed since last build: rebuild and re-upload". That message is shown to you and costs no tokens. It must run synchronously: an async hook's `systemMessage` goes to Claude on the next turn instead of to you ([Hooks reference](https://code.claude.com/docs/en/hooks)).

**PreCompact guidance.** PreCompact stdout becomes instructions to the compaction summarizer ([Hooks reference](https://code.claude.com/docs/en/hooks)). Your plugin's SessionStart hook already re-injects the roughly 3.3k-character rules file (about 800–900 tokens) on compaction. The missing piece is task state. A three-to-six-line PreCompact message is enough: preserve the active plan path and current step, exact benchmark numbers and commands, decisions with their reasons, uncommitted files, and pending memory writes.

Re-inject content directly rather than telling Claude to "go read X". A feature request reports that such read instructions are followed "hit or miss" ([#43733](https://github.com/anthropics/claude-code/issues/43733)). Keep the injected text tiny; a 15-line file "costs almost nothing", a 400-line one eats the headroom compaction bought ([Rulestack](https://dev.to/rulestack/what-survives-compaction-in-claude-code-and-how-to-keep-your-rules-alive-564p)).

**Notification toast.** The desktop app already notifies you when a Code session finishes and you are not viewing it ([Desktop](https://code.claude.com/docs/en/desktop)). A Notification hook on `permission_prompt|idle_prompt` therefore helps only terminal `claude`, which gets no desktop notification by default ([ContextBolt](https://contextbolt.com/blog/claude-code-notifications/)). BurntToast needs a one-time `Install-Module`, which you would run yourself. Because the settings file is shared, the hook also fires in desktop sessions about six seconds after a permission prompt. `CLAUDE_CODE_DISABLE_PERMISSION_PROMPT_NOTIFY_HOOKS=1` silences that ([Hooks reference](https://code.claude.com/docs/en/hooks)).

A custom statusline is not a hook, but it is the best zero-token addition for a token-conscious terminal user. It shows context-used percentage, 5-hour and 7-day limit usage, and cache warmth, and it "does not consume API tokens" ([Statusline](https://code.claude.com/docs/en/statusline)). Whether it renders in the desktop Code tab is undocumented.

## Windows details decide whether a hook silently fails open

**Placement follows three rules.**

- **Account plugin.** Its hooks load wherever the plugin is enabled, including desktop sessions ([Desktop](https://code.claude.com/docs/en/desktop)). Every change costs a rebuild and re-upload, so reserve it for hooks that have stopped changing: the guard after a week of tuning, and the PreCompact guidance.
- **Plugin path quoting.** Plugin hooks should use exec form (`command` plus `args`). A Windows `${CLAUDE_PLUGIN_ROOT}` expanded with backslashes was mangled by Git Bash into `C:Users...` ([#21878](https://github.com/anthropics/claude-code/issues/21878)), and the docs say to "set `args` whenever the hook references a path placeholder" ([Hooks reference](https://code.claude.com/docs/en/hooks)).
- **User settings.** These hot-reload mid-session ([Settings](https://code.claude.com/docs/en/settings)), so they are the right home while you iterate and for anything tied to this machine's paths.

**Other failure modes to design against:**

- **jq-based recipes.** jq is absent here. Every docs recipe that pipes through it fails as a non-blocking error, and a guard written that way simply stops guarding.
- **Backslash paths.** File paths arrive on stdin with backslashes, so normalise them before matching ([Hooks reference](https://code.claude.com/docs/en/hooks)).
- **Shell profile output.** Any `echo` in the Git Bash profile lands before the hook's JSON and silently voids it ([Hooks guide](https://code.claude.com/docs/en/hooks-guide)).
- **Desktop PATH.** The desktop app takes PATH from user and system environment variables, not shell profiles ([Desktop](https://code.claude.com/docs/en/desktop)). Run each hook once from a desktop session to confirm `python` resolves there. If it does not, fall back to `py -3 -I`, which is about 27 ms slower.
- **Hand-written test fixtures.** Generate test stdin with `json.dumps`. Locally, a hand-quoted Windows path lost a backslash and produced invalid JSON.

## Popular hooks this user should skip

**Prompt and agent hooks.** This includes "LLM reviews every edit", "agent confirms the task is done" and `/goal`-style judges. They are the most popular hooks that clash outright with your rules: each firing is a model call on the background model, which the hooks docs do not even name ([Hooks reference](https://code.claude.com/docs/en/hooks)). If you ever want one, ask first, pin `model` to the newest Haiku, and gate it behind a command hook that has already confirmed files changed.

**Auto-format on every edit.** Prettier and ruff are not installed. The official Prettier recipe is broken for paths with spaces and for unparseable file types ([#88188](https://github.com/anthropics/claude-code/issues/88188)). Formatter rewrites also race with Claude's Edit tool.

**Per-edit `tsc --noEmit` or async `npm test` after every write.** These cost seconds per edit and launch overlapping runs. One change-gated Stop check does the same job.

**Unconditional UserPromptSubmit injectors and large SessionStart dumps.** This covers branch, date, full git status, and "persistent memory" kits. Their tokens repeat on every prompt or session, and they duplicate the rules your plugin already injects plus your AppForge memory.

**Others not worth it:**

- **Stop sounds and voice hooks in the desktop app** duplicate its native notification.
- **Transcript-parsing usage trackers** are superseded by `/usage`, `/insights` and the statusline ([Costs](https://code.claude.com/docs/en/costs)).
- **The karanb192 Node guard pack** is a good source of rule ideas ([karanb192](https://github.com/karanb192/claude-code-hooks)), but Node's roughly 300 ms start-up per spawn here argues for porting the rules into your single Python guard.
- **disler-style `uv run --script` hooks** will not run, because `uv` is not on PATH.
- **SubagentStop test runs** repeat the main Stop check. They also fire for internal agents unless the matcher is narrowed.

## Conclusion

The pattern across all four research threads is that your best hooks encode rules you already hold, rather than adding new behaviour. Hooks are latency plus determinism, not intelligence. Every recommendation here replaces a CLAUDE.md sentence Claude must remember with a script that cannot forget, and almost all of them cost nothing in context. The one place where intelligence would help, judging whether a task is truly finished, is exactly where an LLM hook would violate your token and model rules. So the change-gated deterministic Stop hook is the right compromise, and it should earn its place on AppForge before spreading.

The practical risk is not cost but silent failure. A guard that exits 1, a jq recipe, a mangled plugin path or a profile `echo` turns protection off without any visible sign. Build the guard and the results protection first, in user and project settings. Test both pass and fail paths with generated JSON from both the desktop app and the terminal. Promote the guard into the account plugin only after a week of tuning has made the rebuild cost worth paying once.
