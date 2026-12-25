"""Version, git metadata, release-note parsing, and shell completion installation helpers."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from agentic import REPO
from agentic.common import MANIFEST_REL, read_json, write_lf

COMPLETION_FILES = {
    "zsh": "_agentic-context",
    "bash": "agentic-context.bash",
    "pwsh": "agentic-context-completer.ps1",
}
COMPLETION_COMMANDS = (
    "agentic-context",
    "agent-memory",
    "agentic-doctor",
    "security-scan",
    "ai-text-detect",
    "web-research",
)
PWSH_COMP_START = "# >>> AgenticContext completion >>>"
PWSH_COMP_END = "# <<< AgenticContext completion <<<"


def read_version(repo: Path = REPO) -> str:
    vf = repo / "VERSION"
    if vf.is_file():
        val = vf.read_text(encoding="utf-8", errors="replace").strip()
        if val:
            return val
    return "0.0.0"


def _semver_key(ver: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", ver)]
    return tuple(nums) if nums else (0,)


def read_git_head_info(repo: Path = REPO) -> dict[str, str]:
    git_dir = repo / ".git"
    if not git_dir.exists() or not shutil.which("git"):
        return {"commit": "", "branch": ""}
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_ASKPASS": "echo"}
    try:
        sha = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
                                      text=True, stderr=subprocess.DEVNULL, env=env, timeout=5).strip()
        branch = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"],
                                         text=True, stderr=subprocess.DEVNULL, env=env, timeout=5).strip()
        if branch == "HEAD":
            branch = "detached"
        return {"commit": sha, "branch": branch}
    except Exception:
        return {"commit": "", "branch": ""}


def parse_release_notes(changelog_path: Path, from_version: str | None, to_version: str) -> list[str]:
    if not changelog_path.is_file():
        return []
    sections: list[tuple[str, list[str]]] = []
    cur_ver: str | None = None
    cur_items: list[str] = []
    for line in changelog_path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^##\s+v?(\d+(?:\.\d+)+)", line)
        if m:
            if cur_ver is not None:
                sections.append((cur_ver, cur_items))
            cur_ver = m.group(1)
            cur_items = []
        elif cur_ver is not None:
            bm = re.match(r"^\s*[-*]\s+(.+)$", line)
            if bm:
                cur_items.append(bm.group(1).strip())
    if cur_ver is not None:
        sections.append((cur_ver, cur_items))

    from_k = _semver_key(from_version) if from_version else ()
    to_k = _semver_key(to_version)
    is_fresh = not from_version or from_k == to_k
    out: list[str] = []
    for ver, items in sections:
        vk = _semver_key(ver)
        if (vk == to_k) if is_fresh else (from_k < vk <= to_k):
            out.extend(items)
    return out


def check_install_mismatch(repo: Path = REPO, home: Path | None = None) -> str | None:
    resolved_home = (home or Path.home()).resolve()
    manifest = read_json(resolved_home / MANIFEST_REL)
    if not manifest:
        return None
    cur_ver = read_version(repo)
    git_info = read_git_head_info(repo)
    cur_sha = git_info["commit"]
    inst_ver = str(manifest.get("version") or "")
    inst_sha = str(manifest.get("commit") or "")
    inst_repo = str(manifest.get("repo_dir") or "")

    if inst_repo and Path(inst_repo).resolve() != repo.resolve():
        return f"Running AgenticContext from '{repo}', while installed manifest points to '{inst_repo}'."
    if inst_ver and _semver_key(cur_ver) != _semver_key(inst_ver):
        rel = "newer than" if _semver_key(cur_ver) > _semver_key(inst_ver) else "older than"
        return f"Running v{cur_ver}, which is {rel} installed v{inst_ver}. Re-run install.py / agentic-context update."
    if inst_sha and cur_sha and inst_sha != cur_sha:
        return f"Running commit {cur_sha}, which differs from installed commit {inst_sha}. Re-run install.py."
    return None


def _pwsh_profiles(home: Path) -> list[Path]:
    paths = [home / ".config" / "powershell" / "Microsoft.PowerShell_profile.ps1"]
    if os.name == "nt":
        docs = home / "Documents"
        paths.append(docs / "PowerShell" / "Microsoft.PowerShell_profile.ps1")
        paths.append(docs / "WindowsPowerShell" / "Microsoft.PowerShell_profile.ps1")
    return paths


def install_completions(home: Path, repo: Path = REPO) -> Path:
    """Copies zsh/bash/pwsh completion scripts into ~/.local/share/agentic-context/completions."""
    src_dir = repo / "completions"
    comp_dir = home / ".local" / "share" / "agentic-context" / "completions"
    comp_dir.mkdir(parents=True, exist_ok=True)
    for fname in COMPLETION_FILES.values():
        src = src_dir / fname
        if src.is_file():
            write_lf(comp_dir / fname, src.read_text(encoding="utf-8"))

    pwsh_comp = comp_dir / COMPLETION_FILES["pwsh"]
    if pwsh_comp.is_file() and (shutil.which("pwsh") or shutil.which("powershell") or (home / ".config" / "powershell").is_dir()):
        q_comp = str(pwsh_comp).replace("'", "''")
        block = f"{PWSH_COMP_START}\nif (Test-Path -LiteralPath '{q_comp}') {{ . '{q_comp}' }}\n{PWSH_COMP_END}"
        pattern = re.compile(rf"\n?{re.escape(PWSH_COMP_START)}\n.*?\n{re.escape(PWSH_COMP_END)}\n?", re.S)
        for prof in _pwsh_profiles(home):
            if prof.parent.name != "WindowsPowerShell" and not prof.parent.exists() and not shutil.which("pwsh"):
                continue
            prof.parent.mkdir(parents=True, exist_ok=True)
            existing = prof.read_text(encoding="utf-8").replace("\r\n", "\n") if prof.is_file() else ""
            cleaned = pattern.sub("\n", existing).strip()
            updated = (f"{cleaned}\n\n{block}\n" if cleaned else f"{block}\n")
            write_lf(prof, updated)
    return comp_dir


def clean_completions(home: Path) -> None:
    """Removes installed AgenticContext completion files and PowerShell profile blocks."""
    share_dir = home / ".local" / "share" / "agentic-context"
    comp_dir = share_dir / "completions"
    if comp_dir.exists():
        shutil.rmtree(comp_dir, ignore_errors=True)
    try:
        share_dir.rmdir()
    except OSError:
        pass
    pattern = re.compile(rf"\n?{re.escape(PWSH_COMP_START)}\n.*?\n{re.escape(PWSH_COMP_END)}\n?", re.S)
    for prof in _pwsh_profiles(home):
        if not prof.is_file():
            continue
        text = prof.read_text(encoding="utf-8").replace("\r\n", "\n")
        updated = pattern.sub("\n", text).lstrip("\n")
        if updated != text:
            if updated.strip():
                if not updated.endswith("\n"):
                    updated += "\n"
                write_lf(prof, updated)
            else:
                prof.unlink()
