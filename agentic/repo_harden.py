"""GitHub repository hardening helper: default-branch protection, Actions token lockdown, and secret scanning."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.parse
from pathlib import Path
from typing import Callable

_GITHUB_REMOTE_RE = re.compile(r"(?:github\.com[:/])([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$", re.IGNORECASE)
_FULL_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_PLAN_ERR_PHRASES = (
    "upgrade to github pro",
    "not available for private",
    "advanced security",
    "secret protection",
)

Runner = Callable[..., subprocess.CompletedProcess]


def resolve_gh_bin() -> str | None:
    """Returns the Antigravity GitHub plugin launcher if installed, otherwise `gh` on PATH."""
    scripts_dir = Path.home() / ".gemini" / "config" / "plugins" / "github" / "skills" / "github" / "scripts"
    candidates = ("gh.cmd", "gh") if os.name == "nt" else ("gh",)
    for name in candidates:
        p = scripts_dir / name
        if p.is_file():
            return str(p)
    return shutil.which("gh")


def _default_runner(cmd: list[str], input_text: str | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(cwd) if cwd else None,
        timeout=30,
        check=False,
    )


def _decode_json_stream(raw: str) -> object:
    """Parses a single JSON value or concatenated JSON arrays emitted by `gh api --paginate`."""
    try:
        return json.loads(raw)
    except ValueError:
        pass
    dec = json.JSONDecoder()
    idx, n = 0, len(raw)
    values: list[object] = []
    while idx < n:
        while idx < n and raw[idx].isspace():
            idx += 1
        if idx >= n:
            break
        try:
            obj, idx = dec.raw_decode(raw, idx)
        except ValueError:
            return raw
        values.append(obj)
    if len(values) > 1 and all(isinstance(v, list) for v in values):
        flat: list[object] = []
        for v in values:
            flat.extend(v)
        return flat
    return values[0] if len(values) == 1 else values


def _gh_api_json(
    path: str,
    *,
    method: str = "GET",
    payload: dict | None = None,
    gh_bin: str | None = None,
    runner: Runner = _default_runner,
    paginate: bool = False,
) -> tuple[int, object, str]:
    exe = gh_bin or resolve_gh_bin()
    if not exe:
        return 127, None, "gh CLI not found on PATH"
    cmd = [exe, "api"]
    if method != "GET":
        cmd.extend(["-X", method])
    if paginate:
        cmd.append("--paginate")
    cmd.append(path)
    body = None
    if payload is not None:
        cmd.extend(["--input", "-"])
        body = json.dumps(payload)
    res = runner(cmd, input_text=body)
    raw = (res.stdout or "").strip()
    if res.returncode != 0:
        return res.returncode, None, (res.stderr or raw).strip()
    return (0, _decode_json_stream(raw), "") if raw else (0, None, "")


def parse_github_repo_url(url: str) -> str | None:
    """Extracts `owner/repo` from an HTTPS or SSH GitHub remote URL."""
    m = _GITHUB_REMOTE_RE.search((url or "").strip())
    return m.group(1) if m else None


def detect_current_repo(cwd: Path | None = None, runner: Runner = _default_runner) -> str | None:
    """Detects `owner/repo` from `git remote get-url origin`, falling back to `gh repo view`."""
    here = cwd or Path.cwd()
    git_res = runner(["git", "-C", str(here), "remote", "get-url", "origin"])
    if git_res.returncode == 0:
        parsed = parse_github_repo_url(git_res.stdout or "")
        if parsed:
            return parsed
    exe = resolve_gh_bin()
    if not exe:
        return None
    gh_res = runner([exe, "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"], cwd=here)
    if gh_res.returncode == 0:
        val = (gh_res.stdout or "").strip()
        if _FULL_NAME_RE.match(val):
            return val
    return None


def list_owned_repos(
    visibility: str = "all",
    *,
    gh_bin: str | None = None,
    runner: Runner = _default_runner,
) -> list[str]:
    """Lists non-archived GitHub repositories owned by the authenticated user."""
    rc, data, err = _gh_api_json(
        "user/repos?affiliation=owner&per_page=100",
        gh_bin=gh_bin,
        runner=runner,
        paginate=True,
    )
    if rc != 0 or not isinstance(data, list):
        raise RuntimeError(err or "failed to list owned repositories")
    out: list[str] = []
    for item in data:
        if not isinstance(item, dict) or item.get("archived"):
            continue
        is_priv = bool(item.get("private"))
        if (visibility == "public" and is_priv) or (visibility == "private" and not is_priv):
            continue
        full = item.get("full_name")
        if isinstance(full, str) and _FULL_NAME_RE.match(full):
            out.append(full)
    return out


def _is_plan_error(err: str) -> bool:
    low = err.lower()
    return any(tok in low for tok in _PLAN_ERR_PHRASES)


def _fetch_collaborators(full_name: str, owner: str, gh_bin: str | None, runner: Runner) -> list[str]:
    c_rc, c_data, _ = _gh_api_json(f"repos/{full_name}/collaborators?per_page=100", gh_bin=gh_bin, runner=runner, paginate=True)
    if c_rc != 0 or not isinstance(c_data, list):
        return []
    return [
        f"{c['login']}:{c.get('role_name') or 'collaborator'}"
        for c in c_data
        if isinstance(c, dict) and str(c.get("login") or "").lower() != owner
    ]


def _fetch_existing_checks(full_name: str, enc_branch: str, gh_bin: str | None, runner: Runner) -> dict | None:
    p_rc, existing_prot, _ = _gh_api_json(f"repos/{full_name}/branches/{enc_branch}/protection", gh_bin=gh_bin, runner=runner)
    if p_rc != 0 or not isinstance(existing_prot, dict):
        return None
    rsc = existing_prot.get("required_status_checks")
    if not isinstance(rsc, dict):
        return None
    return {"strict": bool(rsc.get("strict")), "contexts": list(rsc.get("contexts") or [])}


def _apply_step(
    path: str,
    method: str,
    payload: dict,
    *,
    gh_bin: str | None,
    runner: Runner,
    ok_label: str = "ok",
    allow_plan_skip: bool = False,
) -> tuple[str, bool]:
    rc, _, err = _gh_api_json(path, method=method, payload=payload, gh_bin=gh_bin, runner=runner)
    if rc == 0:
        return ok_label, True
    if allow_plan_skip and _is_plan_error(err):
        return "skipped (plan)", True
    return f"error: {err}", False


def _apply_repo_hardening(
    full_name: str,
    enc_branch: str,
    is_private: bool,
    req_checks: dict | None,
    gh_bin: str | None,
    runner: Runner,
    result: dict,
) -> None:
    prot_payload = {
        "required_status_checks": req_checks,
        "enforce_admins": False,
        "required_pull_request_reviews": {
            "dismiss_stale_reviews": True,
            "require_code_owner_reviews": False,
            "require_last_push_approval": True,
            "required_approving_review_count": 1,
        },
        "restrictions": None,
        "allow_force_pushes": False,
        "allow_deletions": False,
    }
    wf_payload = {"default_workflow_permissions": "read", "can_approve_pull_request_reviews": False}
    repo_patch: dict = {"allow_auto_merge": False}
    if not is_private:
        repo_patch["security_and_analysis"] = {
            "secret_scanning": {"status": "enabled"},
            "secret_scanning_push_protection": {"status": "enabled"},
        }
    ok_label = "ok (public security + auto-merge off)" if not is_private else "ok (auto-merge off)"
    p_msg, p_ok = _apply_step(f"repos/{full_name}/branches/{enc_branch}/protection", "PUT", prot_payload, gh_bin=gh_bin, runner=runner, allow_plan_skip=True)
    w_msg, w_ok = _apply_step(f"repos/{full_name}/actions/permissions/workflow", "PUT", wf_payload, gh_bin=gh_bin, runner=runner)
    r_msg, r_ok = _apply_step(f"repos/{full_name}", "PATCH", repo_patch, gh_bin=gh_bin, runner=runner, ok_label=ok_label, allow_plan_skip=True)
    result["protection"], result["actions"], result["repo_settings"] = p_msg, w_msg, r_msg
    if not (p_ok and w_ok and r_ok):
        result["status"] = "partial"


def harden_repo(
    full_name: str,
    *,
    dry_run: bool = False,
    gh_bin: str | None = None,
    runner: Runner = _default_runner,
) -> dict:
    """Applies branch protection, Actions lockdown, auto-merge off, and public secret scanning to `full_name`."""
    if not _FULL_NAME_RE.match(full_name or "") or ".." in full_name:
        return {"repo": full_name, "status": "error", "error": "invalid repository name (expected OWNER/REPO)"}
    owner = full_name.split("/", 1)[0].lower()
    rc, meta, err = _gh_api_json(f"repos/{full_name}", gh_bin=gh_bin, runner=runner)
    if rc != 0 or not isinstance(meta, dict):
        return {"repo": full_name, "status": "error", "error": err or "failed to read repository metadata"}

    branch = str(meta.get("default_branch") or "main")
    is_private = bool(meta.get("private"))
    if meta.get("archived"):
        return {"repo": full_name, "branch": branch, "private": is_private, "status": "skipped (archived)"}
    if meta.get("size") == 0:
        return {"repo": full_name, "branch": branch, "private": is_private, "status": "skipped (empty)"}

    enc_branch = urllib.parse.quote(branch, safe="")
    extra_collabs = _fetch_collaborators(full_name, owner, gh_bin, runner)
    req_checks = _fetch_existing_checks(full_name, enc_branch, gh_bin, runner)
    result: dict = {
        "repo": full_name,
        "branch": branch,
        "private": is_private,
        "status": "dry-run" if dry_run else "ok",
        "protection": "would-apply" if dry_run else "",
        "actions": "would-apply" if dry_run else "",
        "repo_settings": "would-apply" if dry_run else "",
        "extra_collaborators": extra_collabs,
    }
    if not dry_run:
        _apply_repo_hardening(full_name, enc_branch, is_private, req_checks, gh_bin, runner, result)
    return result
