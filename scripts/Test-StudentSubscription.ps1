<#
.SYNOPSIS
    Checks before the first lab whether an Azure subscription can run the course.

.DESCRIPTION
    Written for Azure for Students, whose subscriptions may use only a few regions (a different set
    for each student), few vCPUs and not every VM size (issue #387). It works on any subscription.

    It reads, and changes nothing:
      - the subscription's offer and spending limit;
      - the regions its policy assignments allow ('Allowed resource deployment regions', which Azure
        puts on a student subscription, and any other 'Allowed locations' assignment);
      - the vCPU quota and the VM sizes of Lab 3.2 in the chosen region;
      - whether the signed-in user holds a directory role that can create users (Lab 1.1).

    When the chosen region fails and the policy names other regions, it checks those too and
    recommends the first that has room for the two VMs of Lab 3.2.

    Azure can still refuse a deployment in a region that passes: free quota is not free capacity.

.PARAMETER Location
    Azure region to check. Default: the SKYCRAFT_LOCATION environment variable, which the lab scripts read
    too, else swedencentral, the region the labs are written for.

.PARAMETER VmSize
    VM sizes to look for, in order of preference. Defaults to the sizes Lab 3.2's Deploy-Bicep.ps1 accepts,
    starting with the one it uses (Standard_B2als_v2 while $env:SKYCRAFT_PROFILE is 'Student').

.EXAMPLE
    .\scripts\Test-StudentSubscription.ps1
    Checks the signed-in subscription in Sweden Central.

.EXAMPLE
    .\scripts\Test-StudentSubscription.ps1 -Location polandcentral
    Checks another region.

.NOTES
    Project: SkyCraft
    Issue: 387 - Azure for Students compatibility
    Exit code: 1 when a check fails or could not be read, 0 otherwise.
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts

[CmdletBinding()]
param(
    [Parameter(Mandatory = $false)]
    [ValidatePattern('^[A-Za-z0-9 ]+$')]
    [string]$Location = ($env:SKYCRAFT_LOCATION ?? 'swedencentral'),

    [Parameter(Mandatory = $false)]
    [ValidateNotNullOrEmpty()]
    [string[]]$VmSize = @('Standard_B2ls_v2', 'Standard_B2als_v2', 'Standard_B2s_v2', 'Standard_B2as_v2', 'Standard_D2als_v6', 'Standard_D2s_v6', 'Standard_D4s_v6', 'Standard_B2ats_v2', 'Standard_E2bs_v5')
)

$ErrorActionPreference = 'Stop'
# Exit-Lab ends the script with exit code 0 or 1 and leaves an interactive session open (#257).
Import-Module (Join-Path $PSScriptRoot '../tools/LabCommon.psm1') -Force -Verbose:$false

# A terminating error under Stop ends the script through Exit-Lab, so a re-run at the prompt sees exit 1 (#398).
trap { Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red; Exit-Lab -FailureCount 1 }

$script:count = @{ PASS = 0; WARN = 0; FAIL = 0 }

function Write-CheckResult {
    <#
    .SYNOPSIS
        Prints one check result and counts it.
    .NOTES
        Project: SkyCraft
    #>
    param(
        [Parameter(Mandatory = $true)][ValidateSet('PASS', 'WARN', 'FAIL')][string]$Result,
        [Parameter(Mandatory = $true)][string]$Message
    )
    $script:count[$Result]++
    Write-Host "  [$Result] $Message" -ForegroundColor @{ PASS = 'Green'; WARN = 'Yellow'; FAIL = 'Red' }[$Result]
}

function Get-AllowedRegion {
    <#
    .SYNOPSIS
        Returns the regions that every region policy among the assignments allows, or $null when none limits regions.
    .NOTES
        Project: SkyCraft
    #>
    param([Parameter(Mandatory = $true)][AllowEmptyCollection()][object[]]$Assignment)

    $allowed = $null
    foreach ($item in $Assignment) {
        $policy = $item.properties
        if ($policy.enforcementMode -eq 'DoNotEnforce') { continue }
        $names = @($policy.parameters.PSObject.Properties.Name)
        # Azure's own assignment is known by its display name; its parameter name is not documented.
        $wanted = if ($policy.displayName -eq 'Allowed resource deployment regions') { $names } else { $names -eq 'listOfAllowedLocations' }
        $regions = @(foreach ($name in $wanted) {
                $value = $policy.parameters.$name.value
                if ($value -is [array]) { $value | ForEach-Object { ("$_" -replace ' ').ToLowerInvariant() } }
            })
        if ($regions.Count -eq 0) { continue }
        # Assignments add up: only a region that each of them allows can be used.
        # The outer @() keeps an empty result an empty list; without it the 'if' returns $null, which means no limit.
        $allowed = @(if ($null -eq $allowed) { $regions } else { $allowed | Where-Object { $_ -in $regions } })
    }
    if ($null -ne $allowed) { return , @($allowed | Sort-Object -Unique) }
}

function Get-RegionCapacity {
    <#
    .SYNOPSIS
        Says which of the VM sizes a region offers with quota for two VMs, from ARM's usage and SKU lists.
    .NOTES
        Project: SkyCraft
    #>
    param(
        [Parameter(Mandatory = $true)][AllowEmptyCollection()][object[]]$Usage,
        [Parameter(Mandatory = $true)][AllowEmptyCollection()][object[]]$Sku,
        [Parameter(Mandatory = $true)][string[]]$VmSize
    )

    $free = @{}
    foreach ($row in $Usage) { $free[[string]$row.name.value] = [int]$row.limit - [int]$row.currentValue }
    if (-not $free.ContainsKey('cores')) { throw 'Azure returned no regional vCPU quota (cores).' }

    $sizes = foreach ($size in $VmSize) {
        $entry = $Sku | Where-Object { $_.resourceType -eq 'virtualMachines' -and $_.name -eq $size } | Select-Object -First 1
        $blocked = @($entry.restrictions | Where-Object { $_ })
        $cores = [int]($entry.capabilities | Where-Object name -EQ 'vCPUs').value
        $zones = @($entry.locationInfo.zones | Where-Object { $_ -and $_ -notin @(($blocked | Where-Object type -EQ 'Zone').restrictionInfo.zones) })
        $reason = if (-not $entry) { 'not offered here' }
        elseif ($blocked.type -contains 'Location') { "not available to this subscription ($(($blocked | Where-Object type -EQ 'Location').reasonCode -join ', '))" }
        elseif ($cores -lt 1) { 'Azure lists no vCPU count for it' }
        elseif (-not $free.ContainsKey([string]$entry.family)) { "no quota listed for $($entry.family)" }
        elseif ($free[[string]$entry.family] -lt 2 * $cores) { "two VMs need $(2 * $cores) vCPUs of $($entry.family), $($free[[string]$entry.family]) free" }
        elseif ($free['cores'] -lt 2 * $cores) { "two VMs need $(2 * $cores) vCPUs in the region, $($free['cores']) free" }
        [pscustomobject]@{ Name = $size; Usable = -not $reason; Reason = $reason; Zones = $zones }
    }
    [pscustomobject]@{ FreeCores = $free['cores']; Size = @($sizes) }
}

function Read-RegionCapacity {
    <#
    .SYNOPSIS
        Reads the usage and SKU lists of one region from ARM and returns its capacity.
    .NOTES
        Project: SkyCraft
    #>
    param(
        [Parameter(Mandatory = $true)][string]$SubscriptionPath,
        [Parameter(Mandatory = $true)][string]$Region,
        [Parameter(Mandatory = $true)][string[]]$VmSize
    )
    $compute = "$SubscriptionPath/providers/Microsoft.Compute"
    $usage = @(Invoke-LabArmList -Path "$compute/locations/$Region/usages?api-version=2024-07-01" -Caller 'vCPU quota')
    $sku = @(Invoke-LabArmList -Path "$compute/skus?api-version=2021-07-01&`$filter=location eq '$Region'" -Caller 'VM sizes')
    Get-RegionCapacity -Usage $usage -Sku $sku -VmSize $VmSize
}

$Location = ($Location -replace ' ').ToLowerInvariant()
$studentProfile = $env:SKYCRAFT_PROFILE -eq 'Student'
# In the profile Lab 3.2 starts with B2als_v2 and refuses D4s_v6, whose two VMs need 8 vCPUs.
if ($studentProfile -and -not $PSBoundParameters.ContainsKey('VmSize')) { $VmSize = @('Standard_B2als_v2') + ($VmSize -notmatch 'B2als_v2|D4s_v6') }

Write-Host '=== SkyCraft: is this subscription ready for the labs? ===' -ForegroundColor Cyan

$context = Get-AzContext
if (-not $context.Subscription.Id) {
    Write-Host "[ERROR] Not signed in to a subscription. Run Connect-AzAccount first." -ForegroundColor Red
    Exit-Lab -FailureCount 1
}
$subscriptionPath = "/subscriptions/$($context.Subscription.Id)"

Write-Host 'Subscription' -ForegroundColor Cyan
$subscription = Invoke-LabArmRequest -Method GET -Path "${subscriptionPath}?api-version=2022-12-01"
$quotaId = [string]$subscription.subscriptionPolicies.quotaId
$isStudent = $quotaId -like 'AzureForStudents*' -or $quotaId -like 'DreamSpark*'
Write-Host "  Name: $($subscription.displayName); offer: $quotaId; spending limit: $($subscription.subscriptionPolicies.spendingLimit)" -ForegroundColor Gray
if ($subscription.state -ne 'Enabled') { Write-CheckResult FAIL "The subscription is $($subscription.state), so nothing can be deployed." }
elseif ($quotaId -like 'DreamSpark*') { Write-CheckResult FAIL 'Azure for Students Starter has no credit for virtual machines. The course does not support it.' }
elseif ($isStudent) { Write-CheckResult WARN 'Azure for Students: 100 USD for 12 months. The labs were not checked on it. Do not leave Azure Bastion, the App Service plan or the VMs running.' }
else { Write-CheckResult PASS 'The subscription is enabled.' }
if ($studentProfile) { Write-CheckResult PASS 'The student profile is on: dev VMs only, no availability zones, no Azure Bastion, no Site Recovery.' }
elseif ($env:SKYCRAFT_PROFILE) { Write-CheckResult FAIL "SKYCRAFT_PROFILE is '$($env:SKYCRAFT_PROFILE)'. The lab scripts know only 'Student' and ignore any other value." }
elseif ($isStudent) { Write-CheckResult WARN "The student profile is off. Turn it on in each new session, before you run a lab script: `$env:SKYCRAFT_PROFILE = 'Student'" }

Write-Host 'Regions' -ForegroundColor Cyan
# atScope() leaves out assignments on single resource groups, which do not limit the whole subscription.
$assignments = @(Invoke-LabArmList -Path "$subscriptionPath/providers/Microsoft.Authorization/policyAssignments?api-version=2022-06-01&`$filter=atScope()" -Caller 'policy assignments')
$allowed = Get-AllowedRegion -Assignment $assignments
if ($null -eq $allowed) {
    if ($isStudent) { Write-CheckResult WARN "No region policy was found, though a student subscription normally has one. In the Portal open Policy, Assignments and look for 'Allowed resource deployment regions'." }
    else { Write-CheckResult PASS 'No policy limits the regions.' }
}
elseif ($allowed.Count -eq 0) { Write-CheckResult FAIL 'The region policies have no region in common, so nothing can be deployed. Remove the assignment of Lab 1.3, if there is one.' }
else {
    Write-Host "  Allowed regions: $($allowed -join ', ')" -ForegroundColor Gray
    if ($Location -in $allowed) { Write-CheckResult PASS "$Location is allowed." }
    else { Write-CheckResult FAIL "$Location is not allowed on this subscription." }
}
if ($Location -ne ($env:SKYCRAFT_LOCATION ?? 'swedencentral')) {
    Write-CheckResult WARN "The lab scripts deploy to $($env:SKYCRAFT_LOCATION ?? 'swedencentral'). To use $Location run this in each new session: `$env:SKYCRAFT_LOCATION = '$Location'"
}
if ($Location -ne 'swedencentral') {
    Write-CheckResult WARN 'The labs were not checked outside Sweden Central (#387). In the Portal steps choose your region where the guide says Sweden Central.'
}
$secondary = $env:SKYCRAFT_SECONDARY_LOCATION ?? 'northeurope'
if ($secondary -eq $Location) {
    Write-CheckResult WARN "The second region is $secondary as well. Lab 5.2 needs another one: set `$env:SKYCRAFT_SECONDARY_LOCATION to another allowed region."
}
elseif ($allowed -and $secondary -notin $allowed) {
    Write-CheckResult WARN "The second region, $secondary, is not allowed here. Lab 5.2 creates a recovery vault there, also when it replicates no VM, and fails. Set `$env:SKYCRAFT_SECONDARY_LOCATION to another allowed region."
}

Write-Host "Virtual machines in $Location (Lab 3.2 runs two)" -ForegroundColor Cyan
$regionReady = $null -eq $allowed -or $Location -in $allowed
try {
    $capacity = Read-RegionCapacity -SubscriptionPath $subscriptionPath -Region $Location -VmSize $VmSize
    Write-Host "  Free vCPUs in the region: $($capacity.FreeCores)" -ForegroundColor Gray
    foreach ($size in ($capacity.Size | Where-Object { -not $_.Usable })) { Write-Host "  $($size.Name): $($size.Reason)" -ForegroundColor Gray }
    $usable = @($capacity.Size | Where-Object Usable)
    if ($usable.Count -eq 0) {
        $regionReady = $false
        Write-CheckResult FAIL "$Location has no quota for two VMs of any course size."
    }
    else {
        Write-CheckResult PASS "Sizes with quota for two VMs: $($usable.Name -join ', ')."
        if ($usable[0].Name -ne $VmSize[0]) {
            $extra = if ($usable[0].Name -like '*_v6') { ' -SkipEncryption' }
            Write-CheckResult WARN "The default size $($VmSize[0]) cannot be used. In Lab 3.2 run Deploy-Bicep.ps1 -VmSize $($usable[0].Name)$extra."
        }
        $missing = @('1', '2' | Where-Object { $_ -notin $usable[0].Zones })
        if ($missing -and -not $studentProfile) { Write-CheckResult WARN "$($usable[0].Name) is not offered in availability zone $($missing -join ' and '), which Lab 3.2 uses." }
    }
}
catch {
    $regionReady = $false
    $hint = if ("$($_.Exception.Data['ErrorCode'])" -match 'Registration|NotRegistered') { ' Register it with: Register-AzResourceProvider -ProviderNamespace Microsoft.Compute' }
    Write-CheckResult FAIL "The quota and VM sizes of $Location could not be read: $($_.Exception.Message)$hint"
}

if (-not $regionReady -and $allowed) {
    Write-Host 'Looking for another allowed region...' -ForegroundColor Yellow
    $other = $null
    foreach ($region in ($allowed | Where-Object { $_ -ne $Location })) {
        try {
            $first = (Read-RegionCapacity -SubscriptionPath $subscriptionPath -Region $region -VmSize $VmSize).Size | Where-Object Usable | Select-Object -First 1
        }
        catch { Write-Host "  ${region}: could not be read ($($_.Exception.Message))" -ForegroundColor Yellow; continue }
        if ($first) { $other = $region; break }
        Write-Host "  ${region}: no quota for two VMs of any course size" -ForegroundColor Gray
    }
    if ($other) {
        Write-Host "  Recommended region: $other, with VM size $($first.Name)" -ForegroundColor Green
        Write-Host "  Use it in this session with: `$env:SKYCRAFT_LOCATION = '$other'" -ForegroundColor Green
        if ($secondary -eq $other -or $secondary -notin $allowed) {
            $second = $allowed | Where-Object { $_ -ne $other } | Select-Object -First 1
            if ($second) { Write-Host "  And the second region: `$env:SKYCRAFT_SECONDARY_LOCATION = '$second'" -ForegroundColor Green }
        }
    }
    else { Write-Host '  No other allowed region has room for the two VMs of Lab 3.2.' -ForegroundColor Yellow }
}

Write-Host 'Microsoft Entra ID (Lab 1.1)' -ForegroundColor Cyan
try {
    $response = Invoke-AzRestMethod -Method GET -Uri 'https://graph.microsoft.com/v1.0/me/transitiveMemberOf/microsoft.graph.directoryRole?$select=displayName' -ErrorAction Stop
    if ([int]$response.StatusCode -ne 200) { throw "Microsoft Graph answered HTTP $([int]$response.StatusCode)" }
    $roles = @(($response.Content | ConvertFrom-Json).value.displayName)
    if ($roles -contains 'Global Administrator' -or $roles -contains 'User Administrator') { Write-CheckResult PASS 'You can create users in this tenant.' }
    else { Write-CheckResult WARN 'You are neither Global Administrator nor User Administrator here, so Lab 1.1 cannot create its users. A university tenant is usually like that; use a tenant of your own.' }
}
catch { Write-CheckResult WARN "Your directory roles could not be read ($($_.Exception.Message)). In the Portal open Microsoft Entra ID and look at 'My feed' for your role." }

Write-Host "=== $($script:count.PASS) passed, $($script:count.WARN) warning(s), $($script:count.FAIL) failed ===" -ForegroundColor $(if ($script:count.FAIL) { 'Red' } else { 'Cyan' })
Exit-Lab -FailureCount $script:count.FAIL
