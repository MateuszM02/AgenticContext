# Bash completion for agentic-context, agent-memory, agentic-doctor, security-scan, ai-text-detect, and web-research
_ac_comp_words() {
  local opts="$1" cur="$2"
  local IFS=$' \t\n'
  COMPREPLY=( $(compgen -W "$opts" -- "$cur" || true) )
}

_ac_comp_files() {
  local kind="$1" cur="$2"
  local had_noglob=0
  case "$-" in *f*) had_noglob=1 ;; esac
  set -f
  COMPREPLY=()
  local line
  while IFS= read -r line; do
    COMPREPLY+=("$line")
  done < <(compgen "-$kind" -- "$cur" || true)
  [ "$had_noglob" -eq 0 ] && set +f
  return 0
}

_agentic_memory_complete() {
  COMPREPLY=()
  local sub_idx="$1"
  local cur="${COMP_WORDS[COMP_CWORD]:-}"
  local prev=""
  if [ "$COMP_CWORD" -ge 1 ]; then prev="${COMP_WORDS[COMP_CWORD-1]:-}"; fi
  local sub="${COMP_WORDS[$sub_idx]:-}"
  local cmds="list recall read write update feedback forget stats consolidate sync audit reindex"

  if [ "$COMP_CWORD" -eq "$sub_idx" ]; then
    _ac_comp_words "$cmds --store -h --help" "$cur"
    return 0
  fi

  case "$prev" in
    --store|--repo) _ac_comp_files d "$cur"; return 0 ;;
    --scope)
      if [ "$sub" = "write" ]; then _ac_comp_words "global project" "$cur"; else _ac_comp_words "all global project" "$cur"; fi
      return 0
      ;;
    --kind) _ac_comp_words "preference lesson decision fact pattern pitfall" "$cur"; return 0 ;;
    --pinned)
      if [ "$sub" = "update" ]; then _ac_comp_words "true false" "$cur"; return 0; fi
      ;;
  esac

  case "$sub" in
    list|recall) _ac_comp_words "--scope --project --limit --json --store" "$cur" ;;
    read|stats|sync) _ac_comp_words "--json --store" "$cur" ;;
    audit) _ac_comp_words "--repo --threshold --json --store" "$cur" ;;
    write) _ac_comp_words "--kind --title --body --tags --scope --project --pinned --force --store" "$cur" ;;
    update) _ac_comp_words "--title --body --tags --kind --pinned --store" "$cur" ;;
    feedback) _ac_comp_words "--helpful --wrong --store" "$cur" ;;
    consolidate) _ac_comp_words "--max-entries --max-mb --json --store" "$cur" ;;
    forget|reindex) _ac_comp_words "--store" "$cur" ;;
  esac
}

