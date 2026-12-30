#!/usr/bin/env bash
# macOS / Linux setup for AgenticContext: installs missing non-deprecated tools, clones or updates the repo, runs install.py.
# Rerun any time; it pulls the repo and reapplies everything.
set -euo pipefail

if [ "$(uname -s)" = "Darwin" ]; then
  for p in /opt/homebrew/bin /usr/local/bin; do
    [ -d "$p" ] && case ":$PATH:" in *":$p:"*) ;; *) export PATH="$p:$PATH" ;; esac
  done
fi

SRC_PATH="${BASH_SOURCE[0]:-$0}"
SCRIPT_DIR="$(cd "$(dirname "$SRC_PATH")" 2>/dev/null && pwd || pwd)"
INSTALL_ARGS=()
DIR=""
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help)
      echo "Usage: bash install.sh [DIR] [--antigravity-plugin] [--with-git-hook] [--defaults] [--reconfigure-env] [--home DIR]"
      exit 0
      ;;
    --home)
      [ $# -ge 2 ] || { echo "--home requires a directory" >&2; exit 2; }
      INSTALL_ARGS+=("$1" "$2")
      shift 2
      ;;
    --home=*)
      INSTALL_ARGS+=("$1")
      shift
      ;;
    -y|--yes|--defaults|--reconfigure-env|--antigravity-plugin|--with-git-hook|-*)
      INSTALL_ARGS+=("$1")
      shift
      ;;
    *)
      if [ -z "$DIR" ]; then DIR="$1"; else INSTALL_ARGS+=("$1"); fi
      shift
      ;;
  esac
done
if [ -z "$DIR" ]; then
  if [ -d "$SCRIPT_DIR/.git" ] && [ -f "$SCRIPT_DIR/install.py" ]; then
    DIR="$SCRIPT_DIR"
  else
    DIR="$HOME/AgenticContext"
  fi
fi

MANIFEST_FILE="$HOME/.local/state/agentic-context/install-manifest.json"
BREW_PY=""

git_ok() { command -v git >/dev/null 2>&1; }
gh_ok() { command -v gh >/dev/null 2>&1; }
py_ok() {
  command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null
}
node_ok() {
  command -v node >/dev/null 2>&1 && node -e 'const [a,b]=process.versions.node.split(".").map(Number); process.exit(a>22||(a===22&&b>=22)?0:1)' 2>/dev/null
}

brew_pick_supported() {
  local py_bin="${BREW_PY:-$(command -v python3 || true)}"
  [ -n "$py_bin" ] || { echo "$1"; return 0; }
  HOMEBREW_NO_ENV_HINTS=1 "$py_bin" - "$@" <<'PY'
import json, subprocess, sys
for cand in sys.argv[1:]:
    try:
        deps = subprocess.check_output(["brew", "deps", "--union", cand], text=True, stderr=subprocess.DEVNULL).split()
        names = sorted(set([cand, *deps]))
        data = json.loads(subprocess.check_output(["brew", "info", "--json=v2", *names], text=True, stderr=subprocess.DEVNULL))["formulae"]
        if any(f.get("deprecated") or f.get("disabled") for f in data):
            continue
        print(cand)
        sys.exit(0)
    except Exception:
        continue
sys.exit(1)
PY
}

record_system_pkg() {
  local pkg="$1"
  local py_bin="${BREW_PY:-$(command -v python3 || true)}"
  [ -n "$py_bin" ] || return 0
  mkdir -p "$(dirname "$MANIFEST_FILE")"
  "$py_bin" - "$MANIFEST_FILE" "$pkg" <<'PY'
import json, sys
from pathlib import Path
p, pkg = Path(sys.argv[1]), sys.argv[2]
data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
pkgs = data.get("system_packages", [])
if pkg not in pkgs:
    pkgs.append(pkg)
data["system_packages"] = pkgs
p.write_bytes((json.dumps(data, indent=2) + "\n").encode("utf-8"))
PY
}

brew_ensure_pkg() {
  local check_fn="$1"; shift
  if "$check_fn"; then
    return 0
  fi
  local pkg
  pkg="$(brew_pick_supported "$@")" || { echo "No non-deprecated Homebrew formula found among: $*" >&2; exit 1; }
  brew install "$pkg"
  if [[ "$pkg" == *@* ]]; then
    local prefix
    prefix="$(brew --prefix "$pkg" 2>/dev/null || true)"
    for sub in bin libexec/bin; do
      [ -d "$prefix/$sub" ] && case ":$PATH:" in *":$prefix/$sub:"*) ;; *) export PATH="$prefix/$sub:$PATH" ;; esac
    done
  fi
  BREW_PY="$(command -v python3 || true)"
  record_system_pkg "$pkg"
}

if [ "$(uname -s)" = "Darwin" ]; then
  if ! command -v brew >/dev/null 2>&1; then
    echo "Homebrew is required on macOS: https://brew.sh" >&2
    exit 1
  fi
  brew_ensure_pkg git_ok git
  brew_ensure_pkg gh_ok gh
  brew_ensure_pkg py_ok python python@3.14
  brew_ensure_pkg node_ok node node@24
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

python3 -I "$DIR/install.py" ${INSTALL_ARGS[@]+"${INSTALL_ARGS[@]}"}
