"""GitHub repository hardening helper: default-branch protection, Actions token lockdown, and secret scanning."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable

_GITHUB_REMOTE_RE = re.compile(r"(?:github\.com[:/])([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$", re.I)

Runner = Callable[..., subprocess.CompletedProcess]


def resolve_gh_bin() -> str | None:
    """Returns the Antigravity GitHub plugin launcher if installed, otherwise `gh` on PATH."""
    plugin_gh = Path.home() / ".gemini" / "config" / "plugins" / "github" / "skills" / "github" / "scripts" / "gh"
    if plugin_gh.is_file():
        return str(plugin_gh)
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
        err = (res.stderr or raw).strip()
        return res.returncode, None, err
    if not raw:
        return 0, None, ""
    try:
        return 0, json.loads(raw), ""
    except ValueError:
        return 0, raw, ""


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
        if "/" in val:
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
        if visibility == "public" and is_priv:
            continue
        if visibility == "private" and not is_priv:
            continue
        full = item.get("full_name")
        if isinstance(full, str) and "/" in full:
            out.append(full)
    return out


def _is_plan_error(err: str) -> bool:
    low = err.lower()
    return any(tok in low for tok in ("upgrade to github pro", "not available for private", "advanced security", "403"))


def harden_repo(
    full_name: str,
    *,
    dry_run: bool = False,
    gh_bin: str | None = None,
    runner: Runner = _default_runner,
) -> dict:
    """Applies branch protection, Actions lockdown, auto-merge off, and public secret scanning to `full_name`."""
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

    # Report non-owner collaborators without ever removing them.
    extra_collabs: list[str] = []
    c_rc, c_data, _ = _gh_api_json(f"repos/{full_name}/collaborators", gh_bin=gh_bin, runner=runner)
    if c_rc == 0 and isinstance(c_data, list):
        for c in c_data:
            if isinstance(c, dict) and str(c.get("login") or "").lower() != owner:
                role = c.get("role_name") or "collaborator"
                extra_collabs.append(f"{c['login']}:{role}")

    # Preserve existing required_status_checks if branch is already protected.
    p_rc, existing_prot, _ = _gh_api_json(f"repos/{full_name}/branches/{branch}/protection", gh_bin=gh_bin, runner=runner)
    req_checks = None
    if p_rc == 0 and isinstance(existing_prot, dict) and isinstance(existing_prot.get("required_status_checks"), dict):
        rsc = existing_prot["required_status_checks"]
        req_checks = {"strict": bool(rsc.get("strict")), "contexts": list(rsc.get("contexts") or [])}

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
    if dry_run:
        return result

    pr_rc, _, pr_err = _gh_api_json(
        f"repos/{full_name}/branches/{branch}/protection",
        method="PUT",
        payload=prot_payload,
        gh_bin=gh_bin,
        runner=runner,
    )
    if pr_rc == 0:
        result["protection"] = "ok"
    elif _is_plan_error(pr_err):
        result["protection"] = "skipped (plan)"
    else:
        result["protection"] = f"error: {pr_err}"
        result["status"] = "partial"

    wf_rc, _, wf_err = _gh_api_json(
        f"repos/{full_name}/actions/permissions/workflow",
        method="PUT",
        payload=wf_payload,
        gh_bin=gh_bin,
        runner=runner,
    )
    if wf_rc == 0:
        result["actions"] = "ok"
    else:
        result["actions"] = f"error: {wf_err}"
        result["status"] = "partial"

    rp_rc, _, rp_err = _gh_api_json(
        f"repos/{full_name}",
        method="PATCH",
        payload=repo_patch,
        gh_bin=gh_bin,
        runner=runner,
    )
    if rp_rc == 0:
        result["repo_settings"] = "ok (public security + auto-merge off)" if not is_private else "ok (auto-merge off)"
    elif _is_plan_error(rp_err):
        result["repo_settings"] = "skipped (plan)"
    else:
        result["repo_settings"] = f"error: {rp_err}"
        result["status"] = "partial"
    return result
