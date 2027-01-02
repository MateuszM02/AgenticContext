"""Dependency downloads, backup release fallback, npm verification, and rule extraction."""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

from agentic import REPO
from agentic.common import BACKUP_REPO, MANIFEST_REL, out_cmd, read_json, run_cmd, safe_home, sha256

RULES = safe_home(fallback_cwd=True) / ".cache" / "agentic-context" / "opengrep-rules"  # type: ignore[operator]
CORE_PINNED_TOOLS = ("rtk", "trivy", "opengrep", "mcpls")
CORE_DOWNLOAD_SIZES_MB: dict[str, int] = {
    "node_modules": 85,
    "rtk": 6,
    "trivy": 45,
    "opengrep": 55,
    "opengrep-rules": 10,
    "mcpls": 12,
}


def is_first_install(home: Path) -> bool:
    """Returns True when install-manifest.json is absent or has no recorded version."""
    manifest = home / MANIFEST_REL
    if not manifest.is_file():
        return True
    try:
        data = read_json(manifest)
    except SystemExit:
        return True
    ver = data.get("version")
    return not (isinstance(ver, str) and bool(ver.strip()))


def _tool_is_current(name: str, tag: str, bin_dir: Path) -> bool:
    exe_names = (f"{name}.exe", name) if os.name == "nt" else (name,)
    candidates = [bin_dir / en for en in exe_names if (bin_dir / en).is_file()]
    which_hit = shutil.which(name)
    if which_hit:
        candidates.append(Path(which_hit))
    want = tag.lstrip("v")
    for cand in candidates:
        try:
            if want in out_cmd(str(cand), "--version"):
                return True
        except (subprocess.SubprocessError, OSError, SystemExit):
            continue
    return False


def plan_missing_core_deps(
    home: Path,
    bin_dir: Path,
    repo: Path = REPO,
    rules_dir: Path | None = None,
) -> list[dict]:
    """Lists missing Core downloads with estimated download sizes (MB)."""
    missing: list[dict] = []
    lock_file = repo / "package-lock.json"
    marker = repo / "node_modules" / ".lock-sha256"
    if lock_file.is_file():
        want_lock = sha256(lock_file, text=True)
        have_lock = marker.read_text(encoding="utf-8", errors="replace").strip() if marker.is_file() else ""
        if have_lock != want_lock:
            missing.append({
                "name": "node_modules",
                "label": "npm tools (rulesync, tsserver, pyright)",
                "est_mb": CORE_DOWNLOAD_SIZES_MB["node_modules"],
                "source": "npm",
            })

    deps_data = load_deps()
    for tool_name in CORE_PINNED_TOOLS:
        tool = deps_data.get("tools", {}).get(tool_name)
        if not tool:
            continue
        if not _tool_is_current(tool_name, tool["tag"], bin_dir):
            missing.append({
                "name": tool_name,
                "label": f"{tool_name} {tool['tag']}",
                "est_mb": CORE_DOWNLOAD_SIZES_MB.get(tool_name, 10),
                "source": tool["repo"],
            })

    eff_rules = rules_dir or (home / ".cache" / "agentic-context" / "opengrep-rules")
    rules_meta = deps_data.get("opengrep_rules", {})
    commit_file = eff_rules / ".commit"
    have_commit = commit_file.read_text(encoding="utf-8", errors="replace").strip() if commit_file.is_file() else ""
    if rules_meta and have_commit != rules_meta.get("commit"):
        missing.append({
            "name": "opengrep-rules",
            "label": "opengrep-rules YAML bundle",
            "est_mb": CORE_DOWNLOAD_SIZES_MB["opengrep-rules"],
            "source": rules_meta.get("repo", "opengrep/opengrep-rules"),
        })
    return missing


def format_missing_deps_table(missing: list[dict]) -> str:
    """Formats missing Core dependencies and total estimated download size."""
    lines = ["Missing Core dependencies to install:"]
    total = 0
    for item in missing:
        mb = int(item.get("est_mb") or 0)
        total += mb
        lines.append(f"  - {item['label']:<42} ~{mb} MB")
    lines.append(f"Total estimated download: ~{total} MB")
    return "\n".join(lines)


