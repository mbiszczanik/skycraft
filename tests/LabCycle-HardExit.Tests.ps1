<#
.SYNOPSIS
    Pester 5 test for the way the lab cycle ends after a token probe that hangs.

.DESCRIPTION
    The orchestrator ends its own process then, so it runs in a child pwsh and not in
    LabCycle.Tests.ps1. The child gets its preflight result injected and stops on it, so no
    default that calls Azure is reached.

.EXAMPLE
    Invoke-Pester -Path .\tests\LabCycle-HardExit.Tests.ps1

.NOTES
    Project: SkyCraft
    Issue: #754
#>

#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

Describe 'Invoke-LabCycle.ps1 - a token probe that never returns' {
    It 'ends the process with exit 3 although the probe is still blocked and GITHUB_OUTPUT cannot be written' {
        $tools = Join-Path $PSScriptRoot '..' 'tools'
        $child = Join-Path $TestDrive 'abandoned-probe.ps1'
        # The runspace stays blocked for 60 s, which a normal exit would wait for. The output path
        # is a directory, so the write to it fails.
        Set-Content -LiteralPath $child -Value @'
param($Tools, $Scratch)
$env:GITHUB_OUTPUT = $Scratch
$null = [powershell]::Create().AddScript('[System.Threading.Thread]::Sleep(60000)').BeginInvoke()
$preflight = { @{ Name = 'lab tokens'; Ok = $false; Severity = 'Error'; Detail = 'probe timed out'; Abandoned = $true } }
$context = { [pscustomobject]@{ Subscription = [pscustomobject]@{ Id = 'fixture-subscription'; Name = 'fixture' } } }
& "$Tools/Invoke-LabCycle.ps1" -SubscriptionId 'fixture-subscription' -Labs '1.3' -Yes -SkipCleanup `
    -PreflightRunner $preflight -PhaseRunner { 0 } -ContextProbe $context `
    -LogDirectory "$Scratch/logs" -ReportPath "$Scratch/report.md" -ResultsPath "$Scratch/results.jsonl" `
    -LockPath "$Scratch/lock.json" -StatePath "$Scratch/state.json"
'@
        $watch = [System.Diagnostics.Stopwatch]::StartNew()
        $output = & pwsh -NoProfile -File $child $tools $TestDrive 2>&1
        $code = $LASTEXITCODE

        $output -join "`n" | Should -Match 'Preflight stopped the run: lab tokens'
        $code | Should -Be 3
        $watch.Elapsed.TotalSeconds | Should -BeLessThan 40
    }
}
