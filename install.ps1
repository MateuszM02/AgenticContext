# Windows setup for AgenticContext: checks missing Core dependencies (with a first-install approval gate),
# installs missing tools with winget, clones or updates the repo, and runs install.py.
# Rerun any time; it pulls the repo and reapplies everything.
[CmdletBinding()]
param(
    [Parameter(Position = 0)][string]$Dir = '',
    [switch]$AntigravityPlugin,
    [switch]$WithGitHook,
    [Alias('Defaults')][switch]$Yes,
    [switch]$ReconfigureEnv,
    [switch]$DepsApproved,
    [string[]]$Extensions = @(),
    [switch]$AllExtensions,
    [switch]$SelectExtensions,
    [switch]$QuietNotes,
    [Alias('Home')][string]$TargetHome,
    [switch]$Help
)
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

if ($Dir -like '-*') {
    throw "Unknown option: $Dir (run with -Help for usage)"
}
if (-not $Dir) {
    if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot 'install.py')) -and (Test-Path (Join-Path $PSScriptRoot '.git'))) {
        $Dir = $PSScriptRoot
    } else {
        $Dir = Join-Path $HOME 'AgenticContext'
    }
}

if ($Help) {
    Write-Host @'
Usage: install.ps1 [options]

Checks missing Core dependencies (first-install approval gate), installs missing tools with winget,
clones or updates AgenticContext, and runs install.py.

Options:
  -Dir PATH            clone or update repository at PATH
  -AntigravityPlugin   install Antigravity bundle as a plugin
  -WithGitHook         install global git pre-commit hook
  -Yes / -Defaults     accept defaults and Core dependency installs without prompting
  -ReconfigureEnv      re-prompt all managed env vars (default vs File Explorer)
  -DepsApproved        skip first-install dependency approval prompt
  -Extensions LIST     comma-separated extension IDs to install
  -AllExtensions       install all 11 optional extensions
  -SelectExtensions    open interactive extension picker
  -QuietNotes          suppress release notes output
  -Home PATH           pass --home PATH to install.py
  -Help                show this help message and exit
'@
    exit 0
}

function Update-Path {
    $sysPath = @([Environment]::GetEnvironmentVariable('Path', 'Machine'), [Environment]::GetEnvironmentVariable('Path', 'User')) | Where-Object { $_ }
    $curParts = @($env:Path -split ';' | Where-Object { $_ })
    $merged = @()
    foreach ($part in (@(($sysPath -join ';') -split ';') + $curParts)) {
        $trim = $part.Trim()
        if ($trim -and ($merged -notcontains $trim)) { $merged += $trim }
    }
    $env:Path = $merged -join ';'
}

function Test-Tool([string]$Cmd, [scriptblock]$Ok) {
    if (-not (Get-Command $Cmd -ErrorAction SilentlyContinue)) { return $false }
    try { return [bool](& $Ok) } catch { return $false }
}

$ManifestPath = [IO.Path]::Combine($HOME, '.local', 'state', 'agentic-context', 'install-manifest.json')
$LocalBin = [IO.Path]::Combine($HOME, '.local', 'bin')
$RulesCommitFile = [IO.Path]::Combine($HOME, '.cache', 'agentic-context', 'opengrep-rules', '.commit')

function Invoke-NativeQuiet([scriptblock]$Body) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $Body *> $null } finally { $ErrorActionPreference = $prev }
}

function Invoke-NativeChecked([scriptblock]$Body) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $Body } finally { $ErrorActionPreference = $prev }
}

function Get-Python310Exe {
    foreach ($name in @('python', 'python3')) {
        $cmds = @(Get-Command $name -All -ErrorAction SilentlyContinue)
        foreach ($c in $cmds) {
            if ($c.Source -like '*\Microsoft\WindowsApps\*') { continue }
            $prev = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            try { $ver = (& $c.Source --version 2>&1) -join ' ' } catch { $ver = '' } finally { $ErrorActionPreference = $prev }
            if ($ver -match 'Python 3\.(1[0-9]|[2-9]\d)') { return $c.Source }
        }
    }
    return $null
}