def confirm_first_install_deps(
    missing: list[dict],
    *,
    interactive: bool,
    auto_approve: bool,
    input_fn=input,
    emit=print,
) -> bool:
    """Prompts once for first-install missing dependencies; returns False to abort the entire install."""
    if not missing:
        return True
    emit(format_missing_deps_table(missing))
    if auto_approve or not interactive:
        return True
    try:
        answer = input_fn("Proceed with installation? [y/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer in ("y", "yes"):
        return True
    emit("Installation aborted.")
    return False


def notify_new_core_deps(missing: list[dict], *, emit=print) -> None:
    """Prints a non-blocking notification when an update adds new Core dependencies."""
    if not missing:
        return
    summary = ", ".join(f"{it['name']} (~{int(it.get('est_mb') or 0)} MB)" for it in missing)
    emit(f"Installing new Core dependency(s) without prompting: {summary}")


def load_deps() -> dict:
    """Loads pinned tool metadata and checksums from deps.json."""
    return json.loads((REPO / "deps.json").read_text(encoding="utf-8"))


def _https_download_release_asset(repo: str, tag: str, asset: str, dest: Path) -> Path:
    from urllib.request import Request, urlopen

    url = f"https://github.com/{repo}/releases/download/{tag}/{asset}"
    req = Request(url, headers={"User-Agent": "AgenticContext"})
    with urlopen(req, timeout=120) as resp:
        data = resp.read()
    dest.write_bytes(data)
    return dest


def fetch_backup(asset: str, digest: str, folder) -> Path:
    """Downloads and verifies a fallback release asset from the deps release."""
    rel = load_deps()["release"]
    path = Path(folder) / asset
    try:
        run_cmd("gh", "release", "download", rel, "-R", BACKUP_REPO, "-p", asset, "-D", str(folder), "--clobber")
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        _https_download_release_asset(BACKUP_REPO, rel, asset, path)
    if sha256(path) != digest:
        sys.exit(f"checksum mismatch for the backup {asset}")
    return path


def bin_path(package: str, command: str) -> Path:
    """Resolves the JS entrypoint path inside node_modules/<package>."""
    pkg = REPO / "node_modules" / package
    entry = json.loads((pkg / "package.json").read_text(encoding="utf-8"))["bin"]
    return pkg / (entry if isinstance(entry, str) else entry[command])


def safe_extract_zip(zip_path: Path, dest: Path) -> None:
    """Extracts zip entries strictly inside `dest`, rejecting absolute paths, `..`, and symlinks."""
    root = dest.resolve()
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            has_drive = len(name) >= 2 and name[1] == ":" and name[0].isalpha()
            if not name or name.startswith("/") or has_drive or ".." in Path(name).parts:
                sys.exit(f"refusing unsafe zip entry {info.filename!r} in {zip_path.name}")
            # Reject POSIX symlinks encoded in external_attr.
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                sys.exit(f"refusing symlink zip entry {info.filename!r} in {zip_path.name}")
            target = (root / name).resolve()
            if target != root and root not in target.parents:
                sys.exit(f"refusing ZipSlip entry {info.filename!r} in {zip_path.name}")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info, "r") as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)


def ensure_node_modules() -> None:
    """Ensures non-deprecated pinned npm packages are installed in node_modules/."""
    lock_file = REPO / "package-lock.json"
    lock_data = json.loads(lock_file.read_text(encoding="utf-8"))
    deprecated = [
        (k or "<root>", v.get("version"), v["deprecated"])
        for k, v in lock_data.get("packages", {}).items()
        if isinstance(v, dict) and v.get("deprecated")
    ]
    if deprecated:
        details = "; ".join(f"{k}@{ver}: {msg}" for k, ver, msg in deprecated[:5])
        sys.exit(f"refusing deprecated npm dependencies in package-lock.json: {details}")
    marker, lock = REPO / "node_modules" / ".lock-sha256", sha256(lock_file, text=True)
    if marker.exists() and marker.read_text(encoding="utf-8").strip() == lock:
        return
    try:
        run_cmd("npm", "ci", "--no-audit", "--no-fund", cwd=REPO)
    except subprocess.CalledProcessError:
        backup = load_deps()["node_modules"]
        if backup["lock_sha256"] != lock:
            sys.exit("npm ci failed, and the backup was built from a different package-lock.json")
        print("npm ci failed; using the backup copy from the deps release")
        shutil.rmtree(REPO / "node_modules", ignore_errors=True)
        with tempfile.TemporaryDirectory() as d:
            safe_extract_zip(fetch_backup(backup["asset"], backup["sha256"], d), REPO)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(lock, encoding="utf-8")


