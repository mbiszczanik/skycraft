<#
.SYNOPSIS
    Pester 5 tests asserting .gitignore contains the expected patterns and not the
    typo patterns that were removed.

.DESCRIPTION
    Guards the repo against three regressions:
      1. The '*.agent' and '*.github' patterns that were in .gitignore ignored
         files literally ending in '.agent' / '.github' (no matching use case in
         this repo, and '*.github' was most likely meant to be '.github/').
         They must not come back.
      2. The session scratch directory ('.patches/') must stay ignored so a
         clean 'git status' does not show transient working state.
      3. Tool run artefacts (lab cycle and guide drift) must stay ignored while
         the tools' source stays tracked. The tracked check passes --no-index,
         because 'git check-ignore' otherwise skips tracked files and would
         always report them as not ignored, so it could never fail.

    For (2) and (3) the test uses 'git check-ignore' rather than regexing the file, so
    it catches real matching behaviour including negations.

.EXAMPLE
    Invoke-Pester -Path .\tests\Gitignore.Tests.ps1

.NOTES
    Project: SkyCraft
#>

#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

BeforeAll {
    $script:RepoRoot  = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
    $script:Gitignore = Join-Path $script:RepoRoot '.gitignore'
    $script:GitignoreText = Get-Content -Raw -LiteralPath $script:Gitignore
}

Describe '.gitignore - typo regressions' {
    It 'does not contain the "*.agent" glob (no real use case in this repo)' {
        $script:GitignoreText | Should -Not -Match '(?m)^\*\.agent\s*$'
    }

    It 'does not contain the "*.github" glob (typo; was misread as ".github/")' {
        $script:GitignoreText | Should -Not -Match '(?m)^\*\.github\s*$'
    }
}

Describe '.gitignore - required ignore patterns' {
    It 'ignores the local patch scratch directory (.patches/)' {
        Push-Location $script:RepoRoot
        try {
            git check-ignore -q '.patches/example.patch'
            $LASTEXITCODE | Should -Be 0 -Because '.patches/ is a working-tree scratch dir and must not show up in git status'
        } finally { Pop-Location }
    }

    It 'still ignores compiled Bicep ARM output (**/bicep/*.json)' {
        Push-Location $script:RepoRoot
        try {
            git check-ignore -q 'module-2-networking/2.1-virtual-networks/bicep/main.json'
            $LASTEXITCODE | Should -Be 0 -Because 'compiled ARM templates are generated artefacts'
        } finally { Pop-Location }
    }

    It 'still ignores Azure credential file patterns' {
        Push-Location $script:RepoRoot
        try {
            git check-ignore -q 'credentials.json'
            $LASTEXITCODE | Should -Be 0
            git check-ignore -q 'secret.pfx'
            $LASTEXITCODE | Should -Be 0
        } finally { Pop-Location }
    }

    It 'ignores every lab cycle run artefact' {
        # These carry Az error streams and the deployment outputs each lab script echoes, which can
        # include a connection string or an access key, and nothing in them is redacted.
        $artefacts = @(
            'tools/lab-cycle-logs/2.1.deploy.log'
            'tools/lab-cycle-logs/lab-cycle-results.jsonl'
            'tools/lab-cycle-report.md'
            'tools/.lab-cycle-lock.json'
            'tools/.lab-cycle-state.json'
        )
        Push-Location $script:RepoRoot
        try {
            foreach ($artefact in $artefacts) {
                git check-ignore -q --no-index $artefact
                $LASTEXITCODE | Should -Be 0 -Because "$artefact is a run artefact and must never reach history"
            }
        } finally { Pop-Location }
    }

    It 'ignores every guide drift run artefact' {
        # Screenshots show the tenant name, user principal names and the subscription id; the saved
        # sign-in state is a session. Only the recording under tools/guide-drift/recordings/ is
        # committed (issue #189).
        $artefacts = @(
            'tools/guide-drift-logs/20261007-100000/results.jsonl'
            'tools/guide-drift-logs/20261007-100000/Step-1.1.6.png'
            'tools/guide-drift-logs/20261007-100000/blade-1.1.4-41.aria.txt'
            'tools/guide-drift-logs/20261007-100000/list-1.3.6-188.aria.txt'
            'tools/.guide-drift-state.json'
            'tools/.guide-drift-auth.json'
            'tools/.guide-drift-state.json.tmp'
            'tools/guide-drift/recordings/lab-1.1.json.tmp'
            'tools/guide-drift/__pycache__/decide.cpython-312.pyc'
            'tools/guide-drift/tests/__pycache__/test_decide.cpython-312.pyc'
        )
        Push-Location $script:RepoRoot
        try {
            foreach ($artefact in $artefacts) {
                git check-ignore -q --no-index $artefact
                $LASTEXITCODE | Should -Be 0 -Because "$artefact is a run artefact and must never reach history"
            }
        } finally { Pop-Location }
    }

    It 'does not ignore the tools'' source files' {
        # The other half of the rule. A pattern broad enough to swallow tools/*.ps1 would leave the
        # orchestrator untracked, and the mistake would only surface on a fresh clone.
        Push-Location $script:RepoRoot
        try {
            foreach ($tracked in 'tools/Invoke-LabCycle.ps1', 'tools/Remove-LabCycle.ps1', 'tools/lab-cycle-manifest.psd1',
                                 'tools/Invoke-GuideDrift.ps1', 'tools/guide-drift/parse.py', 'tools/guide-drift/recordings/lab-1.1.json') {
                git check-ignore -q --no-index $tracked
                $LASTEXITCODE | Should -Be 1 -Because "$tracked is source and must stay tracked"
            }
        } finally { Pop-Location }
    }
}

# .worktree-disposable lists what the worktree clean-up may delete (#639): only ignored run outputs.
Describe '.worktree-disposable - only ignored run outputs' {
    BeforeAll {
        $script:Disposable = @(Get-Content -LiteralPath (Join-Path $script:RepoRoot '.worktree-disposable') |
                ForEach-Object { $_.Trim() } | Where-Object { $_ -and -not $_.StartsWith('#') })
    }

    It 'lists at least one path' {
        $script:Disposable.Count | Should -BeGreaterThan 0
    }

    It 'lists only paths .gitignore ignores' {
        Push-Location $script:RepoRoot
        try {
            foreach ($line in $script:Disposable) {
                $probe = if ($line.EndsWith('/')) { "${line}example.txt" } else { $line }
                git check-ignore -q --no-index $probe
                $LASTEXITCODE | Should -Be 0 -Because "'$line' in .worktree-disposable must be ignored, or the clean-up could delete tracked work"
            }
        } finally { Pop-Location }
    }

    It 'never lists the saved Portal sign-in or the guide-drift recordings' {
        foreach ($line in $script:Disposable) {
            $line | Should -Not -Match 'auth|recordings' -Because 'they cannot be rebuilt by a later run'
        }
    }
}
