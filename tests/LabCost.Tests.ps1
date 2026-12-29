<#
.SYNOPSIS
    Pester 5 tests for tools/Test-LabCost.ps1, the offline lab cost gate (#528).

.DESCRIPTION
    Each test builds a fixture repository (manifest, price file, allowlist) and passes the expanded
    resources through -ResourceFile, so no test needs PSRule, Bicep or a network call. The last
    Describe checks the committed price file and allowlist.

.EXAMPLE
    Invoke-Pester -Path .\tests\LabCost.Tests.ps1 -CI

.NOTES
    Project: SkyCraft
    Issue:   #528
#>

#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

BeforeAll {
    $script:RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
    $script:Tool = Join-Path $script:RepoRoot 'tools' 'Test-LabCost.ps1'
    $script:Fixture = Join-Path ([System.IO.Path]::GetTempPath()) ('labcost-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $script:Fixture | Out-Null

    # 0.04 an hour: 29.20 a month. E4 LRS: 2.00 a month.
    $script:Prices = @{
        readDate = '2026-11-30'
        Items    = @(
            @{ currencyCode = 'EUR'; serviceName = 'Virtual Machines'; skuName = 'B2ls v2'; armRegionName = 'swedencentral'; unitOfMeasure = '1 Hour'; retailPrice = 0.04 }
            @{ currencyCode = 'EUR'; serviceName = 'Storage'; skuName = 'E4 LRS'; armRegionName = 'swedencentral'; unitOfMeasure = '1/Month'; retailPrice = 2.00 }
        )
    }
    $script:Vm = @{
        type = 'Microsoft.Compute/virtualMachines'; name = 'vm1'; location = 'swedencentral'
        properties = @{ hardwareProfile = @{ vmSize = 'Standard_B2ls_v2' }; storageProfile = @{ osDisk = @{ diskSizeGB = 30; managedDisk = @{ storageAccountType = 'StandardSSD_LRS' } } } }
    }
    $script:Vault = @{ type = 'Microsoft.KeyVault/vaults'; name = 'kv1'; location = 'swedencentral' }
    $script:EmptyAllowlist = '@{ Unpriced = @(); Unexpanded = @() }'

    function New-LeavesBehind {
        param([string]$Column, [string[]]$Costs)
        $rows = ($Costs | ForEach-Object { "| vm1 | rg | $_ |" }) -join "`n"
        "# Lab 9.1`n`n## 📦 What This Lab Leaves Behind`n`n| Left behind | Where | $Column |`n| --- | --- | --- |`n$rows`n`n## Next`n`nLater text with 99 EUR outside the section.`n"
    }
    $script:Guide40 = New-LeavesBehind -Column 'Monthly cost' -Costs 'about 40 EUR'

    function Invoke-CostGate {
        param(
            [string]$Cost = "@{ Amount = 40; Currency = 'EUR'; Per = 'Month'; Source = 'test' }",
            [object]$Resources = @{ '9.1' = @($script:Vm) },
            [string]$Allowlist = $script:EmptyAllowlist,
            [object]$Prices = $script:Prices,
            [switch]$NoPriceFile,
            # The lab guide's text; $null writes none. The default states the default Cost (#635).
            [object]$Guide = $script:Guide40,
            [switch]$GuideCheckOnly
        )
        $dir = Join-Path $script:Fixture ([guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path (Join-Path $dir 'tools') | Out-Null
        New-Item -ItemType Directory -Path (Join-Path $dir 'module-9' '9.1-x') | Out-Null
        if ($null -ne $Guide) { Set-Content -LiteralPath (Join-Path $dir 'module-9' '9.1-x' 'lab-guide-9.1.md') -Value $Guide }
        if ($GuideCheckOnly) {
            Set-Content -LiteralPath (Join-Path $dir 'tools' 'lab-cycle-manifest.psd1') -Value "@{ Phases = @( @{ Id = '9.1'; Lab = 'module-9/9.1-x'; ParamFile = 'p.bicepparam'; Cost = $Cost } ) }"
            $output = & pwsh -NoProfile -File $script:Tool -RepoRoot $dir -GuideCheckOnly 2>&1 | Out-String
            return [pscustomobject]@{ ExitCode = $LASTEXITCODE; Output = $output }
        }
        $costLine = if ($Cost) { "; Cost = $Cost" } else { '' }
        Set-Content -LiteralPath (Join-Path $dir 'tools' 'lab-cycle-manifest.psd1') -Value "@{ Phases = @( @{ Id = '9.1'; Lab = 'module-9/9.1-x'; ParamFile = 'p.bicepparam'$costLine } ) }"
        Set-Content -LiteralPath (Join-Path $dir 'allow.psd1') -Value $Allowlist
        if (-not $NoPriceFile) { $Prices | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $dir 'prices.json') }
        $Resources | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $dir 'resources.json')
        $output = & pwsh -NoProfile -File $script:Tool -RepoRoot $dir -PriceFile (Join-Path $dir 'prices.json') `
            -AllowlistPath (Join-Path $dir 'allow.psd1') -ResourceFile (Join-Path $dir 'resources.json') 2>&1 | Out-String
        [pscustomobject]@{ ExitCode = $LASTEXITCODE; Output = $output }
    }
}

AfterAll {
    Remove-Item -LiteralPath $script:Fixture -Recurse -Force -ErrorAction SilentlyContinue
}

Describe 'Test-LabCost.ps1 - verdicts' {
    It 'passes clean when the estimate is within the stated cost, pricing the VM and its OS disk' {
        $r = Invoke-CostGate
        $r.ExitCode | Should -Be 0 -Because $r.Output
        $r.Output | Should -Match '31\.20 EUR'
        $r.Output | Should -Match 'passed, clean'
    }

    It 'converts a daily stated cost to a month before comparing' {
        # 1 EUR a day is 30.42 a month, limit 38.02; the estimate is 31.20: within.
        $r = Invoke-CostGate -Cost "@{ Amount = 1; Currency = 'EUR'; Per = 'Day'; Source = 'test' }" -Guide (New-LeavesBehind -Column 'Daily cost' -Costs 'about 1 EUR')
        $r.ExitCode | Should -Be 0 -Because $r.Output
        $r.Output | Should -Match '30\.42 EUR'
    }

    It 'fails when the estimate exceeds the stated cost plus the margin' {
        $r = Invoke-CostGate -Cost "@{ Amount = 20; Currency = 'EUR'; Per = 'Month'; Source = 'test' }"
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'Lab 9\.1: exceeds'
    }

    It 'prices a Linux container group by its requested vCPU and memory, summed over its containers' {
        $prices = @{ readDate = '2026-12-06'; Items = @(
            @{ currencyCode = 'EUR'; serviceName = 'Container Instances'; skuName = 'Standard'; meterName = 'Standard vCPU Duration'; armRegionName = 'swedencentral'; unitOfMeasure = '1 Hour'; retailPrice = 0.04 }
            @{ currencyCode = 'EUR'; serviceName = 'Container Instances'; skuName = 'Standard'; meterName = 'Standard Memory Duration'; armRegionName = 'swedencentral'; unitOfMeasure = '1 GB Hour'; retailPrice = 0.004 }
        ) }
        $aci = @{ type = 'Microsoft.ContainerInstance/containerGroups'; name = 'aci1'; location = 'swedencentral'
            properties = @{ osType = 'Linux'; containers = @(
                @{ name = 'a'; properties = @{ resources = @{ requests = @{ cpu = 1; memoryInGB = '1' } } } }
                @{ name = 'b'; properties = @{ resources = @{ requests = @{ cpu = 0.5; memoryInGB = '0.5' } } } }
            ) } }
        # 1.5 vCPU x 0.04 x 730 = 43.80; 1.5 GB x 0.004 x 730 = 4.38; total 48.18, within 40 plus 25 percent (50).
        $r = Invoke-CostGate -Resources @{ '9.1' = @($aci) } -Prices $prices
        $r.ExitCode | Should -Be 0 -Because $r.Output
        $r.Output | Should -Match '48\.18 EUR'
        $r.Output | Should -Match 'passed, clean'
    }

    It 'fails on an unknown row whose type the allowlist does not name' {
        $r = Invoke-CostGate -Resources @{ '9.1' = @($script:Vm, $script:Vault) }
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match "'kv1' \(Microsoft.KeyVault/vaults"
    }

    It 'passes an allowlisted unknown row but does not call it a clean pass' {
        $allow = "@{ Unpriced = @( @{ Type = 'Microsoft.KeyVault/vaults'; Reason = 'usage only' } ); Unexpanded = @() }"
        $r = Invoke-CostGate -Resources @{ '9.1' = @($script:Vm, $script:Vault) } -Allowlist $allow
        $r.ExitCode | Should -Be 0 -Because $r.Output
        $r.Output | Should -Match 'within, incomplete'
        $r.Output | Should -Match 'passed, not clean'
        $r.Output | Should -Not -Match 'passed, clean'
    }

    It 'counts an allowlisted fixed fee in the total, so a cost increase there fails' {
        $lb = @{ type = 'Microsoft.Network/loadBalancers'; name = 'lb1'; location = 'swedencentral' }
        $allow = "@{ Unpriced = @( @{ Type = 'Microsoft.Network/loadBalancers'; MonthlyPerResource = 10; Reason = 'fixed fee, test' } ); Unexpanded = @() }"
        # 31.20 + 10 = 41.20: within 40 (limit 50), clean; over 30 (limit 37.50).
        $r = Invoke-CostGate -Resources @{ '9.1' = @($script:Vm, $lb) } -Allowlist $allow
        $r.ExitCode | Should -Be 0 -Because $r.Output
        $r.Output | Should -Match '41\.20 EUR'
        $r.Output | Should -Match 'passed, clean'
        $r = Invoke-CostGate -Cost "@{ Amount = 30; Currency = 'EUR'; Per = 'Month'; Source = 'test' }" -Resources @{ '9.1' = @($script:Vm, $lb) } -Allowlist $allow
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'Lab 9\.1: exceeds'
    }

    It 'counts an allowlisted type with no fixed fee as zero and keeps the pass clean' {
        $allow = "@{ Unpriced = @( @{ Type = 'Microsoft.KeyVault/vaults'; NoFixedFee = `$true; Reason = 'usage only' } ); Unexpanded = @() }"
        $r = Invoke-CostGate -Resources @{ '9.1' = @($script:Vm, $script:Vault) } -Allowlist $allow
        $r.ExitCode | Should -Be 0 -Because $r.Output
        $r.Output | Should -Match '31\.20 EUR'
        $r.Output | Should -Match 'passed, clean'
    }

    It 'fails on an allowlist entry with both a fixed fee and NoFixedFee, or a negative fee' {
        foreach ($entry in "MonthlyPerResource = 1; NoFixedFee = `$true", 'MonthlyPerResource = -1', "MonthlyPerResource = 'abc'") {
            $r = Invoke-CostGate -Resources @{ '9.1' = @($script:Vm, $script:Vault) } -Allowlist "@{ Unpriced = @( @{ Type = 'Microsoft.KeyVault/vaults'; $entry; Reason = 'x' } ); Unexpanded = @() }"
            $r.ExitCode | Should -Be 1 -Because "entry: $entry"
            $r.Output | Should -Match 'MonthlyPerResource'
        }
    }

    It 'reports a lab with no stated cost without a verdict, and not as a clean pass' {
        $r = Invoke-CostGate -Cost "@{ None = 'the guide lists no price' }"
        $r.ExitCode | Should -Be 0 -Because $r.Output
        $r.Output | Should -Match 'no stated cost'
        $r.Output | Should -Match 'passed, not clean'
    }
}

