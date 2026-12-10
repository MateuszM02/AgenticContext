# Windows uninstaller for AgenticContext: reverts configs, User env vars/Path, launchers, tools, caches, node_modules, and tracked winget packages.
param(
    [string]$Dir = $(if ($PSScriptRoot) { $PSScriptRoot } else { Join-Path $HOME 'Pulpit\MateuszM02\AgenticContext' }),
    [switch]$KeepSystemDeps,
    [switch]$KeepNodeModules,
    [switch]$KeepTools
)
$ErrorActionPreference = 'Stop'

$ManifestPath = Join-Path $HOME '.local\state\agentic-context\install-manifest.json'
$SystemPkgs = @()
if (Test-Path $ManifestPath) {
    $data = Get-Content $ManifestPath -Raw | ConvertFrom-Json
    if ($data.PSObject.Properties['system_packages'] -and $data.system_packages) {
        $SystemPkgs = @($data.system_packages)
    }
}

$pyArgs = @('-I', (Join-Path $Dir 'uninstall.py'), '--keep-manifest')
if ($KeepNodeModules) { $pyArgs += '--keep-node-modules' }
if ($KeepTools) { $pyArgs += '--keep-tools' }
& python @pyArgs
if ($LASTEXITCODE -ne 0) { throw "uninstall.py failed with exit code $LASTEXITCODE" }

if (-not $KeepSystemDeps -and $SystemPkgs.Count -gt 0 -and (Get-Command winget -ErrorAction SilentlyContinue)) {
    foreach ($id in $SystemPkgs) {
        Write-Host "Uninstalling $id"
        winget uninstall -e --id $id --silent --accept-source-agreements *> $null
    }
}

if (Test-Path $ManifestPath) {
    Remove-Item $ManifestPath -Force
    $stateDir = Split-Path -Parent $ManifestPath
    if ((Test-Path $stateDir) -and -not (Get-ChildItem $stateDir -Force)) {
        Remove-Item $stateDir -Force
    }
}

Write-Host "Done. Restart open terminals and agents. Repo folder preserved at $Dir."
