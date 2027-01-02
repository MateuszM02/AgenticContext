"""Scans a folder for security problems, without any LLM, and prints what it finds.

    security-scan [PATH] [--all]

Trivy reports vulnerable dependencies (from lockfiles), secrets and misconfigurations; Opengrep reports risky code
patterns, by default only its ERROR-level rules (--all adds WARNING, which is mostly audit-level noise). node_modules
and __pycache__ are skipped. Exits 1 when anything is found and 2 when a scanner fails, so it also works in scripts.
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))
from agentic.common import safe_home  # noqa: E402

_HOME = safe_home()
NEW_RULES = (_HOME / ".cache" / "agentic-context" / "opengrep-rules") if _HOME else None
LEGACY_RULES = (_HOME / ".cache" / "claude-global" / "opengrep-rules") if _HOME else None
RULES = Path(os.environ["OPENGREP_RULES_DIR"]) if os.environ.get("OPENGREP_RULES_DIR") else (
    NEW_RULES if (NEW_RULES and (NEW_RULES.is_dir() or not (LEGACY_RULES and LEGACY_RULES.is_dir()))) else LEGACY_RULES
)


SCAN_HELP = """\
Usage: security-scan [PATH] [--all]
Run offline Trivy (dependencies, secrets, misconfigurations) and Opengrep (code patterns) security scan.

  PATH          folder or file to scan (default: current directory)
  --all         include Opengrep WARNING-level rules (default: ERROR only)
  -h, --help    show this help message and exit

Exit codes:
  0  clean (no findings)
  1  findings reported
  2  missing scanner or error

Examples:
  security-scan .
  security-scan src/ --all
"""


def main():
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(SCAN_HELP, end="")
        sys.exit(0)
    ap = argparse.ArgumentParser(
        prog="security-scan",
        usage="security-scan [PATH] [--all]",
        description="Run offline Trivy (deps/secrets/misconfig) + Opengrep (code patterns) security scan.",
        epilog=(
            "Exit codes:\n"
            "  0  clean (no findings)\n"
            "  1  findings reported\n"
            "  2  missing scanner or error\n\n"
            "Examples:\n"
            "  security-scan .\n"
            "  security-scan src/ --all"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("path", nargs="?", default=".")
    ap.add_argument("--all", action="store_true", help="also show Opengrep WARNING findings")
    args = ap.parse_args()
    trivy_bin = shutil.which("trivy")
    opengrep_bin = shutil.which("opengrep")
    missing = [name for name, exe in (("trivy", trivy_bin), ("opengrep", opengrep_bin)) if not exe]
    if missing:
        print(f"missing scanner(s): {', '.join(missing)}; run install.py or install them", file=sys.stderr)
        sys.exit(2)
    if not RULES or not RULES.is_dir():
        print(f"no Opengrep rules in {RULES}; run install.py", file=sys.stderr)
        sys.exit(2)
    configs = [f"--config={d}" for d in sorted(RULES.iterdir()) if d.is_dir()]
    if not configs:
        print(f"no Opengrep rule directories in {RULES}; run install.py", file=sys.stderr)
        sys.exit(2)

    target_path = str(Path(args.path).resolve())
    print("== Trivy: dependencies, secrets, misconfigurations", flush=True)
    trivy_base = [
        trivy_bin, "fs", "--quiet", "--scanners", "vuln,secret,misconfig",
        "--skip-dirs", "**/node_modules", "--skip-dirs", "**/__pycache__", "--exit-code", "1",
    ]
    t_proc = subprocess.run([*trivy_base, "--", target_path], capture_output=True, text=True, encoding="utf-8", errors="replace")
    t_err = (t_proc.stderr or "")
    t_out = (t_proc.stdout or "")
    if t_proc.returncode != 0 and any(k in t_err.lower() for k in ("db error", "failed to download", "vulnerability db", "403 forbidden")):
        print("note: Trivy DB update unavailable (offline/blocked); retrying with --skip-db-update --offline-scan", flush=True)
        t_proc = subprocess.run([*trivy_base, "--skip-db-update", "--offline-scan", "--", target_path],
                                capture_output=True, text=True, encoding="utf-8", errors="replace")
        t_out, t_err = (t_proc.stdout or ""), (t_proc.stderr or "")
    if t_out:
        print(t_out, end="", flush=True)
    if t_err:
        print(t_err, end="", file=sys.stderr, flush=True)
    trivy = t_proc.returncode
    print("\n== Opengrep: code patterns", flush=True)
    severity = ["--severity=ERROR", "--severity=WARNING"] if args.all else ["--severity=ERROR"]
    opengrep = subprocess.run([opengrep_bin, "scan", "--quiet", "--text", "--error", "--exclude=node_modules", "--exclude=__pycache__", *severity,
                               *configs, "--", target_path]).returncode
    if opengrep == 0:
        print("No Opengrep findings.")
    sys.exit(2 if max(trivy, opengrep) > 1 else max(trivy, opengrep))


if __name__ == "__main__":
    main()
