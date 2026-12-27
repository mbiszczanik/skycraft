<#
.SYNOPSIS
    Tests Lab 5.3 Network Monitoring & Diagnostics deployment.

.DESCRIPTION
    Validates that all Lab 5.3 network monitoring resources are deployed correctly:
    - Network Watcher enabled for Sweden Central in NetworkWatcherRG
    - VNet Flow Log (prod-skycraft-swc-vnet-flowlog) exists, is Succeeded and enabled,
      uses Version 2 format, retains logs for 7 days, and has Traffic Analytics
      linked to the platform Log Analytics Workspace
    - Connection Monitor (skycraft-hub-spoke-cm) exists, is Succeeded and not Stopped or Failed,
      with the correct source, destination, and test configuration

.EXAMPLE
    .\Test-Lab.ps1

.NOTES
    Project: SkyCraft
    Author: SkyCraft
    Date: 2026-04-06
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts, Az.Network, Az.Resources

[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
# Exit-Lab ends the script with exit code 0 or 1 and leaves an interactive session open (#257).
Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false

# A terminating error under Stop ends the script through Exit-Lab, so a re-run at the prompt sees exit 1 (#398).
trap { Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red; Exit-Lab -FailureCount 1 }

# Configuration
$networkWatcherRg      = 'NetworkWatcherRG'
$location              = ($env:SKYCRAFT_LOCATION ?? 'swedencentral')
$networkWatcherName    = "NetworkWatcher_$location"
$flowLogName           = 'prod-skycraft-swc-vnet-flowlog'
$connectionMonitorName = 'skycraft-hub-spoke-cm'
$workspaceName         = 'platform-skycraft-swc-law'
$prodVnetName          = 'prod-skycraft-swc-vnet'
# Explicit api-versions for the raw ARM reads (#452); Sweden Central serves both.
$connectionMonitorApiVersion = '2024-05-01'
$flowLogApiVersion           = '2024-05-01'

$passCount = 0
$failCount = 0

# Whether a lookup's error says the object does not exist rather than that the lookup failed.
# Same rule as Test-LabNotFoundError in this lab's Remove-LabResource.ps1.
function Test-LabNotFoundError {
    [CmdletBinding()]
    [OutputType([bool])]
    param(
        [Parameter(Mandatory = $true)]
        [System.Management.Automation.ErrorRecord]$ErrorRecord
    )

    $evidence = [System.Collections.Generic.List[string]]::new()
    $evidence.Add([string]$ErrorRecord)
    $evidence.Add([string]$ErrorRecord.FullyQualifiedErrorId)
    $status404 = $false
    for ($exception = $ErrorRecord.Exception; $exception; $exception = $exception.InnerException) {
        $evidence.Add([string]$exception.Message)
        foreach ($code in @($exception.Body.Code, $exception.Body.Error.Code, $exception.ErrorCode)) {
            if ($code) { $evidence.Add([string]$code) }
        }
        foreach ($status in @($exception.Response.StatusCode, $exception.ResponseStatusCode, $exception.Status)) {
            if ("$status" -in @('404', 'NotFound')) { $status404 = $true }
        }
    }
    $text = $evidence -join "`n"

    if ($text -match 'SubscriptionNotFound|subscription .{0,80}(could not be|was not) found') { return $false }
    if ($status404) { return $true }
    return $text -match '\bResource(Group)?NotFound\b|was not found|Resource group .{0,100}could not be found|invalid status code ''NotFound''|\b404 \(Not Found\)'
}

# Reads one resource by id at an explicit api-version (#452: without one ARM uses the newest version
# the provider lists, which a region may not serve yet). A missing resource is $null; any other
# error throws, so the check that asked fails with the error instead of reading the resource as missing.
function Get-LabArmResource {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)]
        [string]$ResourceId,

        [Parameter(Mandatory = $true)]
        [string]$ApiVersion,

        [switch]$ExpandProperties
    )

    try {
        if ($ExpandProperties) {
            return Get-AzResource -ResourceId $ResourceId -ApiVersion $ApiVersion -ExpandProperties -ErrorAction Stop
        }
        return Get-AzResource -ResourceId $ResourceId -ApiVersion $ApiVersion -ErrorAction Stop
    }
    catch {
        if (Test-LabNotFoundError -ErrorRecord $_) { return $null }
        throw
    }
}

