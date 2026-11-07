# Claude Code hooks for context/token efficiency and everyday workflow

Researched 2026-11-07. Primary sources: official docs at code.claude.com (hooks reference, hooks guide, costs, statusline, desktop). Community sources are marked **[community]**. Local check: `~/.claude/settings.json` on this machine has no `hooks`, `statusLine` or `preferredNotifChannel` keys today (the only active hook is the plugin's SessionStart rules injection). `jq` is not on PATH here, but most community and official examples use it, so the sketches below use `py` (Windows launcher, 3.11) or plain Git Bash instead.

Baseline facts that apply to every section:
- 33 hook events now exist, including PreCompact, PostCompact, PostToolBatch, FileChanged, CwdChanged, StopFailure and SessionEnd — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Hook types are `command`, `http`, `mcp_tool`, `prompt` (a single model call) and `agent` (experimental; spawns a subagent with Read/Grep/Glob) — [Hooks reference](https://code.claude.com/docs/en/hooks)
- `additionalContext`, `systemMessage`, `initialUserMessage` and plain stdout are each capped at 10,000 characters. Anything longer goes to a session file, and Claude gets the path plus a 2,000-character preview. PreCompact stdout is exempt from the redirect but is cut at 10,000 characters per hook — [Hooks reference](https://code.claude.com/docs/en/hooks)
- The docs advise writing injected context as factual statements, because imperative "system"-style wording can trigger prompt-injection defenses — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Windows: the hook `shell` defaults to `"bash"` (Git Bash), or `"powershell"` when Git Bash is missing. Exec form (`args`) needs a real `.exe`; `.cmd`/`.bat` shims fail. The PowerShell example is `"command": "powershell.exe", "args": ["-NoProfile","-ExecutionPolicy","Bypass","-File","${CLAUDE_PROJECT_DIR}/.claude/hooks/x.ps1"]` — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Default timeouts: 600 s for command/http/mcp_tool, 30 s for prompt, 60 s for agent. Command/http/mcp_tool timeouts drop to 30 s on UserPromptSubmit and 10 s on MessageDisplay. `"async": true` runs a command hook without blocking. `"asyncRewake": true` runs it in the background and wakes Claude on exit 2 — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Desktop app: "Hooks and skills defined in settings apply to both" (CLI and Desktop) — [Desktop docs](https://code.claude.com/docs/en/desktop)

## Q1. Can PostToolUse hooks shorten or replace large tool outputs, and what do people do for verbose test/build output?

### Takeaway
Yes. PostToolUse now supports `hookSpecificOutput.updatedToolOutput`, which replaces what Claude sees for any tool (the value must match the tool's output schema), so it can truncate Bash output after the fact. The officially documented and more robust way to handle test/build noise is still a PreToolUse hook that rewrites the command (`updatedInput`), for example piping it through `grep`/`tail`. The most popular community tool, rtk, works that way.

### Cited Findings
- "`PostToolUse`: `updatedToolOutput` replaces the tool's result." It works for all tools, not only MCP. The Bash example shape is `{"hookSpecificOutput":{"hookEventName":"PostToolUse","updatedToolOutput":{"stdout":"[redacted]","stderr":"","interrupted":false,"isImage":false}}}` — [Hooks reference](https://code.claude.com/docs/en/hooks)
- For built-in tools, a value that doesn't match the output schema is silently ignored and Claude gets the original output. Telemetry still records the original output. `updatedMCPToolOutput` is MCP-only and the docs say to prefer `updatedToolOutput`. Stripping error details can make Claude "proceed on a false assumption" — [Hooks reference](https://code.claude.com/docs/en/hooks)
- PostToolUse input includes `tool_name`, `tool_input`, `tool_response`, `tool_use_id` and an optional `duration_ms`. `decision:"block"` only adds `reason` beside the result, and Claude still sees the original output — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Official cost guidance: "a hook can grep for `ERROR` and return only matching lines, reducing context from tens of thousands of tokens to hundreds." The documented example is a **PreToolUse** hook on `Bash`. It matches `^(npm test|pytest|go test)…$` and rewrites the command to `"$cmd 2>&1 | grep -A 5 -E '(FAIL|ERROR|error:)' | head -100"` via `updatedInput`. To verify, check `/hooks` or look for `modified tool input keys` in `claude --debug-file` — [Costs docs](https://code.claude.com/docs/en/costs)
- The same page recommends delegating tests, doc fetches and log processing to subagents, "so the verbose output stays in the subagent's context while only a summary returns" — [Costs docs](https://code.claude.com/docs/en/costs)
- **[community]** rtk (rtk-ai/rtk, about 85.8k stars) "filters and compresses command outputs before they reach your LLM context". `rtk init -g` installs a PreToolUse hook that rewrites `git status` to `rtk git status` and so on. It claims 60-90% smaller Bash output with <10 ms overhead and installs on Windows with `winget install rtk-ai.rtk`. The README itself cautions that the figure "is not the same as cutting your bill". Token counts are estimated as bytes/4. Only Bash is covered (Read, Grep and Glob are not), filtering can hide information (`rtk bypass <cmd>` runs a command unfiltered), and the license is mixed (Apache-2.0 CLI, BUSL-1.1 engine) — [rtk README](https://github.com/rtk-ai/rtk)
- **[community]** One rtk fork's README estimates a 30-minute session at about 150k tokens without rtk and about 45k with it (-70%). No independent benchmark was found — [rtk fork](https://github.com/ahundt/rtk)
- **[community]** A blog shows a PostToolUse `updatedToolOutput` example that swaps test output for a condensed failure summary — [claudcod.com](https://claudcod.com/blog/claude-code-hooks-modify-output/)

### Inferences
- **Recommended for this user (worth it):** a small PreToolUse rewriter limited to *known* noisy commands, such as the project's benchmark/build runners, `pytest`, and `npm test`. It should keep the full log on disk and return only the tail plus failure lines. Pattern: rewrite `CMD` to `CMD > "$TMP/last-run.log" 2>&1; rc=$?; grep -E 'FAIL|ERROR|error' "$TMP/last-run.log" | head -60; tail -20 "$TMP/last-run.log"; echo "[full log: $TMP/last-run.log, exit $rc]"; exit $rc`. Claude can then Read the log on demand. Saving the log and preserving the exit code avoids the "hidden information" failure mode rtk warns about. Cost: 0 tokens added. Savings scale with output size and can be thousands of tokens per build run.
- `updatedToolOutput` (PostToolUse) is a good second layer: a catch-all that truncates any Bash `stdout` longer than N characters (say 8k) to head+tail plus a pointer to a saved copy. It still costs execution time, but it never adds tokens. Because a schema mismatch is ignored silently, test the script with `--debug-file`.
- rtk is worth a trial for a git-heavy workflow, but the user already delegates noisy work to subagents. Its value is mainly in the main thread's `git log/diff/status` calls. Check that it handles Git Bash paths before adopting it (unverified).
- Long benchmarks are better run as background tasks or in subagents than filtered by hooks. Hooks make the most difference for short, frequent commands.

### Gaps
- No independent, measured before/after token studies of rtk or of `updatedToolOutput` filters were found. All percentages are self-reported.
- The docs don't say whether `updatedToolOutput` works for Read output (e.g. truncating huge file reads). It probably does if the schema matches, but this is unverified.

## Q2. PreCompact / SessionStart(compact) patterns: what to preserve, measured benefits

### Takeaway
PreCompact stdout becomes extra **instructions for the compaction summarizer** (up to 10k chars). A SessionStart hook with `matcher: "compact"` re-injects a short state file after compaction, and PostCompact receives the generated `compact_summary` for logging. The community consensus is to keep re-injected state tiny (about 15 lines: current phase, plan-file path, open decisions, next step). No rigorous measurements of the benefit exist, and one GitHub issue reports that re-injection is "hit or miss".

### Cited Findings
- PreCompact input: `trigger` (`manual`/`auto`) and `custom_instructions` (the `/compact` argument, otherwise null). "When a PreCompact hook exits 0 and doesn't block, Claude Code uses its stdout as instructions for the compaction summary." Output is capped at 10,000 characters per hook. Exit 2 blocks compaction — [Hooks reference](https://code.claude.com/docs/en/hooks)
- PostCompact input includes `compact_summary`, the generated summary. It has no decision control and is meant "to log the generated summary or update external state" — [Hooks reference](https://code.claude.com/docs/en/hooks)
- The official guide example is SessionStart `matcher: "compact"` with `echo 'Reminder: use Bun, not npm. … Current sprint: auth refactor.'`. It notes the echo can be replaced by dynamic output like `git log --oneline -5`, and recommends CLAUDE.md "for injecting context on every session start" — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- SessionStart matchers are `startup`, `resume`, `clear`, `compact` and `fork`. Output fields include `additionalContext`, `initialUserMessage`, `watchPaths`, `sessionTitle` and `reloadSkills` — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Official non-hook alternative: a `# Compact instructions` section in CLAUDE.md, or `/compact Focus on …`. `/compact` is itself a large request, while `/clear` costs nothing — [Costs docs](https://code.claude.com/docs/en/costs)
- **[community]** "a 15-line reinject file costs almost nothing per compaction; a 400-line one costs you the headroom compaction just bought" — [Rulestack, dev.to](https://dev.to/rulestack/what-survives-compaction-in-claude-code-and-how-to-keep-your-rules-alive-564p)
- **[community]** Common two-stage pattern: PreCompact snapshots state, SessionStart(compact) re-injects it — [compaction-keeper](https://github.com/VoxCore84/claude-code-compaction-keeper/releases/tag/v1.0.0); no-amnesia also injects `CURRENT.md` on startup/resume/compact — [no-amnesia](https://gh.r-mj.com/waitdeadai/no-amnesia)
- **[community]** Feature request: even with a SessionStart(compact) hook saying "read SESSION.md", it is "hit or miss" whether Claude re-reads the right files. Also, PreCompact stderr is visible to the user, but Claude can't act on it — [anthropics/claude-code#43733](https://github.com/anthropics/claude-code/issues/43733)

### Inferences
- **For this user:** the plugin's SessionStart hook already matches `compact` and re-injects the ~3.3k-char rules file (about 800-900 tokens at ~4 chars/token). That covers rules. The missing piece is *task state*. Two cheap additions:
  1. **PreCompact (command, 0 tokens of its own):** print 3-6 lines of summarizer guidance, e.g. "Preserve: the active plan file path and which phase/step is in progress; exact benchmark numbers and commands; decisions made and their reasons; files changed but not yet committed; whether the AppForge memory store has uncommitted writes." This shapes the summary without adding a second copy of anything.
  2. **SessionStart(compact):** inject the *path* of the active plan file and its current-step line, not the whole plan (about 50-150 tokens). Example: `py -c` reads `.claude/current-plan` (a one-line pointer the user or Claude maintains) and prints `Active plan: <path>; current step: <line>`. Inject the file content directly rather than "go read X", since the issue above reports that read-instructions are unreliable.
- A PostCompact logger that appends `compact_summary` to `~/.claude/compact-log/` costs 0 tokens. It is useful for auditing what compaction dropped, but optional.
- Don't re-inject large files (whole plans, memory dumps). That defeats the purpose of compaction.

### Gaps
- No measured studies (tokens saved, task-success rate) of PreCompact/SessionStart(compact) hooks were found. All benefit claims are anecdotal.

## Q3. Session-start context (git status/branch, recent changes) at low token cost

### Takeaway
A SessionStart(`startup|resume`) hook printing branch, ahead/behind status, dirty-file count and the last 3-5 commit subjects costs roughly 50-150 tokens and saves the 1-3 tool calls Claude would otherwise spend (each with its own output). Worth it only if kept that small. Never inject a full `git status` or `git diff`.

### Cited Findings
- SessionStart `additionalContext` is inserted "at the start of the conversation, before the first prompt". Plain stdout also becomes context. Hard cap 10,000 characters — [Hooks reference](https://code.claude.com/docs/en/hooks)
- SessionStart can write `export` lines to `$CLAUDE_ENV_FILE` so later Bash commands get those env vars (e.g. APPFORGE paths). PowerShell commands only receive plain assignments (v2.1.296+) — [Hooks reference](https://code.claude.com/docs/en/hooks)
- The official guide suggests `git log --oneline -5` as dynamic output for such hooks — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- The desktop app sets `PATH` from user/system env vars, not PowerShell profiles ("Desktop doesn't read PowerShell profiles") — [Desktop docs](https://code.claude.com/docs/en/desktop)

### Inferences
- Sketch (Git Bash, no jq), user-level settings or added to the plugin:
  ```json
  {"hooks":{"SessionStart":[{"matcher":"startup|resume","hooks":[{"type":"command","command":"git rev-parse --is-inside-work-tree >/dev/null 2>&1 || exit 0; echo \"Git: $(git branch --show-current) | $(git status --porcelain | wc -l) changed files | $(git status -sb | head -1 | grep -o '\\[.*\\]')\"; git log --oneline -3 --no-decorate","timeout":5}]}]}}
  ```
  Output is about 4 lines, roughly 60-100 tokens. Add `git -C "$APPFORGE_MEMORY_DIR" status --porcelain | wc -l` to surface "N uncommitted memory-store changes" at startup (about 15 tokens). That doubles as the commit reminder in Q4.
- The plugin's SessionStart output is already about 3.3k chars, so keep this hook separate and tiny. Don't add `compact` to its matcher, because git state after compaction is rarely needed and Claude can run `git status` itself.
- Startup context adds to *every* request in the session (cached reads), so 100 tokens × many turns is still cheap thanks to caching. But 2k tokens of `git status` noise in large repos would not be.

### Gaps
- No measurements of tool calls saved by git-context SessionStart hooks were found.

## Q4. End-of-session / post-action automation: auto-commit the memory store repo; plugin-rebuild reminders

### Takeaway
Use a **Stop** hook (async, runs each turn, zero tokens) or a **SessionEnd** hook (raise its 1.5 s timeout) that commits *only* the memory-store paths, after conflict and secret checks, without pushing. For the plugin, use a one-line reminder that fires once per turn (Stop hook comparing hashes, or PostToolUse on Edit|Write filtered by path), not on every edit.

### Cited Findings
- SessionEnd has matchers `clear`, `resume`, `logout`, `prompt_input_exit` and `other`, and no decision control (JSON output discarded). "SessionEnd hooks have a default timeout of 1.5 seconds." A per-hook `timeout` raises the shared budget (up to 60 s), or set `CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS`. Before v2.1.268 the env var did not extend hooks without their own timeout — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Stop hooks receive `stop_hook_active`, `last_assistant_message`, `background_tasks` and `session_crons`. Stop has no matcher. `decision:"block"` or `additionalContext` keeps Claude working, with loop protection from `stop_hook_active` and an 8-consecutive-continuation cap. Stop doesn't fire when an API error ends the turn (StopFailure fires instead) — [Hooks reference](https://code.claude.com/docs/en/hooks), [Desktop docs](https://code.claude.com/docs/en/desktop)
- The docs suggest a Stop hook "that scans the working tree once per turn" when Claude can change files via shell commands — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- SessionStart can return `watchPaths`, and a `FileChanged` event exists, so watching for file changes is officially supported — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **[community]** Auto-commit examples: one injects a reminder asking Claude to commit, another runs `git add -A` at session end unless `SKIP_AUTO_COMMIT=true`. A noted drawback: committing on every change made the "git history useless" — [commitmaxxing-hook](https://github.com/longevityboris/commitmaxxing-hook), [heyclau.de git-auto-commit-on-stop](https://heyclau.de/entry/hooks/git-auto-commit-on-stop), [GitButler blog](https://blog.gitbutler.com/automate-your-ai-workflows-with-claude-code-hooks)

### Inferences
- **Memory-store auto-commit (worth it; 0 tokens).** Run it as a Stop hook with `"async": true` so it never delays the turn, plus a SessionEnd hook with `"timeout": 15` as a backstop. Script sketch (`~/.claude/hooks/commit-memory.sh`):
  ```bash
  #!/bin/bash
  R="$APPFORGE_MEMORY_DIR"; [ -d "$R" ] || exit 0
  G="git -C $(dirname "$R")"            # repo root = claude-global; adjust if store is its own repo
  # only the store path, nothing else in the repo
  [ -z "$($G status --porcelain -- "$R")" ] && exit 0
  # refuse if mid-merge/rebase or conflicts exist
  $G diff --name-only --diff-filter=U | grep -q . && exit 0
  [ -e "$($G rev-parse --git-dir)/MERGE_HEAD" ] && exit 0
  # crude secret guard on the staged diff
  $G add -- "$R"
  if $G diff --cached -- "$R" | grep -Eiq '(api[_-]?key|secret|token|password)\s*[:=]|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,}'; then
    $G reset -q -- "$R"; echo "memory-store commit skipped: possible secret" >&2; exit 0
  fi
  $G commit -q -m "memory: auto-commit $(date +%F_%H%M)" -- "$R"
  ```
  Explicit-path staging (`add -- "$R"`, `commit -- "$R"`) avoids sweeping in other work. Don't auto-push: pushing can block on credentials or conflicts and exceed the timeout. Push manually or in a separate step. With `async`, stderr is not shown to Claude, so failures stay silent. Log them to a file if needed.
- Alternative that matches "commit right after memory_write": a PostToolUse hook with matcher `mcp__.*memory_write` (exact MCP tool name to be checked in `/hooks`) running the same script async. This gives the most precise trigger and the most commits. A Stop hook batches them per turn, which gives a cleaner history.
- **Plugin rebuild reminder (worth it; ~20-30 tokens when it fires).** A Stop hook that hashes the plugin source and store dirs (e.g. `git -C … diff --stat HEAD -- plugin/ memory-engine/store | tail -1`, or a hash compared against a stamp file written by `build-plugin.py`). When they differ, it emits `{"systemMessage":"Plugin/store changed since last build: run py local/build-plugin.py --open and re-upload."}`. `systemMessage` is shown to the *user*, not added to Claude's context, so it costs 0 tokens. Use `additionalContext` only if Claude should act on it, and check `stop_hook_active` to avoid loops. Per-turn checking avoids a reminder on every Edit.

### Gaps
- No official guidance on safely auto-committing from hooks. The secret regex above is a heuristic, not a scanner (gitleaks would be stronger but isn't installed).
- It is unconfirmed whether SessionEnd fires reliably when a desktop-app session is closed or archived, versus `/exit` in the CLI.

## Q5. Notifications when Claude needs input or finishes (Windows; desktop app)

### Takeaway
The desktop app already sends an OS notification when a Code session finishes and you aren't viewing it, so a Stop-toast hook is redundant there. A `Notification` hook with `permission_prompt|idle_prompt` matchers is useful mainly for **terminal `claude`** on Windows Terminal, which gets no native desktop notification. Use BurntToast with `"shell":"powershell"` for corner toasts. Notification hooks cost 0 tokens.

### Cited Findings
- "The desktop app sends an OS notification when a Code session finishes a task and you aren't currently viewing that session." — [Desktop docs](https://code.claude.com/docs/en/desktop)
- In Claude Desktop and VS Code, `permission_prompt` fires about 6 seconds after the request, without waiting for typing to stop. `CLAUDE_CODE_DISABLE_PERMISSION_PROMPT_NOTIFY_HOOKS=1` turns that off — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Notification input is `message`, `title` and `notification_type`. Matchers include `permission_prompt`, `idle_prompt`, `elicitation_dialog`, `agent_needs_input`, `agent_completed` and others. Notification hooks can't block or modify notifications — [Hooks reference](https://code.claude.com/docs/en/hooks)
- The official Windows example uses a PowerShell MessageBox: `"command": "powershell.exe -Command \"[System.Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms'); [System.Windows.Forms.MessageBox]::Show('Claude Code needs your attention', 'Claude Code')\""`. The docs warn the dialog "can open behind your terminal window" — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **[community]** BurntToast variant: `Install-Module -Name BurntToast` once, then `"shell": "powershell"`, `"command": "New-BurntToastNotification -Text 'Claude Code', 'Claude Code needs your attention'"`. Add `-Silent` to mute. `idle_prompt` fires about 60 s after Claude finishes if you haven't typed. Use idle_prompt *or* Stop, not both (double pings). Windows Terminal "gets no desktop notification from Claude Code by default". `preferredNotifChannel: "terminal_bell"` gives a bell in any terminal — [ContextBolt guide](https://contextbolt.com/blog/claude-code-notifications/) (vendor blog)
- **[community]** Install NuGet provider before BurntToast, or the install can stall. A delayed-notification mode waits about 30 s — [dev.classmethod.jp](https://dev.classmethod.jp/articles/notification-claudecode-in-windows/); ready-made PowerShell script reading the hook JSON: [kmio11/cc-notification](https://github.com/kmio11/cc-notification)

### Inferences
- **For this user:** in the desktop app, rely on the native finish notification and don't add a Stop toast. For the terminal `claude`, add one user-level Notification hook:
  ```json
  {"hooks":{"Notification":[{"matcher":"permission_prompt|idle_prompt","hooks":[{"type":"command","shell":"powershell","command":"New-BurntToastNotification -Text 'Claude Code', 'Needs your input'","async":true}]}]}}
  ```
  The settings file is shared, so this also fires in the desktop app on permission prompts (after 6 s). That may duplicate desktop UI cues. If that becomes annoying, set `CLAUDE_CODE_DISABLE_PERMISSION_PROMPT_NOTIFY_HOOKS=1` in the desktop environment only.
- For long local benchmarks run outside Claude, the finish notification covers the "Claude finished" case. No hook is needed.
- Cost: 0 tokens. Latency: a PowerShell cold start is about 0.5-1 s, so use `async: true`.

### Gaps
- The desktop docs don't say whether the app natively notifies on *permission requests* (only on task finish), or whether notification settings can be toggled.

## Q6. Logging / usage tracking hooks and the statusline

### Takeaway
Logging hooks (append the Bash command or tool name to a file) and the statusline both cost **0 API tokens**. The statusline is the higher-value item for a token-conscious user, since it shows `context_window.used_percentage`, the 5h/7d rate-limit percentages and prompt-cache warmth live. Much of what people built usage hooks for is now built in (`/usage` attribution + recommendations, `/insights`, the `prompt_cache` line).

### Cited Findings
- "The status line runs locally and does not consume API tokens." It is event-driven with a 300 ms debounce, plus an optional `refreshInterval` (min 1 s). Fields include `context_window.used_percentage`, `context_window.current_usage.*`, `exceeds_200k_tokens`, `rate_limits.five_hour.used_percentage` / `seven_day.used_percentage` / `resets_at` (Pro/Max/Ultra), and `prompt_cache`. `used_percentage` counts input tokens only — [Statusline docs](https://code.claude.com/docs/en/statusline)
- The statusline docs include Windows PowerShell and Git Bash configuration examples — [Statusline docs](https://code.claude.com/docs/en/statusline)
- `/usage` on subscription plans shows attribution (skills, subagents, plugins, MCP servers) and recommendation rows such as "Trim ~/code/api/CLAUDE.md · 49k tokens per request", with an `f` shortcut to apply them (v2.1.305+). It also shows a `Prompt cache (main)` line. `/insights` writes `~/.claude/usage-data/report.html` — [Costs docs](https://code.claude.com/docs/en/costs)
- Official logging examples: PostToolUse `Bash` → `jq -r '.tool_input.command' >> ~/.claude/command-log.txt`, and ConfigChange audit log → `~/claude-config-audit.log` — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- PostToolUse provides `duration_ms`, useful for logging slow tools — [Hooks reference](https://code.claude.com/docs/en/hooks)

### Inferences
- **Statusline (worth it, CLI only):** one line with model, `used_percentage`, the 5h limit percentage and cache warm/cold status. Git Bash with `py -c` instead of jq. The user can then `/compact` or `/clear` deliberately before auto-compaction.
- **Logging hook (marginal):** a PostToolUse `Bash` async logger writing `{time, cwd, command, duration_ms, bytes of stdout}` to a JSONL file. The output-size column shows which commands flood context and should get a Q1 filter. Run it for a week, then remove it. Cost: 0 tokens, a few ms per call.
- Skip token-accounting hooks that parse transcripts on every Stop. `/usage` and the statusline already provide this.

### Gaps
- The statusline docs don't say whether the custom statusline shows in the **desktop app's** Code tab. It is presumably CLI/terminal only (unverified).

## Q7. UserPromptSubmit hooks (adding context, guarding prompts)

### Takeaway
UserPromptSubmit can inject `additionalContext`, block a prompt, or set `sessionTitle`. It can't rewrite the prompt. Every injection is added on *every* prompt and stays in history, so for a token-conscious user it is only worth it for conditional, tiny, high-value context (e.g. a guard or a keyword-triggered one-liner) or for zero-token actions like auto-titling.

### Cited Findings
- Output fields are `decision:"block"` + `reason` (shown to the user, not added to context), `hookSpecificOutput.additionalContext`, `sessionTitle` ("to name sessions automatically based on the prompt content") and `suppressOriginalPrompt`. The hook "can't replace the prompt". Plain stdout is added as context. It also fires on turns Claude Code starts by itself. Timeout drops to 30 s — [Hooks reference](https://code.claude.com/docs/en/hooks)
- `additionalContext` placed at the top level of the JSON (not inside `hookSpecificOutput`) is silently ignored. The example adds "Current branch: release-42…" to every prompt — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- Pasted `[Pasted text #N]` content arrives expanded in `prompt` — [Hooks reference](https://code.claude.com/docs/en/hooks)

### Inferences
- **Worth it:** a guard that blocks prompts containing likely secrets (API key patterns) before they reach the transcript. Note that the blocked text still lands in the on-disk transcript unless `suppressOriginalPrompt` is set, and even then only the message is affected. Cost: 0 tokens when not triggered.
- **Maybe:** keyword-triggered context. If the prompt mentions "benchmark" or "rebuild plugin", inject the exact command line (about 20 tokens), only on a match.
- **Not worth it:** unconditional per-prompt injections (date, branch, rule reminders). For example, 100 tokens × 50 prompts is 5k tokens of history, and duplicate rules are already injected at SessionStart.

### Gaps
- No measured data on token overhead or quality gains from UserPromptSubmit context injection were found.

## Q8. Popular community hook collections and hooks that are NOT worth it for a token-conscious user

### Takeaway
The most popular token-related community hook is rtk (PreToolUse output compression, self-reported 60-90%). Compaction-preservation kits (compaction-keeper, no-amnesia, cc-compact, claude-smart-compact) are many but unmeasured. Several popular patterns either add tokens on every turn or trigger extra model calls and are poor fits for this user.

### Cited Findings
- rtk: about 85.8k stars, PreToolUse rewrite, Bash only, and its 60-90% figure is bash output only, not the bill — [rtk README](https://github.com/rtk-ai/rtk)
- Compaction tooling: claude-smart-compact, cc-compact, context-handoff, compaction-keeper. Maintenance and security were not verified — [PyPI cc-compact](https://pypi.org/project/cc-compact/), [claude-smart-compact](https://pypi.org/project/claude-smart-compact/0.1.5/), [context-handoff](https://github.com/who96/claude-code-context-handoff/releases/tag/v1.0.0), [GitHub topic precompact](https://github.com/topics/precompact)
- **[community]** "11 hooks that give Claude Code persistent memory, safety guards and AFK mode" — [dev.to](https://dev.to/walter_ceder_9510a30b78a4/i-built-11-hooks-that-give-claude-code-persistent-memory-safety-guards-and-afk-mode-8mc); "compaction kept destroying my work" hooks — [dev.to](https://dev.to/mikeadolan/claude-code-compaction-kept-destroying-my-work-i-built-hooks-that-fixed-it-2dgp)
- `prompt` hooks are a single model call and `agent` hooks spawn a subagent. Up to 12 run concurrently when many match — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Stop hooks that block keep Claude working, up to 8 consecutive continuations — [Hooks reference](https://code.claude.com/docs/en/hooks)
- The docs recommend CLAUDE.md (or skills) over SessionStart hooks for static context, and say to keep CLAUDE.md under 200 lines — [Hooks guide](https://code.claude.com/docs/en/hooks-guide), [Costs docs](https://code.claude.com/docs/en/costs)

### Inferences — popular but NOT worth it for this user
- **`prompt`/`agent`-type hooks on PreToolUse/PostToolUse/Stop** (e.g. "LLM reviews every edit", "agent verifies task done"): each fires model calls on every match and multiplies usage. Use deterministic command hooks instead.
- **Stop hooks that block until tests pass:** each continuation is a full turn re-sending context (up to 8×). Run tests explicitly when needed.
- **Unconditional UserPromptSubmit context injectors** and **large SessionStart dumps** (full git status/diff, whole plan files, memory indexes): these are permanent per-session or per-prompt token overhead and duplicate the plugin's rules injection.
- **"Persistent memory" hook kits** (no-amnesia, claude-mem-style): they duplicate native auto memory plus AppForge memory and add re-injection overhead.
- **Auto-format PostToolUse (Prettier on every Edit)**: harmless for tokens if silent, but formatter rewrites can make Claude's in-context file view stale. This is an unsourced inference, so treat it as a risk to watch, not a fact.
- **TTS/voice and Stop-sound hooks in the desktop app:** they duplicate the native finish notification.
- **Per-call transcript-parsing usage trackers:** superseded by `/usage`, `/insights` and the statusline.
- **Worth it, ranked by value for this user:** (1) PreToolUse test/build output filter with full log on disk; (2) async memory-store auto-commit (Stop + SessionEnd backstop); (3) statusline with context % and 5h limit (CLI); (4) PreCompact summarizer guidance + tiny SessionStart(compact) plan pointer; (5) per-turn plugin-rebuild `systemMessage` reminder; (6) Notification BurntToast for terminal `claude` only; (7) tiny SessionStart git line (optional); (8) rtk trial.

### Gaps
- None of the community collections publish controlled token measurements. Star counts and claims are self-reported.
- No 2026 survey of hook popularity was found. The ranking above is a judgement based on the cited mechanics.
