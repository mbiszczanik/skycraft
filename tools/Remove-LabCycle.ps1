<#
.SYNOPSIS
    Tears down everything a lab cycle deployed, and asserts that nothing survived it.

.DESCRIPTION
    Runs each lab's own Remove-LabResource.ps1 in the order tools/lab-cycle-manifest.psd1 declares,
    then sweeps the residue no lab script owns, then checks that the subscription is actually clean
    rather than assuming it.

    THE ORDER IS NOT SIMPLY THE REVERSE OF THE DEPLOY ORDER. Lab 1.3 goes FIRST, because it owns
    the CanNotDelete locks, and a lock left in place turns every delete below it into a failure that
    reads like a permissions problem. After that the order is the reverse of the deploy order, for
    the reason the deploy order existed: a lab is removed only once everything that depended on it
    is gone.

    A FAILURE HERE DOES NOT STOP THE REST. Leaving fifteen labs standing because the first delete
    failed is how a subscription accumulates the leftovers that block the next run's preflight. Each
    failure is reported, counted, and carried to the exit code; the teardown keeps going.

    RECOVERY SERVICES VAULT - WHAT IS TRUE, AND WHAT THIS REPOSITORY BELIEVED FOR MONTHS.

      Soft delete is platform-enforced and cannot be turned off. Azure Backup's 'secure by default'
      sets softDeleteState and enhancedSecurityState to AlwaysON at 14 days on every new vault.
      Creating a vault with it disabled fails with BMSUserErrorSoftDeleteStateNotSetToAlwaysON, and
      disabling it afterwards with Set-AzRecoveryServicesVaultProperty returns BadRequest. There is
      no 'disarm soft delete' step to write, so this script does not pretend to have one.

      The vault still deletes immediately, and that is the part issue #73 originally had wrong.
      Azure permits deleting a vault holding only SOFT-DELETED items; the vault then enters a
      soft-deleted state itself, at no cost, and stops being an active ARM resource. Verified end to
      end during PR #102 with a completed on-demand backup on the protected item: stop protection
      with the recovery points removed, delete the vault, and both Get-AzRecoveryServicesVault and
      'az backup vault list' come back empty - with no waiting and no support ticket. Redeploying
      the same vault name into the same resource group succeeded immediately afterwards.

      That single-pass teardown needs Azure CLI 2.75.0+ or Az PowerShell 7.5.0+. Older tooling takes
      the other path: it insists on a completely empty vault, which soft delete makes impossible, and
      the operator is left waiting out the 14-day window - which is almost certainly where the
      'permanent RSV residual' this repository believed in came from. The floor is asserted before
      anything is deleted, so an out-of-date machine is told at the start rather than after fifteen
      labs have already been removed.

      Lab 5.2's own Remove-LabResource.ps1 does the disarm and the delete. This script does not
      duplicate that work; it orders it, and then asserts the vault is gone.

    WHAT THIS SCRIPT DELETES, AND WHAT IT ONLY CHECKS.

      It deletes the lab resource groups the manifest lists - the three environment groups and lab
      5.2's instant-restore snapshot group (#184) - last and in parallel, once every lab teardown
      has run against them. That is all it deletes.

      AzureBackupRG_<region>_<n> is CHECKED, NOT DELETED, and the distinction is the whole point.
      Azure creates that group itself: while a VM is protected, the Recovery Services Vault parks a
      Microsoft.Compute/restorePointCollections in it, and both outlive the vault. Lab 5.2's own
      Remove-LabResource.ps1 removes it - added by #111 for issue #105 - and it does so far more
      carefully than a sweep here could: THE GROUP IS SHARED. It can hold restore point collections
      belonging to protected VMs that have nothing to do with SkyCraft, so lab 5.2 removes only
      collections named 'AzureBackup_*skycraft*' and deletes the group only if that leaves it
      empty. Since #184 lab 5.2's backup policy sends its snapshots to its own tagged group
      instead, so only a policy created before that fix still leaves anything here.

      An earlier version of this script deleted any AzureBackupRG_* group whose contents were
      restore point collections and nothing else. That looks equivalent and is not: it does not ask
      whose collections they are, and on a subscription with an unrelated protected VM it would
      have taken that workload's group with it. Duplicating a delete less safely than the script
      that already owns it is worse than not duplicating it, so this one now asserts instead - a
      surviving SkyCraft collection means lab 5.2's teardown did not do its job, and that is worth
      failing over.

      NetworkWatcherRG is likewise never deleted. It is Azure's own resource group, shared with
      every other workload in the subscription; lab 5.3's own teardown removes this repository's
      children from inside it, which is the correct scope.

    Diagnostic target IDs and settings are read before any lab runs. A failed read stops teardown.
    Lab 1.3 then removes its locks, followed by diagnostic removal before the other labs run.
    A failed diagnostic removal keeps all remaining labs and groups. The sweep repeats discovery
    before each group delete, and final assertions inspect the captured IDs even after deletion.

    THEN IT CHECKS. Issue #73 is explicit that a surviving vault is a failure rather than expected
    residue, so the vaults are asserted absent rather than reported. So are the lab resource
    groups, and any SkyCraft restore point collection still parked in an AzureBackupRG_* group. An
    assertion that fails is counted like a teardown failure and leaves through the exit code,
    because a teardown that says it worked while the subscription disagrees is the exact failure
    this whole tool exists to make impossible. So is a check that could not be made: a lookup that
    failed proves nothing about what is left, and it never passes as "gone" (#290).

    -WhatIf lists the entire plan - every lab invocation, every sweep, every resource group - and
    deletes nothing. Every destructive step goes through ShouldProcess, so there is no path that
    ignores it.

    There is no Read-Host anywhere in this script. It is meant to run unattended at the end of a
    multi-hour cycle, and a confirmation prompt at that point is a teardown that silently never
    happened.

.PARAMETER SubscriptionId
    The subscription this teardown is allowed to touch. Mandatory, and compared against the
    context's id rather than its name, for the same reason Invoke-LabCycle.ps1 does it: on
    2026-08-02 an Azure context changed identity mid-session and a cleanup query answered 'nothing
    found' - correctly, against an unrelated production subscription - one line before a -Force
    delete. On a script whose whole job is deleting, that check is the difference between a bug and
    an incident.

.PARAMETER Labs
    Tear down only these labs, by phase id. The sweep and the final assertions are skipped for a
    partial teardown: a subscription that still holds fifteen labs on purpose is not one whose
    resource groups should be deleted, and asserting it is empty would report failures that are
    entirely expected.

.PARAMETER ManifestPath
    The manifest whose Teardowns, ResidualSweep and ToolingFloor sections drive this.

.PARAMETER LabRoot
    Repository root, used to resolve each lab's scripts/ directory.

.PARAMETER LogDirectory
    Where per-teardown transcripts are written.

.PARAMETER ResultsPath
    JSONL results file. Each teardown and each assertion is appended as it happens.

.PARAMETER RunId
    Correlates these results with the deploy run that produced them. Generated when absent, so the
    script is equally usable on its own.

.PARAMETER TeardownRunner
    A scriptblock invoked once per lab invocation, returning an exit code. Injectable so the
    ordering and failure-handling tests stay offline.

.PARAMETER ContextProbe
    Returns the current Azure context.

.PARAMETER ToolingFloorRunner
    Returns the tooling-floor check results. Injectable so the tests do not depend on what happens
    to be installed on the machine running them.

.PARAMETER BackupResourceGroupProbe
    Given the prefix, returns @{ Name; SkyCraftCollections } for each matching resource group that
    holds one - the group's name, and the names of the restore point collections in it that belong
    to SkyCraft. Throws when it cannot tell.

    Only SkyCraft's own, because the group is shared: an unrelated protected VM's collection lives
    in the same group and is none of this teardown's business. The filter matches lab 5.2's own,
    which is the script that actually removes them.

.PARAMETER ResourceGroupRemover
    Given a resource group name, deletes it. Returns nothing; throws on failure.

.PARAMETER ResourceGroupProbe
    Given a name, returns something truthy when that resource group still exists, nothing when it
    does not, and throws when it cannot tell.

.PARAMETER VaultProbe
    Given an AssertAbsent entry, returns something truthy when that vault still exists, nothing
    when it does not, and throws when it cannot tell.

    THE PROBES THROW RATHER THAN GUESS (#290). Until then they looked up with -ErrorAction
    SilentlyContinue, so a check that failed - a 403, throttling, a transient ARM error - returned
    nothing, and nothing reads as "gone": a surviving vault or group passed its assertion. A probe
    that throws is reported as a failed check, [FAIL] and counted in the exit code like any other
    failure, and a group whose existence could not be checked is not deleted. The defaults list
    and pick by name, so a missing object is an empty match and only a real failure throws:
    Get-AzResourceGroup -Name reports a missing group in words that are no recognised not-found
    error (docs/powershell-standards.md rule 3), and by the time the vaults are checked their
    resource group has usually been deleted by the sweep, so a lookup scoped to it would fail.

.PARAMETER BudgetProbe
    Given an AssertAbsentBudgets entry and the subscription id, returns something truthy when that
    subscription-scope budget still exists, nothing when it does not, and throws when it cannot
    tell. The default lists the budgets with Get-LabArmBudget and picks by name. An entry with a
    KeptByDesign reason is reported as kept and is not probed.

.PARAMETER PolicyAssignmentProbe
    Given an AssertAbsentPolicyAssignments entry and the subscription id, returns the Lab 1.3
    policy assignments that entry names still applied at subscription scope, nothing when there
    are none, and throws when it cannot tell. The default lists the assignments with
    Get-AzPolicyAssignment and matches them the way Lab 1.3 does (its
    scripts/LabPolicyAssignment.ps1: definition plus resource or display name). KeptByDesign works
    as for budgets.

.PARAMETER DiagnosticTargetProbe
    Lists vault and storage diagnostic target IDs within the named resource group.

.PARAMETER DiagnosticSettingProbe
    Lists settings on one captured ID. Only a genuine not-found response means absence.

.PARAMETER DiagnosticSettingRemover
    Removes settings on the supplied IDs and returns an integer failure count.

.PARAMETER UniqueNames
    The names of your own the deploy run used for resources whose names are unique across Azure,
    as passed to Invoke-LabCycle.ps1 -UniqueNames. Each value goes to its lab's teardown
    invocations, so the teardown removes the resource the run created rather than looking for the
    default (#438). A key the manifest does not declare stops the teardown before anything is
    deleted.

.PARAMETER SkipSweep
    Run the per-lab teardowns and stop. No residue sweep, no resource group deletes, no assertions.
    For a teardown that is deliberately partial.

.EXAMPLE
    .\Remove-LabCycle.ps1 -SubscriptionId 00000000-0000-0000-0000-000000000000 -WhatIf

    Prints every delete this would perform, in order, and performs none of them.

.EXAMPLE
    .\Remove-LabCycle.ps1 -SubscriptionId 00000000-0000-0000-0000-000000000000 -Confirm:$false

    The real teardown, unattended.

.EXAMPLE
    .\Remove-LabCycle.ps1 -SubscriptionId 00000000-0000-0000-0000-000000000000 -Labs 5.2, 5.3 -Confirm:$false

    Removes labs 5.3 and 5.2 only, in the manifest's order, and leaves everything else - and the
    sweep and the assertions - alone.

.NOTES
    Project: SkyCraft
    Issue:   #73
#>

#Requires -Version 7.0

[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSReviewUnusedParameter', 'LabRoot', Justification = 'False positive: read inside the default TeardownRunner closure.')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSReviewUnusedParameter', 'LogDirectory', Justification = 'False positive: read inside the default TeardownRunner closure.')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSReviewUnusedParameter', 'ResultsPath', Justification = 'False positive: read inside the $recordResult closure.')]
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$SubscriptionId,

    [Parameter()]
    [AllowEmptyCollection()]
    [string[]]$Labs = @(),

    [Parameter()]
    [string]$ManifestPath = (Join-Path $PSScriptRoot 'lab-cycle-manifest.psd1'),

    [Parameter()]
    [string]$LabRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path,

    [Parameter()]
    [string]$LogDirectory = (Join-Path $PSScriptRoot 'lab-cycle-logs'),

    [Parameter()]
    [string]$ResultsPath = (Join-Path $PSScriptRoot 'lab-cycle-logs/lab-cycle-results.jsonl'),

    [Parameter()]
    [string]$RunId = [guid]::NewGuid().ToString('N'),

    [Parameter()]
    [scriptblock]$TeardownRunner,

    [Parameter()]
    [scriptblock]$ContextProbe = { Get-AzContext },

    [Parameter()]
    [scriptblock]$ToolingFloorRunner,

    [Parameter()]
    [scriptblock]$BackupResourceGroupProbe = {
        param($Prefix)
        # 'AzureBackup_*skycraft*' is lab 5.2's own filter, and it is here for the same reason it
        # is there: the group is shared, and an unrelated protected VM's collection must not be
        # counted against this teardown. Reporting one would send someone to debug a leftover that
        # is not theirs.
        #
        # One listing of the subscription's restore point collections, not one listing per group:
        # a group lab 5.2 deleted between the two calls would fail the second, and a listing that
        # fails throws (see the probe parameters above).
        $ours = [ordered]@{}
        foreach ($collection in @(Get-AzResource -ResourceType 'Microsoft.Compute/restorePointCollections' -ErrorAction Stop)) {
            if ($collection.ResourceGroupName -notlike "$Prefix*" -or $collection.Name -notlike 'AzureBackup_*skycraft*') { continue }
            if (-not $ours.Contains($collection.ResourceGroupName)) { $ours[$collection.ResourceGroupName] = [System.Collections.Generic.List[string]]::new() }
            $ours[$collection.ResourceGroupName].Add($collection.Name)
        }
        foreach ($group in $ours.Keys) { @{ Name = $group; SkyCraftCollections = @($ours[$group]) } }
    },

    [Parameter()]
    [scriptblock]$ResourceGroupRemover = {
        param($Name)
        # -Force suppresses Az's own confirmation, which this script has already answered through
        # ShouldProcess. -AsJob starts the delete and returns: the lab groups are independent and
        # deleting them one after another is sequential multi-minute waits for no reason.
        # The jobs are waited on below, because the assertions that follow have to mean something.
        Remove-AzResourceGroup -Name $Name -Force -AsJob
    },

    [Parameter()]
    [scriptblock]$ResourceGroupProbe = {
        param($Name)
        Get-AzResourceGroup -ErrorAction Stop | Where-Object { $_.ResourceGroupName -eq $Name }
    },

    [Parameter()]
    [scriptblock]$BudgetProbe = {
        param($Entry, $SubId)
        # Listed by name from the whole subscription scope, so a missing budget is an empty match
        # and only a failed listing throws. Resource group budgets go with their group.
        Get-LabArmBudget -Scope "/subscriptions/$SubId" | Where-Object { $_.Name -eq $Entry.Name }
    },

    [Parameter()]
    [scriptblock]$PolicyAssignmentProbe = {
        param($Entry, $SubId)
        # Lab 1.3's own matcher, so the check and the lab agree on which assignment is the guide's.
        . (Join-Path $LabRoot 'module-1-identities-governance/1.3-governance/scripts/LabPolicyAssignment.ps1')
        $spec = @(Get-LabPolicyAssignmentSpec | Where-Object { $_.Name -eq $Entry.Name })
        if ($spec.Count -ne 1) { throw "Lab 1.3 has no policy assignment spec named '$($Entry.Name)'." }
        $all = @(Get-AzPolicyAssignment -Scope "/subscriptions/$SubId" -ErrorAction Stop)
        Select-LabPolicyAssignment -Assignment $all -SubscriptionId $SubId -Spec $spec[0]
    },

    [Parameter()]
    [scriptblock]$VaultProbe = {
        param($Entry)
        # The subscription's vaults, picked by group and name: the group itself is usually gone by
        # now, and a lookup scoped to it would fail.
        switch ($Entry.Kind) {
            'RecoveryServicesVault' {
                Get-AzRecoveryServicesVault -ErrorAction Stop |
                    Where-Object { $_.ResourceGroupName -eq $Entry.ResourceGroup -and $_.Name -eq $Entry.Name }
            }
            'DataProtectionBackupVault' {
                Get-AzDataProtectionBackupVault -ErrorAction Stop |
                    Where-Object { $_.Name -eq $Entry.Name -and $_.Id -like "*/resourceGroups/$($Entry.ResourceGroup)/providers/*" }
            }
            default { throw "No probe for vault kind '$($Entry.Kind)'." }
        }
    },

    [Parameter()]
    [scriptblock]$DiagnosticTargetProbe = { param($Name) Get-LabDiagnosticResourceId -ResourceGroupName $Name },

    [Parameter()]
    [scriptblock]$DiagnosticSettingProbe = { param($Id) Get-LabResourceDiagnosticSetting -ResourceId $Id },

    [Parameter()]
    [scriptblock]$DiagnosticSettingRemover = { param($Ids) Remove-LabResourceDiagnosticSetting -ResourceId $Ids -Confirm:$false },

    [Parameter()]
    [hashtable]$UniqueNames = @{},

    [Parameter()]
    [switch]$SkipSweep
)

$ErrorActionPreference = 'Stop'

Import-Module (Join-Path $PSScriptRoot 'LabCycle.psm1') -Force
Import-Module (Join-Path $PSScriptRoot 'LabCommon.psm1') -Force -Verbose:$false

if (-not $TeardownRunner) {
    $shimPath = Join-Path $PSScriptRoot 'Invoke-LabScript.ps1'
    $TeardownRunner = {
        param($Invocation)

        $scriptsDir = Join-Path (Join-Path $LabRoot $Invocation.Lab) 'scripts'
        $safeId     = $Invocation.Lab -replace '[^A-Za-z0-9._-]', '-'

        $result = Invoke-LabScriptProcess -ShimPath $shimPath `
            -ScriptPath (Join-Path $scriptsDir 'Remove-LabResource.ps1') `
            -Arguments $Invocation.Arguments `
            -WorkingDirectory $scriptsDir `
            -TimeoutMs $Invocation.TimeoutMs `
            -TranscriptPath (Join-Path $LogDirectory "$safeId.teardown.log")

        if ($result.TimedOut) { 124 } else { [int]$result.ExitCode }
    }.GetNewClosure()
}

if (-not (Test-Path -LiteralPath $ManifestPath)) {
    Write-Host "[ERROR] Manifest not found: $ManifestPath" -ForegroundColor Red
    $Host.SetShouldExit(2)
    exit 2
}
$manifest = Import-PowerShellDataFile -LiteralPath $ManifestPath

$uniqueNameProblems = @(Get-LabCycleUnknownUniqueName -Declared $manifest.UniqueNames -UniqueNames $UniqueNames)
if ($uniqueNameProblems.Count -gt 0) {
    foreach ($problem in $uniqueNameProblems) { Write-Host "[ERROR] -UniqueNames: $problem" -ForegroundColor Red }
    $Host.SetShouldExit(2)
    exit 2
}

# An OnlyWhenNamed teardown (Lab 1.1, #527) runs only when -Labs names a phase of its lab, as its phase does.
$namedLabs = @(@($manifest.Phases) | Where-Object { @($Labs) -contains $_.Id } | ForEach-Object { $_.Lab })
$teardowns = @(@($manifest.Teardowns) | Where-Object { -not $_.OnlyWhenNamed -or $_.Lab -in $namedLabs })
$partial   = $false
if (@($Labs).Count -gt 0) {
    $partial = $true
    # A selection names phases; a teardown entry names a lab. Mapped through the manifest's own
    # phases so the two never have to be kept in step by hand.
    $labsById = @{}
    foreach ($phase in @($manifest.Phases)) { $labsById[$phase.Id] = $phase.Lab }

    $unknown = @($Labs | Where-Object { -not $labsById.ContainsKey($_) })
    if ($unknown.Count -gt 0) {
        Write-Host "[ERROR] -Labs names phases that are not in the manifest: $($unknown -join ', ')" -ForegroundColor Red
        $Host.SetShouldExit(2)
        exit 2
    }

    $wanted    = @($Labs | ForEach-Object { $labsById[$_] })
    $teardowns = @($teardowns | Where-Object { $_.Lab -in $wanted })
}

$results     = [System.Collections.Generic.List[hashtable]]::new()
$leftBehind  = [System.Collections.Generic.List[hashtable]]::new()
$assertions  = [System.Collections.Generic.List[hashtable]]::new()

$recordResult = {
    param($Record)
    if ($WhatIfPreference) { return }
    $line = [ordered]@{ RunId = $RunId; At = (Get-Date).ToString('o'); SubscriptionId = $SubscriptionId; Kind = 'Teardown' }
    foreach ($key in $Record.Keys) { $line[$key] = $Record[$key] }
    Write-LabCycleResultLine -Path $ResultsPath -Record $line
}.GetNewClosure()

Write-Host ''
Write-Host "Lab cycle teardown - $($teardowns.Count) lab(s)" -ForegroundColor Cyan
Write-Host "  Subscription: $SubscriptionId" -ForegroundColor Gray
Write-Host "  Manifest:     $ManifestPath" -ForegroundColor Gray
Write-Host "  Run id:       $RunId" -ForegroundColor Gray
if ($WhatIfPreference) { Write-Host '  -WhatIf - the plan is printed and nothing is deleted' -ForegroundColor Yellow }
if ($partial) {
    Write-Host "  -Labs: only $($Labs -join ', '). The residue sweep and the final assertions are skipped: a subscription that still holds the other labs on purpose is not one to assert empty." -ForegroundColor Yellow
}
if ($SkipSweep -and -not $partial) {
    Write-Host '  -SkipSweep: per-lab teardown only. Nothing is swept, no resource group is deleted, and nothing is asserted.' -ForegroundColor Yellow
}
Write-Host ''

# -- Tooling floor -----------------------------------------------------------------------------
# First, and before anything is deleted. See the RECOVERY SERVICES VAULT note above for why an
# out-of-date az CLI or Az PowerShell turns a single-pass teardown into a 14-day wait, and why
# learning that at the end is much worse than learning it here.
if (-not $ToolingFloorRunner) {
    $ToolingFloorRunner = {
        Test-LabCycleToolingFloor -MinimumAzCli $manifest.ToolingFloor.AzCli `
            -MinimumAzPowerShell $manifest.ToolingFloor.AzPowerShell
    }.GetNewClosure()
}

Write-Host '  Preflight' -ForegroundColor Cyan
$checks = [System.Collections.Generic.List[hashtable]]::new()
foreach ($check in @(& $ToolingFloorRunner)) { $checks.Add($check) }

# The subscription check runs whatever the tooling said, because its answer is the one an operator
# most needs to see: 'your az is old AND you are pointed at the wrong subscription' is two facts,
# and reporting only the first would let the second be discovered on the next attempt.
$checks.Add((Test-LabCycleSubscription -SubscriptionId $SubscriptionId -ContextProbe $ContextProbe))

foreach ($check in $checks) {
    if (-not $check.Ok) { Write-Host "    [STOP] $($check.Name): $($check.Detail)" -ForegroundColor Red }
    else { Write-Host "    [ OK ] $($check.Name): $($check.Detail)" -ForegroundColor DarkGray }
}
$blocked = @($checks | Where-Object { -not $_.Ok })
if ($blocked.Count -gt 0) {
    Write-Host ''
    Write-Host "[ERROR] Teardown refused to start: $($blocked[0].Name)" -ForegroundColor Red
    Write-Host '        Nothing has been deleted.' -ForegroundColor Gray
    $Host.SetShouldExit(3)
    exit 3
}
Write-Host ''

# Capture before any parent can disappear. Read failures stop even the first lab.
$sweep = $manifest.ResidualSweep
$doSweep = -not $SkipSweep -and -not $partial
$diagnosticIds = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
if ($doSweep) {
    try {
        foreach ($name in @($sweep.ResourceGroups)) {
            foreach ($id in @(& $DiagnosticTargetProbe $name)) {
                if (-not $id) { continue }
                $prefix = "/subscriptions/$SubscriptionId/resourceGroups/$name/providers/"
                if (-not ([string]$id).StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
                    throw "Diagnostic target is outside resource group '$name' in the selected subscription."
                }
                $null = $diagnosticIds.Add([string]$id)
            }
        }
        # Known IDs also catch settings orphaned before this run could discover their parents.
        foreach ($target in @($sweep.DiagnosticResources | Where-Object { $_ })) {
            if ($target.ResourceGroup -notin @($sweep.ResourceGroups)) { throw 'Known diagnostic target is outside the sweep groups.' }
            if ($target.ResourceType -notin @('Microsoft.KeyVault/vaults', 'Microsoft.RecoveryServices/vaults', 'Microsoft.DataProtection/backupVaults', 'Microsoft.Storage/storageAccounts')) { throw 'Unsupported known diagnostic resource type.' }
            $targetName = if ($target.NameParameter -and $UniqueNames.ContainsKey($target.NameParameter)) { $UniqueNames[$target.NameParameter] } else { $target.Name }
            if (-not $targetName -or $targetName -match '[/\\]') { throw 'Invalid known diagnostic resource name.' }
            $id = "/subscriptions/$SubscriptionId/resourceGroups/$($target.ResourceGroup)/providers/$($target.ResourceType)/$targetName"
            $null = $diagnosticIds.Add($id)
            if ($target.ResourceType -eq 'Microsoft.Storage/storageAccounts') {
                foreach ($service in 'blobServices', 'fileServices', 'queueServices', 'tableServices') { $null = $diagnosticIds.Add("$id/$service/default") }
            }
        }
        foreach ($id in $diagnosticIds) { $null = @(& $DiagnosticSettingProbe $id) }
    }
    catch {
        $record = @{ Lab = '(diagnostics)'; Status = 'Failed'; ExitCode = 1; Detail = "Diagnostic preflight failed; no lab teardown ran: $_" }
        & $recordResult $record
        Write-Host "[ERROR] $($record.Detail)" -ForegroundColor Red
        $Host.SetShouldExit(3)
        exit 3
    }
}

$lockOwner = @($manifest.Phases | Where-Object { $_.Id -eq '1.3' } | ForEach-Object { $_.Lab })
$diagnosticsCleared = -not $doSweep
$clearDiagnostics = {
    if ($diagnosticIds.Count -eq 0) { return $true }
    if (-not $PSCmdlet.ShouldProcess('captured lab resources', 'remove diagnostic settings before resource teardown')) { return $true }
    try {
        $count = & $DiagnosticSettingRemover @($diagnosticIds)
        if ($null -eq $count -or $count -isnot [int] -or $count -ne 0) { throw "Diagnostic removal reported '$count' failures (an integer zero is required)." }
        return $true
    }
    catch {
        & $recordResult @{ Lab = '(diagnostics)'; Status = 'Failed'; ExitCode = 1; Detail = "$_" }
        Write-Host "[ERROR] Diagnostic cleanup failed. Remaining labs and resource groups are kept: $_" -ForegroundColor Red
        return $false
    }
}

# -- Per-lab teardown --------------------------------------------------------------------------
Write-Host '  Labs' -ForegroundColor Cyan
foreach ($entry in $teardowns) {
    if (-not $diagnosticsCleared -and $entry.Lab -notin $lockOwner) {
        if (-not (& $clearDiagnostics)) { $Host.SetShouldExit(1); exit 1 }
        $diagnosticsCleared = $true
    }
    $worstExit = 0
    $ran       = $false

    $labNames = Get-LabCycleUniqueNameArgument -Declared $manifest.UniqueNames -UniqueNames $UniqueNames -Lab $entry.Lab -Step Remove
    foreach ($manifestInvocation in @($entry.Invocations)) {
        # Copied, so the names do not leak into the manifest hashtable.
        $invocation = @{}
        foreach ($key in $manifestInvocation.Keys) { $invocation[$key] = $manifestInvocation[$key] }
        foreach ($key in $labNames.Keys) { $invocation[$key] = $labNames[$key] }
        $described = ($invocation.Keys | Sort-Object | ForEach-Object { "-$_ $($invocation[$_])" }) -join ' '
        if (-not $PSCmdlet.ShouldProcess("$($entry.Lab) [$described]", 'run Remove-LabResource.ps1')) { continue }

        $ran = $true
        # Each invocation carries its own arguments. Labs 3.2, 4.3 and 4.4 have no 'all' in their
        # -Environment ValidateSet, so one call per environment is the only way to remove
        # everything they deployed.
        $code = & $TeardownRunner @{
            Lab       = $entry.Lab
            Arguments = $invocation
            TimeoutMs = $entry.TimeoutMs
        }
        $code = if ($code -is [int]) { $code } else { [int]$code.ExitCode }
        if ($code -ne 0 -and $worstExit -eq 0) { $worstExit = $code }
    }

    if (-not $ran) {
        Write-Host "    [PLAN] $($entry.Lab)" -ForegroundColor Gray
        continue
    }

    if ($worstExit -eq 0) {
        $record = @{ Lab = $entry.Lab; Status = 'Removed'; ExitCode = 0 }
        Write-Host "    [ OK ] $($entry.Lab)" -ForegroundColor Green
    }
    else {
        $record = @{ Lab = $entry.Lab; Status = 'Failed'; ExitCode = $worstExit }
        Write-Host "    [FAIL] $($entry.Lab) - exited $worstExit (continuing; the other labs still have to go)" -ForegroundColor Red
    }
    $results.Add($record)
    & $recordResult $record

    # Guarded rather than wrapped: @($null) is a one-element array holding $null, so an unguarded
    # foreach over a missing LeavesBehind adds one empty residue entry per lab and the report
    # claims things were left behind that do not exist.
    if ($entry.LeavesBehind) {
        foreach ($residue in @($entry.LeavesBehind)) {
            $leftBehind.Add(@{ Lab = $entry.Lab; What = $residue.What; Why = $residue.Why })
        }
    }
}

foreach ($residue in $leftBehind) {
    Write-Host "    [KEPT] $($residue.Lab): $($residue.What) - $($residue.Why)" -ForegroundColor Yellow
}

# -- Residue sweep, and the assertions -----------------------------------------------------------
if (-not $diagnosticsCleared) {
    if (-not (& $clearDiagnostics)) { $Host.SetShouldExit(1); exit 1 }
    $diagnosticsCleared = $true
}

if (-not $doSweep) {
    Write-Host ''
    Write-Host '  Sweep and assertions skipped for a partial teardown.' -ForegroundColor Yellow
}
else {
    Write-Host ''
    Write-Host '  Sweep' -ForegroundColor Cyan

    # AzureBackupRG_<region>_<n> is NOT deleted here - see the header. Lab 5.2's own teardown owns
    # it and filters by ownership, which this script cannot do as safely on a shared group. It is
    # asserted below instead.

    # The lab resource groups, last and in parallel. Each is independent of the others, and
    # a resource group delete is minutes rather than seconds. These are the only things this script
    # deletes directly.
    $jobs = @()
    foreach ($name in @($sweep.ResourceGroups)) {
        # A check that failed is not "already gone", and it is no licence to delete either: the
        # group is left alone and the failure counted (#290).
        try { $present = & $ResourceGroupProbe $name }
        catch {
            $record = @{ Lab = '(sweep)'; Status = 'Failed'; ExitCode = 1; Target = $name; Detail = "could not check whether it exists: $_" }
            $results.Add($record)
            & $recordResult $record
            Write-Host "    [FAIL] $name - could not check whether it exists, so it was not deleted: $_" -ForegroundColor Red
            continue
        }
        if (-not $present) {
            Write-Host "    [ -- ] $name already gone" -ForegroundColor DarkGray
            continue
        }
        if (-not $PSCmdlet.ShouldProcess($name, 'delete lab resource group')) {
            Write-Host "    [PLAN] delete $name" -ForegroundColor Gray
            continue
        }
        try {
            $groupIds = @(& $DiagnosticTargetProbe $name)
            foreach ($id in $groupIds) {
                $prefix = "/subscriptions/$SubscriptionId/resourceGroups/$name/providers/"
                if (-not ([string]$id).StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) { throw "Diagnostic target is outside '$name'." }
                $null = $diagnosticIds.Add([string]$id)
            }
            if ($groupIds.Count -gt 0) {
                $count = & $DiagnosticSettingRemover $groupIds
                if ($null -eq $count -or $count -isnot [int] -or $count -ne 0) { throw "Diagnostic removal reported '$count' failures." }
            }
        }
        catch {
            $record = @{ Lab = '(sweep)'; Status = 'Failed'; ExitCode = 1; Target = $name; Detail = "Diagnostic cleanup failed; group kept: $_" }
            $results.Add($record)
            & $recordResult $record
            Write-Host "    [FAIL] $name - $($record.Detail)" -ForegroundColor Red
            continue
        }
        Write-Host "    [ .. ] deleting $name" -ForegroundColor Yellow
        try { $jobs += @{ Name = $name; Job = (& $ResourceGroupRemover $name) } }
        catch {
            $record = @{ Lab = '(sweep)'; Status = 'Failed'; ExitCode = 1; Target = $name; Detail = "$_" }
            $results.Add($record)
            & $recordResult $record
            Write-Host "    [FAIL] $name - $_" -ForegroundColor Red
        }
    }

    foreach ($started in $jobs) {
        try {
            if ($started.Job) { $started.Job | Wait-Job | Receive-Job -ErrorAction Stop | Out-Null }
            $record = @{ Lab = '(sweep)'; Status = 'Removed'; ExitCode = 0; Target = $started.Name }
            Write-Host "    [ OK ] $($started.Name)" -ForegroundColor Green
        }
        catch {
            $record = @{ Lab = '(sweep)'; Status = 'Failed'; ExitCode = 1; Target = $started.Name; Detail = "$_" }
            Write-Host "    [FAIL] $($started.Name) - $_" -ForegroundColor Red
        }
        $results.Add($record)
        & $recordResult $record
    }

    # -- Assertions ------------------------------------------------------------------------------
    # Not reported as residue. Issue #73 is explicit: a surviving vault is a failure, and treating
    # it as expected residue is how this repository spent months believing in a 14-day wait that
    # was not there. A teardown that says it worked while the subscription disagrees is the exact
    # failure this tool exists to make impossible, so these leave through the exit code.
    #
    # Skipped entirely under -WhatIf: nothing was deleted, so everything would still be present and
    # every assertion would fail for the one reason that is not interesting.
    if (-not $WhatIfPreference) {
        Write-Host ''
        Write-Host '  Assertions' -ForegroundColor Cyan

        # A check that fails is a failed assertion, not a pass: before #290 the probes swallowed
        # their errors, and a vault nobody could read passed as gone.
        foreach ($entry in @($sweep.AssertAbsent)) {
            try { $survivor = & $VaultProbe $entry }
            catch {
                $detail = "Could not check whether $($entry.Kind) '$($entry.Name)' in '$($entry.ResourceGroup)' is gone. A check that failed is not 'gone'; run it again once the cause is fixed. Error: $_"
                $assertions.Add(@{ Name = "$($entry.Kind) absent"; Ok = $false; Detail = $detail })
                Write-Host "    [FAIL] $detail" -ForegroundColor Red
                continue
            }
            if ($survivor) {
                $detail = "$($entry.Kind) '$($entry.Name)' still exists in '$($entry.ResourceGroup)'. Its lab's own Remove-LabResource.ps1 reported no failure, so this is a teardown that lied. Check the transcript for that lab, and check the az CLI / Az PowerShell versions above: older tooling refuses to delete a vault holding soft-deleted items and leaves it exactly like this."
                $assertions.Add(@{ Name = "$($entry.Kind) absent"; Ok = $false; Detail = $detail })
                Write-Host "    [FAIL] $detail" -ForegroundColor Red
            }
            else {
                $assertions.Add(@{ Name = "$($entry.Kind) absent"; Ok = $true; Detail = "$($entry.Name) is gone" })
                Write-Host "    [ OK ] $($entry.Kind) '$($entry.Name)' is gone" -ForegroundColor Green
            }
        }

        # Subscription-scope budgets and policy assignments a lab creates and its own teardown
        # removes (#526). A listing that throws is a failed assertion, never 'gone'.
        $subscriptionScoped = @(
            @{ Kind = 'budget'; Entries = $sweep.AssertAbsentBudgets; Probe = $BudgetProbe }
            @{ Kind = 'policy assignment'; Entries = $sweep.AssertAbsentPolicyAssignments; Probe = $PolicyAssignmentProbe }
        )
        foreach ($check in $subscriptionScoped) {
            $assertionName = "$($check.Kind) absent"
            foreach ($entry in @($check.Entries | Where-Object { $_ })) {
                $label = "Lab $($entry.Lab) $($check.Kind) '$($entry.Name)'"
                if ($entry.KeptByDesign) {
                    $assertions.Add(@{ Name = $assertionName; Ok = $true; Detail = "$label is kept by design: $($entry.KeptByDesign)" })
                    Write-Host "    [KEPT] $label - $($entry.KeptByDesign)" -ForegroundColor Yellow
                    continue
                }
                try { $survivor = & $check.Probe $entry $SubscriptionId }
                catch {
                    $detail = "Could not check whether $label is gone. A check that failed is not 'gone'; run it again once the cause is fixed. Error: $_"
                    $assertions.Add(@{ Name = $assertionName; Ok = $false; Detail = $detail })
                    Write-Host "    [FAIL] $detail" -ForegroundColor Red
                    continue
                }
                if ($survivor) {
                    $detail = "$label still exists at subscription scope. Lab $($entry.Lab)'s own Remove-LabResource.ps1 removes it, so check that lab's transcript."
                    $assertions.Add(@{ Name = $assertionName; Ok = $false; Detail = $detail })
                    Write-Host "    [FAIL] $detail" -ForegroundColor Red
                }
                else {
                    $assertions.Add(@{ Name = $assertionName; Ok = $true; Detail = "$($entry.Name) is gone" })
                    Write-Host "    [ OK ] $label is gone" -ForegroundColor Green
                }
            }
        }

        # A GROUP THAT STILL EXISTS IS NOT THE FAILURE; one that still holds a SkyCraft restore
        # point collection is. The group is shared, so an unrelated protected VM legitimately keeps
        # it alive, and asserting the group away would fail on a subscription that is doing nothing
        # wrong. What must be gone is our contribution to it.
        $backupGroups = $null
        $backupCheckError = $null
        try { $backupGroups = @(& $BackupResourceGroupProbe $sweep.BackupResourceGroupPrefix) }
        catch { $backupCheckError = $_ }
        $ourLeftovers = @(
            foreach ($group in @($backupGroups)) {
                if (-not $group) { continue }
                foreach ($collection in @($group.SkyCraftCollections)) {
                    if ($collection) { "$($group.Name)/$collection" }
                }
            }
        )

        if ($backupCheckError) {
            $detail = "Could not check the $($sweep.BackupResourceGroupPrefix)* groups for SkyCraft restore point collections. A check that failed is not 'none left'; run it again once the cause is fixed. Error: $backupCheckError"
            $assertions.Add(@{ Name = 'no SkyCraft restore point collection left'; Ok = $false; Detail = $detail })
            Write-Host "    [FAIL] $detail" -ForegroundColor Red
        }
        elseif ($ourLeftovers.Count -gt 0) {
            $detail = "SkyCraft restore point collections still parked in Azure Backup groups: $($ourLeftovers -join ', '). Lab 5.2's Remove-LabResource.ps1 is what removes these, so its teardown did not finish - check that lab's transcript."
            $assertions.Add(@{ Name = 'no SkyCraft restore point collection left'; Ok = $false; Detail = $detail })
            Write-Host "    [FAIL] $detail" -ForegroundColor Red
        }
        else {
            $assertions.Add(@{ Name = 'no SkyCraft restore point collection left'; Ok = $true; Detail = 'none' })
            Write-Host '    [ OK ] no SkyCraft restore point collection remains in any AzureBackupRG_* group' -ForegroundColor Green
        }

        foreach ($name in @($sweep.ResourceGroups)) {
            try { $present = & $ResourceGroupProbe $name }
            catch {
                $assertions.Add(@{ Name = 'lab resource group absent'; Ok = $false; Detail = "could not check whether '$name' is gone: $_" })
                Write-Host "    [FAIL] could not check whether resource group '$name' is gone: $_" -ForegroundColor Red
                continue
            }
            if ($present) {
                $assertions.Add(@{ Name = 'lab resource group absent'; Ok = $false; Detail = "'$name' still exists" })
                Write-Host "    [FAIL] resource group '$name' still exists" -ForegroundColor Red
            }
            else {
                $assertions.Add(@{ Name = 'lab resource group absent'; Ok = $true; Detail = "'$name' is gone" })
                Write-Host "    [ OK ] resource group '$name' is gone" -ForegroundColor Green
            }
        }

        foreach ($id in $diagnosticIds) {
            try {
                $remaining = @(& $DiagnosticSettingProbe $id)
                $ok = @($remaining | Where-Object { $_ }).Count -eq 0
                $detail = if ($ok) { "No diagnostic settings remain on '$id'." } else { "Diagnostic settings remain on deleted target '$id'." }
            }
            catch { $ok = $false; $detail = "Could not check diagnostic settings on '$id': $_" }
            $assertions.Add(@{ Name = 'diagnostic settings absent'; Ok = $ok; Detail = $detail })
            if (-not $ok) { Write-Host "    [FAIL] $detail" -ForegroundColor Red }
        }

        foreach ($assertion in $assertions) {
            $assertionStatus = if ($assertion.Ok) { 'Passed' } else { 'Failed' }
            & $recordResult @{ Lab = '(assertion)'; Status = $assertionStatus; Target = $assertion.Name; Detail = $assertion.Detail }
        }
    }
}

$failedCount    = @($results | Where-Object { $_.Status -eq 'Failed' }).Count
$assertionFails = @($assertions | Where-Object { -not $_.Ok }).Count

Write-Host ''
Write-Host "  Removed $(@($results | Where-Object { $_.Status -eq 'Removed' }).Count)  Failed $failedCount  Assertions failed $assertionFails" -ForegroundColor Cyan
if ($leftBehind.Count -gt 0) {
    Write-Host "  Left behind on purpose: $($leftBehind.Count) - see the entries above, and TROUBLESHOOTING.md." -ForegroundColor Yellow
}
Write-Host ''

[pscustomobject]@{
    RunId               = $RunId
    Teardowns           = $results
    LeftBehind          = $leftBehind
    Assertions          = $assertions
    TeardownFailedCount = $failedCount
    AssertionFailedCount = $assertionFails
}

# Both counts, because both mean the subscription is not in the state this script claims. A
# teardown that failed is one the operator has to finish by hand; an assertion that failed is one
# where every delete reported success and the subscription still disagrees, which is worse.
#
# $Host.SetShouldExit as well as `exit`, for the reason tests/Exit-Code-Propagation.Tests.ps1
# exists: a '#Requires -Modules' script launched with 'pwsh -File' has its `exit` discarded and the
# process reports 0 regardless.
$exitCode = $failedCount + $assertionFails
$Host.SetShouldExit($exitCode)
exit $exitCode
