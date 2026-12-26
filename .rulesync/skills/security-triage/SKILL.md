---
name: security-triage
description: Read-only threat-modeling and SAST triage playbook pairing with security-scan across Python, FastAPI, scraping, and PS1 repos.
allowed-tools: Read Grep Glob Bash
---
# Security Triage Playbook

Read-only workflow for triaging `security-scan` (Trivy + Opengrep) findings and reviewing high-risk code paths.

## Workflow
1. **Run offline baseline**: `security-scan <path>` (add `--all` for release reviews). Note explicitly if Trivy's DB is offline.
2. **Classify trust boundaries**: untrusted HTTP/HTML/scraped inputs, CLI args, archive extracts (ZipSlip/TarSlip), SQL queries, shell invocations, localhost APIs, and cloud-synced files.
3. **Verify exploitability before flagging**:
   - Command injection: check `shell=True`, unquoted PowerShell interpolation, or untrusted argv options (`--` separator).
   - SQL injection: require parameterized `?` placeholders (never f-strings for values).
   - Path traversal: verify `resolve()` + `root in target.parents` on zip/tar extracts and file endpoints.
   - SSRF / scraping: reject private/loopback/link-local redirects when fetching user-supplied URLs.
   - Secrets & deps: confirm no committed keys, check permissive licenses (MIT/Apache-2.0/BSD), and separate reachable CVEs from unused transitive dev deps.
4. **Report concisely**: severity (`CRITICAL`/`HIGH`/`MEDIUM`/`LOW`), `file:line`, minimal exploit condition, and smallest safe fix.
