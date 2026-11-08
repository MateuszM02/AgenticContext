"""Installs claude-global for the current user. Safe to rerun after `git pull`.

1. Regenerates the memory-archive skill from memory-engine/store.
2. Installs the pinned npm tools (package-lock.json) into node_modules/.
3. Sets CLAUDE_GLOBAL_DIR and APPFORGE_MEMORY_DIR (user environment and Claude Code settings), installs RTK and puts
   launchers for the two language servers in ~/.local/bin.
4. Runs rulesync, which writes rules, skills, MCP servers and hooks for every target in rulesync.jsonc.
5. Merges claude/settings.json into ~/.claude/settings.json and installs the Claude Code plugins it enables.

If npm or the RTK release can't be fetched, the copies on this repo's `deps` release are used instead (deps.json holds
their names and checksums; scripts/update_deps.py refreshes them).
`--home DIR` writes the config into DIR instead of the real home and skips step 3 and plugin installs (for tests).
Needs Node 22.22+, Python 3.10+, git and a signed-in GitHub CLI; install.ps1 sets these up on Windows.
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
BACKUP_REPO = "MateuszM02/claude-global"
SERVERS = {"typescript-language-server": "typescript-language-server", "pyright-langserver": "pyright"}  # command: package


def run(*cmd, **kw):
    exe = shutil.which(cmd[0]) or sys.exit(f"{cmd[0]} not found on PATH; run install.ps1 first")
    return subprocess.run([exe, *cmd[1:]], check=True, **kw)


def out(*cmd):
    return run(*cmd, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def sha256(path, text=False):
    data = Path(path).read_bytes()
    return hashlib.sha256(data.replace(b"\r\n", b"\n") if text else data).hexdigest()  # text: same hash under autocrlf


def deps():
    return json.loads((REPO / "deps.json").read_text(encoding="utf-8"))


def fetch_backup(asset, digest, folder):
    run("gh", "release", "download", deps()["release"], "-R", BACKUP_REPO, "-p", asset, "-D", str(folder), "--clobber")
    path = Path(folder) / asset
    if sha256(path) != digest:
        sys.exit(f"checksum mismatch for the backup {asset}")
    return path


def bin_path(package, command):
    pkg = REPO / "node_modules" / package
    entry = json.loads((pkg / "package.json").read_text(encoding="utf-8"))["bin"]
    return pkg / (entry if isinstance(entry, str) else entry[command])


def ensure_node_modules():
    marker, lock = REPO / "node_modules" / ".lock-sha256", sha256(REPO / "package-lock.json", text=True)
    if marker.exists() and marker.read_text() == lock:
        return
    try:
        run("npm", "ci", "--no-audit", "--no-fund", cwd=REPO)
    except subprocess.CalledProcessError:
        backup = deps()["node_modules"]
        if backup["lock_sha256"] != lock:
            sys.exit("npm ci failed, and the backup was built from a different package-lock.json")
        print("npm ci failed; using the backup copy from the deps release")
        shutil.rmtree(REPO / "node_modules", ignore_errors=True)
        with tempfile.TemporaryDirectory() as d:
            with zipfile.ZipFile(fetch_backup(backup["asset"], backup["sha256"], d)) as z:
                z.extractall(REPO)
    marker.write_text(lock)


def set_user_env(name, value):
    os.environ[name] = value
    if os.name == "nt":
        run("powershell", "-NoProfile", "-Command", f"[Environment]::SetEnvironmentVariable('{name}', '{value}', 'User')")
    else:
        print(f"note: add `export {name}=\"{value}\"` to your shell profile")


def user_bin():
    bin_dir = Path.home() / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        run("powershell", "-NoProfile", "-Command",
            f"$p=[Environment]::GetEnvironmentVariable('Path','User'); if (($p -split ';') -notcontains '{bin_dir}') "
            f"{{[Environment]::SetEnvironmentVariable('Path', ($p.TrimEnd(';') + ';{bin_dir}'), 'User')}}")
    if str(bin_dir) not in os.environ["PATH"].split(os.pathsep):
        os.environ["PATH"] += os.pathsep + str(bin_dir)
    return bin_dir


def link_servers(bin_dir):
    for command, package in SERVERS.items():
        target = bin_path(package, command)
        if os.name == "nt":
            (bin_dir / f"{command}.cmd").write_text(f'@node "{target}" %*\r\n', encoding="ascii", newline="")
        else:
            (bin_dir / command).write_text(f'#!/bin/sh\nexec node "{target}" "$@"\n')
            (bin_dir / command).chmod(0o755)


def ensure_rtk(bin_dir):
    rtk = deps()["rtk"]
    if shutil.which("rtk") and rtk["tag"].lstrip("v") in out("rtk", "--version"):
        return
    if os.name != "nt":
        return print("note: install RTK with: curl -fsSL https://raw.githubusercontent.com/rtk-ai/rtk/master/install.sh | RTK_EDITION=oss sh")
    with tempfile.TemporaryDirectory() as d:
        try:
            run("gh", "release", "download", rtk["tag"], "-R", rtk["repo"], "-p", rtk["asset"], "-D", d)
            path = Path(d) / rtk["asset"]
        except subprocess.CalledProcessError:
            print("RTK release not reachable; using the backup copy from the deps release")
            path = fetch_backup(rtk["backup"], rtk["sha256"], d)
        if sha256(path) != rtk["sha256"]:
            sys.exit(f"RTK checksum mismatch for {path.name}")
        with zipfile.ZipFile(path) as z:
            (bin_dir / "rtk.exe").write_bytes(z.read("rtk.exe"))
    print(f"installed RTK {rtk['tag']} to {bin_dir}")


def rulesync_generate(home):
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    run("node", str(bin_path("rulesync", "rulesync")), "generate", cwd=REPO, env=env)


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
    ensure_node_modules()
    if not args.home:
        set_user_env("CLAUDE_GLOBAL_DIR", str(REPO))
        set_user_env("APPFORGE_MEMORY_DIR", str(REPO / "memory-engine" / "store"))
        bin_dir = user_bin()
        ensure_rtk(bin_dir)
        link_servers(bin_dir)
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