Describe 'Test-LabCost.ps1 - broken input fails' {
    It 'fails when the price file is missing' {
        $r = Invoke-CostGate -NoPriceFile
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'price file .* does not exist'
    }

    It 'fails when the price file has no items' {
        $r = Invoke-CostGate -Prices @{ readDate = '2026-11-30'; Items = @() }
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'has no items'
    }

    It 'fails when the price file has no item in the stated currency' {
        $r = Invoke-CostGate -Cost "@{ Amount = 40; Currency = 'USD'; Per = 'Month'; Source = 'test' }"
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'no item in USD'
    }

    It 'fails when a lab has no resources' {
        $r = Invoke-CostGate -Resources @{ '9.1' = @() }
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'resource list is empty'
    }

    It 'fails when a phase has no Cost entry' {
        $r = Invoke-CostGate -Cost ''
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'no Cost entry'
    }

    It 'fails when a lab does not expand and the allowlist does not name it' {
        $r = Invoke-CostGate -Resources @{ '9.1' = 'reference() failed' }
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'does not expand \(reference\(\) failed\)'
    }

    It 'fails on a stale allowlist entry' {
        $allow = "@{ Unpriced = @( @{ Type = 'Microsoft.Storage/storageAccounts'; Reason = 'usage only' } ); Unexpanded = @() }"
        $r = Invoke-CostGate -Allowlist $allow
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'matches no unknown row'
    }

    It 'fails on an allowlist entry without a reason' {
        $r = Invoke-CostGate -Allowlist "@{ Unpriced = @( @{ Type = 'Microsoft.KeyVault/vaults' } ); Unexpanded = @() }"
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'has no Reason'
    }
}

