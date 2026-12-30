<#
.SYNOPSIS
    CI gate: each lab's estimated monthly cost must not exceed the cost its guide states by more than the margin (offline).

.DESCRIPTION
    For every phase of tools/lab-cycle-manifest.psd1 the script expands the lab's parameter file with
    PSRule for Azure (offline: it evaluates the templates without a sign-in), turns each resource into
    a priced row with tools/LabCostEstimate.psm1 and the committed price file tools/lab-prices.json,
    and compares the total with the phase's Cost entry, the cost the guide states (issue #528).

    A resource type has a SKU rule below (virtual machine, managed disk, App Service plan, public IP,
    load balancer, container registry) or none; a type with no rule, or one the price file has no meter
    for, is 'unknown' and counts as nothing, never as zero. The module's 'no charge' list covers the
    free types.

    The gate fails when
      - a lab's estimate exceeds its stated cost plus the margin (default 25 percent);
      - an unknown row has a type that tools/lab-cost-allowlist.psd1 does not name with a reason, or a
        priced row has a matching meter it could not price;
      - a lab's parameter file does not expand and the allowlist does not name the lab;
      - an allowlist entry matches nothing any more (a stale entry hides nothing and must go);
      - a phase has no Cost entry, or one with neither an Amount nor a None reason;
      - a phase's Cost disagrees with its guide's 'What This Lab Leaves Behind' section: a figure
        (Parts, or the Amount) the section does not state in that currency, Parts that do not add up
        to the Amount, a period other than the section's daily or monthly cost column, or a cost where
        the section states none; or no guide states a cost at all (#635);
      - the price file is missing, unreadable or has no item in the stated currency, the allowlist is
        malformed, or no lab was checked (an empty run is not a pass).

    The script passes while unknown rows are allowlisted, and then says that it is not a clean pass:
    the known total of such a lab leaves out what the price file cannot price. An allowlist entry with
    MonthlyPerResource adds that fee per resource to the total, and one with NoFixedFee = $true counts
    the type as zero; both rows are then known, so the pass can be clean.

.PARAMETER RepoRoot
    The repository to check. Default: the parent of this script's folder.

.PARAMETER PriceFile
    The price file. Default: tools/lab-prices.json next to this script.

.PARAMETER AllowlistPath
    The allowlist. Default: tools/lab-cost-allowlist.psd1 next to this script.

.PARAMETER ResourceFile
    A JSON object that maps a lab id to its expanded resources (or to an error text when it does not
    expand). When given, PSRule is not used. For the tests.

.PARAMETER MarginPercent
    Allowed excess over the stated cost, in percent. Default 25 (maintainer decision D17, #528).

.PARAMETER GuideCheckOnly
    Compare each phase's Cost with its guide only (#635) and exit: no price file, allowlist or PSRule.

.EXAMPLE
    pwsh -NoProfile -File tools/Test-LabCost.ps1

.NOTES
    Project: SkyCraft
    Issue: #528
#>

#Requires -Version 7.0

[CmdletBinding()]
param(
    [string]$RepoRoot = (Split-Path -Parent $PSScriptRoot),
    [string]$PriceFile = (Join-Path $PSScriptRoot 'lab-prices.json'),
    [string]$AllowlistPath = (Join-Path $PSScriptRoot 'lab-cost-allowlist.psd1'),
    [string]$ResourceFile,
    [ValidateRange(0, 1000)][decimal]$MarginPercent = 25,
    [switch]$GuideCheckOnly
)

$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'LabCostEstimate.psm1') -Force

function Write-GateFailure {
    param([string]$Message)
    Write-Host "  [FAIL] $Message" -ForegroundColor Red
}

# Managed disk tiers: the smallest tier that holds the size. Standard HDD starts at S4.
$script:DiskSizes = @(4, 8, 16, 32, 64, 128, 256, 512, 1024, 2048, 4096)
$script:DiskTiers = @(1, 2, 3, 4, 6, 10, 15, 20, 30, 40, 50)
function Get-DiskSku {
    param([string]$StorageType, [object]$SizeGB)
    if ($StorageType -notmatch '^(StandardSSD|Premium|Standard)_(LRS|ZRS)$' -or -not $SizeGB) { return $null }
    $prefix = @{ StandardSSD = 'E'; Premium = 'P'; Standard = 'S' }[$Matches[1]]
    $redundancy = $Matches[2]
    for ($i = 0; $i -lt $script:DiskSizes.Count; $i++) {
        if ([int]$SizeGB -le $script:DiskSizes[$i]) {
            $tier = if ($prefix -eq 'S') { [Math]::Max(4, $script:DiskTiers[$i]) } else { $script:DiskTiers[$i] }
            return "$prefix$tier $redundancy"
        }
    }
    return $null
}

# One expanded resource to the rows Get-LabCostEstimate takes; a VM adds a row for its OS disk, a container group one for its memory.
function ConvertTo-CostResource {
    param([object]$Resource)
    $type = [string]$Resource.type
    $props = $Resource.properties
    $row = [ordered]@{ Name = [string]$Resource.name; Type = $type; Sku = $null; Quantity = 1; Region = [string]$Resource.location }
    $extra = $null
    switch ($type.ToLowerInvariant()) {
        'microsoft.compute/virtualmachines' {
            # shortcut: the price file holds Linux meters only, so a Windows VM stays unknown; add Windows meters when a lab deploys one.
            if (-not $props.osProfile.windowsConfiguration -and $props.hardwareProfile.vmSize) {
                $row.Sku = ([string]$props.hardwareProfile.vmSize -replace '^Standard_', '') -replace '_', ' '
            }
            $os = $props.storageProfile.osDisk
            if ($os) {
                $extra = [ordered]@{ Name = "$($row.Name)/osDisk"; Type = 'Microsoft.Compute/disks'; Quantity = 1; Region = $row.Region
                    Sku = (Get-DiskSku -StorageType ([string]$os.managedDisk.storageAccountType) -SizeGB $os.diskSizeGB) }
            }
        }
        'microsoft.compute/disks' { $row.Sku = Get-DiskSku -StorageType ([string]$Resource.sku.name) -SizeGB $props.diskSizeGB }
        'microsoft.web/serverfarms' {
            # shortcut: Linux plan meters only, as for VMs.
            if ([string]$Resource.kind -match 'linux') { $row.Sku = [string]$Resource.sku.name }
            if ($Resource.sku.capacity) { $row.Quantity = [int]$Resource.sku.capacity }
        }
        { $_ -in 'microsoft.network/publicipaddresses', 'microsoft.network/loadbalancers', 'microsoft.containerregistry/registries' } {
            $row.Sku = [string]$Resource.sku.name
        }
        'microsoft.containerinstance/containergroups' {
            # Billed per vCPU hour and per GB hour of the requested resources: one row per meter.
            # shortcut: Linux meters only (Windows adds a software meter), and the group is counted as running all month.
            if ([string]$props.osType -eq 'Linux') {
                $requests = @($props.containers | ForEach-Object { $_.properties.resources.requests })
                $row.Sku = 'Standard'; $row.Meter = 'Standard vCPU Duration'
                $row.Quantity = [decimal](($requests | Measure-Object -Property cpu -Sum).Sum)
                $extra = [ordered]@{ Name = "$($row.Name)/memory"; Type = $type; Sku = 'Standard'; Meter = 'Standard Memory Duration'
                    Quantity = [decimal](($requests | ForEach-Object { [decimal]::Parse([string]$_.memoryInGB, [cultureinfo]::InvariantCulture) } | Measure-Object -Sum).Sum)
                    Region = $row.Region }
            }
        }
    }
    [pscustomobject]$row
    if ($extra) { [pscustomobject]$extra }
}

$monthlyFactor = @{ Hour = [decimal]730; Day = [decimal]730 / 24; Month = [decimal]1 }

# Why a phase's Cost disagrees with its guide's 'What This Lab Leaves Behind' section (#635); nothing
# when it agrees. Each of the Cost's Parts (or its Amount alone) must be a figure the section states
# in the Cost's currency ('3.21 EUR', 'EUR 0.44'), the Parts must add up to the Amount, and a cost
# column headed daily or monthly must match Per. A None cost and a zero Amount state nothing to compare.
function Get-GuideCostProblem {
    param([object]$Phase, [string]$Root, [ref]$Compared)
    $id = [string]$Phase.Id
    $cost = $Phase.Cost
    $none = "$($cost.None)".Trim() -or $null -eq $cost.Amount
    $guide = @(Get-ChildItem -LiteralPath (Join-Path $Root $Phase.Lab) -Filter 'lab-guide-*.md' -File -ErrorAction SilentlyContinue)
    if ($guide.Count -ne 1) {
        if ($none) { return }
        return "Lab ${id}: expected one lab-guide-*.md in $($Phase.Lab), found $($guide.Count)."
    }
    $text = Get-Content -LiteralPath $guide[0].FullName -Raw
    $section = [regex]::Match($text, '(?ms)^##[^\n]*Leaves Behind[^\n]*\n(.*?)(?=^## |\z)')
    if (-not $section.Success) {
        if ($none) { return }
        return "Lab ${id}: $($guide[0].Name) has no 'What This Lab Leaves Behind' section to compare the manifest Cost with."
    }
    $currency = [string]$cost.Currency
    $stated = @([regex]::Matches($section.Groups[1].Value, "(?<![\w.])(\d+(?:\.\d+)?)\s*$currency\b|\b$currency\s*(\d+(?:\.\d+)?)(?![\w.])") |
        ForEach-Object { [decimal]::Parse(($_.Groups[1].Value + $_.Groups[2].Value), [cultureinfo]::InvariantCulture) })
    $any = [regex]::IsMatch($section.Groups[1].Value, '\d\s*(EUR|USD)\b|\b(EUR|USD)\s*\d')
    if ($any) { $Compared.Value++ }
    if ($none) { return }
    # The manifest's numbers are doubles; from .NET 11 on, the cast keeps their float noise (3.2099999...).
    $amount = [math]::Round([decimal]$cost.Amount, 10)
    if ($amount -eq 0) { return }
    if (-not $any) { return "Lab ${id}: the guide states no cost, but the manifest Cost is $amount $currency per $($cost.Per)." }
    $parts = @(if ($cost.Parts) { $cost.Parts } else { $cost.Amount }) | ForEach-Object { [math]::Round([decimal]$_, 10) }
    $sum = ($parts | Measure-Object -Sum).Sum
    if ([math]::Round([decimal]$sum, 2) -ne [math]::Round($amount, 2)) { "Lab ${id}: the manifest Cost Parts add up to $sum $currency, not its Amount $amount $currency." }
    $shown = (@($stated | Sort-Object -Unique) -join ', ')
    foreach ($part in $parts) {
        if ($part -notin $stated) { "Lab ${id}: the manifest Cost figure $part $currency is not a cost the guide states (the guide's $currency figures: $(if ($shown) { $shown } else { 'none' }))." }
    }
    $header = [regex]::Match($section.Groups[1].Value, '(?im)^\|[^\n]*\bcost\b[^\n]*\|\s*$')
    $per = if ($header.Value -match '(?i)\bdaily\b') { 'Day' } elseif ($header.Value -match '(?i)\bmonthly\b') { 'Month' } else { $null }
    if ($per -and $per -ne $cost.Per) { "Lab ${id}: the guide's cost column is per $per, the manifest Cost per $($cost.Per)." }
}

if ($GuideCheckOnly) {
    $guideFailures = [System.Collections.Generic.List[string]]::new()
    $compared = 0
    try {
        $guidePhases = @((Import-PowerShellDataFile -LiteralPath (Join-Path $RepoRoot 'tools/lab-cycle-manifest.psd1')).Phases)
    } catch {
        Write-GateFailure "The lab-cycle manifest could not be read: $($_.Exception.Message)"
        exit 1
    }
    foreach ($phase in $guidePhases) { @(Get-GuideCostProblem -Phase $phase -Root $RepoRoot -Compared ([ref]$compared)) | ForEach-Object { $guideFailures.Add($_) } }
    if ($compared -eq 0) { $guideFailures.Add('No guide states a cost in its Leaves Behind section: nothing was compared, which is not a pass.') }
    Write-Host "Guide cost check: $($guidePhases.Count) phase(s), $compared guide section(s) with a stated cost." -ForegroundColor Cyan
    if ($guideFailures.Count) {
        foreach ($f in $guideFailures) { Write-GateFailure $f }
        exit 1
    }
    Write-Host 'Guide cost check passed.' -ForegroundColor Green
    exit 0
}

# Inputs. A broken input fails before any lab is looked at.
try {
    if (-not (Test-Path -LiteralPath $AllowlistPath)) { throw "The allowlist '$AllowlistPath' does not exist." }
    $allowlist = Import-PowerShellDataFile -LiteralPath $AllowlistPath
    foreach ($section in @{ Unpriced = 'Type'; Unexpanded = 'Lab' }.GetEnumerator()) {
        if (-not $allowlist.ContainsKey($section.Key)) { throw "The allowlist has no '$($section.Key)' section." }
        foreach ($entry in @($allowlist[$section.Key])) {
            foreach ($key in $section.Value, 'Reason') {
                if (-not "$($entry[$key])".Trim()) { throw "An allowlist '$($section.Key)' entry has no $key." }
            }
        }
    }
    foreach ($entry in @($allowlist.Unpriced)) {
        if ($entry.ContainsKey('MonthlyPerResource')) {
            $fee = [decimal]0
            $ok = [decimal]::TryParse([string]$entry.MonthlyPerResource, [System.Globalization.NumberStyles]::Float, [cultureinfo]::InvariantCulture, [ref]$fee)
            if (-not $ok -or $fee -lt 0 -or $entry.NoFixedFee) { throw "The allowlist entry '$($entry.Type)' needs MonthlyPerResource as a non-negative number, and not together with NoFixedFee." }
        }
    }
    if (-not (Test-Path -LiteralPath $PriceFile)) { throw "The price file '$PriceFile' does not exist." }
    $priceDoc = Get-Content -LiteralPath $PriceFile -Raw | ConvertFrom-Json
    $prices = @($priceDoc.Items)
    if ($prices.Count -eq 0) { throw "The price file '$PriceFile' has no items." }
    if (-not $priceDoc.readDate) { throw "The price file '$PriceFile' has no readDate." }
    $manifestPath = Join-Path $RepoRoot 'tools/lab-cycle-manifest.psd1'
    if (-not (Test-Path -LiteralPath $manifestPath)) { throw "The lab-cycle manifest '$manifestPath' does not exist." }
    $phases = @((Import-PowerShellDataFile -LiteralPath $manifestPath).Phases)
    if ($ResourceFile) {
        $given = Get-Content -LiteralPath $ResourceFile -Raw | ConvertFrom-Json -AsHashtable
    } else {
        $moduleName = 'PSRule.Rules.Azure'
        $module = Get-Module -ListAvailable -Name $moduleName | Where-Object { $_.Version -ge [version]'1.47.0' -and $_.Version -le [version]'1.47.99' } |
            Sort-Object Version -Descending | Select-Object -First 1
        if (-not $module) { throw "$moduleName 1.47.x is not installed: ./tools/Install-GalleryModule.ps1 -Name $moduleName -MinimumVersion 1.47.0 -MaximumVersion 1.47.99" }
        Import-Module $module.Path -Force
        if (-not $env:PSRULE_AZURE_BICEP_PATH) {
            Import-Module (Join-Path $PSScriptRoot 'BicepCli.psm1') -Force
            $env:PSRULE_AZURE_BICEP_PATH = Get-BicepCliPath
        }
    }
} catch {
    Write-GateFailure $_.Exception.Message
    exit 1
}

$failures = [System.Collections.Generic.List[string]]::new()
$unknownTypes = [System.Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
$unexpandedLabs = [System.Collections.Generic.HashSet[string]]::new()
$allowedTypes = @($allowlist.Unpriced | ForEach-Object { $_.Type })
$allowedLabs = @($allowlist.Unexpanded | ForEach-Object { $_.Lab })
$table = [System.Collections.Generic.List[object]]::new()
$checked = 0
$incomplete = 0
$guideCompared = 0

foreach ($phase in $phases) {
    $id = [string]$phase.Id
    $cost = $phase.Cost
    if (-not $cost -or (-not "$($cost.None)".Trim() -and $null -eq $cost.Amount)) {
        $failures.Add("Lab ${id}: the manifest phase has no Cost entry with an Amount or a None reason."); continue
    }
    if ($null -ne $cost.Amount -and ($cost.Per -notin $monthlyFactor.Keys -or -not $cost.Currency -or [decimal]$cost.Amount -lt 0)) {
        $failures.Add("Lab ${id}: Cost needs a non-negative Amount, a Currency and Per = Hour, Day or Month."); continue
    }

    @(Get-GuideCostProblem -Phase $phase -Root $RepoRoot -Compared ([ref]$guideCompared)) | ForEach-Object { $failures.Add($_) }

    # A phase with no parameter file has nothing to expand; only a None cost may say so.
    if (-not $phase.ParamFile -and "$($cost.None)".Trim()) {
        $table.Add([pscustomobject]@{ Lab = $id; Stated = 'none'; Estimate = '-'; Verdict = 'no template'; Unknown = '' })
        continue
    }

    # Expand.
    $resources = $null
    $expandError = $null
    if ($ResourceFile) {
        if (-not $given.ContainsKey($id)) { $expandError = 'the resource file has no entry for it' }
        elseif ($given[$id] -is [string]) { $expandError = $given[$id] }
        else { $resources = @($given[$id] | ForEach-Object { [pscustomobject]$_ }) }
    } else {
        $relative = "$($phase.Lab)/$($phase.ParamFile)"
        Push-Location $RepoRoot
        try {
            $resources = @(Export-AzRuleTemplateData -SourceFile $relative -PassThru -WarningVariable expandWarnings -WarningAction SilentlyContinue |
                Where-Object { $_.type -ne 'Microsoft.Resources/deployments' })
            # A warning can mean a partial expansion, and a missing resource leaves no unknown row.
            if ($expandWarnings) { $expandError = ("PSRule warned: $($expandWarnings -join ' ')" -replace '\s+', ' ') }
        } catch {
            $expandError = ($_.Exception.Message -replace '\s+', ' ')
        } finally {
            Pop-Location
        }
    }
    if ($expandError) {
        [void]$unexpandedLabs.Add($id)
        if ($id -notin $allowedLabs) { $failures.Add("Lab ${id}: the parameter file does not expand ($expandError). Fix it, or add the lab to the allowlist's Unexpanded section with a reason.") }
        $table.Add([pscustomobject]@{ Lab = $id; Stated = '-'; Estimate = '-'; Verdict = 'not expanded'; Unknown = '' })
        $incomplete++
        continue
    }

    $currency = if ($cost.Currency) { [string]$cost.Currency } else { 'EUR' }
    $priceList = @($prices | Where-Object { $_.currencyCode -eq $currency })
    if ($priceList.Count -eq 0) { $failures.Add("Lab ${id}: the price file has no item in $currency."); continue }
    try {
        $rows = @(Get-LabCostEstimate -Resource @($resources | ForEach-Object { ConvertTo-CostResource -Resource $_ }) -PriceList $priceList)
    } catch {
        $failures.Add("Lab ${id}: $($_.Exception.Message)"); continue
    }
    $checked++

    $unknownRows = @($rows | Where-Object { $null -eq $_.MonthlyCost })
    foreach ($row in $unknownRows) {
        [void]$unknownTypes.Add($row.Type)
        if ($row.Type -notin $allowedTypes) { $failures.Add("Lab ${id}: '$($row.Name)' ($($row.Type), SKU '$($row.Sku)') has no price. Add a SKU rule and a meter to tools/lab-prices.json, or add the type to the allowlist's Unpriced section with a reason."); continue }
        # An allowlisted fixed fee counts, so a lab priced by such types still fails when it grows.
        $entry = @($allowlist.Unpriced | Where-Object { $_.Type -eq $row.Type })[0]
        if ($entry.NoFixedFee) { $row.MonthlyCost = [decimal]0; $row.Status = 'no fixed fee' }
        elseif ($entry.ContainsKey('MonthlyPerResource')) {
            $row.MonthlyCost = [math]::Round([decimal]::Parse([string]$entry.MonthlyPerResource, [cultureinfo]::InvariantCulture) * [decimal]$row.Quantity, 2)
            $row.Status = 'allowlisted fee'
        }
    }
    $unknownRows = @($rows | Where-Object { $null -eq $_.MonthlyCost })
    foreach ($row in @($rows | Where-Object { [int]$_.UnpricedMeters -gt 0 })) {
        $failures.Add("Lab ${id}: '$($row.Name)' has $($row.UnpricedMeters) matching meter(s) the estimate could not price; tools/lab-prices.json holds fixed-fee meters only.")
    }
    $unknownText = (@($unknownRows | ForEach-Object { ($_.Type -split '/')[-1] }) | Sort-Object -Unique) -join ', '

    if ($null -eq $cost.Amount) {
        $known = ($rows | Where-Object { $null -ne $_.MonthlyCost } | Measure-Object -Property MonthlyCost -Sum).Sum
        $table.Add([pscustomobject]@{ Lab = $id; Stated = 'none'; Estimate = "$known $currency"; Verdict = 'no stated cost'; Unknown = $unknownText })
        $incomplete++
        continue
    }
    $stated = [math]::Round([decimal]$cost.Amount * $monthlyFactor[[string]$cost.Per], 2)
    $result = Compare-LabCostEstimate -Estimate $rows -StatedCost $stated -MarginPercent $MarginPercent
    if ($result.Verdict -eq 'exceeds') { $failures.Add("Lab ${id}: $($result.Message) $currency a month. Correct the guide's cost and the manifest's Cost entry, or the template.") }
    if (-not $result.Clean) { $incomplete++ }
    $table.Add([pscustomobject]@{ Lab = $id; Stated = "$stated $currency"; Estimate = "$($result.KnownTotal) $currency"; Verdict = $(if ($result.Clean) { $result.Verdict } else { "$($result.Verdict), incomplete" }); Unknown = $unknownText })
}

foreach ($type in $allowedTypes) {
    if (-not $unknownTypes.Contains($type)) { $failures.Add("The allowlist's Unpriced entry '$type' matches no unknown row any more; remove it.") }
}
foreach ($lab in $allowedLabs) {
    if (-not $unexpandedLabs.Contains($lab)) { $failures.Add("The allowlist's Unexpanded entry for Lab $lab matches no lab that fails to expand; remove it.") }
}
if ($checked -eq 0) { $failures.Add('No lab was checked. An empty run is not a pass: check the manifest and the expansion.') }
if ($guideCompared -eq 0) { $failures.Add('No guide states a cost in its Leaves Behind section: nothing was compared with the manifest, which is not a pass.') }

Write-Host "Lab cost check: price file read $($priceDoc.readDate), margin $MarginPercent percent, $($phases.Count) phase(s), $checked lab(s) estimated, $incomplete with unknown rows, no stated cost or no expansion (monthly amounts)." -ForegroundColor Cyan
$table | Format-Table -AutoSize | Out-String -Width 200 | Write-Host

if ($failures.Count) {
    foreach ($f in $failures) { Write-GateFailure $f }
    exit 1
}
if ($incomplete) {
    Write-Host "Lab cost check passed, not clean: $incomplete lab(s) have allowlisted unknown rows, no stated cost or no expansion, so their totals are incomplete or missing." -ForegroundColor Yellow
} else {
    Write-Host 'Lab cost check passed, clean.' -ForegroundColor Green
}
exit 0
