# Bash completion for agentic-context, agent-memory, agentic-doctor, and security-scan
_agentic_memory_complete() {
  local sub_idx="$1"
  local cur="${COMP_WORDS[COMP_CWORD]}"
  local prev="${COMP_WORDS[COMP_CWORD-1]}"
  local sub="${COMP_WORDS[$sub_idx]}"
  local cmds="list recall read write update feedback forget stats consolidate sync reindex"

  if [ "$COMP_CWORD" -eq "$sub_idx" ]; then
    COMPREPLY=( $(compgen -W "$cmds --store -h --help" -- "$cur") )
    return 0
  fi

  case "$prev" in
    --store) COMPREPLY=( $(compgen -d -- "$cur") ); return 0 ;;
    --scope) COMPREPLY=( $(compgen -W "all global project" -- "$cur") ); return 0 ;;
    --kind) COMPREPLY=( $(compgen -W "fact decision gotcha preference convention architecture" -- "$cur") ); return 0 ;;
    --pinned) COMPREPLY=( $(compgen -W "true false" -- "$cur") ); return 0 ;;
  esac

  case "$sub" in
    list|recall) COMPREPLY=( $(compgen -W "--scope --project --limit --json --store" -- "$cur") ) ;;
    read|stats|sync) COMPREPLY=( $(compgen -W "--json --store" -- "$cur") ) ;;
    write) COMPREPLY=( $(compgen -W "--kind --title --body --tags --scope --project --pinned --force --store" -- "$cur") ) ;;
    update) COMPREPLY=( $(compgen -W "--title --body --tags --kind --pinned --store" -- "$cur") ) ;;
    feedback) COMPREPLY=( $(compgen -W "--helpful --wrong --store" -- "$cur") ) ;;
    consolidate) COMPREPLY=( $(compgen -W "--max-entries --max-mb --json --store" -- "$cur") ) ;;
    forget|reindex) COMPREPLY=( $(compgen -W "--store" -- "$cur") ) ;;
  esac
}

_agentic_context_complete() {
  local cur prev cmd
  cur="${COMP_WORDS[COMP_CWORD]}"
  prev="${COMP_WORDS[COMP_CWORD-1]}"
  cmd="${COMP_WORDS[1]}"
  local cmds="help version update status doctor memory scan sync-prefs build-plugin install uninstall completion"

  if [ "$COMP_CWORD" -eq 1 ]; then
    COMPREPLY=( $(compgen -W "$cmds -h --help --version" -- "$cur") )
    return 0
  fi

  case "$cmd" in
    update) COMPREPLY=( $(compgen -W "--dry-run --force --antigravity-plugin --with-git-hook" -- "$cur") ) ;;
    version|status) COMPREPLY=( $(compgen -W "--json" -- "$cur") ) ;;
    doctor)
      if [ "$prev" = "--home" ]; then COMPREPLY=( $(compgen -d -- "$cur") ); else COMPREPLY=( $(compgen -W "--fix --home --json" -- "$cur") ); fi
      ;;
    memory) _agentic_memory_complete 2 ;;
    scan)
      if [[ "$cur" == -* ]]; then COMPREPLY=( $(compgen -W "--all" -- "$cur") ); else COMPREPLY=( $(compgen -f -- "$cur") ); fi
      ;;
    sync-prefs) COMPREPLY=( $(compgen -W "--check --write" -- "$cur") ) ;;
    build-plugin)
      if [ "$prev" = "--out" ]; then COMPREPLY=( $(compgen -d -- "$cur") ); else COMPREPLY=( $(compgen -W "--out --no-mcp --validate" -- "$cur") ); fi
      ;;
    install)
      if [ "$prev" = "--home" ]; then COMPREPLY=( $(compgen -d -- "$cur") ); else COMPREPLY=( $(compgen -W "--home --antigravity-plugin --with-git-hook" -- "$cur") ); fi
      ;;
    uninstall)
      if [ "$prev" = "--home" ]; then COMPREPLY=( $(compgen -d -- "$cur") ); else COMPREPLY=( $(compgen -W "-y --yes --keep-tools --keep-node-modules --keep-system-deps --home -h --help" -- "$cur") ); fi
      ;;
    completion) COMPREPLY=( $(compgen -W "zsh bash pwsh" -- "$cur") ) ;;
  esac
}

_agentic_memory_standalone_complete() { _agentic_memory_complete 1; }

_agentic_doctor_complete() {
  local cur="${COMP_WORDS[COMP_CWORD]}"
  local prev="${COMP_WORDS[COMP_CWORD-1]}"
  if [ "$prev" = "--home" ]; then
    COMPREPLY=( $(compgen -d -- "$cur") )
  else
    COMPREPLY=( $(compgen -W "--fix --home --json -h --help" -- "$cur") )
  fi
}

_security_scan_complete() {
  local cur="${COMP_WORDS[COMP_CWORD]}"
  if [[ "$cur" == -* ]]; then
    COMPREPLY=( $(compgen -W "--all -h --help" -- "$cur") )
  else
    COMPREPLY=( $(compgen -f -- "$cur") )
  fi
}

complete -F _agentic_context_complete agentic-context
complete -F _agentic_memory_standalone_complete agent-memory
complete -F _agentic_doctor_complete agentic-doctor
complete -F _security_scan_complete security-scan
