# Native PowerShell argument completer for agentic-context, agent-memory, agentic-doctor, and security-scan.
Register-ArgumentCompleter -Native -CommandName @('agentic-context', 'agentic-context.cmd', 'agent-memory', 'agent-memory.cmd', 'agentic-doctor', 'agentic-doctor.cmd', 'security-scan', 'security-scan.cmd') -ScriptBlock {
    param($wordToComplete, $commandAst, $cursorPosition)

    $tokens = @($commandAst.CommandElements | ForEach-Object { $_.Extent.Text })
    $exeName = if ($tokens.Count -ge 1) { [IO.Path]::GetFileNameWithoutExtension($tokens[0]) } else { 'agentic-context' }
    $argIdx = if ([string]::IsNullOrEmpty($wordToComplete)) { $tokens.Count } else { $tokens.Count - 1 }
    $prev = if ($argIdx -ge 1 -and ($argIdx - 1) -lt $tokens.Count) { $tokens[$argIdx - 1] } else { '' }

    $memCmds = @('list', 'recall', 'read', 'write', 'update', 'feedback', 'forget', 'stats', 'consolidate', 'sync', 'reindex')
    $memFlags = @{
        'list'        = @('--scope', '--project', '--limit', '--json', '--store')
        'recall'      = @('--scope', '--project', '--limit', '--json', '--store')
        'read'        = @('--json', '--store')
        'write'       = @('--kind', '--title', '--body', '--tags', '--scope', '--project', '--pinned', '--force', '--store')
        'update'      = @('--title', '--body', '--tags', '--kind', '--pinned', '--store')
        'feedback'    = @('--helpful', '--wrong', '--store')
        'consolidate' = @('--max-entries', '--max-mb', '--json', '--store')
        'stats'       = @('--json', '--store')
        'sync'        = @('--json', '--store')
        'forget'      = @('--store')
        'reindex'     = @('--store')
    }

    $candidates = @()
    if ($prev -eq '--scope') {
        $candidates = @('all', 'global', 'project')
    } elseif ($prev -eq '--kind') {
        $candidates = @('fact', 'decision', 'gotcha', 'preference', 'convention', 'architecture')
    } elseif ($exeName -eq 'agentic-doctor') {
        $candidates = @('--fix', '--home', '--json', '-h', '--help')
    } elseif ($exeName -eq 'security-scan') {
        $candidates = @('--all', '-h', '--help')
    } elseif ($exeName -eq 'agent-memory') {
        if ($argIdx -le 1) {
            $candidates = if ($wordToComplete -like '-*') { @('--store', '-h', '--help') } else { $memCmds }
        } else {
            $sub = $tokens[1]
            $candidates = if ($memFlags.ContainsKey($sub)) { $memFlags[$sub] } else { @('--store') }
        }
    } else {
        $topCmds = @('help', 'version', 'update', 'status', 'doctor', 'memory', 'scan', 'sync-prefs', 'build-plugin', 'install', 'uninstall', 'completion')
        if ($argIdx -le 1) {
            $candidates = if ($wordToComplete -like '-*') { @('-h', '--help', '--version') } else { $topCmds }
        } else {
            $cmd = $tokens[1]
            switch ($cmd) {
                'update'       { $candidates = @('--dry-run', '--force', '--antigravity-plugin', '--with-git-hook') }
                'version'      { $candidates = @('--json') }
                'status'       { $candidates = @('--json') }
                'doctor'       { $candidates = @('--fix', '--home', '--json') }
                'scan'         { $candidates = @('--all') }
                'sync-prefs'   { $candidates = @('--check', '--write') }
                'build-plugin' { $candidates = @('--out', '--no-mcp', '--validate') }
                'install'      { $candidates = @('--home', '--antigravity-plugin', '--with-git-hook') }
                'uninstall'    { $candidates = @('-y', '--yes', '--keep-tools', '--keep-node-modules', '--keep-system-deps', '--home', '-h', '--help') }
                'completion'   { $candidates = @('zsh', 'bash', 'pwsh') }
                'memory'       {
                    if ($argIdx -le 2) {
                        $candidates = if ($wordToComplete -like '-*') { @('--store', '-h', '--help') } else { $memCmds }
                    } else {
                        $sub = $tokens[2]
                        $candidates = if ($memFlags.ContainsKey($sub)) { $memFlags[$sub] } else { @('--store') }
                    }
                }
            }
        }
    }

    $candidates | Where-Object { $_ -like "$wordToComplete*" } | ForEach-Object {
        [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
    }
}
