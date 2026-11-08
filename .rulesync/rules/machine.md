---
root: false
description: Facts about this machine
---
# This machine

- Windows 11. Claude's shell tool is Git Bash; the PowerShell tool is off. For cmdlets, run `powershell -NoProfile -Command "..."` (Windows PowerShell 5.1).
- `rg`, `jq`, `uv`, `pwsh`, `prettier` and `ruff` are not on PATH.
- `python` is 3.14 from msys64. `py` is the Windows launcher, 3.11.
- The console code page is not UTF-8. Set `PYTHONIOENCODING=utf-8` when Python reads or prints non-ASCII text.
- Quote paths with spaces. Use forward slashes in Node and Python code, and never hard-code `C:\Users\<name>`.
- The terminal `claude` and the desktop app's Claude Code are separate installs and can differ in version.
