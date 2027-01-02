#!/usr/bin/env python3
"""Selective cross-OS test runner shared by local dev and GitHub Actions CI."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.common import find_bash  # noqa: E402

ALL_BUCKETS: tuple[str, ...] = (
    "hooks",
    "usage",
    "harden",
    "ai_text",
    "modular",
    "ecosystem",
    "installers",
    "docs",
)
NODE_BUCKETS: frozenset[str] = frozenset({"modular", "ecosystem", "installers"})
TIER_CHOICES: tuple[str, ...] = ("system", "all")
UNIT_ONLY_SCRIPTS: frozenset[str] = frozenset({
    "scripts/test_impact.py",
    "scripts/test_helpers_and_mutation.py",
    "scripts/test_safe_hook_edit.py",
    "scripts/test_memory_audit.py",
    "scripts/test_coverage_gaps.py",
    "scripts/test_network_and_catalog.py",
    "scripts/test_cli_subcommands.py",
    "scripts/test_core_libraries.py",
    "scripts/test_maintainer_and_auditors.py",
    "scripts/test_wave7_edges.py",
    "scripts/test_installer_and_deps.py",
    "scripts/test_installer_lifecycle.py",
})
FULL_TRIGGERS: frozenset[str] = frozenset({
    "agentic/common.py",
    "agentic/security.py",
    "package.json",
    "package-lock.json",
    "rulesync.jsonc",
    "scripts/run_tests.py",
    ".github/workflows/ci.yml",
})

BUCKET_RULES: tuple[tuple[str, tuple[str, ...], frozenset[str]], ...] = (
    ("hooks", ("hooks/", "agentic/guard/", "agentic/memory/"), frozenset({
        "claude/settings.json", "agentic/usage.py", "agentic/usage_guard.py", "agentic/usage_providers.py",
    })),
    ("usage", (), frozenset({
        "agentic/usage.py", "agentic/usage_guard.py", "agentic/usage_providers.py",
        "scripts/test_usage.py", "scripts/statusline.py", "hooks/session_start.py",
        "hooks/dispatch.py", "hooks/memory_recall.py", "agentic/cli_commands.py",
    })),
    ("harden", (), frozenset({
        "agentic/repo_harden.py", "scripts/test_harden_repo.py", "agentic/cli_commands.py",
    })),
    ("ai_text", (".rulesync/subagents/", "extensions/writing-prose/subagents/"), frozenset({
        "agentic/ai_text.py", "agentic/ai_text_patterns.py", "agentic/yaml_frontmatter.py",
        "scripts/ai_text_detect.py", "scripts/test_ai_text.py",
    })),
    ("modular", ("agentic/",), frozenset({
        "LICENSE.md", "scripts/agentic_cli.py", "scripts/doctor.py", "scripts/memory_store.py",
        "scripts/scan.py", "scripts/statusline.py", "scripts/web_research.py",
        "scripts/test_modular.py", "scripts/_test_modular_core.py", "scripts/_test_modular_cli.py",
        "scripts/test_run_tests.py", "scripts/test_cross_os_lint.py", "scripts/test_impact.py",
        "scripts/mutation_check.py", "scripts/test_helpers_and_mutation.py",
        "scripts/safe_hook_edit.py", "scripts/test_safe_hook_edit.py",
        "scripts/test_memory_audit.py", "scripts/test_memory_hardening.py",
        "scripts/test_env_config.py", "scripts/test_coverage_gaps.py",
        "scripts/test_github_and_repo.py", "scripts/test_skills_catalog.py",
        "scripts/test_mcp_bridge.py", "scripts/test_network_and_catalog.py",
        "scripts/test_cli_subcommands.py", "scripts/test_core_libraries.py",
        "scripts/test_maintainer_and_auditors.py", "scripts/test_wave7_edges.py",
        "scripts/test_cli_tooling.py",
        ".rulesync/skills/repo-architect/scripts/audit_layout.py",
        ".rulesync/skills/upgrade-loop/scripts/repo_metrics.py",
        ".rulesync/skills/readme-craft/scripts/audit_readme.py",
        "extensions/cross-os-ci/skills/cross-os-cli-kit/scripts/check_cli_parity.py",
        "scripts/update_deps.py",
    })),
    ("ecosystem", (".rulesync/", "extensions/", "agentic/extensions/", "agentic/installer/", "agentic/plugin/", "memory-engine/store/"), frozenset({
        "agentic/rules_gen.py", "agentic/tools_mgr.py", "agentic/budget.py", "agentic/doctor_checks.py",
        "agentic/cli_extensions.py", "agentic/cli_browser.py", "agentic/cli_repo.py", "agentic/yaml_frontmatter.py",
        "claude/settings.json", "scripts/agentic_cli.py", "install.py", "uninstall.py",
        "scripts/build_plugin.py", "scripts/build_archive.py", "scripts/doctor.py", "scripts/scan.py",
        "scripts/statusline.py", "scripts/sync_chat_prefs.py", "scripts/update_deps.py", "scripts/web_research.py",
        "scripts/test_ecosystem.py", "scripts/test_extensions.py", "scripts/test_sidecar_extensions.py",
        "scripts/_test_ecosystem_roundtrip.py", "scripts/verify_parity.py", "scripts/_verify_parity_store.py",
        "scripts/verify_improvements.py", "scripts/verify_7_9.py", "scripts/verify_10_15.py",
    })),
    ("installers", ("completions/", "agentic/installer/", "agentic/extensions/"), frozenset({
        "agentic/cli_commands.py", "agentic/cli_env.py", "agentic/cli_extensions.py", "agentic/cli_update.py",
        "extensions/cross-os-ci/skills/cross-os-cli-kit/scripts/check_cli_parity.py",
        "claude/settings.json", "scripts/agentic_cli.py", "install.sh", "install.ps1", "uninstall.sh",
        "uninstall.ps1", "install.py", "uninstall.py", "scripts/test_first_install_gate.py",
        "scripts/test_installers_and_completions.py", "scripts/test_installer_and_deps.py",
        "scripts/test_installer_lifecycle.py",
        "deps.json", "VERSION", "CHANGELOG.md",
    })),
    ("docs", (".rulesync/skills/readme-craft/", "extensions/cross-os-ci/skills/cross-os-cli-kit/", "chat/", "local/"), frozenset({
        "README.md", "LICENSE.md", "THIRD_PARTY_NOTICES.md", ".gitattributes", "CHANGELOG.md",
        "VERSION", "AGENTS.md", ".gitignore", "memory-engine/README.md", "memory-engine/LICENSE",
        "memory-engine/THIRD_PARTY_NOTICES.md",
    })),
)

_PS_CHECK_SCRIPT = (
    "$ErrorActionPreference = 'Stop'; "
    "$files = @('install.ps1', 'uninstall.ps1', 'completions/agentic-context-completer.ps1'); "
    "foreach ($f in $files) { "
    "  $tokens = $null; $errs = $null; "
    "  [void][System.Management.Automation.Language.Parser]::ParseFile("
    "    (Resolve-Path $f).Path, [ref]$tokens, [ref]$errs); "
    "  if ($errs.Count -gt 0) { "
    "    throw ('Parse errors in ' + $f + ': ' + ($errs | Out-String)) "
    "  } "
    "} "
    ". ./completions/agentic-context-completer.ps1; "
    "$r1 = (TabExpansion2 -inputScript 'agentic-context ' -cursorColumn 16).CompletionMatches "
    "  | ForEach-Object { $_.CompletionText }; "
    "if ($r1 -notcontains 'doctor') { "
    "  throw ('Missing doctor completion: ' + ($r1 -join ',')) "
    "} "
    "$r2 = (TabExpansion2 -inputScript 'agentic-context scan' -cursorColumn 20).CompletionMatches "
    "  | ForEach-Object { $_.CompletionText }; "
    "if ($r2 -notcontains 'scan') { "
    "  throw ('Missing scan completion: ' + ($r2 -join ',')) "
    "} "
    "Write-Host '[OK] PowerShell AST and TabExpansion2 passed'"
)


def _normalize(path: str) -> str:
    p = path.strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


def _match_buckets(norm_path: str) -> set[str]:
    matched: set[str] = set()
    for name, prefixes, exact in BUCKET_RULES:
        if norm_path in exact or any(norm_path.startswith(pre) for pre in prefixes):
            matched.add(name)
    return matched


def plan_from_files(files: list[str] | None, *, full: bool = False) -> dict[str, object]:
    """Computes the minimal bucket plan from changed relative paths."""
    if full or files is None:
        buckets = list(ALL_BUCKETS)
        is_full = True
    elif not files:
        buckets = []
        is_full = False
    else:
        selected: set[str] = set()
        is_full = False
        for raw in files:
            norm = _normalize(raw)
            if not norm:
                continue
            if norm in FULL_TRIGGERS:
                is_full = True
                break
            hits = _match_buckets(norm)
            if not hits:
                is_full = True
                break
            selected.update(hits)
        buckets = list(ALL_BUCKETS) if is_full else [b for b in ALL_BUCKETS if b in selected]

    matrix_buckets = [b for b in buckets if b != "docs"]
    return {
        "buckets": buckets,
        "matrix_buckets": matrix_buckets,
        "run_matrix": bool(matrix_buckets),
        "run_docs": "docs" in buckets,
        "needs_node": bool(set(matrix_buckets) & NODE_BUCKETS),
        "full": is_full,
        "changed_count": len(files) if files is not None else -1,
    }


def _git_lines(args: list[str]) -> list[str] | None:
    res = subprocess.run(
        ["git", "-C", str(REPO), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if res.returncode != 0:
        return None
    return [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]


def changed_files_range(base: str | None, head: str = "HEAD") -> list[str] | None:
    if not base or set(base) == {"0"}:
        return None
    return _git_lines(["diff", "--name-only", base, head])


def changed_files_local(ref: str = "HEAD") -> list[str] | None:
    tracked = _git_lines(["diff", "--name-only", ref])
    if tracked is None:
        return None
    untracked = _git_lines(["ls-files", "--others", "--exclude-standard"]) or []
    return sorted(set(tracked) | set(untracked))


def _run(cmd: list[str], label: str, *, failures_only: bool = False) -> bool:
    if not failures_only:
        print(f"\n==> [{label}] {' '.join(cmd)}", flush=True)
        rc = subprocess.run(cmd, cwd=str(REPO), check=False).returncode
        status = "PASS" if rc == 0 else f"FAIL (rc={rc})"
        print(f"<== [{label}] {status}", flush=True)
        return rc == 0
    proc = subprocess.run(
        cmd, cwd=str(REPO), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", check=False,
    )
    if proc.returncode == 0:
        print(f"[PASS] {label}", flush=True)
        return True
    print(f"\n==> [{label}] {' '.join(cmd)}", flush=True)
    if proc.stdout:
        print(proc.stdout.rstrip("\n"), flush=True)
    print(f"<== [{label}] FAIL (rc={proc.returncode})", flush=True)
    return False


def _py(script: str, *args: str, no_bytecode: bool = False) -> list[str]:
    flags = ["-I", "-B"] if no_bytecode else ["-I"]
    return [sys.executable, *flags, script, *args]


def _run_ecosystem(*, failures_only: bool = False) -> list[tuple[str, bool]]:
    scripts = (
        "scripts/test_ecosystem.py",
        "scripts/test_extensions.py",
        "scripts/test_sidecar_extensions.py",
        "scripts/verify_parity.py",
        "scripts/verify_improvements.py",
        "scripts/verify_7_9.py",
        "scripts/verify_10_15.py",
    )
    results = [(s, _run(_py(s), f"ecosystem:{s}", failures_only=failures_only)) for s in scripts]
    node = shutil.which("node")
    mjs_files = sorted(p.relative_to(REPO).as_posix() for p in (REPO / "extensions").glob("*/*.mjs"))
    if mjs_files:
        if node:
            for mf in mjs_files:
                results.append((f"node --check {mf}", _run([node, "--check", mf], f"ecosystem:node-check:{mf}", failures_only=failures_only)))
        elif os.environ.get("GITHUB_ACTIONS") == "true":
            print("==> [ecosystem:node-check] FAIL: node missing on CI", flush=True)
            results.append(("node --check extensions/*/*.mjs", False))
    with tempfile.TemporaryDirectory(prefix="ac-plug-") as tmp:
        out_dir = str(Path(tmp) / "ac-plug")
        ok = _run(_py("scripts/build_plugin.py", "--out", out_dir, "--validate"), "ecosystem:build_plugin", failures_only=failures_only)
        results.append(("build_plugin --validate", ok))
    return results


def _run_installers(tier: str = "all", *, failures_only: bool = False) -> list[tuple[str, bool]]:
    results: list[tuple[str, bool]] = []
    parity = "extensions/cross-os-ci/skills/cross-os-cli-kit/scripts/check_cli_parity.py"
    results.append(("check_cli_parity", _run(_py(parity, ".", no_bytecode=True), "installers:parity", failures_only=failures_only)))

    bash_exe = find_bash()
    if bash_exe:
        results.append((
            "bash -n",
            _run([bash_exe, "-n", "install.sh", "uninstall.sh", "completions/agentic-context.bash"], "installers:bash-n", failures_only=failures_only),
        ))
    if os.name != "nt" and shutil.which("zsh"):
        results.append(("zsh -n", _run(["zsh", "-n", "completions/_agentic-context"], "installers:zsh-n", failures_only=failures_only)))
    if shutil.which("shellcheck"):
        results.append((
            "shellcheck",
            _run(["shellcheck", "-S", "warning", "install.sh", "uninstall.sh"], "installers:shellcheck", failures_only=failures_only),
        ))

    ps_shells: list[str] = []
    if os.name == "nt":
        ps_shells.append("powershell.exe")
    if shutil.which("pwsh"):
        ps_shells.append("pwsh")
    for shell in ps_shells:
        ok = _run([shell, "-NoProfile", "-Command", _PS_CHECK_SCRIPT], f"installers:{shell}", failures_only=failures_only)
        results.append((f"{shell} AST+TabExpansion2", ok))

    for script, label in (
        ("scripts/test_installers_and_completions.py", "installers:runtime-tests"),
        ("scripts/test_installer_and_deps.py", "installers:deps-and-parity"),
        ("scripts/test_first_install_gate.py", "installers:first-install-gate"),
        ("scripts/test_installer_lifecycle.py", "installers:lifecycle"),
    ):
        if tier == "system" and script in UNIT_ONLY_SCRIPTS:
            continue
        results.append((script, _run(_py(script), label, failures_only=failures_only)))

    with tempfile.TemporaryDirectory(prefix="ac-home-") as tmp:
        ins_ok = _run(_py("install.py", "--home", tmp), "installers:install-smoke", failures_only=failures_only)
        results.append(("install.py --home", ins_ok))
        if ins_ok:
            results.append(("doctor.py --home", _run(_py("scripts/doctor.py", "--home", tmp, "--json"), "installers:doctor-smoke", failures_only=failures_only)))
            results.append(("ext install repos", _run(_py("scripts/agentic_cli.py", "ext", "install", "repos", "--home", tmp, "--yes", "--no-network"), "installers:ext-install-smoke", failures_only=failures_only)))
            results.append(("ext remove repos", _run(_py("scripts/agentic_cli.py", "ext", "remove", "repos", "--home", tmp, "--yes", "--no-network"), "installers:ext-remove-smoke", failures_only=failures_only)))
        uni_ok = _run(_py("uninstall.py", "--home", tmp), "installers:uninstall-smoke", failures_only=failures_only)
        results.append(("uninstall.py --home", uni_ok))
    return results


def run_bucket(name: str, *, tier: str = "all", failures_only: bool = False) -> list[tuple[str, bool]]:
    simple: dict[str, tuple[list[str], ...]] = {
        "hooks": (_py("hooks/test_hooks.py"), _py("hooks/test_new_hooks.py")),
        "usage": (_py("scripts/test_usage.py"),),
        "harden": (_py("scripts/test_harden_repo.py"),),
        "ai_text": (_py("scripts/test_ai_text.py"),),
        "modular": (
            _py("scripts/test_modular.py"),
            _py("scripts/test_run_tests.py"),
            _py("scripts/test_cross_os_lint.py"),
            _py("scripts/test_impact.py"),
            _py("scripts/test_helpers_and_mutation.py"),
            _py("scripts/test_safe_hook_edit.py"),
            _py("scripts/test_memory_audit.py"),
            _py("scripts/test_env_config.py"),
            _py("scripts/test_coverage_gaps.py"),
            _py("scripts/test_memory_hardening.py"),
            _py("scripts/test_github_and_repo.py"),
            _py("scripts/test_skills_catalog.py"),
            _py("scripts/test_mcp_bridge.py"),
            _py("scripts/test_network_and_catalog.py"),
            _py("scripts/test_cli_subcommands.py"),
            _py("scripts/test_core_libraries.py"),
            _py("scripts/test_maintainer_and_auditors.py"),
            _py("scripts/test_wave7_edges.py"),
            _py("scripts/test_cli_tooling.py"),
        ),
        "docs": (
            _py(".rulesync/skills/readme-craft/scripts/audit_readme.py", "README.md", no_bytecode=True),
            _py("extensions/cross-os-ci/skills/cross-os-cli-kit/scripts/check_cli_parity.py", ".", no_bytecode=True),
            _py("scripts/agentic_cli.py", "lint-os", "."),
        ),
    }
    if name == "docs":
        docs_cmds = list(simple["docs"])
        if os.environ.get("GITHUB_ACTIONS") == "true":
            docs_cmds = [c for c in docs_cmds if "lint-os" not in c]
            print("==> [docs:lint-os] skipped duplicate (already gated in detect job)", flush=True)
        res = [(cmd[-1], _run(cmd, f"{name}:{cmd[-1]}", failures_only=failures_only)) for cmd in docs_cmds]
        if shutil.which("actionlint"):
            wf_dir = REPO / ".github" / "workflows"
            wf_files = sorted(
                p.relative_to(REPO).as_posix()
                for p in (*wf_dir.glob("*.yml"), *wf_dir.glob("*.yaml"))
            )
            if wf_files:
                res.append(("actionlint", _run(["actionlint", *wf_files], "docs:actionlint", failures_only=failures_only)))
        return res
    if name in simple:
        cmds = [c for c in simple[name] if not (tier == "system" and name == "modular" and c[-1] in UNIT_ONLY_SCRIPTS)]
        return [(cmd[-1], _run(cmd, f"{name}:{cmd[-1]}", failures_only=failures_only)) for cmd in cmds]
    if name == "ecosystem":
        return _run_ecosystem(failures_only=failures_only)
    if name == "installers":
        return _run_installers(tier=tier, failures_only=failures_only)
    raise ValueError(f"unknown bucket: {name}")


def _write_github_output(path: Path, plan: dict[str, object]) -> None:
    lines = [
        f"run_matrix={'true' if plan['run_matrix'] else 'false'}",
        f"run_docs={'true' if plan['run_docs'] else 'false'}",
        f"needs_node={'true' if plan['needs_node'] else 'false'}",
        f"full={'true' if plan['full'] else 'false'}",
        f"matrix_buckets={','.join(plan['matrix_buckets'])}",  # type: ignore[arg-type]
        f"buckets={','.join(plan['buckets'])}",  # type: ignore[arg-type]
    ]
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


def _parse_buckets(raw: str) -> list[str]:
    names = [item.strip() for item in raw.split(",") if item.strip()]
    unknown = [n for n in names if n not in ALL_BUCKETS]
    if unknown:
        raise ValueError(f"unknown bucket(s): {', '.join(unknown)}")
    return names


def _execute_buckets(buckets: list[str], *, tier: str = "all", failures_only: bool = False) -> int:
    if not buckets:
        print("No test buckets selected.")
        return 0
    results: list[tuple[str, bool]] = []
    for bucket in buckets:
        results.extend(run_bucket(bucket, tier=tier, failures_only=failures_only))
    passed = sum(1 for _, ok in results if ok)
    failed = [(label, ok) for label, ok in results if not ok]
    print(f"\nSummary: {passed} PASS, {len(failed)} FAIL (buckets: {', '.join(buckets)})")
    for label, _ in failed:
        print(f"  FAIL: {label}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true", help="print JSON plan for changed files")
    mode.add_argument("--buckets", help="comma-separated bucket names to execute")
    mode.add_argument("--changed", nargs="?", const="HEAD", metavar="REF", help="run buckets changed vs REF")
    mode.add_argument("--all", action="store_true", help="run all buckets")
    ap.add_argument("--base", help="base git ref/sha for --plan")
    ap.add_argument("--head", default="HEAD", help="head git ref/sha for --plan")
    ap.add_argument("--files", nargs="+", metavar="PATH", help="explicit file paths for --plan")
    ap.add_argument("--full", action="store_true", help="force full bucket plan")
    ap.add_argument("--tier", choices=TIER_CHOICES, default="all", help="test tier: 'system' (module/system tests for CI) or 'all' (includes unit tests)")
    ap.add_argument("-q", "--failures-only", action="store_true", help="print full output only for failing checks")
    ap.add_argument("--github-output", type=Path, help="append GitHub Actions outputs to file")
    args = ap.parse_args(argv)

    if args.plan:
        files = None if args.full else (args.files if args.files is not None else changed_files_range(args.base, args.head))
        plan = plan_from_files(files, full=args.full)
        print(json.dumps(plan))
        if args.github_output:
            _write_github_output(args.github_output, plan)
        return 0
    if args.all:
        return _execute_buckets(list(ALL_BUCKETS), tier=args.tier, failures_only=args.failures_only)
    if args.buckets is not None:
        return _execute_buckets(_parse_buckets(args.buckets), tier=args.tier, failures_only=args.failures_only)

    plan = plan_from_files(changed_files_local(args.changed))
    print(f"Plan: {json.dumps(plan)}")
    return _execute_buckets(plan["buckets"], tier=args.tier, failures_only=args.failures_only)  # type: ignore[arg-type]


if __name__ == "__main__":
    sys.exit(main())
