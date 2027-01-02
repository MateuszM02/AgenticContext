"""Moves the pinned tools to their newest versions, tests them, and publishes the backup copies install.py falls back to.

    python scripts/update_deps.py          # newest versions (npm within MAJORS), then test and publish
    python scripts/update_deps.py --keep   # keep the current pins; test and (re)publish their backups

A version that can't be fetched keeps the current pin, so a deleted or private upstream changes nothing. If the tests
fail, the old pins are restored and nothing is published. Afterwards, commit package.json, package-lock.json and
deps.json, then run install.py.
"""
from __future__ import annotations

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
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.common import BACKUP_REPO, SERVERS, out_cmd as out, run_cmd as run, sha256  # noqa: E402
from agentic.installer.deps import (  # noqa: E402
    bin_path,
    ensure_node_modules,
    extract_rules,
    extract_tar_binary,
    linux_asset,
    macos_asset,
)

RELEASE = "deps"
MAJORS = {"rulesync": None, "typescript-language-server": None, "typescript": "5", "pyright": None}  # TS 7 has no tsserver
TOOLS = {  # name: (repo, Windows asset, with {v} for the version)
    "rtk": ("rtk-ai/rtk", "rtk-oss-x86_64-pc-windows-msvc.zip"),
    "trivy": ("aquasecurity/trivy", "trivy_{v}_windows-64bit.zip"),
    "opengrep": ("opengrep/opengrep", "opengrep_windows_x86.exe"),
    "mcpls": ("bug-ops/mcpls", "mcpls-x86_64-pc-windows-msvc.zip"),
    "codebase-memory-mcp": ("DeusData/codebase-memory-mcp", "codebase-memory-mcp-windows-amd64.zip"),
}
RULES_REPO, RULE_DIRS = "opengrep/opengrep-rules", ["bash", "dockerfile", "javascript", "python", "typescript"]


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
        try:
            dep = out("npm", "view", f"{name}@{v}", "deprecated")
        except subprocess.CalledProcessError:
            dep = ""
        if dep:
            print(f"{name}@{v}: deprecated ({dep}), skipping")
            continue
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


def _release_asset_digests(repo: str, tag: str) -> dict[str, str]:
    """Fetches a GitHub release once and returns {asset_name: sha256_digest_or_empty}."""
    raw = out("gh", "api", f"repos/{repo}/releases/tags/{tag}")
    data = json.loads(raw)
    return {str(a.get("name") or ""): str(a.get("digest") or "") for a in (data.get("assets") or [])}


def fetch_tool(name, tag, folder, current):
    """Downloads `name` at `tag` (newest when None), checked against GitHub's digest; returns (entry, file, digests)."""
    repo, pattern = TOOLS[name]
    try:
        tag = tag or out("gh", "release", "view", "-R", repo, "--json", "tagName", "--jq", ".tagName")
        asset = pattern.format(v=tag.lstrip("v"))
        digests = _release_asset_digests(repo, tag)
        digest = digests.get(asset, "")
        run("gh", "release", "download", tag, "-R", repo, "-p", asset, "-D", folder, "--clobber")
    except (subprocess.CalledProcessError, ValueError):
        print(f"{name}: not reachable, keeping {current and current['tag']}")
        return current, None, {}
    path = Path(folder) / asset
    if digest.startswith("sha256:"):
        if digest != f"sha256:{sha256(path)}":
            sys.exit(f"{name} {tag}: checksum mismatch")
    else:
        print(f"warning: {name} {tag} ({asset}) has no GitHub sha256 digest; skipped digest check")
    entry = {"repo": repo, "tag": tag, "asset": asset, "sha256": sha256(path), "backup": f"{name}-{tag}-{asset}"}
    return entry, path.rename(Path(folder) / entry["backup"]), digests


