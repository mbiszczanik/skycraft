<#
.SYNOPSIS
    Pester 5 tests for tools/Set-LabTenantHold.ps1 (#527): one holder at a time, expired holds are free.

.NOTES
    Project: SkyCraft
#>

#Requires -Version 7.0
#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

BeforeAll {
    $script:Path = Join-Path $PSScriptRoot '..' 'tools' 'Set-LabTenantHold.ps1'
    $script:Sub = '22222222-2222-2222-2222-222222222222'

    # Runs the script in a child pwsh, so its exit code is real; the tags live in a JSON file.
    function Invoke-Hold {
        param([string]$Holder, [string]$Action, [hashtable]$Tags)
        $store = Join-Path $TestDrive ('tags-' + [guid]::NewGuid().ToString('N') + '.json')
        ($Tags ?? @{}) | ConvertTo-Json | Set-Content -LiteralPath $store
        $reader = "{ param(`$Scope) `$null = `$Scope; `$h = @{}; (Get-Content -Raw -LiteralPath '$store' | ConvertFrom-Json).PSObject.Properties | ForEach-Object { `$h[`$_.Name] = `$_.Value }; `$h }"
        $writer = "{ param(`$Scope, `$Tags, `$Delete) `$null = `$Scope; `$h = @{}; (Get-Content -Raw -LiteralPath '$store' | ConvertFrom-Json).PSObject.Properties | ForEach-Object { `$h[`$_.Name] = `$_.Value }; if (`$Delete) { `$h.Remove(`$Delete) } else { foreach (`$k in `$Tags.Keys) { `$h[`$k] = `$Tags[`$k] } }; `$h | ConvertTo-Json | Set-Content -LiteralPath '$store' }"
        $command = "& '$($script:Path)' -SubscriptionId $($script:Sub) -Holder $Holder -Action $Action -TagReader $reader -TagWriter $writer; exit `$LASTEXITCODE"
        $output = pwsh -NoProfile -NonInteractive -Command $command 2>&1 | Out-String
        $after = @{}
        (Get-Content -Raw -LiteralPath $store | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $after[$_.Name] = $_.Value }
        [pscustomobject]@{ ExitCode = $LASTEXITCODE; Output = $output; Tags = $after }
    }

    $script:Future = [datetime]::UtcNow.AddHours(2).ToString('yyyy-MM-ddTHH:mm:ssZ')
    $script:Past = [datetime]::UtcNow.AddHours(-2).ToString('yyyy-MM-ddTHH:mm:ssZ')
}

Describe 'Set-LabTenantHold.ps1 (#527)' {

    It 'takes a free subscription and writes holder and end time' {
        $run = Invoke-Hold -Holder 'lab-cycle-1' -Action Acquire -Tags @{ Project = 'SkyCraft' }
        $run.ExitCode | Should -Be 0
        $run.Tags.SkyCraftHold | Should -Match '^lab-cycle-1 until \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$'
        $run.Tags.Project | Should -Be 'SkyCraft'
    }

    It 'refuses with exit 3 and changes nothing while another holder''s hold runs' {
        $run = Invoke-Hold -Holder 'lab-cycle-1' -Action Acquire -Tags @{ SkyCraftHold = "course-session until $($script:Future)" }
        $run.ExitCode | Should -Be 3
        $run.Tags.SkyCraftHold | Should -Be "course-session until $($script:Future)"
    }

    It 'takes an expired hold' {
        $run = Invoke-Hold -Holder 'lab-cycle-1' -Action Acquire -Tags @{ SkyCraftHold = "course-session until $($script:Past)" }
        $run.ExitCode | Should -Be 0
        $run.Tags.SkyCraftHold | Should -BeLike 'lab-cycle-1 until *'
    }

    It 'treats a hand-written value without an end time as held' {
        (Invoke-Hold -Holder 'lab-cycle-1' -Action Acquire -Tags @{ SkyCraftHold = 'maintainer' }).ExitCode | Should -Be 3
    }

    It 'releases its own hold' {
        $run = Invoke-Hold -Holder 'lab-cycle-1' -Action Release -Tags @{ SkyCraftHold = "lab-cycle-1 until $($script:Future)"; Project = 'SkyCraft' }
        $run.ExitCode | Should -Be 0
        $run.Tags.ContainsKey('SkyCraftHold') | Should -BeFalse
        $run.Tags.Project | Should -Be 'SkyCraft'
    }

    It 'leaves another holder''s hold alone on release (exit 3)' {
        $run = Invoke-Hold -Holder 'lab-cycle-1' -Action Release -Tags @{ SkyCraftHold = "course-session until $($script:Future)" }
        $run.ExitCode | Should -Be 3
        $run.Tags.SkyCraftHold | Should -Be "course-session until $($script:Future)"
    }

    It 'releases with exit 0 when there is no hold' {
        (Invoke-Hold -Holder 'lab-cycle-1' -Action Release -Tags @{}).ExitCode | Should -Be 0
    }
}
