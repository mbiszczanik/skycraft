<#
.SYNOPSIS
    Pester 5 tests: the Lab 5.2 validator's Backup vault soft delete, Key Vault role, blob policy
    and alert processing rule checks, and what they say.

.DESCRIPTION
    Regression cover for issue #355 (decision on #366). Test-Lab.ps1 requires the Backup vault's
    soft delete to be Off, a lab-friction override the Bicep sets. A Backup vault created in the
    Portal is AlwaysOn ("secure by default", in preview for Backup vaults in Sweden Central), and
    AlwaysOn cannot be turned off, so the lab creates the vault with Az PowerShell or the Bicep.
    The check stays strict while the option exists, and says what to do when it fails. These
    tests run the real Test-Lab.ps1 in a child pwsh against a generated stub of the Az commands
    it calls, and assert that:

      1. A vault with soft delete Off passes the check.
      2. An AlwaysOn vault fails it, and the line says the state cannot be turned off and that
         the vault has to be recreated with Az PowerShell or the Bicep, naming both.
      3. A vault with soft delete On fails it, and the line names the state and the command that
         turns it off.
      4. The Backup Management Service app's Key Vault Administrator role on dev-skycraft-swc-kv
         (issue #368) passes when held, fails when missing, and fails with the Graph sign-in hint
         when the app cannot be looked up.
      5. The blob policy passes without a vaulted rule and fails with one (issue #306).
      6. The alert processing rule passes as Apply action group with skycraft-ops-ag on Sev0 and
         the vault, fails as Suppress notifications, and fails when missing (issue #366).
      7. When ARM refuses the raw reads (AuthorizationFailed), the RSV tag and soft delete, Backup
         vault and blob policy checks fail and print that error, and the script exits 1 (#452).
      8. The Site Recovery target (issue #366) passes with a tagged North Europe group, a vault and
         a Protected, Normal replication item of the world VM; fails an untagged or missing group,
         an item still replicating, an unhealthy item, and a lookup that throws.

    Only these resources are modelled; every other lookup returns nothing, so the other checks
    fail and are not asserted here. No subscription is needed, and none is used:
    tests/Support/LabScriptStub.psm1 (issue #112) imports the real modules first, the stub last,
    and aborts the child with exit 99 unless every stubbed command resolves to the stub.

.EXAMPLE
    Invoke-Pester -Path .\Test-Lab.Tests.ps1

.NOTES
    Project: SkyCraft
    Lab: 5.2 - Business Continuity & Disaster Recovery
    Issue: #355, #366, #368, #306
#>

#Requires -Version 7.0
#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

BeforeAll {
    Import-Module (Join-Path $PSScriptRoot '..' '..' '..' 'tests' 'Support' 'LabScriptStub.psm1') -Force

    $script:ScriptPath     = (Resolve-Path (Join-Path $PSScriptRoot '..' 'scripts' 'Test-Lab.ps1')).Path
    $script:StubModuleName = 'SkyCraftLab52ValidatorStub'
    # Exactly the script's '#Requires -Modules' line.
    $script:RequiredModules = @('Az.Accounts', 'Az.Resources', 'Az.RecoveryServices', 'Az.DataProtection', 'Az.Storage', 'Az.Compute')

    $script:StubCommands = @(
        'Get-AzContext'
        'Get-AzRecoveryServicesVault'
        'Set-AzRecoveryServicesAsrVaultContext'
        'Get-AzRecoveryServicesAsrFabric'
        'Get-AzRecoveryServicesAsrProtectionContainer'
        'Get-AzRecoveryServicesAsrReplicationProtectedItem'
        'Get-AzRecoveryServicesBackupProperty'
        'Get-AzRecoveryServicesVaultProperty'
        'Get-AzRecoveryServicesBackupProtectionPolicy'
        'Get-AzRecoveryServicesBackupItem'
        'Get-AzRecoveryServicesBackupJob'
        'Get-AzRecoveryServicesBackupJobDetail'
        'Get-AzResource'
        'Get-AzResourceGroup'
        'Get-AzResourceLock'
        'Get-AzVM'
        'Get-AzVMDiskEncryptionStatus'
        'Get-AzDataProtectionBackupVault'
        'Get-AzDataProtectionBackupPolicy'
        'Get-AzDataProtectionBackupInstance'
        'Get-AzStorageAccount'
        'Get-AzDiagnosticSetting'
        'Get-AzADServicePrincipal'
        'Invoke-AzRestMethod'
    )

    #   SKYCRAFT_STUB_BVSOFTDELETE   the Backup vault's softDeleteSettings.state: 'Off' (Az
    #                                PowerShell or Bicep), 'AlwaysOn' (the Portal), or 'On'
    #   SKYCRAFT_STUB_ARM            'denied': the Recovery Services vault exists and every
    #                                Get-AzResource read throws AuthorizationFailed
    #   SKYCRAFT_STUB_KVNAME         the key vault's name, when Lab 3.2 created it under another one
    #   SKYCRAFT_STUB_KVROLE         'held': the app holds Key Vault Administrator on the vault;
    #                                'missing'; 'graphfail': the app lookup throws
    #   SKYCRAFT_STUB_BLOBPOLICY     'operational' (the script's), 'vaulted' (the Portal's), 'none'
    #   SKYCRAFT_STUB_APR            'apply', 'suppress' (the Portal's default Rule type), 'none'
    #   SKYCRAFT_STUB_ASR            'protected' (tagged group, vault, Protected and Normal),
    #                                'initial' (still replicating), 'unhealthy' (Protected, health
    #                                Critical), 'untagged' (group without Owner), 'nogroup',
    #                                'lookupfail' (the replication lookup throws), 'novm' (the world
    #                                VM is not deployed: the group checks still run)
    $script:StubBody = @'
$script:Sub = '/subscriptions/00000000-0000-0000-0000-000000000000'
$script:BvId = "$script:Sub/resourceGroups/platform-skycraft-swc-rg/providers/Microsoft.DataProtection/backupVaults/platform-skycraft-swc-bv"
$script:RsvId = "$script:Sub/resourceGroups/platform-skycraft-swc-rg/providers/Microsoft.RecoveryServices/vaults/platform-skycraft-swc-rsv"
$script:KvName = if ($env:SKYCRAFT_STUB_KVNAME) { $env:SKYCRAFT_STUB_KVNAME } else { 'dev-skycraft-swc-kv' }
$script:KvId = "$script:Sub/resourceGroups/dev-skycraft-swc-rg/providers/Microsoft.KeyVault/vaults/$script:KvName"
$script:AprId = "$script:Sub/resourceGroups/platform-skycraft-swc-rg/providers/Microsoft.AlertsManagement/actionRules/skycraft-backup-critical-apr"
$script:AgId = "$script:Sub/resourceGroups/platform-skycraft-swc-rg/providers/microsoft.insights/actionGroups/skycraft-ops-ag"
$script:BackupSp = '22222222-2222-2222-2222-222222222222'

function Get-AzContext {
    [CmdletBinding()]
    param()
    [pscustomobject]@{
        Account      = [pscustomobject]@{ Id = 'stub-account' }
        Subscription = [pscustomobject]@{ Id = '00000000-0000-0000-0000-000000000000' }
    }
}

function Get-AzDataProtectionBackupVault {
    [CmdletBinding()]
    param([string]$ResourceGroupName, [string]$VaultName, [Parameter(ValueFromRemainingArguments)]$Rest)
    [pscustomobject]@{ Name = $VaultName; Id = $script:BvId; Location = 'swedencentral' }
}

function Get-AzRecoveryServicesVault {
    [CmdletBinding()]
    param([string]$ResourceGroupName, [string]$Name, [Parameter(ValueFromRemainingArguments)]$Rest)
    if ($ResourceGroupName -eq 'platform-skycraft-neu-asr-rg') {
        if ($env:SKYCRAFT_STUB_ASR -eq 'nogroup') { return }
        return [pscustomobject]@{ Name = 'platform-skycraft-neu-asr-rsv'; ID = "$script:Sub/resourceGroups/platform-skycraft-neu-asr-rg/providers/Microsoft.RecoveryServices/vaults/platform-skycraft-neu-asr-rsv"; Location = 'northeurope' }
    }
    [pscustomobject]@{ Name = 'platform-skycraft-swc-rsv'; ID = $script:RsvId; Location = 'swedencentral' }
}

function Get-AzResourceGroup {
    [CmdletBinding()]
    param([string]$Name, [Parameter(ValueFromRemainingArguments)]$Rest)
    if ($Name -ne 'platform-skycraft-neu-asr-rg' -or $env:SKYCRAFT_STUB_ASR -in @('nogroup', '')) { return }
    $tags = @{ Project = 'SkyCraft'; Environment = 'Platform'; CostCenter = 'MSDN'; Owner = 'stub-owner' }
    if ($env:SKYCRAFT_STUB_ASR -eq 'untagged') { $tags.Remove('Owner') }
    [pscustomobject]@{ ResourceGroupName = $Name; Location = 'northeurope'; Tags = $tags }
}

function Set-AzRecoveryServicesAsrVaultContext { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }

function Get-AzRecoveryServicesAsrFabric {
    [CmdletBinding()]
    param([Parameter(ValueFromRemainingArguments)]$Rest)
    if ($env:SKYCRAFT_STUB_ASR -eq 'lookupfail') { throw 'The server returned a throttling error (429).' }
    [pscustomobject]@{ Name = 'asr-a2a-swedencentral' }
}

function Get-AzRecoveryServicesAsrProtectionContainer {
    [CmdletBinding()]
    param([Parameter(ValueFromRemainingArguments)]$Rest)
    [pscustomobject]@{ Name = 'asr-a2a-swc-container' }
}

function Get-AzRecoveryServicesAsrReplicationProtectedItem {
    [CmdletBinding()]
    param([Parameter(ValueFromRemainingArguments)]$Rest)
    $state = if ($env:SKYCRAFT_STUB_ASR -eq 'initial') { 'InitialReplicationInProgress' } else { 'Protected' }
    $health = if ($env:SKYCRAFT_STUB_ASR -eq 'unhealthy') { 'Critical' } else { 'Normal' }
    [pscustomobject]@{ FriendlyName = 'dev-skycraft-swc-world-vm'; ProtectionState = $state; ReplicationHealth = $health }
}

function Get-AzVM {
    [CmdletBinding()]
    param([string]$Name, [Parameter(ValueFromRemainingArguments)]$Rest)
    if ($Name -eq 'dev-skycraft-swc-world-vm' -and $env:SKYCRAFT_STUB_ASR -eq 'novm') { return }
    [pscustomobject]@{ Name = $Name; SecurityProfile = $(if ($env:SKYCRAFT_STUB_ADE -eq 'athost') { [pscustomobject]@{ EncryptionAtHost = $true } }) }
}

# The auth VM's disk encryption: SKYCRAFT_STUB_ADE 'encrypted' (default), 'none' (plainly not encrypted),
# 'progress' (EncryptionInProgress), 'unreadable' (the lookup throws) or 'athost' (encryption at host; the lookup throws).
function Get-AzVMDiskEncryptionStatus {
    [CmdletBinding()]
    param([string]$ResourceGroupName, [string]$VMName)
    switch ($env:SKYCRAFT_STUB_ADE) {
        'none'       { [pscustomobject]@{ OsVolumeEncrypted = 'NotEncrypted'; DataVolumesEncrypted = 'NotMounted' } }
        'progress'   { [pscustomobject]@{ OsVolumeEncrypted = 'EncryptionInProgress'; DataVolumesEncrypted = 'NotMounted' } }
        { $_ -in 'unreadable', 'athost' } { throw 'stub lookup failure: disk encryption status' }
        default      { [pscustomobject]@{ OsVolumeEncrypted = 'Encrypted'; DataVolumesEncrypted = 'NotMounted' } }
    }
}

function Get-AzADServicePrincipal {
    [CmdletBinding()]
    param([string]$ApplicationId, [Parameter(ValueFromRemainingArguments)]$Rest)
    if ($env:SKYCRAFT_STUB_KVROLE -eq 'graphfail') {
        throw 'Authentication failed against resource MicrosoftGraphEndpointResourceId. User interaction is required.'
    }
    if ($ApplicationId -ne '262044b1-e2ce-469f-a196-69ab7ada62d3') { return }
    [pscustomobject]@{ Id = $script:BackupSp; AppId = $ApplicationId; DisplayName = 'Backup Management Service' }
}

function Get-StubRoleAssignment {
    [CmdletBinding()]
    param([string]$Scope, [string]$PrincipalId)
    if ($env:SKYCRAFT_STUB_KVROLE -ne 'held') { return }
    [pscustomobject]@{ Name = 'kv-admin'; Scope = $script:KvId; PrincipalId = $script:BackupSp; RoleDefinitionId = '00482a5a-887f-4fb3-b363-3b7fe8e74483'; PrincipalType = 'ServicePrincipal' }
}

function Get-AzResource {
    [CmdletBinding()]
    param([string]$ResourceId, [switch]$ExpandProperties, [string]$ApiVersion, [Parameter(ValueFromRemainingArguments)]$Rest)
    if ($env:SKYCRAFT_STUB_ARM -eq 'denied') {
        throw "AuthorizationFailed: The client does not have authorization to perform action 'read' over scope '$ResourceId'."
    }
    if ($ResourceId -eq $script:KvId) { return [pscustomobject]@{ ResourceId = $script:KvId } }
    if ($ResourceId -eq "$script:BvId/backupPolicies/SkyCraft-Blob-Policy") {
        $operational = [pscustomobject]@{
            name = 'Default'; objectType = 'AzureRetentionRule'; isDefault = $true
            lifecycles = @([pscustomobject]@{
                    deleteAfter     = [pscustomobject]@{ duration = 'P30D'; objectType = 'AbsoluteDeleteOption' }
                    sourceDataStore = [pscustomobject]@{ dataStoreType = 'OperationalStore'; objectType = 'DataStoreInfoBase' }
                })
        }
        switch ($env:SKYCRAFT_STUB_BLOBPOLICY) {
            'operational' {
                return [pscustomobject]@{ Properties = [pscustomobject]@{ datasourceTypes = @('Microsoft.Storage/storageAccounts/blobServices'); policyRules = @($operational) } }
            }
            'vaulted' {
                $rules = @(
                    [pscustomobject]@{ name = 'BackupDaily'; objectType = 'AzureBackupRule'; dataStore = [pscustomobject]@{ dataStoreType = 'VaultStore' } }
                    [pscustomobject]@{
                        name = 'Default'; objectType = 'AzureRetentionRule'; isDefault = $true
                        lifecycles = @([pscustomobject]@{
                                deleteAfter     = [pscustomobject]@{ duration = 'P90D' }
                                sourceDataStore = [pscustomobject]@{ dataStoreType = 'VaultStore' }
                            })
                    }
                    $operational
                )
                return [pscustomobject]@{ Properties = [pscustomobject]@{ datasourceTypes = @('Microsoft.Storage/storageAccounts/blobServices'); policyRules = $rules } }
            }
        }
        return
    }
    if ($ResourceId -eq $script:AprId) {
        $action = switch ($env:SKYCRAFT_STUB_APR) {
            'apply'    { [pscustomobject]@{ actionType = 'AddActionGroups'; actionGroupIds = @($script:AgId) } }
            'suppress' { [pscustomobject]@{ actionType = 'RemoveAllActionGroups' } }
            default    { $null }
        }
        if (-not $action) { return }
        return [pscustomobject]@{
            ResourceId = $script:AprId
            Properties = [pscustomobject]@{
                enabled    = $true
                scopes     = @($script:RsvId)
                actions    = @($action)
                conditions = @([pscustomobject]@{ field = 'Severity'; operator = 'Equals'; values = @('Sev0') })
            }
        }
    }
    if ($ResourceId -ne $script:BvId) { return }
    [pscustomobject]@{
        ResourceId = $ResourceId
        Identity   = [pscustomobject]@{ Type = 'SystemAssigned'; PrincipalId = '11111111-1111-1111-1111-111111111111' }
        Tags       = @{ Project = 'SkyCraft'; Environment = 'Platform'; CostCenter = 'MSDN' }
        Properties = [pscustomobject]@{
            storageSettings  = @([pscustomobject]@{ datastoreType = 'VaultStore'; type = 'LocallyRedundant' })
            securitySettings = [pscustomobject]@{
                softDeleteSettings = [pscustomobject]@{ state = $env:SKYCRAFT_STUB_BVSOFTDELETE; retentionDurationInDays = 14 }
            }
        }
    }
}

# Everything else in the lab is absent: these return nothing.
function Get-AzRecoveryServicesBackupProperty { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function Get-AzRecoveryServicesVaultProperty { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function Get-AzRecoveryServicesBackupProtectionPolicy { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function Get-AzRecoveryServicesBackupItem { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function Get-AzRecoveryServicesBackupJob { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function Get-AzRecoveryServicesBackupJobDetail { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function Get-AzResourceLock { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function Get-AzDataProtectionBackupPolicy { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function Get-AzStorageAccount {
    [CmdletBinding()]
    param([string]$ResourceGroupName, [string]$Name, [Parameter(ValueFromRemainingArguments)]$Rest)
    [pscustomobject]@{ Name = $Name; Id = '/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/prod-skycraft-swc-rg/providers/Microsoft.Storage/storageAccounts/prodskycraftswcsa' }
}
# SKYCRAFT_STUB_BLOBINSTANCE: 'ok', 'protectionerror', 'provisioningfailed', 'nostate' or 'none' (no instance);
# 'configuring' / 'creating' report an in-progress state on the 2nd and 3rd call (the 1st is the
# exists check) and settle on the 4th; 'stuck' / 'failedconfiguring' never settle.
$script:InstanceCalls = 0
function Get-AzDataProtectionBackupInstance {
    [CmdletBinding()]
    param([string]$ResourceGroupName, [string]$VaultName, [Parameter(ValueFromRemainingArguments)]$Rest)
    $mode = $env:SKYCRAFT_STUB_BLOBINSTANCE
    if (-not $mode -or $mode -eq 'none') { return }
    $script:InstanceCalls++
    $inProgress = $script:InstanceCalls -ge 2 -and $script:InstanceCalls -le 3
    $protectionState = switch ($mode) {
        'protectionerror' { 'ProtectionError' }
        'nostate' { $null }
        'configuring' { if ($inProgress) { 'ConfiguringProtection' } else { 'ProtectionConfigured' } }
        'stuck' { if ($script:InstanceCalls -ge 2) { 'ConfiguringProtection' } else { 'ProtectionConfigured' } }
        'failedconfiguring' { if ($script:InstanceCalls -ge 2) { 'ConfiguringProtection' } else { 'ProtectionConfigured' } }
        default { 'ProtectionConfigured' }
    }
    $provisioningState = switch ($mode) {
        'provisioningfailed' { 'Failed' }
        'nostate' { $null }
        'creating' { if ($inProgress) { 'Creating' } else { 'Succeeded' } }
        'failedconfiguring' { if ($script:InstanceCalls -ge 3) { 'Failed' } else { 'Succeeded' } }
        default { 'Succeeded' }
    }
    [pscustomobject]@{
        Name     = 'prodskycraftswcsa-instance'
        Property = [pscustomobject]@{
            DataSourceInfo         = [pscustomobject]@{ ResourceId = '/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/prod-skycraft-swc-rg/providers/Microsoft.Storage/storageAccounts/prodskycraftswcsa' }
            CurrentProtectionState = $protectionState
            ProvisioningState      = $provisioningState
        }
    }
}
function Get-AzDiagnosticSetting { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
'@

    function Invoke-ValidatorScript {
        param(
            [pscustomobject]$Stub,
            [ValidateSet('Off', 'AlwaysOn', 'On')]
            [string]$SoftDelete,
            [ValidateSet('', 'denied')]
            [string]$Arm = '',
            [string]$BlobInstance = 'none',
            [string[]]$ArgumentList = @('-ProtectionTimeoutSeconds', '60', '-ProtectionPollSeconds', '0'),
            [ValidateSet('held', 'missing', 'graphfail')]
            [string]$KeyVaultRole = 'held',
            [ValidateSet('operational', 'vaulted', 'none')]
            [string]$BlobPolicy = 'operational',
            [ValidateSet('apply', 'suppress', 'none')]
            [string]$AlertRule = 'apply',
            [string]$KeyVaultName,
            [ValidateSet('protected', 'initial', 'unhealthy', 'untagged', 'nogroup', 'lookupfail', 'novm')]
            [string]$Asr = 'protected',
            [ValidateSet('encrypted', 'none', 'progress', 'unreadable', 'athost')]
            [string]$Ade = 'encrypted'
        )
        $arguments = @($ArgumentList) + $(if ($KeyVaultName) { '-KeyVaultName', $KeyVaultName })
        $run = Invoke-LabScriptWithStub -Stub $Stub -ScriptPath $script:ScriptPath -ArgumentList $arguments -Environment @{
            SKYCRAFT_STUB_KVNAME       = $KeyVaultName
            SKYCRAFT_STUB_BVSOFTDELETE = $SoftDelete
            SKYCRAFT_STUB_ARM          = $Arm
            SKYCRAFT_STUB_BLOBINSTANCE = $BlobInstance
            SKYCRAFT_STUB_KVROLE       = $KeyVaultRole
            SKYCRAFT_STUB_BLOBPOLICY   = $BlobPolicy
            SKYCRAFT_STUB_APR          = $AlertRule
            SKYCRAFT_STUB_ASR          = $Asr
            SKYCRAFT_STUB_ADE          = $Ade
        }
        return [pscustomobject]@{
            ExitCode = $run.ExitCode
            Refused  = $run.Refused
            Output   = $run.Output
            # The one line under test.
            Line     = ($run.Output -split '\r?\n' | Where-Object { $_ -match 'Testing: Backup Vault soft delete' }) -join "`n"
            Lines    = @($run.Output -split '\r?\n')
        }
    }

    # The line of one check, by the start of its label.
    function Get-CheckLine {
        param([pscustomobject]$Run, [string]$Label)
        ($Run.Lines | Where-Object { $_ -like "*Testing: $Label*" }) -join "`n"
    }

    $script:Stub    = Initialize-LabScriptStub -Name $script:StubModuleName -Command $script:StubCommands `
        -Body ($script:StubBody + (Get-LabArmRoleAssignmentStub)) -RequiredModule $script:RequiredModules
    $script:StubDir = $script:Stub.Directory

    # One child process per run; each run also carries one state of the other checks.
    $script:ScriptedVault = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off'
    $script:PortalVault   = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'AlwaysOn' -KeyVaultRole 'missing' -BlobPolicy 'vaulted' -AlertRule 'suppress' -Asr 'untagged'
    $script:OnVault       = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'On' -KeyVaultRole 'graphfail' -BlobPolicy 'none' -AlertRule 'none' -Asr 'nogroup'
    $script:UniqueVault   = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -KeyVaultName 'dev-skycraft-swc-kv-ab'
    $script:NoAde         = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -KeyVaultRole 'missing' -Ade 'none'
    $script:AdeProgress   = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -KeyVaultRole 'missing' -Ade 'progress'
    $script:AdeUnreadable = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -KeyVaultRole 'missing' -Ade 'unreadable'
    $script:AtHost        = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -KeyVaultRole 'missing' -Ade 'athost'
    $script:Denied        = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -Arm 'denied'
    $script:BlobOk        = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -BlobInstance 'ok'
    $script:BlobProtErr   = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -BlobInstance 'protectionerror'
    $script:BlobProvFail  = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -BlobInstance 'provisioningfailed'
    $script:BlobNoState   = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -BlobInstance 'nostate'
    $script:BlobNone      = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -BlobInstance 'none'
    $script:BlobConfiguring = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -BlobInstance 'configuring'
    $script:BlobCreating  = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -BlobInstance 'creating'
    $script:BlobStuck     = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -BlobInstance 'stuck' `
        -ArgumentList @('-ProtectionTimeoutSeconds', '2', '-ProtectionPollSeconds', '1')
    # A long window: a terminal state that waited would run to the timeout.
    $script:BlobFailedWhileConfiguring = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -BlobInstance 'failedconfiguring' `
        -ArgumentList @('-ProtectionTimeoutSeconds', '60', '-ProtectionPollSeconds', '1')
    $script:BlobFailedAtOnce = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -BlobInstance 'provisioningfailed' `
        -ArgumentList @('-ProtectionTimeoutSeconds', '60', '-ProtectionPollSeconds', '1')
    $script:AsrInitial    = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -Asr 'initial'
    $script:AsrUnhealthy  = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -Asr 'unhealthy'
    $script:AsrLookupFail = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -Asr 'lookupfail'
    $script:AsrNoVm       = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -Asr 'novm'
    # Replication still running, and the run was told not to wait for it (#543).
    $script:AsrSkipped    = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -Asr 'initial' -ArgumentList @('-SkipSiteRecovery')
    $script:AsrSkippedNoGroup = Invoke-ValidatorScript -Stub $script:Stub -SoftDelete 'Off' -Asr 'nogroup' -ArgumentList @('-SkipSiteRecovery')
    $script:AllRuns       = @($script:AtHost, $script:ScriptedVault, $script:PortalVault, $script:OnVault, $script:UniqueVault, $script:Denied, $script:BlobOk,
        $script:BlobProtErr, $script:BlobProvFail, $script:BlobNoState, $script:BlobNone,
        $script:BlobConfiguring, $script:BlobCreating, $script:BlobStuck, $script:BlobFailedWhileConfiguring, $script:BlobFailedAtOnce,
        $script:AsrInitial, $script:AsrUnhealthy, $script:AsrLookupFail, $script:AsrNoVm, $script:AsrSkipped, $script:AsrSkippedNoGroup)
}

AfterAll {
    if ($script:StubDir) { Remove-Item -LiteralPath $script:StubDir -Recurse -Force -ErrorAction SilentlyContinue }
}

Describe 'Lab 5.2 Test-Lab.ps1 - test harness' {

    It 'shadows the real Az commands instead of touching a subscription' {
        foreach ($run in $script:AllRuns) {
            $run.Refused | Should -BeFalse -Because "the harness must never fall through to the real Az commands (exit $($run.ExitCode)): $($run.Output)"
        }
    }

    It 'defines each stub function once' {
        # A second definition (a merge of two suites that both add a stub) silently replaces the first.
        $ast = [System.Management.Automation.Language.Parser]::ParseInput($script:StubBody + (Get-LabArmRoleAssignmentStub), [ref]$null, [ref]$null)
        $names = $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $true) | ForEach-Object { $_.Name }
        @($names | Group-Object | Where-Object Count -gt 1 | ForEach-Object Name) | Should -BeNullOrEmpty
        @($script:StubCommands | Group-Object | Where-Object Count -gt 1 | ForEach-Object Name) | Should -BeNullOrEmpty
    }

    It 'stubs every Az command the script calls' {
        $ast    = [System.Management.Automation.Language.Parser]::ParseFile($script:ScriptPath, [ref]$null, [ref]$null)
        $called = $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.CommandAst] }, $true) |
            ForEach-Object { $_.GetCommandName() } | Where-Object { $_ -match '^\w+-Az' } | Sort-Object -Unique
        @($called | Where-Object { $_ -notin $script:StubCommands }) | Should -BeNullOrEmpty
    }
}

Describe 'Lab 5.2 Test-Lab.ps1 - Backup vault soft delete (#355, decision on #366)' {

    It 'passes a vault with soft delete Off' {
        $script:ScriptedVault.Line | Should -Match 'Testing: Backup Vault soft delete is Off \(lab-friction override, docs/bicep-standards\.md section 4\.5\)\.\.\. PASS$' -Because "output was:`n$($script:ScriptedVault.Output)"
    }

    It 'fails a Portal-built AlwaysOn vault and says it has to be recreated with soft delete Off' {
        $line = $script:PortalVault.Line
        $line | Should -Match 'FAIL$' -Because "output was:`n$($script:PortalVault.Output)"
        $line | Should -Match 'state is AlwaysOn, which cannot be turned off: a vault created in the Portal is AlwaysOn'
        $line | Should -Match 'delete the vault and recreate it with soft delete Off, with scripts/Deploy-Bicep\.ps1 \(the Bicep\) or the request in lab-guide-5\.2\.md Step 5\.2\.4; New-AzDataProtectionBackupVault -SoftDeleteState Off is refused'
    }

    It 'fails a vault with soft delete On and names the command that turns it off' {
        $line = $script:OnVault.Line
        $line | Should -Match 'FAIL$' -Because "output was:`n$($script:OnVault.Output)"
        $line | Should -Match "state is 'On' - set it to Off: Update-AzDataProtectionBackupVault -SoftDeleteState Off"
    }
}

Describe 'Lab 5.2 Test-Lab.ps1 - a raw ARM read that fails is not a missing resource (#452)' {

    It 'fails <label> with the lookup error' -ForEach @(
        @{ label = "RSV tag 'Project'"; pattern = "Testing: RSV tag 'Project'" }
        @{ label = 'RSV soft delete'; pattern = 'Testing: RSV soft delete' }
        @{ label = 'Backup Vault storage type'; pattern = 'Testing: Backup Vault storage type' }
        @{ label = 'Backup Vault soft delete'; pattern = 'Testing: Backup Vault soft delete' }
        @{ label = 'blob policy datasource type'; pattern = 'Testing: Blob policy datasource type' }
    ) {
        $line = ($script:Denied.Output -split '\r?\n' | Where-Object { $_ -match $pattern }) -join "`n"
        $line | Should -Match 'FAIL \(.*AuthorizationFailed' -Because "output was:`n$($script:Denied.Output)"
    }

    It 'exits 1' {
        $script:Denied.ExitCode | Should -Be 1
    }
}

Describe 'Lab 5.2 Test-Lab.ps1 - blob backup instance protection (#371)' {

    It 'passes an instance with protection configured and provisioning Succeeded' {
        $script:BlobOk.Output | Should -Match 'Testing: Blob backup instance exists for[^\r\n]*PASS'
        $script:BlobOk.Output | Should -Match 'Testing: Blob backup instance protection is configured and provisioned\.\.\. PASS'
    }

    It 'fails an instance in protection state ProtectionError, and names the state' {
        $script:BlobProtErr.ExitCode | Should -Be 1 -Because "output was:`n$($script:BlobProtErr.Output)"
        $script:BlobProtErr.Output | Should -Match "Blob backup instance exists for[^\r\n]*PASS"
        $script:BlobProtErr.Output | Should -Match "protection state 'ProtectionError', provisioning state 'Succeeded'[^\r\n]*FAIL"
    }

    It 'fails an instance whose provisioning state is Failed' {
        $script:BlobProvFail.Output | Should -Match "protection state 'ProtectionConfigured', provisioning state 'Failed'[^\r\n]*FAIL"
    }

    It 'fails an instance that reports no state at all' {
        $script:BlobNoState.Output | Should -Match "protection state '', provisioning state ''[^\r\n]*FAIL"
    }

    It 'fails the protection check when there is no instance' {
        $script:BlobNone.Output | Should -Match 'Blob backup instance protection is configured and provisioned\.\.\. FAIL'
    }

    It 'retries an instance still in protection state ConfiguringProtection, with progress lines, and passes once it settles' {
        $out = $script:BlobConfiguring.Output
        $out | Should -Match "protection state 'ConfiguringProtection', provisioning state 'Succeeded'; checking again"
        $out | Should -Match 'Blob backup instance protection is configured and provisioned[\s\S]*PASS'
        $out | Should -Not -Match 'protection is configured and provisioned[^\r\n]*FAIL'
    }

    It 'retries an instance whose provisioning state is Creating, and passes once it settles' {
        $out = $script:BlobCreating.Output
        $out | Should -Match "provisioning state 'Creating'; checking again"
        $out | Should -Match 'Blob backup instance protection is configured and provisioned[\s\S]*PASS'
    }

    It 'fails an instance that never leaves ConfiguringProtection, once the time is up, naming the state' {
        $script:BlobStuck.ExitCode | Should -Be 1 -Because "output was:`n$($script:BlobStuck.Output)"
        $script:BlobStuck.Output | Should -Match "protection state 'ConfiguringProtection', provisioning state 'Succeeded'; expected ProtectionConfigured and Succeeded[^\r\n]*FAIL"
    }

    It 'stops waiting at once when a configuring instance turns Failed' {
        $out = $script:BlobFailedWhileConfiguring.Output
        $out | Should -Match "protection state 'ConfiguringProtection', provisioning state 'Failed'; expected[^\r\n]*FAIL"
        @([regex]::Matches($out, 'checking again')).Count | Should -Be 1 -Because "only the first poll was in progress:`n$out"
    }

    It 'does not wait for a terminal Failed state' {
        $out = $script:BlobFailedAtOnce.Output
        $out | Should -Match "provisioning state 'Failed'[^\r\n]*FAIL"
        $out | Should -Not -Match 'checking again'
    }
}

Describe 'Lab 5.2 Test-Lab.ps1 - Key Vault role of Backup Management Service (#368)' {

    It 'checks the backup of both dev VMs, and the Key Vault role once, for the encrypted auth VM' {
        foreach ($vm in @('dev-skycraft-swc-auth-vm', 'dev-skycraft-swc-world-vm')) {
            @($script:ScriptedVault.Lines | Where-Object { $_ -like "*Testing: VM '$vm' is registered for backup*" }).Count | Should -Be 1 -Because $vm
            @($script:ScriptedVault.Lines | Where-Object { $_ -like "*Testing: Latest backup job for '$vm' has not failed*" }).Count | Should -Be 1 -Because $vm
        }
        @($script:ScriptedVault.Lines | Where-Object { $_ -like '*Testing: Backup Management Service holds Key Vault Administrator*' }).Count | Should -Be 1
    }

    It 'passes when the app holds Key Vault Administrator on the key vault' {
        Get-CheckLine -Run $script:ScriptedVault -Label "Backup Management Service holds Key Vault Administrator on 'dev-skycraft-swc-kv'" |
            Should -Match 'PASS$' -Because "output was:`n$($script:ScriptedVault.Output)"
    }

    It 'checks the key vault named by -KeyVaultName, the unique name of a class' {
        Get-CheckLine -Run $script:UniqueVault -Label "Backup Management Service holds Key Vault Administrator on 'dev-skycraft-swc-kv-ab'" |
            Should -Match 'PASS$' -Because "output was:`n$($script:UniqueVault.Output)"
        Get-CheckLine -Run $script:ScriptedVault -Label "Backup Management Service holds Key Vault Administrator on 'dev-skycraft-swc-kv-ab'" | Should -BeNullOrEmpty
    }

    It 'fails when the role is missing and points to Step 5.2.3' {
        $line = Get-CheckLine -Run $script:PortalVault -Label 'Backup Management Service holds Key Vault Administrator'
        $line | Should -Match 'FAIL$' -Because "output was:`n$($script:PortalVault.Output)"
        $line | Should -Match 'grant it before Enable backup - Step 5\.2\.3'
    }

    It 'reports, not fails, the missing grant when the auth VM is plainly not ADE-encrypted (optional encryption, #534)' {
        $run = $script:NoAde
        Get-CheckLine -Run $run -Label 'Backup Management Service holds Key Vault Administrator' | Should -BeNullOrEmpty -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match '\[INFO\] ''dev-skycraft-swc-auth-vm'' is not encrypted with Azure Disk Encryption'
        $run.Output | Should -Match 'Reported, not counted'
    }

    It 'reports, not fails, the missing grant when the auth VM has encryption at host (#538)' {
        $run = $script:AtHost
        Get-CheckLine -Run $run -Label 'Backup Management Service holds Key Vault Administrator' | Should -BeNullOrEmpty -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match '\[INFO\] ''dev-skycraft-swc-auth-vm'' has encryption at host'
    }

    It 'still fails the grant check when the encryption is only partly applied or its status cannot be read (#534)' {
        foreach ($run in $script:AdeProgress, $script:AdeUnreadable) {
            Get-CheckLine -Run $run -Label 'Backup Management Service holds Key Vault Administrator' | Should -Match 'FAIL' -Because "output was:`n$($run.Output)"
            $run.Output | Should -Not -Match 'is not encrypted with Azure Disk Encryption'
        }
    }

    It 'fails, not passes, when the app cannot be looked up in Microsoft Graph, and names the sign-in' {
        $line = Get-CheckLine -Run $script:OnVault -Label 'Backup Management Service holds Key Vault Administrator'
        $line | Should -Match 'FAIL \(Microsoft Graph lookup of the Backup Management Service app failed' -Because "output was:`n$($script:OnVault.Output)"
        $line | Should -Match 'Connect-AzAccount -AuthScope MicrosoftGraphEndpointResourceId'
    }
}

Describe 'Lab 5.2 Test-Lab.ps1 - blob policy without a vaulted rule (#306)' {

    It 'passes the operational-only policy the script creates' {
        Get-CheckLine -Run $script:ScriptedVault -Label 'Blob policy has no vaulted backup rule' |
            Should -Match 'PASS$' -Because "output was:`n$($script:ScriptedVault.Output)"
    }

    It 'fails a policy with a vaulted rule and names the script that creates the right one' {
        $line = Get-CheckLine -Run $script:PortalVault -Label 'Blob policy has no vaulted backup rule'
        $line | Should -Match 'FAIL$' -Because "output was:`n$($script:PortalVault.Output)"
        $line | Should -Match 'vaulted rule\(s\): BackupDaily, Default - create the policy with New-LabBlobBackup\.ps1 -PolicyOnly'
    }

    It 'fails, not passes, when there is no policy' {
        Get-CheckLine -Run $script:OnVault -Label 'Blob policy has no vaulted backup rule' | Should -Match 'FAIL$'
    }
}

Describe 'Lab 5.2 Test-Lab.ps1 - alert processing rule (#366)' {

    It 'passes every check for Apply action group with skycraft-ops-ag on the vault''s Sev0 alerts' {
        foreach ($label in @(
                "Alert processing rule 'skycraft-backup-critical-apr' exists and is enabled"
                "Alert processing rule applies to 'platform-skycraft-swc-rsv'"
                "Alert processing rule adds action group 'skycraft-ops-ag'"
                'Alert processing rule filters on Critical (Sev0) alerts'
            )) {
            Get-CheckLine -Run $script:ScriptedVault -Label $label | Should -Match 'PASS$' -Because "'$label', output was:`n$($script:ScriptedVault.Output)"
        }
    }

    It 'fails a rule that suppresses notifications, the Portal''s default Rule type' {
        $line = Get-CheckLine -Run $script:PortalVault -Label "Alert processing rule adds action group 'skycraft-ops-ag'"
        $line | Should -Match 'FAIL$' -Because "output was:`n$($script:PortalVault.Output)"
        $line | Should -Match 'the rule suppresses notifications - set Rule type to Apply action group'
    }

    It 'fails every check when the rule is missing' {
        foreach ($label in @("Alert processing rule 'skycraft-backup-critical-apr' exists", 'Alert processing rule applies to', 'Alert processing rule adds action group', 'Alert processing rule filters on')) {
            Get-CheckLine -Run $script:OnVault -Label $label | Should -Match 'FAIL$' -Because "'$label'"
        }
    }
}

Describe 'Lab 5.2 Test-Lab.ps1 - Azure Site Recovery (#366)' {

    It 'passes every check for a tagged North Europe group with a Protected, Normal replication item' {
        foreach ($label in @(
                "Target group 'platform-skycraft-neu-asr-rg' exists in northeurope"
                'Target group carries the tags Project, Environment, CostCenter, Owner'
                'Target group holds a Recovery Services vault'
                "'dev-skycraft-swc-world-vm' has a replication item in the vault"
                "Replication of 'dev-skycraft-swc-world-vm' is Protected"
                "Replication health of 'dev-skycraft-swc-world-vm' is Normal"
            )) {
            Get-CheckLine -Run $script:ScriptedVault -Label $label | Should -Match 'PASS$' -Because "'$label', output was:`n$($script:ScriptedVault.Output)"
        }
    }

    It 'fails a group without the Owner tag and names the missing tag' {
        $line = Get-CheckLine -Run $script:PortalVault -Label 'Target group carries the tags'
        $line | Should -Match 'FAIL$' -Because "output was:`n$($script:PortalVault.Output)"
        $line | Should -Match 'missing: Owner'
    }

    It 'fails every check when the target group is missing' {
        foreach ($label in @("Target group 'platform-skycraft-neu-asr-rg' exists", 'Target group carries the tags', 'Target group holds a Recovery Services vault', "'dev-skycraft-swc-world-vm' has a replication item", 'Replication of', 'Replication health of')) {
            Get-CheckLine -Run $script:OnVault -Label $label | Should -Match 'FAIL' -Because "'$label', output was:`n$($script:OnVault.Output)"
        }
    }

    It 'fails an item that is still replicating and says so' {
        $line = Get-CheckLine -Run $script:AsrInitial -Label "Replication of 'dev-skycraft-swc-world-vm' is Protected"
        $line | Should -Match 'FAIL$' -Because "output was:`n$($script:AsrInitial.Output)"
        $line | Should -Match "state is 'InitialReplicationInProgress'"
    }

    It 'fails an unhealthy item even though it is Protected' {
        Get-CheckLine -Run $script:AsrUnhealthy -Label "Replication of 'dev-skycraft-swc-world-vm' is Protected" | Should -Match 'PASS$'
        $line = Get-CheckLine -Run $script:AsrUnhealthy -Label "Replication health of 'dev-skycraft-swc-world-vm' is Normal"
        $line | Should -Match 'FAIL$' -Because "output was:`n$($script:AsrUnhealthy.Output)"
        $line | Should -Match "health is 'Critical'"
    }

    It 'fails, not skips, when the replication lookup throws' {
        $line = Get-CheckLine -Run $script:AsrLookupFail -Label "'dev-skycraft-swc-world-vm' has a replication item"
        $line | Should -Match 'FAIL$' -Because "output was:`n$($script:AsrLookupFail.Output)"
        $line | Should -Match 'lookup failed: The server returned a throttling error'
    }

    It 'with -SkipSiteRecovery prints the three replication checks as [SKIP], not as FAIL or PASS, and does not count them' {
        foreach ($run in @($script:AsrSkipped, $script:AsrSkippedNoGroup)) {
            foreach ($label in @("'dev-skycraft-swc-world-vm' has a replication item in the vault", "Replication of 'dev-skycraft-swc-world-vm' is Protected", "Replication health of 'dev-skycraft-swc-world-vm' is Normal")) {
                $hit = @($run.Lines | Where-Object { $_ -match '\[SKIP\]' -and $_ -like "*$label*" })
                $hit.Count | Should -Be 1 -Because "'$label' must be printed as skipped, output was:`n$($run.Output)"
                Get-CheckLine -Run $run -Label $label | Should -BeNullOrEmpty -Because 'a skipped check is not run through Invoke-Test'
            }
        }
    }

    It 'with -SkipSiteRecovery still checks the target group and the vault' {
        Get-CheckLine -Run $script:AsrSkipped -Label "Target group 'platform-skycraft-neu-asr-rg' exists" | Should -Match 'PASS$'
        Get-CheckLine -Run $script:AsrSkippedNoGroup -Label "Target group 'platform-skycraft-neu-asr-rg' exists" | Should -Match 'FAIL$'
    }

    It 'without -SkipSiteRecovery still fails a replication that is not Protected' {
        Get-CheckLine -Run $script:AsrInitial -Label "Replication of 'dev-skycraft-swc-world-vm' is Protected" | Should -Match 'FAIL$'
    }

    It 'still checks the group and the vault when the world VM is not deployed, and skips only the replication checks' {
        Get-CheckLine -Run $script:AsrNoVm -Label "Target group 'platform-skycraft-neu-asr-rg' exists" | Should -Match 'PASS$' -Because "output was:`n$($script:AsrNoVm.Output)"
        Get-CheckLine -Run $script:AsrNoVm -Label 'Target group holds a Recovery Services vault' | Should -Match 'PASS$'
        $script:AsrNoVm.Output | Should -Match "VM 'dev-skycraft-swc-world-vm' not found .* skipping its replication checks"
        Get-CheckLine -Run $script:AsrNoVm -Label "Replication of 'dev-skycraft-swc-world-vm' is Protected" | Should -BeNullOrEmpty
    }
}