def fetch_posix_backups(name, tag, folder, current, digests: dict[str, str] | None = None):
    """Downloads and SHA-256-verifies macOS/Linux (arm64/x86_64) assets for `name` at `tag`."""
    repo, _ = TOOLS[name]
    existing_map = current.get("posix_backup") if isinstance(current, dict) and isinstance(current.get("posix_backup"), dict) else {}
    host_asset = (
        macos_asset(name, tag)
        if sys.platform == "darwin"
        else linux_asset(name, tag)
        if sys.platform.startswith("linux")
        else None
    )
    wanted_assets: list[str] = []
    for asset in (
        macos_asset(name, tag, "arm64"),
        macos_asset(name, tag, "x86_64"),
        linux_asset(name, tag, "arm64"),
        linux_asset(name, tag, "x86_64"),
    ):
        if asset and asset not in wanted_assets:
            wanted_assets.append(asset)
    if digests is None:
        try:
            asset_digests = _release_asset_digests(repo, tag)
        except (subprocess.CalledProcessError, ValueError):
            asset_digests = {}
    else:
        asset_digests = digests
    posix_map: dict[str, dict[str, str]] = {}
    uploads: list[Path] = []
    host_file: Path | None = None
    for asset in wanted_assets:
        try:
            digest = asset_digests.get(asset, "")
            run("gh", "release", "download", tag, "-R", repo, "-p", asset, "-D", folder, "--clobber")
        except subprocess.CalledProcessError:
            prev = existing_map.get(asset)
            if isinstance(prev, dict) and str(prev.get("asset") or "").startswith(f"{name}-{tag}-"):
                posix_map[asset] = prev
            print(f"{name} {tag} ({asset}): not reachable, skipping")
            continue
        raw_path = Path(folder) / asset
        actual = sha256(raw_path)
        if digest.startswith("sha256:") and digest != f"sha256:{actual}":
            sys.exit(f"{name} {tag} ({asset}): checksum mismatch")
        backup_name = f"{name}-{tag}-{asset}"
        bk_path = raw_path.rename(Path(folder) / backup_name)
        posix_map[asset] = {"asset": backup_name, "sha256": actual}
        uploads.append(bk_path)
        if asset == host_asset:
            host_file = bk_path
    return posix_map, uploads, host_file


def _install_temp_binary(name: str, f: Path, bin_dir: Path) -> Path:
    ext = ".exe" if os.name == "nt" else ""
    target = bin_dir / f"{name}{ext}"
    if f.name.endswith(".tar.gz"):
        extract_tar_binary(f, name, target)
    elif f.suffix == ".zip":
        with zipfile.ZipFile(f) as z:
            member = next((n for n in z.namelist() if Path(n).name in (name, f"{name}{ext}")), f"{name}{ext}")
            target.write_bytes(z.read(member))
    else:
        target.write_bytes(f.read_bytes())
    if os.name != "nt":
        target.chmod(0o755)
    return target


