---
name: subscription-cli-llm
description: "Expert wrapper contract for local subscription CLIs (claude, codex, agy): env stripping, CLI flags, PS BOM piping, checkpoints, and offline stubs."
---
# Subscription CLI LLM Wrappers

Production contract for routing LLM calls through local `claude`, `codex`, or `agy` CLIs (subscription billing) instead of metered API keys.

## 1. Strip Metered API-Key Env Vars (Non-Negotiable)
Passing the host env verbatim lets a stray key silently bill the API instead of the user's subscription:

```python
_STRIP_API_KEYS = (
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
)

def subscription_env(base: dict[str, str] | None = None) -> dict[str, str]:
    src = os.environ if base is None else base
    return {k: v for k, v in src.items() if k not in _STRIP_API_KEYS}
```

## 2. Verified CLI Flags & Model Tier Routing
- **Always check installed `--help`** before adding a flag; CLI versions shift flags silently.
  - `agy`: never pass unsupported `--mode default` or `"agentMode": "default"`; never hardcode obsolete Gemini `<= 3` slugs.
  - `claude`: use `-p` (non-interactive print mode) with explicit `--model` and restricted `--allowedTools` / `--setting-sources` when running isolated prompts.
  - `codex`: verify `exec` flags and sandbox mode against installed `codex --help`.
- **Model routing & token discipline**:
  - Cheap/mechanical tasks & evals -> newest Haiku (`claude-haiku-5-5` as of 2026-11) or Gemini Flash-Lite / Flash; **never** Opus/Sonnet/Pro for bulk eval grids.
  - **Ask the user first** with exact run count and rough token estimate before launching non-local LLM eval runs. Report **token usage only**, never dollar estimates.

## 3. Cross-OS UTF-8 Piping (Windows PS 5.1 BOM Trap)
In Windows PowerShell 5.1, piping text into `claude -p` can prepend UTF-8 BOM (`\ufeff`), causing garbled prompts or JSON parse failures:

```powershell
# ❌ Bad: PS 5.1 may prepend BOM or transcode non-ASCII (Polish ąęłóśźż)
$prompt | claude -p

# ✅ Good: explicit UTF-8 without BOM
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
```

In Python, always pass `input=prompt.encode("utf-8")` (never `text=True` with host locale encoding on Windows) and decode stdout with `errors="replace"`.

## 4. Non-Billable Health Probe & Explicit Timeouts
- Expose a `probe_cli()` helper for `doctor` checking `shutil.which(bin)` + fast `--version` / auth-status flag (never send a billable prompt from `doctor`).
- Always pass an explicit `timeout=` to `subprocess.run`; map `TimeoutExpired`, `OSError`, and nonzero exit codes into one typed `LLMError(provider, exit_code, stderr_tail)` carrying the redacted stderr tail.

## 5. Atomic Batch Checkpointing & Resume
Long eval/batch runs fail midway on rate limits or timeouts. Persist completed results atomically after each item/batch (`NamedTemporaryFile(dir=ckpt.parent)` + `os.replace`) keyed by stable input hash, and skip already-completed keys on rerun.

## 6. Offline Fake-CLI Test Harness (Zero Live Calls)
Unit/CI tests never invoke real `claude`/`codex`/`agy`. Put an executable stub script in `tmp_path / "bin"`, prepend it to `PATH`, and assert:
1. Subprocess env omits every key in `_STRIP_API_KEYS`.
2. Nonzero exit / timeout raises `LLMError` and preserves previously saved checkpoint items.
3. Non-ASCII input (Polish characters) roundtrips cleanly with zero BOM.
4. Rerunning after a mid-batch failure skips completed items and finishes cleanly.
