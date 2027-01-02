# Native PowerShell argument completer for AgenticContext CLIs.
Register-ArgumentCompleter -Native -CommandName @(
    'agentic-context', 'agentic-context.cmd',
    'agent-memory', 'agent-memory.cmd',
    'agentic-doctor', 'agentic-doctor.cmd',
    'security-scan', 'security-scan.cmd',
    'ai-text-detect', 'ai-text-detect.cmd',
    'web-research', 'web-research.cmd'
) -ScriptBlock {
    param($wordToComplete, $commandAst, $cursorPosition)

    $tokens = @($commandAst.CommandElements | ForEach-Object { $_.Extent.Text })
    if ($tokens.Count -ge 2 -and $tokens[0] -in @('&', '.')) {
        $tokens = @($tokens[1..($tokens.Count - 1)])
    }
    $rawExe = if ($tokens.Count -ge 1) { $tokens[0].Trim("'", '"') } else { 'agentic-context' }
    $exeName = [IO.Path]::GetFileNameWithoutExtension($rawExe)
    $argIdx = if ([string]::IsNullOrEmpty($wordToComplete)) { $tokens.Count } else { $tokens.Count - 1 }
    $prev = if ($argIdx -ge 1 -and ($argIdx - 1) -lt $tokens.Count) { $tokens[$argIdx - 1] } else { '' }

    # Path-valued flags return filesystem completions
    if ($prev -in @('--home', '--out', '--store', '--repo', '--html-file', '--global-md', '--json-in', '--report', '--json-out', '--venv')) {
        $dirOnly = $prev -in @('--home', '--store', '--repo') -or ($prev -eq '--out' -and $tokens.Count -ge 2 -and $tokens[1] -eq 'build-plugin')
        $items = if ($dirOnly) {
            Get-ChildItem -Directory -Path "$wordToComplete*" -ErrorAction SilentlyContinue
        } else {
            Get-ChildItem -Path "$wordToComplete*" -ErrorAction SilentlyContinue
        }
        $items | ForEach-Object {
            $val = if ($_.FullName -match '\s') { "'" + $_.FullName.Replace("'", "''") + "'" } else { $_.FullName }
            [System.Management.Automation.CompletionResult]::new($val, $_.Name, 'ProviderItem', $_.FullName)
        }
        return
    }

    $memCmds = @('list', 'recall', 'read', 'write', 'update', 'feedback', 'forget', 'stats', 'consolidate', 'sync', 'audit', 'reindex')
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
        'audit'       = @('--repo', '--threshold', '--json', '--store')
        'forget'      = @('--store')
        'reindex'     = @('--store')
    }
    $topCmds = @('help', 'version', 'update', 'status', 'doctor', 'budget', 'usage', 'harden-repo', 'repo', 'skills', 'browser', 'mcp', 'tools', 'extensions', 'ext', 'env', 'memory', 'scan', 'lint-os', 'impact', 'coverage', 'log', 'sync-prefs', 'build-plugin', 'install', 'uninstall', 'completion')

    $memSub = if ($exeName -eq 'agent-memory' -and $tokens.Count -ge 2) { $tokens[1] } elseif ($tokens.Count -ge 3 -and $tokens[1] -eq 'memory') { $tokens[2] } else { '' }
    $candidates = @()
    if ($prev -eq '--scope') {
        if ($tokens.Count -ge 2 -and $tokens[1] -eq 'skills') {
            $candidates = @('user', 'project')
        } elseif ($memSub -eq 'write') {
            $candidates = @('global', 'project')
        } else {
            $candidates = @('all', 'global', 'project')
        }
    } elseif ($prev -eq '--kind') {
        $candidates = @('preference', 'lesson', 'decision', 'fact', 'pattern', 'pitfall')
    } elseif ($prev -eq '--pinned' -and $memSub -eq 'update') {
        $candidates = @('true', 'false')
    } elseif ($prev -eq '--agent') {
        $candidates = @('all', 'agy', 'claude', 'codex', 'copilot', 'cursor', 'vscode')
    } elseif ($prev -eq '--client') {
        $candidates = @('claude', 'agy', 'gemini', 'codex', 'copilot', 'vscode', 'cursor', 'generic', 'rulesync')
    } elseif ($prev -eq '--provider') {
        $candidates = @('all', 'agy', 'claude', 'codex', 'cursor')
    } elseif ($prev -eq '--mode') {
        $candidates = @('notify', 'ask')
    } elseif ($prev -eq '--visibility') {
        $candidates = @('all', 'public', 'private')
    } elseif ($prev -eq '--format') {
        $candidates = @('text', 'markdown', 'json')
    } elseif ($prev -eq '--lang') {
        $candidates = @('auto', 'en', 'pl')
    } elseif ($prev -eq '--profile') {
        $candidates = @('small', 'balanced', 'best')
    } elseif ($exeName -eq 'agentic-doctor') {
        $candidates = @('--fix', '--home', '--json', '-h', '--help')
    } elseif ($exeName -eq 'security-scan') {
        $candidates = @('--all', '-h', '--help')
    } elseif ($exeName -eq 'ai-text-detect') {
        $candidates = @('--json', '--lang', '-h', '--help')
    } elseif ($exeName -eq 'web-research') {
        if ($argIdx -le 1) {
            $candidates = if ($wordToComplete -like '-*') { @('--version', '-h', '--help') } else { @('search', 'fetch') }
        } elseif ($tokens[1] -eq 'search') {
            $candidates = @('--max', '--region', '--json', '-h', '--help')
        } elseif ($tokens[1] -eq 'fetch') {
            $candidates = @('--max-chars', '--format', '--timeout', '--no-cache', '--allow-private', '--html-file', '--stdin', '-h', '--help')
        }
    } elseif ($exeName -eq 'agent-memory') {
        if ($argIdx -le 1) {
            $candidates = if ($wordToComplete -like '-*') { @('--store', '-h', '--help') } else { $memCmds }
        } else {
            $sub = $tokens[1]
            $candidates = if ($memFlags.ContainsKey($sub)) { $memFlags[$sub] } else { @('--store') }
        }
    } else {
        if ($argIdx -le 1) {
            $candidates = if ($wordToComplete -like '-*') { @('-h', '--help', '--version') } else { $topCmds }
        } else {
            $cmd = $tokens[1]
            switch ($cmd) {
                'help'         { $candidates = $topCmds }
                'update'       { $candidates = @('--dry-run', '--force', '-y', '--yes', '--defaults', '--antigravity-plugin', '--with-git-hook', '-h', '--help') }
                'version'      { $candidates = @('--json', '-h', '--help') }
                'status'       { $candidates = @('--json', '-h', '--help') }
                'doctor'       { $candidates = @('--fix', '--home', '--json', '-h', '--help') }
                'budget'       { $candidates = @('--home', '--bench', '--json', '-h', '--help') }
                'usage'        {
                    $usageFlags = @('--provider', '--refresh', '--weekly', '--session', '--mode', '--home', '--json', '-h', '--help')
                    if ($argIdx -eq 2 -and [string]::IsNullOrEmpty($wordToComplete)) {
                        $candidates = @('guard') + $usageFlags
                    } elseif ($argIdx -eq 2 -and $wordToComplete -notlike '-*') {
                        $candidates = @('guard')
                    } elseif ($tokens.Count -ge 3 -and $tokens[2] -eq 'guard' -and $argIdx -eq 3 -and $wordToComplete -notlike '-*') {
                        $candidates = @('status', 'enable', 'disable')
                    } else {
                        $candidates = $usageFlags
                    }
                }
                'harden-repo'  { $candidates = @('--all', '--visibility', '--dry-run', '--json', '-h', '--help') }
                'repo'         {
                    if ($argIdx -le 2) {
                        $candidates = @('tree', 'read', 'ml-search', 'setup-models', '-h', '--help')
                    } elseif ($tokens.Count -ge 3 -and $tokens[2] -eq 'setup-models' -and $argIdx -eq 3) {
                        $candidates = @('small', 'balanced', 'best')
                    } else {
                        $candidates = @('--path', '--ref', '--recursive', '--limit', '--offset', '--max-chars', '--language', '--min-stars', '--pushed-within', '--profile', '--no-ext-check', '--json', '-h', '--help')
                    }
                }
                'skills'       {
                    if ($argIdx -le 2) {
                        $candidates = @('sync', 'list', 'search', 'get', 'install', 'lint', 'sources', '-h', '--help')
                    } elseif ($tokens.Count -ge 3 -and $tokens[2] -eq 'sources' -and $argIdx -eq 3) {
                        $candidates = @('list', 'add', 'enable', 'disable', 'remove')
                    } else {
                        $candidates = @('--kind', '--source', '--limit', '--force', '--client', '--scope', '--overwrite', '--accept-risks', '--no-ext-check', '--json', '-h', '--help')
                    }
                }
                'browser'      {
                    if ($argIdx -le 2) {
                        $candidates = @('open', 'snapshot', 'act', 'navigate', 'extract', 'tabs', 'cookies', 'stop', '-h', '--help')
                    }
                }
                'mcp'          {
                    if ($argIdx -le 2) {
                        $candidates = @('serve', '-h', '--help')
                    } else {
                        $candidates = @('--home', '--no-ext-check', '-h', '--help')
                    }
                }
                'tools'        {
                    if ($argIdx -le 2) {
                        $candidates = @('list', 'enable', 'disable', '-h', '--help')
                    } else {
                        $candidates = @('--agent', '--home', '--json', '-h', '--help')
                    }
                }
                { $_ -in @('extensions', 'ext') } {
                    if ($argIdx -le 2) {
                        $candidates = @('list', 'select', 'install', 'remove', 'info', 'confirm', '-h', '--help')
                    } elseif ($wordToComplete -like '-*') {
                        $candidates = @('-y', '--yes', '--ask', '--purge', '--profile', '--no-network', '--home', '--json', '-h', '--help')
                    } elseif ($tokens.Count -ge 3 -and $tokens[2] -eq 'confirm') {
                        $candidates = @('status', 'reset', 'skip')
                    } else {
                        $candidates = @('repos', 'skills-hub', 'web-browser', 'stealth-browser', 'ml-repo-search', 'mcp-bridge', 'agensi', 'cross-os-ci', 'code-analysis', 'data-and-llms', 'writing-prose')
                    }
                }
                'env'          {
                    if ($argIdx -le 2) {
                        $candidates = @('list', 'edit', 'set', 'reset', '--home', '--json', '-h', '--help')
                    } elseif ($wordToComplete -like '-*') {
                        $candidates = @('--browse', '--default', '--home', '--json', '-h', '--help')
                    } elseif ($argIdx -eq 3) {
                        $candidates = @('AGENTIC_CONTEXT_DIR', 'CLAUDE_GLOBAL_DIR', 'APPFORGE_MEMORY_DIR', 'AGENTIC_LOCAL_GUARDS_FILE')
                    }
                }
                'scan'         { $candidates = @('--all', '-h', '--help') }
                'lint-os'      { $candidates = @('--shells', '--completions', '--json', '-h', '--help') }
                'impact'       { $candidates = @('--json', '-h', '--help') }
                'coverage'     { $candidates = @('--json-in', '--run', '--cmd', '--venv', '--report', '--json-out', '--min-miss', '--top', '--by-fn', '--json', '-h', '--help') }
                'log'          {
                    if ($argIdx -le 2) {
                        $candidates = @('search', 'section', 'line', '-h', '--help')
                    } elseif ($tokens.Count -ge 3 -and $tokens[2] -eq 'search') {
                        $candidates = @('-i', '--ignore-case', '-C', '--context', '--limit', '--max-chars', '--json', '-h', '--help')
                    } elseif ($tokens.Count -ge 3 -and $tokens[2] -eq 'section') {
                        $candidates = @('--start', '--end', '--max-lines', '-h', '--help')
                    } elseif ($tokens.Count -ge 3 -and $tokens[2] -eq 'line') {
                        $candidates = @('--field', '--max-chars', '-h', '--help')
                    }
                }
                'sync-prefs'   { $candidates = @('--check', '--write', '--global-md', '--out', '-h', '--help') }
                'build-plugin' { $candidates = @('--out', '--no-mcp', '--validate', '-h', '--help') }
                'install'      {
                    if ($prev -eq '--extensions') {
                        $candidates = @('repos', 'skills-hub', 'web-browser', 'stealth-browser', 'ml-repo-search', 'mcp-bridge', 'agensi', 'cross-os-ci', 'code-analysis', 'data-and-llms', 'writing-prose')
                    } else {
                        $candidates = @('--home', '--antigravity-plugin', '--with-git-hook', '-y', '--yes', '--defaults', '--deps-approved', '--extensions', '--all-extensions', '--select-extensions', '--reconfigure-env', '--quiet-notes', '-h', '--help')
                    }
                }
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

    $isPathFallback = ($wordToComplete -notlike '-*') -and (
        $exeName -in @('security-scan', 'ai-text-detect') -or
        ($exeName -eq 'agentic-context' -and $tokens.Count -ge 2 -and (
            ($tokens[1] -in @('scan', 'lint-os', 'impact') -and $argIdx -ge 2) -or
            ($tokens[1] -eq 'env' -and $argIdx -ge 4)
        ))
    )
    if ($isPathFallback) {
        Get-ChildItem -Path "$wordToComplete*" -ErrorAction SilentlyContinue | ForEach-Object {
            $val = if ($_.FullName -match '\s') { "'" + $_.FullName.Replace("'", "''") + "'" } else { $_.FullName }
            [System.Management.Automation.CompletionResult]::new($val, $_.Name, 'ProviderItem', $_.FullName)
        }
        return
    }

    $candidates | Where-Object { $_ -like "$wordToComplete*" } | ForEach-Object {
        [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
    }
}