def verify_native_tools(host_files: dict[str, Path], tool_tags: dict[str, str]) -> None:
    """Extracts each native host binary into a temp dir and verifies `--version` exits 0."""
    if not host_files:
        return
    with tempfile.TemporaryDirectory() as d:
        bin_dir = Path(d)
        for name, f in host_files.items():
            exe = _install_temp_binary(name, f, bin_dir)
            r = subprocess.run([str(exe), "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            if r.returncode != 0:
                sys.exit(f"{name} --version failed (rc={r.returncode}): {r.stderr.strip()}")
            out_txt = (r.stdout + r.stderr).strip()
            expected_ver = tool_tags.get(name, "").lstrip("v")
            if expected_ver and expected_ver not in out_txt:
                print(f"warning: {name} --version output ({out_txt.splitlines()[0] if out_txt else ''}) did not include {expected_ver}")
            else:
                print(f"verified {name}: {out_txt.splitlines()[0] if out_txt else 'ok'}")


def fetch_rules(commit, folder, current):
    """Downloads opengrep-rules at `commit` (newest when None) and repacks the RULE_DIRS YAML; returns (entry, zip)."""
    try:
        commit = commit or out("gh", "api", f"repos/{RULES_REPO}/commits/HEAD", "--jq", ".sha")
        raw = Path(folder) / "rules-raw.zip"
        raw.write_bytes(run("gh", "api", f"repos/{RULES_REPO}/zipball/{commit}", capture_output=True).stdout)
    except subprocess.CalledProcessError:
        print(f"opengrep-rules: not reachable, keeping {current and current['commit'][:12]}")
        return current, None
    tree = Path(folder) / "rules"
    extract_rules(raw, tree, RULE_DIRS)
    backup = Path(folder) / f"opengrep-rules-{commit[:12]}.zip"
    deterministic_zip(tree, backup)
    return {"repo": RULES_REPO, "commit": commit, "dirs": RULE_DIRS, "backup": backup.name, "sha256": sha256(backup)}, backup


def answers_initialize(command, package):
    """Starts the server and reads messages until the reply to `initialize` (servers log first); killed after 60 s."""
    p = subprocess.Popen(
        ["node", str(bin_path(package, command)), "--stdio"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    timer = threading.Timer(60, p.kill)
    timer.start()
    try:
        body = json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"processId": os.getpid(), "rootUri": None, "capabilities": {}},
        }).encode()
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


def scan_finds_planted_problems(tool_files, rules_zip):
    """Runs scan.py on a folder with an AWS key and a shell=True call, using the new tool files and rules if any."""
    with tempfile.TemporaryDirectory() as d:
        bin_dir, rules, project = Path(d, "bin"), Path(d, "rules"), Path(d, "project")
        bin_dir.mkdir()
        project.mkdir()
        for name, f in tool_files.items():
            _install_temp_binary(name, f, bin_dir)
        env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
        if rules_zip:
            extract_rules(rules_zip, rules, RULE_DIRS)
            env["OPENGREP_RULES_DIR"] = str(rules)
        key = "AKIA" + "Z7QW3RT5YU8IO2PA"
        (project / "app.py").write_text(f'import subprocess\nKEY = "{key}"\nsubprocess.call(input(), shell=True)\n')
        r = subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "scan.py"), str(project)], env=env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
        return r.returncode == 1 and "AWS" in r.stdout and "shell" in r.stdout.lower()


def verify_uploaded_archives(uploads: list[Path], tool_tags: dict[str, str]) -> None:
    """Checks that every uploaded .zip or .tar.gz tool archive contains the expected executable name."""
    import tarfile

    for f in uploads:
        tool_name = next((n for n, tag in tool_tags.items() if f.name.startswith(f"{n}-{tag}-")), None)
        if not tool_name:
            continue
        wanted = {tool_name, f"{tool_name}.exe"}
        if f.suffix == ".zip":
            with zipfile.ZipFile(f) as z:
                found = any(Path(n).name in wanted for n in z.namelist())
        elif f.name.endswith(".tar.gz"):
            with tarfile.open(f, "r:gz") as tf:
                found = any(m.isfile() and Path(m.name).name in wanted for m in tf.getmembers())
        else:
            continue
        if not found:
            sys.exit(f"archive {f.name} is missing expected binary {sorted(wanted)}")


def test(tool_files, rules_zip, tool_tags=None, uploads=None):
    ensure_node_modules()
    run(sys.executable, "-I", str(REPO / "hooks" / "test_hooks.py"))
    with tempfile.TemporaryDirectory() as home:
        run(sys.executable, "-I", str(REPO / "install.py"), "--home", home)
        for rel in (
            Path(".claude") / "CLAUDE.md",
            Path(".gemini") / "GEMINI.md",
            Path(".gemini") / "config" / "mcp_config.json",
            Path(".gemini") / "config" / "hooks.json",
            Path(".gemini") / "config" / "skills" / "memory-archive" / "SKILL.md",
        ):
            if not (Path(home) / rel).is_file():
                sys.exit(f"the sandbox install wrote no {rel}")
    for command, package in SERVERS.items():
        if not answers_initialize(command, package):
            sys.exit(f"{command} did not answer an LSP initialize request")
    verify_uploaded_archives(uploads or [], tool_tags or {})
    verify_native_tools(tool_files, tool_tags or {})
    if not scan_finds_planted_problems(tool_files, rules_zip):
        sys.exit("security-scan missed the planted AWS key or shell=True call")


