<#
.SYNOPSIS
    Pester 5 tests: Labs 4.1, 4.2 and 4.4 stop before they lower blob soft delete below an account's point-in-time restore.

.DESCRIPTION
    Reads the three Deploy-Bicep.ps1 scripts and their templates; runs nothing and makes no Azure call.
    The guard's own behaviour is tested in Lab 4.4's Deploy-Bicep.Tests.ps1.

.EXAMPLE
    Invoke-Pester -Path .\tests\Lab4-Blob-Restore-Guard.Tests.ps1 -CI

.NOTES
    Project: SkyCraft
    Issue: #364
#>

#Requires -Version 7.0
#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

Describe 'Lab <_> Deploy-Bicep.ps1 - point-in-time restore guard (#364)' -ForEach @(
    '4.1-storage-accounts', '4.2-blob-storage', '4.4-storage-security'
) {
    BeforeAll {
        $lab = Join-Path (Split-Path -Parent $PSScriptRoot) "module-4-storage/$_"
        $script:Script = Get-Content -Raw -LiteralPath (Join-Path $lab 'scripts/Deploy-Bicep.ps1')
        $script:Bicep = Get-Content -Raw -LiteralPath (Join-Path $lab 'bicep/main.bicep')
    }

    It 'exits through Exit-Lab before the what-if and the deployment' {
        $guard = [regex]::Match($script:Script, 'Test-LabBlobRestoreConflict [^\r\n]*\{\s*Exit-Lab -FailureCount 1\s*\}')
        $guard.Success | Should -BeTrue
        $guard.Value | Should -Match '-WhatIfMode:\$WhatIf'
        $guard.Index | Should -BeLessThan $script:Script.IndexOf('Get-AzSubscriptionDeploymentWhatIfResult @deployParams')
        $guard.Index | Should -BeLessThan $script:Script.IndexOf('New-AzSubscriptionDeployment @deployParams')
    }

    It 'compares the days it passes to the template, which are the template default' {
        $days = [regex]::Match($script:Script, '(?m)^\$blobSoftDeleteDays = (\d+)').Groups[1].Value
        $days | Should -Be ([regex]::Match($script:Bicep, '(?m)^param parBlobSoftDeleteDays int = (\d+)').Groups[1].Value)
        $script:Script | Should -Match 'parBlobSoftDeleteDays\s*=\s*\$blobSoftDeleteDays'
    }
}
