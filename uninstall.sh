#!/usr/bin/env bash
# macOS / Linux uninstaller for AgenticContext: reverts configs, env/profile, tools, caches, node_modules, and tracked Homebrew packages.
set -euo pipefail

if [ "$(uname -s)" = "Darwin" ]; then
  for p in /opt/homebrew/bin /usr/local/bin; do
    [ -d "$p" ] && case ":$PATH:" in *":$p:"*) ;; *) export PATH="$p:$PATH" ;; esac
  done
fi

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KEEP_SYSTEM_DEPS=0
HOME_OVERRIDE=""
PY_ARGS=("--keep-manifest")

while [ $# -gt 0 ]; do
  case "$1" in
    --keep-system-deps) KEEP_SYSTEM_DEPS=1; shift ;;
    --keep-node-modules|--keep-tools) PY_ARGS+=("$1"); shift ;;
    --home)
      [ $# -ge 2 ] || { echo "--home requires a directory" >&2; exit 2; }
      HOME_OVERRIDE="$2"
      PY_ARGS+=("--home" "$2")
      shift 2
      ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done

TARGET_HOME="${HOME_OVERRIDE:-$HOME}"
MANIFEST="$TARGET_HOME/.local/state/agentic-context/install-manifest.json"
PY_BIN="$(command -v python3 || command -v python)"

SYSTEM_PKGS=()
if [ -f "$MANIFEST" ]; then
  while IFS= read -r pkg; do
    [ -n "$pkg" ] && SYSTEM_PKGS+=("$pkg")
  done < <("$PY_BIN" - "$MANIFEST" <<'PY'
import json, sys
from pathlib import Path
data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
for p in data.get("system_packages", []):
    print(p)
PY
  )
fi

"$PY_BIN" -I "$DIR/uninstall.py" "${PY_ARGS[@]}"

if [ "$(uname -s)" = "Darwin" ] && [ "$KEEP_SYSTEM_DEPS" -eq 0 ] && [ -z "$HOME_OVERRIDE" ] && [ "${#SYSTEM_PKGS[@]}" -gt 0 ] && command -v brew >/dev/null 2>&1; then
  for pkg in "${SYSTEM_PKGS[@]}"; do
    brew list --formula "$pkg" >/dev/null 2>&1 && brew uninstall "$pkg" || true
  done
  brew autoremove || true
fi

if [ -f "$MANIFEST" ]; then
  rm -f "$MANIFEST"
  rmdir "$(dirname "$MANIFEST")" 2>/dev/null || true
fi

echo "Done. Restart open terminals or run 'source ~/.zshrc'. Repo folder preserved at $DIR."