Describe 'Test-LabCost.ps1 - the manifest Cost against the guide (#635)' {
    It 'fails when the guide states another figure, naming the lab and both figures' {
        $r = Invoke-CostGate -Guide (New-LeavesBehind -Column 'Monthly cost' -Costs 'about 35 EUR')
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'Lab 9\.1: the manifest Cost figure 40 EUR is not a cost the guide states \(the guide''s EUR figures: 35\)'
    }

    It 'passes when the Parts are figures the guide states and add up to the Amount' {
        $r = Invoke-CostGate -Cost "@{ Amount = 40; Currency = 'EUR'; Per = 'Month'; Parts = @(30, 10); Source = 'test' }" -Guide (New-LeavesBehind -Column 'Monthly cost' -Costs 'about 30 EUR', 'EUR 10')
        $r.ExitCode | Should -Be 0 -Because $r.Output
        $r.Output | Should -Match 'passed, clean'
    }

    It 'fails when the Parts do not add up to the Amount' {
        $r = Invoke-CostGate -Cost "@{ Amount = 40; Currency = 'EUR'; Per = 'Month'; Parts = @(20, 10); Source = 'test' }" -Guide (New-LeavesBehind -Column 'Monthly cost' -Costs '20 EUR', '10 EUR')
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'Parts add up to 30 EUR, not its Amount 40 EUR'
    }

    It 'fails when the figure is stated in another currency' {
        $r = Invoke-CostGate -Guide (New-LeavesBehind -Column 'Monthly cost' -Costs 'about 40 USD')
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'figure 40 EUR is not a cost the guide states \(the guide''s EUR figures: none\)'
    }

    It 'fails when the guide''s cost column has another period' {
        $r = Invoke-CostGate -Guide (New-LeavesBehind -Column 'Daily cost' -Costs 'about 40 EUR')
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'cost column is per Day, the manifest Cost per Month'
    }

    It 'fails when the guide states no cost and the manifest Cost is not zero' {
        $r = Invoke-CostGate -Guide (New-LeavesBehind -Column 'Daily cost' -Costs 'None: it costs nothing')
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'Lab 9\.1: the guide states no cost, but the manifest Cost is 40 EUR per Month'
    }

    It 'fails when the guide has no Leaves Behind section, and when there is no guide' {
        $r = Invoke-CostGate -Guide "# Lab 9.1`n`n## Clean Up`n`nAbout 40 EUR.`n"
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match "has no 'What This Lab Leaves Behind' section"
        $r = Invoke-CostGate -Guide $null
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'expected one lab-guide-\*\.md in module-9/9\.1-x, found 0'
    }

    It 'fails when no guide states a cost at all, as nothing was compared' {
        $r = Invoke-CostGate -Cost "@{ Amount = 0; Currency = 'EUR'; Per = 'Month'; Source = 'test' }" -Guide (New-LeavesBehind -Column 'Monthly cost' -Costs 'None') -GuideCheckOnly
        $r.ExitCode | Should -Be 1
        $r.Output | Should -Match 'No guide states a cost'
    }

    It 'runs the guide comparison alone without a price file or allowlist' {
        $r = Invoke-CostGate -GuideCheckOnly
        $r.ExitCode | Should -Be 0 -Because $r.Output
        $r.Output | Should -Match 'Guide cost check passed'
    }
}