_agentic_context_complete() {
  COMPREPLY=()
  local cur prev cmd
  cur="${COMP_WORDS[COMP_CWORD]:-}"
  prev=""
  if [ "$COMP_CWORD" -ge 1 ]; then prev="${COMP_WORDS[COMP_CWORD-1]:-}"; fi
  cmd="${COMP_WORDS[1]:-}"
  local cmds="help version update status doctor budget usage harden-repo repo skills browser mcp tools extensions ext env memory scan lint-os impact coverage log sync-prefs build-plugin install uninstall completion"

  if [ "$COMP_CWORD" -eq 1 ]; then
    _ac_comp_words "$cmds -h --help --version" "$cur"
    return 0
  fi

  case "$cmd" in
    help) _ac_comp_words "$cmds" "$cur" ;;
    update) _ac_comp_words "--dry-run --force -y --yes --defaults --antigravity-plugin --with-git-hook -h --help" "$cur" ;;
    version|status) _ac_comp_words "--json -h --help" "$cur" ;;
    doctor)
      if [ "$prev" = "--home" ]; then _ac_comp_files d "$cur"; else _ac_comp_words "--fix --home --json -h --help" "$cur"; fi
      ;;
    budget)
      if [ "$prev" = "--home" ]; then _ac_comp_files d "$cur"; else _ac_comp_words "--home --bench --json -h --help" "$cur"; fi
      ;;
    usage)
      if [ "$COMP_CWORD" -eq 2 ] && [ -z "$cur" ]; then
        _ac_comp_words "guard --provider --refresh --weekly --session --mode --home --json -h --help" "$cur"
      elif [ "$COMP_CWORD" -eq 2 ] && [[ "$cur" != -* ]]; then
        _ac_comp_words "guard" "$cur"
      elif [ "${COMP_WORDS[2]:-}" = "guard" ] && [ "$COMP_CWORD" -eq 3 ] && [[ "$cur" != -* ]]; then
        _ac_comp_words "status enable disable" "$cur"
      elif [ "$prev" = "--provider" ]; then
        _ac_comp_words "all agy claude codex cursor" "$cur"
      elif [ "$prev" = "--mode" ]; then
        _ac_comp_words "notify ask" "$cur"
      elif [ "$prev" = "--home" ]; then
        _ac_comp_files d "$cur"
      else
        _ac_comp_words "--provider --refresh --weekly --session --mode --home --json -h --help" "$cur"
      fi
      ;;
    harden-repo)
      if [ "$prev" = "--visibility" ]; then _ac_comp_words "all public private" "$cur"; else _ac_comp_words "--all --visibility --dry-run --json -h --help" "$cur"; fi
      ;;
    repo)
      if [ "$COMP_CWORD" -eq 2 ]; then
        _ac_comp_words "tree read ml-search setup-models -h --help" "$cur"
      elif [ "${COMP_WORDS[2]:-}" = "setup-models" ] && [ "$COMP_CWORD" -eq 3 ]; then
        _ac_comp_words "small balanced best" "$cur"
      elif [ "$prev" = "--profile" ]; then
        _ac_comp_words "small balanced best" "$cur"
      else
        _ac_comp_words "--path --ref --recursive --limit --offset --max-chars --language --min-stars --pushed-within --profile --no-ext-check --json -h --help" "$cur"
      fi
      ;;
    skills)
      if [ "$COMP_CWORD" -eq 2 ]; then
        _ac_comp_words "sync list search get install lint sources -h --help" "$cur"
      elif [ "${COMP_WORDS[2]:-}" = "sources" ] && [ "$COMP_CWORD" -eq 3 ]; then
        _ac_comp_words "list add enable disable remove" "$cur"
      elif [ "$prev" = "--kind" ]; then
        _ac_comp_words "skill plugin command agent mcp" "$cur"
      elif [ "$prev" = "--client" ]; then
        _ac_comp_words "claude agy gemini codex copilot vscode cursor generic rulesync" "$cur"
      elif [ "$prev" = "--scope" ]; then
        _ac_comp_words "user project" "$cur"
      else
        _ac_comp_words "--kind --source --limit --force --client --scope --overwrite --accept-risks --no-ext-check --json -h --help" "$cur"
      fi
      ;;
    browser)
      if [ "$COMP_CWORD" -eq 2 ]; then
        _ac_comp_words "open snapshot act navigate extract tabs cookies stop -h --help" "$cur"
      fi
      ;;
    mcp)
      if [ "$COMP_CWORD" -eq 2 ]; then
        _ac_comp_words "serve -h --help" "$cur"
      elif [ "$prev" = "--home" ]; then
        _ac_comp_files d "$cur"
      else
        _ac_comp_words "--home --no-ext-check -h --help" "$cur"
      fi
      ;;
    tools)
      if [ "$COMP_CWORD" -eq 2 ]; then
        _ac_comp_words "list enable disable -h --help" "$cur"
      elif [ "$prev" = "--agent" ]; then
        _ac_comp_words "all agy claude codex copilot cursor vscode" "$cur"
      elif [ "$prev" = "--home" ]; then
        _ac_comp_files d "$cur"
      else
        _ac_comp_words "--agent --home --json -h --help" "$cur"
      fi
      ;;
    extensions|ext)
      if [ "$COMP_CWORD" -eq 2 ]; then
        _ac_comp_words "list select install remove info confirm -h --help" "$cur"
      elif [ "$prev" = "--home" ]; then
        _ac_comp_files d "$cur"
      elif [ "$prev" = "--profile" ]; then
        _ac_comp_words "small balanced best" "$cur"
      elif [[ "$cur" == -* ]]; then
        _ac_comp_words "-y --yes --ask --purge --profile --no-network --home --json -h --help" "$cur"
      elif [ "${COMP_WORDS[2]:-}" = "confirm" ]; then
        _ac_comp_words "status reset skip" "$cur"
      else
        _ac_comp_words "repos skills-hub web-browser stealth-browser ml-repo-search mcp-bridge agensi cross-os-ci code-analysis data-and-llms writing-prose" "$cur"
      fi
      ;;
    env)
      if [ "$COMP_CWORD" -eq 2 ]; then
        _ac_comp_words "list edit set reset --home --json -h --help" "$cur"
      elif [ "$prev" = "--home" ]; then
        _ac_comp_files d "$cur"
      elif [[ "$cur" == -* ]]; then
        _ac_comp_words "--browse --default --home --json -h --help" "$cur"
      elif [ "$COMP_CWORD" -eq 3 ]; then
        _ac_comp_words "AGENTIC_CONTEXT_DIR CLAUDE_GLOBAL_DIR APPFORGE_MEMORY_DIR AGENTIC_LOCAL_GUARDS_FILE" "$cur"
      else
        _ac_comp_files f "$cur"
      fi
      ;;
    memory) _agentic_memory_complete 2 ;;
    scan)
      if [[ "$cur" == -* ]]; then _ac_comp_words "--all -h --help" "$cur"; else _ac_comp_files f "$cur"; fi
      ;;
    lint-os)
      if [[ "$cur" == -* ]]; then _ac_comp_words "--shells --completions --json -h --help" "$cur"; else _ac_comp_files f "$cur"; fi
      ;;
    impact)
      if [[ "$cur" == -* ]]; then _ac_comp_words "--json -h --help" "$cur"; else _ac_comp_files f "$cur"; fi
      ;;
    coverage)
      if [ "$prev" = "--json-in" ] || [ "$prev" = "--report" ] || [ "$prev" = "--json-out" ] || [ "$prev" = "--venv" ]; then
        _ac_comp_files f "$cur"
      else
        _ac_comp_words "--json-in --run --cmd --venv --report --json-out --min-miss --top --by-fn --json -h --help" "$cur"
      fi
      ;;
    log)
      if [ "$COMP_CWORD" -eq 2 ]; then
        _ac_comp_words "search section line -h --help" "$cur"
      elif [[ "$cur" == -* ]]; then
        case "${COMP_WORDS[2]:-}" in
          search) _ac_comp_words "-i --ignore-case -C --context --limit --max-chars --json -h --help" "$cur" ;;
          section) _ac_comp_words "--start --end --max-lines -h --help" "$cur" ;;
          line) _ac_comp_words "--field --max-chars -h --help" "$cur" ;;
          *) _ac_comp_words "-h --help" "$cur" ;;
        esac
      else
        _ac_comp_files f "$cur"
      fi
      ;;
    sync-prefs)
      if [ "$prev" = "--global-md" ] || [ "$prev" = "--out" ]; then _ac_comp_files f "$cur"; else _ac_comp_words "--check --write --global-md --out -h --help" "$cur"; fi
      ;;
    build-plugin)
      if [ "$prev" = "--out" ]; then _ac_comp_files d "$cur"; else _ac_comp_words "--out --no-mcp --validate -h --help" "$cur"; fi
      ;;
    install)
      if [ "$prev" = "--home" ]; then
        _ac_comp_files d "$cur"
      elif [ "$prev" = "--extensions" ]; then
        _ac_comp_words "repos skills-hub web-browser stealth-browser ml-repo-search mcp-bridge agensi cross-os-ci code-analysis data-and-llms writing-prose" "$cur"
      else
        _ac_comp_words "--home --antigravity-plugin --with-git-hook -y --yes --defaults --deps-approved --extensions --all-extensions --select-extensions --reconfigure-env --quiet-notes -h --help" "$cur"
      fi
      ;;
    uninstall)
      if [ "$prev" = "--home" ]; then _ac_comp_files d "$cur"; else _ac_comp_words "-y --yes --keep-tools --keep-node-modules --keep-system-deps --home -h --help" "$cur"; fi
      ;;
    completion) _ac_comp_words "zsh bash pwsh" "$cur" ;;
  esac
}

