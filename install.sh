#!/usr/bin/env bash
# macOS / Linux setup for AgenticContext: installs missing tools (Homebrew on macOS), clones or updates the repo, runs install.py.
# Rerun any time; it pulls the repo and reapplies everything.
set -euo pipefail

if [ "$(uname -s)" = "Darwin" ]; then
  for p in /opt/homebrew/bin /usr/local/bin; do
    [ -d "$p" ] && case ":$PATH:" in *":$p:"*) ;; *) export PATH="$p:$PATH" ;; esac
  done
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -n "${1:-}" ]; then
  DIR="$1"
elif [ -d "$SCRIPT_DIR/.git" ]; then
  DIR="$SCRIPT_DIR"
else
  DIR="$HOME/AgenticContext"
fi

py_ok() {
  command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null
}

node_ok() {
  command -v node >/dev/null 2>&1 && node -e 'const [a,b]=process.versions.node.split(".").map(Number); process.exit(a>22||(a===22&&b>=22)?0:1)' 2>/dev/null
}

if [ "$(uname -s)" = "Darwin" ]; then
  if ! command -v brew >/dev/null 2>&1; then
    echo "Homebrew is required on macOS: https://brew.sh" >&2
    exit 1
  fi
  command -v git >/dev/null 2>&1 || brew install git
  command -v gh >/dev/null 2>&1 || brew install gh
  py_ok || brew install python@3.13
  node_ok || brew install node@22
  for keg_bin in "$(brew --prefix python@3.13 2>/dev/null)/libexec/bin" "$(brew --prefix node@22 2>/dev/null)/bin"; do
    [ -d "$keg_bin" ] && case ":$PATH:" in *":$keg_bin:"*) ;; *) export PATH="$keg_bin:$PATH" ;; esac
  done
else
  for cmd in git gh python3 node; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
      echo "$cmd is required on PATH; install git, gh, Python 3.10+, and Node 22.22+ then rerun." >&2
      exit 1
    fi
  done
fi

gh auth status >/dev/null 2>&1 || gh auth login -w -p https

if [ -d "$DIR/.git" ]; then
  git -C "$DIR" pull --ff-only
else
  gh repo clone MateuszM02/AgenticContext "$DIR"
fi

python3 -I "$DIR/install.py"
