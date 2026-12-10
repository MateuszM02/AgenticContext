# Windows setup for AgenticContext: installs missing tools with winget, clones or updates the repo, runs install.py.
# Rerun any time; it pulls the repo and reapplies everything. The one-line command for a new PC is in README.md.
param([string]$Dir = $(if ($PSScriptRoot) { $PSScriptRoot } else { Join-Path $HOME 'Pulpit\MateuszM02\AgenticContext' }))
$ErrorActionPreference = 'Stop'

function Update-Path {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}

function Test-Tool([string]$Cmd, [scriptblock]$Ok) {
    if (-not (Get-Command $Cmd -ErrorAction SilentlyContinue)) { return $false }
    try { return [bool](& $Ok) } catch { return $false }
}

function Install-Tool([string]$Cmd, [string]$Id, [scriptblock]$Ok = { $true }) {
    if (Test-Tool $Cmd $Ok) { return }
    Write-Host "Installing $Id"
    winget install -e --id $Id --silent --accept-source-agreements --accept-package-agreements
    Update-Path
    if (-not (Test-Tool $Cmd $Ok)) {
        $found = (Get-Command $Cmd -ErrorAction SilentlyContinue).Source
        throw "$Cmd is still missing or too old after installing $Id (found: $found). Remove the old one and rerun."
    }
}

Install-Tool git Git.Git
Install-Tool gh GitHub.cli
Install-Tool python Python.Python.3.13 { (python --version 2>&1) -match 'Python 3\.(1[0-9]|[2-9]\d)' }
Install-Tool node OpenJS.NodeJS.LTS { [version](node --version).TrimStart('v') -ge [version]'22.22.0' }
Install-Tool claude Anthropic.ClaudeCode

gh auth status *> $null
if ($LASTEXITCODE -ne 0) { gh auth login -w -p https }

if (Test-Path (Join-Path $Dir '.git')) {
    git -C $Dir pull --ff-only
} else {
    gh repo clone MateuszM02/AgenticContext $Dir
}
python -I (Join-Path $Dir 'install.py')
if ($LASTEXITCODE -ne 0) { throw "install.py failed with exit code $LASTEXITCODE" }
