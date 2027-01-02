#!/usr/bin/env bash
# macOS / Linux setup for AgenticContext: checks missing Core dependencies (with a first-install approval gate),
# clones or updates the repo, and runs install.py. Safe to rerun any time.
set -euo pipefail

if [ "$(uname -s)" = "Darwin" ]; then
  for p in /opt/homebrew/bin /usr/local/bin; do
    [ -d "$p" ] && case ":$PATH:" in *":$p:"*) ;; *) export PATH="$p:$PATH" ;; esac
  done
fi
[ -d "$HOME/.local/share/agentic-context/node/bin" ] && case ":$PATH:" in *":$HOME/.local/share/agentic-context/node/bin:"*) ;; *) export PATH="$HOME/.local/share/agentic-context/node/bin:$PATH" ;; esac
[ -d "$HOME/.local/bin" ] && case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) export PATH="$HOME/.local/bin:$PATH" ;; esac

SRC_PATH="${BASH_SOURCE[0]:-$0}"
SCRIPT_DIR="$(cd "$(dirname "$SRC_PATH")" 2>/dev/null && pwd || pwd)"
INSTALL_ARGS=()
DIR=""
AUTO_YES=0
HAS_HOME=0
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help)
      echo "Usage: bash install.sh [DIR] [--antigravity-plugin] [--with-git-hook] [--defaults] [--deps-approved] [--extensions LIST|--all-extensions|--select-extensions] [--reconfigure-env] [--home DIR]"
      exit 0
      ;;
    --home)
      [ $# -ge 2 ] || { echo "--home requires a directory" >&2; exit 2; }
      HAS_HOME=1
      INSTALL_ARGS+=("$1" "$2")
      shift 2
      ;;
    --home=*)
      HAS_HOME=1
      INSTALL_ARGS+=("$1")
      shift
      ;;
    --extensions)
      [ $# -ge 2 ] || { echo "--extensions requires a comma-separated list" >&2; exit 2; }
      INSTALL_ARGS+=("$1" "$2")
      shift 2
      ;;
    --extensions=*)
      INSTALL_ARGS+=("$1")
      shift
      ;;
    -y|--yes|--defaults|--deps-approved)
      AUTO_YES=1
      INSTALL_ARGS+=("$1")
      shift
      ;;
    --reconfigure-env|--antigravity-plugin|--with-git-hook|--all-extensions|--select-extensions|--quiet-notes)
      INSTALL_ARGS+=("$1")
      shift
      ;;
    -*)
      echo "Unknown option: $1 (run with --help for usage)" >&2
      exit 2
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
OS_NAME="$(uname -s)"
BREW_PY=""

git_ok() { command -v git >/dev/null 2>&1; }
gh_ok() { command -v gh >/dev/null 2>&1; }
py_ok() {
  command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null
}
node_ok() {
  command -v node >/dev/null 2>&1 && node -e 'const [a,b]=process.versions.node.split(".").map(Number); process.exit(a>22||(a===22&&b>=22)?0:1)' 2>/dev/null
}

is_first_install() {
  [ ! -f "$MANIFEST_FILE" ] && return 0
  local py_bin
  py_bin="$(command -v python3 || true)"
  if [ -n "$py_bin" ]; then
    "$py_bin" - "$MANIFEST_FILE" <<'PY'
import json, sys
from pathlib import Path
try:
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    ver = data.get("version")
    raise SystemExit(0 if not (isinstance(ver, str) and ver.strip()) else 1)
except Exception:
    raise SystemExit(0)
PY
    return $?
  fi
  grep -Eq '"version"[[:space:]]*:[[:space:]]*"[^"]+"' "$MANIFEST_FILE" && return 1 || return 0
}

sha256_file() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  else
    shasum -a 256 "$1" | awk '{print $1}'
  fi
}

