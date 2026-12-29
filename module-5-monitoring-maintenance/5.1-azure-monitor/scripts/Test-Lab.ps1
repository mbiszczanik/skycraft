<#
.SYNOPSIS
    Tests Lab 5.1 Azure Monitor & Insights deployment.

.DESCRIPTION
    Validates that all Lab 5.1 monitoring resources are deployed correctly:
    - Log Analytics Workspace exists with correct SKU and retention
    - VM DCR is associated with a SkyCraft VM, sends to the workspace and collects Perf and Syslog
    - Azure Monitor Agent is Succeeded on those VMs and their Heartbeat reaches the workspace
    - Action Group exists with email receiver configured
    - Metric Alert rule exists and is enabled
    - Log Search Alert fires on a missing Heartbeat and notifies the Action Group
    - Storage Diagnostic Settings are configured
    - Tags match governance requirements

    The data collection rule is found through the VM it applies to, not by name and group
    (issue #355): VM insights names its rule 'MSVMI-<...>' in the VM's group, the data collection
    rule wizard takes any group, and the Bicep creates 'skycraft-vm-dcr' in the platform group.
    The rules associated with the VMs of the dev and prod groups are read, and the one that sends
    to the lab's workspace is checked ('skycraft-vm-dcr' first if several do); a group, VM or
    rule that cannot be read is skipped and named, never allowed to hide a rule found elsewhere.
    Its streams count only when a data flow sends them to a destination that is the lab's
    workspace, by whatever name the destination has: the data collection rules wizard writes one
    flow per data source to an 'la-<n>' destination, the Bicep one flow to its own name.
    The alert rule is found through its scope (issues #355, #365): the rule named
    'skycraft-cpu-alert' that watches a SkyCraft VM, in whatever group it sits, since the Portal
    defaults the rule's group to the VM's. Its name stays literal because the guide has the
    learner type it and VM insights' recommended alerts put other rules on the same VM. Names
    stay literal where the guide has the learner type both name and group: the action group and
    the diagnostic setting.

    The log search alert is found by relation only (issue #357): a scheduled query rule whose
    query reads Heartbeat and that watches a SkyCraft VM or the lab's workspace, in any group and
    under any name; one that notifies the lab's action group is preferred. A listing that fails
    is a failure, never a pass.

    The Azure Monitor Agent is checked on every VM the lab's rule is associated with (issue #369):
    its extension must be present and Succeeded, and the workspace must hold a Heartbeat row from
    each of those VMs from the last 15 minutes. A failed extension read or workspace query is a
    failure, never a pass. While every agent is Succeeded and a VM's Heartbeat is still missing,
    the wait for its first row is keyed to when that VM's agent extension was installed: the time
    of its last successful 'Create or Update Virtual Machine Extension' event in the activity log
    (the extension's own instance view carries no time), and the query is repeated once a minute,
    with a progress line, until -AgentInstallWaitMinutes after that time. The first row takes up
    to about 90 minutes after the install (85 were seen on a new workspace), often much sooner on a
    workspace that already has a Heartbeat table (3 to 13 minutes were seen on a recovered one). The install time is read
    again every 5 minutes, so a reinstall during the wait restarts the count. An agent installed
    longer ago than the bound with still no row fails at once, naming the cause: the agent is
    installed but not sending. Without a readable install
    time (no event, or the log cannot be read) the short -HeartbeatWaitMinutes applies, and the
    message says the time was unknown.
    A new workspace has no Heartbeat table until the first row arrives, up to about 40 minutes
    after the workspace is created; until then the query fails with BadRequest (failed to resolve
    the table). While every agent is Succeeded, that is read as 'workspace not ready' and the
    query is repeated once a minute for up to -NewWorkspaceWaitMinutes, with a progress line per
    minute; if the table never appears the check fails and the message names that cause.

.PARAMETER Environment
    Target environment prefix when checking VM resources: its group's VMs are searched first for
    the data collection rule, then the other environment's. Default: dev

.PARAMETER HeartbeatWaitMinutes
    How long to keep waiting for a first Heartbeat row when the agent's install time cannot be
    read (see -AgentInstallWaitMinutes). 0 queries once. Counted from the moment the Heartbeat
    table exists. Default: 10

.PARAMETER AgentInstallWaitMinutes
    How long after an agent extension was installed to keep waiting for the first Heartbeat row
    of its VM; the row takes up to about 90 minutes after the install, often much sooner.
    Counted from the install time in the activity log, so a run started late waits only for
    the rest, and an agent older than this fails at once when its VM has no row. The wait
    applies only while every agent is Succeeded. 0 queries once. Default: 90

.PARAMETER NewWorkspaceWaitMinutes
    How long to keep waiting for the Heartbeat table itself to exist, which a new workspace
    creates only with its first row (about 40 minutes after the workspace is created). The wait
    applies only while every agent is Succeeded. 0 fails at once when the table is missing.
    Default: 45

.EXAMPLE
    .\Test-Lab.ps1
    .\Test-Lab.ps1 -Environment dev

.NOTES
    Project: SkyCraft
    Author: SkyCraft
    Date: 2026-04-06
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts, Az.Resources, Az.OperationalInsights, Az.Monitor, Az.Storage

[CmdletBinding()]
param(
    [Parameter()]
    [ValidateSet('dev', 'prod')]
    [string]$Environment = 'dev',

    [Parameter()]
    [ValidateRange(0, 60)]
    [int]$HeartbeatWaitMinutes = 10,

    [Parameter()]
    [ValidateRange(0, 120)]
    [int]$NewWorkspaceWaitMinutes = 45,

    [Parameter()]
    [ValidateRange(0, 120)]
    [int]$AgentInstallWaitMinutes = 90
)

$ErrorActionPreference = 'Stop'
# Exit-Lab ends the script with exit code 0 or 1 and leaves an interactive session open (#257).
Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false

# A terminating error under Stop ends the script through Exit-Lab, so a re-run at the prompt sees exit 1 (#398).
trap { Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red; Exit-Lab -FailureCount 1 }

# Configuration
$platformRg     = 'platform-skycraft-swc-rg'
$workspaceName  = 'platform-skycraft-swc-law'
$dcrName        = 'skycraft-vm-dcr'
$actionGroupName = 'skycraft-ops-ag'
$alertRuleName  = 'skycraft-cpu-alert'
$storageRg      = 'platform-skycraft-swc-rg'
$location       = ($env:SKYCRAFT_LOCATION ?? 'swedencentral')
# Explicit api-versions for the raw ARM reads (#452); Sweden Central serves both.
$dcrApiVersion         = '2023-03-11'
$metricAlertApiVersion = '2018-03-01'
$scheduledQueryApiVersion = '2023-12-01'

$passCount = 0
$failCount = 0
$skipCount = 0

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
    } catch [System.OperationCanceledException] {
        # Skip-LabCheck: the check could not run, so it is neither a pass nor a failure (#530).
        Write-Host " SKIPPED ($($_.Exception.Message))" -ForegroundColor Yellow
        $script:skipCount++
    } catch {
        Write-Host " FAIL ($($_.Exception.Message))" -ForegroundColor Red
        $script:failCount++
    }
}

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  Lab 5.1 - Deployment Validation" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""

# Verify login
$context = Get-AzContext
if (-not $context) {
    Write-Host "  [ERROR] Not logged into Azure. Run 'Connect-AzAccount' first." -ForegroundColor Red
    Exit-Lab -FailureCount 1 -PassCount 0
}
Write-Host "  Account: $($context.Account.Id)" -ForegroundColor Gray
Write-Host ""

# ============================================================================
# Log Analytics Workspace Tests
# ============================================================================
Write-Host "[Log Analytics Workspace]" -ForegroundColor Yellow

$wsCache = Get-AzOperationalInsightsWorkspace -ResourceGroupName $platformRg -Name $workspaceName -ErrorAction SilentlyContinue

Invoke-Test "Workspace '$workspaceName' exists" {
    return ($null -ne $wsCache -and $wsCache.Name -eq $workspaceName)
}

Invoke-Test "Workspace SKU is PerGB2018" {
    return ($wsCache.Sku -eq 'PerGB2018')
}

Invoke-Test "Workspace retention is at least 30 days" {
    return ($wsCache.RetentionInDays -ge 30)
}

Invoke-Test "Workspace location is $location" {
    return ($wsCache.Location -eq $location)
}

Invoke-Test "Workspace has correct tags (Project, Environment, CostCenter)" {
    return ($wsCache.Tags.Project -eq 'SkyCraft' -and $wsCache.Tags.Environment -eq 'Platform' -and $wsCache.Tags.CostCenter -eq 'MSDN')
}

# ============================================================================
# Data Collection Rule Tests
# ============================================================================
Write-Host ""
Write-Host "[VM Insights Data Collection Rule]" -ForegroundColor Yellow

# Found through the VM it applies to, not by name and group (#355): a VM's data collection rule
# associations name the rules that apply to it, wherever they live and whatever they are called.
# DCR detail is read from the raw ARM body (Get-AzResource -ExpandProperties) so the camelCase
# destinations/dataFlows structure matches the ARM schema.
$vmGroups = @("$Environment-skycraft-swc-rg") + @(@('dev', 'prod') | Where-Object { $_ -ne $Environment } | ForEach-Object { "$_-skycraft-swc-rg" })
$dcrResource    = $null
$dcrVmNames     = @()
$dcrVmIds       = @()
$dcrLookupError = $null
$dcrUnread      = @()   # what could not be read, when what was read shows no rule
try {
    $ruleVms    = [ordered]@{}   # rule id (lower case) -> names of the VMs it is associated with
    $readErrors = @()
    $vmsRead    = 0
    $vmsSeen    = @()
    # Each group, VM and rule is read on its own: one that cannot be read (a missing group, a
    # failed call, an association left pointing at a deleted rule or at a rule in another
    # subscription) is noted and skipped, so it never hides the lab's rule found elsewhere.
    foreach ($group in $vmGroups) {
        try {
            $vms = @(Get-AzResource -ResourceGroupName $group -ResourceType 'Microsoft.Compute/virtualMachines' -ErrorAction Stop | Where-Object { $_ })
        }
        catch {
            $readErrors += "VMs in '$group': $($_.Exception.Message)"
            continue
        }
        foreach ($vm in $vms) {
            try {
                $response = Invoke-AzRestMethod -Method GET -Path "$($vm.ResourceId)/providers/Microsoft.Insights/dataCollectionRuleAssociations?api-version=2023-03-11" -ErrorAction Stop
            }
            catch {
                $readErrors += "associations of '$($vm.Name)': $($_.Exception.Message)"
                continue
            }
            if ($response.StatusCode -ne 200) {
                $readErrors += "associations of '$($vm.Name)': HTTP $($response.StatusCode)"
                continue
            }
            $vmsRead++
            $vmsSeen += $vm
            foreach ($association in @(($response.Content | ConvertFrom-Json).value)) {
                # An association with a data collection endpoint names no rule.
                $ruleId = "$($association.properties.dataCollectionRuleId)"
                if (-not $ruleId) { continue }
                $key = $ruleId.ToLowerInvariant()
                if (-not $ruleVms.Contains($key)) { $ruleVms[$key] = [pscustomobject]@{ Id = $ruleId; Vms = @(); VmIds = @() } }
                $ruleVms[$key].Vms += $vm.Name
                $ruleVms[$key].VmIds += $vm.ResourceId
            }
        }
    }

    $rules = foreach ($entry in $ruleVms.Values) {
        try {
            $rule = Get-AzResource -ResourceId $entry.Id -ApiVersion $dcrApiVersion -ExpandProperties -ErrorAction Stop
        }
        catch {
            $readErrors += "rule '$($entry.Id)': $($_.Exception.Message)"
            continue
        }
        if (-not $rule) {
            $readErrors += "rule '$($entry.Id)': not found"
            continue
        }
        $sendsHere = $null -ne $wsCache -and (@($rule.Properties.destinations.logAnalytics | ForEach-Object { "$($_.workspaceResourceId)" }) -contains $wsCache.ResourceId)
        [pscustomobject]@{ Resource = $rule; Vms = $entry.Vms; VmIds = $entry.VmIds; SendsHere = $sendsHere; Preferred = ($rule.Name -eq $dcrName) }
    }
    # The rule that sends to the lab's workspace is the lab's; the Bicep's name breaks a tie.
    $chosen = @($rules) | Where-Object { $_ } |
        Sort-Object -Property @{ Expression = 'SendsHere'; Descending = $true }, @{ Expression = 'Preferred'; Descending = $true } |
        Select-Object -First 1
    if ($chosen) {
        $dcrResource = $chosen.Resource
        $dcrVmNames  = $chosen.Vms
        $dcrVmIds    = $chosen.VmIds
    }
    elseif ($readErrors.Count -gt 0 -and ($vmsRead -eq 0 -or $ruleVms.Count -gt 0)) {
        # Nothing was read, or every associated rule was unreadable: the lookup itself failed.
        throw "could not read $($readErrors -join '; ')"
    }
    else {
        # What was read carries no rule; what was not is said next to the step to take.
        $dcrUnread = $readErrors
    }
}
catch {
    $dcrLookupError = $_.Exception.Message
}

# With no rule found, name the VMs that already carry the agent: they are installed but collect
# nothing until the rule is associated with them (#475).
$noRuleNote = ''
if (-not $dcrResource -and -not $dcrLookupError) {
    $agentOnly = @(foreach ($seen in $vmsSeen) {
        try {
            $response = Invoke-AzRestMethod -Method GET -Path "$($seen.ResourceId)/extensions?api-version=2024-07-01" -ErrorAction Stop
            if ($response.StatusCode -ne 200) { continue }
            $hasAgent = @(($response.Content | ConvertFrom-Json).value) |
                Where-Object { $_.properties.publisher -eq 'Microsoft.Azure.Monitor' -and $_.properties.type -in @('AzureMonitorLinuxAgent', 'AzureMonitorWindowsAgent') }
            if ($hasAgent) { $seen.Name }
        }
        catch { continue }
    })
    if ($agentOnly.Count -gt 0) { $noRuleNote = "; $($agentOnly -join ', ') carries the agent but no association" }
}

Invoke-Test "Data collection rule associated with a VM in $($vmGroups -join ' or ')" {
    if ($dcrLookupError) { throw $dcrLookupError }
    if (-not $dcrResource) {
        $unread = if ($dcrUnread.Count -gt 0) { "; could not read $($dcrUnread -join '; ')" } else { '' }
        Write-Host " (no rule is associated with these VMs$noRuleNote - Step 5.1.2$unread)" -NoNewline -ForegroundColor Gray
        return $false
    }
    Write-Host " ('$($dcrResource.Name)' in $($dcrResource.ResourceGroupName), on $($dcrVmNames -join ', '))" -NoNewline -ForegroundColor Gray
    $ruleState = "$($dcrResource.Properties.provisioningState)"
    if ($ruleState -ne 'Succeeded') {
        Write-Host " (rule provisioning state is '$ruleState', expected Succeeded)" -NoNewline -ForegroundColor Gray
        return $false
    }
    return $true
}

Invoke-Test "DCR destination points to workspace" {
    if (-not $dcrResource -or -not $wsCache) { return $false }
    $destWsIds = @($dcrResource.Properties.destinations.logAnalytics | ForEach-Object { "$($_.workspaceResourceId)" })
    return ($destWsIds -contains $wsCache.ResourceId)
}

# Streams that reach the lab's workspace, matched through the destination's workspace, not its
# name: the wizard names it 'la-<n>' and writes one flow per data source (#355).
$dcrStreamsHere = @()
if ($dcrResource -and $wsCache) {
    $destNames = @($dcrResource.Properties.destinations.logAnalytics |
        Where-Object { "$($_.workspaceResourceId)" -eq $wsCache.ResourceId } | ForEach-Object { "$($_.name)" })
    $dcrStreamsHere = @($dcrResource.Properties.dataFlows |
        Where-Object { @($_.destinations | Where-Object { "$_" -in $destNames }).Count -gt 0 } |
        ForEach-Object { @($_.streams) + @($_.outputStream) } | Where-Object { $_ } | ForEach-Object { "$_" } | Select-Object -Unique)
}

# Perf, not InsightsMetrics: Step 5.1.4 queries the Perf table (#369).
Invoke-Test "DCR sends Perf to the workspace" {
    return ($dcrStreamsHere -contains 'Microsoft-Perf')
}

Invoke-Test "DCR sends Syslog to the workspace" {
    return ($dcrStreamsHere -contains 'Microsoft-Syslog')
}

# What the rule collects, not only where it sends it (#480). A Syslog source with every facility is
# the cost case the guide's Syslog note warns about: the workspace bills each GB it ingests. The
# facilities of all sources count together: a wizard whose ticks were cleared before Save stores the
# ticked ones at their level and every other facility as a second source at Debug (seen 2026-11-06).
Invoke-Test "DCR Syslog sources collect chosen facilities, not all 25" {
    if (-not $dcrResource) { return $false }
    $sources = @($dcrResource.Properties.dataSources.syslog | Where-Object { $_ })
    $everything = @($sources | Where-Object {
        $facilities = @($_.facilityNames | ForEach-Object { "$_" })
        $facilities -contains '*' -or @($facilities | Select-Object -Unique).Count -ge 25
    })
    if ($everything.Count -gt 0) {
        Write-Host " ($(($everything | ForEach-Object { "'$($_.name)'" }) -join ', ') collects every facility, and the workspace bills every GB it ingests: keep only the facilities you want, one or two at Warning - Step 5.1.2)" -NoNewline -ForegroundColor Gray
        return $false
    }
    $together = @($sources | ForEach-Object { @($_.facilityNames) } | ForEach-Object { "$_" } | Select-Object -Unique)
    if ($together.Count -ge 25) {
        Write-Host " (the sources $(($sources | ForEach-Object { "'$($_.name)'" }) -join ', ') together collect all $($together.Count) facilities, and the workspace bills every GB it ingests: re-tick the facilities you want on the Data source tab before Save, so no second source holds the others - Step 5.1.2)" -NoNewline -ForegroundColor Gray
        return $false
    }
    return $true
}

# The guide's wizard step asks for the four tags; the Portal's tag input can leave one empty (#480).
Invoke-Test "DCR carries the four SkyCraft tags with a value" {
    if (-not $dcrResource) { return $false }
    $tags = $dcrResource.Tags
    $missing = @('Project', 'Environment', 'CostCenter', 'Owner' |
        Where-Object { -not $tags -or [string]::IsNullOrWhiteSpace("$($tags[$_])") })
    if ($missing.Count -gt 0) {
        Write-Host " (no value for the tag $($missing -join ', ') on '$($dcrResource.Name)' - Step 5.1.2)" -NoNewline -ForegroundColor Gray
        return $false
    }
    return $true
}

# ============================================================================
# Azure Monitor Agent Tests (#369)
# ============================================================================
Write-Host ""
Write-Host "[Azure Monitor Agent]" -ForegroundColor Yellow

# The lab's VMs are the ones its rule is associated with; a rule without an agent collects nothing.
$agentTypes  = @('AzureMonitorLinuxAgent', 'AzureMonitorWindowsAgent')
$agentStates = [ordered]@{}   # VM name -> provisioning state, 'missing', or the read error
$agentExtIds = @{}            # VM name -> the agent extension's resource id
$vmCreated   = @{}            # VM name -> when this build of the VM was created (UTC), or why it is not known
$agentsReady = $false
if ($dcrVmIds.Count -gt 0) {
    for ($i = 0; $i -lt $dcrVmIds.Count; $i++) {
        try {
            $response = Invoke-AzRestMethod -Method GET -Path "$($dcrVmIds[$i])/extensions?api-version=2024-07-01" -ErrorAction Stop
            if ($response.StatusCode -ne 200) { throw "HTTP $($response.StatusCode)" }
            $agent = @(($response.Content | ConvertFrom-Json).value) |
                Where-Object { $_.properties.publisher -eq 'Microsoft.Azure.Monitor' -and $_.properties.type -in $agentTypes } |
                Select-Object -First 1
            $agentStates[$dcrVmNames[$i]] = if ($agent) { "$($agent.properties.provisioningState)" } else { 'missing' }
            if ($agent) {
                $agentExtIds[$dcrVmNames[$i]] = "$($dcrVmIds[$i])/extensions/$($agent.name)"
                # The activity log keeps the events of an earlier build of a VM with the same name (#513).
                try {
                    $vmResponse = Invoke-AzRestMethod -Method GET -Path "$($dcrVmIds[$i])?api-version=2024-07-01" -ErrorAction Stop
                    if ($vmResponse.StatusCode -ne 200) { throw "HTTP $($vmResponse.StatusCode)" }
                    $created = ($vmResponse.Content | ConvertFrom-Json).properties.timeCreated
                    if (-not $created) { throw 'the VM has no timeCreated' }
                    $vmCreated[$dcrVmNames[$i]] = [pscustomobject]@{ Time = ([datetime]$created).ToUniversalTime(); Reason = $null }
                }
                catch {
                    $vmCreated[$dcrVmNames[$i]] = [pscustomobject]@{ Time = $null; Reason = $_.Exception.Message }
                }
            }
        }
        catch {
            $agentStates[$dcrVmNames[$i]] = "unreadable: $($_.Exception.Message)"
        }
    }
    $agentsReady = @($agentStates.Values | Where-Object { $_ -ne 'Succeeded' }).Count -eq 0
}

Invoke-Test "Azure Monitor Agent Succeeded on the rule's VMs" {
    if ($agentStates.Count -eq 0) {
        Write-Host " (no VM carries the lab's rule$noRuleNote - Step 5.1.2)" -NoNewline -ForegroundColor Gray
        return $false
    }
    $unread = @($agentStates.Keys | Where-Object { $agentStates[$_] -like 'unreadable:*' })
    if ($unread.Count -gt 0) {
        throw "could not read the extensions of $(($unread | ForEach-Object { "'$_' ($($agentStates[$_] -replace '^unreadable: '))" }) -join ', ')"
    }
    $summary = ($agentStates.Keys | ForEach-Object { "$_ $($agentStates[$_])" }) -join ', '
    $step = if ($agentsReady) { '' } else { ' - Step 5.1.2 installs it' }
    Write-Host " ($summary$step)" -NoNewline -ForegroundColor Gray
    return $agentsReady
}

# When a VM's agent extension last installed successfully, as UTC, or $null with the reason. The
# extension's instance view has no time, the activity log has one event per write (issue #369).
function Get-AgentInstallTime {
    param([string]$ExtensionId, $VmCreated)
    # Events from before this build of the VM belong to an earlier VM of the same name, and the log
    # lags the install by a few minutes; without the creation time they cannot be told apart (#513).
    if (-not $VmCreated -or -not $VmCreated.Time) {
        $why = if ($VmCreated -and $VmCreated.Reason) { $VmCreated.Reason } else { 'it was not read' }
        return [pscustomobject]@{ Time = $null; Reason = "the VM creation time is not known ($why), so earlier builds' install events cannot be ruled out" }
    }
    try {
        $events = @(Get-AzActivityLog -ResourceId $ExtensionId -StartTime (Get-Date).AddDays(-14) -WarningAction SilentlyContinue -ErrorAction Stop)
    }
    catch {
        return [pscustomobject]@{ Time = $null; Reason = "the activity log could not be read: $($_.Exception.Message)" }
    }
    # Plain output carries strings, detailed output localizable strings with a Value.
    $writes = @($events | Where-Object {
        $op = if ($_.OperationName.Value) { "$($_.OperationName.Value)" } else { "$($_.OperationName)" }
        $status = if ($_.Status.Value) { "$($_.Status.Value)" } else { "$($_.Status)" }
        $status -eq 'Succeeded' -and $op -match 'Create or Update|extensions/write'
    })
    if ($writes.Count -eq 0) {
        return [pscustomobject]@{ Time = $null; Reason = 'the activity log has no successful install of the extension in the last 14 days' }
    }
    $current = @($writes | Where-Object { ([datetime]$_.EventTimestamp).ToUniversalTime() -ge $VmCreated.Time })
    if ($current.Count -eq 0) {
        return [pscustomobject]@{ Time = $null; Reason = 'the activity log shows no successful install since the VM was created (the log can lag a few minutes)' }
    }
    $latest = ($current | Sort-Object -Property EventTimestamp -Descending | Select-Object -First 1).EventTimestamp
    [pscustomobject]@{ Time = ([datetime]$latest).ToUniversalTime(); Reason = $null }
}

$heartbeatWindow = 15
# Waiting only helps a Succeeded agent whose first rows, or whose workspace's table, are still on their way.
# $heartbeatWait bounds the row wait only where the agent's install time is not known.
$heartbeatWait = if ($agentsReady) { $HeartbeatWaitMinutes } else { 0 }
$tableWait     = if ($agentsReady) { $NewWorkspaceWaitMinutes } else { 0 }
$installWait   = $AgentInstallWaitMinutes
# A workspace without its Heartbeat table answers BadRequest: failed to resolve the table.
$tableMissingPattern = 'BadRequest|Bad Request|Failed to resolve|could not be resolved|SEM0100'
Invoke-Test "Heartbeat from the rule's VMs in the last $heartbeatWindow minutes" {
    if ($dcrVmIds.Count -eq 0) {
        Write-Host " (no VM carries the lab's rule$noRuleNote - Step 5.1.2)" -NoNewline -ForegroundColor Gray
        return $false
    }
    if (-not $wsCache) { throw "workspace '$workspaceName' not found" }
    $idList = ($dcrVmIds | ForEach-Object { "'$($_.ToLowerInvariant())'" }) -join ', '
    $query = "Heartbeat | where TimeGenerated > ago($($heartbeatWindow)m) | where tolower(_ResourceId) in ($idList) | summarize LastHeartbeat = max(TimeGenerated) by VmId = tolower(_ResourceId)"
    $started       = Get-Date
    $tableDeadline = $started.AddMinutes($tableWait)
    $rowDeadline   = $null   # set when the table first exists; bounds the wait where no install time is known
    $installs      = @{}     # VM name -> install time or why there is none, and when it was read
    while ($true) {
        $tableError = $null
        $result     = $null
        try {
            $result = Invoke-AzOperationalInsightsQuery -WorkspaceId "$($wsCache.CustomerId)" -Query $query -ErrorAction Stop
        }
        catch {
            # Only a missing table is waited for; any other failure is a failure.
            if ($_.Exception.Message -match "\b(Forbidden|Unauthorized)\b") {
                # A session started from an access token holds no Log Analytics token: the check
                # cannot run, so it is SKIPPED with the reason and never counted as a pass (#530).
                Skip-LabCheck -Reason "$($_.Exception.Message) (the session may lack a Log Analytics token: sign in with Connect-AzAccount, not -AccessToken)"
            }
            if ($_.Exception.Message -notmatch $tableMissingPattern -or $null -ne $rowDeadline) { throw }
            $tableError = $_.Exception.Message
        }
        if (-not $tableError) {
            if ($null -eq $result) { throw 'the workspace query returned nothing' }
            if ($result.Error) {
                if ("$($result.Error.Message)" -notmatch $tableMissingPattern -or $null -ne $rowDeadline) { throw "the workspace query failed: $($result.Error.Message)" }
                $tableError = "$($result.Error.Message)"
            }
        }
        if ($tableError) {
            $waited = [int][math]::Floor(((Get-Date) - $started).TotalMinutes)
            if ((Get-Date) -ge $tableDeadline) {
                $after = if ($tableWait -gt 0) { " after waiting $waited of $tableWait minutes" } else { '' }
                Write-Host " (the Heartbeat table does not exist in '$workspaceName' yet${after}: a new workspace creates it with the first row, up to about 40 minutes after the workspace is created; run again later - Step 5.1.3. Query said: $tableError)" -NoNewline -ForegroundColor Gray
                return $false
            }
            Write-Host ''
            Write-Host "    workspace not ready: no Heartbeat table yet, waited $waited of $tableWait minutes, trying again in 60 seconds" -ForegroundColor Gray
            Start-Sleep -Seconds 60
            continue
        }
        if ($null -eq $rowDeadline) { $rowDeadline = (Get-Date).AddMinutes($heartbeatWait) }
        $seen = @($result.Results | ForEach-Object { "$($_.VmId)" })
        $missing = @(for ($i = 0; $i -lt $dcrVmIds.Count; $i++) { if ($dcrVmIds[$i].ToLowerInvariant() -notin $seen) { $dcrVmNames[$i] } })
        # A Failed or missing agent explains the gap; there is nothing to wait for.
        if ($missing.Count -eq 0 -or -not $agentsReady) { break }
        # The first row follows the install by up to about 90 minutes: wait to a bound after the
        # install time, or only -HeartbeatWaitMinutes where it is not known.
        $now = (Get-Date).ToUniversalTime()
        $stillWaiting = @()
        foreach ($name in $missing) {
            # Read again every 5 minutes: a reinstall during the wait moves the install time.
            if (-not $installs.ContainsKey($name) -or ((Get-Date) - $installs[$name].ReadAt).TotalMinutes -ge 5) {
                $read = if ($agentExtIds[$name]) { Get-AgentInstallTime -ExtensionId $agentExtIds[$name] -VmCreated $vmCreated[$name] }
                        else { [pscustomobject]@{ Time = $null; Reason = 'the extension id is not known' } }
                # A read that fails later keeps the time already known.
                if (-not $read.Time -and $installs.ContainsKey($name) -and $installs[$name].Time) { $read = $installs[$name] }
                $installs[$name] = [pscustomobject]@{ Time = $read.Time; Reason = $read.Reason; ReadAt = (Get-Date) }
            }
            $install = $installs[$name]
            if ($install.Time) {
                if ($now -lt $install.Time.AddMinutes($installWait)) { $stillWaiting += $name }
            }
            elseif ((Get-Date) -lt $rowDeadline) { $stillWaiting += $name }
        }
        if ($stillWaiting.Count -eq 0) { break }
        $progress = foreach ($name in $stillWaiting) {
            if ($installs[$name].Time) {
                $age = [int][math]::Floor(($now - $installs[$name].Time).TotalMinutes)
                "$name (agent installed $age of $installWait minutes ago)"
            }
            else { "$name (install time unknown, waiting up to $heartbeatWait minutes)" }
        }
        Write-Host ''
        Write-Host "    waiting for the first Heartbeat row from $($progress -join ', '), trying again in 60 seconds" -ForegroundColor Gray
        Start-Sleep -Seconds 60
    }
    if ($missing.Count -gt 0) {
        $causes = foreach ($name in $missing) {
            $install = $installs[$name]
            if (-not $install) { $name }
            elseif ($install.Time) {
                $age = [int][math]::Floor(((Get-Date).ToUniversalTime() - $install.Time).TotalMinutes)
                "$name (agent installed $age minutes ago, past the $installWait-minute bound the first row takes: the agent is installed but not sending, check that the VM runs and that the rule is associated with it)"
            }
            else { "$name (install time unknown: $($install.Reason); waited $heartbeatWait minutes)" }
        }
        Write-Host " (no row from $($causes -join '; ') - Steps 5.1.2 and 5.1.3)" -NoNewline -ForegroundColor Gray
        return $false
    }
    return $true
}

# ============================================================================
# Action Group Tests
# ============================================================================
Write-Host ""
Write-Host "[Action Group]" -ForegroundColor Yellow

Invoke-Test "Action Group '$actionGroupName' exists" {
    $ag = Get-AzActionGroup -ResourceGroupName $platformRg -Name $actionGroupName -ErrorAction SilentlyContinue
    return ($null -ne $ag -and $ag.Name -eq $actionGroupName)
}

Invoke-Test "Action Group shortName is 'SkyCraftOps'" {
    $ag = Get-AzActionGroup -ResourceGroupName $platformRg -Name $actionGroupName -ErrorAction SilentlyContinue
    return ($ag.GroupShortName -eq 'SkyCraftOps')
}

Invoke-Test "Action Group has at least one email receiver" {
    $ag = Get-AzActionGroup -ResourceGroupName $platformRg -Name $actionGroupName -ErrorAction SilentlyContinue
    # Guard against $null ag — @($null).Count is 1 (false positive without this guard)
    return ($null -ne $ag -and @($ag.EmailReceiver).Count -gt 0)
}

Invoke-Test "Action Group is enabled" {
    $ag = Get-AzActionGroup -ResourceGroupName $platformRg -Name $actionGroupName -ErrorAction SilentlyContinue
    return ($ag.Enabled -eq $true)
}

# ============================================================================
# Metric Alert Tests
# ============================================================================
Write-Host ""
Write-Host "[Metric Alert]" -ForegroundColor Yellow

# Found through its scope, not by group (#355, #365): the Portal defaults the rule's group to the
# watched VM's group, so the rule the learner named 'skycraft-cpu-alert' is looked for on a
# SkyCraft VM in any group. The name stays the guide's: VM insights' recommended alerts put
# several other CPU and memory rules on the same VM, so the scope alone cannot tell the lab's
# rule apart. All the alert checks below read the rule found here.
$vmScope          = '/providers/Microsoft\.Compute/virtualMachines/(dev|prod)-skycraft-swc-'
$alert            = $null
$alertOnVm        = $false
$alertListError   = $null
$alertOtherOnVm   = @()
try {
    $allAlertRules = @(Get-AzMetricAlertRuleV2 -ErrorAction Stop | Where-Object { $_ })
    $alertRulesOnVm = @($allAlertRules | Where-Object { @($_.Scopes | Where-Object { "$_" -match $vmScope }).Count -gt 0 })
    # A named rule on a SkyCraft VM first, in the guide's group before any other; then a named
    # rule in the guide's group that watches something else, which the checks below still read.
    $alert = @($allAlertRules | Where-Object { $_.Name -eq $alertRuleName -and ($_ -in $alertRulesOnVm -or $_.ResourceGroup -eq $platformRg) }) |
        Sort-Object -Property @{ Expression = { $_ -in $alertRulesOnVm }; Descending = $true }, @{ Expression = { $_.ResourceGroup -eq $platformRg }; Descending = $true } |
        Select-Object -First 1
    $alertOnVm      = $null -ne $alert -and $alert -in $alertRulesOnVm
    $alertOtherOnVm = @($alertRulesOnVm | Where-Object { $_.Name -ne $alertRuleName })
}
catch {
    # Listing the subscription failed: the guide's own group and name still find the rule.
    $alertListError = $_.Exception.Message
    $alert = Get-AzMetricAlertRuleV2 -ResourceGroupName $platformRg -Name $alertRuleName -ErrorAction SilentlyContinue
}

Invoke-Test "Alert rule '$alertRuleName' exists" {
    if ($null -ne $alert -and $alert.Name -eq $alertRuleName) {
        $where = if ($alert.ResourceGroup -and $alert.ResourceGroup -ne $platformRg) { "; Step 5.1.5 puts it in $platformRg, either group works" } else { '' }
        $watches = if ($alertOnVm) { ", on a SkyCraft VM" } else { '' }
        Write-Host " (in $($alert.ResourceGroup)$watches$where)" -NoNewline -ForegroundColor Gray
        return $true
    }
    if ($alertListError) {
        Write-Host " (no rule named '$alertRuleName' in $platformRg; the subscription's alert rules could not be listed: $alertListError)" -NoNewline -ForegroundColor Gray
    }
    elseif ($alertOtherOnVm.Count -gt 0) {
        $found = ($alertOtherOnVm | ForEach-Object { "'$($_.Name)' in $($_.ResourceGroup)" }) -join ', '
        Write-Host " (no rule named '$alertRuleName' on a SkyCraft VM; found $found - Step 5.1.5 names the rule '$alertRuleName')" -NoNewline -ForegroundColor Gray
    }
    else {
        Write-Host " (no rule named '$alertRuleName' on a SkyCraft VM - Step 5.1.5)" -NoNewline -ForegroundColor Gray
    }
    return $false
}

Invoke-Test "Alert rule is enabled" {
    return ($null -ne $alert -and $alert.Enabled -eq $true)
}

Invoke-Test "Alert rule severity is 2 (Warning)" {
    return ($null -ne $alert -and $alert.Severity -eq 2)
}

Invoke-Test "Alert rule window size is 5 minutes" {
    return ($null -ne $alert -and $alert.WindowSize -eq [System.TimeSpan]::FromMinutes(5))
}

Invoke-Test "Alert rule evaluation frequency is 1 minute" {
    return ($null -ne $alert -and $alert.EvaluationFrequency -eq [System.TimeSpan]::FromMinutes(1))
}

Invoke-Test "Alert rule threshold is > 80% CPU" {
    if (-not $alert) { return $false }
    # Read criteria from raw ARM (camelCase) — the typed PSMetricCriteria object
    # does not reliably expose metricName/operator across Az.Monitor versions.
    $crit = (Get-LabArmResource -ResourceId $alert.Id -ApiVersion $metricAlertApiVersion -ExpandProperties).Properties.criteria.allOf[0]
    return ($crit.metricName -eq 'Percentage CPU' -and [int]$crit.threshold -eq 80 -and $crit.operator -eq 'GreaterThan')
}

# ============================================================================
# Log Search Alert Tests (#357)
# ============================================================================
Write-Host ""
Write-Host "[Log Search Alert]" -ForegroundColor Yellow

# Found by relation, not by name or group: a rule whose query reads Heartbeat and that watches a
# SkyCraft VM or the lab's workspace. One that notifies the lab's action group comes first.
# Read from the raw ARM body, as the data collection rule is.
$actionGroupPattern = "/resourceGroups/$platformRg/providers/Microsoft\.Insights/actionGroups/$actionGroupName$"
$hbAlert          = $null
$hbAlertListError = $null
try {
    # The rules are listed without -ExpandProperties and read one by one by id at an explicit
    # api-version (#452).
    $hbCandidates = @(Get-AzResource -ResourceType 'Microsoft.Insights/scheduledQueryRules' -ErrorAction Stop |
        Where-Object { $_ } |
        ForEach-Object { Get-LabArmResource -ResourceId $_.ResourceId -ApiVersion $scheduledQueryApiVersion -ExpandProperties } |
        Where-Object { $_ } | Where-Object {
            $watchesLab = @($_.Properties.scopes | Where-Object { "$_" -match $vmScope -or ($wsCache -and "$_" -eq $wsCache.ResourceId) }).Count -gt 0
            $readsHeartbeat = @($_.Properties.criteria.allOf | Where-Object { "$($_.query)" -match '\bHeartbeat\b' }).Count -gt 0
            $watchesLab -and $readsHeartbeat
        })
    $hbAlert = $hbCandidates |
        Sort-Object -Property @{ Expression = { @($_.Properties.actions.actionGroups | Where-Object { "$_" -match $actionGroupPattern }).Count -gt 0 }; Descending = $true } |
        Select-Object -First 1
}
catch {
    $hbAlertListError = $_.Exception.Message
}

Invoke-Test "Log search alert on Heartbeat watches a SkyCraft VM or the workspace" {
    if ($hbAlertListError) { throw "could not list the log search alert rules: $hbAlertListError" }
    if (-not $hbAlert) {
        Write-Host " (no log search alert reads Heartbeat on a SkyCraft VM or '$workspaceName' - Step 5.1.8)" -NoNewline -ForegroundColor Gray
        return $false
    }
    Write-Host " ('$($hbAlert.Name)' in $($hbAlert.ResourceGroupName))" -NoNewline -ForegroundColor Gray
    return $true
}

Invoke-Test "Log search alert is enabled" {
    return ($null -ne $hbAlert -and $hbAlert.Properties.enabled -eq $true)
}

Invoke-Test "Log search alert fires when no Heartbeat row arrives (count < 1)" {
    if (-not $hbAlert) { return $false }
    $crit = @($hbAlert.Properties.criteria.allOf | Where-Object { "$($_.query)" -match '\bHeartbeat\b' })[0]
    $threshold = [double]$crit.threshold
    $belowOne = ("$($crit.operator)" -eq 'LessThan' -and $threshold -gt 0 -and $threshold -le 1) -or
        ("$($crit.operator)" -eq 'LessThanOrEqual' -and $threshold -eq 0)
    if (-not ("$($crit.timeAggregation)" -eq 'Count' -and $belowOne)) {
        Write-Host " ($($crit.timeAggregation) $($crit.operator) $($crit.threshold) - Step 5.1.8 counts rows, Less than 1)" -NoNewline -ForegroundColor Gray
        return $false
    }
    return $true
}

Invoke-Test "Log search alert notifies '$actionGroupName'" {
    if (-not $hbAlert) { return $false }
    $groups = @($hbAlert.Properties.actions.actionGroups | ForEach-Object { "$_" })
    if (@($groups | Where-Object { $_ -match $actionGroupPattern }).Count -gt 0) { return $true }
    $names = if ($groups.Count -gt 0) { ($groups | ForEach-Object { ($_ -split '/')[-1] }) -join ', ' } else { 'no action group' }
    Write-Host " (notifies $names - Step 5.1.8 picks '$actionGroupName')" -NoNewline -ForegroundColor Gray
    return $false
}

# ============================================================================
# Storage Diagnostic Settings Tests
# ============================================================================
Write-Host ""
Write-Host "[Storage Diagnostic Settings]" -ForegroundColor Yellow

Invoke-Test "Diagnostic setting 'skycraft-storage-diag' exists on blob service" {
    $storageAcct = Get-AzStorageAccount -ResourceGroupName $storageRg -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $storageAcct) { return $false }
    # Diagnostic settings are extension resources — Get-AzDiagnosticSetting reads them
    # reliably (Get-AzResource on the sub-resource id returns null).
    $diag = Get-AzDiagnosticSetting -ResourceId "$($storageAcct.Id)/blobServices/default" -Name 'skycraft-storage-diag' -ErrorAction SilentlyContinue
    return ($null -ne $diag)
}

Invoke-Test "Diagnostic setting sends StorageRead and StorageWrite to workspace" {
    $storageAcct = Get-AzStorageAccount -ResourceGroupName $storageRg -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $storageAcct) { return $false }
    $diag = Get-AzDiagnosticSetting -ResourceId "$($storageAcct.Id)/blobServices/default" -Name 'skycraft-storage-diag' -ErrorAction SilentlyContinue
    $readLog  = $diag.Log | Where-Object { $_.Category -eq 'StorageRead'  -and $_.Enabled }
    $writeLog = $diag.Log | Where-Object { $_.Category -eq 'StorageWrite' -and $_.Enabled }
    return ($null -ne $readLog -and $null -ne $writeLog)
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
if ($skipCount -gt 0) {
    Write-Host "  Skipped: $skipCount (a skipped check proves nothing: see the SKIPPED lines above)" -ForegroundColor Yellow
}
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""

Exit-Lab -FailureCount $failCount -PassCount $passCount