Describe 'Test-LabCost.ps1 - the repository' {
    It 'states in every manifest Cost the figures its guide states (#635)' {
        $output = & pwsh -NoProfile -File $script:Tool -RepoRoot $script:RepoRoot -GuideCheckOnly 2>&1 | Out-String
        $LASTEXITCODE | Should -Be 0 -Because $output
    }

    It 'has a price file with a read date, a source and items in EUR and USD' {
        $doc = Get-Content -LiteralPath (Join-Path $script:RepoRoot 'tools' 'lab-prices.json') -Raw | ConvertFrom-Json
        $doc.readDate | Should -Match '^\d{4}-\d{2}-\d{2}$'
        $doc.source | Should -Be 'https://prices.azure.com/api/retail/prices'
        @($doc.Items | Where-Object currencyCode -eq 'EUR').Count | Should -BeGreaterThan 0
        @($doc.Items | Where-Object currencyCode -eq 'USD').Count | Should -BeGreaterThan 0
        @($doc.Items | Where-Object type -ne 'Consumption').Count | Should -Be 0
    }

    It 'deploys only alert rules of the shape the allowlist fees are for (#528)' {
        # The fees go by resource type: one metric series, and a log alert evaluated every 5 minutes with no dimensions.
        $text = @(Get-ChildItem -LiteralPath $script:RepoRoot -Directory -Filter 'module-*' | Get-ChildItem -Recurse -File -Filter '*.bicep' |
                ForEach-Object { (Get-Content -LiteralPath $_.FullName -Raw) -replace '(?m)^\s*//.*$' }) -join "`n"
        $modules = @([regex]::Split($text, '(?m)^(?=(?:module|resource) )') | Where-Object { $_ -match "^\w+ \w+ '[^']*(insights/(metric-alert|scheduled-query-rule):|Insights/(metricAlerts|scheduledQueryRules)@)" })
        $modules.Count | Should -Be 2
        foreach ($module in $modules) {
            $module | Should -Not -Match 'dimensions|\[for ' -Because 'each dimension value or copy is billed on its own'
            [regex]::Matches($module, '(?m)^\s*scopes: \[\w+\]').Count | Should -Be 1 -Because 'the fee covers one monitored resource'
            if ($module -match 'metric-alert|metricAlerts') { [regex]::Matches($module, 'metricName:').Count | Should -Be 1 }
            else { $module | Should -Match "evaluationFrequency: 'PT5M'" -Because 'another frequency has another fee; correct tools/lab-cost-allowlist.psd1 with it' }
        }
    }

    It 'gives every manifest phase a Cost entry' {
        $phases = @((Import-PowerShellDataFile -LiteralPath (Join-Path $script:RepoRoot 'tools' 'lab-cycle-manifest.psd1')).Phases)
        foreach ($phase in $phases) {
            ($null -ne $phase.Cost.Amount -or "$($phase.Cost.None)".Trim()) | Should -BeTrue -Because "phase $($phase.Id) needs a Cost entry"
        }
    }
}