plan_missing_deps() {
  MISSING_LABELS=()
  MISSING_TOTAL_MB=0
  if [ "$OS_NAME" = "Darwin" ] && ! command -v brew >/dev/null 2>&1; then
    MISSING_LABELS+=("Homebrew package manager                   ~150 MB")
    MISSING_TOTAL_MB=$((MISSING_TOTAL_MB + 150))
  fi
  if ! git_ok; then
    MISSING_LABELS+=("git                                        ~25 MB")
    MISSING_TOTAL_MB=$((MISSING_TOTAL_MB + 25))
  fi
  if ! gh_ok; then
    MISSING_LABELS+=("GitHub CLI (gh)                            ~15 MB")
    MISSING_TOTAL_MB=$((MISSING_TOTAL_MB + 15))
  fi
  if ! py_ok; then
    MISSING_LABELS+=("Python 3.10+                               ~45 MB")
    MISSING_TOTAL_MB=$((MISSING_TOTAL_MB + 45))
  fi
  if ! node_ok; then
    MISSING_LABELS+=("Node.js 22.22+ (LTS)                       ~35 MB")
    MISSING_TOTAL_MB=$((MISSING_TOTAL_MB + 35))
  fi
  if [ ! -f "$DIR/node_modules/.lock-sha256" ]; then
    MISSING_LABELS+=("npm tools (rulesync, tsserver, pyright)    ~85 MB")
    MISSING_TOTAL_MB=$((MISSING_TOTAL_MB + 85))
  fi
  if ! command -v rtk >/dev/null 2>&1 && [ ! -f "$HOME/.local/bin/rtk" ]; then
    MISSING_LABELS+=("rtk                                        ~6 MB")
    MISSING_TOTAL_MB=$((MISSING_TOTAL_MB + 6))
  fi
  if ! command -v trivy >/dev/null 2>&1 && [ ! -f "$HOME/.local/bin/trivy" ]; then
    MISSING_LABELS+=("trivy                                      ~45 MB")
    MISSING_TOTAL_MB=$((MISSING_TOTAL_MB + 45))
  fi
  if ! command -v opengrep >/dev/null 2>&1 && [ ! -f "$HOME/.local/bin/opengrep" ]; then
    MISSING_LABELS+=("opengrep                                   ~55 MB")
    MISSING_TOTAL_MB=$((MISSING_TOTAL_MB + 55))
  fi
  if ! command -v mcpls >/dev/null 2>&1 && [ ! -f "$HOME/.local/bin/mcpls" ]; then
    MISSING_LABELS+=("mcpls                                      ~12 MB")
    MISSING_TOTAL_MB=$((MISSING_TOTAL_MB + 12))
  fi
  if [ ! -f "$HOME/.cache/agentic-context/opengrep-rules/.commit" ]; then
    MISSING_LABELS+=("opengrep-rules YAML bundle                 ~10 MB")
    MISSING_TOTAL_MB=$((MISSING_TOTAL_MB + 10))
  fi
}

print_missing_deps() {
  echo "Missing Core dependencies to install:"
  local line
  for line in "${MISSING_LABELS[@]}"; do
    echo "  - $line"
  done
  echo "Total estimated download: ~${MISSING_TOTAL_MB} MB"
}

brew_pick_supported() {
  local py_bin="${BREW_PY:-$(command -v python3 || true)}"
  if [ -z "$py_bin" ] || ! "$py_bin" -c 'import sys' >/dev/null 2>&1; then
    echo "$1"
    return 0
  fi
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
  if [ -z "$py_bin" ] || ! "$py_bin" -c 'import sys' >/dev/null 2>&1; then
    return 0
  fi
  mkdir -p "$(dirname "$MANIFEST_FILE")"
  "$py_bin" - "$MANIFEST_FILE" "$pkg" <<'PY'
import json, sys
from pathlib import Path
p, pkg = Path(sys.argv[1]), sys.argv[2]
try:
    data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
except Exception:
    data = {}
if not isinstance(data, dict):
    data = {}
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
  hash -r 2>/dev/null || true
  if [[ "$pkg" == *@* ]]; then
    local prefix
    prefix="$(brew --prefix "$pkg" 2>/dev/null || true)"
    for sub in bin libexec/bin; do
      [ -d "$prefix/$sub" ] && case ":$PATH:" in *":$prefix/$sub:"*) ;; *) export PATH="$prefix/$sub:$PATH" ;; esac
    done
    hash -r 2>/dev/null || true
  fi
  BREW_PY="$(command -v python3 || true)"
  record_system_pkg "$pkg"
}

