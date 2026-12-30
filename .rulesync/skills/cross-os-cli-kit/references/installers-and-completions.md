# Installers & 3-Shell Completions Reference

## 1. Zsh Completion (`completions/_myapp`)

```zsh
#compdef myapp

_myapp() {
  local -a commands flags
  commands=(
    'version:show version and manifest drift'
    'update:pull updates and reinstall'
    'doctor:run health checks'
    'uninstall:remove managed setup'
  )
  # Always guard empty word on bare TAB and under set -u
  local cur="${words[CURRENT]:-}"
  local prev="${words[CURRENT-1]:-}"

  if (( CURRENT == 2 )); then
    if [[ "$cur" == -* ]]; then
      flags=('-h:show help' '--help:show help' '--version:show version')
      _describe -t flags 'flag' flags
    else
      _describe -t commands 'myapp command' commands
    fi
    return
  fi
  case "$prev" in
    --home) _files -/; return ;;
  esac
  case "${words[2]:-}" in
    update) flags=('--dry-run:preview changes' '--force:discard local edits'); _describe -t flags 'update flag' flags ;;
    doctor) flags=('--fix:auto-repair safe drift' '--json:JSON output'); _describe -t flags 'doctor flag' flags ;;
  esac
}
_myapp "$@"
```

Check syntax: `zsh -n completions/_myapp`.

## 2. Bash Completion (`completions/myapp.bash`)

```bash
_myapp_completions() {
  local cur="${COMP_WORDS[COMP_CWORD]:-}"
  local prev="${COMP_WORDS[COMP_CWORD-1]:-}"
  if [[ "$COMP_CWORD" -eq 1 ]]; then
    COMPREPLY=( $(compgen -W "version update doctor uninstall -h --help" -- "$cur") )
    return
  fi
  [[ "$prev" == "--home" ]] && { COMPREPLY=( $(compgen -d -- "$cur") ); return; }
  case "${COMP_WORDS[1]:-}" in
    update) COMPREPLY=( $(compgen -W "--dry-run --force" -- "$cur") ) ;;
    doctor) COMPREPLY=( $(compgen -W "--fix --json" -- "$cur") ) ;;
  esac
}
complete -F _myapp_completions myapp
```

Check syntax: `bash -n completions/myapp.bash`.

## 3. PowerShell Completion (`completions/myapp-completer.ps1`)

```powershell
Register-ArgumentCompleter -Native -CommandName myapp -ScriptBlock {
    param($wordToComplete, $commandAst, $cursorPosition)
    $tokens = $commandAst.CommandElements | ForEach-Object { $_.ToString() }
    if ($tokens.Count -le 2) {
        @('version', 'update', 'doctor', 'uninstall', '-h', '--help') |
            Where-Object { $_ -like "$wordToComplete*" } |
            ForEach-Object { [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_) }
        return
    }
    $sub = $tokens[1]
    $opts = switch ($sub) {
        'update' { @('--dry-run', '--force') }
        'doctor' { @('--fix', '--json') }
        default  { @() }
    }
    $opts | Where-Object { $_ -like "$wordToComplete*" } |
        ForEach-Object { [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterName', $_) }
}
```

## 4. POSIX Installer (`install.sh`) Traps
- **Piped `curl | bash`**: `${BASH_SOURCE[0]:-}` may be empty or `/dev/fd/*` — handle clone-to-default-dir fallback cleanly instead of crashing on `dirname ""`.
- **Homebrew keg-only tools** (e.g., `python`, `node`, `sqlite`): prepend `/opt/homebrew/bin` (Apple Silicon) and `/usr/local/bin` (Intel) before checking `command -v`.
- **Managed shell-profile block**: wrap exports in `# >>> AppName >>>` / `# <<< AppName <<<` so reruns are idempotent and `uninstall` strips cleanly without touching user lines.
- **Quote every path** (`"$HOME/My App"`, never unquoted `$1` or `eval`).

## 5. Windows PowerShell 5.1 Installer (`install.ps1`) Traps
- **UTF-8 without BOM**: `[System.IO.File]::WriteAllText($path, $text, [System.Text.UTF8Encoding]::new($false))` (never `Out-File -Encoding UTF8` in PS 5.1).
- **Null User `Path`**:
  ```powershell
  $cur = [Environment]::GetEnvironmentVariable('Path', 'User')
  $parts = if ($cur) { $cur -split ';' | Where-Object { $_ } } else { @() }
  if ($parts -notcontains $binDir) {
      [Environment]::SetEnvironmentVariable('Path', (($parts + $binDir) -join ';'), 'User')
  }
  ```
- **Native command errors**: PowerShell does not stop on nonzero exit codes from `.exe` calls even with `$ErrorActionPreference = 'Stop'`; check `if ($LASTEXITCODE -ne 0) { throw "step failed ($LASTEXITCODE)" }`.
- **Safe archive extraction (ZipSlip)**: check `$full = [System.IO.Path]::GetFullPath((Join-Path $dest $entry.FullName))` starts with `$destRoot + [System.IO.Path]::DirectorySeparatorChar`.
- **`$PSScriptRoot` in `param()` with `[CmdletBinding()]`**: PS 5.1 leaves `$PSScriptRoot` empty inside `param()`; default `[string]$Dir = ''` and resolve `$PSScriptRoot` after the `param()` block.
- **`pwsh -File` switch prefix matching**: passing `--yes` to `pwsh -File script.ps1` binds to `[switch]$Yes`; test unknown-flag rejection with `-BogusFlag`/`--bogus-flag` and isolate `HOME`/`USERPROFILE` to a temp dir.
- **PS 5.1 `TabExpansion2` on bare `-`**: Windows PS 5.1 returns empty completion results for bare `-` and `--`; assert multi-char prefixes (`--a`, `--j`) on both PS 5.1 and PS 7, keeping bare-`-` checks on PS 7+.

## 6. README One-Command Install Checklist
- Start `README.md` with working macOS/Linux and Windows one-liners matching the real file names, branch, and flags.
- Include the exact `uninstall` one-liner and state clearly what is kept (user data, non-managed configs).