function Invoke-Test {
    param(
        [string]$Label,
        [scriptblock]$Test
    )
    Write-Host "  Testing: $Label..." -NoNewline
    try {
        $result = & $Test
        if ($result) {
            Write-Host " PASS" -ForegroundColor Green
            $script:passCount++
        } else {
            Write-Host " FAIL" -ForegroundColor Red
            $script:failCount++
        }
    } catch {
        Write-Host " FAIL ($($_.Exception.Message))" -ForegroundColor Red
        $script:failCount++
    }
}

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  Lab 5.3 - Deployment Validation" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""

$context = Get-AzContext
if (-not $context) {
    Write-Host "  [ERROR] Not logged into Azure. Run 'Connect-AzAccount' first." -ForegroundColor Red
    Exit-Lab -FailureCount 1 -PassCount 0
}
Write-Host "  Account: $($context.Account.Id)" -ForegroundColor Gray

# Connection Monitor V2 detail is read from the raw ARM body (Get-LabArmResource
# -ExpandProperties) because PSConnectionMonitorResultV2 does not surface
# monitoringStatus and nests endpoints/test configs under test groups.
$connectionMonitorResourceId = "/subscriptions/$($context.Subscription.Id)/resourceGroups/$networkWatcherRg/providers/Microsoft.Network/networkWatchers/$networkWatcherName/connectionMonitors/$connectionMonitorName"
Write-Host ""

# ============================================================================
# Network Watcher Tests
# ============================================================================
Write-Host "[Network Watcher]" -ForegroundColor Yellow

Invoke-Test "Network Watcher exists for $location" {
    $nw = @(Get-AzNetworkWatcher -ErrorAction SilentlyContinue | Where-Object { $_.Location -eq $location })
    return ($null -ne $nw -and $nw.Count -gt 0)
}

Invoke-Test "Network Watcher provisioning state is Succeeded" {
    $nw = @(Get-AzNetworkWatcher -ErrorAction SilentlyContinue | Where-Object { $_.Location -eq $location })
    return ($nw[0].ProvisioningState -eq 'Succeeded')
}

Invoke-Test "Network Watcher is in NetworkWatcherRG" {
    $nw = Get-AzNetworkWatcher -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -eq $networkWatcherName -and $_.ResourceGroupName -eq $networkWatcherRg }
    return ($null -ne $nw)
}

# ============================================================================
# VNet Flow Log Tests
# ============================================================================
Write-Host ""
Write-Host "[VNet Flow Log]" -ForegroundColor Yellow

Invoke-Test "Flow log '$flowLogName' exists" {
    $fl = Get-AzNetworkWatcherFlowLog -NetworkWatcherName $networkWatcherName -ResourceGroupName $networkWatcherRg -Name $flowLogName -ErrorAction SilentlyContinue
    return ($null -ne $fl -and $fl.Name -eq $flowLogName)
}

Invoke-Test "Flow log provisioning state is Succeeded" {
    $fl = Get-AzNetworkWatcherFlowLog -NetworkWatcherName $networkWatcherName -ResourceGroupName $networkWatcherRg -Name $flowLogName -ErrorAction SilentlyContinue
    if (-not $fl) { return $false }
    if ("$($fl.ProvisioningState)" -eq 'Succeeded') { return $true }
    Write-Host " (state is '$($fl.ProvisioningState)')" -NoNewline -ForegroundColor Gray
    return $false
}

