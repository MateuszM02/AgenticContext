# GitHub Actions 3-OS Reference & Pitfalls

## Verified Runner Hazards
- **Ubuntu 26.04 (`ubuntu-latest`) lacks Python `3.9` (`x64`)**: `actions/setup-python@v5` fails with `not found for Ubuntu 26.04`. Check `versions-manifest.json` before pinning versions; use `3.12+` on `ubuntu-latest` (or pin `ubuntu-24.04`) and enforce `3.9` on `macos-latest` (`darwin arm64`).
- **Windows `CreateProcessW` searches `System32\bash.exe` (WSL stub) before `PATH`**: prepending `C:\Program Files\Git\bin` to `$env:GITHUB_PATH` helps shell commands, but Python `subprocess.run(["bash", ...])` can still hit `System32\bash.exe` / `Sysnative\bash.exe`. Resolve explicit Git Bash (`agentic.common.find_bash()`) and resolve `.cmd` shims (`trivy`, `opengrep`) via `shutil.which()`.
- **Windows CRLF checkout breaks Unix shell/completion parity**: add `.gitattributes` with `*.sh text eol=lf`, `*.bash text eol=lf`, `*.zsh text eol=lf`, and extensionless Unix completions (`completions/_* text eol=lf`).
- **Windows `powershell.exe` (5.1) vs `pwsh` (7)**: test `.ps1` AST + `TabExpansion2` on **both** on `windows-latest`; write UTF-8 without BOM when appending to `$env:GITHUB_PATH` under `shell: pwsh`.
- **Ubuntu runners omit `zsh`**: guard `zsh -n` calls with `shutil.which("zsh")`.
- **Python on Windows**: `actions/setup-python@v5` provides `python` (not always `python3`); use `python -I` in cross-OS matrix steps.
- **Avoid raw `${{ ... }}` interpolation in `run:`**: pass event fields via `env:` to avoid shell-injection hazards.
- **Action Node runtime deprecations (`node20` -> `node24`)**: check live release tags via `gh api repos/actions/<name>/releases/latest --jq .tag_name` before upgrading pinned majors in workflow files.
- **Selective CI bucket parity**: keep every `scripts/test_*.py` and `hooks/test_*.py` mapped in `BUCKET_RULES` (never silently falling back to `full=True`), and keep every bucket invoking `install.py`/`rulesync` listed in `NODE_BUCKETS`.

## Inspection Commands
- Trigger manual full run: `gh workflow run ci.yml --ref main -f full=true`
- Watch run: `gh run watch <run-id> --interval 10`
- Download raw job log cleanly (strips WSL UTF-16 warnings): `gh api --allow-escape-sequences repos/<owner>/<repo>/actions/jobs/<job-id>/logs > job.log`
- Validate workflow locally before pushing: `actionlint .github/workflows/ci.yml`
