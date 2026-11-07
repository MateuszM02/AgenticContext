# Claude Code hooks for code quality and verification (format, lint, typecheck, tests, "verify before done")

Scope: hook patterns for formatting, linting, type-checking, test running and verify-before-done; exact configs or script sketches; token/time cost; failure modes; fit with this user's setup (Windows 11, Git Bash, no jq/rg/uv/pwsh/prettier/ruff on PATH, python 3.14 msys64 + py 3.11, system Node 21 + private Node 24, AppForge TS/Node 22+, Agensi stdlib Python, benchmark with precious results/*.json, LangChain app).

Local measurements taken on this machine (2026-11-07, Git Bash): `jq` is MISSING; `node` on PATH is `/c/Program Files/node`, **v21.7.1**; `python` = msys64 3.14; `py` = Windows launcher. Startup cost of a one-line JSON-parse hook: python ~0.12 s, `python -m py_compile file.py` ~0.15 s, node ~0.30 s.

## 1. PostToolUse on Edit/Write: auto-format / lint / typecheck, keeping output small, exit 2 vs JSON

### Takeaway
PostToolUse on `Edit|Write` is the standard place for cheap per-file checks (formatter, syntax check, single-file lint); it cannot undo the edit, only feed errors back. Keep it under ~0.5 s per edit, scope by file extension (the new `if: "Edit(*.ts)"` field does this without spawning a process), print nothing on success and only a few trimmed lines on failure, and never let a formatter's own failure exit 2. Whole-project `tsc` and test suites belong in a Stop hook (once per turn), not per edit.

