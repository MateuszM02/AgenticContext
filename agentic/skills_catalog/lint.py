"""Pure-Python SKILL.md linter and security flag scanner (delegates to skillspector when present)."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from agentic.yaml_frontmatter import split_frontmatter

_UNTRUSTED_INSTALL_RE = re.compile(
    r"(curl|wget)\s+[^\n|]*\|\s*(sh|bash|zsh|sudo\s+sh)|irm\s+[^\n|]*\|\s*iex|iwr\s+[^\n|]*\|\s*iex",
    re.IGNORECASE,
)
_READS_SECRETS_RE = re.compile(
    r"(\.ssh/|\.aws/credentials|\.env\b(?!\.example)|GITHUB_TOKEN|OPENAI_API_KEY|ANTHROPIC_API_KEY|id_rsa|keychain)",
    re.IGNORECASE,
)
_EXEC_FILE_RE = re.compile(r"^(scripts|hooks)/|\.mcp\.json$|\.(sh|ps1|py|js|mjs|cjs|bat|cmd|exe)$", re.IGNORECASE)


def lint_skill_text(content: str, *, files: list[str] | None = None) -> dict:
    """Scores a SKILL.md (0-100) and reports format errors and security risk flags."""
    fm, body = split_frontmatter(content)
    score = 100
    problems: list[str] = []
    warnings: list[str] = []
    flags: list[str] = []

    name = str(fm.get("name") or "").strip()
    desc = str(fm.get("description") or "").strip()
    if not name:
        problems.append("missing frontmatter 'name'")
        score -= 25
    if not desc:
        problems.append("missing frontmatter 'description'")
        score -= 25
    elif len(desc) > 300:
        warnings.append(f"description length {len(desc)} > 300 chars")
        score -= 10
    if not body.strip():
        problems.append("SKILL.md body is empty")
        score -= 20

    if _UNTRUSTED_INSTALL_RE.search(content):
        flags.append("untrusted_install")
        warnings.append("contains pipe-to-shell remote install command")
        score -= 20
    if _READS_SECRETS_RE.search(content):
        flags.append("reads_secrets")
        warnings.append("references secret files or sensitive token env vars")
        score -= 15

    exec_files = [f for f in (files or []) if _EXEC_FILE_RE.search(f.replace("\\", "/"))]
    if exec_files:
        flags.append("has_scripts")

    return {
        "score": max(0, score),
        "problems": problems,
        "warnings": warnings,
        "securityFlags": sorted(set(flags)),
        "executableFiles": exec_files[:20],
    }


def lint_skill_path(target: Path, *, use_skillspector: bool = True) -> dict:
    """Lints a local skill folder or SKILL.md file (plus optional skillspector CLI output)."""
    skill_md = target / "SKILL.md" if target.is_dir() else target
    if not skill_md.is_file():
        raise FileNotFoundError(f"SKILL.md not found at {skill_md}")
    rel_files: list[str] = []
    if skill_md.parent.is_dir() and target.is_dir():
        rel_files = [
            p.relative_to(skill_md.parent).as_posix()
            for p in sorted(skill_md.parent.rglob("*"))
            if p.is_file()
        ]
    report = lint_skill_text(skill_md.read_text(encoding="utf-8", errors="replace"), files=rel_files)
    report["file"] = str(skill_md)

    sp = shutil.which("skillspector") if use_skillspector else None
    if sp and target.is_dir():
        try:
            r = subprocess.run([sp, "scan", str(target), "--no-llm"], capture_output=True, text=True, timeout=30, check=False)
            report["skillspector"] = {"exitCode": r.returncode, "output": (r.stdout + r.stderr).strip()[:2000]}
        except (OSError, subprocess.SubprocessError) as exc:
            report["skillspector"] = {"exitCode": -1, "output": str(exc)}
    return report