function Test-FirstInstall {
    if (-not (Test-Path $ManifestPath)) { return $true }
    try {
        $raw = Get-Content $ManifestPath -Raw -Encoding UTF8
        if (-not $raw.Trim()) { return $true }
        $data = $raw | ConvertFrom-Json
        return -not ($data.PSObject.Properties['version'] -and [string]$data.version)
    } catch {
        return $true
    }
}

function Record-SystemPkg([string]$Id) {
    $dir = Split-Path -Parent $ManifestPath
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    $data = $null
    if (Test-Path $ManifestPath) {
        try { $data = Get-Content $ManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json } catch { $data = $null }
    }
    if (-not $data) { $data = [pscustomobject]@{} }
    $pkgs = @()
    if ($data.PSObject.Properties['system_packages'] -and $data.system_packages) { $pkgs = @($data.system_packages) }
    if ($pkgs -notcontains $Id) { $pkgs += $Id }
    $data | Add-Member -NotePropertyName 'system_packages' -NotePropertyValue $pkgs -Force
    $json = ($data | ConvertTo-Json -Depth 5) + "`n"
    $tmp = "$ManifestPath.tmp-$PID"
    [System.IO.File]::WriteAllText($tmp, $json, [System.Text.UTF8Encoding]::new($false))
    Move-Item -Path $tmp -Destination $ManifestPath -Force
}

function Get-MissingCoreDeps {
    $items = @()
    if (-not (Test-Tool git { $true })) { $items += @{ Label = 'git'; Mb = 25 } }
    if (-not (Test-Tool gh { $true })) { $items += @{ Label = 'GitHub CLI (gh)'; Mb = 15 } }
    if (-not (Get-Python310Exe)) { $items += @{ Label = 'Python 3.10+'; Mb = 45 } }
    if (-not (Test-Tool node { [version](node --version).TrimStart('v') -ge [version]'22.22.0' })) { $items += @{ Label = 'Node.js 22.22+ (LTS)'; Mb = 35 } }
    if (-not (Test-Path (Join-Path $Dir 'node_modules\.lock-sha256'))) { $items += @{ Label = 'npm tools (rulesync, tsserver, pyright)'; Mb = 85 } }
    foreach ($t in @(@{ Name = 'rtk'; Mb = 6 }, @{ Name = 'trivy'; Mb = 45 }, @{ Name = 'opengrep'; Mb = 55 }, @{ Name = 'mcpls'; Mb = 12 })) {
        $inBin = Test-Path (Join-Path $LocalBin "$($t.Name).exe")
        if (-not $inBin -and -not (Get-Command $t.Name -ErrorAction SilentlyContinue)) {
            $items += @{ Label = $t.Name; Mb = $t.Mb }
        }
    }
    if (-not (Test-Path $RulesCommitFile)) { $items += @{ Label = 'opengrep-rules YAML bundle'; Mb = 10 } }
    return ,$items
}

function Install-Tool([string]$Cmd, [string]$Id, [scriptblock]$Ok = { $true }) {
    if (Test-Tool $Cmd $Ok) { return }
    Write-Host "Installing $Id"
    winget install -e --id $Id --silent --accept-source-agreements --accept-package-agreements
    if ($LASTEXITCODE -ne 0) { throw "winget install $Id failed with exit code $LASTEXITCODE" }
    Update-Path
    if (-not (Test-Tool $Cmd $Ok)) {
        $found = (Get-Command $Cmd -ErrorAction SilentlyContinue).Source
        throw "$Cmd is still missing or too old after installing $Id (found: $found). Remove the old one and rerun."
    }
    Record-SystemPkg $Id
}

