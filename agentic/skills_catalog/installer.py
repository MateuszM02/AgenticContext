"""Safe file-only skill installer with traversal guards, risk gate, rollback, and 5-agent + rulesync targets."""
from __future__ import annotations

import os
import re
import secrets
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from agentic import REPO
from agentic.common import is_safe_path_inside
from agentic.github_client import gh_head_sha, gh_raw, gh_raw_bytes, gh_tree
from agentic.skills_catalog.lint import lint_skill_text

CLIENTS = ("claude", "agy", "gemini", "codex", "copilot", "vscode", "cursor", "generic", "rulesync")
MAX_SKILL_FILES = 300


def safe_skill_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", name or "").lstrip(".-")[:80]
    return cleaned or "skill"


def resolve_skill_dir(
    client: str,
    *,
    scope: str = "user",
    home: Path | None = None,
    project_dir: Path | None = None,
    repo_root: Path = REPO,
) -> Path:
    """Resolves the target skills directory for a client and scope."""
    h = (home or Path.home()).resolve()
    if client == "rulesync":
        return repo_root / ".rulesync" / "skills"
    if scope == "project":
        if project_dir is None:
            raise ValueError("scope='project' requires a project directory")
        proj_map = {
            "claude": ".claude/skills",
            "agy": ".gemini/skills",
            "gemini": ".gemini/skills",
            "codex": ".agents/skills",
            "generic": ".agents/skills",
            "copilot": ".github/skills",
            "vscode": ".github/skills",
            "cursor": ".cursor/skills",
        }
        if client not in proj_map:
            raise ValueError(f"Unknown client {client!r}: expected one of {', '.join(CLIENTS)}")
        return project_dir.resolve() / proj_map[client]
    user_map = {
        "claude": h / ".claude" / "skills",
        "agy": h / ".gemini" / "config" / "skills",
        "gemini": h / ".gemini" / "skills",
        "codex": h / ".agents" / "skills",
        "generic": h / ".agents" / "skills",
        "copilot": h / ".copilot" / "skills",
        "vscode": h / ".copilot" / "skills",
        "cursor": h / ".cursor" / "skills",
    }
    if client not in user_map:
        raise ValueError(f"Unknown client {client!r}: expected one of {', '.join(CLIENTS)}")
    return user_map[client]


def _default_tree_at(loc: dict, cache_db: Path | None) -> tuple[str, list[dict]]:
    ref = str(loc.get("ref") or "HEAD")
    sha = ref if re.fullmatch(r"[0-9a-f]{40}", ref) else gh_head_sha(loc["owner"], loc["repo"], ref, cache_db=cache_db)
    return sha, gh_tree(loc["owner"], loc["repo"], sha, cache_db=cache_db)


def _collect_safe_entries(files: list[dict], prefix: str, tmp: Path) -> list[tuple[str, Path]]:
    safe_entries: list[tuple[str, Path]] = []
    for f in files:
        rel = str(f["path"])[len(prefix):]
        if not rel or "\\" in rel or "\x00" in rel:
            continue
        segs = rel.split("/")
        if any(not s or s in (".", "..") for s in segs):
            continue
        target = tmp.joinpath(*segs)
        if is_safe_path_inside(tmp, target):
            safe_entries.append((str(f["path"]), target))
    return safe_entries


def _download_entries(
    safe_entries: list[tuple[str, Path]],
    loc: dict,
    sha: str,
    skill_md_path: str,
    skill_md_bytes: bytes,
    skill_name: str,
    fetch_bytes: Callable[[str, str, str, str], bytes | None],
) -> list[bytes]:
    def _dl(pair: tuple[str, Path]) -> bytes:
        fpath, out_path = pair
        if fpath == skill_md_path:
            raw = skill_md_bytes
        else:
            fetched = fetch_bytes(loc["owner"], loc["repo"], sha, fpath)
            if fetched is None:
                raise RuntimeError(f"failed to download {fpath!r} for skill {skill_name!r}")
            raw = fetched
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(raw)
        return raw

    with ThreadPoolExecutor(max_workers=min(8, max(1, len(safe_entries)))) as pool:
        return list(pool.map(_dl, safe_entries))


def _scan_script_risks(
    safe_entries: list[tuple[str, Path]],
    downloaded: list[bytes],
    prefix: str,
) -> list[str]:
    from agentic.skills_catalog.lint import _EXEC_FILE_RE, _READS_SECRETS_RE, _UNTRUSTED_INSTALL_RE

    extra_risks: list[str] = []
    for (fpath, _), blob in zip(safe_entries, downloaded):
        rel = fpath[len(prefix):]
        if rel != "SKILL.md" and _EXEC_FILE_RE.search(rel.replace("\\", "/")):
            txt = blob.decode("utf-8", errors="ignore")
            if _UNTRUSTED_INSTALL_RE.search(txt):
                extra_risks.append("untrusted_install")
            if _READS_SECRETS_RE.search(txt):
                extra_risks.append("reads_secrets")
    return sorted(set(extra_risks))


def _swap_staged_dir(target_root: Path, dest: Path, tmp: Path, bak: Path, skill_name: str) -> None:
    if not (tmp / "SKILL.md").is_file():
        raise RuntimeError(f"downloaded skill {skill_name} is missing SKILL.md")
    target_root.mkdir(parents=True, exist_ok=True)
    moved_old = False
    try:
        if dest.is_symlink():
            dest.unlink()
        elif dest.exists():
            dest.rename(bak)
            moved_old = True
        tmp.rename(dest)
        if moved_old:
            shutil.rmtree(bak, ignore_errors=True)
    except Exception:
        if moved_old and not dest.exists() and bak.exists():
            try:
                bak.rename(dest)
            except OSError:
                pass
        raise


