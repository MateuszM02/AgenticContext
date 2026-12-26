---
name: security-triage
description: "Expert read-only threat-modeling & SAST triage playbook pairing with security-scan across Python, FastAPI, scraping, SQLite, and PowerShell repos."
allowed-tools: Read Grep Glob Bash
---
# Security Triage Playbook

Read-only workflow for separating **real exploitable vulnerabilities** from noisy SAST/CVE alerts across Python, FastAPI, scraping, SQLite, and PowerShell repos.

## 1. Run Offline Baseline
```bash
security-scan <target_path>         # default: Trivy + Opengrep ERROR rules
security-scan --all <target_path>   # release gate: includes Opengrep WARNING rules
```
State explicitly in your report if Trivy's DB is offline (stale CVE feed) or if any scanner binary was missing.

## 2. Triage Decision Tree (Proof Over Noise)
For every finding, answer three questions before marking it actionable:
1. **Reachability**: does untrusted input actually reach the sink? (Separate runtime deps from dev/build-only transitive CVEs; note whether a vulnerable function is ever called.)
2. **Preconditions**: what exact access does an attacker need (remote unauth, local browser DNS-rebinding, malicious repo/zip file, or already owning the user's shell)?
3. **Exploitability**: write a 1-line proof/PoC condition (input -> sink -> impact). Unreachable or mitigated findings go under *Informational / Dismissed* with a 1-line reason — never delete them silently.

## 3. Stack-Specific Audit Checklist
Read [references/exploit-checks.md](references/exploit-checks.md) for concrete `Bad` vs `Good` remediation patterns across:
- **Python subprocess & shell**: `shell=True`, untrusted flags without `--`, command wrappers (`sudo`/`env -S`).
- **SQL & persistence**: f-string SQL values (vs `?` params), raw `pickle`/`yaml.load` (vs `json`/`safe_load`), `ZipSlip`/`TarSlip`, symlink escapes.
- **FastAPI / localhost UIs**: missing `Host`/`Origin` CSRF checks, `0.0.0.0` bind, echoed secrets, `CORSMiddleware(allow_origins=["*"])` with credentials, missing size limits.
- **Web scraping & HTTP clients**: SSRF to `127.0.0.1`/`::1`/`169.254.169.254`/RFC1918 (including **`302` redirects** and DNS rebinding), unbounded response body reads, untrusted HTML rendered unescaped (XSS).
- **PowerShell 5.1/7**: `Invoke-Expression` (`iex`), unquoted path interpolation, ZipSlip in `ExtractToFile`, piped secrets in argv/logs.
- **Secrets & supply chain**: committed tokens/`.env`, deprecated npm packages, copyleft (GPL/AGPL) dependencies when permissive (MIT/Apache-2.0/BSD) is required, unpinned `curl | sh` downloads.

## 4. Reporting Format
Sort highest severity first (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`):
- **Location**: `file:line`
- **Trust boundary & minimal exploit**: exact input/header/file that triggers it
- **Reachability**: reachable / conditional / dismissed (with reason)
- **Smallest safe fix**: minimal patch preserving existing API/CLI contracts

## Reference Index
- [references/exploit-checks.md](references/exploit-checks.md) — concrete `Bad` vs `Good` snippets for subprocess, SQL, ZipSlip/TarSlip, SSRF redirect checks, PowerShell, and CVE/license triage.