install_linux_pkg() {
  local pkg="$1"
  local sudo_cmd=""
  if [ "$(id -u)" -ne 0 ] && command -v sudo >/dev/null 2>&1; then
    sudo_cmd="sudo"
  fi
  if command -v apt-get >/dev/null 2>&1; then
    if [ "$pkg" = "python3" ]; then
      $sudo_cmd apt-get update -qq && $sudo_cmd env DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-venv
    else
      $sudo_cmd apt-get update -qq && $sudo_cmd env DEBIAN_FRONTEND=noninteractive apt-get install -y "$pkg"
    fi
  elif command -v dnf >/dev/null 2>&1; then
    $sudo_cmd dnf install -y "$pkg"
  elif command -v pacman >/dev/null 2>&1; then
    $sudo_cmd pacman -S --needed --noconfirm "$pkg"
  elif command -v zypper >/dev/null 2>&1; then
    $sudo_cmd zypper --non-interactive install "$pkg"
  else
    return 1
  fi
  hash -r 2>/dev/null || true
  record_system_pkg "$pkg"
}

install_linux_gh_rootless() {
  local arch raw_arch tag asset url tmpdir expected actual
  raw_arch="$(uname -m)"
  case "$raw_arch" in
    x86_64|amd64) arch="amd64" ;;
    aarch64|arm64) arch="arm64" ;;
    *) echo "Unsupported Linux arch for gh tarball: $raw_arch" >&2; return 1 ;;
  esac
  tmpdir="$(mktemp -d)" || return 1
  curl -fsSL https://api.github.com/repos/cli/cli/releases/latest -o "$tmpdir/gh-release.json" || { rm -rf "$tmpdir"; return 1; }
  tag="$(grep -m1 '"tag_name"' "$tmpdir/gh-release.json" | sed -E 's/.*"tag_name"[[:space:]]*:[[:space:]]*"([^"]+)".*/\1/' || true)"
  [ -n "$tag" ] || { rm -rf "$tmpdir"; return 1; }
  local ver="${tag#v}"
  asset="gh_${ver}_linux_${arch}.tar.gz"
  url="https://github.com/cli/cli/releases/download/${tag}/${asset}"
  curl -fsSL "$url" -o "$tmpdir/$asset" || { rm -rf "$tmpdir"; return 1; }
  curl -fsSL "https://github.com/cli/cli/releases/download/${tag}/gh_${ver}_checksums.txt" -o "$tmpdir/checksums.txt" || { rm -rf "$tmpdir"; return 1; }
  expected="$(grep "  ${asset}$" "$tmpdir/checksums.txt" | awk '{print $1}' || true)"
  actual="$(sha256_file "$tmpdir/$asset")" || { rm -rf "$tmpdir"; return 1; }
  if [ -z "$expected" ] || [ "$actual" != "$expected" ]; then
    echo "gh checksum mismatch!" >&2
    rm -rf "$tmpdir"
    return 1
  fi
  tar -xzf "$tmpdir/$asset" -C "$tmpdir" || { rm -rf "$tmpdir"; return 1; }
  mkdir -p "$HOME/.local/bin" || { rm -rf "$tmpdir"; return 1; }
  install -m 0755 "$tmpdir/gh_${ver}_linux_${arch}/bin/gh" "$HOME/.local/bin/gh" || { rm -rf "$tmpdir"; return 1; }
  rm -rf "$tmpdir"
  export PATH="$HOME/.local/bin:$PATH"
  hash -r 2>/dev/null || true
}

install_linux_node_rootless() {
  local arch raw_arch line asset expected actual tmpdir dest
  raw_arch="$(uname -m)"
  case "$raw_arch" in
    x86_64|amd64) arch="x64" ;;
    aarch64|arm64) arch="arm64" ;;
    *) echo "Unsupported Linux arch for Node tarball: $raw_arch" >&2; return 1 ;;
  esac
  tmpdir="$(mktemp -d)" || return 1
  curl -fsSL "https://nodejs.org/dist/latest-v24.x/SHASUMS256.txt" -o "$tmpdir/SHASUMS256.txt" || { rm -rf "$tmpdir"; return 1; }
  line="$(grep -m1 "linux-${arch}\.tar\.xz$" "$tmpdir/SHASUMS256.txt" || true)"
  [ -n "$line" ] || { rm -rf "$tmpdir"; return 1; }
  expected="$(echo "$line" | awk '{print $1}')"
  asset="$(echo "$line" | awk '{print $2}')"
  curl -fsSL "https://nodejs.org/dist/latest-v24.x/${asset}" -o "$tmpdir/$asset" || { rm -rf "$tmpdir"; return 1; }
  actual="$(sha256_file "$tmpdir/$asset")" || { rm -rf "$tmpdir"; return 1; }
  if [ "$actual" != "$expected" ]; then
    echo "Node.js checksum mismatch!" >&2
    rm -rf "$tmpdir"
    return 1
  fi
  dest="$HOME/.local/share/agentic-context/node"
  rm -rf "$dest"
  mkdir -p "$dest" || { rm -rf "$tmpdir"; return 1; }
  tar -xJf "$tmpdir/$asset" -C "$dest" --strip-components=1 || { rm -rf "$tmpdir"; return 1; }
  rm -rf "$tmpdir"
  export PATH="$dest/bin:$PATH"
  hash -r 2>/dev/null || true
}