$pyArgs = @('-I', (Join-Path $Dir 'install.py'))
if (-not $TargetHome) {
    $firstInstall = Test-FirstInstall
    $missing = Get-MissingCoreDeps
    $totalMb = 0
    foreach ($it in $missing) { $totalMb += [int]$it.Mb }
    if ($missing.Count -gt 0) {
        if ($firstInstall) {
            Write-Host 'Missing Core dependencies to install:'
            foreach ($it in $missing) {
                Write-Host ("  - {0,-42} ~{1} MB" -f $it.Label, $it.Mb)
            }
            Write-Host "Total estimated download: ~$totalMb MB"
            $autoInstall = $Yes -or $DepsApproved -or ($env:AGENTIC_CONTEXT_AUTO_INSTALL -eq '1')
            if (-not $autoInstall) {
                if ([Console]::IsInputRedirected -or -not [Environment]::UserInteractive) {
                    Write-Host 'Non-interactive first install requires -Yes / -Defaults / -DepsApproved.'
                    exit 1
                }
                $reply = Read-Host 'Proceed with installation? [y/N]'
                if ($reply -notin @('y', 'Y', 'yes', 'YES')) {
                    Write-Host 'Installation aborted.'
                    exit 1
                }
            }
            $DepsApproved = $true
        } else {
            Write-Host "Installing missing/new Core dependency(s) without prompting ($($missing.Count) item(s), ~$totalMb MB)."
        }
    }

    Install-Tool git Git.Git
    Install-Tool gh GitHub.cli
    if (-not (Get-Python310Exe)) {
        Invoke-NativeQuiet { winget show -e --id Python.Python.3.14 --accept-source-agreements }
        $pyId = if ($LASTEXITCODE -eq 0) { 'Python.Python.3.14' } else { 'Python.Python.3.13' }
        Install-Tool python $pyId { [bool](Get-Python310Exe) }
    }
    Install-Tool node OpenJS.NodeJS.LTS { [version](node --version).TrimStart('v') -ge [version]'22.22.0' }

    Invoke-NativeQuiet { gh auth status }
    if ($LASTEXITCODE -ne 0 -and -not $Yes -and ($env:AGENTIC_CONTEXT_AUTO_INSTALL -ne '1') -and -not [Console]::IsInputRedirected -and [Environment]::UserInteractive) {
        Invoke-NativeChecked { gh auth login -w -p https }
        if ($LASTEXITCODE -ne 0) { Write-Host 'note: continuing without gh login (some GitHub features require auth).' }
    }

    if (Test-Path (Join-Path $Dir '.git')) {
        Invoke-NativeChecked { git -C $Dir pull --ff-only }
        if ($LASTEXITCODE -ne 0) { throw "git pull failed with exit code $LASTEXITCODE" }
    } else {
        Invoke-NativeQuiet { gh auth status }
        if ($LASTEXITCODE -eq 0) {
            Invoke-NativeChecked { gh repo clone MateuszM02/AgenticContext $Dir }
        } else {
            Invoke-NativeChecked { git clone https://github.com/MateuszM02/AgenticContext.git $Dir }
        }
        if ($LASTEXITCODE -ne 0) { throw "repo clone failed with exit code $LASTEXITCODE" }
    }
}

if ($AntigravityPlugin) { $pyArgs += '--antigravity-plugin' }
if ($WithGitHook) { $pyArgs += '--with-git-hook' }
if ($Yes) { $pyArgs += '--defaults' }
if ($ReconfigureEnv) { $pyArgs += '--reconfigure-env' }
if ($DepsApproved) { $pyArgs += '--deps-approved' }
if ($Extensions -and $Extensions.Count -gt 0) {
    $extJoined = ($Extensions | ForEach-Object { $_.Trim() } | Where-Object { $_ }) -join ','
    if ($extJoined) { $pyArgs += @('--extensions', $extJoined) }
}
if ($AllExtensions) { $pyArgs += '--all-extensions' }
if ($SelectExtensions) { $pyArgs += '--select-extensions' }
if ($QuietNotes) { $pyArgs += '--quiet-notes' }
if ($TargetHome) { $pyArgs += @('--home', $TargetHome) }
$pyExe = Get-Python310Exe
if (-not $pyExe) { $pyExe = 'python' }
Invoke-NativeChecked { & $pyExe @pyArgs }
if ($LASTEXITCODE -ne 0) { throw "install.py failed with exit code $LASTEXITCODE" }
