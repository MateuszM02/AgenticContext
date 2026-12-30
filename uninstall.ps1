# AgenticContext uninstaller for Windows 10/11. Reverses install.ps1.
#
#   powershell -ExecutionPolicy Bypass -File AgenticContext\uninstall.ps1
#   agentic-context uninstall
#
# Always removes AgenticContext configs, rules, skills, subagents, hooks, completions, launchers, and caches.
# Asks first (Enter = yes) before removing shared CLI tools (rtk, trivy, opengrep, mcpls, codebase-memory-mcp,
# web-research, and optional CLIs) and before uninstalling tracked winget packages.
# Never deletes your user-owned MCP servers/hooks, shared memory store, Antigravity Marketplace plugins, or this folder.
#
# Environment variables:
#   AGENTIC_CONTEXT_AUTO_UNINSTALL=1   answer yes to every question (remove everything managed)
[CmdletBinding()]
param(
    [Parameter(Position = 0)][string]$Dir = '',
    [Alias('Home')][string]$TargetHome = '',
    [switch]$Yes,
    [switch]$KeepSystemDeps,
    [switch]$KeepNodeModules,
    [switch]$KeepTools,
    [switch]$Help
)
$ErrorActionPreference = 'Continue'

if ($Dir -like '-*') {
    throw "Unknown option: $Dir (run with -Help for usage)"
}
if (-not $Dir) {
    $Dir = if ($PSScriptRoot) { $PSScriptRoot } else { Join-Path $HOME 'AgenticContext' }
}

if ($Help) {
    Write-Host @'
Usage: uninstall.ps1 [options]

Always removes AgenticContext configs, hooks, rules, skills, subagents, completions, launchers, and caches.
Prompts (Enter = yes) before removing shared CLI tools or tracked winget packages.

Options:
  -Dir PATH           AgenticContext repository directory
  -Home PATH          operate on PATH instead of $HOME (non-interactive)
  -Yes                answer yes to every prompt
  -KeepTools          keep shared CLI tools (rtk, trivy, opengrep, mcpls, codebase-memory-mcp, web-research)
  -KeepNodeModules    keep repo node_modules\
  -KeepSystemDeps     keep winget packages recorded in install-manifest.json
  -Help               show this help message and exit

Environment:
  AGENTIC_CONTEXT_AUTO_UNINSTALL=1   answer yes to every prompt automatically
'@
    exit 0
}

function Confirm-Step([string]$question) {
    if ($Yes -or $env:AGENTIC_CONTEXT_AUTO_UNINSTALL -eq '1') {
        Write-Host "$question yes (automatic)"
        return $true
    }
    if (-not [Environment]::UserInteractive -or [Console]::IsInputRedirected) { return $false }
    $answer = Read-Host "$question [Y/n]"
    return -not ($answer -match '^\s*n(o)?\s*$')
}

$EffectiveHome = if ($TargetHome) { $TargetHome } else { $HOME }
$ManifestPath = [IO.Path]::Combine($EffectiveHome, '.local', 'state', 'agentic-context', 'install-manifest.json')
$SystemPkgs = @()
if (Test-Path $ManifestPath) {
    try {
        $data = Get-Content $ManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($data -and $data.PSObject.Properties['system_packages'] -and $data.system_packages) {
            $SystemPkgs = @($data.system_packages)
        }
    } catch {
        Write-Warning "Ignoring corrupt install manifest at ${ManifestPath}: $($_.Exception.Message)"
    }
}

Write-Host 'Uninstalling AgenticContext...'

$pyArgs = @('-I', (Join-Path $Dir 'uninstall.py'), '--keep-manifest')
if ($TargetHome) { $pyArgs += @('--home', $TargetHome) }
if ($KeepNodeModules) { $pyArgs += '--keep-node-modules' }
if ($KeepTools) {
    $pyArgs += '--keep-tools'
} elseif (-not $TargetHome -and -not (Confirm-Step 'Remove shared CLI tools installed by AgenticContext (rtk, trivy, opengrep, mcpls, codebase-memory-mcp, web-research, optional CLIs)?')) {
    $pyArgs += '--keep-tools'
    Write-Host 'Kept shared CLI tools.'
}

$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pyCmd) { $pyCmd = Get-Command python3 -ErrorAction SilentlyContinue }
if (-not $pyCmd) {
    Write-Error 'python not found on PATH; cannot run uninstall.py'
    exit 1
}
& $pyCmd.Source @pyArgs
if ($LASTEXITCODE -ne 0) { throw "uninstall.py failed with exit code $LASTEXITCODE" }

if (-not $TargetHome -and -not $KeepSystemDeps -and $SystemPkgs.Count -gt 0 -and (Get-Command winget -ErrorAction SilentlyContinue)) {
    $pkgList = $SystemPkgs -join ', '
    if (Confirm-Step "Uninstall tracked winget packages ($pkgList)?") {
        foreach ($id in $SystemPkgs) {
            Write-Host "Uninstalling $id"
            winget uninstall -e --id $id --silent --accept-source-agreements *> $null
            if ($LASTEXITCODE -ne 0) { Write-Warning "winget uninstall $id exited with code $LASTEXITCODE" }
        }
    } else {
        Write-Host "Kept winget packages: $pkgList"
    }
}

if (Test-Path $ManifestPath) {
    Remove-Item $ManifestPath -Force -ErrorAction SilentlyContinue
    $stateDir = Split-Path -Parent $ManifestPath
    if ((Test-Path $stateDir) -and -not (Get-ChildItem $stateDir -Force)) {
        Remove-Item $stateDir -Force -ErrorAction SilentlyContinue
    }
}

Write-Host ''
Write-Host 'Done. Restart open terminals and coding agents.'
Write-Host "Preserved: user-owned MCP servers/hooks, shared memory store, Antigravity Marketplace plugins, and $Dir."