def _risk_confirmation(risks: list[str], report: dict, license_val: object) -> dict:
    return {
        "installed": False,
        "needsConfirmation": True,
        "reason": f"flagged ({', '.join(risks)}); pass --accept-risks after user approval",
        "lint": report,
        "license": license_val,
    }


def _prepare_skill_target(
    item: dict,
    client: str,
    scope: str,
    home: Path | None,
    project_dir: Path | None,
    repo_root: Path,
    overwrite: bool,
) -> tuple[dict | None, Path | None, Path | None, dict | None]:
    loc = item.get("location")
    if not isinstance(loc, dict) or not loc.get("owner") or not loc.get("repo"):
        return None, None, None, {"installed": False, "reason": "item has no GitHub location", "homepage": item.get("homepage")}
    if item.get("kind") == "plugin" and client == "claude":
        return None, None, None, {
            "installed": False,
            "kind": "plugin",
            "instructions": f"/plugin marketplace add {loc['owner']}/{loc['repo']}\n/plugin install {item['name']}",
        }
    target_root = resolve_skill_dir(client, scope=scope, home=home, project_dir=project_dir, repo_root=repo_root)
    dest = target_root / safe_skill_name(item["name"])
    if not is_safe_path_inside(target_root, dest):
        raise ValueError(f"refusing unsafe install path for {item['name']!r}")
    if (dest.exists() or dest.is_symlink()) and not overwrite:
        return None, None, None, {"installed": False, "reason": f"{dest} already exists; pass --overwrite to replace it."}
    return loc, target_root, dest, None


def _stage_and_install_skill(
    item: dict,
    loc: dict,
    sha: str,
    prefix: str,
    files: list[dict],
    skill_md: str,
    report: dict,
    target_root: Path,
    dest: Path,
    accept_risks: bool,
    fetch_bytes: Callable[[str, str, str, str], bytes | None],
) -> tuple[int, dict | None]:
    suffix = f"{os.getpid()}-{secrets.token_hex(4)}"
    tmp = dest.parent / f".{dest.name}.tmp-{suffix}"
    bak = dest.parent / f".{dest.name}.bak-{suffix}"
    tmp.mkdir(parents=True, exist_ok=False)
    safe_entries = _collect_safe_entries(files, prefix, tmp)
    try:
        downloaded = _download_entries(
            safe_entries, loc, sha, f"{prefix}SKILL.md", skill_md.encode("utf-8"), item["name"], fetch_bytes
        )
        if not accept_risks:
            extra_risks = _scan_script_risks(safe_entries, downloaded, prefix)
            if extra_risks:
                report["securityFlags"] = sorted(set(report["securityFlags"]) | set(extra_risks))
                shutil.rmtree(tmp, ignore_errors=True)
                return len(safe_entries), _risk_confirmation(extra_risks, report, item.get("license"))
        _swap_staged_dir(target_root, dest, tmp, bak, item["name"])
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return len(safe_entries), None


def install_skill_item(
    item: dict,
    *,
    client: str = "claude",
    scope: str = "user",
    home: Path | None = None,
    project_dir: Path | None = None,
    repo_root: Path = REPO,
    overwrite: bool = False,
    accept_risks: bool = False,
    cache_db: Path | None = None,
    tree_fn: Callable[[dict], tuple[str, list[dict]]] | None = None,
    raw_text_fn: Callable[[str, str, str, str], str | None] | None = None,
    raw_bytes_fn: Callable[[str, str, str, str], bytes | None] | None = None,
) -> dict:
    """Safely copies a catalog skill's files without executing anything."""
    loc, target_root, dest, early = _prepare_skill_target(
        item, client, scope, home, project_dir, repo_root, overwrite
    )
    if early is not None or loc is None or target_root is None or dest is None:
        return early or {"installed": False, "reason": "invalid skill target"}

    sha, tree = tree_fn(loc) if tree_fn else _default_tree_at(loc, cache_db)
    raw_path = str(loc.get("path") or "").strip("/")
    prefix = f"{raw_path}/" if raw_path else ""
    fetch_text = raw_text_fn or (lambda o, r, s, p: gh_raw(o, r, s, p, cache_db=cache_db))
    fetch_bytes = raw_bytes_fn or gh_raw_bytes

    skill_md = fetch_text(loc["owner"], loc["repo"], sha, f"{prefix}SKILL.md")
    if not skill_md:
        raise FileNotFoundError(f"SKILL.md not found for {item['id']}")

    files = [t for t in tree if t.get("type") == "blob" and str(t.get("path") or "").startswith(prefix)]
    if len(files) > MAX_SKILL_FILES:
        raise ValueError(f"{item['name']} has {len(files)} files (limit {MAX_SKILL_FILES})")

    report = lint_skill_text(skill_md, files=[str(f["path"])[len(prefix):] for f in files])
    risky = [f for f in report["securityFlags"] if f in ("untrusted_install", "reads_secrets")]
    if risky and not accept_risks:
        return _risk_confirmation(risky, report, item.get("license"))

    file_count, blocked = _stage_and_install_skill(
        item, loc, sha, prefix, files, skill_md, report, target_root, dest, accept_risks, fetch_bytes
    )
    if blocked is not None:
        return blocked

    out = {
        "installed": True,
        "kind": "skill",
        "name": item["name"],
        "path": str(dest),
        "files": file_count,
        "lint": report,
        "license": item.get("license"),
        "source": f"https://github.com/{loc['owner']}/{loc['repo']}/tree/{sha}/{loc.get('path') or ''}",
    }
    if report["executableFiles"]:
        out["warning"] = f"Contains {len(report['executableFiles'])} script/hook/config file(s) not executed."
    return out
