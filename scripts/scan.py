"""Scans a folder for security problems, without any LLM, and prints what it finds.

    security-scan [PATH] [--all]

Trivy reports vulnerable dependencies (from lockfiles), secrets and misconfigurations; Opengrep reports risky code
patterns, by default only its ERROR-level rules (--all adds WARNING, which is mostly audit-level noise). node_modules
is skipped. Exits 1 when anything is found and 2 when a scanner fails, so it also works in scripts.
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

NEW_RULES = Path.home() / ".cache" / "agentic-context" / "opengrep-rules"
LEGACY_RULES = Path.home() / ".cache" / "claude-global" / "opengrep-rules"
RULES = Path(os.environ["OPENGREP_RULES_DIR"]) if os.environ.get("OPENGREP_RULES_DIR") else (
    NEW_RULES if NEW_RULES.is_dir() or not LEGACY_RULES.is_dir() else LEGACY_RULES
)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("path", nargs="?", default=".")
    ap.add_argument("--all", action="store_true", help="also show Opengrep WARNING findings")
    args = ap.parse_args()
    missing = [t for t in ("trivy", "opengrep") if not shutil.which(t)]
    if missing:
        print(f"missing scanner(s): {', '.join(missing)}; run install.py or install them", file=sys.stderr)
        sys.exit(2)
    if not RULES.is_dir():
        print(f"no Opengrep rules in {RULES}; run install.py", file=sys.stderr)
        sys.exit(2)
    configs = [f"--config={d}" for d in sorted(RULES.iterdir()) if d.is_dir()]
    if not configs:
        print(f"no Opengrep rule directories in {RULES}; run install.py", file=sys.stderr)
        sys.exit(2)

    print("== Trivy: dependencies, secrets, misconfigurations", flush=True)
    trivy = subprocess.run(["trivy", "fs", "--quiet", "--scanners", "vuln,secret,misconfig", "--skip-dirs", "node_modules",
                            "--exit-code", "1", args.path]).returncode
    print("\n== Opengrep: code patterns", flush=True)
    severity = ["--severity=ERROR", "--severity=WARNING"] if args.all else ["--severity=ERROR"]
    opengrep = subprocess.run(["opengrep", "scan", "--quiet", "--text", "--error", "--exclude=node_modules", *severity,
                               *configs, args.path]).returncode
    if opengrep == 0:
        print("No Opengrep findings.")
    sys.exit(2 if max(trivy, opengrep) > 1 else max(trivy, opengrep))


if __name__ == "__main__":
    main()