def macos_asset(name: str, tag: str, machine: str | None = None) -> str | None:
    """Maps a tool name and tag to the macOS asset filename matching CPU arch (arm64 or x86_64)."""
    v = tag.lstrip("v")
    arch = (machine or platform.machine()).lower()
    if arch in ("arm64", "aarch64"):
        arm = True
    elif arch in ("x86_64", "amd64"):
        arm = False
    else:
        return None
    return {
        "rtk": "rtk-oss-aarch64-apple-darwin.tar.gz" if arm else "rtk-oss-x86_64-apple-darwin.tar.gz",
        "trivy": f"trivy_{v}_macOS-ARM64.tar.gz" if arm else f"trivy_{v}_macOS-64bit.tar.gz",
        "opengrep": "opengrep_osx_arm64" if arm else "opengrep_osx_x86",
        "mcpls": "mcpls-aarch64-apple-darwin.tar.gz" if arm else "mcpls-x86_64-apple-darwin.tar.gz",
        "codebase-memory-mcp": "codebase-memory-mcp-darwin-arm64.tar.gz" if arm else "codebase-memory-mcp-darwin-amd64.tar.gz",
    }.get(name)


def linux_asset(name: str, tag: str, machine: str | None = None) -> str | None:
    """Maps a tool name and tag to the Linux asset filename matching CPU arch (x86_64 or arm64)."""
    v = tag.lstrip("v")
    arch = (machine or platform.machine()).lower()
    if arch in ("arm64", "aarch64"):
        arm = True
    elif arch in ("x86_64", "amd64"):
        arm = False
    else:
        return None
    major = int(v.split(".", 1)[0]) if v and v[0].isdigit() else 0
    og = (
        ("opengrep_linux_aarch64" if arm else "opengrep_linux_x86")
        if major >= 2
        else ("opengrep_manylinux_aarch64" if arm else "opengrep_manylinux_x86")
    )
    return {
        "rtk": "rtk-oss-aarch64-unknown-linux-gnu.tar.gz" if arm else "rtk-oss-x86_64-unknown-linux-musl.tar.gz",
        "trivy": f"trivy_{v}_Linux-ARM64.tar.gz" if arm else f"trivy_{v}_Linux-64bit.tar.gz",
        "opengrep": og,
        "mcpls": "mcpls-aarch64-unknown-linux-gnu.tar.gz" if arm else "mcpls-x86_64-unknown-linux-gnu.tar.gz",
        "codebase-memory-mcp": "codebase-memory-mcp-linux-arm64.tar.gz" if arm else "codebase-memory-mcp-linux-amd64.tar.gz",
    }.get(name)


