"""Installs claude-global for the current user. Safe to rerun after `git pull`.

1. Regenerates the memory-archive skill from memory-engine/store.
2. Sets CLAUDE_GLOBAL_DIR and APPFORGE_MEMORY_DIR (user environment and Claude Code settings).
3. Installs RTK (Apache-2.0 edition) and the npm language servers if missing.
4. Runs rulesync, which writes rules, skills, MCP servers and hooks for every target in rulesync.jsonc.
5. Merges claude/settings.json into ~/.claude/settings.json and installs the Claude Code plugins it enables.

`--home DIR` writes the config into DIR instead of the real home and skips steps 2-3 and plugin installs (for tests).
Needs Node 22.22+, Python 3.10+, git and, for RTK, a signed-in GitHub CLI; install.ps1 sets these up on Windows.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent
RULESYNC = "rulesync@43.7.0"
RTK = ("rtk-ai/rtk", "v1.1.0", "rtk-oss-x86_64-pc-windows-msvc.zip")
NPM_GLOBALS = {"typescript-language-server": "5", "typescript": "5", "pyright": "1"}  # tsls 6 needs Node 22.22+ and TS 7 has no tsserver


def run(*cmd, **kw):
    exe = shutil.which(cmd[0]) or sys.exit(f"{cmd[0]} not found on PATH; run install.ps1 first")
    return subprocess.run([exe, *cmd[1:]], check=True, **kw)


def out(*cmd):
    return run(*cmd, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def set_user_env(name, value):
    os.environ[name] = value
    if os.name == "nt":
        run("powershell", "-NoProfile", "-Command", f"[Environment]::SetEnvironmentVariable('{name}', '{value}', 'User')")
    else:
        print(f"note: add `export {name}=\"{value}\"` to your shell profile")


def ensure_rtk():
    if shutil.which("rtk"):
        return
    if os.name != "nt":
        return print("note: install RTK with: curl -fsSL https://raw.githubusercontent.com/rtk-ai/rtk/master/install.sh | RTK_EDITION=oss sh")
    repo, tag, asset = RTK
    bin_dir = Path.home() / ".local" / "bin"
    with tempfile.TemporaryDirectory() as d:
        run("gh", "release", "download", tag, "-R", repo, "-p", asset, "-p", "checksums.txt", "-D", d)
        digest = hashlib.sha256((Path(d) / asset).read_bytes()).hexdigest()
        if f"{digest}  {asset}" not in (Path(d) / "checksums.txt").read_text():
            sys.exit(f"RTK checksum mismatch for {asset}")
        bin_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(Path(d) / asset) as z:
            (bin_dir / "rtk.exe").write_bytes(z.read("rtk.exe"))
    run("powershell", "-NoProfile", "-Command",
        f"$p=[Environment]::GetEnvironmentVariable('Path','User'); if (($p -split ';') -notcontains '{bin_dir}') "
        f"{{[Environment]::SetEnvironmentVariable('Path', ($p.TrimEnd(';') + ';{bin_dir}'), 'User')}}")
    os.environ["PATH"] += os.pathsep + str(bin_dir)
    print(f"installed RTK {tag} to {bin_dir}")


def ensure_npm_globals():
    have = json.loads(out("npm", "ls", "-g", "--depth=0", "--json") or "{}").get("dependencies", {})
    missing = [f"{n}@{v}" for n, v in NPM_GLOBALS.items() if not have.get(n, {}).get("version", "").startswith(v + ".")]
    if missing:
        run("npm", "install", "-g", *missing)


def rulesync_generate(home):
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    run("npx", "-y", RULESYNC, "generate", cwd=REPO, env=env)


def merge(base, extra):
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            merge(base[k], v)
        elif isinstance(v, list) and isinstance(base.get(k), list):
            base[k] += [x for x in v if x not in base[k]]
        else:
            base[k] = v
    return base


def merge_claude_settings(home):
    path = home / ".claude" / "settings.json"
    current = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    extra = json.loads((REPO / "claude" / "settings.json").read_text(encoding="utf-8"))
    extra.setdefault("env", {})["CLAUDE_GLOBAL_DIR"] = REPO.as_posix()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(merge(current, extra), indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return [p for p, on in extra.get("enabledPlugins", {}).items() if on]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--home", type=Path, help="write config into this folder instead of the real home (tests)")
    args = ap.parse_args()
    home = (args.home or Path.home()).resolve()

    sys.path.insert(0, str(REPO / "scripts"))
    import build_archive
    build_archive.main()
    if not args.home:
        set_user_env("CLAUDE_GLOBAL_DIR", str(REPO))
        set_user_env("APPFORGE_MEMORY_DIR", str(REPO / "memory-engine" / "store"))
        ensure_rtk()
        ensure_npm_globals()
    rulesync_generate(home)
    plugins = merge_claude_settings(home)
    if not args.home and shutil.which("claude"):
        installed = out("claude", "plugin", "list")
        for p in plugins:
            if p not in installed:
                run("claude", "plugin", "install", p)
    print("\nDone. Restart Claude Code and other agents so they pick up the changes.")
    print("First time on this machine: run /mcp in Claude Code and sign in to agensi.")


if __name__ == "__main__":
    main()