### Cited Findings
**Official mechanics (current docs, late 2026)**
- PostToolUse input carries `tool_input` and `tool_response`; "File-tool paths in `tool_input` are always absolute, with native separators (backslashes on Windows)". Example input has `tool_input.file_path` and `tool_response.filePath`, plus optional `duration_ms`. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Exit codes: 0 = success, stdout JSON is applied, plain stdout goes to the debug log (not Claude) for most events, "Claude never sees stderr on exit 0". Exit 2 = blocking error, stderr shown to Claude. Any other code = non-blocking error; a `<hook name> hook error` notice shows the first line of stderr. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- For PostToolUse, exit 2 is "not blocking. Stderr is shown to Claude, since the tool already ran." — [Hooks reference](https://code.claude.com/docs/en/hooks)
- PostToolUse JSON: `decision: "block"` adds `reason` next to the tool result (Claude still sees original output); `hookSpecificOutput.additionalContext` injects text as a system reminder; `updatedToolOutput` replaces what Claude sees. `suppressOutput` "has no effect". — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Output cap: `additionalContext`, `systemMessage` and plain stdout are each capped at 10,000 characters; above that Claude Code saves output to a file and passes the path plus a preview of up to 2,000 characters; no setting raises the cap. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- `if` field (permission-rule syntax, e.g. `"Edit(*.ts)"`, `"Bash(git *)"`) is evaluated only on PreToolUse, PostToolUse, PostToolUseFailure, PermissionRequest, PermissionDenied; one rule per `if`. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Matching hooks run in parallel; default command-hook timeout is 600 s. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- New event `PostToolBatch` fires once after all tool calls in a batch resolve (no matcher), with a `tool_calls` array; `decision: "block"` there stops the agentic loop before the next model call (ends the turn), unlike PostToolUse. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- `Edit|Write` matcher does not see files changed via `Bash`; docs suggest a Stop hook that scans the working tree once per turn, or matching `Bash|PowerShell` and using `git status --porcelain`, or a `FileChanged` hook. — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- Official auto-format example: `"command": "jq -r '.tool_input.file_path' | xargs npx prettier --write"` with matcher `Edit|Write`. — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- That official example is reported broken (issue opened Aug 20 2026, still open, independently reproduced Sep 3 2026): `xargs` splits paths with spaces; `prettier --write` on a file with no parser (`.py`, `.sh`) exits 2, which the hook contract treats as a blocking error fed to Claude; `npx` may download Prettier. Proposed fix: `jq -r '.tool_response.filePath // .tool_input.file_path' | { read -r f; npx prettier --write --ignore-unknown "$f"; } || true`. Reporter also observed a notice "PostToolUse hook modified <file> after your edit (likely a formatter)" (unconfirmed). — [anthropics/claude-code#88188](https://github.com/anthropics/claude-code/issues/88188)
- Formatter race: Edit tool failing with "File has been modified since read, either by the user or by a linter" when a formatter rewrites the file between Read and Edit; changelog v2.1.89 added a warning so the file can be re-read. — search summary of claude-code issues 51361 and 41797 (claudeissues.com mirror, could not fetch directly; treat as secondary) 
- Windows: exec-form hooks need a real executable; `.cmd`/`.bat` shims (npm's `node_modules/.bin`) cannot be spawned; run the script through `node` or use shell form. Default `shell` is `bash` (Git Bash), or `powershell` on Windows when Git Bash is missing. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Git Bash may source the shell profile even for non-interactive hooks; any `echo` in the profile reaches stdout before the hook JSON, the JSON is then ignored silently (exit 0, no error). Debug with `claude --debug` and look for `Hook output does not start with {`; fix by guarding profile echoes with `case $- in *i*)`. — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- "jq: command not found" is a documented failure; docs say install jq "or use Python/Node.js for JSON parsing". — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)

**Practitioner experience**
- Blake Crosley (Mar 10 2026): CLAUDE.md "run black" instruction worked "only about 80% of the time", so moved to a hook; keeps hooks "under 2 seconds, ideally under 500 milliseconds", reports 95 hooks each under 200 ms; "Hooks run synchronously. A hook that takes 5 seconds adds 5 seconds to every matched tool use"; keeps output small with `--quiet`, `2>/dev/null`, `pytest -x --tb=short | tail -20`, and only writing to stderr on exit 2; silent jq failures (wrong path returns null so conditionals never match). — [blakecrosley.com](https://blakecrosley.com/blog/claude-code-hooks-tutorial)
- Community guides estimate `tsc --noEmit` per edit at 2-5 s and warn "if your lint takes 8 seconds and Claude writes 20 files, that's 160 seconds of hook time per task"; suggest `tsc --incremental`, scoping to `.ts/.tsx`, trimming output to 5-20 lines with `head`/`tail`. Some recipes use non-existent env vars like `$CLAUDE_TOOL_INPUT_FILE_PATH` / `$CLAUDE_FILE_PATH` (obsolete or wrong: input arrives as JSON on stdin). — [dev.to subprime2010](https://dev.to/subprime2010/claude-code-hooks-auto-format-auto-lint-auto-test-on-every-save-4ani), [claude-buddy-checker guide](https://claude-buddy-checker.vercel.app/blog/claude-code-hooks-complete-guide), [claude-skills-guide](https://claude-skills-guide-3lc.pages.dev/claude-code-hooks-explained-complete-guide-2026/) (low-rigor aggregator sources)
- GutenbergKit PR: Prettier PostToolUse hook; if jq or node_modules is missing, Prettier "fails silently and Claude continues". — [wordpress-mobile/GutenbergKit#311](https://github.com/wordpress-mobile/GutenbergKit/pull/311)

### Inferences
- **Exit 2 vs JSON for PostToolUse:** both reach Claude. Prefer exit 0 + `hookSpecificOutput.additionalContext` for "here are lint errors, fix them" (it is guidance, not an error notice); use exit 2 + short stderr only if you want it shown as a hook error. Never exit 1 for a real failure (Claude does not see it). Never let a tool's own exit code leak out unfiltered (the Prettier-exits-2 trap).
- **Fit:** jq is missing, so every docs recipe using jq fails on this machine. Write hook bodies in Python (stdlib, ~0.12 s startup) or Node. `python` = msys 3.14 handles Windows paths fine when given via JSON (`C:\\...` escaped in JSON). Prettier/ruff are not installed: an auto-format hook for this user would only make sense per project where the formatter is a devDependency (AppForge) — calling `npx prettier` without a local install risks a network download per edit. Recommendation: skip auto-format unless AppForge already uses Prettier/ESLint; it adds latency and the formatter race with Edit.
- **Node version trap (important for AppForge):** hooks inherit PATH, where `node` is v21.7.1, but AppForge needs Node 22+. Any hook running `npm run build`/`npx tsc`/`npm test` must call the private Node 24 binary by absolute path (or prepend its dir to PATH inside the script), otherwise it may fail or pass spuriously.
- **Sketch A — stdlib Python syntax check (Agensi, benchmark, LangChain), ~0.15 s, zero tokens on success:**
  ```json
  {"hooks":{"PostToolUse":[{"matcher":"Edit|Write","hooks":[
    {"type":"command","if":"Edit(*.py)","command":"python \"$HOME/.claude/hooks/pycheck.py\""},
    {"type":"command","if":"Write(*.py)","command":"python \"$HOME/.claude/hooks/pycheck.py\""}]}]}}
  ```
  `pycheck.py`: `d=json.load(sys.stdin); p=d["tool_input"]["file_path"]; try: compile(open(p,encoding="utf-8").read(), p, "exec") except SyntaxError as e: print(json.dumps({"hookSpecificOutput":{"hookEventName":"PostToolUse","additionalContext":f"SyntaxError {p}:{e.lineno}: {e.msg}"}}))`; exit 0 always. (Using `compile()` instead of `py_compile` avoids writing `__pycache__`.) Optional: `python -m pyflakes`-style checks need a package, so not stdlib. Note the `if` field takes one rule, hence two entries; alternatively filter by extension inside the script and drop `if`.
- **Sketch B — TS typecheck:** per-edit whole-project `tsc --noEmit` on AppForge is likely 2-5+ s per edit (not measured here). Better: no per-edit typecheck; run `tsc --noEmit --incremental` (or `npm run build`, which already type-checks) once in the Stop hook (section 2). If per-edit is wanted, make it `async: true` with `asyncRewake: true` so it does not block and only wakes Claude on exit 2.
- **Output budget:** cap any feedback at ~20 lines / ~1,500 chars inside the script (well under the 10,000-char cap that triggers file spill), dedupe, and include file:line plus the first error only. Silence on success costs zero tokens.
- **PostToolBatch** is a good newer alternative to per-file PostToolUse for "check all files touched in this batch once" (fewer process launches when Claude edits several files in parallel), but `decision: block` there ends the turn, so use `additionalContext` only.

### Gaps
- No measured timing for `tsc --noEmit` on AppForge itself; should be measured locally before choosing per-edit vs per-turn.
- Could not directly fetch claude-code issues 51361/41797 (mirror site unreachable); the "modified since read" race and v2.1.89 warning come from search summaries only.
- Whether the "PostToolUse hook modified <file> after your edit" notice is real/current is unconfirmed (reporter's own caveat).

## 2. Stop / SubagentStop hooks that block finishing until build/tests pass

### Takeaway
A command Stop hook that (a) exits 0 immediately if `stop_hook_active` is true, (b) exits 0 if no source files changed (git diff/status), (c) runs the fast build + relevant tests with output trimmed, and (d) blocks with a short `reason` on failure is the proven "verify before done" pattern. There is now a built-in 8-consecutive-block cap, but `stop_hook_active` has had bugs, so add a small sentinel/cooldown file as a belt-and-braces guard.

### Cited Findings
- Stop input includes `stop_hook_active`, `last_assistant_message`, `background_tasks`, `session_crons`. "`stop_hook_active` is `true` when Claude Code is already continuing as a result of a stop hook. Check this value or process the transcript to avoid blocking on a condition that will never resolve." — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Built-in cap: "after stop hooks have continued the turn eight times in a row, Claude Code overrides the next block and ends the turn. The count ... resets each time Claude calls a tool." Raise with `CLAUDE_CODE_STOP_HOOK_BLOCK_CAP`. — [Hooks reference](https://code.claude.com/docs/en/hooks); troubleshooting "Stop hook hits the block cap" in [Hooks guide](https://code.claude.com/docs/en/hooks-guide). (A dev.to post attributes the cap to v2.1.143+ — [ianymu dev.to](https://dev.to/ianymu/stop-claude-code-from-lying-about-completion-a-50-line-bash-hook-1g2b); version not confirmed in docs.)
- Stop decision control: `{"decision":"block","reason":"..."}` (reason required) or exit 2 with stderr; or `hookSpecificOutput.additionalContext` for non-error guidance ("Please run the test suite before finishing"), which goes through the same loop protections but is labeled `Stop hook feedback` with no error notice. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Conflicting practitioner report: Amit Kothari (May 20 2026) says putting `hookSpecificOutput.additionalContext` in a Stop hook was "silently discarded" and putting everything in `reason` fixed it. Current docs explicitly support `additionalContext` on Stop, so this was probably an older version — [amitkoth.com](https://amitkoth.com/claude-code-stop-hooks) vs [Hooks reference](https://code.claude.com/docs/en/hooks).
- SubagentStop input: `stop_hook_active`, `agent_id`, `agent_type`, `agent_transcript_path`, `last_assistant_message`; matcher is agent type. It also fires for internal agents (prompt suggestions, `/btw` side questions) with `agent_type` = session agent name or empty string; an omitted/`*` matcher runs for those too. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Stop does not run on user interrupt; API errors fire `StopFailure` instead. `/goal` is a built-in session-scoped prompt-based Stop hook. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- `TaskCompleted` hook: exit 2 prevents a task being marked completed and feeds stderr back; docs example runs `npm test` and exits 2 on failure. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Docs' async example: PostToolUse `async: true` hook runs `npm test` in background after every `.ts/.js` write and reports via `additionalContext` on the next turn; async hooks cannot block; `asyncRewake: true` wakes Claude on exit 2 even when idle; each execution is a separate background process; in `-p` mode async hooks are killed at teardown. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Amit Kothari's test gate: `if npm test --silent >/dev/null 2>&1; then exit 0; fi; echo '{"decision": "block", "reason": "The test suite is failing. Fix it before finishing."}'; exit 2`. Lessons: a failure path ending in `exit 1` does nothing; an orphaned `sleep` subshell held the stdout pipe open so every run waited the full 45 s timeout; over-blocking on irrelevant turns "trains people to ignore it"; set a short explicit `timeout` (600 s default is too generous). — [amitkoth.com](https://amitkoth.com/claude-code-stop-hooks)
- ianymu `verify-before-stop.sh`: allows stop when `git diff --name-only` and untracked files (excluding `.claude/state/`) are empty; otherwise requires recent `VERIFIED` entries in a log; exits 0 when `stop_hook_active`. Weakness (my analysis of the article): it is self-attested — the model can write the log line without running anything; committed work produces no diff so passes. — [dev.to](https://dev.to/ianymu/stop-claude-code-from-lying-about-completion-a-50-line-bash-hook-1g2b), repo [ianymu/claude-verify-before-stop](https://github.com/ianymu/claude-verify-before-stop)
- Bug: Stop hook re-fired 5+ times in ~10 min within one turn when system reminders intervened, each time with `stop_hook_active: false`, defeating the guard (v2.1.121, Apr 28 2026). Closed "not planned" by stale bot May 30 2026, no maintainer reply. Workaround: 60-second sentinel file cooldown; others added bounded block counts. — [anthropics/claude-code#54360](https://github.com/anthropics/claude-code/issues/54360)
- Related loop report with prompt hook returning `ok:false` while Claude waits on a background subagent. — [anthropics/claude-code#55754](https://github.com/anthropics/claude-code/issues/55754) (search summary only)

### Inferences
- **Recommended Stop hook for this user (Python stdlib, no jq), sketch `verify_on_stop.py`:**
  1. `d=json.load(sys.stdin)`; if `d.get("stop_hook_active")`: exit 0.
  2. Sentinel: if `.claude/state/stop_block` (or `$TMP`) mtime < 60 s ago and count >= 2: exit 0 (covers #54360).
  3. Detect changes: `git status --porcelain -- src test tests *.py package.json` (relative to `CLAUDE_PROJECT_DIR`); empty -> exit 0 (zero cost on chat-only turns, the most common case).
  4. Optional cache: hash of `git diff` + untracked list; if equal to the hash recorded at last green run, exit 0 (avoids re-running after Claude only answered a question).
  5. Run checks with `subprocess.run(..., timeout=120, capture_output=True)`: AppForge = `<Node24>/node node_modules/typescript/bin/tsc --noEmit` or `npm run build` then `npm test` via the Node 24 `npm-cli.js` (do not rely on PATH `npm`, which is Node 21 / a `.cmd` shim); Agensi = `python -m compileall -q` + the skill's own test script; benchmark = `py_compile` only, never anything that writes `results/`.
  6. On failure print `{"decision":"block","reason":"<check> failed:\n<last 15 lines>"}`, record green-hash/sentinel, exit 0. On success record green-hash, exit 0.
  Config: `{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"python \"$CLAUDE_PROJECT_DIR/.claude/hooks/verify_on_stop.py\"","timeout":180}]}]}}`. Put it in each project's `.claude/settings.json` (commands differ per project), not global.
- **Cost:** zero tokens on passing turns; on failure ~200-500 tokens of trimmed output plus Claude's fix turn. Time = build+test time (seconds for AppForge per user profile) only on turns that changed files.
- **This directly enforces the user's standing rule** "done only after a runnable check passes" better than CLAUDE.md text (Crosley's 80% anecdote).
- **SubagentStop:** usually not worth a second test run — the main-agent Stop hook will catch it; if used, match a specific agent type to avoid firing on internal `/btw`/prompt-suggestion agents.
- **Do not** use the docs' async PostToolUse "npm test after every write" pattern here: it launches a full suite per edit (process churn, possible overlapping runs writing the same build dir).

### Gaps
- Whether #54360 is fixed in current versions is unknown (closed by bot, no maintainer statement).
- No published measurements of Stop-hook overhead in large repos beyond anecdotes.

## 3. Version-bump enforcement and other repo-rule checks (PreToolUse on `git commit`)

### Takeaway
A PreToolUse hook on `Bash` with `if: "Bash(git commit*)"` can deterministically enforce repo rules (e.g. AppForge: package.json version bumped vs HEAD and equal to plugin/.claude-plugin/plugin.json) and block with exit 2 or `permissionDecision: "deny"` plus a one-line reason. This is cheap (<0.5 s), zero tokens when passing, and much more reliable than a CLAUDE.md rule; it does not cover commits Claude makes in other ways, so a real git pre-commit hook is a complementary option.

### Cited Findings
- PreToolUse exit 2 blocks the tool call; JSON `hookSpecificOutput.permissionDecision` = `allow|deny|ask|defer` with `permissionDecisionReason`; `updatedInput` can rewrite args. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- `if` uses permission-rule syntax and checks each subcommand, including `$()` and backticks: `Bash(git *)` matches `npm test && git push`; `Bash(git push *)` patterns that specify more than the command name "run the hook anyway on `$()`, backticks, or `$VAR`". — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- Crosley's commit gate: PreToolUse `Bash`, runs `ruff check . --select E,F,W` only when the command starts with `git commit`; exit 1 "looks like it works but doesn't block anything" — seen in three teams' configs. — [blakecrosley.com](https://blakecrosley.com/blog/claude-code-hooks-tutorial)
- Community plugins: a pre-commit quality check on Bash that lints staged files, validates `-m` commit message format, detects console.log/debugger/secrets (exit 2 for critical, 0 to warn) — [ecc-universal hooks README](https://cdn.jsdelivr.net/npm/ecc-universal@1.10.0/hooks/README.md); hook-guard's test gate blocks `git commit` if tests fail and sets `CLAUDECODE` so the git pre-commit script skips checks already run — [skillselion hook-guard](https://skillselion.com/skills/musingfox/cc-plugins/hook-guard); a guard that rejects `--no-verify` — [hackernoon block-no-verify-hook](https://hackernoon.com/skills/wshobson-block-no-verify-hook). (Third-party, low-rigor listings.)
- `updatedInput` reportedly ignored for the Edit tool (works for Read and Bash) — search summary of issue 47853 (secondary).

### Inferences
- **AppForge version rule sketch** (`check_version.py`, stdlib): on PreToolUse with `"matcher":"Bash","if":"Bash(git commit*)"`: run `git diff --cached --name-only`; if any staged path is app code (not docs/tests-only), require `git diff --cached -- package.json` to change `"version"`; read staged `package.json` (`git show :package.json`) and `git show :plugin/.claude-plugin/plugin.json`, compare `version`; on mismatch print to stderr `"Commit blocked: package.json 1.4.2 != plugin.json 1.4.1; bump both"` and exit 2. Runtime ~0.2-0.3 s (3 git calls + python). Zero tokens when OK.
- Also enforceable cheaply: "one logical change per commit" cannot be checked deterministically (judgment) — leave to the model or a prompt hook; "no `--no-verify`"; "tests must have passed since last edit" via the green-hash file from the Stop hook (block commit if current diff hash != last green hash) — this reuses section 2's state and avoids running tests twice.
- **Benchmark protection** (quality-adjacent, high value): PreToolUse `Edit|Write` blocks if `file_path` matches `results/*.json` and the file already exists; note Bash (`>`, `mv`, `cp`) can bypass, so also a `Bash` hook grepping the command for `results/` with a redirect, or rely on git (commit results + read-only attribute). Docs' protect-files example normalizes Windows backslashes: `FILE_PATH="${FILE_PATH//\\//}"` — [Hooks guide](https://code.claude.com/docs/en/hooks-guide).
- A real `.git/hooks/pre-commit` would also cover commits made by the user or by Claude via unusual command shapes (`git -C dir commit`); the Claude hook gives faster, in-context feedback. Both can share one Python script.

### Gaps
- No primary source found for a version-bump-specific Claude Code hook; the sketch above is a design, not a proven community pattern.
- How `if: "Bash(git commit*)"` treats `git -C path commit` was not documented in what I read; filter in the script too.

## 4. Prompt- and agent-based hooks for verification: cost vs value

### Takeaway
Prompt hooks (one LLM call, 30 s default) and agent hooks (multi-turn subagent with tools, up to 50 turns, 60 s default, still "experimental") can judge things scripts cannot ("are all requested tasks done?"), but they cost tokens and latency on every firing, can loop, and are less reliable than a deterministic test/build exit code. For this user (token efficiency, explicit "ask before LLM-based tests, newest Haiku only"), deterministic command hooks should be the default; a Stop prompt hook is at most an opt-in, Haiku-pinned, change-gated extra.

### Cited Findings
- Prompt hooks send hook input + prompt to "the model Claude Code uses for background functionality" by default; `model` field overrides; response schema `{"ok": bool, "reason": str, "impossible": bool}`; on Stop/SubagentStop `ok:false` feeds reason back as next instruction unless `impossible: true`; `continueOnBlock` controls PreToolUse/PostToolUse behavior. Default timeout 30 s. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Agent hooks: spawn a subagent with Read/Grep/Glob etc., "After up to 50 turns" return `{ok}`; default timeout 60 s; experimental — "For production workflows, prefer command hooks." Docs example Stop agent hook: "Verify that all unit tests pass. Run the test suite and check the results. $ARGUMENTS", `timeout: 120`. — [Hooks reference](https://code.claude.com/docs/en/hooks), [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- More than 12 prompt/agent hooks run 12 at a time. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Kothari: string-match plan check was easy to fake, so he added a `claude -p` auditor with all tools disallowed and `--append-system-prompt 'You are a Plan Completion Auditor only. Be terse.'`; latency 10-30 s, 8-15 s after tuning; logs showed about a third of approved sessions had a real drift finding the string-match missed; auditor misses some edits so only confirmed findings block. — [amitkoth.com](https://amitkoth.com/claude-code-stop-hooks)
- TDD Guard (Jul 2025, older): PreToolUse on Write/Edit/MultiEdit/TodoWrite invokes a separate model session per edit; author found sending full context "prohibitively expensive" (no numbers); parser broke on verbose model replies; inconsistent judgments; agent tried to bypass blocks via terminal; lint-triggered refactors often ignored post-action. — [nizar.se via reader](https://hn.jakechampion.name/reader/https://nizar.se/tdd-guard-for-claude-code), [pypi tdd-guard](https://pypi.org/project/tdd-guard/)
- #55754: loop with a prompt hook returning `ok:false` while Claude waits on a background subagent. — [anthropics/claude-code#55754](https://github.com/anthropics/claude-code/issues/55754) (search summary)

### Inferences
- **When a script is better:** anything with an objective pass/fail (build, tests, typecheck, version equality, file protection). An LLM hook on these adds cost and can hallucinate "tests pass" (the agent hook example literally asks a model to run tests a script could run deterministically).
- **When an LLM hook adds value:** "did Claude actually do everything the user asked / did it claim verification it didn't run" — compare `last_assistant_message` against the request. If wanted: `{"type":"prompt","model":"<newest Haiku id>","prompt":"...$ARGUMENTS... Reply {\"ok\":true} unless the final message claims success without having run a check, or skips a requested item.","timeout":30}` on Stop, placed after the command hook. Per the user's rules this counts as an LLM-based check: ask first, use newest Haiku only, report tokens. Expected cost per firing: the Stop input JSON (includes `last_assistant_message`, not the full transcript) plus prompt, roughly a few hundred to a few thousand input tokens per turn (estimate, not measured) — fires on every turn including chat-only turns since prompt hooks cannot pre-filter by git diff. Agent hooks cost far more (multi-turn, tool output in their own context).
- A cheaper hybrid: command Stop hook decides whether anything changed, and only then calls `claude -p --model <haiku>` itself (Kothari-style), so chat-only turns cost zero.

### Gaps
- No official per-firing token figures for prompt/agent hooks; no source gives which model "background functionality" currently maps to (likely a Haiku-class model, unverified).
- No rigorous evaluation of LLM-judge hooks' false positive/negative rates beyond Kothari's anecdote.

## 5. Community examples and lessons (what went wrong)

### Takeaway
The recurring failures are mundane: wrong exit code (exit 1 never blocks), jq missing or wrong JSON path failing silently, profile echo corrupting JSON, path-with-spaces bugs, formatters exiting 2 on unknown files, slow per-edit hooks, Stop-hook loops, and LLM-judge hooks being costly and inconsistent. Several old recipes (env vars like `$CLAUDE_FILE_PATH`, `MultiEdit` matchers, UV single-file scripts) are outdated or don't fit this machine.

### Cited Findings
- disler/claude-code-hooks-mastery: reference collection of hooks as standalone Python scripts in `.claude/hooks/` using the UV single-file script architecture; covers all events, exit-code and JSON flow control, builder/validator agent pattern with code-quality hooks; ~1.2k stars per an awesome-list entry. — [README (jsdelivr)](https://cdn.jsdelivr.net/gh/disler/claude-code-hooks-mastery@main/README.md), [ecosyste.ms](https://awesome.ecosyste.ms/projects/github.com%2Fdisler%2Fclaude-code-hooks-mastery)
- Exit 1 misuse found in "three teams' configurations"; jq null paths silently disable conditionals. — [blakecrosley.com](https://blakecrosley.com/blog/claude-code-hooks-tutorial)
- Official auto-format example broken for spaces / unknown file types (open issue, Aug-Oct 2026). — [#88188](https://github.com/anthropics/claude-code/issues/88188)
- Stop hook `stop_hook_active` not set across system-reminder re-fires; token burn. — [#54360](https://github.com/anthropics/claude-code/issues/54360)
- Kothari: orphaned subprocess held stdout -> every run hit the 45 s timeout; project CLAUDE.md made the `claude -p` auditor chatty until flags restricted it; over-blocking gates get ignored. — [amitkoth.com](https://amitkoth.com/claude-code-stop-hooks)
- Shell profile echo breaks JSON in Git Bash. — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- Security/trust: interactive sessions hold back hooks until the workspace-trust dialog is accepted; `-p`/SDK sessions treat the folder as trusted so repo-committed hooks run immediately. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Hook output costs tokens; config does not; trim to 5-20 lines. — [claude-skills-guide](https://claude-skills-guide-3lc.pages.dev/claude-code-hooks-explained-complete-guide-2026/) (aggregator)

### Inferences
- **Obsolete / mark as outdated:** recipes reading `$CLAUDE_FILE_PATH` / `$CLAUDE_TOOL_INPUT_FILE_PATH` env vars (input is JSON on stdin); "Stop hooks can't take additionalContext" (now supported); "no protection against Stop loops" (8-block cap now exists); matchers listing `MultiEdit` (harmless but likely legacy; not in the current docs I read); disler-style `uv run --script` hooks won't run here (uv not on PATH) unless rewritten for plain `python`.
- **Fit summary for this user (ranked):**
  1. Stop hook `verify_on_stop.py` per project (build + relevant tests, change-gated, Node 24 absolute path for AppForge) — highest value, enforces the "done = check passed" rule, zero tokens when green.
  2. PreToolUse `git commit` gate for AppForge version/plugin.json sync + "tests green since last change" — cheap, deterministic.
  3. PreToolUse protect `results/*.json` in the benchmark repo — cheap insurance for precious data.
  4. PostToolUse stdlib `compile()` syntax check for `.py` — ~0.15 s, near-zero tokens; modest value (Claude would catch it in tests anyway) but cheap.
  5. Skip: per-edit auto-format (no prettier/ruff installed, formatter race), per-edit full `tsc`/tests, agent hooks; optional opt-in Haiku prompt Stop hook only with user approval.
- **Install suggestions if wanted:** `jq` (winget `jqlang.jq`) makes docs recipes copy-pasteable, but Python stdlib avoids the dependency entirely; Prettier/ruff only as project devDependencies.
- Test each hook manually by piping a sample JSON (`python hook.py < sample.json; echo $?`) on both pass and fail paths, as the docs and Kothari recommend.

### Gaps
- Could not fetch an awesome-claude-code list directly in the budget; community coverage here relies on a handful of posts plus disler's README.
- No Windows-specific practitioner write-up on quality hooks was found; Windows notes come from the official docs and local measurements.