FIRST_INSTALL=0
if [ "$HAS_HOME" -eq 0 ] && is_first_install; then
  FIRST_INSTALL=1
fi
MISSING_LABELS=()
MISSING_TOTAL_MB=0

if [ "$HAS_HOME" -eq 0 ]; then
  plan_missing_deps
  if [ "$MISSING_TOTAL_MB" -gt 0 ]; then
    if [ "$FIRST_INSTALL" -eq 1 ]; then
      print_missing_deps
      if [ "$AUTO_YES" -eq 0 ] && [ "${AGENTIC_CONTEXT_AUTO_INSTALL:-0}" != "1" ]; then
        if [ -t 0 ]; then
          printf "Proceed with installation? [y/N]: "
          read -r REPLY || REPLY=""
        elif ( : </dev/tty ) 2>/dev/null; then
          printf "Proceed with installation? [y/N]: " >/dev/tty
          read -r REPLY </dev/tty || REPLY=""
        else
          echo "Non-interactive first install requires --yes / --defaults / --deps-approved." >&2
          exit 1
        fi
        case "$REPLY" in
          y|Y|yes|YES) ;;
          *) echo "Installation aborted."; exit 1 ;;
        esac
      fi
      INSTALL_ARGS+=("--deps-approved")
    else
      echo "Installing missing/new Core dependency(s) without prompting (${#MISSING_LABELS[@]} item(s), ~${MISSING_TOTAL_MB} MB)."
    fi
  fi

  if [ "$OS_NAME" = "Darwin" ]; then
    if ! command -v brew >/dev/null 2>&1; then
      echo "Installing Homebrew..."
      /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
      for p in /opt/homebrew/bin /usr/local/bin; do
        [ -d "$p" ] && case ":$PATH:" in *":$p:"*) ;; *) export PATH="$p:$PATH" ;; esac
      done
    fi
    brew_ensure_pkg git_ok git
    brew_ensure_pkg gh_ok gh
    brew_ensure_pkg py_ok python python@3.14
    brew_ensure_pkg node_ok node node@24
  else
    if ! git_ok; then
      install_linux_pkg git || { echo "Failed to install git; install git manually and rerun." >&2; exit 1; }
    fi
    if ! py_ok; then
      install_linux_pkg python3 || { echo "Failed to install Python 3.10+; install it manually and rerun." >&2; exit 1; }
      py_ok || { echo "Installed python3 is older than 3.10; upgrade Python and rerun." >&2; exit 1; }
    fi
    if ! gh_ok; then
      install_linux_pkg gh || install_linux_gh_rootless || { echo "Failed to install gh; install GitHub CLI and rerun." >&2; exit 1; }
    fi
    if ! node_ok; then
      install_linux_node_rootless || { echo "Failed to install Node.js 24 LTS; install Node 22.22+ and rerun." >&2; exit 1; }
    fi
  fi

  if ! gh auth status >/dev/null 2>&1; then
    if [ -t 0 ] && [ "$AUTO_YES" -eq 0 ] && [ "${AGENTIC_CONTEXT_AUTO_INSTALL:-0}" != "1" ]; then
      gh auth login -w -p https || echo "note: continuing without gh login (some GitHub features require auth)."
    fi
  fi

  if [ -d "$DIR/.git" ]; then
    git -C "$DIR" pull --ff-only
  elif gh auth status >/dev/null 2>&1; then
    gh repo clone MateuszM02/AgenticContext "$DIR"
  else
    git clone https://github.com/MateuszM02/AgenticContext.git "$DIR"
  fi
fi

python3 -I "$DIR/install.py" ${INSTALL_ARGS[@]+"${INSTALL_ARGS[@]}"}
