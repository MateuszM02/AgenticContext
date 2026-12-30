# Windows setup for AgenticContext: installs missing tools with winget, clones or updates the repo, runs install.py.
# Rerun any time; it pulls the repo and reapplies everything. The one-line command for a new PC is in README.md.
[CmdletBinding()]
param(
    [Parameter(Position = 0)][string]$Dir = '',
    [switch]$AntigravityPlugin,
    [switch]$WithGitHook,
    [Alias('Defaults')][switch]$Yes,
    [switch]$ReconfigureEnv,
    [Alias('Home')][string]$TargetHome,
    [switch]$Help
)
$ErrorActionPreference = 'Stop'

if ($Dir -like '-*') {
    throw "Unknown option: $Dir (run with -Help for usage)"
}
if (-not $Dir) {
    $Dir = if ($PSScriptRoot) { $PSScriptRoot } else { Join-Path $HOME 'AgenticContext' }
}

if ($Help) {
    Write-Host @'
Usage: install.ps1 [options]

Installs missing tools with winget, clones or updates AgenticContext, and runs install.py.

Options:
  -Dir PATH            clone or update repository at PATH
  -AntigravityPlugin   install Antigravity bundle as a plugin
  -WithGitHook         install global git pre-commit hook
  -Yes / -Defaults     accept default paths for unconfigured env vars without prompting
  -ReconfigureEnv      re-prompt all managed env vars (default vs File Explorer)
  -Home PATH           pass --home PATH to install.py
  -Help                show this help message and exit
'@
    exit 0
}

function Update-Path {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}

function Test-Tool([string]$Cmd, [scriptblock]$Ok) {
    if (-not (Get-Command $Cmd -ErrorAction SilentlyContinue)) { return $false }
    try { return [bool](& $Ok) } catch { return $false }
}

$ManifestPath = [IO.Path]::Combine($HOME, '.local', 'state', 'agentic-context', 'install-manifest.json')

function Invoke-NativeQuiet([scriptblock]$Body) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $Body *> $null } finally { $ErrorActionPreference = $prev }
}

function Record-SystemPkg([string]$Id) {
    $dir = Split-Path -Parent $ManifestPath
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    $data = if (Test-Path $ManifestPath) { Get-Content $ManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json } else { [pscustomobject]@{} }
    if (-not $data) { $data = [pscustomobject]@{} }
    $pkgs = @()
    if ($data.PSObject.Properties['system_packages'] -and $data.system_packages) { $pkgs = @($data.system_packages) }
    if ($pkgs -notcontains $Id) { $pkgs += $Id }
    $data | Add-Member -NotePropertyName 'system_packages' -NotePropertyValue $pkgs -Force
    $json = ($data | ConvertTo-Json -Depth 5) + "`n"
    [System.IO.File]::WriteAllText($ManifestPath, $json, [System.Text.UTF8Encoding]::new($false))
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
    Record-SystemPkg $Id
}

Install-Tool git Git.Git
Install-Tool gh GitHub.cli
if (-not (Test-Tool python { (python --version 2>&1) -match 'Python 3\.(1[0-9]|[2-9]\d)' })) {
    Invoke-NativeQuiet { winget show -e --id Python.Python.3.14 }
    $pyId = if ($LASTEXITCODE -eq 0) { 'Python.Python.3.14' } else { 'Python.Python.3.13' }
    Install-Tool python $pyId { (python --version 2>&1) -match 'Python 3\.(1[0-9]|[2-9]\d)' }
}
Install-Tool node OpenJS.NodeJS.LTS { [version](node --version).TrimStart('v') -ge [version]'22.22.0' }
Install-Tool claude Anthropic.ClaudeCode

Invoke-NativeQuiet { gh auth status }
if ($LASTEXITCODE -ne 0) {
    gh auth login -w -p https
    if ($LASTEXITCODE -ne 0) { throw "gh auth login failed with exit code $LASTEXITCODE" }
}

if (Test-Path (Join-Path $Dir '.git')) {
    git -C $Dir pull --ff-only
    if ($LASTEXITCODE -ne 0) { throw "git pull failed with exit code $LASTEXITCODE" }
} else {
    gh repo clone MateuszM02/AgenticContext $Dir
    if ($LASTEXITCODE -ne 0) { throw "gh repo clone failed with exit code $LASTEXITCODE" }
}
$pyArgs = @('-I', (Join-Path $Dir 'install.py'))
if ($AntigravityPlugin) { $pyArgs += '--antigravity-plugin' }
if ($WithGitHook) { $pyArgs += '--with-git-hook' }
if ($Yes) { $pyArgs += '--defaults' }
if ($ReconfigureEnv) { $pyArgs += '--reconfigure-env' }
if ($TargetHome) { $pyArgs += @('--home', $TargetHome) }
& python @pyArgs
if ($LASTEXITCODE -ne 0) { throw "install.py failed with exit code $LASTEXITCODE" }