_agentic_memory_standalone_complete() { _agentic_memory_complete 1; }

_agentic_doctor_complete() {
  local cur="${COMP_WORDS[COMP_CWORD]:-}"
  local prev=""
  if [ "$COMP_CWORD" -ge 1 ]; then prev="${COMP_WORDS[COMP_CWORD-1]:-}"; fi
  if [ "$prev" = "--home" ]; then
    _ac_comp_files d "$cur"
  else
    _ac_comp_words "--fix --home --json -h --help" "$cur"
  fi
}

_security_scan_complete() {
  local cur="${COMP_WORDS[COMP_CWORD]:-}"
  if [[ "$cur" == -* ]]; then
    _ac_comp_words "--all -h --help" "$cur"
  else
    _ac_comp_files f "$cur"
  fi
}

_ai_text_detect_complete() {
  local cur="${COMP_WORDS[COMP_CWORD]:-}"
  local prev=""
  if [ "$COMP_CWORD" -ge 1 ]; then prev="${COMP_WORDS[COMP_CWORD-1]:-}"; fi
  if [ "$prev" = "--lang" ]; then
    _ac_comp_words "auto en pl" "$cur"
  elif [[ "$cur" == -* ]]; then
    _ac_comp_words "--json --lang -h --help" "$cur"
  else
    _ac_comp_files f "$cur"
  fi
}

_web_research_complete() {
  local cur="${COMP_WORDS[COMP_CWORD]:-}"
  local prev=""
  if [ "$COMP_CWORD" -ge 1 ]; then prev="${COMP_WORDS[COMP_CWORD-1]:-}"; fi
  if [ "$COMP_CWORD" -eq 1 ]; then
    _ac_comp_words "search fetch --version -h --help" "$cur"
    return 0
  fi
  case "${COMP_WORDS[1]:-}" in
    search) _ac_comp_words "--max --region --json -h --help" "$cur" ;;
    fetch)
      if [ "$prev" = "--html-file" ]; then
        _ac_comp_files f "$cur"
      elif [ "$prev" = "--format" ]; then
        _ac_comp_words "text markdown json" "$cur"
      else
        _ac_comp_words "--max-chars --format --timeout --no-cache --allow-private --html-file --stdin -h --help" "$cur"
      fi
      ;;
  esac
}

complete -F _agentic_context_complete agentic-context
complete -F _agentic_memory_standalone_complete agent-memory
complete -F _agentic_doctor_complete agentic-doctor
complete -F _security_scan_complete security-scan
complete -F _ai_text_detect_complete ai-text-detect
complete -F _web_research_complete web-research
