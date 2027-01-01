<#
.SYNOPSIS
    Pester 5 tests: every lab takes its Azure region from SKYCRAFT_LOCATION (#387).

.DESCRIPTION
    A script or parameter file that names a region any other way would deploy to, or look in, Sweden Central
    for a learner whose subscription allows only other regions.

.EXAMPLE
    Invoke-Pester -Path .\tests\Region-Source.Tests.ps1

.NOTES
    Project: SkyCraft
    Issue: #387
#>

#Requires -Version 7.0
#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

BeforeDiscovery {
    $root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
    $scripts = @(Get-ChildItem -Path (Join-Path $root 'module-*/*/scripts/*.ps1'), (Join-Path $root 'scripts/*.ps1'), (Join-Path $root 'tools/LabCommon.psm1') | ForEach-Object { @{ name = [System.IO.Path]::GetRelativePath($root, $_.FullName); path = $_.FullName } })
    $parameterFiles = @(Get-ChildItem -Path (Join-Path $root 'module-*/*/bicep/parameters/*.bicepparam') | ForEach-Object { @{ name = [System.IO.Path]::GetRelativePath($root, $_.FullName); path = $_.FullName } })
}

Describe 'The region of the labs comes from SKYCRAFT_LOCATION' {
    It 'finds the lab scripts and parameter files' -ForEach @{ scriptCount = $scripts.Count; fileCount = $parameterFiles.Count } {
        $scriptCount | Should -BeGreaterThan 50
        $fileCount | Should -BeGreaterOrEqual 17
    }

    It '<name> names a region only as the fallback of the environment variable' -ForEach $scripts {
        $ast = [System.Management.Automation.Language.Parser]::ParseFile($path, [ref]$null, [ref]$null)
        $literals = $ast.FindAll({ param($node) $node -is [System.Management.Automation.Language.StringConstantExpressionAst] -and $node.Value -match '^(swedencentral|northeurope|sweden central|north europe)$' }, $true)
        $wrong = foreach ($literal in $literals) {
            $parent = $literal.Parent
            $isFallback = $parent -is [System.Management.Automation.Language.BinaryExpressionAst] -and $parent.Operator -eq 'QuestionQuestion' -and $parent.Left.Extent.Text -match '^\$env:SKYCRAFT_(SECONDARY_)?LOCATION$'
            # A table from region id to display name, and the subscription check's "is this the course's own region".
            $isName = $false
            $isComparison = $parent -is [System.Management.Automation.Language.BinaryExpressionAst] -and $parent.Operator -eq 'Ine'
            if (-not ($isFallback -or $isComparison)) {
                for ($up = $parent; $up; $up = $up.Parent) { if ($up -is [System.Management.Automation.Language.HashtableAst]) { $isName = $up.Extent.Text -like '@{ swedencentral = *'; break } }
                if (-not $isName) { "line $($literal.Extent.StartLineNumber): $($parent.Extent.Text)" }
            }
        }
        $wrong | Should -BeNullOrEmpty
    }

    It '<name> reads no region variable it never sets' -ForEach $scripts {
        $ast = [System.Management.Automation.Language.Parser]::ParseFile($path, [ref]$null, [ref]$null)
        $names = $ast.FindAll({ param($node) $node -is [System.Management.Automation.Language.VariableExpressionAst] -and $node.VariablePath.UserPath -match '^\w*location$' }, $true)
        $set = @($names | Where-Object { $_.Parent -is [System.Management.Automation.Language.ParameterAst] -or $_.Parent -is [System.Management.Automation.Language.ForEachStatementAst] -or ($_.Parent -is [System.Management.Automation.Language.AssignmentStatementAst] -and $_.Parent.Left -eq $_) -or $_.Parent -is [System.Management.Automation.Language.ConvertExpressionAst] } | ForEach-Object { $_.VariablePath.UserPath })
        @($names.VariablePath.UserPath | Where-Object { $_ -notin $set } | Select-Object -Unique) | Should -BeNullOrEmpty
    }

    It '<name> reads the region from the environment' -ForEach $parameterFiles {
        $text = Get-Content -Raw -LiteralPath $path
        if ($text -match 'param parLocation') { $text | Should -Match "param parLocation = readEnvironmentVariable\('SKYCRAFT_LOCATION', 'swedencentral'\)" }
        ($text -replace "readEnvironmentVariable\('SKYCRAFT_(SECONDARY_)?LOCATION', '\w+'\)") | Should -Not -Match "'(swedencentral|northeurope)'"
    }

    It 'hands the region to every template that takes one' {
        $missing = foreach ($deploy in Get-ChildItem -Path (Join-Path $PSScriptRoot '../module-*/*/scripts/Deploy-Bicep.ps1')) {
            $template = Join-Path $deploy.DirectoryName '../bicep/main.bicep'
            if (-not (Test-Path $template)) { $template = Join-Path $deploy.DirectoryName '../bicep/resource-groups.bicep' }
            if ((Get-Content -Raw $template) -notmatch 'param parLocation ') { continue }
            # Lab 3.1 deploys its parameter file, which reads the variable the script sets.
            if ((Get-Content -Raw $deploy) -notmatch '\bparLocation\s*=?\s*\$location\b|\$env:SKYCRAFT_LOCATION = \$Location\b') { $deploy.FullName }
        }
        $missing | Should -BeNullOrEmpty
    }

    It 'compiles the policy of Lab 1.3 with the configured regions' {
        $file = Join-Path $PSScriptRoot '../module-1-identities-governance/1.3-governance/bicep/parameters/main.bicepparam'
        Import-Module (Join-Path $PSScriptRoot '..' 'tools' 'BicepCli.psm1') -Force
        $env:SKYCRAFT_LOCATION = 'polandcentral'
        $env:SKYCRAFT_SECONDARY_LOCATION = 'francecentral'
        try { $json = & (Get-BicepCliPath) build-params $file --stdout | ConvertFrom-Json; $code = $LASTEXITCODE }
        finally { Remove-Item Env:SKYCRAFT_LOCATION, Env:SKYCRAFT_SECONDARY_LOCATION }
        $code | Should -Be 0
        $parameters = ($json.parametersJson | ConvertFrom-Json).parameters
        $parameters.parLocation.value | Should -Be 'polandcentral'
        @($parameters.parAllowedLocations.value) | Should -Be @('polandcentral', 'francecentral')
    }
}