def deterministic_zip(root, path, prefix=""):
    """Same files give the same zip bytes (fixed dates), so the checksum only changes with the content."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(Path(root).rglob("*")):
            if f.is_file() and f.name not in (".lock-sha256", ".commit"):
                info = zipfile.ZipInfo(prefix + f.relative_to(root).as_posix(), (1980, 1, 1, 0, 0, 0))
                info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
                z.writestr(info, f.read_bytes())


def publish(folder, backups):
    lock = sha256(REPO / "package-lock.json", text=True)
    bundle = Path(folder) / f"node_modules-{lock[:12]}.zip"
    deterministic_zip(REPO / "node_modules", bundle, "node_modules/")
    if subprocess.run(["gh", "release", "view", RELEASE, "-R", BACKUP_REPO], capture_output=True).returncode:
        run("gh", "release", "create", RELEASE, "-R", BACKUP_REPO, "--title", "Dependency backups", "--notes",
            "Copies of the pinned tools that install.py falls back to. Managed by scripts/update_deps.py.")
    run("gh", "release", "upload", RELEASE, "-R", BACKUP_REPO, "--clobber", str(bundle), *map(str, backups))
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
        tools, uploads, host_files, tool_tags = {}, [], {}, {}
        for name in TOOLS:
            pin = current.get("tools", {}).get(name)
            fetched = fetch_tool(name, pin["tag"] if args.keep and pin else None, d, pin)
            entry, win_f, digests = fetched if len(fetched) == 3 else (fetched[0], fetched[1], None)
            if win_f:
                uploads.append(win_f)
            if entry and not (entry is pin and win_f is None):
                posix_map, p_uploads, p_host = fetch_posix_backups(name, entry["tag"], d, pin, digests=digests)
                if posix_map:
                    entry = dict(entry, posix_backup=posix_map)
                uploads.extend(p_uploads)
                tool_tags[name] = entry["tag"]
                if os.name == "nt" and win_f:
                    host_files[name] = win_f
                elif os.name != "nt" and p_host:
                    host_files[name] = p_host
            tools[name] = entry if entry is not None else pin
        for name, pin in current.get("tools", {}).items():
            if name not in tools:
                tools[name] = pin
        pin = current.get("opengrep_rules")
        rules, rules_zip = fetch_rules(pin["commit"] if args.keep and pin else None, d, pin)
        try:
            test(host_files, rules_zip, tool_tags, uploads=uploads)
        except Exception as e:
            run("git", "checkout", "--", "package.json", "package-lock.json", cwd=REPO)
            ensure_node_modules()
            sys.exit(f"tests failed ({e}); the old pins are restored and nothing was published")
        except SystemExit as e:
            run("git", "checkout", "--", "package.json", "package-lock.json", cwd=REPO)
            ensure_node_modules()
            sys.exit(f"tests failed ({e}); the old pins are restored and nothing was published")
        node_modules = publish(d, [*uploads, *([rules_zip] if rules_zip else [])])
    deps_file.write_bytes((json.dumps({"release": RELEASE, "node_modules": node_modules, "tools": tools,
                                       "opengrep_rules": rules}, indent=2) + "\n").encode("utf-8"))
    print("Tested and published. Commit package.json, package-lock.json and deps.json, then run install.py.")


if __name__ == "__main__":
    main()