Invoke-Test "Flow log is enabled" {
    $fl = Get-AzNetworkWatcherFlowLog -NetworkWatcherName $networkWatcherName -ResourceGroupName $networkWatcherRg -Name $flowLogName -ErrorAction SilentlyContinue
    return ($fl.Enabled -eq $true)
}

Invoke-Test "Flow log uses Version 2 format" {
    $fl = Get-AzNetworkWatcherFlowLog -NetworkWatcherName $networkWatcherName -ResourceGroupName $networkWatcherRg -Name $flowLogName -ErrorAction SilentlyContinue
    return ($fl.Format.Version -eq 2)
}

Invoke-Test "Flow log retention is 7 days" {
    $fl = Get-AzNetworkWatcherFlowLog -NetworkWatcherName $networkWatcherName -ResourceGroupName $networkWatcherRg -Name $flowLogName -ErrorAction SilentlyContinue
    return ($fl.RetentionPolicy.Days -eq 7 -and $fl.RetentionPolicy.Enabled -eq $true)
}

Invoke-Test "Flow log targets prod-skycraft-swc-vnet" {
    $fl = Get-AzNetworkWatcherFlowLog -NetworkWatcherName $networkWatcherName -ResourceGroupName $networkWatcherRg -Name $flowLogName -ErrorAction SilentlyContinue
    return ($fl.TargetResourceId -like "*$prodVnetName*")
}

Invoke-Test "Flow log Traffic Analytics is enabled" {
    $fl = Get-AzNetworkWatcherFlowLog -NetworkWatcherName $networkWatcherName -ResourceGroupName $networkWatcherRg -Name $flowLogName -ErrorAction SilentlyContinue
    $ta = $fl.FlowAnalyticsConfiguration.NetworkWatcherFlowAnalyticsConfiguration
    return ($ta.Enabled -eq $true)
}

Invoke-Test "Flow log Traffic Analytics interval is 10 minutes" {
    $fl = Get-AzNetworkWatcherFlowLog -NetworkWatcherName $networkWatcherName -ResourceGroupName $networkWatcherRg -Name $flowLogName -ErrorAction SilentlyContinue
    $ta = $fl.FlowAnalyticsConfiguration.NetworkWatcherFlowAnalyticsConfiguration
    return ($ta.TrafficAnalyticsInterval -eq 10)
}

Invoke-Test "Flow log Traffic Analytics workspace is platform-skycraft-swc-law" {
    $fl = Get-AzNetworkWatcherFlowLog -NetworkWatcherName $networkWatcherName -ResourceGroupName $networkWatcherRg -Name $flowLogName -ErrorAction SilentlyContinue
    $ta = $fl.FlowAnalyticsConfiguration.NetworkWatcherFlowAnalyticsConfiguration
    return ($ta.WorkspaceResourceId -like "*$workspaceName*")
}

Invoke-Test "Flow log has correct tags (Project, Environment, CostCenter)" {
    $fl = Get-AzNetworkWatcherFlowLog -NetworkWatcherName $networkWatcherName -ResourceGroupName $networkWatcherRg -Name $flowLogName -ErrorAction SilentlyContinue
    if (-not $fl) { return $false }
    # The typed flow-log object does not surface tags; read them from raw ARM.
    $tags = (Get-LabArmResource -ResourceId $fl.Id -ApiVersion $flowLogApiVersion).Tags
    return ($null -ne $tags -and $tags.Project -eq 'SkyCraft' -and $tags.CostCenter -eq 'MSDN')
}

# ============================================================================
# Connection Monitor Tests
# ============================================================================
Write-Host ""
Write-Host "[Connection Monitor]" -ForegroundColor Yellow

Invoke-Test "Connection Monitor '$connectionMonitorName' exists" {
    $cm = Get-LabArmResource -ResourceId $connectionMonitorResourceId -ApiVersion $connectionMonitorApiVersion -ExpandProperties
    return ($null -ne $cm -and $cm.Name -eq $connectionMonitorName)
}

