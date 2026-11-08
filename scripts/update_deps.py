"""Moves the pinned tools to their newest versions, tests them, and publishes the backup copies install.py falls back to.

    python scripts/update_deps.py          # newest versions within MAJORS, then test and publish
    python scripts/update_deps.py --keep   # keep the current pins; test and (re)publish their backups

A version that can't be fetched keeps the current pin, so a deleted or private upstream changes nothing. If the tests
fail, the old pins are restored. Afterwards, commit package.json, package-lock.json and deps.json.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from install import BACKUP_REPO, SERVERS, bin_path, ensure_node_modules, out, run, sha256  # noqa: E402

RELEASE = "deps"
MAJORS = {"rulesync": None, "typescript-language-server": None, "typescript": "5", "pyright": None}  # TS 7 has no tsserver
RTK_REPO, RTK_ASSET = "rtk-ai/rtk", "rtk-oss-x86_64-pc-windows-msvc.zip"


def newest_npm():
    pins = json.loads((REPO / "package.json").read_text(encoding="utf-8"))["dependencies"]
    wanted = {}
    for name, major in MAJORS.items():
        try:
            v = json.loads(out("npm", "view", f"{name}@{major or 'latest'}", "version", "--json"))
        except (subprocess.CalledProcessError, ValueError):
            print(f"{name}: not reachable, keeping {pins[name]}")
            continue
        v = v[-1] if isinstance(v, list) else v
        if v != pins[name]:
            wanted[name] = v
    if not wanted:
        return print("npm packages: already newest")
    try:
        run("npm", "install", "--save-exact", "--no-audit", "--no-fund", *(f"{n}@{v}" for n, v in wanted.items()), cwd=REPO)
        print("updated:", ", ".join(f"{n} {pins[n]} -> {v}" for n, v in wanted.items()))
    except subprocess.CalledProcessError:
        run("git", "checkout", "--", "package.json", "package-lock.json", cwd=REPO)
        print("npm install failed; keeping the current pins")


def fetch_rtk(tag, folder, current):
    """Downloads RTK `tag` (newest when None); returns its deps.json entry and file, or the current entry and None."""
    try:
        tag = tag or out("gh", "release", "view", "-R", RTK_REPO, "--json", "tagName", "--jq", ".tagName")
        run("gh", "release", "download", tag, "-R", RTK_REPO, "-p", RTK_ASSET, "-p", "checksums.txt", "-D", folder, "--clobber")
    except subprocess.CalledProcessError:
        print(f"RTK: not reachable, keeping {current and current['tag']}")
        return current, None
    path = Path(folder) / RTK_ASSET
    if f"{sha256(path)}  {RTK_ASSET}" not in (Path(folder) / "checksums.txt").read_text():
        sys.exit(f"RTK {tag}: checksum mismatch")
    backup = f"rtk-{tag}-oss-x86_64-pc-windows-msvc.zip"
    return {"repo": RTK_REPO, "tag": tag, "asset": RTK_ASSET, "sha256": sha256(path), "backup": backup}, path


def answers_initialize(command, package):
    """Starts the server and reads messages until the reply to `initialize` (servers log first); killed after 60 s."""
    p = subprocess.Popen(["node", str(bin_path(package, command)), "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL)
    timer = threading.Timer(60, p.kill)
    timer.start()
    try:
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                           "params": {"processId": os.getpid(), "rootUri": None, "capabilities": {}}}).encode()
        p.stdin.write(b"Content-Length: %d\r\n\r\n%s" % (len(body), body))
        p.stdin.flush()
        while (line := p.stdout.readline()).startswith(b"Content-Length:"):
            size = int(line.split(b":")[1])
            p.stdout.readline()
            msg = json.loads(p.stdout.read(size))
            if msg.get("id") == 1:
                return "capabilities" in msg.get("result", {})
        return False
    finally:
        timer.cancel()
        p.kill()


def test():
    ensure_node_modules()
    run(sys.executable, "-I", str(REPO / "hooks" / "test_hooks.py"))
    with tempfile.TemporaryDirectory() as home:
        run(sys.executable, "-I", str(REPO / "install.py"), "--home", home)
        if not (Path(home) / ".claude" / "CLAUDE.md").is_file():
            sys.exit("the sandbox install wrote no CLAUDE.md")
    for command, package in SERVERS.items():
        if not answers_initialize(command, package):
            sys.exit(f"{command} did not answer an LSP initialize request")


def zip_node_modules(path):
    """Same files give the same zip bytes (fixed dates), so the checksum only changes with the content."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((REPO / "node_modules").rglob("*")):
            if f.is_file() and f.name != ".lock-sha256":
                info = zipfile.ZipInfo(f.relative_to(REPO).as_posix(), (1980, 1, 1, 0, 0, 0))
                info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
                z.writestr(info, f.read_bytes())


def publish(folder, rtk, rtk_file):
    lock = sha256(REPO / "package-lock.json", text=True)
    bundle = Path(folder) / f"node_modules-{lock[:12]}.zip"
    zip_node_modules(bundle)
    files = [bundle]
    if rtk_file:
        files.append(rtk_file.rename(Path(folder) / rtk["backup"]))
    if subprocess.run(["gh", "release", "view", RELEASE, "-R", BACKUP_REPO], capture_output=True).returncode:
        run("gh", "release", "create", RELEASE, "-R", BACKUP_REPO, "--title", "Dependency backups", "--notes",
            "Copies of the pinned tools that install.py falls back to. Managed by scripts/update_deps.py.")
    run("gh", "release", "upload", RELEASE, "-R", BACKUP_REPO, "--clobber", *map(str, files))
    return {"asset": bundle.name, "sha256": sha256(bundle), "lock_sha256": lock}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--keep", action="store_true", help="keep the current pins; only test and publish their backups")
    args = ap.parse_args()
    deps_file = REPO / "deps.json"
    current = json.loads(deps_file.read_text(encoding="utf-8")) if deps_file.exists() else {}
    with tempfile.TemporaryDirectory() as d:
        if not args.keep:
            newest_npm()
        rtk, rtk_file = fetch_rtk(current.get("rtk", {}).get("tag") if args.keep else None, d, current.get("rtk"))
        try:
            test()
        except (subprocess.CalledProcessError, SystemExit, subprocess.TimeoutExpired) as e:
            run("git", "checkout", "--", "package.json", "package-lock.json", cwd=REPO)
            ensure_node_modules()
            sys.exit(f"tests failed ({e}); the old pins are restored and nothing was published")
        node_modules = publish(d, rtk, rtk_file)
    deps_file.write_text(json.dumps({"release": RELEASE, "node_modules": node_modules, "rtk": rtk}, indent=2) + "\n",
                         encoding="utf-8", newline="\n")
    print("Tested and published. Commit package.json, package-lock.json and deps.json.")


if __name__ == "__main__":
    main()
