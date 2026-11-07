# Claude Code hook mechanics and capabilities (state as of Nov 2026, Claude Code v2.1.319)

Scope note: almost everything below comes from the official docs at code.claude.com (fetched 2026-11-07) and the official CHANGELOG (newest entry 2.1.319). The local machine this research ran on also reports `claude --version` = 2.1.319, Node v21.7.1, `python` = 3.14 (msys64), `py` = 3.11, Git Bash at `/usr/bin/bash`, and **no `jq` on PATH**. That last point matters because many official examples pipe through `jq`. Source abbreviations used below:
- [Hooks reference](https://code.claude.com/docs/en/hooks)
- [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- [Settings](https://code.claude.com/docs/en/settings)
- [Cloud sessions](https://code.claude.com/docs/en/claude-code-on-the-web)
- [CHANGELOG](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md)

## 1. Which hook events exist, what does each receive on stdin, and what can each return?

### Takeaway
There are now **33 hook events**, far more than the classic nine. Hooks talk back through the exit code (0 = success, 2 = block, anything else = non-blocking error) and an optional single JSON object on stdout. The JSON has universal fields (`continue`, `stopReason`, `systemMessage`, `terminalSequence`) plus per-event `decision`/`hookSpecificOutput` fields. Only certain events can block, rewrite input or output, or inject context, so check each recommendation against the per-event tables below.

### Cited Findings

**Event list (33)**
- `SessionStart`, `Setup`, `UserPromptSubmit`, `UserPromptExpansion`, `PreToolUse`, `PermissionRequest`, `PermissionDenied`, `PostToolUse`, `PostToolUseFailure`, `PostToolBatch`, `Notification`, `MessageDisplay`, `SubagentStart`, `SubagentStop`, `TaskCreated`, `TaskCompleted`, `Stop`, `StopFailure`, `TeammateIdle`, `InstructionsLoaded`, `ConfigChange`, `CwdChanged`, `DirectoryAdded`, `FileChanged`, `WorktreeCreate`, `WorktreeRemove`, `PreCompact`, `PostCompact`, `PreModelSwitch`, `PostModelSwitch`, `Elicitation`, `ElicitationResult`, `SessionEnd` — [Hooks reference](https://code.claude.com/docs/en/hooks); [Hooks guide](https://code.claude.com/docs/en/hooks-guide)

**One-line triggers**
- `Setup` fires only with `--init-only`, or with `--init`/`--maintenance` in `-p` mode, and is meant for CI. — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- `UserPromptSubmit` also fires on turns Claude Code starts on its own: scheduled tasks, background subagent reports, and cross-session messages. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- `PermissionDenied` fires only in auto mode.
- `PostToolBatch` fires once after a parallel batch of tool calls, before the next model call.
- `MessageDisplay` fires while assistant text is displayed, and its output is display-only.
- `InstructionsLoaded` fires when a CLAUDE.md or `.claude/rules/*.md` file is loaded.
- `FileChanged` fires when a watched file changes on disk.
- `CwdChanged` fires on directory changes, for example a `cd`.
- `TaskCreated`/`TaskCompleted` fire on the TaskCreate/TaskUpdate tools, and `TeammateIdle` on agent teams.
- `Stop` does not fire on user interrupt, and API errors fire `StopFailure` instead.
- Sources for the bullets above: [Hooks guide](https://code.claude.com/docs/en/hooks-guide); [Hooks reference](https://code.claude.com/docs/en/hooks)

**Matchers**
- Matcher syntax: `"*"`, `""` or an omitted matcher matches everything. A matcher made only of letters, digits, `_`, `-`, space, `,` and `|` is an exact name or a list. Any other character turns it into an unanchored JavaScript regex. Matchers are case-sensitive. — [Hooks reference](https://code.claude.com/docs/en/hooks); [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- MCP tools are named `mcp__<server>__<tool>`, and plugin MCP tools `mcp__plugin_<plugin>_<server>__<tool>`. Use `mcp__memory__.*`, because a bare `mcp__memory` matches nothing. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- What the matcher is tested against:
  - Tool events: the tool name.
  - `SessionStart`: `startup|resume|clear|compact|fork`.
  - `SessionEnd`: `clear|resume|logout|prompt_input_exit|other`.
  - `Notification`: `permission_prompt` (about 6 s wait), `idle_prompt` (about 60 s idle), `auth_success`, `elicitation_dialog`, `agent_needs_input`, `agent_completed`, `quota_auto_resume_*`, and others.
  - `PreCompact`/`PostCompact`: `manual|auto`.
  - `SubagentStart`/`SubagentStop`: agent type.
  - `FileChanged`: literal filenames such as `.envrc|.env`.
  - `StopFailure`: `rate_limit`, `overloaded`, `billing_error`, and others.
  - Sources: [Hooks reference](https://code.claude.com/docs/en/hooks); [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- Events that ignore the matcher: `UserPromptSubmit`, `PostToolBatch`, `Stop`, `TeammateIdle`, `TaskCreated`, `TaskCompleted`, `WorktreeCreate`, `WorktreeRemove`, `MessageDisplay`, `CwdChanged`. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- The `if` field takes one permission-rule pattern, for example `"Bash(git *)"` or `"Edit(*.ts)"`, and narrows a handler beyond the matcher.
  - It is evaluated only on `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `PermissionRequest` and `PermissionDenied`. On any other event, a hook with `if` never runs.
  - There is no `&&`/`||` syntax.
  - It is best-effort: if Claude Code can't parse the Bash command, the hook runs anyway. The docs say to enforce hard allow/deny rules with permission rules, not with `if`.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- A `Bash` matcher does not catch the PowerShell tool. Match `Bash|PowerShell`. — [Hooks reference](https://code.claude.com/docs/en/hooks); [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- Since v2.1.314, Bash-matching `PreToolUse`/`PermissionRequest` hooks also run on commands started by the Monitor tool, but `allow`/`updatedInput` have no effect there. — [Hooks reference](https://code.claude.com/docs/en/hooks); [CHANGELOG](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md)

**Common stdin fields**
- Every hook receives: `session_id`, `prompt_id`, `transcript_path`, `cwd`, `scratchpad_dir`, `permission_mode` (`default|plan|acceptEdits|auto|dontAsk|bypassPermissions`), `effort` (`{level}`) and `hook_event_name`.
- `agent_id` and `agent_type` are added inside subagents or with `--agent`.
- There is no `$CLAUDE_MODEL`. Use `model` on SessionStart, or `from_model`/`to_model` on the model-switch events.
- Source: [Hooks reference](https://code.claude.com/docs/en/hooks)

**Per-event stdin fields**
- **SessionStart**:
  - `source`, plus an optional `model` (sometimes absent), `agent_type` and `session_title`.
  - On resume/fork (v2.1.251+) it also gets `seconds_since_last_response`, `context_tokens`, `prompt_cache_likely_expired` and `estimated_cache_write_usd`.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **UserPromptSubmit**: `prompt`, `session_title`. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **UserPromptExpansion**: `expansion_type` (`slash_command|mcp_prompt`), `command_name`, `command_args`, `command_source`, `prompt`. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **PreToolUse**:
  - `tool_name`, `tool_input`, `tool_use_id`, and `mcp_server` for MCP tools (v2.1.274+).
  - Bash input also carries `timeout`, `run_in_background` and `description`.
  - File paths are always absolute, and **on Windows they use backslashes**.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **PostToolUse**:
  - `tool_input`, `tool_response`, `tool_use_id`, `duration_ms`.
  - Bash `tool_response.bashEditDiff` lists the files a command changed (v2.1.269+).
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **PostToolUseFailure**: `error`, `is_interrupt`, `duration_ms`. It does not fire for validation rejections or permission denials. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **PostToolBatch**: a `tool_calls` array of `{tool_name, tool_input, tool_use_id, tool_response}`. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **PermissionRequest**: `tool_name`, `tool_input`, `permission_suggestions`. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Notification**: `message`, `title`, `notification_type`. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Stop**:
  - `stop_hook_active`, `last_assistant_message`, `background_tasks[]` (id, type, status, description…) and `session_crons[]`.
  - The docs recommend reading `last_assistant_message` rather than parsing `transcript_path`, because the transcript "isn't guaranteed to include the final message at Stop time".
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **SubagentStop**:
  - `stop_hook_active`, `agent_id`, `agent_type`, `agent_transcript_path`, `last_assistant_message`.
  - It also fires for Claude Code's internal agents (prompt suggestions, `/btw`), in which case `agent_type` is empty or the session's own agent name.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **PreCompact**: `trigger`, plus `custom_instructions`, which is null for auto. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **PostCompact**: `trigger`, `compact_summary`. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **SessionEnd**: `reason`. `bypass_permissions_disabled` was removed in v2.1.234. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **InstructionsLoaded**: `file_path`, `memory_type`, `load_reason`, `globs`, `trigger_file_path`, `parent_file_path`. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **StopFailure**: `error`, `error_details`, `last_assistant_message`. — [Hooks reference](https://code.claude.com/docs/en/hooks)

**Exit codes**
- **Exit 0**:
  - Stdout is parsed as JSON only if it is exactly one JSON object with nothing around it except whitespace. Otherwise it is treated as plain text.
  - Stderr is not shown to Claude.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Exit 2** blocks, with stderr as the reason. It blocks even if valid JSON was printed, and the JSON cannot override it.
  - **Blocks**: PreToolUse, UserPromptSubmit, UserPromptExpansion, Stop/SubagentStop (forces Claude to keep working), TeammateIdle, TaskCreated, TaskCompleted, ConfigChange (except policy settings), PostToolBatch, PreCompact, PreModelSwitch, Elicitation/ElicitationResult.
  - **Not honored**: PermissionRequest (use the JSON `decision` instead).
  - **Stderr goes to Claude**: PostToolUse and PostToolUseFailure.
  - **Stderr shown to the user only**: SessionStart, SubagentStart, SessionEnd, CwdChanged, FileChanged, PostCompact, PostModelSwitch.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Any other exit code**, including 1: a non-blocking error. The action proceeds, and a `<hook> hook error` notice shows the first line of stderr. The docs: "Use `exit 2` for policy enforcement." — [Hooks reference](https://code.claude.com/docs/en/hooks)
- Special case: exit 2 with empty stdout and a stderr containing `No such file or directory` counts as non-blocking on Stop, SubagentStop, TaskCompleted and plugin UserPromptSubmit hooks. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- `onFailure: "block"` (v2.1.295+, for command and http hooks) turns a hook failure into a block: can't start, exit not 0/2, timeout, invalid output, or HTTP non-2xx. By default a timed-out PreToolUse hook does **not** block. — [Hooks reference](https://code.claude.com/docs/en/hooks)

**JSON output fields**
- **Universal**:
  - `continue`: false stops Claude, and it overrides event decisions.
  - `stopReason`: shown to the user.
  - `suppressOutput`: "accepted but has no effect".
  - `systemMessage`: a warning shown to the user.
  - `terminalSequence`: OSC 0/1/2/9/99/777 or BEL. Interactive sessions only, not `-p` or the SDK.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Top-level `decision: "block"` + `reason`**: UserPromptSubmit, UserPromptExpansion, PostToolUse, PostToolUseFailure, PostToolBatch, Stop, SubagentStop, ConfigChange, PreCompact. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **PreToolUse `hookSpecificOutput`**:
  - Fields: `permissionDecision` (`allow|deny|ask|defer`), `permissionDecisionReason`, `updatedInput` (replaces the tool arguments) and `additionalContext`.
  - Across hooks, the precedence is deny > defer > ask > allow.
  - `defer` works only in `-p` with a single tool call (v2.1.246+).
  - If more than one hook returns `updatedInput`, the rewrites are not merged and the winner is not guaranteed.
  - Sources: [Hooks reference](https://code.claude.com/docs/en/hooks); [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **What `allow` and `deny` can and can't do**:
  - A hook's `deny` blocks even in `bypassPermissions` / `--dangerously-skip-permissions`. PreToolUse hooks fire before any permission-mode check.
  - A hook's `allow` does not bypass settings deny rules or certain forced prompts.
  - In plan mode, an `allow` on a file edit doesn't lift plan restrictions.
  - Source: [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **PermissionRequest**: `decision.behavior` (`allow|deny`), `updatedInput`, `updatedPermissions`, `message`, `interrupt`. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **PostToolUse**:
  - Fields: `decision`/`reason`, `additionalContext`, `classifierContext` (v2.1.236+), `updatedToolOutput` (replaces what Claude sees; telemetry keeps the original) and `updatedMCPToolOutput`.
  - Conflict: one fetch of the reference listed `updatedMCPToolOutput`, while another said only `updatedToolOutput` was visible. `updatedMCPToolOutput` may be a legacy alias.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Stop/SubagentStop**:
  - `decision: "block"` + `reason`, or `hookSpecificOutput.additionalContext` (labelled "Stop hook feedback" rather than an error).
  - Claude Code applies an **8-consecutive-continuation cap**, configurable via `CLAUDE_CODE_STOP_HOOK_BLOCK_CAP`. The count resets whenever Claude calls a tool.
  - Sources: [Hooks reference](https://code.claude.com/docs/en/hooks); [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **SessionStart**: `additionalContext`, `initialUserMessage` (with `-p`), `sessionTitle`, `watchPaths`, `reloadSkills`. Only `command` and `mcp_tool` hook types are supported. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **UserPromptSubmit**: `decision`, `reason`, `additionalContext`, `sessionTitle`, `suppressOriginalPrompt`. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **PreCompact**: stdout on exit 0 becomes **instructions for the compaction summary**. It can block compaction with exit 2 or `decision: "block"`. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **PermissionDenied**: `retry: true` (advisory only). — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **MessageDisplay**: `displayContent`, which changes the on-screen text only. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Events with no decision control**: Setup, Notification, SessionEnd, PostCompact, InstructionsLoaded, StopFailure, CwdChanged, DirectoryAdded, FileChanged. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **`CLAUDE_ENV_FILE`**:
  - Available to SessionStart, Setup, CwdChanged and FileChanged hooks. Lines written to it are run as shell code by later Bash tool calls.
  - PowerShell reads it only in v2.1.296+, and only if every line is a plain assignment.
  - v2.1.318 fixed Setup-hook variables written to it not reaching Bash in some cloud sessions.
  - Sources: [Hooks reference](https://code.claude.com/docs/en/hooks); [CHANGELOG](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md)

### Inferences
- Choosing an event for a recommendation:
  - Guard or rewrite rules → PreToolUse, with exit 2 or `permissionDecision`/`updatedInput`.
  - Post-edit formatting or lint feedback → PostToolUse, with exit 2 or `additionalContext` to feed back.
  - "Don't stop until X" → Stop, with `decision: block`, respecting `stop_hook_active` and the 8-continuation cap.
  - Context injection → SessionStart or UserPromptSubmit.
  - Compaction steering → PreCompact stdout.
- The `once`, `if`, `onFailure`, `args`, `asyncRewake`, `PostToolBatch`, `MessageDisplay`, `PreModelSwitch` and similar features are recent. Anything older than about v2.1.2xx may lack them, so check the version before relying on them.
- An `exit 1` "guard" is a common mistake. It does not block.

### Gaps
- Full stdin schemas for TaskCreated, TaskCompleted, TeammateIdle, ConfigChange, DirectoryAdded, Worktree*, PreModelSwitch and Elicitation* were only skimmed (the headings exist in the reference).
- Not confirmed whether `updatedMCPToolOutput` is deprecated or still current.

## 2. Which hook types exist beyond "command", which model do they use, and what do they cost?

### Takeaway
There are **five handler types**: `command`, `http`, `mcp_tool`, `prompt` and `agent`.
- **`prompt`** hooks make a single LLM call that returns `{ok, reason}`.
- **`agent`** hooks are experimental. They spawn a tool-using subagent for up to 50 turns.
- Both default to the "background functionality" model, which is not named in the hooks docs.
- Their tokens are billed against usage. Their deliberation is not added to the main context, but their `reason` is when it is fed back.
- They are worth it only for judgment calls, such as "are all tasks really done?" on Stop. A deterministic command hook is cheaper and more reliable for anything rule-based.

### Cited Findings
- **Type-specific fields**:
  - `command`: `command`, `args` (exec form, no shell), `async`, `asyncRewake`, `shell` (`bash`|`powershell`), `onFailure`.
  - `http`: `url`, `headers` with env interpolation, `allowedEnvVars`, `onFailure`.
  - `mcp_tool`: `server`, `tool`, `input` with `${tool_input.file_path}`-style substitution.
  - `prompt`: `prompt` (with a `$ARGUMENTS` placeholder) and `model`.
  - `agent`: `prompt` and `model`.
  - Common to all: `if`, `timeout`, `statusMessage`, `once`.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Prompt hook behavior**:
  - It sends the hook input plus your prompt to "by default the one Claude Code uses for background functionality". The `model` field overrides that.
  - The default timeout is 30 s.
  - The response schema is `{"ok": bool, "reason": str, "impossible": bool}`.
  - `continueOnBlock: true` makes a PreToolUse/PostToolUse `ok:false` feed the reason back to Claude instead of ending the turn.
  - On Stop/SubagentStop, `ok:false` feeds the reason back as Claude's next instruction, unless the hook returns `impossible: true`.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Agent hook behavior**:
  - "Agent hooks are experimental."
  - It spawns a subagent with Read/Grep/Glob-type tools that returns `{ok}` "after up to 50 turns".
  - The default timeout is 60 s, there is no `continueOnBlock`, and `ok:false` is handled like a prompt hook with `continueOnBlock: true`.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Which events support which types**:
  - All five types work on PreToolUse, PostToolUse, PostToolUseFailure, PostToolBatch, PermissionDenied, Stop, SubagentStop, TaskCreated, TaskCompleted, TeammateIdle, UserPromptSubmit and UserPromptExpansion.
  - PermissionRequest takes no `agent` hooks, and a prompt hook's `ok:false` has no effect there.
  - SessionStart and Setup support only `command` and `mcp_tool`.
  - All other events support only `command`, `http` and `mcp_tool`.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Concurrency limit (conflicting sources)**:
  - The reference says that if more than 12 matching hooks are prompt/agent hooks, 12 run at once.
  - CHANGELOG 2.1.312 says "Changed prompt and agent hooks to run at most 24 at a time per session". These may be different scopes (per event vs. per session), but the conflict is unresolved.
  - Sources: [Hooks reference](https://code.claude.com/docs/en/hooks); contradicted (or complemented) by [CHANGELOG](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md)
- **Built-in prompt Stop hook**: `/goal` is a built-in shortcut for a session-scoped prompt-based Stop hook. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Background model**:
  - The model-config page describes the `haiku` alias as Haiku 5.5 on the Anthropic API (Haiku 4.5 on Bedrock, Vertex and Foundry).
  - If a hook names a model blocked by `deniedModels`, the request "runs on the session's model instead".
  - Source: [Model config](https://code.claude.com/docs/en/model-config)
- **http and mcp_tool details**:
  - `http` hooks POST the event JSON. A 2xx response with a JSON body is parsed with the same schema. A non-2xx response or connection failure is a non-blocking error unless `onFailure: block` is set.
  - `allowedHttpHookUrls` and `httpHookAllowedEnvVars` restrict them.
  - `mcp_tool` hooks call a tool on a configured MCP server.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)

### Inferences
- The "background functionality" model is very likely the Haiku-class small model. The docs don't state this explicitly on the hooks page, so it is an inference from the model-config page.
- A prompt hook on every PreToolUse or PostToolUse adds one LLM call (up to 30 s) per tool call. That is a material latency and usage cost.
- An agent hook on Stop can cost a multi-turn subagent run on every turn end.
- For a single power user, the practical sweet spot is one prompt or agent hook on `Stop` (or `/goal`), with everything else as command hooks.

### Gaps
- No official per-call token figures exist for prompt or agent hooks.
- The hooks docs don't explicitly name the default background model.
- It is unclear whether prompt/agent hook usage counts against plan limits in the same way as main-session usage. No source was found.

## 3. Where can hooks be defined, how do they combine, and what limits apply?

### Takeaway
Hooks can live in seven places: user, project and local settings, managed policy, plugin `hooks/hooks.json`, skill frontmatter and subagent frontmatter. Entries **merge across all of them** rather than override each other, and matching hooks run **in parallel**. Default timeouts are 600 s for command/http/mcp_tool, 30 s for prompt and 60 s for agent, with shorter defaults on a few events. `disableAllHooks` is all-or-nothing, and `/hooks` is a read-only browser.

### Cited Findings
- **Locations and scope**:
  - `~/.claude/settings.json`: all projects.
  - `.claude/settings.json`: project, shareable.
  - `.claude/settings.local.json`: project, personal.
  - Managed policy: organization-wide.
  - Plugin `hooks/hooks.json`: while the plugin is enabled.
  - Skill frontmatter: the rest of the session once the skill is invoked.
  - Subagent frontmatter: only while that subagent runs. A `Stop` hook there is converted to `SubagentStop`.
  - Sources: [Hooks guide](https://code.claude.com/docs/en/hooks-guide); [Hooks reference](https://code.claude.com/docs/en/hooks)
- **`once: true`**: honored only in skill frontmatter, where it removes the hook after its first successful run. It is ignored in settings files and agent frontmatter. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Skill hook limits**: at most 1,024 hooks per skill source and 16,384 total matcher characters (v2.1.304+). `/hooks` doesn't list a skill's hooks until the skill has been invoked. — [Hooks reference](https://code.claude.com/docs/en/hooks); [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **Merging and parallelism**:
  - Hook entries merge across levels.
  - Identical handlers in multiple settings files run once, but plugin or skill copies of the same handler are kept separate.
  - All matching hooks run in parallel and to completion. One hook's deny doesn't stop siblings' side effects.
  - `additionalContext` from every hook is concatenated.
  - Sources: [Hooks reference](https://code.claude.com/docs/en/hooks); [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **Settings precedence, for scalar keys such as `disableAllHooks`**: managed > `--settings` CLI > project local > shared project > user. Lists merge. — [Settings](https://code.claude.com/docs/en/settings)
- **`disableAllHooks`**:
  - It uses the value left after precedence, so a project `false` overrides a user `true`.
  - `--settings '{"disableAllHooks": true}'` disables hooks for one run.
  - Managed hooks can be disabled only from managed settings.
  - "There is no way to disable an individual hook while keeping it in the configuration."
  - `allowManagedHooksOnly` blocks user, project, local and plugin hooks.
  - Sources: [Hooks reference](https://code.claude.com/docs/en/hooks); [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **`/hooks` menu**: read-only. It labels each hook's source (user, project, local, plugin, session), shows the full command and file path, and has an `All events` view. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Hot reload**: settings edits, including hooks, are picked up mid-session by a file watcher, and each change fires `ConfigChange`. — [Settings](https://code.claude.com/docs/en/settings); [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **Environment variables and placeholders**:
  - `${CLAUDE_PROJECT_DIR}`: the session's starting root. It does not follow a worktree.
  - `${CLAUDE_PLUGIN_ROOT}` and `${CLAUDE_PLUGIN_DATA}`.
  - `$CLAUDE_PLUGIN_OPTION_<KEY>`, `$CLAUDE_EFFORT`, `$CLAUDE_CODE_REMOTE` (`"true"` in cloud sessions) and `$CLAUDE_CODE_BRIDGE_SESSION_ID`.
  - All placeholders are also exported as env vars in both exec and shell form.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Timeouts**:
  - command/http/mcp_tool: 600 s by default, lowered to 30 s on UserPromptSubmit, PreModelSwitch and PostModelSwitch, and to 10 s on MessageDisplay.
  - prompt: 30 s. agent: 60 s.
  - All SessionEnd hooks share a 1.5 s budget, which a per-hook `timeout` raises up to 60 s. `CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS` overrides it, and per-hook defaults follow that value since v2.1.268.
  - Plugin hook timeouts don't raise the SessionEnd budget.
  - Sources: [Hooks reference](https://code.claude.com/docs/en/hooks); [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **Async hooks**:
  - `async: true` runs the command in the background with no timeout enforced and no ability to block.
  - Its `additionalContext` and `systemMessage` are delivered to Claude on the next turn, not shown to the user.
  - `asyncRewake: true` wakes an idle Claude when the hook exits 2.
  - An async SessionStart hook's repeated identical output is de-duplicated (behavior changed in v2.1.295).
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Workspace trust**:
  - In interactive sessions, hooks from every settings file, including `~/.claude/settings.json`, are held back until the folder's trust dialog is accepted.
  - `-p` and SDK sessions treat the folder as trusted, so repository hooks run.
  - In 2.1.319, `--trust-workspace false` also stops repository-settings hooks.
  - Sources: [Hooks reference](https://code.claude.com/docs/en/hooks); [CHANGELOG](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md)

### Inferences
- For a personal setup, user-level `~/.claude/settings.json` is the right home for cross-project hooks.
- Skill-frontmatter hooks are a good way to scope expensive hooks to a workflow, for example only after a `/release` skill is invoked.
- Plugins are the natural packaging if the hooks should be shared.

### Gaps
- Exact merge order between plugin and settings hooks for display or output ordering isn't documented. Everything runs in parallel anyway.

## 4. What hook output enters the model's context (and costs tokens), and what stays harness-only?

### Takeaway
**Into Claude's context**:
- `additionalContext`, wrapped as a system reminder and saved in the transcript.
- Plain stdout from UserPromptSubmit, UserPromptExpansion, SessionStart and PostModelSwitch.
- Exit-2 stderr or `reason` on blocking events.
- PostToolUse/PostToolUseFailure stderr.
- Async hooks' `additionalContext`/`systemMessage`, delivered on the next turn.
- PreCompact stdout, which shapes the compaction summary.

**Harness-only**:
- `systemMessage` (user-visible only) on synchronous hooks.
- Most other stdout, which goes to the debug log only.
- Notification, SessionEnd and other side effects.

Each string field is **capped at 10,000 characters**. Overflow is spilled to a file and replaced by its path plus a 2,000-character preview.

### Cited Findings
- **Exit-0 stdout**: "For most events, Claude Code writes stdout to the debug log and doesn't show it in the transcript." On UserPromptSubmit, UserPromptExpansion, SessionStart and PostModelSwitch, plain-text stdout is added as context. PreCompact stdout becomes compaction instructions. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **How `additionalContext` is delivered**:
  - It is wrapped in a system reminder, not a chat message, and literal `<system-reminder>` tags inside it are escaped.
  - The docs advise writing it as factual statements, not imperatives, "to avoid prompt-injection defenses".
  - On resume, the saved text is replayed rather than recomputed.
  - Supported on SessionStart, SubagentStart, UserPromptSubmit, UserPromptExpansion, PreToolUse, PostToolUse, PostToolUseFailure, PostToolBatch, Stop, SubagentStop and PostModelSwitch.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Size cap**: 10,000 characters per string (`additionalContext`, `systemMessage`, `initialUserMessage`, plain stdout), measured per field. Over the cap, the text goes to a session file, and the path plus a 2,000-character preview are substituted. "Claude is not asked to read it." PreCompact stdout is the exception: it is cut at the cap with a marker. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Display vs. context**: `systemMessage` is shown to the user. `additionalContext` goes to Claude's context and is saved in the transcript. `suppressOutput` is accepted but has no effect. — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **What the transcript (Ctrl+O) shows**:
  - Success: nothing, unless `systemMessage` or Stop hook feedback is present.
  - Blocking error: the block message on most events.
  - Non-blocking error: a `<hook> hook error` notice with the first stderr line.
  - Async completion notices appear only with `--verbose` or Ctrl+O.
  - Sources: [Hooks guide](https://code.claude.com/docs/en/hooks-guide); [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Debug log**:
  - `claude --debug` writes to `~/.claude/debug/<session-id>.txt`. `--debug-file <path>` and `/debug` mid-session are alternatives.
  - Since v2.1.296, per-hook duration lines look like `Hooks: PostToolUse:Write [...] finished with status 0 (31ms)`.
  - Search for `Hook output does not start with {` and `Hook JSON output had unrecognized keys` to diagnose silent failures.
  - Sources: [Hooks reference](https://code.claude.com/docs/en/hooks); [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **Background processes inside a hook**: print the decision first and redirect the background process's stdio. Otherwise a late deny is ignored, or the hook fails with `refusing to honor the suspect capture`. — [Hooks reference](https://code.claude.com/docs/en/hooks)

### Inferences
- Context-cost ranking for recommendations:
  - **Zero context cost**: side-effect hooks (notifications, logging, formatting that exits 0 silently), SessionEnd, Notification, StopFailure.
  - **Recurring cost on every turn**: anything returning `additionalContext` on UserPromptSubmit, or on every PostToolUse. This adds up quickly.
  - **Recurring cost on each resume and compaction**: SessionStart output.
- A formatter hook should exit 0 silently on success and only exit 2 or emit `additionalContext` when there is something Claude must fix.

### Gaps
- No official numbers exist for the system-reminder wrapper overhead in tokens.
- It is unclear whether plain-stdout context counts toward the same 10,000-char cap per hook or per event aggregate. The docs say "per field".

## 5. Windows specifics (Windows 11 + Git Bash): shell, paths, interpreters, known bugs

### Takeaway
- **Which shell**: Shell-form hooks (no `args`) run in **Git Bash** when it is installed, and fall back to **PowerShell** when it isn't. Exec form (`args` set) needs a real `.exe`.
- **Paths**: hook stdin paths use **backslashes**, and placeholder paths can be mangled by bash quoting.
- **Fixed bugs**: PowerShell hooks not blocking on exit 2, and guards failing open without Git Bash, were fixed recently (v2.1.309–2.1.316).
- **Robust pattern on this machine**: exec form with `node` and `args: ["${CLAUDE_PROJECT_DIR}/.claude/hooks/x.js"]`. That avoids `jq` (absent here), bash quoting, and backslash path problems.

### Cited Findings
- **Default shell and fallback**:
  - The default shell is Git Bash. Without it, shell-form hooks run in PowerShell, and `shell` defaults to `powershell`.
  - `CLAUDE_CODE_GIT_BASH_PATH` sets the Git Bash location.
  - Exec form requires a real `.exe`. `.cmd`/`.bat` shims (npm, npx, eslint in `node_modules/.bin`) need shell form or `node <script>`.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Exec vs. shell form**: with `args`, the command is spawned directly with no shell and no quoting needed. Without `args`, it goes to `sh -c`, Git Bash or PowerShell, where pipes, `&&` and globs work. The docs: "Set `args` whenever the hook references a path placeholder." — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Without Git Bash, guards fail closed**: any PreToolUse or PermissionRequest exit code other than 0/2 counts as a failure and blocks, with the message `blocking because Git Bash wasn't found`. Fixes: `onFailure: "continue"`, install Git, or set `shell: "powershell"`. — [Hooks reference](https://code.claude.com/docs/en/hooks); [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **PowerShell hooks**:
  - `"shell": "powershell"` auto-detects `pwsh.exe` and falls back to `powershell.exe` 5.1. It does not need `CLAUDE_CODE_USE_POWERSHELL_TOOL`.
  - `${CLAUDE_PROJECT_DIR}` is rewritten to `${env:...}`, which works inside double quotes but not single quotes.
  - Bare `$CLAUDE_PROJECT_DIR` resolves to `$null` in PowerShell. Use `$env:CLAUDE_PROJECT_DIR`.
  - Source: [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Paths in stdin**: tool-input file paths are absolute with backslashes on Windows. The official protect-files example normalizes backslash separators before pattern matching. — [Hooks reference](https://code.claude.com/docs/en/hooks); [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **Shell profile output**: Git Bash can source the profile even in non-interactive hooks. Any `echo` there lands before the JSON and silently voids it. Fix: guard the echoes with `if [[ $- == *i* ]]`. — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **Recent Windows-relevant fixes in the CHANGELOG**:
  - 2.1.309: hooks running in PowerShell didn't block on exit 2.
  - 2.1.310: PreToolUse/PermissionRequest hooks let tool calls through when Git Bash was missing.
  - 2.1.316: PowerShell hooks didn't block on exit 2 when the command began with a type cast.
  - Source: [CHANGELOG](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md)
- **Backslash plugin paths (community issue, Jan 2026)**:
  - Issue #21878 (v2.1.23): `${CLAUDE_PLUGIN_ROOT}` expanded to a backslash path that Git Bash mangled (`C:Usersusername...`), so plugin hooks failed with "command not found" and a SessionStart hook error.
  - It was closed "not planned" by a stale bot in March 2026, with no fix noted.
  - Community workaround: `cygpath -u "${CLAUDE_PLUGIN_ROOT}"` inside `bash -c`.
  - Source: [GitHub issue #21878](https://github.com/anthropics/claude-code/issues/21878)
- **Git Bash detection and PowerShell fallback**:
  - Older issues (#13184, #8674, #19542) reported Git Bash detection failures, including in the VS Code extension.
  - Issue #53068 notes that the v2.1.120 changelog introduced the PowerShell fallback when Git Bash is absent.
  - PR #36562 proposed `CLAUDE_CODE_GIT_BASH_PATH` (now documented).
  - Source: search-result summaries only, statuses not verified: [#53068](https://github.com/anthropics/claude-code/issues/53068); [PR #36562](https://github.com/anthropics/claude-code/pull/36562)
- **Third-party path converter**: a community hook, `fnclaude/pathfix`, converts Windows paths to POSIX in Bash commands and cites 15+ open Windows path issues. This is a community claim and unverified. — [awesome.ecosyste.ms listing](https://awesome.ecosyste.ms/projects/github.com%2Ffnclaude%2Fpathfix)
- **Notifications on Windows**: the official example calls `powershell.exe -Command "...[System.Windows.Forms.MessageBox]::Show(...)"`. It opens a modal dialog, not a toast, and the dialog may appear behind the terminal. — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **Desktop app PATH**: "On Windows, Desktop doesn't read PowerShell profiles, so set `PATH` in your user or system environment variables, then quit and reopen Desktop." — [Desktop docs](https://code.claude.com/docs/en/desktop)

### Inferences
- On this user's machine:
  - `jq` is absent, so any jq-based example fails with "command not found", which is a non-blocking error. A guard written that way silently doesn't guard.
  - Node v21.7.1 is available, which makes Node scripts in exec form the most portable choice.
  - `python` resolves to msys 3.14 inside Git Bash, while `py` is 3.11. A hook calling `python` gets the msys build, which needs `PYTHONIOENCODING=utf-8` for non-ASCII text, per the user's CLAUDE.md.
- Because the Desktop app doesn't read PowerShell profiles, tools must be on the user or system PATH to be visible to hooks in desktop sessions.
- Guard hooks should either use `onFailure: "block"` deliberately, or be written so that unexpected errors exit 0 rather than 1.

### Gaps
- No official statement exists on whether Claude Code now converts `${CLAUDE_PLUGIN_ROOT}` to POSIX form for Git Bash. The docs instead recommend exec form, which sidesteps the problem.
- The current open or closed status of issues #53068 and #19542 was not verified.

## 6. Do hooks run in the Desktop app's Code tab, in `claude -p`, in subagents, and in cloud sessions?

### Takeaway
- **Desktop app**: yes, it reads the same settings files as the CLI.
- **`-p`**: yes, with no trust dialog, so repo hooks run automatically.
- **Subagents**: yes. Tool hooks fire with `agent_id`/`agent_type`, and frontmatter hooks are scoped to the subagent.
- **Cloud sessions**: only partly. They read the repo's committed `.claude/settings.json` (single repository, outside project threads) and server-managed settings, but **not** `~/.claude/settings.json` or `settings.local.json`.

### Cited Findings
- **Desktop and IDEs**: "This page covers Claude Code running on your machine: the terminal, the VS Code and JetBrains extensions, and the desktop app, which all read the same settings files." — [Settings](https://code.claude.com/docs/en/settings)
- **Desktop notification timing**: `permission_prompt` notification timing differs "in a terminal and in Claude Desktop, the VS Code extension, and other hosts that answer permission requests through the Agent SDK". This implies the Notification hook fires there with different timing. — [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **Desktop plugins**: managed plugins, including their hooks, are available in desktop sessions as in the CLI. Plugins aren't available in WSL sessions. — [Desktop docs](https://code.claude.com/docs/en/desktop)
- **`-p` and SDK behavior**:
  - These sessions never show the trust dialog and treat the folder as trusted, so committed repo hooks run.
  - Use `--bare` or `--settings '{"disableAllHooks": true}'` on untrusted repos.
  - PermissionRequest hooks still run in `-p` outside `dontAsk`.
  - `terminalSequence` doesn't work in `-p` or the SDK.
  - MessageDisplay fires once with the full message.
  - `defer` is `-p`-only.
  - Sources: [Hooks reference](https://code.claude.com/docs/en/hooks); [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- **Project subagent frontmatter hooks** run only after the folder's trust dialog is accepted, and "A `-p` session doesn't count as accepting it." — [Hooks reference](https://code.claude.com/docs/en/hooks)
- **Subagents**:
  - Common input carries `agent_id`/`agent_type` "inside subagents".
  - SubagentStart and SubagentStop fire per subagent, including internal ones.
  - v2.1.311 fixed SubagentStop hooks "running about twice a minute for each running subagent".
  - Sources: [Hooks reference](https://code.claude.com/docs/en/hooks); [CHANGELOG](https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md)
- **Which settings cloud sessions read**:
  - User and project-local settings are not read in cloud sessions.
  - The shared project `.claude/settings.json` is read in single-repository sessions outside project threads.
  - Multi-repository sessions read only `enabledPlugins`/`extraKnownMarketplaces`, so no hooks.
  - Project cloud threads apply no repo hooks.
  - Server-managed settings do reach cloud sessions.
  - Source: [Settings](https://code.claude.com/docs/en/settings)
- **Cloud environment details**:
  - `$CLAUDE_CODE_REMOTE` is `"true"` in remote web sessions, so hooks can branch on it.
  - SessionStart hooks have default time limits in cloud environments.
  - Plugins declared in a repo's settings don't load in cloud sessions.
  - Sources: [Hooks reference](https://code.claude.com/docs/en/hooks); [Cloud sessions](https://code.claude.com/docs/en/claude-code-on-the-web); [Settings](https://code.claude.com/docs/en/settings)

### Inferences
- **Desktop Code tab**: a user hook in `~/.claude/settings.json` applies in desktop local sessions on this machine, which is the environment this research ran in (v2.1.319).
- **Cloud sessions**: such a hook does not travel with the user. To get hooks there, commit them to the repo's `.claude/settings.json` and branch on `$CLAUDE_CODE_REMOTE` where behavior should differ. Windows-specific commands won't work on the Linux cloud VM.
- **Notification hooks in the Desktop app**: these may be redundant, because Desktop already sends OS notifications when a session finishes and you aren't viewing it ([Desktop docs](https://code.claude.com/docs/en/desktop)).

### Gaps
- No explicit statement was found on whether `terminalSequence` or OSC notifications do anything inside the Desktop app's Code tab. It is presumably not a terminal, so likely not.
- The cloud VM's OS and shell are not stated in the pages fetched. They are presumably Linux.
- No direct documentation was found on hooks in Cowork sessions.
