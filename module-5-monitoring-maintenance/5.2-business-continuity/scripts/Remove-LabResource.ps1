<#
.SYNOPSIS
    Removes Lab 5.2 Business Continuity & Disaster Recovery resources.

.DESCRIPTION
    Cleans up Lab 5.2 BCDR resources in the correct dependency order:
    1. Blob backup instances (Backup Vault)
    2. RBAC role assignments granted to the Backup Vault identity on the storage account
       (Storage Blob Data Owner, Storage Account Backup Contributor)
    3. Backup Vault (platform-skycraft-swc-bv), after every diagnostic setting on it is removed
    4. VM backup protection item with data deletion
    5. Recovery Services Vault (platform-skycraft-swc-rsv), after every diagnostic setting on it
       is removed
    6. The instant-restore snapshot resource group platform-skycraft-swc-rpc<n>-rg, with the
       restore point collection inside it. SkyCraft owns it (main.bicep creates it and the VM
       backup policy names it, issue #184), so it is deleted outright.
    7. Orphaned Azure Backup restore point collections and the AzureBackupRG_<location>_*
       resource groups that held them, once those groups are empty. Only a policy created
       before issue #184 leaves these behind.

    Steps 6 and 7 first end the shared access signature (SAS) on the collection's disk restore
    points. A backup job that ran while the cleanup started can leave one, and ARM then refuses to
    delete the collection or its group (ResourceGroupDeletionBlocked, 'Call EndGetAccess before
    deleting the VM restore point'). The calls are the Disk Restore Points list and Revoke Access
    operations; a delete that still reports an outstanding SAS is retried, since the revoke can
    take a moment to reach ARM (issue #366).
    8. The alert processing rule skycraft-backup-critical-apr (Step 5.2.9, issue #366).
    9. Azure Site Recovery (Step 5.2.6, issue #366): the replication of the world VM is disabled,
       a test failover left uncleaned is cleaned up first, and then the target group
       platform-skycraft-neu-asr-rg is deleted with the vault, cache storage account, target VNet
       and replica disks in it.

    Notes:
    - The role assignments are removed before the Backup Vault so its managed
      identity is still resolvable; otherwise they would be orphaned on the
      storage account after the vault (and its identity) is deleted. They are
      read and removed through the Azure Resource Manager role assignments API
      (tools/LabCommon.psm1), so the cleanup needs no Microsoft Graph sign-in
      (issue #397).
    - Deleting a vault does not delete its diagnostic settings, and they re-attach to the next
      vault created with the same id (issue #373: 'rsv-backup-reports-diag' and
      'bv-backup-reports-diag' from step 5.2.8). Each vault's diagnostic settings are listed and
      removed, whatever their names, before the vault is deleted. A listing or a removal that
      fails is counted and the vault stays, so a rerun can still reach its settings.
    - The Site Recovery replication is disabled before its target group is deleted: a vault
      that still holds a replication item cannot be deleted. The Mobility service extensions
      stay on the VM (they cost nothing and a new replication reuses them). A replication item that could not be looked up or
      disabled keeps the group in place, so a rerun finds it.
    - VMs and Storage Accounts from earlier labs are NOT removed by this script.
    - The Key Vault Administrator role of the Backup Management Service app on Lab 3.2's
      dev-skycraft-swc-kv stays: finding that app needs Microsoft Graph (issue #397). Remove it
      on the key vault's Access control (IAM) page while the key vault stays.

    Every step continues on error, so a single stuck resource does not strand the rest. A step
    that fails is reported as [ERROR] with the Azure error message and counted; if any step
    failed the script exits 1 - so a masked failure cannot be mistaken for a clean cleanup.

    A resource that does not exist is not a failure. A lookup that fails with an error (a 403,
    throttling, a transient ARM error) is: it cannot tell whether the resource is gone, so it is
    reported as [ERROR] and counted the same way (issue #238, as #227 did for Lab 1.1). Only a
    lookup that succeeds and finds nothing, or a getter that reports the resource as not found,
    means "absent" - Test-LabNotFoundError tells the two apart. A resource whose dependants could
    not be looked up stays where it is:
    - the snapshot resource group and SkyCraft's restore point collections in AzureBackupRG_*
      survive a Recovery Services Vault or VM backup item lookup that failed, as they survive a
      VM whose protection could not be stopped;
    - the Backup Vault survives a blob backup instance, storage account or role assignment
      lookup that failed, and a role assignment it could not remove, so its identity is still
      there for a rerun to remove the assignments with;
    - an AzureBackupRG_* group survives a failed check that it is empty.

    Lab 1.3's CanNotDelete lock on the platform and prod groups refuses steps 1-5 (ScopeLocked,
    issue #372). Those deletes run inside Invoke-LabWithoutLock (tools/LabCommon.psm1), which
    lifts the lock, runs them and puts it back with the same name, level and notes, also when
    one fails. A lock it cannot read, lift or restore is an [ERROR] and counted; any other lock
    is left alone.

    Every exit goes through Exit-Lab (tools/LabCommon.psm1): 1 when anything failed, 0
    otherwise. Run as "pwsh -File", where #Requires -Modules would drop a bare "exit 1"
    (issue #104), it also sets the process exit code; run at a prompt or by another script,
    it leaves the session open and the code in $LASTEXITCODE (issue #257).

.PARAMETER ProdSaName
    Production storage account name. Default: prodskycraftswcsa. Pass the name given to Lab 4.1's
    Deploy-Bicep.ps1.
.PARAMETER KeyVaultName
    Name of Lab 3.2's key vault, when it was created under another name. The script does not
    touch the vault; the name only appears in the note on the Key Vault Administrator role that
    stays on it. Default: dev-skycraft-swc-kv

.PARAMETER Force
    Skip confirmation prompts.

.EXAMPLE
    .\Remove-LabResource.ps1

.EXAMPLE
    .\Remove-LabResource.ps1 -Force

.NOTES
    Project: SkyCraft
    Lab: 5.2 - Business Continuity & Disaster Recovery
    Version: 1.5.0
    Date: 2026-10-29
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts, Az.RecoveryServices, Az.DataProtection, Az.Resources, Az.Storage, Az.Monitor

[CmdletBinding(SupportsShouldProcess, ConfirmImpact = 'High')]
param(
    [Parameter()]
    [ValidatePattern('^[a-z0-9]{3,24}$')]
    [string]$ProdSaName = 'prodskycraftswcsa',
    [ValidateLength(3, 24)]
    [string]$KeyVaultName = 'dev-skycraft-swc-kv',

    [Parameter()]
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
# Exit-Lab ends the script with exit code 0 or 1 and leaves an interactive session open (#257).
# The module's role assignment helpers use the ARM API, not Microsoft Graph (#397).
Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false

# A terminating error under Stop ends the script through Exit-Lab, so a re-run at the prompt sees exit 1 (#398).
trap { Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red; Exit-Lab -FailureCount 1 }
if ($Force) { $ConfirmPreference = 'None' }

$platformRg     = 'platform-skycraft-swc-rg'
$prodRg         = 'prod-skycraft-swc-rg'
$rsvName        = 'platform-skycraft-swc-rsv'
$bvName         = 'platform-skycraft-swc-bv'
$storageAccount = $ProdSaName
$location       = ($env:SKYCRAFT_LOCATION ?? 'swedencentral')
$aprName        = 'skycraft-backup-critical-apr'
# Azure Site Recovery target (main.bicep or Step 5.2.6): everything it needs lives in this group.
$asrRgName      = 'platform-skycraft-neu-asr-rg'
$asrVaultName   = 'platform-skycraft-neu-asr-rsv'
# Azure Backup names the snapshot group <prefix><n><suffix>; main.bicep creates n = 1, and the
# service adds n = 2, 3, ... only when one group fills up. The pattern covers all of them.
$snapshotRgPattern = 'platform-skycraft-swc-rpc*-rg'
# Restore point collections are Microsoft.Compute; their disk restore points are served by the
# disk provider's own api-version line. Both read live on 2026-11-01 (#366).
$restorePointApiVersion     = '2024-07-01'
$diskRestorePointApiVersion = '2025-01-02'

# Minimum Az.RecoveryServices for the one-pass vault delete (see the prerequisite check below).
$rsvMinModuleVersion = [version]'7.5.0'

# Counts lookups that failed and resources that exist but could not be deleted. Absent
# resources are not failures.
$script:cleanupFailures = 0
# Set when a VM backup item could not be stopped, or the vault or its backup items could not be
# looked up; the snapshot group must then survive (step 6).
$script:protectionStillOn = $false
# Set when the vault's blob backup instances or its role assignments on the storage account could
# not be looked up, or a role assignment could not be removed; the Backup Vault must then survive
# (step 3). Deleting it takes its identity along, and an assignment left on the storage account
# would be orphaned for good: a rerun finds no vault and exits 0.
$script:backupVaultMustStay = $false
# A blob backup instance may still exist, so point-in-time restore stays on (#364).
$script:blobInstanceKept = $false
# Set when the Site Recovery vault or its replication items could not be looked up, or a
# replication could not be disabled; the target group must then survive (step 10): deleting it
# would fail on the vault, or hide an item that is still billing.
$script:asrGroupMustStay = $false

# Roles granted to the Backup Vault identity by New-LabBlobBackup.ps1 (must be revoked here)
$backupRoles = @(
    @{ Name = 'Storage Blob Data Owner';            RoleId = 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b' },
    @{ Name = 'Storage Account Backup Contributor'; RoleId = 'e5e2a7ff-d759-4cd2-bb51-3152d37e2eb1' }
)

# Whether a lookup's error says the resource does not exist, rather than that the lookup failed.
# Every getter below reports a missing resource as an ARM 404, in one of these shapes:
#   - Get-AzStorageAccount and Get-AzRecoveryServicesVault (CloudException): "The Resource
#     '<type>/<name>' under resource group '<rg>' was not found.", code ResourceNotFound; when the
#     group is gone as well, "Resource group '<rg>' could not be found.", code
#     ResourceGroupNotFound; with no error body, "Operation returned an invalid status code
#     'NotFound'". The exception carries the code in Body and the status in Response.
#   - Get-AzDataProtectionBackupVault and -BackupInstance (generated cmdlets): the same ARM
#     messages, with the code as the error id ("ResourceNotFound,Get-AzDataProtectionBackupVault").
#   - Azure.Core clients: "Status: 404 (Not Found)" and "ErrorCode: ResourceNotFound".
# The list getters - Get-AzResourceGroup, Get-AzResource, Get-AzRecoveryServicesBackupItem and
# Get-LabArmRoleAssignment (tools/LabCommon.psm1, the ARM role assignments API, issue #397) -
# return nothing when nothing matches; Get-AzResource still reports a group that is gone as
# ResourceGroupNotFound, and Get-LabArmRoleAssignment throws ARM's error code (ResourceNotFound
# for a storage account that is gone) in its message. A missing subscription is a 404 too, but it means
# the context is wrong, not that the resource is gone, so it never reads as "absent".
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
        # ResponseStatusCode: the generated cmdlets' RestException, which may carry no error body.
        foreach ($status in @($exception.Response.StatusCode, $exception.ResponseStatusCode, $exception.Status)) {
            if ("$status" -in @('404', 'NotFound')) { $status404 = $true }
        }
    }
    $text = $evidence -join "`n"

    if ($text -match 'SubscriptionNotFound|subscription .{0,80}(could not be|was not) found') { return $false }
    if ($status404) { return $true }
    return $text -match '\bResource(Group)?NotFound\b|was not found|Resource group .{0,100}could not be found|invalid status code ''NotFound''|\b404 \(Not Found\)'
}

# Runs one lookup with -ErrorAction Stop inside $Lookup, and returns what it found:
#   Value     the lookup's output, as an array - empty when the resource is absent
#   NotFound  the getter reported the resource as not found (Test-LabNotFoundError)
#   Failed    the lookup failed any other way: it is reported as [ERROR] and counted, because it
#             cannot tell whether the resource is gone, and the caller keeps its dependants
function Invoke-LabLookup {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)]
        [string]$Target,

        [Parameter(Mandatory = $true)]
        [scriptblock]$Lookup
    )

    try {
        $value = @(& $Lookup)
        return [pscustomobject]@{ Value = $value; NotFound = $false; Failed = $false }
    } catch {
        if (Test-LabNotFoundError -ErrorRecord $_) {
            return [pscustomobject]@{ Value = @(); NotFound = $true; Failed = $false }
        }
        $script:cleanupFailures++
        Write-Host "  [ERROR] Could not look up $($Target): $_" -ForegroundColor Red
        Write-Host "    A failed lookup is not 'absent': it may still exist, so this counts as a failure." -ForegroundColor Gray
        return [pscustomobject]@{ Value = @(); NotFound = $false; Failed = $true }
    }
}

# Removes every diagnostic setting on each of $ResourceId, whatever its name, so a recreated
# resource with the same id does not inherit one (#373). Returns $false when a listing or a
# removal failed (both are counted): the caller keeps the resource, since deleting it would leave
# the setting behind for good. A listing that reports the resource not found has nothing to remove.
function Remove-LabDiagnosticSetting {
    [CmdletBinding(SupportsShouldProcess)]
    [OutputType([bool])]
    param(
        [Parameter(Mandatory = $true)]
        [string[]]$ResourceId
    )

    $clean = $true
    foreach ($id in $ResourceId) {
        $shortId = ($id -split '/providers/')[-1]
        $lookup = Invoke-LabLookup -Target "the diagnostic settings of $shortId" -Lookup {
            Get-AzDiagnosticSetting -ResourceId $id -ErrorAction Stop
        }
        if ($lookup.Failed) { $clean = $false; continue }
        foreach ($setting in @($lookup.Value | Where-Object { $_ })) {
            if (-not $PSCmdlet.ShouldProcess("$shortId/$($setting.Name)", 'Remove diagnostic setting')) { continue }
            try {
                Remove-AzDiagnosticSetting -ResourceId $id -Name $setting.Name -ErrorAction Stop | Out-Null
                Write-Host "  ✓ Removed diagnostic setting '$($setting.Name)' on $shortId" -ForegroundColor Green
            } catch {
                $script:cleanupFailures++
                $clean = $false
                Write-Host "  [ERROR] Could not remove diagnostic setting '$($setting.Name)' on $($shortId): $_" -ForegroundColor Red
            }
        }
    }
    return $clean
}

# One ARM request for the restore point calls below: a status outside 2xx throws with the body,
# so a refusal is never read as an empty answer. Returns the parsed body, or nothing when empty.
function Invoke-LabRestorePointRequest {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)]
        [ValidateSet('GET', 'POST')]
        [string]$Method,

        [Parameter(Mandatory = $true)]
        [string]$Path
    )

    $response = Invoke-AzRestMethod -Method $Method -Path $Path -ErrorAction Stop
    $status = [int]$response.StatusCode
    if ($status -lt 200 -or $status -gt 299) {
        throw "ARM $Method $(($Path -split '\?')[0]) returned HTTP ${status}: $($response.Content)"
    }
    if ($response.Content) { $response.Content | ConvertFrom-Json -Depth 20 }
}

# Ends the shared access signature on every disk restore point under one restore point collection,
# or under every collection in the group. While one is outstanding ARM refuses to delete the
# collection or its group: 'Call EndGetAccess before deleting the VM restore point' (#366). Backup's
# scheduled run can leave one behind. Returns how many it ended. A failure here is a note, not a
# count: the delete that follows says whether it mattered.
function Revoke-LabDiskRestorePointAccess {
    [CmdletBinding()]
    [OutputType([int])]
    param(
        [Parameter(Mandatory = $true)]
        [string]$ResourceGroupName,

        [Parameter()]
        [string]$CollectionName
    )

    $ended = 0
    try {
        $base = "/subscriptions/$subscriptionId/resourceGroups/$ResourceGroupName/providers/Microsoft.Compute/restorePointCollections"
        $collections = @($CollectionName)
        if (-not $CollectionName) {
            $listing = Invoke-LabRestorePointRequest -Method GET -Path "${base}?api-version=$restorePointApiVersion"
            $collections = @($listing.value | Where-Object { $_ } | ForEach-Object { $_.name })
        }
        foreach ($collection in $collections) {
            # The restore points of a collection come with $expand; there is no list call for them.
            $detail = Invoke-LabRestorePointRequest -Method GET -Path "$base/${collection}?`$expand=restorePoints&api-version=$restorePointApiVersion"
            foreach ($restorePoint in @($detail.properties.restorePoints | Where-Object { $_ })) {
                $diskBase = "$base/$collection/restorePoints/$($restorePoint.name)/diskRestorePoints"
                $diskPath = "${diskBase}?api-version=$diskRestorePointApiVersion"
                while ($diskPath) {
                    $page = Invoke-LabRestorePointRequest -Method GET -Path $diskPath
                    foreach ($disk in @($page.value | Where-Object { $_ })) {
                        Invoke-LabRestorePointRequest -Method POST -Path "$diskBase/$($disk.name)/endGetAccess?api-version=$diskRestorePointApiVersion" | Out-Null
                        $ended++
                    }
                    $diskPath = if ($page.nextLink) { ([uri][string]$page.nextLink).PathAndQuery } else { $null }
                }
            }
        }
    } catch {
        Write-Host "  [INFO] Could not end the shared access on the disk restore points in ${ResourceGroupName}: $_" -ForegroundColor Gray
    }
    return $ended
}

# Runs $Delete after ending the shared access on the disk restore points under the group (or the
# one collection). A delete that still reports an outstanding SAS is retried a few times, because
# the revoke is asynchronous. Returns $null on success, or the last error.
function Invoke-LabRestorePointDelete {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)]
        [string]$ResourceGroupName,

        [Parameter()]
        [string]$CollectionName,

        [Parameter(Mandatory = $true)]
        [scriptblock]$Delete,

        [Parameter()]
        [int]$Attempts = 4
    )

    for ($attempt = 1; $attempt -le $Attempts; $attempt++) {
        $ended = Revoke-LabDiskRestorePointAccess -ResourceGroupName $ResourceGroupName -CollectionName $CollectionName
        if ($ended -gt 0) {
            Write-Host "  ✓ Ended the shared access on $ended disk restore point(s) in $ResourceGroupName" -ForegroundColor Green
        }
        try {
            & $Delete
            return $null
        } catch {
            if ($attempt -lt $Attempts -and "$_" -match 'EndGetAccess|DiskRestorePointUsedByCustomer|active shared access signature') {
                Write-Host "  A disk restore point still holds a shared access signature; trying again in 30 seconds ($attempt of $Attempts)..." -ForegroundColor Gray
                Start-Sleep -Seconds 30
                continue
            }
            return $_
        }
    }
}

Write-Host "`n========================================" -ForegroundColor Cyan
Write-Host "  Lab 5.2 - Resource Cleanup" -ForegroundColor Cyan
Write-Host "========================================`n" -ForegroundColor Cyan

$context = Get-AzContext
if (-not $context) {
    Write-Host "  [ERROR] Not logged into Azure. Run 'Connect-AzAccount' first." -ForegroundColor Red
    Exit-Lab -FailureCount 1
}
$subscriptionId = $context.Subscription.Id

# Azure Backup "secure by default" keeps soft delete AlwaysON on every new Recovery Services
# Vault, so step 5 deletes a vault that still holds soft-deleted items. That works in a single
# pass - but only on Azure CLI 2.75.0+ / Az PowerShell 7.5.0+ (Az.RecoveryServices 7.5.0);
# older tooling insists on a fully empty vault and reintroduces the 14-day wait. Diagnose a
# stale module here, before the delete is attempted, and still run the teardown: refusing to
# clean up over a warning would strand billable resources.
$rsvModuleVersion = (Get-Module -ListAvailable -Name Az.RecoveryServices |
                     Sort-Object Version -Descending |
                     Select-Object -First 1).Version
if ($rsvModuleVersion -and $rsvModuleVersion -ge $rsvMinModuleVersion) {
    Write-Host "  ✓ Az.RecoveryServices version: $rsvModuleVersion" -ForegroundColor Green
} else {
    Write-Host "  [WARNING] Az.RecoveryServices $rsvModuleVersion is older than $rsvMinModuleVersion." -ForegroundColor Yellow
    Write-Host "    Deleting a vault that holds soft-deleted items needs Azure CLI 2.75.0+ or" -ForegroundColor Gray
    Write-Host "    Az PowerShell 7.5.0+. Older versions require a fully empty vault and" -ForegroundColor Gray
    Write-Host "    reintroduce the 14-day soft-delete wait. Run: Update-Module Az.RecoveryServices" -ForegroundColor Gray
}

# ── Inventory existing resources ──────────────────────────────────────────
Write-Host "`nChecking resources to delete..." -ForegroundColor Yellow

$resourcesToDelete = [System.Collections.Generic.List[hashtable]]::new()

# Every lookup below goes through Invoke-LabLookup: one that fails is an [ERROR] counted in
# $script:cleanupFailures, never "absent" (issue #238).
$bvLookup = Invoke-LabLookup -Target "Backup Vault $bvName" -Lookup {
    Get-AzDataProtectionBackupVault -ResourceGroupName $platformRg -VaultName $bvName -ErrorAction Stop
}
$bvExists = $bvLookup.Value | Select-Object -First 1
if ($bvExists) {
    $instanceLookup = Invoke-LabLookup -Target "the blob backup instances in $bvName" -Lookup {
        Get-AzDataProtectionBackupInstance -ResourceGroupName $platformRg -VaultName $bvName -ErrorAction Stop
    }
    if ($instanceLookup.Failed) { $script:backupVaultMustStay = $true; $script:blobInstanceKept = $true }
    foreach ($inst in $instanceLookup.Value) {
        $resourcesToDelete.Add(@{ Type = 'BlobInstance'; Name = $inst.Name })
        Write-Host "  - Blob Backup Instance: $($inst.Name)" -ForegroundColor Gray
    }

    # Plan removal of the RBAC roles granted to the BV identity on the storage account.
    # Resolve the principalId now, while the vault (and its identity) still exists.
    $bvPrincipalId = $bvExists.IdentityPrincipalId
    $storageLookup = Invoke-LabLookup -Target "storage account $storageAccount" -Lookup {
        Get-AzStorageAccount -ResourceGroupName $prodRg -Name $storageAccount -ErrorAction Stop
    }
    # Without the storage account the role assignments cannot be planned, so the vault stays.
    if ($storageLookup.Failed) { $script:backupVaultMustStay = $true }
    $storage = $storageLookup.Value | Select-Object -First 1
    if ($bvPrincipalId -and $storage) {
        foreach ($role in $backupRoles) {
            $resourcesToDelete.Add(@{
                Type        = 'RoleAssignment'
                Name        = $role.Name
                RoleId      = $role.RoleId
                PrincipalId = $bvPrincipalId
                Scope       = $storage.Id
            })
            Write-Host "  - RBAC role assignment: $($role.Name) on $storageAccount" -ForegroundColor Gray
        }
    }

    $resourcesToDelete.Add(@{ Type = 'BackupVault'; Name = $bvName })
    Write-Host "  - Backup Vault: $bvName" -ForegroundColor Gray
}

# Point-in-time restore is planned from the account's state, also when the Backup Vault is gone, so a
# rerun and -WhatIf see it (#364). Not when the vault lookup failed: it may still hold a backup instance.
if (-not $bvLookup.Failed) {
    $pitrLookup = Invoke-LabLookup -Target "the blob service of $storageAccount" -Lookup {
        Get-AzStorageBlobServiceProperty -ResourceGroupName $prodRg -StorageAccountName $storageAccount -ErrorAction Stop
    }
    if (($pitrLookup.Value | Select-Object -First 1).RestorePolicy.Enabled) {
        $resourcesToDelete.Add(@{ Type = 'RestorePolicy'; Name = $storageAccount })
        Write-Host "  - Point-in-time restore on $storageAccount (turned off, the account stays)" -ForegroundColor Gray
    }
}

$rsvLookup = Invoke-LabLookup -Target "Recovery Services Vault $rsvName" -Lookup {
    Get-AzRecoveryServicesVault -ResourceGroupName $platformRg -Name $rsvName -ErrorAction Stop
}
# A vault that could not be looked up may still protect a VM, so step 6 keeps the snapshot group.
if ($rsvLookup.Failed) { $script:protectionStillOn = $true }
$rsvExists = $rsvLookup.Value | Select-Object -First 1
if ($rsvExists) {
    $itemLookup = Invoke-LabLookup -Target "the VM backup items in $rsvName" -Lookup {
        Get-AzRecoveryServicesBackupItem -VaultId $rsvExists.ID -BackupManagementType AzureVM -WorkloadType AzureVM -ErrorAction Stop
    }
    # The same holds for backup items that could not be listed: a VM may still be protected.
    if ($itemLookup.Failed) { $script:protectionStillOn = $true }
    foreach ($item in $itemLookup.Value) {
        # FriendlyName comes back empty for some protected VMs, which left the progress
        # lines and the ShouldProcess target blank during the live v0.8.0 verification.
        # The container name carries the VM name as its last ';'-separated segment.
        $displayName = if ($item.FriendlyName) {
            $item.FriendlyName
        } elseif ($item.ContainerName) {
            ($item.ContainerName -split ';')[-1]
        } else {
            $item.Name
        }
        $resourcesToDelete.Add(@{
            Type          = 'VmBackupItem'
            Name          = $item.Name
            ContainerName = $item.ContainerName
            FriendlyName  = $displayName
            Item          = $item
        })
        Write-Host "  - VM Backup Item: $displayName" -ForegroundColor Gray
    }
    $resourcesToDelete.Add(@{ Type = 'RSV'; Name = $rsvName })
    Write-Host "  - Recovery Services Vault: $rsvName" -ForegroundColor Gray
}

# The alert processing rule of Step 5.2.9 (#366).
$aprLookup = Invoke-LabLookup -Target "alert processing rule $aprName" -Lookup {
    Get-AzResource -ResourceGroupName $platformRg -ResourceType 'Microsoft.AlertsManagement/actionRules' -Name $aprName -ApiVersion '2021-08-08' -ErrorAction Stop
}
foreach ($apr in $aprLookup.Value) {
    $resourcesToDelete.Add(@{ Type = 'AlertProcessingRule'; Name = $apr.Name; ResourceId = $apr.ResourceId })
    Write-Host "  - Alert processing rule: $($apr.Name)" -ForegroundColor Gray
}

# One listing serves both scans below. If it fails, neither group kind is planned: the run
# exits 1 and a rerun picks them up.
$rgLookup = Invoke-LabLookup -Target 'the resource groups in the subscription' -Lookup {
    Get-AzResourceGroup -ErrorAction Stop
}

# Azure Site Recovery (#366): replication items to disable, then the target group.
$asrGroup = $rgLookup.Value | Where-Object { $_.ResourceGroupName -eq $asrRgName } | Select-Object -First 1
if ($asrGroup) {
    $asrVaultLookup = Invoke-LabLookup -Target "Site Recovery vault $asrVaultName" -Lookup {
        Get-AzRecoveryServicesVault -ResourceGroupName $asrRgName -ErrorAction Stop
    }
    if ($asrVaultLookup.Failed) { $script:asrGroupMustStay = $true }
    foreach ($asrVault in $asrVaultLookup.Value) {
        $asrItemLookup = Invoke-LabLookup -Target "the replication items in $($asrVault.Name)" -Lookup {
            # A Bicep-made vault nothing replicated into has no extended information: it holds no items,
            # and the context cmdlet throws a NullReferenceException on it.
            $extInfo = Invoke-AzRestMethod -Method GET -Path "$($asrVault.ID)/extendedInformation/vaultExtendedInfo?api-version=2016-06-01"
            if ($extInfo.StatusCode -eq 404) { return }
            if ($extInfo.StatusCode -ne 200) { throw "Reading the vault's extended information returned $($extInfo.StatusCode): $($extInfo.Content)" }
            Set-AzRecoveryServicesAsrVaultContext -Vault $asrVault | Out-Null
            foreach ($fabric in @(Get-AzRecoveryServicesAsrFabric -ErrorAction Stop)) {
                foreach ($container in @(Get-AzRecoveryServicesAsrProtectionContainer -Fabric $fabric -ErrorAction Stop)) {
                    Get-AzRecoveryServicesAsrReplicationProtectedItem -ProtectionContainer $container -ErrorAction Stop
                }
            }
        }
        if ($asrItemLookup.Failed) { $script:asrGroupMustStay = $true }
        foreach ($asrItem in $asrItemLookup.Value) {
            $resourcesToDelete.Add(@{ Type = 'AsrReplicationItem'; Name = $asrItem.FriendlyName; Item = $asrItem; Vault = $asrVault })
            Write-Host "  - Site Recovery replication: $($asrItem.FriendlyName)" -ForegroundColor Gray
        }
    }
    $resourcesToDelete.Add(@{ Type = 'AsrResourceGroup'; Name = $asrRgName })
    Write-Host "  - Site Recovery target resource group: $asrRgName" -ForegroundColor Gray
}

# The instant-restore snapshot group the VM backup policy names (#184). Unlike AzureBackupRG_*,
# nothing outside this lab writes to it, so it goes as a whole - restore point collection included.
$snapshotRgs = $rgLookup.Value | Where-Object { $_.ResourceGroupName -like $snapshotRgPattern }
foreach ($snapshotRg in $snapshotRgs) {
    $resourcesToDelete.Add(@{ Type = 'SnapshotResourceGroup'; Name = $snapshotRg.ResourceGroupName })
    Write-Host "  - Snapshot resource group: $($snapshotRg.ResourceGroupName)" -ForegroundColor Gray
}

# Azure Backup provisions AzureBackupRG_<location>_<n> next to the protected VM and parks a
# Microsoft.Compute/restorePointCollections container in it for instant-restore snapshots.
# Disabling protection releases the snapshots, but the (now empty) container and its resource
# group outlive the vault and had to be deleted by hand after the v0.8.0 cycle (#105).
# Every region, because this session may not have the SKYCRAFT_LOCATION the lab was built with (#387).
$backupRgCandidates = $rgLookup.Value | Where-Object { $_.ResourceGroupName -like "AzureBackupRG_*" }
foreach ($backupRg in $backupRgCandidates) {
    $rgName           = $backupRg.ResourceGroupName
    $rgResourceLookup = Invoke-LabLookup -Target "the resources in $rgName" -Lookup {
        Get-AzResource -ResourceGroupName $rgName -ErrorAction Stop
    }
    # A group whose contents could not be listed is left alone (the [ERROR] is counted): an empty
    # listing here would read as "empty group" and plan its delete. One that is gone is skipped.
    if ($rgResourceLookup.Failed -or $rgResourceLookup.NotFound) { continue }
    $rgResources = $rgResourceLookup.Value

    # Only the collections of Lab 3.2's VMs, by their exact names: the group is shared, and an unrelated protected VM's
    # collection must survive this teardown.
    $rpcs = @($rgResources | Where-Object {
        $_.ResourceType -eq 'Microsoft.Compute/restorePointCollections' -and
        $_.Name -match '^AzureBackup_(dev|prod)-skycraft-swc-(auth|world)-vm_'
    })
    foreach ($rpc in $rpcs) {
        $resourcesToDelete.Add(@{
            Type              = 'RestorePointCollection'
            Name              = $rpc.Name
            ResourceGroupName = $rgName
            ResourceId        = $rpc.ResourceId
        })
        Write-Host "  - Restore point collection: $($rpc.Name) (in $rgName)" -ForegroundColor Gray
    }

    # The group itself is only deleted if it is left empty once those collections are gone. An empty
    # one of another region says nothing about this lab, so it stays.
    if ($rpcs.Count -gt 0 -or ($rgResources.Count -eq 0 -and $rgName -like "AzureBackupRG_${location}_*")) {
        $resourcesToDelete.Add(@{ Type = 'BackupResourceGroup'; Name = $rgName })
        Write-Host "  - Azure Backup resource group: $rgName (deleted only if left empty)" -ForegroundColor Gray
    }
}

if ($resourcesToDelete.Count -eq 0) {
    # "Nothing found" is only true when every lookup succeeded; otherwise the summary exits 1.
    if ($script:cleanupFailures -eq 0) {
        Write-Host "`nNo Lab 5.2 resources found to delete." -ForegroundColor Green
        exit 0
    }
    Write-Host "`nNo Lab 5.2 resources found, but $($script:cleanupFailures) lookup(s) failed - see the [ERROR] lines above." -ForegroundColor Red
} else {
    # ── Confirm deletion (per-operation via ShouldProcess; pass -Force or -Confirm:$false to skip) ──
    Write-Host "`n[WARNING] This will permanently delete the above resources." -ForegroundColor Yellow
    Write-Host "  VMs, VNets, and Storage Accounts will NOT be deleted." -ForegroundColor Gray

    Write-Host "`nDeleting resources..." -ForegroundColor Yellow
}

# Steps 1-5 delete in the groups Lab 1.3 locks with CanNotDelete (ScopeLocked): the vaults and
# their items in the platform group, the role assignments on the prod storage account.
# Invoke-LabWithoutLock lifts the locks for them and puts them back (#372). Steps 6 and 7 delete
# in groups Lab 1.3 does not lock.
$lockGroups = @(foreach ($r in $resourcesToDelete) {
    switch ($r.Type) {
        'RoleAssignment' { $prodRg }
        { $_ -in @('BlobInstance', 'BackupVault', 'VmBackupItem', 'RSV') } { $platformRg }
    }
})
$lockFailures = Invoke-LabWithoutLock -ResourceGroupName $lockGroups -WhatIf:$WhatIfPreference -Action {
    # 1. Delete Blob Backup Instances
    foreach ($r in $resourcesToDelete | Where-Object { $_.Type -eq 'BlobInstance' }) {
        if (-not $PSCmdlet.ShouldProcess($r.Name, 'Delete blob backup instance')) {
            if (-not $WhatIfPreference) { $script:blobInstanceKept = $true }
            continue
        }
        Write-Host "  Deleting Blob Backup Instance: $($r.Name)..." -ForegroundColor Gray
        try {
            Remove-AzDataProtectionBackupInstance `
                -ResourceGroupName $platformRg `
                -VaultName $bvName `
                -Name $r.Name | Out-Null
            Write-Host "  ✓ Deleted" -ForegroundColor Green
        } catch {
            $script:cleanupFailures++
            $script:blobInstanceKept = $true
            Write-Host "  [ERROR] Could not delete blob backup instance '$($r.Name)': $_" -ForegroundColor Red
        }
    }

    # Blob backup turned point-in-time restore on; left on, it keeps Lab 4.x's Bicep from lowering the soft delete days (#364).
    foreach ($r in $resourcesToDelete | Where-Object { $_.Type -eq 'RestorePolicy' }) {
        if ($script:blobInstanceKept) {
            Write-Host "  [INFO] Point-in-time restore left on $storageAccount - a blob backup instance may still use it." -ForegroundColor Gray
            continue
        }
        if (-not $PSCmdlet.ShouldProcess($storageAccount, 'Turn off point-in-time restore')) { continue }
        try {
            Disable-AzStorageBlobRestorePolicy -ResourceGroupName $prodRg -StorageAccountName $storageAccount -ErrorAction Stop | Out-Null
            Write-Host "  ✓ Turned off point-in-time restore on $storageAccount; versioning and the change feed stay on until Lab 4.2's cleanup" -ForegroundColor Green
        } catch {
            $script:cleanupFailures++
            Write-Host "  [ERROR] Could not turn off point-in-time restore on ${storageAccount}: $_" -ForegroundColor Red
        }
    }

    # 2. Remove RBAC role assignments granted to the BV identity (before deleting the vault,
    #    so the managed identity is still resolvable and no orphaned assignments remain).
    foreach ($r in $resourcesToDelete | Where-Object { $_.Type -eq 'RoleAssignment' }) {
        if (-not $PSCmdlet.ShouldProcess("$($r.Name) -> $storageAccount", 'Remove role assignment')) { continue }
        Write-Host "  Removing role assignment '$($r.Name)' on $storageAccount..." -ForegroundColor Gray
        # Through the ARM role assignments API (tools/LabCommon.psm1), not Get-AzRoleAssignment /
        # Remove-AzRoleAssignment, which resolve the principal through Microsoft Graph and fail where
        # the Az sign-in cannot get a Graph token (issue #397). The listing also returns assignments
        # inherited from above; only the one made on the storage account itself is the lab's.
        $assignmentLookup = Invoke-LabLookup -Target "role assignment '$($r.Name)' on $storageAccount" -Lookup {
            Get-LabArmRoleAssignment -Scope $r.Scope -PrincipalId $r.PrincipalId |
                Where-Object { $_.RoleDefinitionId -eq $r.RoleId -and $_.Scope -eq $r.Scope }
        }
        if ($assignmentLookup.Failed) {
            $script:backupVaultMustStay = $true
            continue
        }
        try {
            if ($assignmentLookup.Value.Count -gt 0) {
                foreach ($assignment in $assignmentLookup.Value) {
                    Remove-LabArmRoleAssignment -Id $assignment.RoleAssignmentId
                }
                Write-Host "  ✓ Removed role assignment: $($r.Name)" -ForegroundColor Green
            } else {
                Write-Host "  ✓ Role assignment already absent: $($r.Name)" -ForegroundColor Green
            }
        } catch {
            $script:cleanupFailures++
            $script:backupVaultMustStay = $true
            Write-Host "  [ERROR] Could not remove role assignment '$($r.Name)': $_" -ForegroundColor Red
        }
    }

    # 3. Delete Backup Vault. While its blob backup instances or its role assignments could not be
    #    checked or removed, the vault stays: its identity is what a rerun needs to find and remove
    #    the assignments, and the [ERROR] above already makes this run exit 1.
    foreach ($r in $resourcesToDelete | Where-Object { $_.Type -eq 'BackupVault' }) {
        if ($script:backupVaultMustStay) {
            Write-Host "  [INFO] $($r.Name) left in place - its backup instances or role assignments could not be checked or removed (see the [ERROR] above)." -ForegroundColor Gray
            continue
        }
        if (-not $PSCmdlet.ShouldProcess($r.Name, 'Delete backup vault')) { continue }
        if (-not (Remove-LabDiagnosticSetting -ResourceId "$($bvExists.Id)")) {
            Write-Host "  [INFO] $($r.Name) left in place - its diagnostic settings could not be checked or removed (see the [ERROR] above)." -ForegroundColor Gray
            continue
        }
        Write-Host "  Deleting Backup Vault: $($r.Name)..." -ForegroundColor Gray
        try {
            Remove-AzDataProtectionBackupVault `
                -ResourceGroupName $platformRg `
                -VaultName $r.Name | Out-Null
            Write-Host "  ✓ Deleted" -ForegroundColor Green
        } catch {
            $script:cleanupFailures++
            Write-Host "  [ERROR] Could not delete Backup Vault '$($r.Name)': $_" -ForegroundColor Red
        }
    }

    # 4. Disable VM backup protection and delete backup data
    foreach ($r in $resourcesToDelete | Where-Object { $_.Type -eq 'VmBackupItem' }) {
        if (-not $PSCmdlet.ShouldProcess($r.FriendlyName, 'Disable VM backup protection and delete backup data')) { continue }
        Write-Host "  Disabling VM backup protection: $($r.FriendlyName)..." -ForegroundColor Gray
        try {
            Disable-AzRecoveryServicesBackupProtection `
                -Item $r.Item `
                -VaultId $rsvExists.ID `
                -RemoveRecoveryPoints `
                -Force | Out-Null
            Write-Host "  ✓ Protection disabled and backup data deleted" -ForegroundColor Green
        } catch {
            $script:cleanupFailures++
            $script:protectionStillOn = $true
            Write-Host "  [ERROR] Could not disable backup protection for '$($r.FriendlyName)': $_" -ForegroundColor Red
            Write-Host "    Manual cleanup may be required via Azure Portal." -ForegroundColor Gray
        }
    }

    # 5. Delete Recovery Services Vault
    foreach ($r in $resourcesToDelete | Where-Object { $_.Type -eq 'RSV' }) {
        if (-not $PSCmdlet.ShouldProcess($r.Name, 'Delete Recovery Services Vault')) { continue }
        if (-not (Remove-LabDiagnosticSetting -ResourceId "$($rsvExists.ID)")) {
            Write-Host "  [INFO] $($r.Name) left in place - its diagnostic settings could not be checked or removed (see the [ERROR] above)." -ForegroundColor Gray
            continue
        }
        Write-Host "  Deleting Recovery Services Vault: $($r.Name)..." -ForegroundColor Gray
        try {
            Remove-AzRecoveryServicesVault -Vault $rsvExists | Out-Null
            Write-Host "  ✓ Deleted" -ForegroundColor Green
        } catch {
            $script:cleanupFailures++
            Write-Host "  [ERROR] Could not delete RSV '$($r.Name)': $_" -ForegroundColor Red
            Write-Host "    Most likely cause is stale tooling: deleting a vault that still holds" -ForegroundColor Gray
            Write-Host "    soft-deleted items needs Azure CLI 2.75.0+ or Az PowerShell 7.5.0+" -ForegroundColor Gray
            Write-Host "    (Az.RecoveryServices $rsvMinModuleVersion+). Older versions require a fully" -ForegroundColor Gray
            Write-Host "    empty vault and reintroduce the 14-day soft-delete wait." -ForegroundColor Gray
            Write-Host "    Otherwise the vault still has dependencies this script does not touch:" -ForegroundColor Gray
            Write-Host "    ASR replicated items, registered storage accounts, or private endpoints." -ForegroundColor Gray
        }
    }
}
$script:cleanupFailures += $lockFailures

# 6. Delete the snapshot resource group. After the protection is gone, nothing but the released
#    restore point collection is left in it. While a VM is still protected - or may be, because
#    the vault or its backup items could not be looked up - the group stays: the next backup
#    would recreate it untagged, and Lab 1.3's policy would deny that group again.
foreach ($r in $resourcesToDelete | Where-Object { $_.Type -eq 'SnapshotResourceGroup' }) {
    if ($script:protectionStillOn) {
        Write-Host "  [INFO] $($r.Name) left in place - a VM may still be protected (see the [ERROR] above)." -ForegroundColor Gray
        continue
    }
    if (-not $PSCmdlet.ShouldProcess($r.Name, 'Delete instant-restore snapshot resource group')) { continue }
    Write-Host "  Deleting snapshot resource group: $($r.Name)..." -ForegroundColor Gray
    $groupName = $r.Name
    $failure = Invoke-LabRestorePointDelete -ResourceGroupName $groupName -Delete {
        Remove-AzResourceGroup -Name $groupName -Force -ErrorAction Stop | Out-Null
    }
    if ($failure) {
        $script:cleanupFailures++
        Write-Host "  [ERROR] Could not delete snapshot resource group '$groupName': $failure" -ForegroundColor Red
        if ("$failure" -match 'EndGetAccess|DiskRestorePointUsedByCustomer|active shared access signature') {
            Write-Host "    A disk restore point still holds a shared access signature that could not be ended. Wait for any running backup job to finish, then run this script again." -ForegroundColor Gray
        } elseif ("$failure" -match 'ScopeLocked') {
            Write-Host "    A CanNotDelete lock on the group blocks the delete; the lab never sets one on it." -ForegroundColor Gray
        }
    } else {
        Write-Host "  ✓ Deleted" -ForegroundColor Green
    }
}

# 7. Delete the orphaned Azure Backup restore point collections and, once they are gone, the
#    AzureBackupRG_<location>_* groups that held them. The step 6 rule applies: while a VM may
#    still be protected, its collection is live, so it stays - and so does the group, whose
#    re-check below then finds it.
foreach ($r in $resourcesToDelete | Where-Object { $_.Type -eq 'RestorePointCollection' }) {
    if ($script:protectionStillOn) {
        Write-Host "  [INFO] $($r.Name) left in place - a VM may still be protected (see the [ERROR] above)." -ForegroundColor Gray
        continue
    }
    if (-not $PSCmdlet.ShouldProcess($r.Name, 'Delete orphaned restore point collection')) { continue }
    Write-Host "  Deleting restore point collection: $($r.Name)..." -ForegroundColor Gray
    $collectionId = $r.ResourceId
    $failure = Invoke-LabRestorePointDelete -ResourceGroupName $r.ResourceGroupName -CollectionName $r.Name -Delete {
        Remove-AzResource -ResourceId $collectionId -ApiVersion $restorePointApiVersion -Force -ErrorAction Stop | Out-Null
    }
    if ($failure) {
        $script:cleanupFailures++
        Write-Host "  [ERROR] Could not delete restore point collection '$($r.Name)': $failure" -ForegroundColor Red
    } else {
        Write-Host "  ✓ Deleted" -ForegroundColor Green
    }
}

foreach ($r in $resourcesToDelete | Where-Object { $_.Type -eq 'BackupResourceGroup' }) {
    # Re-check emptiness: the group is shared infrastructure and Azure recreates it on demand,
    # so it is only removed when nothing is left in it. A check that failed proves nothing - the
    # group would be deleted with whatever it still holds - so the group stays.
    $remainingLookup = Invoke-LabLookup -Target "the resources left in $($r.Name)" -Lookup {
        Get-AzResource -ResourceGroupName $r.Name -ErrorAction Stop
    }
    if ($remainingLookup.Failed) {
        Write-Host "  [INFO] $($r.Name) left in place - it could not be checked for other resources." -ForegroundColor Gray
        continue
    }
    if ($remainingLookup.NotFound) {
        Write-Host "  ✓ Azure Backup resource group already absent: $($r.Name)" -ForegroundColor Green
        continue
    }
    $remaining = $remainingLookup.Value
    if ($remaining.Count -gt 0) {
        Write-Host "  [INFO] $($r.Name) still holds $($remaining.Count) resource(s) - left in place." -ForegroundColor Gray
        continue
    }
    if (-not $PSCmdlet.ShouldProcess($r.Name, 'Delete empty Azure Backup resource group')) { continue }
    Write-Host "  Deleting empty Azure Backup resource group: $($r.Name)..." -ForegroundColor Gray
    try {
        Remove-AzResourceGroup -Name $r.Name -Force -ErrorAction Stop | Out-Null
        Write-Host "  ✓ Deleted" -ForegroundColor Green
    } catch {
        $script:cleanupFailures++
        Write-Host "  [ERROR] Could not delete resource group '$($r.Name)': $_" -ForegroundColor Red
    }
}

# 8. Delete the alert processing rule. It sits in the platform group, so the delete runs inside
#    Invoke-LabWithoutLock, which lifts Lab 1.3's CanNotDelete lock and restores it (#372). The block
#    counts its failures in $script: so they survive the call.
$deleteAlertProcessingRules = {
    foreach ($r in $resourcesToDelete | Where-Object { $_.Type -eq 'AlertProcessingRule' }) {
        if (-not $PSCmdlet.ShouldProcess($r.Name, 'Delete alert processing rule')) { continue }
        Write-Host "  Deleting alert processing rule: $($r.Name)..." -ForegroundColor Gray
        try {
            Remove-AzResource -ResourceId $r.ResourceId -ApiVersion '2021-08-08' -Force -ErrorAction Stop | Out-Null
            Write-Host "  ✓ Deleted" -ForegroundColor Green
        } catch {
            $script:cleanupFailures++
            Write-Host "  [ERROR] Could not delete alert processing rule '$($r.Name)': $_" -ForegroundColor Red
            if ("$_" -match 'ScopeLocked') {
                Write-Host "    A CanNotDelete lock on $platformRg (Lab 1.3) still blocks the delete." -ForegroundColor Gray
            }
        }
    }
}
if (@($resourcesToDelete | Where-Object { $_.Type -eq 'AlertProcessingRule' }).Count -gt 0) {
    $aprLockFailures = Invoke-LabWithoutLock -ResourceGroupName $platformRg -WhatIf:$WhatIfPreference -Action $deleteAlertProcessingRules
    $script:cleanupFailures += $aprLockFailures
}

# 9. Disable the Site Recovery replication. A test failover left uncleaned blocks it, so it is
#    cleaned up first; a failure of either is counted and keeps the target group.
foreach ($r in $resourcesToDelete | Where-Object { $_.Type -eq 'AsrReplicationItem' }) {
    if (-not $PSCmdlet.ShouldProcess($r.Name, 'Disable Site Recovery replication')) { continue }
    Write-Host "  Disabling Site Recovery replication: $($r.Name)..." -ForegroundColor Gray
    try {
        Set-AzRecoveryServicesAsrVaultContext -Vault $r.Vault | Out-Null
        if ("$($r.Item.TestFailoverState)" -notin @('', 'None', 'NotStarted')) {
            Start-AzRecoveryServicesAsrTestFailoverCleanupJob -ReplicationProtectedItem $r.Item -Comment 'Lab 5.2 cleanup' -ErrorAction Stop | Out-Null
        }
        Remove-AzRecoveryServicesAsrReplicationProtectedItem -InputObject $r.Item -Force -WaitForCompletion -ErrorAction Stop | Out-Null
        Write-Host "  ✓ Replication disabled" -ForegroundColor Green
    } catch {
        $script:cleanupFailures++
        $script:asrGroupMustStay = $true
        Write-Host "  [ERROR] Could not disable the replication of '$($r.Name)': $_" -ForegroundColor Red
    }
}

# 10. Delete the Site Recovery target group (vault, cache storage account, target VNet, replica
#     disks, any test failover VM). It stays while a replication may still be on.
foreach ($r in $resourcesToDelete | Where-Object { $_.Type -eq 'AsrResourceGroup' }) {
    if ($script:asrGroupMustStay) {
        Write-Host "  [INFO] $($r.Name) left in place - a replication may still be on (see the [ERROR] above)." -ForegroundColor Gray
        continue
    }
    if (-not $PSCmdlet.ShouldProcess($r.Name, 'Delete Site Recovery target resource group')) { continue }
    Write-Host "  Deleting Site Recovery target resource group: $($r.Name)..." -ForegroundColor Gray
    try {
        Remove-AzResourceGroup -Name $r.Name -Force -ErrorAction Stop | Out-Null
        Write-Host "  ✓ Deleted" -ForegroundColor Green
    } catch {
        $script:cleanupFailures++
        Write-Host "  [ERROR] Could not delete Site Recovery target resource group '$($r.Name)': $_" -ForegroundColor Red
    }
}

Write-Host "`n========================================" -ForegroundColor Cyan
if ($script:cleanupFailures -gt 0) {
    Write-Host "  Cleanup finished with $($script:cleanupFailures) failure(s)" -ForegroundColor Red
    Write-Host "========================================" -ForegroundColor Cyan
    Write-Host "  See the [ERROR] lines above - this run exits 1, nothing was masked." -ForegroundColor Gray
    Write-Host "  VMs, VNets, and Storage Accounts were NOT deleted." -ForegroundColor Gray
    Write-Host "  Backup Management Service keeps Key Vault Administrator on $KeyVaultName." -ForegroundColor Gray
    Write-Host "========================================`n" -ForegroundColor Cyan
    Exit-Lab -FailureCount 1
}

Write-Host "  Cleanup Complete" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  VMs, VNets, and Storage Accounts were NOT deleted." -ForegroundColor Gray
Write-Host "  Backup Management Service keeps Key Vault Administrator on $KeyVaultName." -ForegroundColor Gray
Write-Host "========================================`n" -ForegroundColor Cyan

Exit-Lab -FailureCount 0
