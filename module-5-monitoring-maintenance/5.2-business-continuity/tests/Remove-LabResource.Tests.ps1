<#
.SYNOPSIS
    Pester 5 tests for the Lab 5.2 cleanup script's failure reporting and exit code.

.DESCRIPTION
    Regression cover for issue #105. The script used to swallow every delete failure into a
    [WARNING] and always exit 0, so an automated cycle could not tell a failed teardown from a
    clean one. These tests run the real Remove-LabResource.ps1 in a child pwsh process against a
    generated stub module, and assert the observable contract:

      1. A clean run exits 0; a run with a stuck resource exits 1 - asserted on the exit code,
         not on the printed message, because printing the guard and actually returning it to the
         caller are two different things (see issue #104).

         Scope limit: the child is launched with -Command, so these tests prove the failure
         counter reaches `exit`, not that `pwsh -File` carries the code out of the process.
         PowerShell 7 drops it there when the script declares #Requires -Modules for a module it
         has to auto-import, which is why the script ends through Exit-Lab
         (tools/LabCommon.psm1, issues #104 and #257) - that half of the contract is proven
         with real pwsh processes by tests/Exit-Code-Propagation.Tests.ps1.
      2. Failures do not stop the run: later steps still execute.
      3. The Recovery Services Vault failure hint names the tooling requirement first.
      4. The orphaned restore point collection and its emptied AzureBackupRG_* group are removed.
      5. A stale Az.RecoveryServices is diagnosed before the delete is attempted.
      6. The SkyCraft-owned snapshot resource group (issue #184) is deleted as a whole, and a
         failure to delete it is counted.
      7. A lookup that fails with an error is an [ERROR], counted like a failed deletion, so the
         run exits 1, and what depends on it stays in place (issue #238): the snapshot group and
         the restore point collections while a VM may still be protected, the Backup Vault while
         its role assignments could not be checked or removed. A lookup that finds
         nothing, or a getter that reports the resource as not found, means "absent". The stub
         reports a failed lookup with Write-Error, as the Az getters do, so a script that passes
         -ErrorAction SilentlyContinue swallows it - the defect #238 describes. Which errors
         mean "not found" is pinned by lifting Test-LabNotFoundError and Invoke-LabLookup out of
         the script with the parser and running them on one error per shape.
      8. The alert processing rule of Step 5.2.9 (issue #366) is deleted, and a failed lookup or
         delete of it is counted.
      9. The shared access signature (SAS) on the disk restore points of a restore point collection
         is ended before the snapshot group or an orphaned collection is deleted, a delete that
         still reports one is retried, and a delete that never succeeds says so instead of naming
         a lock (issue #366).
      10. The Site Recovery replication (Step 5.2.6, issue #366) is disabled before its target group
         is deleted; a test failover left uncleaned is cleaned up first; a replication that cannot
         be looked up or disabled keeps the group and exits 1.

    No Azure connection is needed, and none is used. The script runs through
    tests/Support/LabScriptStub.psm1 (issue #112), which imports the real Az modules first, the
    stub module last, and aborts the child with exit 99 unless every stubbed command resolves to
    the stub - the tests fail rather than touching real resources. The module's description
    records why PSModulePath and a plain 'Import-Module stub' are not enough.

.EXAMPLE
    Invoke-Pester -Path .\Remove-LabResource.Tests.ps1

.NOTES
    Project: SkyCraft
    Lab: 5.2 - Business Continuity & Disaster Recovery
#>

#Requires -Version 7.0
#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

BeforeAll {
    Import-Module (Join-Path $PSScriptRoot '..' '..' '..' 'tests' 'Support' 'LabScriptStub.psm1') -Force

    $script:ScriptPath     = (Resolve-Path (Join-Path $PSScriptRoot '..' 'scripts' 'Remove-LabResource.ps1')).Path
    $script:StubModuleName = 'SkyCraftAzStub'
    # Exactly the script's '#Requires -Modules' line: these are imported for real before the stub.
    $script:RequiredModules = @('Az.Accounts', 'Az.RecoveryServices', 'Az.DataProtection', 'Az.Resources', 'Az.Storage', 'Az.Monitor')

    # Exported explicitly: a manifest with FunctionsToExport = '*' leaves the export list to the
    # module analyser, which infers it with a lightweight scan and can stop partway through.
    $script:StubCommands = @(
        'Get-Module'
        'Get-AzContext'
        'Get-AzDataProtectionBackupVault'
        'Get-AzDataProtectionBackupInstance'
        'Remove-AzDataProtectionBackupInstance'
        'Remove-AzDataProtectionBackupVault'
        'Get-AzDiagnosticSetting'
        'Remove-AzDiagnosticSetting'
        'Get-AzStorageAccount'
        'Get-AzStorageBlobServiceProperty'
        'Disable-AzStorageBlobRestorePolicy'
        'Invoke-AzRestMethod'
        'Get-AzRecoveryServicesVault'
        'Get-AzRecoveryServicesBackupItem'
        'Disable-AzRecoveryServicesBackupProtection'
        'Remove-AzRecoveryServicesVault'
        'Get-AzResourceGroup'
        'Get-AzResource'
        'Remove-AzResource'
        'Remove-AzResourceGroup'
        'Start-Sleep'
        'Set-AzRecoveryServicesAsrVaultContext'
        'Get-AzRecoveryServicesAsrFabric'
        'Get-AzRecoveryServicesAsrProtectionContainer'
        'Get-AzRecoveryServicesAsrReplicationProtectedItem'
        'Remove-AzRecoveryServicesAsrReplicationProtectedItem'
        'Start-AzRecoveryServicesAsrTestFailoverCleanupJob'
    )

    # Every Az command the script calls, implemented as a stub that records its own invocation
    # and optionally throws. Behaviour is driven by environment variables so one generated
    # module serves every scenario.
    $script:StubBody = @'
$script:LogPath = $env:SKYCRAFT_STUB_LOG

function Write-StubCall {
    param([string]$Name)
    if ($script:LogPath) { Add-Content -LiteralPath $script:LogPath -Value $Name }
}

function Test-StubCalled {
    param([string]$Name)
    if (-not $script:LogPath -or -not (Test-Path -LiteralPath $script:LogPath)) { return $false }
    return @(Get-Content -LiteralPath $script:LogPath) -contains $Name
}

function Invoke-StubGate {
    param([string]$Name)
    Write-StubCall -Name $Name
    if (@($env:SKYCRAFT_STUB_FAIL -split ',') -contains $Name) { throw "stub failure: $Name" }
}

function Test-StubEmpty { return $env:SKYCRAFT_STUB_EMPTY -eq '1' }

# How the lookup named here fails, if at all: SKYCRAFT_STUB_LOOKUP is '<name>=<kind>,...'. The
# failure is reported with Write-Error, as the Az getters do, so the caller's -ErrorAction decides
# what happens to it - SilentlyContinue swallows it, the defect #238 describes. Returns $true when
# the lookup failed, so the stub returns nothing after it.
function Invoke-StubLookup {
    param([string]$Name)
    Write-StubCall -Name $Name
    $kind = foreach ($entry in @($env:SKYCRAFT_STUB_LOOKUP -split ',')) {
        $key, $value = $entry -split '=', 2
        if ($key -eq $Name) { $value }
    }
    switch ($kind) {
        'denied' {
            Write-Error -ErrorId 'AuthorizationFailed' -Message "The client 'stub' does not have authorization to perform action 'read' over scope '$Name' or the scope is invalid."
            return $true
        }
        'throttled' {
            Write-Error -ErrorId 'TooManyRequests' -Message "Number of 'read' requests exceeded the limit for $Name. Please try again after '17' seconds."
            return $true
        }
        'notfound' {
            Write-Error -ErrorId 'ResourceNotFound' -Message "The Resource 'Microsoft.Stub/stubs/$Name' under resource group 'platform-skycraft-swc-rg' was not found. For more details please go to https://aka.ms/ARMResourceNotFoundFix"
            return $true
        }
        'rgnotfound' {
            Write-Error -ErrorId 'ResourceGroupNotFound' -Message "Resource group 'platform-skycraft-swc-rg' could not be found."
            return $true
        }
    }
    return $false
}

# The script reads the installed Az.RecoveryServices version through Get-Module -ListAvailable.
# Shadow just that lookup so the version branch can be exercised deterministically; every other
# call is delegated to the real cmdlet.
function Get-Module {
    [CmdletBinding()]
    param(
        [Parameter(Position = 0)][string[]]$Name,
        [switch]$ListAvailable,
        [switch]$All
    )
    if ($ListAvailable -and $Name -contains 'Az.RecoveryServices') {
        return [pscustomobject]@{
            Name    = 'Az.RecoveryServices'
            Version = [version]$env:SKYCRAFT_STUB_RSVERSION
        }
    }
    Microsoft.PowerShell.Core\Get-Module @PSBoundParameters
}

function Get-AzContext {
    [CmdletBinding()]
    param()
    [pscustomobject]@{ Name = 'stub-context'; Subscription = [pscustomobject]@{ Id = '00000000-0000-0000-0000-000000000000' } }
}

function Get-AzDataProtectionBackupVault {
    [CmdletBinding()]
    param($ResourceGroupName, $VaultName)
    if (Invoke-StubLookup -Name 'Get-AzDataProtectionBackupVault') { return }
    if (Test-StubEmpty) { return }
    [pscustomobject]@{
        Name                = $VaultName
        Id                  = "/subscriptions/0/resourceGroups/$ResourceGroupName/providers/Microsoft.DataProtection/backupVaults/$VaultName"
        IdentityPrincipalId = '11111111-1111-1111-1111-111111111111'
    }
}

function Get-AzDataProtectionBackupInstance {
    [CmdletBinding()]
    param($ResourceGroupName, $VaultName)
    if (Invoke-StubLookup -Name 'Get-AzDataProtectionBackupInstance') { return }
    if (Test-StubEmpty) { return }
    [pscustomobject]@{ Name = 'prodskycraftswcsa-blob-instance' }
    if ($env:SKYCRAFT_STUB_SECOND_INSTANCE -eq '1') { [pscustomobject]@{ Name = 'stub-second-instance' } }
}

function Remove-AzDataProtectionBackupInstance {
    [CmdletBinding()]
    param($ResourceGroupName, $VaultName, $Name)
    Invoke-StubGate -Name 'Remove-AzDataProtectionBackupInstance'
    if ($Name -eq 'stub-second-instance') { throw 'stub: the second instance cannot be deleted' }
}

# Blob backup leaves point-in-time restore on (#364).
function Get-AzStorageBlobServiceProperty {
    [CmdletBinding()]
    param($ResourceGroupName, $StorageAccountName)
    Invoke-StubGate -Name 'Get-AzStorageBlobServiceProperty'
    if (Test-StubEmpty) { return }
    [pscustomobject]@{ RestorePolicy = [pscustomobject]@{ Enabled = $true; Days = 30 } }
}

function Disable-AzStorageBlobRestorePolicy {
    [CmdletBinding()]
    param($ResourceGroupName, $StorageAccountName)
    Invoke-StubGate -Name 'Disable-AzStorageBlobRestorePolicy'
}

function Remove-AzDataProtectionBackupVault {
    [CmdletBinding()]
    param($ResourceGroupName, $VaultName)
    Invoke-StubGate -Name 'Remove-AzDataProtectionBackupVault'
}

# Both vaults carry settings (#373): the lab's own, and on the Recovery Services Vault one a learner
# named in the Portal. Lookups fail per vault: 'Get-AzDiagnosticSetting:rsv' and ':bv'. A removal
# is logged as 'Remove-AzDiagnosticSetting:<setting name>'.
function Get-AzDiagnosticSetting {
    [CmdletBinding()]
    param($ResourceId)
    $vault = if ($ResourceId -match 'backupVaults') { 'bv' } else { 'rsv' }
    if (Invoke-StubLookup -Name "Get-AzDiagnosticSetting:$vault") { return }
    if (Test-StubEmpty) { return }
    if ($vault -eq 'bv') {
        [pscustomobject]@{ Name = 'bv-backup-reports-diag' }
    } else {
        [pscustomobject]@{ Name = 'rsv-backup-reports-diag' }
        [pscustomobject]@{ Name = 'learner-rsv-diag' }
    }
}

function Remove-AzDiagnosticSetting {
    [CmdletBinding()]
    param($ResourceId, $Name)
    Write-StubCall -Name 'Remove-AzDiagnosticSetting'
    Invoke-StubGate -Name "Remove-AzDiagnosticSetting:$Name"
}

function Get-AzStorageAccount {
    [CmdletBinding()]
    param($ResourceGroupName, $Name)
    if (Invoke-StubLookup -Name 'Get-AzStorageAccount') { return }
    if (Test-StubEmpty) { return }
    [pscustomobject]@{ Id = "/subscriptions/0/resourceGroups/$ResourceGroupName/providers/Microsoft.Storage/storageAccounts/$Name" }
}

# Served through the ARM role assignments API fake appended to this body (issue #397): the Backup
# Vault identity holds both of its roles on the storage account, named after the role, and two
# roles inherited from the resource group, which the cleanup must leave alone: a Reader, and a
# Storage Blob Data Owner - the same role as one the lab assigns, so only the scope tells them apart.
function Get-StubRoleAssignment {
    [CmdletBinding()]
    param([string]$Scope, [string]$PrincipalId)
    if (Invoke-StubLookup -Name 'Get-RoleAssignment') { return }
    $rg = $Scope -replace '/providers/Microsoft\.Storage/storageAccounts/[^/]+$', ''
    [pscustomobject]@{ Name = 'blob-data-owner'; PrincipalId = $PrincipalId; Scope = $Scope; RoleDefinitionId = 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b'; PrincipalType = 'ServicePrincipal' }
    [pscustomobject]@{ Name = 'backup-contributor'; PrincipalId = $PrincipalId; Scope = $Scope; RoleDefinitionId = 'e5e2a7ff-d759-4cd2-bb51-3152d37e2eb1'; PrincipalType = 'ServicePrincipal' }
    [pscustomobject]@{ Name = 'inherited-reader'; PrincipalId = $PrincipalId; Scope = $rg; RoleDefinitionId = 'acdd72a7-3385-48ef-bd42-f606fba81ae7'; PrincipalType = 'ServicePrincipal' }
    [pscustomobject]@{ Name = 'inherited-blob-data-owner'; PrincipalId = $PrincipalId; Scope = $rg; RoleDefinitionId = 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b'; PrincipalType = 'ServicePrincipal' }
}

function Remove-StubRoleAssignment {
    [CmdletBinding()]
    param([string]$Id, [string]$Scope, [string]$Name)
    Write-StubCall -Name "Remove-RoleAssignment:$Name"
    Invoke-StubGate -Name 'Remove-RoleAssignment'
}

function Get-AzRecoveryServicesVault {
    [CmdletBinding()]
    param($ResourceGroupName, $Name)
    if (Invoke-StubLookup -Name 'Get-AzRecoveryServicesVault') { return }
    if (Test-StubEmpty) { return }
    [pscustomobject]@{ Name = $Name; ID = "/subscriptions/0/resourceGroups/$ResourceGroupName/providers/Microsoft.RecoveryServices/vaults/$Name" }
}

function Get-AzRecoveryServicesBackupItem {
    [CmdletBinding()]
    param($VaultId, $BackupManagementType, $WorkloadType)
    if (Invoke-StubLookup -Name 'Get-AzRecoveryServicesBackupItem') { return }
    if (Test-StubEmpty) { return }
    [pscustomobject]@{
        Name          = 'VM;iaasvmcontainerv2;dev-skycraft-swc-rg;dev-skycraft-swc-auth-vm'
        ContainerName = 'iaasvmcontainerv2;dev-skycraft-swc-rg;dev-skycraft-swc-auth-vm'
        FriendlyName  = $(if ($env:SKYCRAFT_STUB_NOFRIENDLY -eq '1') { '' } else { 'dev-skycraft-swc-auth-vm' })
    }
}

function Disable-AzRecoveryServicesBackupProtection {
    [CmdletBinding()]
    param($Item, $VaultId, [switch]$RemoveRecoveryPoints, [switch]$Force)
    Invoke-StubGate -Name 'Disable-AzRecoveryServicesBackupProtection'
}

function Remove-AzRecoveryServicesVault {
    [CmdletBinding()]
    param($Vault)
    Invoke-StubGate -Name 'Remove-AzRecoveryServicesVault'
}

function Get-AzResourceGroup {
    [CmdletBinding()]
    param($Name)
    if (Invoke-StubLookup -Name 'Get-AzResourceGroup') { return }
    if (Test-StubEmpty) { return }
    [pscustomobject]@{ ResourceGroupName = 'AzureBackupRG_swedencentral_1'; Location = 'swedencentral' }
    if ($env:SKYCRAFT_STUB_FOREIGN -eq '1') { [pscustomobject]@{ ResourceGroupName = 'AzureBackupRG_polandcentral_1'; Location = 'polandcentral' } }
    [pscustomobject]@{ ResourceGroupName = 'platform-skycraft-swc-rg';      Location = 'swedencentral' }
    [pscustomobject]@{ ResourceGroupName = 'platform-skycraft-swc-rpc1-rg'; Location = 'swedencentral' }
    if ($env:SKYCRAFT_STUB_ASR -eq '1') { [pscustomobject]@{ ResourceGroupName = 'platform-skycraft-neu-asr-rg'; Location = 'northeurope' } }
}

# Site Recovery (#366): the target group holds a vault with one replication item, present only
# where SKYCRAFT_STUB_ASR is 1. SKYCRAFT_STUB_ASR_TFO is 1 for an item with a test failover left.
# The real cmdlet throws this on a vault without vaultExtendedInfo (SKYCRAFT_STUB_EXTINFO 'missing').
function Set-AzRecoveryServicesAsrVaultContext {
    [CmdletBinding()] param($Vault)
    if ($env:SKYCRAFT_STUB_EXTINFO -eq 'missing') { throw 'Object reference not set to an instance of an object.' }
    Write-StubCall -Name 'Set-AzRecoveryServicesAsrVaultContext'
}

function Get-AzRecoveryServicesAsrFabric {
    [CmdletBinding()]
    param()
    if (Invoke-StubLookup -Name 'Get-AzRecoveryServicesAsrFabric') { return }
    [pscustomobject]@{ Name = 'asr-a2a-swedencentral' }
}

function Get-AzRecoveryServicesAsrProtectionContainer {
    [CmdletBinding()]
    param($Fabric)
    [pscustomobject]@{ Name = 'asr-a2a-swc-container' }
}

function Get-AzRecoveryServicesAsrReplicationProtectedItem {
    [CmdletBinding()]
    param($ProtectionContainer)
    [pscustomobject]@{ FriendlyName = 'dev-skycraft-swc-world-vm'; TestFailoverState = $(if ($env:SKYCRAFT_STUB_ASR_TFO -eq '1') { 'Completed' } else { 'None' }) }
}

function Remove-AzRecoveryServicesAsrReplicationProtectedItem {
    [CmdletBinding()]
    param($InputObject, [switch]$Force, [switch]$WaitForCompletion)
    Invoke-StubGate -Name 'Remove-AzRecoveryServicesAsrReplicationProtectedItem'
}

function Start-AzRecoveryServicesAsrTestFailoverCleanupJob {
    [CmdletBinding()]
    param($ReplicationProtectedItem, $Comment)
    Invoke-StubGate -Name 'Start-AzRecoveryServicesAsrTestFailoverCleanupJob'
}

function Get-AzResource {
    [CmdletBinding()]
    param($ResourceGroupName, $ResourceType, $Name, $ApiVersion)
    # The alert processing rule exists only where SKYCRAFT_STUB_APR is 1, so the other scenarios
    # keep their counts. Its lookup fails on its own: 'Get-AzResource:apr'.
    if ($ResourceType -eq 'Microsoft.AlertsManagement/actionRules') {
        if (Invoke-StubLookup -Name 'Get-AzResource:apr') { return }
        if ($env:SKYCRAFT_STUB_APR -ne '1') { return }
        return [pscustomobject]@{
            Name         = 'skycraft-backup-critical-apr'
            ResourceType = 'Microsoft.AlertsManagement/actionRules'
            ResourceId   = '/subscriptions/0/resourceGroups/platform-skycraft-swc-rg/providers/Microsoft.AlertsManagement/actionRules/skycraft-backup-critical-apr'
        }
    }
    # Once the collection has been deleted the group reads back empty, which is what lets the
    # script decide the AzureBackupRG_* group is safe to remove. The inventory listing and that
    # re-check fail separately: 'Get-AzResource:inventory' and 'Get-AzResource:recheck'.
    $phase = if (Test-StubCalled -Name 'Remove-AzResource') { 'recheck' } else { 'inventory' }
    if (Invoke-StubLookup -Name "Get-AzResource:$phase") { return }
    # A shared group: another machine's collection, one character away from a lab name, outlives the lab's own.
    if ($ResourceGroupName -eq 'AzureBackupRG_polandcentral_1') {
        $names = @('AzureBackup_dev-skycraft-swc-auth-vm-copy_1', 'AzureBackup_team-dev-skycraft-swc-auth-vm_1')
        if ($phase -eq 'inventory') { $names += 'AzureBackup_prod-skycraft-swc-world-vm_1' }
        return $names | ForEach-Object { [pscustomobject]@{ Name = $_; ResourceType = 'Microsoft.Compute/restorePointCollections'; ResourceId = "/stub/$_" } }
    }
    if ($phase -eq 'recheck') { return }
    if ($ResourceGroupName -ne 'AzureBackupRG_swedencentral_1') { return }
    [pscustomobject]@{
        Name         = 'AzureBackup_dev-skycraft-swc-auth-vm_7702140526018345310'
        ResourceType = 'Microsoft.Compute/restorePointCollections'
        ResourceId   = '/subscriptions/0/resourceGroups/AzureBackupRG_swedencentral_1/providers/Microsoft.Compute/restorePointCollections/AzureBackup_dev-skycraft-swc-auth-vm_7702140526018345310'
    }
}

# The rule logs its own name, so 'Remove-AzResource' still means a restore point collection.
function Remove-AzResource {
    [CmdletBinding()]
    param($ResourceId, $ApiVersion, [switch]$Force)
    if ($ResourceId -like '*/actionRules/*') {
        # What ARM answers while Lab 1.3's CanNotDelete lock is on the group.
        if ($env:SKYCRAFT_STUB_APRLOCK -eq '1') {
            Write-StubCall -Name 'Remove-AzResource:apr'
            throw 'ScopeLocked: The scope ''/subscriptions/0/resourceGroups/platform-skycraft-swc-rg'' cannot perform delete operation because following scope(s) are locked.'
        }
        Invoke-StubGate -Name 'Remove-AzResource:apr'
        return
    }
    # SKYCRAFT_STUB_SAS 'outstanding' refuses the delete until the disk restore points' SAS is ended.
    if ($env:SKYCRAFT_STUB_SAS -eq 'outstanding' -and -not (Test-StubCalled -Name 'DiskRestorePoint:endGetAccess')) { throw (Get-StubSasMessage) }
    if ($env:SKYCRAFT_STUB_FOREIGN -eq '1') { Write-StubCall -Name "Remove-AzResource:$(($ResourceId -split '/')[-1])" }
    Invoke-StubGate -Name 'Remove-AzResource'
}

# Logged twice: the bare name keeps the generic assertions simple, and the name with the group
# tells the snapshot group from the AzureBackupRG_* one - and lets a scenario fail just one of them.
function Remove-AzResourceGroup {
    [CmdletBinding()]
    param($Name, [switch]$Force)
    Write-StubCall -Name 'Remove-AzResourceGroup'
    # SKYCRAFT_STUB_SAS models the outstanding SAS on the disk restore points of the snapshot group:
    # 'outstanding' refuses the delete until endGetAccess has run, 'slow' also refuses the first
    # attempt after it (the revoke is asynchronous), 'stuck' always refuses.
    if ($Name -like 'platform-skycraft-swc-rpc*') {
        $attempts = if ($script:LogPath -and (Test-Path -LiteralPath $script:LogPath)) { @(Get-Content -LiteralPath $script:LogPath | Where-Object { $_ -eq "Remove-AzResourceGroup:attempt:$Name" }).Count } else { 0 }
        Write-StubCall -Name "Remove-AzResourceGroup:attempt:$Name"
        $revoked = Test-StubCalled -Name 'DiskRestorePoint:endGetAccess'
        $refuse = switch ($env:SKYCRAFT_STUB_SAS) {
            'outstanding' { -not $revoked }
            'slow'        { (-not $revoked) -or $attempts -eq 0 }
            'stuck'       { $true }
            default       { $false }
        }
        if ($refuse) { throw (Get-StubSasMessage) }
    }
    Invoke-StubGate -Name "Remove-AzResourceGroup:$Name"
}

function Get-StubSasMessage {
    'ResourceGroupDeletionBlocked: The resource group cannot be deleted. Call EndGetAccess before deleting the VM restore point: there is an active shared access signature outstanding for disk restore point.'
}
'@

    # The disk restore point calls (#366), answered through the ARM fake's route hook: the restore
    # point collection list and Get at 2024-07-01, the disk restore points list and endGetAccess at
    # 2025-01-02. Only the snapshot group lists a collection; every collection holds two restore
    # points of two disks. 'DiskRestorePoint:list' in SKYCRAFT_STUB_FAIL refuses the collection
    # list, 'DiskRestorePoint:endGetAccess' refuses each revoke.
    $script:DiskRestorePointStub = @'

$script:StubArmRoutes += 'DiskRestorePoint'

function Invoke-StubArmDiskRestorePointRoute {
    param([string]$Method, [string]$Path, [string]$Resource, [string]$Query, [string]$Payload)

    $pattern = '^/subscriptions/[^/]+/resourceGroups/(?<group>[^/]+)/providers/Microsoft\.Compute/restorePointCollections(/(?<collection>[^/]+)(/restorePoints/(?<rp>[^/]+)/diskRestorePoints(/(?<disk>[^/]+)/endGetAccess)?)?)?$'
    if ($Resource -notmatch $pattern) { return }
    $m = $Matches
    $failing = @($env:SKYCRAFT_STUB_FAIL -split ',')
    $expected = if ($m['rp']) { '2025-01-02' } else { '2024-07-01' }
    if ($Query -notmatch "(^|&)api-version=$expected(&|`$)") { throw "stub: unexpected api-version in $Method $Path" }

    if (-not $m['collection']) {
        if ($Method -ne 'GET') { throw "stub: unexpected ARM request $Method $Path" }
        if ($failing -contains 'DiskRestorePoint:list') {
            return ConvertTo-StubArmError -Code 'AuthorizationFailed' -Message 'stub: listing the restore point collections refused'
        }
        $names = if ($m['group'] -like 'platform-skycraft-swc-rpc*') { @(@{ name = 'AzureBackup_dev-skycraft-swc-auth-vm_1' }) } else { @() }
        return ConvertTo-StubArmReply -StatusCode 200 -Body @{ value = $names }
    }
    if (-not $m['rp']) {
        if ($Method -ne 'GET' -or $Query -notmatch 'expand=restorePoints') { throw "stub: unexpected ARM request $Method $Path" }
        return ConvertTo-StubArmReply -StatusCode 200 -Body @{ name = $m['collection']; properties = @{ restorePoints = @(@{ name = 'rp-1' }, @{ name = 'rp-2' }) } }
    }
    if (-not $m['disk']) {
        if ($Method -ne 'GET') { throw "stub: unexpected ARM request $Method $Path" }
        return ConvertTo-StubArmReply -StatusCode 200 -Body @{ value = @(@{ name = 'osdisk' }, @{ name = 'datadisk0' }) }
    }
    if ($Method -ne 'POST') { throw "stub: unexpected ARM request $Method $Path" }
    if ($failing -contains 'DiskRestorePoint:endGetAccess') {
        return ConvertTo-StubArmError -Code 'InternalServerError' -Message 'stub: endGetAccess refused'
    }
    if ($env:SKYCRAFT_STUB_LOG) {
        Add-Content -LiteralPath $env:SKYCRAFT_STUB_LOG -Value 'DiskRestorePoint:endGetAccess'
        Add-Content -LiteralPath $env:SKYCRAFT_STUB_LOG -Value "DiskRestorePoint:endGetAccess:$($m['group'])/$($m['collection'])/$($m['rp'])/$($m['disk'])"
    }
    ConvertTo-StubArmReply -StatusCode 202
}
'@

    # Runs the real script in a child process with the stubs shadowing the Az cmdlets (see
    # tests/Support/LabScriptStub.psm1 for the ordering that makes that hold), and returns the
    # exit code it hands back to the caller together with the stub's call log.
    function Invoke-CleanupScript {
        param(
            [pscustomobject]$Stub,
            [string[]]$Fail = @(),
            [string[]]$Lookup = @(),
            [string[]]$Locks = @(),
            [string[]]$LockFail = @(),
            [string]$RecoveryServicesVersion = '7.7.1',
            [switch]$Empty,
            [switch]$NoFriendlyName,
            [switch]$AlertRule,
            [switch]$AlertRuleLocked,
            [string]$KeyVaultName,
            [ValidateSet('', 'outstanding', 'slow', 'stuck')]
            [string]$Sas = '',
            [switch]$SiteRecovery,
            [switch]$TestFailoverLeft,
            [string]$ExtInfo = 'ok',
            [switch]$SecondInstance,
            [switch]$WhatIfRun
        )

        $logPath = Join-Path $Stub.Directory 'calls.log'
        Remove-Item -LiteralPath $logPath -Force -ErrorAction SilentlyContinue

        $run = Invoke-LabScriptWithStub -Stub $Stub -ScriptPath $script:ScriptPath -ArgumentList (@('-Force') + $(if ($WhatIfRun) { '-WhatIf' }) + $(if ($KeyVaultName) { '-KeyVaultName', $KeyVaultName })) -Environment @{
            SKYCRAFT_STUB_FAIL       = $Fail -join ','
            SKYCRAFT_STUB_LOOKUP     = $Lookup -join ','
            SKYCRAFT_STUB_EMPTY      = if ($Empty) { '1' } else { '0' }
            SKYCRAFT_STUB_LOG        = $logPath
            SKYCRAFT_STUB_LOCKS = $Locks -join ','
            SKYCRAFT_STUB_LOCK_FAIL = $LockFail -join ','
            SKYCRAFT_STUB_RSVERSION  = $RecoveryServicesVersion
            SKYCRAFT_STUB_NOFRIENDLY = if ($NoFriendlyName) { '1' } else { '0' }
            SKYCRAFT_STUB_APR        = if ($AlertRule) { '1' } else { '0' }
            SKYCRAFT_STUB_APRLOCK    = if ($AlertRuleLocked) { '1' } else { '0' }
            SKYCRAFT_STUB_SAS        = $Sas
            SKYCRAFT_STUB_ASR        = if ($SiteRecovery) { '1' } else { '0' }
            SKYCRAFT_STUB_ASR_TFO    = if ($TestFailoverLeft) { '1' } else { '0' }
            SKYCRAFT_STUB_EXTINFO    = $ExtInfo
            SKYCRAFT_STUB_SECOND_INSTANCE = if ($SecondInstance) { '1' } else { '0' }
        }

        $calls = if (Test-Path -LiteralPath $logPath) { @(Get-Content -LiteralPath $logPath) } else { @() }
        return [pscustomobject]@{
            ExitCode = $run.ExitCode
            Refused  = $run.Refused
            Output   = $run.Output
            Calls    = $calls
        }
    }

    # The vault's extended information read goes in front of the ARM fake, which answers everything else.
    $script:ExtInfoStub = @'

$script:ArmFakeRest = ${function:Invoke-AzRestMethod}
function Invoke-AzRestMethod {
    [CmdletBinding()]
    param([string]$Path, [string]$Method = 'GET', [string]$Payload, [Parameter(ValueFromRemainingArguments)]$Rest)
    if ($Path -like '*/extendedInformation/vaultExtendedInfo?api-version=*') {
        Write-StubCall -Name "Rest:${Method}:vaultExtendedInfo"
        switch ($env:SKYCRAFT_STUB_EXTINFO) {
            'missing' { return [pscustomobject]@{ StatusCode = 404; Content = '{"error":{"code":"ResourceExtendedInfoNotFound"}}' } }
            'denied'  { return [pscustomobject]@{ StatusCode = 403; Content = 'stub forbidden' } }
            default   { return [pscustomobject]@{ StatusCode = 200; Content = '{}' } }
        }
    }
    & $script:ArmFakeRest -Path $Path -Method $Method -Payload $Payload
}
'@
    $script:Stub    = Initialize-LabScriptStub -Name $script:StubModuleName -Command $script:StubCommands `
        -Body ($script:StubBody + (Get-LabArmStub -Api RoleAssignment, Lock) + $script:DiskRestorePointStub + $script:ExtInfoStub) -RequiredModule $script:RequiredModules
    $script:StubDir = $script:Stub.Directory

    # One invocation per scenario, reused by the assertions below - each child process costs
    # several seconds.
    $script:Clean       = Invoke-CleanupScript -Stub $script:Stub
    $script:Nothing     = Invoke-CleanupScript -Stub $script:Stub -Empty
    $script:VaultStuck  = Invoke-CleanupScript -Stub $script:Stub -Fail 'Remove-AzRecoveryServicesVault'
    $script:TwoStuck    = Invoke-CleanupScript -Stub $script:Stub -Fail 'Remove-AzDataProtectionBackupInstance', 'Remove-AzRecoveryServicesVault'
    $script:FirstStuck  = Invoke-CleanupScript -Stub $script:Stub -Fail 'Remove-AzDataProtectionBackupInstance'
    $script:PitrStuck   = Invoke-CleanupScript -Stub $script:Stub -Fail 'Disable-AzStorageBlobRestorePolicy'
    $script:OneOfTwoStuck = Invoke-CleanupScript -Stub $script:Stub -SecondInstance
    $script:VaultGone   = Invoke-CleanupScript -Stub $script:Stub -Lookup 'Get-AzDataProtectionBackupVault=notfound'
    $script:PitrPreview = Invoke-CleanupScript -Stub $script:Stub -WhatIfRun
    $script:Rerun       = Invoke-CleanupScript -Stub $script:Stub -Lookup 'Get-AzDataProtectionBackupInstance=notfound'
    $script:StaleModule = Invoke-CleanupScript -Stub $script:Stub -RecoveryServicesVersion '7.1.0'
    $script:NoFriendly  = Invoke-CleanupScript -Stub $script:Stub -NoFriendlyName
    $script:SnapshotRgStuck = Invoke-CleanupScript -Stub $script:Stub -Fail 'Remove-AzResourceGroup:platform-skycraft-swc-rpc1-rg'
    $script:StillProtected  = Invoke-CleanupScript -Stub $script:Stub -Fail 'Disable-AzRecoveryServicesBackupProtection'

    # Issue #238: lookups that fail, and lookups that report the resource as not found.
    $script:TopLevelDenied = Invoke-CleanupScript -Stub $script:Stub -Lookup @(
        'Get-AzDataProtectionBackupVault=denied'
        'Get-AzRecoveryServicesVault=throttled'
        'Get-AzResourceGroup=denied'
    )
    $script:DependantsFailed = Invoke-CleanupScript -Stub $script:Stub -Lookup @(
        'Get-AzDataProtectionBackupInstance=throttled'
        'Get-AzStorageAccount=denied'
        'Get-AzRecoveryServicesBackupItem=denied'
    )
    $script:ListingDenied = Invoke-CleanupScript -Stub $script:Stub -Lookup @(
        'Get-AzResource:inventory=denied'
        'Get-RoleAssignment=denied'
    )
    $script:NotFound = Invoke-CleanupScript -Stub $script:Stub -Empty -Lookup @(
        'Get-AzDataProtectionBackupVault=notfound'
        'Get-AzRecoveryServicesVault=rgnotfound'
    )
    $script:DependantsNotFound = Invoke-CleanupScript -Stub $script:Stub -Lookup @(
        'Get-AzDataProtectionBackupInstance=notfound'
        'Get-AzStorageAccount=notfound'
        'Get-AzResource:recheck=rgnotfound'
    )
    $script:RoleNotFound = Invoke-CleanupScript -Stub $script:Stub -Lookup 'Get-RoleAssignment=notfound'
    $script:VaultDenied  = Invoke-CleanupScript -Stub $script:Stub -Lookup 'Get-AzRecoveryServicesVault=denied'
    $script:RecheckDenied = Invoke-CleanupScript -Stub $script:Stub -Lookup 'Get-AzResource:recheck=denied'
    $script:StorageDenied = Invoke-CleanupScript -Stub $script:Stub -Lookup 'Get-AzStorageAccount=denied'
    $script:RoleStuck     = Invoke-CleanupScript -Stub $script:Stub -Fail 'Remove-RoleAssignment'

    # Issue #366: the alert processing rule.
    $script:AprClean  = Invoke-CleanupScript -Stub $script:Stub -AlertRule
    $script:AprStuck  = Invoke-CleanupScript -Stub $script:Stub -AlertRule -Fail 'Remove-AzResource:apr'
    $script:AprDenied = Invoke-CleanupScript -Stub $script:Stub -AlertRule -Lookup 'Get-AzResource:apr=denied'
    $script:AprGone   = Invoke-CleanupScript -Stub $script:Stub -AlertRule -Lookup 'Get-AzResource:apr=notfound'
    $script:AprLocked = Invoke-CleanupScript -Stub $script:Stub -AlertRule -Locks 'platform-skycraft-swc-rg'
    $script:AprStillLocked = Invoke-CleanupScript -Stub $script:Stub -AlertRule -AlertRuleLocked -Locks 'platform-skycraft-swc-rg'

    # Issue #366: an outstanding SAS on the disk restore points blocks the group and collection deletes.
    $script:SasRevoked      = Invoke-CleanupScript -Stub $script:Stub -Sas outstanding
    $script:SasSlow         = Invoke-CleanupScript -Stub $script:Stub -Sas slow
    $script:SasStuck        = Invoke-CleanupScript -Stub $script:Stub -Sas stuck
    $script:SasRevokeFails  = Invoke-CleanupScript -Stub $script:Stub -Sas outstanding -Fail 'DiskRestorePoint:endGetAccess'
    $script:SasListDenied   = Invoke-CleanupScript -Stub $script:Stub -Fail 'DiskRestorePoint:list'

    # The Key Vault Administrator role stays on Lab 3.2's key vault, whatever its name.
    $script:VaultNamed = Invoke-CleanupScript -Stub $script:Stub -KeyVaultName 'dev-skycraft-swc-kv-ab'

    # Lab 1.3's delete locks (#372): the cleanup lifts them for its deletes and puts them back.
    $script:Locked         = Invoke-CleanupScript -Stub $script:Stub -Locks 'prod-skycraft-swc-rg', 'platform-skycraft-swc-rg'
    $script:LockedFail     = Invoke-CleanupScript -Stub $script:Stub -Locks 'prod-skycraft-swc-rg', 'platform-skycraft-swc-rg' -Fail 'Remove-AzRecoveryServicesVault'
    $script:LockUnreadable = Invoke-CleanupScript -Stub $script:Stub -Locks 'prod-skycraft-swc-rg', 'platform-skycraft-swc-rg' -LockFail 'GET:platform-skycraft-swc-rg'

    # Issue #373: diagnostic settings are removed before their vault, and a failure keeps the vault.
    $script:RsvDiagDenied = Invoke-CleanupScript -Stub $script:Stub -Lookup 'Get-AzDiagnosticSetting:rsv=denied'
    $script:BvDiagDenied  = Invoke-CleanupScript -Stub $script:Stub -Lookup 'Get-AzDiagnosticSetting:bv=throttled'
    $script:RsvDiagStuck  = Invoke-CleanupScript -Stub $script:Stub -Fail 'Remove-AzDiagnosticSetting:learner-rsv-diag'
    $script:BvDiagStuck   = Invoke-CleanupScript -Stub $script:Stub -Fail 'Remove-AzDiagnosticSetting:bv-backup-reports-diag'
    $script:DiagNotFound  = Invoke-CleanupScript -Stub $script:Stub -Lookup @('Get-AzDiagnosticSetting:rsv=notfound', 'Get-AzDiagnosticSetting:bv=rgnotfound')

    # Issue #366: Site Recovery.
    $script:AsrClean       = Invoke-CleanupScript -Stub $script:Stub -SiteRecovery
    $script:AsrTestFailover = Invoke-CleanupScript -Stub $script:Stub -SiteRecovery -TestFailoverLeft
    $script:AsrStuck       = Invoke-CleanupScript -Stub $script:Stub -SiteRecovery -Fail 'Remove-AzRecoveryServicesAsrReplicationProtectedItem'
    $script:AsrCleanupStuck = Invoke-CleanupScript -Stub $script:Stub -SiteRecovery -TestFailoverLeft -Fail 'Start-AzRecoveryServicesAsrTestFailoverCleanupJob'
    $script:AsrDenied      = Invoke-CleanupScript -Stub $script:Stub -SiteRecovery -Lookup 'Get-AzRecoveryServicesAsrFabric=denied'
    $script:AsrGroupStuck  = Invoke-CleanupScript -Stub $script:Stub -SiteRecovery -Fail 'Remove-AzResourceGroup:platform-skycraft-neu-asr-rg'
    $script:AsrNoExtInfo   = Invoke-CleanupScript -Stub $script:Stub -SiteRecovery -ExtInfo 'missing'
    $script:AsrExtInfoDenied = Invoke-CleanupScript -Stub $script:Stub -SiteRecovery -ExtInfo 'denied'
}

AfterAll {
    if ($script:StubDir) { Remove-Item -LiteralPath $script:StubDir -Recurse -Force -ErrorAction SilentlyContinue }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - test harness' {

    It 'shadows the real Az cmdlets instead of touching Azure' {
        # Refused is the child exiting 99 before the script ran; anything else means the stubs
        # were in effect. Asserted on every scenario: a refusal in one of them is a half-stubbed
        # session, not a scenario-specific failure.
        foreach ($run in @($script:Clean, $script:Nothing, $script:VaultStuck, $script:TwoStuck, $script:FirstStuck, $script:PitrStuck, $script:StaleModule, $script:NoFriendly, $script:SnapshotRgStuck, $script:StillProtected,
                $script:TopLevelDenied, $script:DependantsFailed, $script:ListingDenied, $script:NotFound,
                $script:DependantsNotFound, $script:RoleNotFound, $script:VaultDenied, $script:RecheckDenied,
                $script:StorageDenied, $script:RoleStuck, $script:RsvDiagDenied, $script:BvDiagDenied,
                $script:RsvDiagStuck, $script:BvDiagStuck, $script:DiagNotFound, $script:AprClean, $script:AprStuck,
                $script:AprDenied, $script:AprGone, $script:AprLocked, $script:AprStillLocked,
                $script:SasRevoked, $script:SasSlow, $script:SasStuck, $script:SasRevokeFails, $script:SasListDenied,
                $script:AsrClean, $script:AsrTestFailover, $script:AsrStuck, $script:AsrDenied, $script:AsrGroupStuck, $script:AsrCleanupStuck)) {
            $run.Refused | Should -BeFalse -Because "the harness must never fall through to the real Az cmdlets (exit $($run.ExitCode)): $($run.Output)"
        }
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - exit code contract' {

    It 'exits 0 when every step succeeds' {
        $script:Clean.ExitCode | Should -Be 0 -Because "a clean teardown must report success; output was:`n$($script:Clean.Output)"
        $script:Clean.Output   | Should -Match 'Cleanup Complete'
    }

    It 'exits 0 when there is nothing to delete' {
        $script:Nothing.ExitCode | Should -Be 0
        $script:Nothing.Output   | Should -Match 'No Lab 5\.2 resources found to delete'
        $script:Nothing.Output   | Should -Not -Match '\[ERROR\]'
    }

    It 'exits 1 when a resource exists but cannot be deleted' {
        $script:VaultStuck.ExitCode | Should -Be 1 -Because "a stuck resource must not look like a clean cleanup; output was:`n$($script:VaultStuck.Output)"
        $script:VaultStuck.Output   | Should -Match '\[ERROR\] Could not delete RSV'
        $script:VaultStuck.Output   | Should -Match 'Cleanup finished with 1 failure\(s\)'
        $script:VaultStuck.Output   | Should -Not -Match 'Cleanup Complete'
    }

    It 'counts every failed step rather than stopping at the first' {
        $script:TwoStuck.ExitCode | Should -Be 1
        $script:TwoStuck.Output   | Should -Match 'Cleanup finished with 2 failure\(s\)'
    }

    It 'keeps running the later steps after a failure' {
        # The blob instance delete failed, yet the vault teardown and the residue cleanup ran.
        $script:FirstStuck.Calls    | Should -Contain 'Remove-AzRecoveryServicesVault'
        $script:FirstStuck.Calls    | Should -Contain 'Remove-AzResource'
        $script:FirstStuck.ExitCode | Should -Be 1
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - point-in-time restore outlives the blob backup (#453, #364)' {

    It 'turns point-in-time restore off on the account once the blob backup instance is deleted' {
        $calls = @($script:Clean.Calls)
        $calls | Should -Contain 'Disable-AzStorageBlobRestorePolicy'
        [array]::IndexOf($calls, 'Disable-AzStorageBlobRestorePolicy') | Should -BeGreaterThan ([array]::IndexOf($calls, 'Remove-AzDataProtectionBackupInstance'))
        $script:Clean.Output | Should -Match 'Turned off point-in-time restore on prodskycraftswcsa'
    }

    It 'leaves point-in-time restore alone when the blob backup instance could not be deleted' {
        $script:FirstStuck.Output | Should -Match '\[ERROR\] Could not delete blob backup instance'
        $script:FirstStuck.Calls  | Should -Not -Contain 'Disable-AzStorageBlobRestorePolicy'
    }

    It 'counts a point-in-time restore that could not be turned off and exits 1' {
        $script:PitrStuck.ExitCode | Should -Be 1 -Because "output was:`n$($script:PitrStuck.Output)"
        $script:PitrStuck.Output   | Should -Match '\[ERROR\] Could not turn off point-in-time restore on prodskycraftswcsa'
    }

    It 'turns it off on a rerun that finds the vault but no blob backup instance' {
        $script:Rerun.Calls | Should -Not -Contain 'Remove-AzDataProtectionBackupInstance'
        $script:Rerun.Calls | Should -Contain 'Disable-AzStorageBlobRestorePolicy'
    }

    It 'turns it off when an earlier cleanup removed the vault and left it on' {
        $script:VaultGone.Calls | Should -Contain 'Disable-AzStorageBlobRestorePolicy'
    }

    It 'leaves it on when the vault could not be looked up' {
        $script:TopLevelDenied.Calls | Should -Not -Contain 'Disable-AzStorageBlobRestorePolicy'
    }

    It 'leaves it on while one of two blob backup instances could not be deleted' {
        $script:OneOfTwoStuck.Output | Should -Match 'Point-in-time restore left on prodskycraftswcsa'
        $script:OneOfTwoStuck.Calls  | Should -Not -Contain 'Disable-AzStorageBlobRestorePolicy'
    }

    It 'previews the change under -WhatIf and makes none' {
        $script:PitrPreview.Output | Should -Match 'Turn off point-in-time restore'
        $script:PitrPreview.Calls  | Should -Not -Contain 'Disable-AzStorageBlobRestorePolicy'
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - role assignments without Microsoft Graph (#397)' {

    It 'removes the vault identity''s two roles on the storage account, through the ARM API, and leaves the inherited ones alone' {
        # The stub defines no Az role cmdlet: the assignments are reached only through the
        # Invoke-AzRestMethod fake, filtered by the vault identity's principal id. The inherited
        # Storage Blob Data Owner has the role of one the lab assigns: only the exact scope keeps
        # the cleanup from removing it. Each role's lookup sees the other role at the same scope:
        # only the role check keeps either from being removed twice.
        $calls = $script:Clean.Calls
        foreach ($name in 'blob-data-owner', 'backup-contributor') {
            @($calls | Where-Object { $_ -eq "Remove-RoleAssignment:$name" }).Count | Should -Be 1 -Because "calls were: $($calls -join ', ')"
        }
        $calls | Should -Not -Contain 'Remove-RoleAssignment:inherited-reader'
        $calls | Should -Not -Contain 'Remove-RoleAssignment:inherited-blob-data-owner'
        @($calls | Where-Object { $_ -eq 'Get-RoleAssignment' }).Count | Should -Be 2
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - diagnostic settings go with their vault (#373)' {

    It 'removes every setting on both vaults, whatever its name, before deleting the vault' {
        $script:Clean.ExitCode | Should -Be 0 -Because "output was:`n$($script:Clean.Output)"
        $calls = $script:Clean.Calls
        foreach ($name in 'rsv-backup-reports-diag', 'learner-rsv-diag', 'bv-backup-reports-diag') {
            @($calls | Where-Object { $_ -eq "Remove-AzDiagnosticSetting:$name" }).Count | Should -Be 1 -Because "calls were: $($calls -join ', ')"
        }
        $calls.IndexOf('Remove-AzDiagnosticSetting:bv-backup-reports-diag') | Should -BeLessThan $calls.IndexOf('Remove-AzDataProtectionBackupVault')
        $calls.IndexOf('Remove-AzDiagnosticSetting:learner-rsv-diag') | Should -BeLessThan $calls.IndexOf('Remove-AzRecoveryServicesVault')
        $calls.IndexOf('Remove-AzDiagnosticSetting:rsv-backup-reports-diag') | Should -BeLessThan $calls.IndexOf('Remove-AzRecoveryServicesVault')
    }

    It 'finds the AzureBackupRG_* group of the region the lab was built in, in a session set to another one (#387)' {
        $env:SKYCRAFT_LOCATION = 'polandcentral'
        try { $run = Invoke-CleanupScript -Stub $script:Stub } finally { Remove-Item Env:SKYCRAFT_LOCATION }
        $run.Calls | Should -Contain 'Remove-AzResourceGroup:AzureBackupRG_swedencentral_1' -Because $run.Output
    }

    It 'leaves a restore point collection of a VM that is not the lab''s, in any region (#387)' {
        $env:SKYCRAFT_STUB_FOREIGN = '1'
        try { $run = Invoke-CleanupScript -Stub $script:Stub } finally { Remove-Item Env:SKYCRAFT_STUB_FOREIGN }
        $run.Calls | Should -Contain 'Remove-AzResourceGroup:AzureBackupRG_swedencentral_1' -Because $run.Output
        @($run.Calls | Where-Object { $_ -like 'Remove-AzResource:*' }) | Sort-Object | Should -Be @(
            'Remove-AzResource:AzureBackup_dev-skycraft-swc-auth-vm_7702140526018345310'
            'Remove-AzResource:AzureBackup_prod-skycraft-swc-world-vm_1'
        )
        $run.Calls | Should -Not -Contain 'Remove-AzResourceGroup:AzureBackupRG_polandcentral_1'
        $run.Output | Should -Match 'AzureBackupRG_polandcentral_1 still holds 2 resource\(s\) - left in place'
    }

    It 'removes nothing when there are no vaults' {
        $script:Nothing.Calls | Should -Not -Contain 'Remove-AzDiagnosticSetting'
    }

    It 'exits 1, counts the failed listing and keeps the Recovery Services Vault when its settings cannot be listed' {
        $run = $script:RsvDiagDenied
        $run.ExitCode | Should -Be 1 -Because "a listing that failed is not 'no settings'; output was:`n$($run.Output)"
        $run.Output   | Should -Match '\[ERROR\] Could not look up the diagnostic settings of Microsoft\.RecoveryServices/vaults/[^\r\n]*does not have authorization'
        $run.Output   | Should -Match 'Cleanup finished with 1 failure\(s\)'
        $run.Calls    | Should -Not -Contain 'Remove-AzRecoveryServicesVault'
        $run.Calls    | Should -Contain 'Remove-AzDataProtectionBackupVault'
    }

    It 'exits 1 and keeps the Backup Vault when its settings cannot be listed' {
        $run = $script:BvDiagDenied
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        $run.Output   | Should -Match 'Cleanup finished with 1 failure\(s\)'
        $run.Calls    | Should -Not -Contain 'Remove-AzDataProtectionBackupVault'
        $run.Calls    | Should -Contain 'Remove-AzRecoveryServicesVault'
    }

    It 'exits 1 and keeps the vault when a setting cannot be removed, after trying the others' {
        $run = $script:RsvDiagStuck
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        $run.Output   | Should -Match '\[ERROR\] Could not remove diagnostic setting ''learner-rsv-diag'''
        $run.Calls    | Should -Contain 'Remove-AzDiagnosticSetting:rsv-backup-reports-diag'
        $run.Calls    | Should -Not -Contain 'Remove-AzRecoveryServicesVault'

        $script:BvDiagStuck.ExitCode | Should -Be 1
        $script:BvDiagStuck.Calls    | Should -Not -Contain 'Remove-AzDataProtectionBackupVault'
        $script:BvDiagStuck.Calls    | Should -Contain 'Remove-AzRecoveryServicesVault'
    }

    It 'reads a listing that reports the vault not found as no settings, and deletes the vaults' {
        $run = $script:DiagNotFound
        $run.ExitCode | Should -Be 0 -Because "output was:`n$($run.Output)"
        $run.Output   | Should -Not -Match '\[ERROR\]'
        $run.Calls    | Should -Contain 'Remove-AzRecoveryServicesVault'
        $run.Calls    | Should -Contain 'Remove-AzDataProtectionBackupVault'
        $run.Calls    | Should -Not -Contain 'Remove-AzDiagnosticSetting'
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - VM backup item naming' {

    It 'falls back to the container name when Azure returns an empty FriendlyName' {
        # The live v0.8.0 verification printed a blank name and passed an empty target to
        # ShouldProcess, because the stub used to populate FriendlyName unconditionally.
        $script:NoFriendly.Output | Should -Match 'VM Backup Item: dev-skycraft-swc-auth-vm'
        $script:NoFriendly.Output | Should -Match 'Disabling VM backup protection: dev-skycraft-swc-auth-vm'
        $script:NoFriendly.ExitCode | Should -Be 0
    }

    It 'still uses FriendlyName when Azure provides one' {
        $script:Clean.Output | Should -Match 'VM Backup Item: dev-skycraft-swc-auth-vm'
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - Recovery Services Vault failure hint' {

    It 'names the tooling requirement' {
        $script:VaultStuck.Output | Should -Match 'Azure CLI 2\.75\.0\+'
        $script:VaultStuck.Output | Should -Match 'Az PowerShell 7\.5\.0\+'
    }

    It 'no longer claims the vault must be emptied through the portal first' {
        $script:VaultStuck.Output | Should -Not -Match 'Backup Items . Stop protection'
        $script:VaultStuck.Output | Should -Not -Match 'Ensure all backup items, data, and ASR resources are removed first'
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - orphaned Azure Backup residue' {

    It 'deletes the orphaned restore point collection' {
        $script:Clean.Calls  | Should -Contain 'Remove-AzResource'
        $script:Clean.Output | Should -Match 'AzureBackup_dev-skycraft-swc-auth-vm_7702140526018345310'
    }

    It 'deletes the AzureBackupRG_* group once it is empty' {
        $script:Clean.Calls  | Should -Contain 'Remove-AzResourceGroup'
        $script:Clean.Output | Should -Match 'Deleting empty Azure Backup resource group: AzureBackupRG_swedencentral_1'
    }

    It 'leaves resource groups that are not Azure Backup residue alone' {
        $script:Clean.Output | Should -Not -Match 'Azure Backup resource group: platform-skycraft-swc-rg'
        $script:Clean.Calls  | Should -Not -Contain 'Remove-AzResourceGroup:platform-skycraft-swc-rg'
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - alert processing rule (#366)' {

    It 'deletes the alert processing rule and exits 0' {
        $script:AprClean.ExitCode | Should -Be 0 -Because "output was:`n$($script:AprClean.Output)"
        $script:AprClean.Output   | Should -Match 'Alert processing rule: skycraft-backup-critical-apr'
        $script:AprClean.Calls    | Should -Contain 'Remove-AzResource:apr'
    }

    It 'does not delete a rule it did not find' {
        $script:Clean.Calls | Should -Not -Contain 'Remove-AzResource:apr'
        $script:AprGone.Calls | Should -Not -Contain 'Remove-AzResource:apr'
        $script:AprGone.ExitCode | Should -Be 0 -Because "a rule Azure reports as not found is gone; output was:`n$($script:AprGone.Output)"
    }

    It 'counts a rule it could not delete and exits 1' {
        $script:AprStuck.ExitCode | Should -Be 1 -Because "output was:`n$($script:AprStuck.Output)"
        $script:AprStuck.Output   | Should -Match "\[ERROR\] Could not delete alert processing rule 'skycraft-backup-critical-apr'"
        $script:AprStuck.Output   | Should -Match 'Cleanup finished with 1 failure\(s\)'
    }

    It 'counts a failed lookup of the rule and deletes nothing for it' {
        $script:AprDenied.ExitCode | Should -Be 1 -Because "output was:`n$($script:AprDenied.Output)"
        $script:AprDenied.Output   | Should -Match '\[ERROR\] Could not look up alert processing rule skycraft-backup-critical-apr'
        $script:AprDenied.Calls    | Should -Not -Contain 'Remove-AzResource:apr'
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - alert processing rule under Lab 1.3''s delete lock (#372)' {

    It 'lifts the lock on the platform group for the delete, puts it back and exits 0' {
        $run = $script:AprLocked
        $run.ExitCode | Should -Be 0 -Because "output was:`n$($run.Output)"
        $calls = @($run.Calls)
        $delete = [array]::IndexOf($calls, 'Remove-AzResource:apr')
        $delete | Should -BeGreaterOrEqual 0
        $lifts = @(0..($calls.Count - 1) | Where-Object { $calls[$_] -eq 'Lock:DELETE:platform-skycraft-swc-rg' })
        $puts = @(0..($calls.Count - 1) | Where-Object { $calls[$_] -eq 'Lock:PUT:platform-skycraft-swc-rg' })
        @($lifts | Where-Object { $_ -lt $delete }).Count | Should -BeGreaterThan 0 -Because 'the lock must be lifted before the delete'
        @($puts | Where-Object { $_ -gt $delete }).Count | Should -BeGreaterThan 0 -Because 'the lock must be back after the delete'
    }

    It 'counts a delete the lock still refuses, exits 1 and puts the lock back' {
        $run = $script:AprStillLocked
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match "\[ERROR\] Could not delete alert processing rule 'skycraft-backup-critical-apr': ScopeLocked"
        $run.Output | Should -Match 'CanNotDelete lock on platform-skycraft-swc-rg \(Lab 1\.3\) still blocks the delete'
        $calls = @($run.Calls)
        [array]::LastIndexOf($calls, 'Lock:PUT:platform-skycraft-swc-rg') | Should -BeGreaterThan ([array]::IndexOf($calls, 'Remove-AzResource:apr'))
    }

    It 'keeps the delete in one block with its counting inside, ready to run inside a lock helper' {
        $ast = [System.Management.Automation.Language.Parser]::ParseFile($script:ScriptPath, [ref]$null, [ref]$null)
        $assign = $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.AssignmentStatementAst] -and $n.Left.Extent.Text -eq '$deleteAlertProcessingRules' }, $true)
        $assign | Should -HaveCount 1
        $body = $assign[0].Right.Extent.Text
        $body | Should -Match 'Remove-AzResource -ResourceId \$r\.ResourceId -ApiVersion ''2021-08-08'''
        $body | Should -Match '\$script:cleanupFailures\+\+'
        (Get-Content -LiteralPath $script:ScriptPath -Raw) | Should -Match 'Invoke-LabWithoutLock -ResourceGroupName \$platformRg -WhatIf:\$WhatIfPreference -Action \$deleteAlertProcessingRules'
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - key vault name (#438)' {

    It 'takes -KeyVaultName and names it in the note on the role that stays' {
        $script:VaultNamed.ExitCode | Should -Be 0 -Because "output was:`n$($script:VaultNamed.Output)"
        $script:VaultNamed.Output   | Should -Match 'keeps Key Vault Administrator on dev-skycraft-swc-kv-ab'
        $script:Clean.Output        | Should -Match 'keeps Key Vault Administrator on dev-skycraft-swc-kv\.'
    }

    It 'declares the parameter, which the lab cycle passes when it deploys a unique vault name' {
        $ast = [System.Management.Automation.Language.Parser]::ParseFile($script:ScriptPath, [ref]$null, [ref]$null)
        @($ast.ParamBlock.Parameters | ForEach-Object { $_.Name.VariablePath.UserPath }) | Should -Contain 'KeyVaultName'
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - Azure Site Recovery (#366)' {

    It 'disables the replication, then deletes the target group, and exits 0' {
        $script:AsrClean.ExitCode | Should -Be 0 -Because $script:AsrClean.Output
        $calls = $script:AsrClean.Calls
        $calls | Should -Contain 'Remove-AzRecoveryServicesAsrReplicationProtectedItem'
        $calls | Should -Contain 'Remove-AzResourceGroup:platform-skycraft-neu-asr-rg'
        [array]::IndexOf($calls, 'Remove-AzRecoveryServicesAsrReplicationProtectedItem') |
            Should -BeLessThan ([array]::IndexOf($calls, 'Remove-AzResourceGroup:platform-skycraft-neu-asr-rg'))
        $calls | Should -Not -Contain 'Start-AzRecoveryServicesAsrTestFailoverCleanupJob'
    }

    It 'touches nothing of Site Recovery where the target group does not exist' {
        $script:Clean.Calls | Should -Not -Contain 'Remove-AzRecoveryServicesAsrReplicationProtectedItem'
        $script:Clean.Calls | Should -Not -Contain 'Remove-AzResourceGroup:platform-skycraft-neu-asr-rg'
    }

    It 'cleans up a test failover that was left before it disables the replication' {
        $script:AsrTestFailover.ExitCode | Should -Be 0 -Because $script:AsrTestFailover.Output
        $calls = $script:AsrTestFailover.Calls
        [array]::IndexOf($calls, 'Start-AzRecoveryServicesAsrTestFailoverCleanupJob') | Should -BeGreaterOrEqual 0
        [array]::IndexOf($calls, 'Start-AzRecoveryServicesAsrTestFailoverCleanupJob') |
            Should -BeLessThan ([array]::IndexOf($calls, 'Remove-AzRecoveryServicesAsrReplicationProtectedItem'))
    }

    It 'counts a test failover that cannot be cleaned up, exits 1 and keeps the target group' {
        $script:AsrCleanupStuck.ExitCode | Should -Be 1
        $script:AsrCleanupStuck.Output | Should -Match "\[ERROR\] Could not disable the replication of 'dev-skycraft-swc-world-vm'"
        $script:AsrCleanupStuck.Calls | Should -Not -Contain 'Remove-AzRecoveryServicesAsrReplicationProtectedItem'
        $script:AsrCleanupStuck.Calls | Should -Not -Contain 'Remove-AzResourceGroup:platform-skycraft-neu-asr-rg'
    }

    It 'counts a replication that cannot be disabled, exits 1 and keeps the target group' {
        $script:AsrStuck.ExitCode | Should -Be 1
        $script:AsrStuck.Output | Should -Match "\[ERROR\] Could not disable the replication of 'dev-skycraft-swc-world-vm'"
        $script:AsrStuck.Calls | Should -Not -Contain 'Remove-AzResourceGroup:platform-skycraft-neu-asr-rg'
    }

    It 'treats a replication lookup that fails as an error, not as absent, and keeps the target group' {
        $script:AsrDenied.ExitCode | Should -Be 1
        $script:AsrDenied.Output | Should -Match '\[ERROR\] Could not look up the replication items in'
        $script:AsrDenied.Calls | Should -Not -Contain 'Remove-AzResourceGroup:platform-skycraft-neu-asr-rg'
    }

    It 'deletes the group of a Bicep-made vault that has no extended information, without the context cmdlet that throws on it' {
        $script:AsrNoExtInfo.ExitCode | Should -Be 0 -Because $script:AsrNoExtInfo.Output
        $script:AsrNoExtInfo.Calls | Should -Contain 'Rest:GET:vaultExtendedInfo'
        $script:AsrNoExtInfo.Calls | Should -Not -Contain 'Remove-AzRecoveryServicesAsrReplicationProtectedItem'
        $script:AsrNoExtInfo.Calls | Should -Contain 'Remove-AzResourceGroup:platform-skycraft-neu-asr-rg'
        $script:AsrNoExtInfo.Output | Should -Not -Match '\[ERROR\]'
    }

    It 'treats an extended information read that is denied as an error, not as absent, and keeps the target group' {
        $script:AsrExtInfoDenied.ExitCode | Should -Be 1
        $script:AsrExtInfoDenied.Output | Should -Match '\[ERROR\] Could not look up the replication items in .*returned 403'
        $script:AsrExtInfoDenied.Calls | Should -Not -Contain 'Remove-AzResourceGroup:platform-skycraft-neu-asr-rg'
    }

    It 'counts a target group that cannot be deleted' {
        $script:AsrGroupStuck.ExitCode | Should -Be 1
        $script:AsrGroupStuck.Output | Should -Match "\[ERROR\] Could not delete Site Recovery target resource group 'platform-skycraft-neu-asr-rg'"
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - instant-restore snapshot resource group (#184)' {

    It 'deletes the SkyCraft-owned snapshot group as a whole' {
        $script:Clean.Calls  | Should -Contain 'Remove-AzResourceGroup:platform-skycraft-swc-rpc1-rg'
        $script:Clean.Output | Should -Match 'Deleting snapshot resource group: platform-skycraft-swc-rpc1-rg'
    }

    It 'still clears the legacy AzureBackupRG_* group a pre-#184 policy left behind' {
        $script:Clean.Calls | Should -Contain 'Remove-AzResourceGroup:AzureBackupRG_swedencentral_1'
    }

    It 'counts a snapshot group it could not delete and exits 1' {
        $script:SnapshotRgStuck.ExitCode | Should -Be 1 -Because "a surviving snapshot group must not look like a clean cleanup; output was:`n$($script:SnapshotRgStuck.Output)"
        $script:SnapshotRgStuck.Output   | Should -Match "\[ERROR\] Could not delete snapshot resource group 'platform-skycraft-swc-rpc1-rg'"
        $script:SnapshotRgStuck.Output   | Should -Match 'Cleanup finished with 1 failure\(s\)'
    }

    It 'keeps the snapshot group while a VM is still protected' {
        # Deleting it under a live protected item lets the next backup recreate it untagged,
        # which Lab 1.3 denies - the failure #184 removed.
        $script:StillProtected.Calls    | Should -Not -Contain 'Remove-AzResourceGroup:platform-skycraft-swc-rpc1-rg'
        $script:StillProtected.Output   | Should -Match 'platform-skycraft-swc-rpc1-rg left in place - a VM may still be protected'
        $script:StillProtected.ExitCode | Should -Be 1
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - tooling version guard' {

    It 'warns before deleting anything when Az.RecoveryServices is older than 7.5.0' {
        $script:StaleModule.Output | Should -Match '\[WARNING\] Az\.RecoveryServices 7\.1\.0 is older than 7\.5\.0'
    }

    It 'diagnoses the stale module without blocking the teardown' {
        # A teardown that refuses to run over a warning strands billable resources.
        $script:StaleModule.ExitCode | Should -Be 0
        $script:StaleModule.Calls    | Should -Contain 'Remove-AzRecoveryServicesVault'
    }

    It 'reports the version and does not warn when Az.RecoveryServices is current' {
        $script:Clean.Output | Should -Match 'Az\.RecoveryServices version: 7\.7\.1'
        $script:Clean.Output | Should -Not -Match 'is older than'
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - a failed lookup is not "absent" (#238)' {

    It 'exits 1 when the vaults and the resource groups cannot be looked up, and deletes nothing' {
        $run = $script:TopLevelDenied
        $run.ExitCode | Should -Be 1 -Because "a vault that may still exist must not look like a clean cleanup; output was:`n$($run.Output)"
        $run.Output | Should -Match '\[ERROR\] Could not look up Backup Vault platform-skycraft-swc-bv'
        $run.Output | Should -Match '\[ERROR\] Could not look up Recovery Services Vault platform-skycraft-swc-rsv'
        $run.Output | Should -Match '\[ERROR\] Could not look up the resource groups in the subscription'
        $run.Output | Should -Match 'No Lab 5\.2 resources found, but 3 lookup\(s\) failed'
        $run.Output | Should -Not -Match 'No Lab 5\.2 resources found to delete'
        $run.Output | Should -Match 'Cleanup finished with 3 failure\(s\)'
        @($run.Calls | Where-Object { $_ -match '^(Remove|Disable)-' }) | Should -BeNullOrEmpty
    }

    It 'carries the Azure error into the [ERROR] line' {
        $script:TopLevelDenied.Output | Should -Match '\[ERROR\] Could not look up Backup Vault [^\r\n]*does not have authorization'
        $script:TopLevelDenied.Output | Should -Match '\[ERROR\] Could not look up Recovery Services Vault [^\r\n]*requests exceeded the limit'
    }

    It 'counts every failed lookup of a dependant' {
        $run = $script:DependantsFailed
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match '\[ERROR\] Could not look up the blob backup instances in platform-skycraft-swc-bv'
        $run.Output | Should -Match '\[ERROR\] Could not look up storage account prodskycraftswcsa'
        $run.Output | Should -Match '\[ERROR\] Could not look up the VM backup items in platform-skycraft-swc-rsv'
        $run.Output | Should -Match 'Cleanup finished with 3 failure\(s\)'
        $run.Calls  | Should -Not -Contain 'Remove-RoleAssignment'
        $run.Calls  | Should -Contain 'Remove-AzRecoveryServicesVault'
    }

    It 'keeps the Backup Vault when its backup instances or the storage account cannot be looked up' {
        # Deleting the vault takes its identity along, and the role assignments on the storage
        # account would be orphaned for good: a rerun finds no vault and exits 0.
        $script:DependantsFailed.Calls  | Should -Not -Contain 'Remove-AzDataProtectionBackupVault'
        $script:DependantsFailed.Output | Should -Match 'platform-skycraft-swc-bv left in place - its backup instances or role assignments could not be checked'
        $script:StorageDenied.ExitCode  | Should -Be 1 -Because "output was:`n$($script:StorageDenied.Output)"
        $script:StorageDenied.Output    | Should -Match 'Cleanup finished with 1 failure\(s\)'
        $script:StorageDenied.Calls     | Should -Not -Contain 'Remove-AzDataProtectionBackupVault'
        $script:StorageDenied.Output    | Should -Match 'platform-skycraft-swc-bv left in place'
    }

    It 'keeps the Backup Vault when a role assignment cannot be looked up' {
        $script:ListingDenied.Calls  | Should -Not -Contain 'Remove-AzDataProtectionBackupVault'
        $script:ListingDenied.Output | Should -Match 'platform-skycraft-swc-bv left in place'
    }

    It 'keeps the Backup Vault when a role assignment cannot be removed' {
        $run = $script:RoleStuck
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        ([regex]::Matches($run.Output, "\[ERROR\] Could not remove role assignment")).Count | Should -Be 2
        $run.Output | Should -Match 'Cleanup finished with 2 failure\(s\)'
        $run.Calls  | Should -Not -Contain 'Remove-AzDataProtectionBackupVault'
        $run.Output | Should -Match 'platform-skycraft-swc-bv left in place'
        $run.Calls  | Should -Contain 'Remove-AzRecoveryServicesVault'
    }

    It 'keeps the snapshot group when the VM backup items cannot be looked up' {
        # A VM that may still be protected is the case #184 keeps the group for.
        $script:DependantsFailed.Calls  | Should -Not -Contain 'Remove-AzResourceGroup:platform-skycraft-swc-rpc1-rg'
        $script:DependantsFailed.Output | Should -Match 'platform-skycraft-swc-rpc1-rg left in place - a VM may still be protected'
    }

    It 'keeps the restore point collection, and so its AzureBackupRG_* group, while a VM may still be protected' {
        foreach ($run in @($script:DependantsFailed, $script:VaultDenied, $script:StillProtected)) {
            $run.Calls  | Should -Not -Contain 'Remove-AzResource'
            $run.Calls  | Should -Not -Contain 'Remove-AzResourceGroup:AzureBackupRG_swedencentral_1'
            $run.Output | Should -Match 'AzureBackup_dev-skycraft-swc-auth-vm_7702140526018345310 left in place - a VM may still be protected'
            $run.Output | Should -Match 'AzureBackupRG_swedencentral_1 still holds 1 resource\(s\) - left in place'
        }
    }

    It 'keeps the snapshot group when the Recovery Services Vault cannot be looked up' {
        # Nothing is known about the vault's protected VMs, so the same rule holds.
        $run = $script:VaultDenied
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match 'Cleanup finished with 1 failure\(s\)'
        $run.Calls  | Should -Not -Contain 'Remove-AzRecoveryServicesVault'
        $run.Calls  | Should -Not -Contain 'Remove-AzResourceGroup:platform-skycraft-swc-rpc1-rg'
        $run.Output | Should -Match 'platform-skycraft-swc-rpc1-rg left in place - a VM may still be protected'
        $run.Calls  | Should -Contain 'Remove-AzDataProtectionBackupVault'
    }

    It 'does not delete an AzureBackupRG_* group it could not check for other resources' {
        # The defect at its worst: a failed re-check read as "empty", and the shared group was
        # deleted with whatever it still held.
        $run = $script:RecheckDenied
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match '\[ERROR\] Could not look up the resources left in AzureBackupRG_swedencentral_1'
        $run.Output | Should -Match 'Cleanup finished with 1 failure\(s\)'
        $run.Calls  | Should -Contain 'Remove-AzResource'
        $run.Calls  | Should -Not -Contain 'Remove-AzResourceGroup:AzureBackupRG_swedencentral_1'
        $run.Output | Should -Match 'AzureBackupRG_swedencentral_1 left in place - it could not be checked'
    }

    It 'leaves an AzureBackupRG_* group alone when its contents cannot be listed' {
        $run = $script:ListingDenied
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match '\[ERROR\] Could not look up the resources in AzureBackupRG_swedencentral_1'
        $run.Output | Should -Not -Match 'Azure Backup resource group: AzureBackupRG_swedencentral_1'
        $run.Calls  | Should -Not -Contain 'Remove-AzResource'
        $run.Calls  | Should -Not -Contain 'Remove-AzResourceGroup:AzureBackupRG_swedencentral_1'
    }

    It 'counts a role assignment it could not look up, and does not report it absent' {
        $run = $script:ListingDenied
        ([regex]::Matches($run.Output, '\[ERROR\] Could not look up role assignment')).Count | Should -Be 2
        $run.Output | Should -Not -Match 'Role assignment already absent'
        $run.Output | Should -Match 'Cleanup finished with 3 failure\(s\)'
        $run.Calls  | Should -Not -Contain 'Remove-RoleAssignment'
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - a resource reported as not found is absent (#238)' {

    It 'reports nothing to delete and exits 0 when the vaults are not found' {
        $run = $script:NotFound
        $run.ExitCode | Should -Be 0 -Because "a vault Azure reports as not found is gone; output was:`n$($run.Output)"
        $run.Output | Should -Match 'No Lab 5\.2 resources found to delete'
        $run.Output | Should -Not -Match '\[ERROR\]'
    }

    It 'skips dependants that are not found, without counting them' {
        $run = $script:DependantsNotFound
        $run.ExitCode | Should -Be 0 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Not -Match '\[ERROR\]'
        $run.Output | Should -Match 'Cleanup Complete'
        $run.Calls  | Should -Not -Contain 'Remove-AzDataProtectionBackupInstance'
        $run.Calls  | Should -Not -Contain 'Remove-RoleAssignment'
        $run.Calls  | Should -Contain 'Remove-AzDataProtectionBackupVault'
    }

    It 'reports an AzureBackupRG_* group that is gone by the re-check as already absent' {
        $script:DependantsNotFound.Output | Should -Match 'Azure Backup resource group already absent: AzureBackupRG_swedencentral_1'
        $script:DependantsNotFound.Calls  | Should -Not -Contain 'Remove-AzResourceGroup:AzureBackupRG_swedencentral_1'
    }

    It 'reports a role assignment that is not found as already absent' {
        $run = $script:RoleNotFound
        $run.ExitCode | Should -Be 0 -Because "output was:`n$($run.Output)"
        ([regex]::Matches($run.Output, 'Role assignment already absent')).Count | Should -Be 2
        $run.Calls | Should -Not -Contain 'Remove-RoleAssignment'
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - which lookup errors mean "not found" (#238)' {

    BeforeAll {
        # Lift the helpers with the parser: the script body never runs, so nothing is looked up.
        $parseError = $null
        $ast = [System.Management.Automation.Language.Parser]::ParseFile($script:ScriptPath, [ref]$null, [ref]$parseError)
        if ($parseError) { throw "Remove-LabResource.ps1 does not parse: $($parseError[0].Message)" }
        $script:LiftedName = @()
        foreach ($function in $ast.FindAll({ $args[0] -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $false)) {
            . ([scriptblock]::Create($function.Extent.Text))
            $script:LiftedName += $function.Name
        }

        # The shape of the SDK exceptions the Az getters raise: a message, plus the ARM error
        # code in Body and the HTTP status in Response (CloudException), or the status in Status
        # (Azure.Core's RequestFailedException).
        if (-not ('SkyCraftStubAzureException' -as [type])) {
            Add-Type -TypeDefinition @'
public class SkyCraftStubAzureException : System.Exception
{
    public SkyCraftStubAzureException(string message) : base(message) { }
    public object Body { get; set; }
    public object Response { get; set; }
    public int Status { get; set; }
    public object ResponseStatusCode { get; set; }
}
'@
        }

        function Get-LookupErrorFixture {
            param(
                [string]$Message = 'Operation failed.',
                [string]$ErrorId = 'StubError',
                [string]$Code,
                [object]$StatusCode,
                [int]$Status,
                [object]$ResponseStatusCode,
                [switch]$Wrapped
            )
            $exception = [SkyCraftStubAzureException]::new($Message)
            if ($Code) { $exception.Body = [pscustomobject]@{ Code = $Code } }
            if ($null -ne $StatusCode) { $exception.Response = [pscustomobject]@{ StatusCode = $StatusCode } }
            if ($Status) { $exception.Status = $Status }
            if ($null -ne $ResponseStatusCode) { $exception.ResponseStatusCode = $ResponseStatusCode }
            if ($Wrapped) { $exception = [System.Exception]::new('The lookup failed.', $exception) }
            [System.Management.Automation.ErrorRecord]::new($exception, $ErrorId, 'InvalidOperation', $null)
        }

        # What -ErrorAction Stop leaves of an error a generated cmdlet wrote without a usable error
        # id: ActionPreferenceStopException, its message the original one behind a fixed prefix.
        function Get-StopWrappedErrorFixture {
            param([string]$Message)
            $exception = [System.Management.Automation.ActionPreferenceStopException]::new(
                'The running command stopped because the preference variable "ErrorActionPreference" or common parameter is set to Stop: ' + $Message)
            [System.Management.Automation.ErrorRecord]::new($exception, '', 'OperationStopped', $null)
        }
    }

    It 'lifts Test-LabNotFoundError and Invoke-LabLookup out of the script' {
        $script:LiftedName | Should -Contain 'Test-LabNotFoundError'
        $script:LiftedName | Should -Contain 'Invoke-LabLookup'
    }

    It 'reads <Shape> as not found' -ForEach @(
        @{ Shape  = 'the ARM ResourceNotFound message (Get-AzStorageAccount, Get-AzRecoveryServicesVault)'
           Record = { Get-LookupErrorFixture -Message "The Resource 'Microsoft.Storage/storageAccounts/prodskycraftswcsa' under resource group 'prod-skycraft-swc-rg' was not found. For more details please go to https://aka.ms/ARMResourceNotFoundFix" } }
        @{ Shape  = 'the ARM ResourceGroupNotFound message (the group is gone too)'
           Record = { Get-LookupErrorFixture -Message "Resource group 'platform-skycraft-swc-rg' could not be found." } }
        @{ Shape  = 'an empty error body (invalid status code NotFound)'
           Record = { Get-LookupErrorFixture -Message "Operation returned an invalid status code 'NotFound'" } }
        @{ Shape  = 'the error id of a generated cmdlet (Get-AzDataProtectionBackupVault)'
           Record = { Get-LookupErrorFixture -ErrorId 'ResourceNotFound' } }
        @{ Shape  = 'the ARM error code in the exception body'
           Record = { Get-LookupErrorFixture -Code 'ResourceNotFound' } }
        @{ Shape  = 'a 404 HTTP status on the response'
           Record = { Get-LookupErrorFixture -StatusCode ([System.Net.HttpStatusCode]::NotFound) } }
        @{ Shape  = 'a 404 on a generated cmdlet RestException with no error body (ResponseStatusCode)'
           Record = { Get-LookupErrorFixture -ResponseStatusCode ([System.Net.HttpStatusCode]::NotFound) } }
        @{ Shape  = 'the -ErrorAction Stop wrapping of a generated cmdlet around a not-found, with no error id'
           Record = { Get-StopWrappedErrorFixture -Message "The Resource 'Microsoft.DataProtection/backupVaults/platform-skycraft-swc-bv' under resource group 'platform-skycraft-swc-rg' was not found. For more details please go to https://aka.ms/ARMResourceNotFoundFix" } }
        @{ Shape  = 'an Azure.Core 404 status'
           Record = { Get-LookupErrorFixture -Status 404 } }
        @{ Shape  = 'the Azure.Core message (Status 404 Not Found)'
           Record = { Get-LookupErrorFixture -Message "Service request failed.`nStatus: 404 (Not Found)" } }
        @{ Shape  = 'a not-found wrapped as the inner exception'
           Record = { Get-LookupErrorFixture -Code 'ResourceGroupNotFound' -Wrapped } }
    ) {
        Test-LabNotFoundError -ErrorRecord (& $Record) | Should -BeTrue
    }

    It 'reads <Shape> as a failed lookup' -ForEach @(
        @{ Shape  = 'a 403 AuthorizationFailed'
           Record = { Get-LookupErrorFixture -ErrorId 'AuthorizationFailed' -Code 'AuthorizationFailed' -StatusCode ([System.Net.HttpStatusCode]::Forbidden) -Message "The client 'stub' does not have authorization to perform action 'Microsoft.RecoveryServices/vaults/read' over scope '/subscriptions/0' or the scope is invalid." } }
        @{ Shape  = 'a 429 throttling response'
           Record = { Get-LookupErrorFixture -ErrorId 'TooManyRequests' -Status 429 -Message "Number of 'read' requests for subscription '0' actor 'stub' exceeded. Please try again after '17' seconds." } }
        @{ Shape  = 'a 403 on a generated cmdlet RestException (ResponseStatusCode)'
           Record = { Get-LookupErrorFixture -ResponseStatusCode ([System.Net.HttpStatusCode]::Forbidden) } }
        @{ Shape  = 'the -ErrorAction Stop wrapping of a generated cmdlet around a 403, with no error id'
           Record = { Get-StopWrappedErrorFixture -Message "The client 'stub' with object id '0' does not have authorization to perform action 'Microsoft.DataProtection/backupVaults/read' over scope '/subscriptions/0' or the scope is invalid." } }
        @{ Shape  = 'a transient transport error'
           Record = { Get-LookupErrorFixture -Message 'An error occurred while sending the request.' } }
        @{ Shape  = 'a missing subscription, although ARM answers it with 404'
           Record = { Get-LookupErrorFixture -Code 'SubscriptionNotFound' -StatusCode ([System.Net.HttpStatusCode]::NotFound) -Message "The subscription '00000000-0000-0000-0000-000000000000' could not be found." } }
    ) {
        Test-LabNotFoundError -ErrorRecord (& $Record) | Should -BeFalse
    }

    Context 'Invoke-LabLookup' {

        BeforeEach { $script:cleanupFailures = 0 }

        It 'returns what a lookup found' {
            $result = Invoke-LabLookup -Target 'stub' -Lookup { 'first'; 'second' }
            $result.Value    | Should -Be @('first', 'second')
            $result.Failed   | Should -BeFalse
            $result.NotFound | Should -BeFalse
            $script:cleanupFailures | Should -Be 0
        }

        It 'reads a lookup that succeeds and finds nothing as absent, without counting it' {
            $result = Invoke-LabLookup -Target 'stub' -Lookup { }
            @($result.Value).Count | Should -Be 0
            $result.NotFound | Should -BeFalse
            $result.Failed   | Should -BeFalse
            $script:cleanupFailures | Should -Be 0
        }

        It 'reads a not-found error as absent, without counting it' {
            $result = Invoke-LabLookup -Target 'stub' -Lookup {
                Write-Error -ErrorId 'ResourceNotFound' -ErrorAction Stop -Message "The Resource 'Microsoft.DataProtection/backupVaults/platform-skycraft-swc-bv' under resource group 'platform-skycraft-swc-rg' was not found."
            }
            $result.NotFound | Should -BeTrue
            $result.Failed   | Should -BeFalse
            $script:cleanupFailures | Should -Be 0
        }

        It 'counts any other error as a failed lookup' {
            $result = Invoke-LabLookup -Target 'stub' -Lookup {
                Write-Error -ErrorId 'AuthorizationFailed' -ErrorAction Stop -Message "The client 'stub' does not have authorization to perform action 'read'."
            } 6>$null
            $result.Failed   | Should -BeTrue
            $result.NotFound | Should -BeFalse
            @($result.Value).Count | Should -Be 0
            $script:cleanupFailures | Should -Be 1
        }
    }
}

Describe 'Lab 5.2 Remove-LabResource.ps1 - under Lab 1.3''s delete lock (#372)' {

    It 'runs every lock scenario against the stub' {
        foreach ($run in @($script:Locked, $script:LockedFail, $script:LockUnreadable)) {
            $run.Refused | Should -BeFalse -Because "the harness must never fall through to the real Az commands (exit $($run.ExitCode)): $($run.Output)"
        }
    }

    It 'lifts the lock before the deletes, puts it back as it was after them, and exits 0' {
        $run = $script:Locked
        $run.ExitCode | Should -Be 0 -Because "the lock is no longer in the way; output was:`n$($run.Output)"
        $calls = @($run.Calls)
        $lift = [array]::IndexOf($calls, 'Lock:DELETE:platform-skycraft-swc-rg')
        $lift | Should -BeGreaterOrEqual 0 -Because 'the lock must be lifted'
        [array]::IndexOf($calls, 'Remove-AzRecoveryServicesVault') | Should -BeGreaterThan $lift
        [array]::IndexOf($calls, 'Lock:PUT:platform-skycraft-swc-rg') | Should -BeGreaterThan ([array]::IndexOf($calls, 'Remove-AzRecoveryServicesVault'))
        $calls | Should -Contain 'Lock:PUT-BODY:platform-skycraft-swc-rg:{"properties":{"level":"CanNotDelete","notes":"Cannot delete resource or child resources."}}'
        $calls | Should -Contain 'Start-Sleep:45'
    }

    It 'puts the lock back after a delete that failed, and exits 1' {
        $run = $script:LockedFail
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        $calls = @($run.Calls)
        [array]::IndexOf($calls, 'Remove-AzRecoveryServicesVault') | Should -BeGreaterOrEqual 0
        [array]::IndexOf($calls, 'Lock:PUT:platform-skycraft-swc-rg') | Should -BeGreaterThan ([array]::IndexOf($calls, 'Remove-AzRecoveryServicesVault'))
    }

    It 'deletes nothing in the group and exits 1 when the lock cannot be read' {
        $run = $script:LockUnreadable
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match "\[ERROR\] Could not read Lab 1\.3's lock 'lock-no-delete-[a-z]+' on 'platform-skycraft-swc-rg'"
        $run.Calls | Should -Not -Contain 'Remove-AzRecoveryServicesVault'
        $run.Calls | Should -Not -Contain 'Lock:DELETE:platform-skycraft-swc-rg'
    }
}


Describe 'Lab 5.2 Remove-LabResource.ps1 - outstanding SAS on the disk restore points (#366)' {

    It 'ends the SAS on every disk restore point of the snapshot group before deleting the group' {
        $revokes = @($script:SasRevoked.Calls | Where-Object { $_ -like 'DiskRestorePoint:endGetAccess:platform-skycraft-swc-rpc1-rg/*' })
        $revokes.Count | Should -Be 4 -Because 'two restore points of two disks each'
        $revokes | Should -Contain 'DiskRestorePoint:endGetAccess:platform-skycraft-swc-rpc1-rg/AzureBackup_dev-skycraft-swc-auth-vm_1/rp-2/datadisk0'
        $firstRevoke = [array]::IndexOf($script:SasRevoked.Calls, $revokes[0])
        $delete      = [array]::IndexOf($script:SasRevoked.Calls, 'Remove-AzResourceGroup:platform-skycraft-swc-rpc1-rg')
        $delete | Should -BeGreaterThan $firstRevoke -Because 'the delete must come after the revoke'
        $script:SasRevoked.ExitCode | Should -Be 0 -Because "output was:`n$($script:SasRevoked.Output)"
        $script:SasRevoked.Output   | Should -Match 'Ended the shared access on 4 disk restore point'
    }

    It 'ends the SAS under an orphaned restore point collection before deleting it' {
        $script:SasRevoked.Calls | Should -Contain 'DiskRestorePoint:endGetAccess:AzureBackupRG_swedencentral_1/AzureBackup_dev-skycraft-swc-auth-vm_7702140526018345310/rp-1/osdisk'
        $script:SasRevoked.Calls | Should -Contain 'Remove-AzResource'
        $script:SasRevoked.Calls | Should -Contain 'Remove-AzResourceGroup:AzureBackupRG_swedencentral_1'
    }

    It 'retries a delete that still reports an outstanding SAS after the revoke, then succeeds' {
        $script:SasSlow.ExitCode | Should -Be 0 -Because "output was:`n$($script:SasSlow.Output)"
        @($script:SasSlow.Calls | Where-Object { $_ -eq 'Remove-AzResourceGroup:attempt:platform-skycraft-swc-rpc1-rg' }).Count | Should -Be 2
        $script:SasSlow.Calls  | Should -Contain 'Start-Sleep:30'
        $script:SasSlow.Output | Should -Match 'trying again in 30 seconds'
    }

    It 'gives up after four attempts, exits 1 and names the SAS, not a lock' {
        $script:SasStuck.ExitCode | Should -Be 1 -Because "output was:`n$($script:SasStuck.Output)"
        @($script:SasStuck.Calls | Where-Object { $_ -eq 'Remove-AzResourceGroup:attempt:platform-skycraft-swc-rpc1-rg' }).Count | Should -Be 4
        $script:SasStuck.Calls  | Should -Not -Contain 'Remove-AzResourceGroup:platform-skycraft-swc-rpc1-rg'
        $script:SasStuck.Output | Should -Match "\[ERROR\] Could not delete snapshot resource group 'platform-skycraft-swc-rpc1-rg'.*EndGetAccess"
        $script:SasStuck.Output | Should -Match 'still holds a shared access signature'
        $script:SasStuck.Output | Should -Not -Match 'lock on the group'
    }

    It 'notes a revoke that failed, still tries the delete, and counts the delete when it fails too' {
        $script:SasRevokeFails.Output   | Should -Match '\[INFO\] Could not end the shared access'
        $script:SasRevokeFails.Calls    | Should -Not -Contain 'Remove-AzResourceGroup:platform-skycraft-swc-rpc1-rg'
        $script:SasRevokeFails.ExitCode | Should -Be 1
    }

    It 'does not count a failed listing when the delete then succeeds' {
        $script:SasListDenied.Output   | Should -Match '\[INFO\] Could not end the shared access'
        $script:SasListDenied.Calls    | Should -Contain 'Remove-AzResourceGroup:platform-skycraft-swc-rpc1-rg'
        $script:SasListDenied.ExitCode | Should -Be 0 -Because "output was:`n$($script:SasListDenied.Output)"
    }

    It 'does not call the disk restore point API when no snapshot group or collection exists' {
        @($script:Nothing.Calls | Where-Object { $_ -like 'DiskRestorePoint:*' }).Count | Should -Be 0
    }

    It 'does not blame a lock for a failure that has no lock in it' {
        $script:SnapshotRgStuck.Output | Should -Not -Match 'lock on the group'
    }
}