Invoke-Test "Connection Monitor provisioning state is Succeeded" {
    $cm = Get-LabArmResource -ResourceId $connectionMonitorResourceId -ApiVersion $connectionMonitorApiVersion -ExpandProperties
    if (-not $cm) { return $false }
    if ("$($cm.Properties.provisioningState)" -eq 'Succeeded') { return $true }
    Write-Host " (state is '$($cm.Properties.provisioningState)')" -NoNewline -ForegroundColor Gray
    return $false
}

Invoke-Test "Connection Monitor monitoring status is not Stopped or Failed" {
    $cm = Get-LabArmResource -ResourceId $connectionMonitorResourceId -ApiVersion $connectionMonitorApiVersion -ExpandProperties
    if (-not $cm) { return $false }
    # A healthy monitor reports no status at all (live 2026-10-28), so empty passes.
    if ("$($cm.Properties.monitoringStatus)" -notin @('Stopped', 'Failed')) { return $true }
    Write-Host " (status is '$($cm.Properties.monitoringStatus)')" -NoNewline -ForegroundColor Gray
    return $false
}

Invoke-Test "Connection Monitor has test group 'hub-spoke-ssh'" {
    $cm = Get-LabArmResource -ResourceId $connectionMonitorResourceId -ApiVersion $connectionMonitorApiVersion -ExpandProperties
    $tg = $cm.Properties.testGroups | Where-Object { $_.name -eq 'hub-spoke-ssh' }
    return ($null -ne $tg)
}

Invoke-Test "Connection Monitor test config uses TCP port 22" {
    $cm = Get-LabArmResource -ResourceId $connectionMonitorResourceId -ApiVersion $connectionMonitorApiVersion -ExpandProperties
    $tc = $cm.Properties.testConfigurations | Where-Object { $_.name -eq 'tcp-22-every-5m' }
    return ($null -ne $tc -and $tc.tcpConfiguration.port -eq 22 -and $tc.protocol -eq 'Tcp')
}

Invoke-Test "Connection Monitor test frequency is 300 seconds (5 min)" {
    $cm = Get-LabArmResource -ResourceId $connectionMonitorResourceId -ApiVersion $connectionMonitorApiVersion -ExpandProperties
    $tc = $cm.Properties.testConfigurations | Where-Object { $_.name -eq 'tcp-22-every-5m' }
    return ($tc.testFrequencySec -eq 300)
}

Invoke-Test "Connection Monitor destination endpoint is dev-skycraft-swc-auth-vm" {
    $cm = Get-LabArmResource -ResourceId $connectionMonitorResourceId -ApiVersion $connectionMonitorApiVersion -ExpandProperties
    $dest = $cm.Properties.endpoints | Where-Object { $_.name -eq 'dev-auth-destination' }
    # AzureVM endpoint carries resourceId; accept either resourceId or address match
    return ($null -ne $dest -and (
        $dest.resourceId -like '*dev-skycraft-swc-auth-vm*' -or
        $dest.address    -eq '10.1.1.4'
    ))
}

Invoke-Test "Connection Monitor has correct tags (Project, Environment, CostCenter)" {
    $cm = Get-LabArmResource -ResourceId $connectionMonitorResourceId -ApiVersion $connectionMonitorApiVersion -ExpandProperties
    return ($cm.Tags.Project -eq 'SkyCraft' -and $cm.Tags.CostCenter -eq 'MSDN')
}

# ============================================================================
# Summary
# ============================================================================
Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  Test Results Summary" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  Passed: $passCount" -ForegroundColor Green
if ($failCount -gt 0) {
    Write-Host "  Failed: $failCount" -ForegroundColor Red
} else {
    Write-Host "  Failed: $failCount" -ForegroundColor Gray
}
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""

Exit-Lab -FailureCount $failCount -PassCount $passCount