def extract_tar_binary(archive_path: Path, name: str, dest: Path) -> None:
    """Extracts a safe single binary named `name` from a .tar.gz archive into dest."""
    with tarfile.open(archive_path, "r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            parts = Path(member.name).parts
            if ".." in parts or Path(member.name).is_absolute():
                continue
            if Path(member.name).name == name:
                src = tf.extractfile(member)
                if src:
                    dest.write_bytes(src.read())
                    return
    sys.exit(f"{name}: binary not found in {archive_path.name}")


def _install_tool_windows(name: str, tool: dict, bin_dir: Path) -> str:
    with tempfile.TemporaryDirectory() as d:
        try:
            run_cmd("gh", "release", "download", tool["tag"], "-R", tool["repo"], "-p", tool["asset"], "-D", d)
            path = Path(d) / tool["asset"]
        except (subprocess.CalledProcessError, FileNotFoundError, OSError):
            try:
                path = _https_download_release_asset(tool["repo"], tool["tag"], tool["asset"], Path(d) / tool["asset"])
            except Exception:
                print(f"{name} release not reachable; using the backup copy from the deps release")
                path = fetch_backup(tool["backup"], tool["sha256"], d)
        if sha256(path) != tool["sha256"]:
            sys.exit(f"{name}: checksum mismatch for {path.name}")
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as z:
                match = next((n for n in z.namelist() if Path(n).name == f"{name}.exe"), None)
                if not match:
                    sys.exit(f"{name}: {name}.exe not found in {path.name}")
                (bin_dir / f"{name}.exe").write_bytes(z.read(match))
        else:
            shutil.copyfile(path, bin_dir / f"{name}.exe")
    print(f"installed {name} {tool['tag']} to {bin_dir}")
    return f"{name}.exe"


def _posix_asset_for_platform(name: str, tag: str) -> str | None:
    if sys.platform == "darwin":
        return macos_asset(name, tag)
    if sys.platform.startswith("linux"):
        return linux_asset(name, tag)
    return None


def _install_tool_posix(name: str, tool: dict, bin_dir: Path) -> str | None:
    asset = _posix_asset_for_platform(name, tool["tag"])
    if not asset:
        print(f"note: install {name} {tool['tag']} from https://github.com/{tool['repo']}/releases")
        return None
    with tempfile.TemporaryDirectory() as d:
        digest = ""
        path: Path | None = None
        if shutil.which("gh"):
            try:
                digest = out_cmd(
                    "gh",
                    "api",
                    f"repos/{tool['repo']}/releases/tags/{tool['tag']}",
                    "--jq",
                    f'.assets[] | select(.name=="{asset}") | .digest',
                )
                run_cmd("gh", "release", "download", tool["tag"], "-R", tool["repo"], "-p", asset, "-D", d, "--clobber")
                path = Path(d) / asset
            except (subprocess.CalledProcessError, OSError):
                path = None
        if path is None:
            backup_map = tool.get("posix_backup") if isinstance(tool.get("posix_backup"), dict) else {}
            bk = backup_map.get(asset)
            try:
                path = _https_download_release_asset(tool["repo"], tool["tag"], asset, Path(d) / asset)
                digest = f"sha256:{bk['sha256']}" if isinstance(bk, dict) and bk.get("sha256") else ""
            except Exception:
                if not (isinstance(bk, dict) and bk.get("asset") and bk.get("sha256")):
                    print(f"note: install {name} {tool['tag']} from https://github.com/{tool['repo']}/releases")
                    return None
                print(f"{name} release not reachable; using the backup copy from the deps release")
                path = fetch_backup(bk["asset"], bk["sha256"], d)
                digest = f"sha256:{bk['sha256']}"
        if digest.startswith("sha256:"):
            if sha256(path) != digest.split(":", 1)[1]:
                sys.exit(f"{name}: checksum mismatch for {path.name}")
        else:
            backup_map = tool.get("posix_backup") if isinstance(tool.get("posix_backup"), dict) else {}
            bk = backup_map.get(asset)
            pin_sha = str(bk.get("sha256") or "") if isinstance(bk, dict) else ""
            if pin_sha:
                if sha256(path) != pin_sha:
                    sys.exit(f"{name}: checksum mismatch against deps.json pin for {path.name}")
            else:
                print(f"warning: {name} {tool['tag']} ({asset}) has no GitHub sha256 digest; skipped digest check")
        target = bin_dir / name
        if asset.endswith(".tar.gz"):
            extract_tar_binary(path, name, target)
        else:
            shutil.copyfile(path, target)
        target.chmod(0o755)
    print(f"installed {name} {tool['tag']} to {bin_dir}")
    return target.name


def ensure_tool(name: str, bin_dir: Path) -> str | None:
    """Installs a pinned tool binary from deps.json (Windows, macOS, or Linux) from its GitHub release."""
    tool = load_deps()["tools"][name]
    bin_dir.mkdir(parents=True, exist_ok=True)
    local_exe = bin_dir / (f"{name}.exe" if os.name == "nt" else name)
    cand = str(local_exe) if local_exe.is_file() else shutil.which(name)
    if cand:
        try:
            if tool["tag"].lstrip("v") in out_cmd(cand, "--version"):
                return None
        except (subprocess.SubprocessError, OSError):
            pass
    if os.name == "nt":
        return _install_tool_windows(name, tool, bin_dir)
    return _install_tool_posix(name, tool, bin_dir)


def extract_rules(zip_path: Path, dest: Path, dirs: list[str] | tuple[str, ...]) -> None:
    """Copies the rule YAML files of `dirs` from an opengrep-rules zip to dest."""
    shutil.rmtree(dest, ignore_errors=True)
    dest_root = dest.resolve()
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            norm = name.replace("\\", "/")
            parts = [p for p in norm.split("/") if p and p != "."]
            if not parts or norm.startswith("/") or ".." in parts:
                continue
            parts = parts[1:] if len(parts) > 1 and parts[0] not in dirs else parts
            if parts[0] in dirs and norm.endswith((".yaml", ".yml")) and ".test." not in norm:
                target = (dest_root / Path(*parts)).resolve()
                if dest_root not in target.parents:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(name))


def ensure_rules(dest: Path = RULES) -> None:
    """Downloads or restores pinned opengrep rule YAML directories into dest."""
    rules = load_deps()["opengrep_rules"]
    if (dest / ".commit").is_file() and (dest / ".commit").read_text() == rules["commit"]:
        return
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "rules.zip"
        try:
            path.write_bytes(run_cmd("gh", "api", f"repos/{rules['repo']}/zipball/{rules['commit']}", capture_output=True).stdout)
        except subprocess.CalledProcessError:
            print("opengrep-rules not reachable; using the backup copy from the deps release")
            path = fetch_backup(rules["backup"], rules["sha256"], d)
        extract_rules(path, dest, rules["dirs"])
    (dest / ".commit").write_text(rules["commit"])
