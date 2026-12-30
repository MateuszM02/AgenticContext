#!/usr/bin/env bash
# AgenticContext uninstaller for macOS and Linux. Reverses install.sh.
#
#   bash AgenticContext/uninstall.sh
#   agentic-context uninstall
#
# Always removes AgenticContext configs, rules, skills, subagents, hooks, completions, launchers, and caches.
# Asks first (Enter = yes) before removing shared CLI tools (rtk, trivy, opengrep, mcpls, codebase-memory-mcp,
# web-research, and optional CLIs) and before uninstalling tracked Homebrew packages.
# Never deletes your user-owned MCP servers/hooks, shared memory store, Antigravity Marketplace plugins, or this folder.
#
# Options:
#   -y, --yes               answer yes to every confirmation prompt
#   --keep-tools            keep shared CLI tools and optional CLIs
#   --keep-node-modules     keep repo node_modules/
#   --keep-system-deps      keep Homebrew packages recorded in install-manifest.json
#   --home DIR              operate on DIR instead of $HOME (for tests; non-interactive)
#   -h, --help              show this help message and exit
#
# Environment variables:
#   AGENTIC_CONTEXT_AUTO_UNINSTALL=1   answer yes to every question (remove everything managed)
set -euo pipefail

if [ "$(uname -s)" = "Darwin" ]; then
  for p in /opt/homebrew/bin /usr/local/bin; do
    [ -d "$p" ] && case ":$PATH:" in *":$p:"*) ;; *) export PATH="$p:$PATH" ;; esac
  done
fi

SRC_PATH="${BASH_SOURCE[0]:-$0}"
DIR="$(cd "$(dirname "$SRC_PATH")" && pwd)"
KEEP_SYSTEM_DEPS=0
EXPLICIT_KEEP_TOOLS=0
AUTO_YES=0
HOME_OVERRIDE=""
PY_ARGS=("--keep-manifest")

usage() {
  cat <<'EOF'
Usage: uninstall.sh [options]

Always removes AgenticContext configs, hooks, rules, skills, subagents, completions, launchers, and caches.
Prompts (Enter = yes) before removing shared CLI tools or tracked Homebrew packages.

Options:
  -y, --yes               answer yes to every prompt
  --keep-tools            keep shared CLI tools (rtk, trivy, opengrep, mcpls, codebase-memory-mcp, web-research)
  --keep-node-modules     keep repo node_modules/
  --keep-system-deps      keep Homebrew packages recorded in install-manifest.json
  --home DIR              operate on DIR instead of $HOME (non-interactive test mode)
  -h, --help              show this help message and exit

Environment:
  AGENTIC_CONTEXT_AUTO_UNINSTALL=1   answer yes to every prompt automatically
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    -y|--yes) AUTO_YES=1; shift ;;
    --keep-system-deps) KEEP_SYSTEM_DEPS=1; shift ;;
    --keep-tools) EXPLICIT_KEEP_TOOLS=1; PY_ARGS+=("--keep-tools"); shift ;;
    --keep-node-modules) PY_ARGS+=("$1"); shift ;;
    --home)
      [ $# -ge 2 ] || { echo "--home requires a directory" >&2; exit 2; }
      HOME_OVERRIDE="$2"
      PY_ARGS+=("--home" "$2")
      shift 2
      ;;
    --home=*)
      HOME_OVERRIDE="${1#--home=}"
      PY_ARGS+=("$1")
      shift
      ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done

confirm() {
  local question="$1"
  if [ "$AUTO_YES" -eq 1 ] || [ "${AGENTIC_CONTEXT_AUTO_UNINSTALL:-0}" = "1" ]; then
    echo "$question yes (automatic)"
    return 0
  fi
  local source_tty=""
  if [ -t 0 ]; then
    source_tty=""
  elif (: </dev/tty) 2>/dev/null; then
    source_tty="/dev/tty"
  else
    return 1
  fi
  printf '%s [Y/n] ' "$question"
  local answer=""
  if [ -z "$source_tty" ]; then
    read -r answer || return 1
  else
    read -r answer <"$source_tty" || return 1
  fi
  case "$answer" in n|N|no|NO|No) return 1 ;; *) return 0 ;; esac
}

TARGET_HOME="${HOME_OVERRIDE:-$HOME}"
MANIFEST="$TARGET_HOME/.local/state/agentic-context/install-manifest.json"
if command -v python3 >/dev/null 2>&1 && python3 --version >/dev/null 2>&1; then
  PY_BIN="$(command -v python3)"
else
  PY_BIN="$(command -v python)"
fi

SYSTEM_PKGS=()
if [ -f "$MANIFEST" ]; then
  while IFS= read -r pkg; do
    [ -n "$pkg" ] && SYSTEM_PKGS+=("$pkg")
  done < <("$PY_BIN" - "$MANIFEST" <<'PY'
import json, sys
from pathlib import Path
try:
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
except (OSError, ValueError) as exc:
    print(f"warning: ignoring corrupt install manifest ({exc})", file=sys.stderr)
    data = {}
if isinstance(data, dict):
    for p in data.get("system_packages", []) or []:
        print(p)
PY
  )
fi

echo "Uninstalling AgenticContext..."

if [ -z "$HOME_OVERRIDE" ] && [ "$EXPLICIT_KEEP_TOOLS" -eq 0 ]; then
  if ! confirm "Remove shared CLI tools installed by AgenticContext (rtk, trivy, opengrep, mcpls, codebase-memory-mcp, web-research, optional CLIs)?"; then
    PY_ARGS+=("--keep-tools")
    echo "Kept shared CLI tools."
  fi
fi

"$PY_BIN" -I "$DIR/uninstall.py" "${PY_ARGS[@]}"

if [ "$(uname -s)" = "Darwin" ] && [ "$KEEP_SYSTEM_DEPS" -eq 0 ] && [ -z "$HOME_OVERRIDE" ] && [ "${#SYSTEM_PKGS[@]}" -gt 0 ] && command -v brew >/dev/null 2>&1; then
  if confirm "Uninstall tracked Homebrew packages (${SYSTEM_PKGS[*]})?"; then
    for pkg in "${SYSTEM_PKGS[@]}"; do
      brew list --formula "$pkg" >/dev/null 2>&1 && brew uninstall "$pkg" || true
    done
    brew autoremove || true
  else
    echo "Kept Homebrew packages: ${SYSTEM_PKGS[*]}"
  fi
fi

if [ -f "$MANIFEST" ]; then
  rm -f "$MANIFEST"
  rmdir "$(dirname "$MANIFEST")" 2>/dev/null || true
fi

echo
echo "Done. Restart open terminals (or run 'source ~/.zshrc') and coding agents."
echo "Preserved: user-owned MCP servers/hooks, shared memory store, Antigravity Marketplace plugins, and $DIR."
