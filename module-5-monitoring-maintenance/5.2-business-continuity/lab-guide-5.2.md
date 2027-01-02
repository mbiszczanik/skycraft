# Lab 5.2: Business Continuity & Disaster Recovery (2.5 hours)

## 🎯 Learning Objectives

By completing this lab, you will:

- Deploy an **Azure Recovery Services Vault (RSV)**
- Configure **Backup Policies** for different SLA requirements
- Implement **Azure VM Backup** for production workloads
- Know when **File Recovery** beats a full VM restore (explained, not exercised)
- Understand the difference between **LRS** and **GRS** for backup data
- Understand **Soft Delete** for protected items (and why Azure now enforces it)
- Route backup alerts to an action group with an **alert processing rule**
- Replicate a VM to a second region with **Azure Site Recovery** and, where your subscription allows it, run an optional test failover

---

## 🏗️ Architecture Overview

[Description]: Recovery Services Vault stores VM snapshots. Backup Vault stores Blob/Disk backups. Site Recovery replicates the world VM to a secondary region (North Europe).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/lab-5.2-architecture.dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/lab-5.2-architecture.svg">
  <img src="images/lab-5.2-architecture.svg" width="100%" alt="Lab 5.2 architecture: backup vaults and site recovery">
</picture>

---

## 📋 Real-World Scenario

**Situation**: A catastrophic failure hits the primary region. Not only are VMs down, but data corruption has spread. Malfurion needs a comprehensive strategy: VM restoration for standard failures, Blob backup for game assets, and a "red button" full-region failover for disaster scenarios.

**Your Task**: Implement a multi-layered BCDR strategy:

1. **Azure Backup**: Protect VMs using RSV.
2. **Backup Vault**: Protect Blob Storage operational data.
3. **Site Recovery**: Enable replication of the world VM to North Europe until it reads **Protected**. A test failover is an optional proof on top of that (Step 5.2.7).

---

## ⏱️ Estimated Time: 2.5 hours

- **Section 1**: Backup & Recovery Concepts (15 min)
- **Section 2**: Recovery Services Vault & VM Backup (30 min)
- **Section 3**: Backup Vault & Blob Backup (30 min)
- **Section 4**: Azure Site Recovery & Cross-Region (45 min)
- **Section 5**: Reports & Alerts (15 min)
- **Section 6**: Recovery Simulation (15 min)

> **Platform wait**: the Site Recovery replication of Step 5.2.6 runs on its own and took 45 to 70 minutes in live runs (a scripted deploy with Site Recovery took about 70 minutes in all; timings of 2026-11-01 and 2026-11-02, `main` `c940f10`). The wait is Azure's, not your work: plan for it apart from the section times. Start Step 5.2.6 right after the vault is ready and the prerequisites hold, then do Steps 5.2.8 and 5.2.9 while it replicates; Step 5.2.7 (test failover) needs it finished.

---

## ✅ Prerequisites

Before starting this lab:

- [ ] Completed **Lab 5.1: Azure Monitor** (`platform-skycraft-swc-law` and the action group `skycraft-ops-ag` must exist - both vaults send their diagnostics to the workspace, Step 5.2.9 routes the backup alerts to the action group, and `Deploy-Bicep.ps1` stops if either is missing)
- [ ] Completed **Lab 3.2: Virtual Machines** (`dev-skycraft-swc-auth-vm` and `dev-skycraft-swc-world-vm` in `dev-skycraft-swc-rg` are the VMs the lab protects, and `dev-skycraft-swc-kv` is the key vault of the auth VM's Azure Disk Encryption; without them the deployment script skips VM backup and the Key Vault role with a warning)
- [ ] **Owner** or **User Access Administrator** on `dev-skycraft-swc-kv` (Step 5.2.3 grants the *Backup Management Service* app a role there)
- [ ] Completed **Lab 4.1: Storage Accounts** with the production account (`prodskycraftswcsa` in `prod-skycraft-swc-rg` is the blob backup datasource - run 4.1 with `-All`, the dev-only cycle does not create it)
- [ ] Resource group `platform-skycraft-swc-rg` exists (Lab 1.2)
- [ ] **Section 4, Step 5.2.7 only, and only if you run the optional test failover**: quota in **North Europe** for the failover VM, 2 vCPUs for `Standard_B2ls_v2` or the nearest size your subscription may use there (the test failover starts it there; check with `Get-AzComputeResourceSku -Location northeurope`). Lab 1.3 allows Sweden Central and North Europe only, so those are the only regions Site Recovery can target

The Lab 5.1, Lab 3.2, Lab 4.1 and resource group items are what the scripts check: `scripts/Deploy-Bicep.ps1` stops on a missing resource group, workspace or action group, and only warns about a missing key vault (step [2/7]) or VM (step [7/7]); `scripts/New-LabBlobBackup.ps1` stops on a missing Backup vault or storage account. The shortest chain that also satisfies the gates of the labs it runs is 1.2 → 2.1 → 2.3 → 3.2 (dev, needs `~/.ssh/skycraft-dev.pub`) → 4.1 `-All` → 5.1 → 5.2 (see `tools/lab-cycle-manifest.psd1`).

Both scripts also need PowerShell 7 with Az.Accounts, Az.Resources, Az.RecoveryServices, Az.DataProtection, Az.Compute, Az.OperationalInsights and Az.Storage, a signed-in `Connect-AzAccount` context, permission to register the `Microsoft.RecoveryServices` and `Microsoft.DataProtection` resource providers (`Deploy-Bicep.ps1` registers them if needed), and **Owner** or **User Access Administrator** on `prodskycraftswcsa` (`New-LabBlobBackup.ps1` assigns the Backup Vault identity two roles there). `Deploy-Bicep.ps1` and `Test-Lab.ps1` find the *Backup Management Service* app with `Get-AzADServicePrincipal`, which needs a Microsoft Graph token in your Az sign-in: if they report `MicrosoftGraphEndpointResourceId`, see [TROUBLESHOOTING.md](../../TROUBLESHOOTING.md). The guide's own blocks for Steps 5.2.3 and 5.2.9 also use Az.KeyVault, which is part of the Az module, and Az.AlertsManagement, which is not: it is not in the Az 16.4.0 dependency list, so install it once with `Install-Module Az.AlertsManagement -Scope CurrentUser` before the Azure PowerShell block of Step 5.2.9 (the scripts and the Portal and Bicep paths do not need it). `Deploy-Bicep.ps1` finishes by running `scripts/Enable-SiteRecovery.ps1` (Az.Network and Az.Storage as well) and waits for the replication, about 45 to 75 minutes; `-SkipSiteRecovery` leaves it for Step 5.2.6. If Lab 4.1 had to use another name than `prodskycraftswcsa` (storage account names are unique across Azure), pass it to `New-LabBlobBackup.ps1`, `Test-Lab.ps1` and `Remove-LabResource.ps1` as `-ProdSaName`.

Check the prerequisites with Az PowerShell (signed in with `Connect-AzAccount` to the subscription you use for the course). Each line stops with an error when its resource is missing (`Get-AzKeyVault` and `Get-AzActionGroup` can return nothing instead of an error, so those two lines stop it themselves):

```powershell
# Resource group (Lab 1.2)
Get-AzResourceGroup -Name platform-skycraft-swc-rg -ErrorAction Stop | Select-Object ResourceGroupName, Location

# Log Analytics workspace and action group (Lab 5.1)
Get-AzOperationalInsightsWorkspace -ResourceGroupName platform-skycraft-swc-rg -Name platform-skycraft-swc-law -ErrorAction Stop | Select-Object Name, Location
(Get-AzActionGroup -ResourceGroupName platform-skycraft-swc-rg -Name skycraft-ops-ag -ErrorAction Stop) ?? $(throw 'Action group skycraft-ops-ag not found') | Select-Object Name, Location

# The VMs the lab protects and the key vault of the auth VM (Lab 3.2)
Get-AzVM -Name dev-skycraft-swc-auth-vm -ResourceGroupName dev-skycraft-swc-rg -ErrorAction Stop | Select-Object Name, Location
Get-AzVM -Name dev-skycraft-swc-world-vm -ResourceGroupName dev-skycraft-swc-rg -ErrorAction Stop | Select-Object Name, Location
(Get-AzKeyVault -VaultName dev-skycraft-swc-kv -ResourceGroupName dev-skycraft-swc-rg -ErrorAction Stop) ?? $(throw 'Key vault dev-skycraft-swc-kv not found') | Select-Object VaultName, Location

# The blob backup datasource (Lab 4.1 with -All)
Get-AzStorageAccount -Name prodskycraftswcsa -ResourceGroupName prod-skycraft-swc-rg -ErrorAction Stop | Select-Object StorageAccountName, Location
```

**Expected Result**: Every line prints one row in `swedencentral`.

**If a line stops with an error**: the resource it names is missing, so the check has failed. The comment above each line names the lab that creates it; run that lab first (Lab 4.1 with `-All`), then run this block again. If Lab 3.2 or Lab 4.1 had to use another key vault or storage account name, use that name.

---

## 📖 Section 1: Backup & Recovery Concepts (15 min)

### What is Azure Backup?

**Azure Backup** is a cost-effective, secure, one-click backup solution that's scalable based on your backup storage needs. It protects diverse workloads like VMs, SQL databases, SAP HANA, and Azure Files.

### Recovery Services Vault (RSV)

An **RSV** is a storage entity in Azure that houses data. The data is typically copies of data, or configuration information for virtual machines, workloads, servers, or workstations.

### Backup Redundancy

Just like storage accounts, vaults support redundancy:

- **LRS (Locally Redundant)**: Protects against rack and drive failures.
- **GRS (Geo Redundant)**: Protects against regional outages.
- **CRR (Cross Region Restore)**: Allows you to restore data in the secondary region even if the primary region is up.

---

## 📖 Section 2: Recovery Services Vault & VM Backup (30 min)

### Step 5.2.1: Create the Vault

1. Navigate to **Azure Portal** → Search for **Recovery Services vaults**.
2. Click **+ Create**.
3. On the **Basics** tab:

   | Field          | Value                                                      |
   | :------------- | :--------------------------------------------------------- |
   | Subscription   | [Your Subscription]                                        |
   | Resource Group | `platform-skycraft-swc-rg`                                 |
   | Vault Name     | `platform-skycraft-swc-rsv`                                |
   | Region         | **Sweden Central** (the form defaults to East US, which Lab 1.3's `Restrict-Azure-Regions` denies) |

4. On the **Redundancy** tab, set **Backup Storage Redundancy** to **Locally-redundant**; the form defaults to Geo-redundant. Cross Region Restore stays off.

   > [!WARNING]
   > The redundancy locks once the first backup is stored. Changing it later means stopping protection, deleting the backup data and starting over.

5. On the **Vault properties** tab, keep the soft delete retention period at 14 days (the shortest; 14-180 days are allowed).

   > [!WARNING]
   > Soft delete on a new Recovery Services vault is **AlwaysON**: Azure Backup "secure by default" turns it on and nothing can turn it off. Only the retention period is yours to choose, and only here.

6. On the **Tags** tab: `Project` = `SkyCraft`, `Environment` = `Platform`, `CostCenter` = `MSDN`, `Owner` = your name. Lab 1.3's `Enforce-Project-Tag` denies the vault without `Project`.
7. Click **Review + Create** → **Create**. The form also has a **Networking** tab, which this lab does not change: it keeps its default, public access.

#### Azure PowerShell

```powershell
$tags = @{ Project = 'SkyCraft'; Environment = 'Platform'; CostCenter = 'MSDN'; Owner = '<your name>' }
$rsv = New-AzRecoveryServicesVault -Name platform-skycraft-swc-rsv -ResourceGroupName platform-skycraft-swc-rg -Location swedencentral -Tag $tags
# Before the first backup: the redundancy locks once one is stored
Set-AzRecoveryServicesBackupProperty -Vault $rsv -BackupStorageRedundancy LocallyRedundant
```

To read the settings afterwards, open the vault and, under **Settings** (expand it if it is collapsed), click **Properties**. **Backup Configuration** has an **Update** link that opens a pane with the redundancy, and **Soft Delete** reads **Enabled - Always On** under **Logically Air-Gapped Vault**; the page has no **Security Settings** heading.

**Preview - the AVM module call the Bicep path makes** (`bicep/main.bicep`; versions pinned in `docs/bicep-standards.md` §4.4):

```bicep
module modRecoveryServicesVault 'br/public:avm/res/recovery-services/vault:0.13.0' = {
  name: 'bcdr-rsv-deployment'
  scope: resourceGroup('platform-skycraft-swc-rg')
  params: {
    name: 'platform-skycraft-swc-rsv'
    publicNetworkAccess: 'Enabled'                             // module default: Disabled
    // softDeleteSettings deliberately not set - Azure enforces AlwaysON soft delete
    redundancySettings: { standardTierStorageRedundancy: 'LocallyRedundant' }
    diagnosticSettings: [ { name: 'rsv-backup-reports-diag', workspaceResourceId: parWorkspaceId, ... } ]
    ...
  }
}
```

The Backup Vault uses `avm/res/data-protection/backup-vault:0.13.2` the same way; its diagnostic setting is the one resource without an AVM parameter and lives in `bicep/modules/backup-vault-diagnostics.bicep`. Backup policies stay in the scripts (`docs/bicep-standards.md` §10.4): `Deploy-Bicep.ps1` creates the VM policy, `New-LabBlobBackup.ps1` the blob policy.

**Expected Result**: Vault `platform-skycraft-swc-rsv` is deployed in Sweden Central with the four tags; under **Settings** (expand it if it is collapsed), **Properties** → **Backup Configuration** has an **Update** link that opens the storage replication pane.

---

### Step 5.2.2: Create a Production Policy

Azure Backup keeps a VM's instant-restore snapshots in a resource group of their own, outside the VM's group. Left to itself, it creates `AzureBackupRG_swedencentral_1` **without tags**, and Lab 1.3's `Require-Environment-Tag-RG` assignment denies that group, so every backup fails. Create the group yourself, with the SkyCraft tags, and name it in the policy.

Inside that group Azure Backup then creates a restore point collection per VM, `AzureBackup_<vm>_<n>`, with no tags of its own. Lab 1.3's `Inherit-Project-Tag` assignment copies `Project` to it from the group, so `Enforce-Project-Tag` accepts it. Nothing else in this lab makes Azure create a resource group: the vaults, the alert processing rule and the role assignment go where you put them.

1. Search for **Resource groups** → **+ Create**, and create the snapshot group:

   | Field          | Value                                                                                          |
   | :------------- | :--------------------------------------------------------------------------------------------- |
   | Resource group | `platform-skycraft-swc-rpc1-rg`                                                                |
   | Region         | **Sweden Central**                                                                             |
   | Tags           | `Project` = `SkyCraft`, `Environment` = `Platform`, `CostCenter` = `MSDN`, `Owner` = your name |

   The **Tags** tab knows Lab 1.3's policies: *Click here to set required tags* fills in the names they require.

   Do **not** lock this group. Azure Backup deletes expired snapshots from it, and a lock makes backups fail with `UserErrorRpCollectionLimitReached`. This is also why the snapshots do not go into `platform-skycraft-swc-rg`, which would carry Lab 1.3's lock if you kept it.

2. Open the vault and, under **Manage** (expand it if it is collapsed), click **Backup policies**.
3. Click **+ Add** → **Azure Virtual Machine**.
4. Policy Name: `SkyCraft-Daily-Prod`.
5. Policy sub-type: **Enhanced**. Azure defaults VM deployments to Trusted Launch, and a
   Standard policy cannot protect a Trusted Launch VM — it fails with
   `UserErrorThisVMBackupIsSupportedUsingEnhancedPolicy`. The sub-type cannot be changed
   after a VM is protected, so pick it now.
6. Frequency: **Daily** at **02:00 AM** (the form defaults to Hourly, every 4 hours).
7. Timezone: **(UTC) Coordinated Universal Time**.
8. Instant Restore retention: **2 days** (Enhanced defaults to 7 — snapshots are billed).
9. Retention of daily backup point: **30 days** (the default is 180).
10. At the bottom of the form, under **Azure Backup Resource Group (Optional)**, fill in the name `platform-skycraft-swc-rpc`, suffix `-rg`. Azure Backup inserts a number between the two, starting at 1, so the snapshots land in `platform-skycraft-swc-rpc1-rg`, the group from step 1.
11. Click **Create**.

The Bicep path does the same: `bicep/main.bicep` creates the tagged group through `avm/res/resources/resource-group`, and `Deploy-Bicep.ps1` passes `-BackupSnapshotResourceGroup 'platform-skycraft-swc-rpc'` and `-BackupSnapshotResourceGroupSuffix '-rg'` to `New-AzRecoveryServicesBackupProtectionPolicy`. On a policy that already exists, it sets them with `Set-AzRecoveryServicesBackupProtectionPolicy`.

**Expected Result**: `SkyCraft-Daily-Prod` is listed under **Backup policies** (Enhanced, daily at 02:00 UTC, 30 days, instant restore 2 days), and `platform-skycraft-swc-rpc1-rg` exists with its four tags and no lock.

---

### Step 5.2.3: Protect the Development VMs

Two VMs from Lab 3.2 get backed up here. `dev-skycraft-swc-auth-vm` is encrypted with Azure Disk Encryption (ADE), and its keys sit in `dev-skycraft-swc-kv`. `dev-skycraft-swc-world-vm` is not encrypted.

> [!NOTE]
> **Only for an encrypted VM.** Lab 3.2's Azure Disk Encryption is optional (it takes about 2 hours). If you skipped it, or used encryption at host instead (Lab 3.2 Step 3.2.21), `dev-skycraft-swc-auth-vm` has no keys in a key vault, Azure Backup needs no key vault grant for it, and you go straight to **b. Enable backup**: the VM is backed up like the Worldserver. `Test-Lab.ps1` then prints an `[INFO]` line instead of checking the role.

**a. Let Azure Backup read the key vault**

Azure Backup reads an encrypted VM's keys as the Microsoft Entra app **Backup Management Service**, not as the vault's own identity. `dev-skycraft-swc-kv` uses the Azure RBAC permission model, so the app needs the **Key Vault Administrator** role there. Without it, *Enable backup* for the auth VM fails with `400198 UserErrorKeyVaultPermissionsNotConfigured`.

1. Search for **Key vaults** → `dev-skycraft-swc-kv` (resource group `dev-skycraft-swc-rg`) → **Access control (IAM)** → **+ Add** → **Add role assignment**.
2. **Key Vault Administrator** → **Next** → Assign access to: **User, group, or service principal** → **+ Select members** → search `Backup Management Service` → select it → **Select**.
3. **Review + assign** → **Review + assign**.
4. Wait about two minutes before *Enable backup*: the role took that long to take effect in a live run.

#### Azure CLI: the role

```azurecli
KV=$(az keyvault show -g dev-skycraft-swc-rg -n dev-skycraft-swc-kv --query id -o tsv)
# 262044b1-... is the application ID of Backup Management Service, the same in every tenant
az role assignment create --assignee 262044b1-e2ce-469f-a196-69ab7ada62d3 --role "Key Vault Administrator" --scope "$KV"
```

#### Azure PowerShell: the role

```powershell
$kv = Get-AzKeyVault -ResourceGroupName dev-skycraft-swc-rg -VaultName dev-skycraft-swc-kv
$sp = Get-AzADServicePrincipal -ApplicationId 262044b1-e2ce-469f-a196-69ab7ada62d3   # Backup Management Service
New-AzRoleAssignment -ObjectId $sp.Id -RoleDefinitionName 'Key Vault Administrator' -Scope $kv.ResourceId
```

`Get-AzADServicePrincipal` and `New-AzRoleAssignment` look the app up in Microsoft Graph. If either fails with `MicrosoftGraphEndpointResourceId`, see [TROUBLESHOOTING.md](../../TROUBLESHOOTING.md) for the sign-in that gives Az a Graph token.

The Bicep path grants the same role: `bicep/main.bicep` calls `avm/ptn/authorization/resource-role-assignment` on `dev-skycraft-swc-kv`, and `Deploy-Bicep.ps1` passes the app's object ID, or nothing when the app holds the role already (a second grant fails with `RoleAssignmentExists`). If you gave Lab 3.2's key vault a name of your own, pass it as `-KeyVaultName` to `Deploy-Bicep.ps1`, `Test-Lab.ps1` and `Remove-LabResource.ps1`.

**b. Enable backup**

1. In Azure Portal, search for **Recovery Services vaults**
2. Click **platform-skycraft-swc-rsv**
3. Click **Overview** → **+ Backup**. The **Backup Goal** pane opens.
4. Where is your workload running? **Azure**.
5. What do you want to back up? **Virtual machine**.
6. Click **Backup**.
7. Backup policy: select `SkyCraft-Daily-Prod` (the form preselects a default Enhanced policy).
8. Under **Virtual machines**, click **Add**, check `dev-skycraft-swc-auth-vm` and `dev-skycraft-swc-world-vm`, and click **OK**.
9. Click **Enable backup**.

**c. Take the first backup and watch the snapshot**

1. In Azure Portal, search for **Recovery Services vaults**
2. Click **platform-skycraft-swc-rsv**
3. Run the first backup now instead of waiting for 02:00: under **Protected items** (expand it if it is collapsed), click **Backup items** → **Azure Virtual Machine** → `dev-skycraft-swc-auth-vm` → **View details** → **Backup now** → **OK**. The name is not a link: **View details** on its row opens the item. Do the same for `dev-skycraft-swc-world-vm`.
4. Under **Monitoring**, click **Backup jobs**, and open the job of each VM. Its *Take Snapshot* sub-task is the part to watch: once it is *Completed*, the VM has a recovery point. It took about 8.5 minutes in a live run. The job itself stays *In progress* until the transfer to the vault ends, which takes far longer.
5. A job that turns *Failed* within seconds with `UserErrorRequestDisallowedByPolicy` means a policy refused the snapshot group or the restore point collection: see Troubleshooting, Issue 2. `400198 UserErrorKeyVaultPermissionsNotConfigured` on the auth VM means part a is missing or not active yet: Issue 4.

#### Azure PowerShell: protect and back up

The block assumes the VMs are not protected yet. After the Portal path above, `Enable-AzRecoveryServicesBackupProtection` fails with "Not Found ... already protected": skip that line, the rest of the block (the backup and the Take Snapshot watch) works on a protected VM.

```powershell
$vault  = Get-AzRecoveryServicesVault -ResourceGroupName platform-skycraft-swc-rg -Name platform-skycraft-swc-rsv
$policy = Get-AzRecoveryServicesBackupProtectionPolicy -VaultId $vault.ID -Name SkyCraft-Daily-Prod
foreach ($vm in 'dev-skycraft-swc-auth-vm', 'dev-skycraft-swc-world-vm') {
    Enable-AzRecoveryServicesBackupProtection -VaultId $vault.ID -Policy $policy -ResourceGroupName dev-skycraft-swc-rg -Name $vm
    $item = Get-AzRecoveryServicesBackupItem -VaultId $vault.ID -BackupManagementType AzureVM -WorkloadType AzureVM |
        Where-Object Name -like "*$vm"
    $job = Backup-AzRecoveryServicesBackupItem -VaultId $vault.ID -Item $item -ExpiryDateTimeUTC (Get-Date).ToUniversalTime().AddDays(30)
    # Watch Take Snapshot: Completed means a recovery point exists
    do {
        Start-Sleep -Seconds 30
        $detail = Get-AzRecoveryServicesBackupJobDetail -VaultId $vault.ID -JobId $job.JobId
        $snapshot = ($detail.SubTasks | Where-Object Name -eq 'Take Snapshot').Status
        "$vm - job: $($detail.Status), Take Snapshot: $snapshot"
    } until ($snapshot -in 'Completed', 'Failed' -or $detail.Status -eq 'Failed')
}
```

`Deploy-Bicep.ps1` protects both VMs itself, waits for the vault to list each one as a backup item (up to 10 minutes, `-BackupItemWaitMinutes`), starts a backup for each one that has no recovery point yet, and watches its **Take Snapshot** phase until it completes or fails (up to 20 minutes); a VM that is never listed, a failure, or a phase it did not see finish fails the run. `Test-Lab.ps1` fails if the latest backup job of either VM failed.

> [!TIP]
> The first backup is an **Initial Replica** (full backup). Subsequent backups are **Incrementals** (only changed blocks), making them faster and cheaper.

**Expected Result**: Both VMs are listed under **Backup items** with policy `SkyCraft-Daily-Prod`, and each one's first job shows **Take Snapshot** **Completed**.

---

## 📖 Section 3: Backup Vault & Blob Backup (30 min)

### Step 5.2.4: Deploy Backup Vault

**Backup Vaults** are newer entities used for Azure Blobs, Azure Disks, and PostgreSQL. They are distinct from Recovery Services Vaults.

Create this vault with the Bicep or with the ARM request below, not with the Portal's **+ Create** and not with `New-AzDataProtectionBackupVault`. The Portal creates a Backup vault with soft delete **AlwaysOn** ("secure by default", in preview for Backup vaults in Sweden Central), and `Test-Lab.ps1` expects **Off**, the lab's setting that lets the cleanup delete the vault in one pass.

> [!WARNING]
> **AlwaysOn cannot be undone.** Once a vault's soft delete is AlwaysOn, `Update-AzDataProtectionBackupVault -SoftDeleteState Off` fails with `UserErrorDisableSoftDeleteNotAllowed`, and the only way back is to delete the vault and create it again (Troubleshooting, Issue 3). Do not open the Portal's **+ Create** for this vault.

> [!NOTE]
> `New-AzDataProtectionBackupVault ... -SoftDeleteState Off` (Az.DataProtection 3.0.1) fails: `This API version requires backup vaults to have the soft delete setting configured to Enable Always-On Soft Delete`, and no vault is created. The cmdlet calls an API version that refuses Off. Microsoft Learn's [secure by default](https://learn.microsoft.com/azure/backup/secure-by-default) article says that in the preview regions older API versions can still disable soft delete; the Bicep and the request below use `2024-04-01`.

#### Azure PowerShell

```powershell
$subscriptionId = (Get-AzContext).Subscription.Id
$body = @{
  location   = 'swedencentral'
  identity   = @{ type = 'SystemAssigned' }
  tags       = @{ Project = 'SkyCraft'; Environment = 'Platform'; CostCenter = 'MSDN'; Owner = '<your name>' }
  properties = @{
    storageSettings  = @(@{ datastoreType = 'VaultStore'; type = 'LocallyRedundant' })
    securitySettings = @{ softDeleteSettings = @{ state = 'Off'; retentionDurationInDays = 14 } }
  }
} | ConvertTo-Json -Depth 6
$response = Invoke-AzRestMethod -Method PUT -Payload $body `
  -Path "/subscriptions/$subscriptionId/resourceGroups/platform-skycraft-swc-rg/providers/Microsoft.DataProtection/backupVaults/platform-skycraft-swc-bv?api-version=2024-04-01"
$response.StatusCode   # 2xx: ARM accepted the request
Get-AzDataProtectionBackupVault -ResourceGroupName platform-skycraft-swc-rg -VaultName platform-skycraft-swc-bv   # repeat until it returns the vault
```

The Bicep path (`scripts/Deploy-Bicep.ps1`) creates the same vault: `avm/res/data-protection/backup-vault` with `softDeleteSettings: { state: 'Off' }` (`bicep/main.bicep`). The Bicep vault also carries `monitoringSettings`, the module's default for job-failure alerts, which the ARM request above does not set: the two paths end with different vault settings, and `Deploy-Bicep.ps1 -WhatIf` after the request lists it as a change.

Then look at it in the Portal: search for **Backup vaults** → `platform-skycraft-swc-bv` → under **Manage** (expand it if it is collapsed), click **Properties**. **Soft delete** reads **Disabled** (Off). On a vault created in the Portal it reads enabled with a 14-day retention: deleted backup data is kept for 14 to 180 days and can be undeleted in that time, which is what production wants. Microsoft Learn says the option to turn it off may go once secure by default reaches general availability in the region; `Test-Lab.ps1` will then accept On and AlwaysOn (#376).

**Expected Result**: `platform-skycraft-swc-bv` exists in Sweden Central with locally-redundant storage, a system-assigned identity, soft delete **Off** and the four tags.

### Step 5.2.5: Configure Blob Backup

Create the blob backup **policy**, then grant the vault identity access and protect the storage account.

**a. Create the blob backup policy**

A blob backup policy has two tiers. **Operational backup** keeps the data in the storage account itself (point-in-time restore over blob versions, soft delete and change feed) and has no Azure Backup charge. **Vaulted backup** copies the data into the Backup vault on a schedule and is billed: a protected instance fee of about 13 USD a month for the account (Azure Blob Protected Instance, Sweden Central, Azure retail price list read 2026-10-28), plus vault storage per GB and write operations per 10,000. The lab uses operational backup only.

First look at the Portal's form, without creating anything:

1. Open `platform-skycraft-swc-bv` → **Manage** → **Backup policies** (expand the group if it is collapsed).
2. Click **+ Add**.
3. Enter any name (for example `throwaway`: **Next** does not continue without one), Datasource type: **Azure Blobs (Azure Storage)** → **Next**.
4. On the schedule and retention tab, *Operational backup* (30 days) is ticked, and so is *Vaulted backup* (daily, 90 days in Vault-standard), greyed out: a new policy made in the Portal cannot drop the vaulted tier.
5. Close the wizard with the **X** at its top right. Do not create the policy here.

Create the policy with the lab's script instead. It sets every rule itself: one retention rule, 30 days in the OperationalStore, and no vaulted rule. It does not take the defaults of `Get-AzDataProtectionPolicyTemplate`, which now ship a vaulted weekly rule with 7 days in the VaultStore.

```powershell
.\scripts\New-LabBlobBackup.ps1 -PolicyOnly
```

The heart of what it sends (`scripts/New-LabBlobBackup.ps1`):

```powershell
$blobPolicy = Get-AzDataProtectionPolicyTemplate -DatasourceType AzureBlob      # object types only
$rule = @($blobPolicy.PolicyRule | Where-Object ObjectType -eq 'AzureRetentionRule')[0]
$rule.Name = 'Default'; $rule.IsDefault = $true
$rule.Lifecycle = @(New-AzDataProtectionRetentionLifeCycleClientObject -SourceDataStore OperationalStore `
    -SourceRetentionDurationType Days -SourceRetentionDurationCount 30)
$blobPolicy.PolicyRule = @($rule)                                              # no AzureBackupRule: nothing vaulted
New-AzDataProtectionBackupPolicy -ResourceGroupName platform-skycraft-swc-rg -VaultName platform-skycraft-swc-bv `
    -Name SkyCraft-Blob-Policy -Policy $blobPolicy
```

> [!WARNING]
> A backup policy cannot be changed after it is created (`UserErrorBMSUpdatePolicyNotSupported`), and, if you kept Lab 1.3's lock on `platform-skycraft-swc-rg`, the lock blocks deleting one. A `SkyCraft-Blob-Policy` created in the Portal by mistake keeps its billed vaulted rule until you delete it: see Troubleshooting, Issue 5.

**b. Grant the Backup Vault identity access to the storage account**

The Backup Vault uses its **system-assigned managed identity** to read and protect blob data. Assign these two roles to that identity, scoped to `prodskycraftswcsa`:

| Role                                   | Why                                                                       |
| :------------------------------------- | :------------------------------------------------------------------------ |
| **Storage Account Backup Contributor** | Lets the vault configure and manage operational backup on the account.    |
| **Storage Blob Data Owner**            | Lets the vault access blob data for protection.                           |

Assign one role at a time. The wizard's **Review + assign** button first opens its review tab; select it there again to assign the role.

1. Navigate to `prodskycraftswcsa` (resource group `prod-skycraft-swc-rg`) → **Access Control (IAM)** → **+ Add** → **Add role assignment**.
2. **Storage Account Backup Contributor** → **Next** → Assign access to: **Managed identity** → **+ Select members** → choose the Backup vault type in the pane's managed identity list → `platform-skycraft-swc-bv` → **Select** → **Review + assign** → **Review + assign**.
3. **+ Add** → **Add role assignment** → **Storage Blob Data Owner** → **Next** → Assign access to: **Managed identity** → **+ Select members** → choose the Backup vault type in the pane's managed identity list → `platform-skycraft-swc-bv` → **Select** → **Review + assign** → **Review + assign**.

> [!NOTE]
> Allow ~5 minutes for the role assignments to propagate before the next step, or it may fail with `UserErrorMissingRequiredPermissions`.

**c. Configure backup (create the backup instance)**

1. Open `platform-skycraft-swc-bv` → **+ Backup**.
2. Datasource type: **Azure Blobs (Azure Storage)**.
3. Backup policy: `SkyCraft-Blob-Policy`.
4. Select the storage account: `prodskycraftswcsa`.
5. **Review + configure** to create the **backup instance** that protects the account.

> [!TIP]
> Run without `-PolicyOnly`, `New-LabBlobBackup.ps1` also performs steps **b** and **c** (role assignments + backup instance); the portal flow above is the manual equivalent. It is also the Bicep path's next step after `Deploy-Bicep.ps1`.

**Expected Result**: `SkyCraft-Blob-Policy` is listed under **Backup policies** with operational backup only (30 days), and `prodskycraftswcsa` is listed as a backup instance of `platform-skycraft-swc-bv`.

---

## 📖 Section 4: Azure Site Recovery & Cross-Region (45 min)

### Step 5.2.6: Enable Replication

Site Recovery copies `dev-skycraft-swc-world-vm` to a second region, so that losing Sweden Central still leaves a copy to start. It replicates the world VM, not the auth VM: the auth VM is encrypted with Azure Disk Encryption, and the wizard then asks for a target key vault and a copy of its secrets before it replicates.

> **SkyCraft Choice**: We replicate to **North Europe** because Lab 1.3 allows only Sweden Central and North Europe, and the wizard's default, East US, is denied. Everything the replication needs goes into **one** tagged group that you create first: Site Recovery's own default groups are created without tags, and Lab 1.3's `Require-Environment-Tag-RG` assignment denies them.

The initial replication of the two disks (30 GB and 64 GB) took 45 to 70 minutes in live runs, not the 15 to 30 minutes older guides promise. Start it first and do Steps 5.2.8 and 5.2.9 while it runs.

**a. Create the target resource group**

#### Target group: Azure Portal (GUI)

1. Search for **Resource groups** → **+ Create**:

   | Field          | Value                                                                                          |
   | :------------- | :--------------------------------------------------------------------------------------------- |
   | Resource group | `platform-skycraft-neu-asr-rg`                                                                 |
   | Region         | **North Europe**                                                                               |
   | Tags           | `Project` = `SkyCraft`, `Environment` = `Platform`, `CostCenter` = `MSDN`, `Owner` = your name |

2. **Review + create** → **Create**.

#### Target group: Azure PowerShell and Bicep

The group is created in the Az PowerShell context that the lab's scripts use, so there is no Azure CLI block: the CLI can be signed in to a different subscription.

```powershell
New-AzResourceGroup -Name platform-skycraft-neu-asr-rg -Location northeurope `
  -Tag @{ Project = 'SkyCraft'; Environment = 'Platform'; CostCenter = 'MSDN'; Owner = '<your name>' }
$tags = (Get-AzResourceGroup -Name platform-skycraft-neu-asr-rg).Tags
$asrVault = New-AzRecoveryServicesVault -ResourceGroupName platform-skycraft-neu-asr-rg -Name platform-skycraft-neu-asr-rsv -Location northeurope -Tag $tags
Set-AzRecoveryServicesBackupProperty -Vault $asrVault -BackupStorageRedundancy LocallyRedundant
```

The Bicep path does both: `bicep/main.bicep` creates the group and the vault `platform-skycraft-neu-asr-rsv` through `avm/res/resources/resource-group` and `avm/res/recovery-services/vault`. The Portal wizard creates its own vault in the group, so the Portal path needs no vault of its own.

**Expected Result**: `platform-skycraft-neu-asr-rg` exists in North Europe with its four tags.

**b. Check the kernel**

Site Recovery's Mobility service accepts an Ubuntu VM only when the full version of the running kernel is on its list. A VM from `Deploy-Bicep.ps1` of Lab 3.2 boots `7.0.0-1020-azure`, which Site Recovery accepted in Sweden Central on 2026-12-27. Open `dev-skycraft-swc-world-vm` and, under **Operations** (expand it if it is collapsed), click **Run command** → **RunShellScript**, and run:

```bash
uname -r
```

The output must be a kernel on the [supported kernels list](https://github.com/Azure/Azure-SiteRecovery/tree/main/MobilityAgent/AzureToAzure/SupportedKernels) for Ubuntu 24.04. The lists differ per Mobility service version, and the version that Azure installs in your region can be older than the newest folder. A VM that you built in the Portal got the newest image, which booted the unlisted `7.0.0-1027-azure` on 2026-12-26: Troubleshooting Issue 7 shows how to boot a listed kernel. Replication of an unlisted kernel fails with `ASRMobilityServiceKernelNotSupportedV2`.

**c. Enable replication**

#### Replication: Azure Portal (GUI)

1. Open `dev-skycraft-swc-world-vm` and, under **Backup + disaster recovery** (expand it if it is collapsed), click **Disaster recovery**.
2. On the **Basics** tab set **Target region** to **North Europe** (the default is East US), then click **Next: Advanced settings**.
3. On the **Advanced settings** tab, review what Site Recovery creates. Set:

   | Field                   | Value                                                                                                         |
   | :---------------------- | :------------------------------------------------------------------------------------------------------------ |
   | VM resource group       | `platform-skycraft-neu-asr-rg` (the default is a new group `<source group>-asr` without tags)                  |
   | Vault resource group    | `platform-skycraft-neu-asr-rg` (the default is a new group `Site-recovery-vault-RG` without tags)              |
   | Update settings         | **Allow ASR to manage**, and click **Create** under **Automation account** before you go on                   |

   Leave the other fields as proposed: the wizard creates the target virtual network, the cache storage account in Sweden Central and the replica disks in the group. Without a click on **Create**, the wizard stops with "You have selected to create new automation account. Click on create to proceed".
4. Click **Review + Start replication**, then **Start replication**.
5. Open the VM's **Disaster recovery** page again and wait until the replication status reads **Protected**. Allow about 45 to 75 minutes.

#### Replication: Azure PowerShell

```powershell
.\scripts\Enable-SiteRecovery.ps1
```

The script is the Portal wizard in Az PowerShell, ending in the same state. It checks that the group is tagged and holds the vault, then creates what is missing (the target VNet `platform-skycraft-neu-asr-vnet` with `WorldSubnet`, the cache storage account, both fabrics and protection containers, the 24-hour replication policy, the container and network mappings in both directions), enables replication of both disks into the group, waits for **Protected** and sets the failover VM size to the size of the source VM, or to the nearest size your subscription may use in North Europe. On a vault that Bicep created it first adds the vault's extended information, which the Portal and PowerShell add themselves and without which `Set-AzRecoveryServicesAsrVaultContext` fails with `Object reference not set to an instance of an object`. It asks before it starts; `-Force` skips the question. It does not create the automation account: that account only keeps the Mobility service up to date.

#### Replication: Azure CLI and Bicep

Azure CLI has no complete equivalent for Site Recovery; use the Portal or Az PowerShell for the replication itself. The Bicep path is `.\scripts\Deploy-Bicep.ps1`: the template creates the group and the vault, and the script then runs `Enable-SiteRecovery.ps1 -Force`. The replication needs fabrics, protection containers, a policy and mappings first, each an asynchronous job, so a script creates them with an existence check, as it does for the backup policies (`docs/bicep-standards.md` section 10.4).

**Expected Result**: `platform-skycraft-neu-asr-rg` holds the vault, the cache storage account, the target virtual network and the replica disks, all tagged or inheriting `Project` from Lab 1.3's `Inherit-Project-Tag` assignment, and the replication of `dev-skycraft-swc-world-vm` reads **Protected** with a healthy status. If the Activity Log shows a denied write of `NetworkWatcher_northeurope` in `NetworkWatcherRG`, it is Azure switching Network Watcher on for the new region, and the replication does not depend on it.

---

### Step 5.2.7: Perform Test Failover (optional)

A test failover starts a copy of the VM from a recovery point in the target region, in a network of your choice, and leaves the source VM and the replication untouched. You prove the copy boots, then clean it up so that it stops costing money.

> **This step is optional.** The lab ends when the replication reads **Protected** (Step 5.2.6) and `scripts/Test-Lab.ps1` passes: neither needs a test failover, and no later step depends on one. The failover VM starts in North Europe, so the size you start must be offered to your subscription there and must fit the free cores of its quota. A Free Trial subscription often cannot do that: `Standard_B2ls_v2` is not offered in North Europe, the core quota is 4, every confidential size is refused, and Site Recovery's own default, `Standard_HC44rs`, needs 44 cores. If your subscription is like that, skip this step, or request core quota for North Europe under **Quotas** in the Portal and come back to it. `Enable-SiteRecovery.ps1` runs a test failover only with `-TestFailover`, and with that switch it stops with exit code 1 and a message when no size fits.

Site Recovery picks the recovery size of the copy itself, and its pick can be a size your quota cannot start: `Standard_HC44rs`, 44 cores, in the live run of 2026-10-31, against a limit of 4 cores. Set the size first: the size of the source VM when your subscription may use it in North Europe, else the nearest size it may use (2 vCPUs, at least the memory of the source, not a confidential size). A subscription can be barred from a size in one region: `Standard_B2ls_v2` was not offered in North Europe to the test subscription, and an update to a size Site Recovery cannot use fails with `The selected VM size '' does not support disk controller type 'SCSI'`, whatever the size.

#### Test failover: Azure Portal (GUI)

1. Open the Recovery Services vault in `platform-skycraft-neu-asr-rg` (the one the wizard created; the Bicep and Az PowerShell paths name it `platform-skycraft-neu-asr-rsv`) and, under **Protected items** (expand it if it is collapsed), click **Replicated items** → `dev-skycraft-swc-world-vm`.
2. Click **General** → **Compute** → **Edit** (enabled only once the item reads **Protected**), set **Size** to the size of the source VM (`Standard_B2ls_v2` unless you resized it in Lab 3.2) → **Save**. If your subscription is not offered that size in North Europe, choose the closest size with 2 vCPUs and enough memory that it is offered, and not a confidential `DC` or `EC` size: Site Recovery refused every one of those in the live run.
3. Click **Test Failover**:

   | Field                | Value                                                              |
   | :------------------- | :----------------------------------------------------------------- |
   | Recovery point       | **Latest processed (low RTO)**                                     |
   | Azure virtual network | the virtual network in `platform-skycraft-neu-asr-rg`             |

4. Click **OK** and open the job under **Site Recovery jobs**. It took under 3 minutes in a live run.
5. Open **Virtual machines**: `dev-skycraft-swc-world-vm-test` runs in North Europe, in the target network's `WorldSubnet`, with the source VM's tags.
6. In Azure Portal, search for **Resource groups**
7. Click **platform-skycraft-neu-asr-rg**
8. Click the Recovery Services vault of item 1 and, under **Protected items** (expand it if it is collapsed), click **Replicated items** → `dev-skycraft-swc-world-vm`.
9. Click **Cleanup test failover**, tick **Testing is complete. Delete test failover virtual machine(s)** → **OK**.

#### Test failover: Azure PowerShell

```powershell
$vault = Get-AzRecoveryServicesVault -ResourceGroupName platform-skycraft-neu-asr-rg | Select-Object -First 1
Set-AzRecoveryServicesAsrVaultContext -Vault $vault | Out-Null
$item = foreach ($fabric in Get-AzRecoveryServicesAsrFabric) {
  foreach ($container in Get-AzRecoveryServicesAsrProtectionContainer -Fabric $fabric) {
    Get-AzRecoveryServicesAsrReplicationProtectedItem -ProtectionContainer $container | Where-Object FriendlyName -eq 'dev-skycraft-swc-world-vm'
  }
}
$size = (Get-AzVM -ResourceGroupName dev-skycraft-swc-rg -Name dev-skycraft-swc-world-vm).HardwareProfile.VmSize
Set-AzRecoveryServicesAsrReplicationProtectedItem -InputObject $item -Size $size
$vnet = Get-AzVirtualNetwork -ResourceGroupName platform-skycraft-neu-asr-rg | Select-Object -First 1
Start-AzRecoveryServicesAsrTestFailoverJob -ReplicationProtectedItem $item -Direction PrimaryToRecovery -AzureVMNetworkId $vnet.Id
# When the job has succeeded and you have looked at the test VM:
Start-AzRecoveryServicesAsrTestFailoverCleanupJob -ReplicationProtectedItem $item -Comment 'Lab 5.2 test failover'
```

If the size update fails, check whether the subscription may use that size in North Europe: `Get-AzComputeResourceSku -Location northeurope | Where-Object Name -eq $size` shows a restriction `NotAvailableForSubscription` when it may not, and `$size` must then be a size without one, and not a confidential one (Troubleshooting, Issue 9). `.\scripts\Enable-SiteRecovery.ps1 -TestFailover` does this itself: it keeps the source size when the subscription may use it and has the quota, else takes the nearest non-confidential size it may use, says so, prints the size of the test VM and runs the cleanup. If no size can be set it exits 1 before the test failover, because the default size would fail on the core quota.

#### Test failover: Azure CLI and Bicep

Azure CLI has no complete equivalent; use the Portal or Az PowerShell. The Bicep path ends with the replication that `Deploy-Bicep.ps1` started. To also run the optional test failover, run `.\scripts\Enable-SiteRecovery.ps1 -TestFailover`, which is idempotent: it finds that replication.

**Expected Result** (only if you ran the optional test failover): The test failover job reads **Succeeded**, `dev-skycraft-swc-world-vm-test` ran in North Europe in the size of the source VM (or the nearest size your subscription may use there), and after the cleanup it is gone from **Virtual machines** while the replication still reads **Protected**.

---

## 📖 Section 5: Reports & Alerts (15 min)

### Step 5.2.8: Configure Backup Reports

Backup reports are built from **diagnostic settings** on the vaults: each vault streams its backup logs to a Log Analytics workspace, and **Resiliency** (formerly Backup center, then Azure Business Continuity Center) renders the workbooks from that data. Create one diagnostic setting per vault, with the names below - `scripts/Test-Lab.ps1` looks them up by name.

> [!NOTE]
> If `Deploy-Bicep.ps1` has already run, both settings exist: open them with **Edit setting** instead of adding new ones. Azure refuses a second setting that sends an overlapping category to the same workspace. A `rsv-backup-reports-diag` left by an older version of this lab still carries the legacy `AzureBackupReport` category - uncheck it and check the two missing ones; re-running `Deploy-Bicep.ps1` replaces the category list the same way.

**a. Recovery Services Vault → `rsv-backup-reports-diag`**

1. Open `platform-skycraft-swc-rsv` and, under **Monitoring** (expand it if it is collapsed), click **Diagnostic settings** → **+ Add diagnostic setting**.
2. Diagnostic setting name: `rsv-backup-reports-diag`
3. Under **Logs**:
   - Check **Core Azure Backup Data** (`CoreAzureBackup`)
   - Check **Addon Azure Backup Job Data** (`AddonAzureBackupJobs`)
   - Check **Addon Azure Backup Policy Data** (`AddonAzureBackupPolicy`)
   - Check **Addon Azure Backup Storage Data** (`AddonAzureBackupStorage`)
   - Check **Addon Azure Backup Protected Instance Data** (`AddonAzureBackupProtectedInstance`)
   - Check **Azure Backup Operations** (`AzureBackupOperations`)
   - Leave **Azure Backup Reporting Data** (`AzureBackupReport`) unchecked

   Backup reports needs the six checked categories. Azure Backup Reporting Data is the legacy event: it flows only in **Azure diagnostics** mode, and with **Resource specific** selected it sends no data. The info box above the categories lists the resource-specific tables the setting fills, `AddonAzureBackupAlerts` among them; there is nothing to check for it.
4. Check **Send to Log Analytics workspace**.
5. Log Analytics workspace: `platform-skycraft-swc-law`.
6. Destination table: select **Resource specific**.
7. Click **Save**.

**b. Backup Vault → `bv-backup-reports-diag`**

1. Open `platform-skycraft-swc-bv` and, under **Monitoring + reporting** (expand it if it is collapsed), click **Diagnostic settings** → **+ Add diagnostic setting**.
2. Diagnostic setting name: `bv-backup-reports-diag`
3. Under **Logs**, check **Core Azure Backup Data**, **Addon Azure Backup Job Data**, **Addon Azure Backup Policy Data** and **Addon Azure Backup Protected Instance Data** - a Backup Vault has no legacy `AzureBackupReport` event, and no `AddonAzureBackupStorage` because its storage data is already in Core and Protected Instance. Leave the **Health** metric (under **Metrics**) unchecked - Backup reports does not use it, and the Bicep path does not enable it.
4. Check **Send to Log Analytics workspace**.
5. Log Analytics workspace: `platform-skycraft-swc-law`.

   There is no **Destination table** option here. The Portal stores this setting with destination type `AzureDiagnostics`; the Azure CLI, Azure PowerShell and Bicep paths store `Dedicated`. `Deploy-Bicep.ps1 -WhatIf` after a Portal build lists the difference.
6. Click **Save**.

#### Azure CLI

```azurecli
LAW=$(az monitor log-analytics workspace show -g platform-skycraft-swc-rg -n platform-skycraft-swc-law --query id -o tsv)
RSV=$(az backup vault show -g platform-skycraft-swc-rg -n platform-skycraft-swc-rsv --query id -o tsv)
BV=$(az dataprotection backup-vault show -g platform-skycraft-swc-rg -v platform-skycraft-swc-bv --query id -o tsv)

az monitor diagnostic-settings create --name rsv-backup-reports-diag --resource "$RSV" \
  --workspace "$LAW" --export-to-resource-specific true \
  --logs '[{"category":"CoreAzureBackup","enabled":true},{"category":"AddonAzureBackupJobs","enabled":true},{"category":"AddonAzureBackupPolicy","enabled":true},{"category":"AddonAzureBackupStorage","enabled":true},{"category":"AddonAzureBackupProtectedInstance","enabled":true},{"category":"AzureBackupOperations","enabled":true}]'

az monitor diagnostic-settings create --name bv-backup-reports-diag --resource "$BV" \
  --workspace "$LAW" --export-to-resource-specific true \
  --logs '[{"category":"CoreAzureBackup","enabled":true},{"category":"AddonAzureBackupJobs","enabled":true},{"category":"AddonAzureBackupPolicy","enabled":true},{"category":"AddonAzureBackupProtectedInstance","enabled":true}]'
```

#### Azure PowerShell

```powershell
$law = Get-AzOperationalInsightsWorkspace -ResourceGroupName platform-skycraft-swc-rg -Name platform-skycraft-swc-law
$rsv = Get-AzRecoveryServicesVault -ResourceGroupName platform-skycraft-swc-rg -Name platform-skycraft-swc-rsv
$bv  = Get-AzDataProtectionBackupVault -ResourceGroupName platform-skycraft-swc-rg -VaultName platform-skycraft-swc-bv

$core = 'CoreAzureBackup', 'AddonAzureBackupJobs', 'AddonAzureBackupPolicy', 'AddonAzureBackupProtectedInstance'
$rsvLogs = ($core + 'AddonAzureBackupStorage', 'AzureBackupOperations') | ForEach-Object { New-AzDiagnosticSettingLogSettingsObject -Category $_ -Enabled $true }
$bvLogs  = $core | ForEach-Object { New-AzDiagnosticSettingLogSettingsObject -Category $_ -Enabled $true }

New-AzDiagnosticSetting -Name rsv-backup-reports-diag -ResourceId $rsv.ID -WorkspaceId $law.ResourceId -LogAnalyticsDestinationType Dedicated -Log $rsvLogs
New-AzDiagnosticSetting -Name bv-backup-reports-diag  -ResourceId $bv.Id  -WorkspaceId $law.ResourceId -LogAnalyticsDestinationType Dedicated -Log $bvLogs
```

**c. Read the reports**

1. Search for **Resiliency** and, under **Backup and recovery**, click **Reports**.
2. **Reports** opens a gallery of workbooks: open **Backup Reports (consolidated)** and choose `platform-skycraft-swc-law` as the workspace inside it.
3. The **Backup Instances** tab shows protection status across both vaults. It stays empty until data arrives, up to 24 hours after the settings are created.

**Expected Result**: Each vault lists one diagnostic setting targeting `platform-skycraft-swc-law`; `Test-Lab.ps1` reports both `[Diagnostic Settings]` checks as PASS.

### Step 5.2.9: Review Alerts

Azure Backup raises built-in Azure Monitor alerts on the vault. No alert rule of yours fires them, so there is no rule to attach an action group to: an **alert processing rule** adds the action group to the alerts that match it.

**a. Review the alerts**

1. Search for **Resiliency** and, under **Backup and recovery**, click **Alerts**.
2. Verify if any Critical or Warning alerts exist. After `Deploy-Bicep.ps1` expect one built-in alert on `platform-skycraft-swc-rsv` (a policy you created in the Portal with 2 days from the start raises none):
   - **Modify policy with shorter retention** (0 - Critical) - raised because `Deploy-Bicep.ps1` shortens instant-restore retention to 2 days after creating the Enhanced policy. Expected; it is a security alert about the change, not a failure.

   A **Backup Failure** (1 - Error) alert is **not** expected. It means a VM has no recovery point; open the failed job (under **Monitoring** (expand it if it is collapsed), click **Backup jobs**) and see Troubleshooting, Issues 2 and 4.

**b. E-mail the Critical alerts with an alert processing rule**

1. On the **Alerts** page, click **Manage alerts** → **Manage alert processing rules** → **+ Create**.
2. **Scope** tab: **+ Select scope** → `platform-skycraft-swc-rsv` → **Apply**. Under **Filter**, add **Severity** **Equals** **Sev0** (Critical).
3. **Rule settings** tab: set **Rule type** to **Apply action group**. The form defaults to *Suppress notifications*, which would silence these alerts instead. Then **+ Select action group** → `skycraft-ops-ag` (Lab 5.1) → **Select**.
4. **Scheduling** tab: **Always**.
5. **Details** tab: resource group `platform-skycraft-swc-rg`, rule name `skycraft-backup-critical-apr`, description `Send Critical alerts of platform-skycraft-swc-rsv to skycraft-ops-ag`, **Enable rule upon creation**: checked. The rule has no region; like the action group it is global.
6. **Tags** tab: `Project` = `SkyCraft`, `Environment` = `Platform`, `CostCenter` = `MSDN`, `Owner` = your name.
7. **Review + create** → **Create**.

`skycraft-ops-ag` e-mails the address you gave it in Lab 5.1 (Step 5.1.5); for a test address use one at `example.com`, a domain reserved for documentation.

#### Azure CLI

```azurecli
RSV=$(az backup vault show -g platform-skycraft-swc-rg -n platform-skycraft-swc-rsv --query id -o tsv)
AG=$(az monitor action-group show -g platform-skycraft-swc-rg -n skycraft-ops-ag --query id -o tsv)
az monitor alert-processing-rule create --name skycraft-backup-critical-apr --resource-group platform-skycraft-swc-rg \
  --scopes "$RSV" --rule-type AddActionGroups --action-groups "$AG" --filter-severity Equals Sev0 \
  --description "Send Critical alerts of platform-skycraft-swc-rsv to skycraft-ops-ag" \
  --tags Project=SkyCraft Environment=Platform CostCenter=MSDN Owner="<your name>"
```

#### Azure PowerShell

```powershell
$rsv = Get-AzRecoveryServicesVault -ResourceGroupName platform-skycraft-swc-rg -Name platform-skycraft-swc-rsv
$ag  = Get-AzActionGroup -ResourceGroupName platform-skycraft-swc-rg -Name skycraft-ops-ag
# Az.AlertsManagement is a separate module, not part of Az: install it once.
Install-Module Az.AlertsManagement -Scope CurrentUser
# -Enabled and -FilterSeverity take strings
Set-AzAlertProcessingRule -ResourceGroupName platform-skycraft-swc-rg -Name skycraft-backup-critical-apr `
  -Scope $rsv.ID -AlertProcessingRuleType AddActionGroups -ActionGroupId $ag.Id -FilterSeverity 'Equals:Sev0' `
  -Enabled 'True' -Description 'Send Critical alerts of platform-skycraft-swc-rsv to skycraft-ops-ag' `
  -Tag @{ Project = 'SkyCraft'; Environment = 'Platform'; CostCenter = 'MSDN'; Owner = '<your name>' }
```

**Preview - the Bicep path** (`bicep/main.bicep`):

```bicep
module modAlertProcessingRule 'br/public:avm/res/alerts-management/action-rule:0.2.4' = {
  name: 'bcdr-apr-deployment'
  scope: resourceGroup('platform-skycraft-swc-rg')
  params: {
    name: 'skycraft-backup-critical-apr'
    scopes: [ modRecoveryServicesVault.outputs.resourceId ]
    conditions: [ { field: 'Severity', operator: 'Equals', values: [ 'Sev0' ] } ]
    actions: [ { actionType: 'AddActionGroups', actionGroupIds: [ varActionGroupId ] } ]  // skycraft-ops-ag
    ...
  }
}
```

**Expected Result**: `skycraft-backup-critical-apr` is listed under **Manage alert processing rules**, enabled, with **Rule type** **Apply action group** (`skycraft-ops-ag`) and scope `platform-skycraft-swc-rsv`; `Test-Lab.ps1` reports the four `[Alert Processing Rule]` checks as PASS.

---

## 📖 Section 6: Recovery Simulation (15 min)

### Good to know: File Recovery

Azure Backup can restore single files from a recovery point without restoring the whole VM. In the vault, under **Protected items** (expand it if it is collapsed), open **Backup items** → **Azure Virtual Machine** → the VM → **File Recovery**, select a recovery point and click **Download Script**. The script mounts the recovery point's disks on the machine where it runs, and **Unmount Disks** on the same pane closes the connection. It does not work on an ADE-encrypted VM such as the auth VM.

This lab does not exercise it. In the live tests on Ubuntu 22.04 and 24.04 the script needed manual workarounds (the multipath service held the disk copy, so the volume had to be mounted by hand from `/dev/mapper`, and an unformatted data disk made the script ask a question it could not get answered from Run command), and the result does not repay the time. The supported procedure is in the Microsoft Learn article under Additional Resources.

---

## 📦 What This Lab Leaves Behind

`tools/lab-cycle-manifest.psd1` lists no lab that depends on Lab 5.2, but Lab 5.2 changes resources of earlier labs, and some of that outlives its cleanup.

| Left behind | Where | What it does in later labs |
| --- | --- | --- |
| Point-in-time restore (30 days), versioning and the change feed, which blob backup turned on. Soft delete for blobs stays locked at 35 days while the backup exists | `prodskycraftswcsa` (Lab 4.1) | The Data protection page is greyed out; until point-in-time restore is off, `Deploy-Bicep.ps1` of Labs 4.1, 4.2 and 4.4 stops before it deploys, because ARM refuses their 7 days of blob soft delete. Lab 4.2's `Test-Lab.ps1` accepts the longer retention while point-in-time restore is on. `scripts/Remove-LabResource.ps1` removes the backup instance and then turns point-in-time restore off; versioning and the change feed stay on until Lab 4.2's cleanup |
| The Key Vault Administrator role of the Microsoft Entra app *Backup Management Service* (only if Lab 3.2's auth VM is encrypted with Azure Disk Encryption; Step 5.2.3a) | `dev-skycraft-swc-kv` (Lab 3.2) | Nothing breaks. The cleanup keeps the role, and says so |
| The daily VM backup of the two Lab 3.2 VMs (protected-instance fee plus snapshot storage; no price is listed here), the Recovery Services vault `platform-skycraft-swc-rsv` and the Backup vault `platform-skycraft-swc-bv` | `platform-skycraft-swc-rg` | Billed for as long as they exist. `Remove-LabResource.ps1` removes both vaults, the protected items with their data and the instant-restore snapshot group |
| Site Recovery replication of `dev-skycraft-swc-world-vm` and its target group `platform-skycraft-neu-asr-rg` (replica disks, cache storage account, target VNet; no price is listed here) | North Europe | Billed while it replicates. `Remove-LabResource.ps1` disables the replication and deletes the target group |
| Diagnostic settings on the two vaults (Step 5.2.8) | `platform-skycraft-swc-rg` | They re-attach to the next vault created with the same id. `Remove-LabResource.ps1` removes them before it deletes each vault |

---

## ✅ Lab Checklist

- [ ] Vault `platform-skycraft-swc-rsv` deployed in Sweden Central, locally-redundant, tagged
- [ ] Backup policy `SkyCraft-Daily-Prod` created with 30-day retention, instant-restore snapshots in the tagged `platform-skycraft-swc-rpc1-rg`
- [ ] Only if the auth VM is encrypted with Azure Disk Encryption: *Backup Management Service* holds **Key Vault Administrator** on `dev-skycraft-swc-kv`
- [ ] `dev-skycraft-swc-auth-vm` and `dev-skycraft-swc-world-vm` registered for backup
- [ ] Each first backup job shows **Take Snapshot** **Completed**, and no job is **Failed**
- [ ] Backup Vault `platform-skycraft-swc-bv` with soft delete **Off**, created with the ARM request of Step 5.2.4 or the Bicep
- [ ] `SkyCraft-Blob-Policy` (operational only, 30 days, no vaulted rule) protecting `prodskycraftswcsa`
- [ ] Diagnostic settings `rsv-backup-reports-diag` and `bv-backup-reports-diag` send backup logs to `platform-skycraft-swc-law`
- [ ] Alert processing rule `skycraft-backup-critical-apr` applies `skycraft-ops-ag` to the vault's Critical alerts
- [ ] Target group `platform-skycraft-neu-asr-rg` in North Europe, tagged, holding the Site Recovery vault
- [ ] Replication of `dev-skycraft-swc-world-vm` is **Protected** and healthy
- [ ] Optional, only if you ran Step 5.2.7: the test failover succeeded in the size of the source VM and its test VM was cleaned up
- [ ] Detailed verification performed (see checklist)

**For detailed verification**, see [lab-checklist-5.2.md](lab-checklist-5.2.md)

---

## 🔧 Troubleshooting

### Issue 1: Deployment of Vault Fails

**Symptom**: "Resource provider not registered" error.

**Solution**:

- Ensure `Microsoft.RecoveryServices` provider is registered in your subscription.
- Navigate to **Subscription** → **Resource Providers** → Register `Microsoft.RecoveryServices`.

### Issue 2: The VM backup job fails with `UserErrorRequestDisallowedByPolicy`

**Symptom**: The backup of a VM ends **Failed** within seconds with error 400211, *An invalid policy is configured on the VM which is preventing Snapshot operation*, and Resiliency raises a **Backup Failure** alert. `Deploy-Bicep.ps1` and `Test-Lab.ps1` report the failed job.

**Root Cause**: A Lab 1.3 deny refused a resource Azure Backup creates for the snapshot. The Activity Log shows it as `Microsoft.Authorization/policies/deny/action` and names the resource:

- `AzureBackupRG_swedencentral_1`, denied by `Require-Environment-Tag-RG`: the backup policy names no snapshot resource group, so Azure Backup creates its own, without tags. A policy created before this lab named the group (issue #184) behaves this way.
- `Microsoft.Compute/restorePointCollections/AzureBackup_<vm>_<n>` in `platform-skycraft-swc-rpc1-rg`, denied by `Enforce-Project-Tag`: the collection has no tags of its own and gets `Project` only from Lab 1.3's `Inherit-Project-Tag` assignment, which copies it from the group. Without that assignment, or with `Project` missing on the group, the collection is refused.

**Solution**: Give the policy a tagged snapshot group, as in Step 5.2.2:

1. Create `platform-skycraft-swc-rpc1-rg` with the SkyCraft tags (Step 5.2.2, step 1), or re-run `Deploy-Bicep.ps1`, which creates the group and updates the existing policy for you.
2. In the portal: open the vault and, under **Manage** (expand it if it is collapsed), click **Backup policies** → `SkyCraft-Daily-Prod` → **Modify**. At the bottom of the form, under **Azure Backup Resource Group**, fill in name `platform-skycraft-swc-rpc`, suffix `-rg` → **Update**.
3. Run **Backup now** again (Step 5.2.3 c, step 1).

If the Activity Log names the restore point collection, check that `platform-skycraft-swc-rpc1-rg` carries `Project` = `SkyCraft` and that Lab 1.3's `Inherit-Project-Tag` assignment exists (Lab 1.3 `Test-Lab.ps1`). A new assignment takes several minutes to apply. Do not delete Lab 1.3's assignments: Lab 1.3's `Test-Lab.ps1` checks them.

### Issue 3: The Backup vault's soft delete is AlwaysOn

**Symptom**: `Test-Lab.ps1` fails *Backup Vault soft delete is Off* with "state is AlwaysOn, which cannot be turned off", or `Update-AzDataProtectionBackupVault -SoftDeleteState Off` fails with `UserErrorDisableSoftDeleteNotAllowed: Cannot disable soft delete once set to AlwaysOn`.

**Root Cause**: The vault was created with the Portal's **+ Create**, which makes it AlwaysOn ("secure by default"). AlwaysOn is irreversible.

**Solution**:

1. Make sure the vault protects nothing yet (no backup instance; delete `prodskycraftswcsa`'s instance first if there is one).
2. If you kept Lab 1.3's lock `lock-no-delete-platform` on `platform-skycraft-swc-rg` (you skipped Lab 1.3, Step 1.3.14), it blocks the delete: remove it first, in the group's **Settings** → **Locks** → delete `lock-no-delete-platform`. Without that lock, go on with step 3.
3. Delete the vault: `Remove-AzDataProtectionBackupVault -ResourceGroupName platform-skycraft-swc-rg -VaultName platform-skycraft-swc-bv`. The deleted vault stays soft-deleted for its retention period; Azure still allows a new vault with the same name.
4. **Wait about a minute**, then create it again with the Bicep (`Deploy-Bicep.ps1`) or the request in Step 5.2.4; `New-AzDataProtectionBackupVault -SoftDeleteState Off` is refused (Step 5.2.4). Recreating it at once failed once in a live run with `Identity operation for resource ... failed ... BadRequest ... was not found`; the same command a minute later worked. Recreate the diagnostic setting `bv-backup-reports-diag` (Step 5.2.8 b) and the blob policy (Step 5.2.5 a): they went with the vault.
5. If you removed the lock in step 2, leave it off, as Lab 1.3, Step 1.3.14 does for the rest of the course. To put it back anyway, add it in the group's **Settings** (expand it if it is collapsed) → **Locks** → **+ Add**, name `lock-no-delete-platform`, type **Delete**.

### Issue 4: Enable backup fails with `400198 UserErrorKeyVaultPermissionsNotConfigured`

**Symptom**: The **ConfigureBackup** job of `dev-skycraft-swc-auth-vm` fails: *Azure Backup Service does not have sufficient permissions to Key Vault for Backup of Encrypted Virtual Machines.* `Deploy-Bicep.ps1` reports the same code.

**Root Cause**: The VM is encrypted with Azure Disk Encryption (Lab 3.2), and the Microsoft Entra app *Backup Management Service* has no role on `dev-skycraft-swc-kv`, or was granted it less than about two minutes earlier. Roles given to the vault's own identity do not help: VM backup reads the keys as that app.

**Solution**: Grant the role (Step 5.2.3 a), wait two minutes, and run *Enable backup* again. `Test-Lab.ps1` checks the role.

### Issue 5: `SkyCraft-Blob-Policy` has a vaulted rule

**Symptom**: `Test-Lab.ps1` fails *Blob policy has no vaulted backup rule*, or `New-LabBlobBackup.ps1` stops with "'SkyCraft-Blob-Policy' is not the lab's policy: vaulted backup rule ...". The vault starts billing a protected instance once the storage account is protected.

**Root Cause**: The policy was created in the Portal, which always adds **Vaulted backup** to a new blob policy. A policy cannot be updated in place (`UserErrorBMSUpdatePolicyNotSupported`).

**Solution**: Delete the policy (and the storage account's backup instance first, if it uses it), with Lab 1.3's lock lifted, if you kept it, as in Issue 3, step 2: `Remove-AzDataProtectionBackupPolicy -ResourceGroupName platform-skycraft-swc-rg -VaultName platform-skycraft-swc-bv -Name SkyCraft-Blob-Policy`. Then run `.\scripts\New-LabBlobBackup.ps1 -PolicyOnly` (Step 5.2.5 a).

### Issue 6: A script reports `MicrosoftGraphEndpointResourceId`

**Symptom**: `Deploy-Bicep.ps1` or `Test-Lab.ps1` fails to find the *Backup Management Service* app with "Authentication failed against resource MicrosoftGraphEndpointResourceId. User interaction is required"; `Deploy-Bicep.ps1` then grants no Key Vault role.

**Root Cause**: The app's object ID differs per tenant, so the scripts look it up in Microsoft Graph, and your tenant asks for interaction before it gives Azure PowerShell a Graph token.

**Solution**: Sign in with `Connect-AzAccount -AuthScope MicrosoftGraphEndpointResourceId` and run the script again (see [TROUBLESHOOTING.md](../../TROUBLESHOOTING.md)), or grant the role in the Portal (Step 5.2.3 a).

### Issue 7: Enabling replication fails with `ASRMobilityServiceKernelNotSupportedV2`

**Symptom**: The *Enable replication* job fails with `ASRMobilityServiceKernelNotSupportedV2`, naming the kernel of the VM (`6.8.0-1065-azure` on Ubuntu 22.04 in the live run of 2026-10-16) and kernels it supports. `Enable-SiteRecovery.ps1` reports the same job error.

**Root Cause**: For Ubuntu, the Mobility service compares the **full version of the running kernel** with its list; a newer stock kernel is unsupported until a hotfix lists it. On 2026-12-26 the list of Mobility service 9.69.8009.1 had `7.0.0-1020-azure` for Ubuntu 24.04, but not `7.0.0-1027-azure`, which the newest image booted ([Microsoft Learn's support matrix](https://learn.microsoft.com/azure/site-recovery/azure-to-azure-support-matrix) links the lists). Lab 3.2's Bicep pins image `24.04.202612110`, which boots `7.0.0-1020-azure`. A VM built in the Portal gets the newest image, and any VM that installed a newer kernel (an unattended upgrade) and restarted (a resize, Step 3.2.26) boots that one.

**Solution**: Boot a kernel that the failed job's error message names as supported. That list belongs to the Mobility service version Azure installed; the newest folder of the [supported kernels list](https://github.com/Azure/Azure-SiteRecovery/tree/main/MobilityAgent/AzureToAzure/SupportedKernels) can name kernels this version still refuses. The commands use `7.0.0-1020-azure`; replace it with the kernel you chose. With **Run command** → **RunShellScript** on `dev-skycraft-swc-world-vm`:

1. Read the running and the installed kernels: `uname -r; dpkg -l 'linux-image-*-azure' | grep '^ii'`.
2. Install that kernel, make it the GRUB default and restart. `set -e` stops before the restart if a command fails:

   ```bash
   set -e
   apt-get update
   apt-get install -y linux-image-7.0.0-1020-azure
   echo 'GRUB_DEFAULT="Advanced options for Ubuntu>Ubuntu, with Linux 7.0.0-1020-azure"' > /etc/default/grub.d/99-skycraft-kernel.cfg
   update-grub
   grep -F 'set default="Advanced options for Ubuntu>Ubuntu, with Linux 7.0.0-1020-azure"' /boot/grub/grub.cfg
   grep -F "submenu 'Advanced options for Ubuntu'" /boot/grub/grub.cfg
   grep -F "menuentry 'Ubuntu, with Linux 7.0.0-1020-azure'" /boot/grub/grub.cfg
   shutdown -r +1
   ```

   The three `grep` lines check that the default is set and that the menu has the entry it names. If one finds nothing, the VM does not restart: undo the setting with `rm /etc/default/grub.d/99-skycraft-kernel.cfg && update-grub` and check the kernel's name before you try again.

   The setting goes into its own file, because Azure's Ubuntu images carry files in `/etc/default/grub.d` that are read after `/etc/default/grub`.

3. After the restart, `uname -r` must print `7.0.0-1020-azure`. Run **Enable replication** again (Step 5.2.6 c). In the live run of 2026-12-29 these commands took an Ubuntu 24.04 VM from `7.0.0-1027-azure` back to `7.0.0-1020-azure`, and its replication became **Protected**. On Ubuntu 22.04 a listed 22.04 kernel did the same.
4. The VM now stays on this kernel and misses newer security fixes. If you keep the VM after the lab, undo it: `rm /etc/default/grub.d/99-skycraft-kernel.cfg && update-grub && shutdown -r +1`.

To avoid the problem for new VMs, build Lab 3.2 with `Deploy-Bicep.ps1`, which pins the image.

### Issue 8: Enabling replication is denied by Azure Policy

**Symptom**: The *Enable replication* job fails with `RequestDisallowedByPolicy`, or the *source site* creation fails; the Activity Log names `Site-recovery-vault-RG` or `<source group>-asr`.

**Root Cause**: The wizard's default groups are created without tags, and Lab 1.3's `Require-Environment-Tag-RG` assignment denies a group without them. In the live run, even with **Vault resource group** changed, the first attempt still tried a write to `Site-recovery-vault-RG` and the source site creation failed.

**Solution**: Use the pre-created, tagged `platform-skycraft-neu-asr-rg` for both **VM resource group** and **Vault resource group** (Step 5.2.6 c). If the first attempt still fails, run the **Disaster recovery** wizard again: the second run reuses the vault, policy and cache storage account that the first one created, and went through. Do not delete Lab 1.3's assignments.

### Issue 9: The test failover fails on the core quota, or the size update is refused

**Symptom**: The test failover job fails with `The subscription limit for core counts was reached`, and the replicated item's **Compute** page shows a size such as `Standard_HC44rs`. Or `Set-AzRecoveryServicesAsrReplicationProtectedItem -Size` ends in a failed job with `The selected VM size '' does not support disk controller type 'SCSI'`.

**Root Cause**: Site Recovery picks the recovery size itself, and its pick can have far more cores than your quota. The refusal does not come from the disk controller, and the message prints an empty size name. In the live run of 2026-10-31 it came for two kinds of size: sizes the subscription is barred from in North Europe (restriction `NotAvailableForSubscription` in `Get-AzComputeResourceSku -Location northeurope`; `Standard_B2ls_v2`, `Standard_B2s` and `Standard_D2s_v3` were among them) and every confidential size (`DC` and `EC` families; five tried). Offered non-confidential sizes were accepted (`Standard_HC44-16rs`, `Standard_M12s_v3`), but all of them have more cores than the 4-core limit of that subscription, so no test failover could run there.

**Solution**: The test failover is optional, so you can skip it: the lab is complete with a **Protected** replication. To run it, choose a size the subscription may use in North Europe, is not confidential and fits the free cores of your quota. `Enable-SiteRecovery.ps1` picks the nearest such size, and with `-TestFailover` it stops with exit 1 before the test failover when there is none. Then ask for core quota in North Europe (a quota request in the Portal under **Quotas**) or use a subscription that offers the source size there, and run the test failover after the size reads as you set it.

### Issue 10: The enable job ends `PartiallySucceeded` with an Entra 401

**Symptom**: *Enable replication* ends `PartiallySucceeded`, and its task *Installing Mobility Service and preparing target* lists error `151255` with `AADSTS700027` (the certificate is not registered on the application) next to the info `151083` (a reboot completes the Mobility service upgrade).

**Root Cause**: The new vault's identity was not yet known to Microsoft Entra when the Mobility service first asked for a token; Site Recovery retried, and the replication went on.

**Solution**: None is needed when the item moves on to **Initial replication in progress** and then **Protected**, as it did in the live run of 2026-10-31. `Enable-SiteRecovery.ps1` treats the job as finished and waits for **Protected**.

---

## 🎓 Knowledge Check

1. **What is "Soft Delete" in Recovery Services Vault?**
   <details>
     <summary>**Click to see the answer**</summary>

   **Answer**: It retains deleted backup data for 14 additional days (configurable up to 180 when the vault is created) at no cost, protecting against accidental deletion or ransomware attacks. Azure Backup now enforces it on every new Recovery Services Vault (`AlwaysON`, not disableable); the lab's cleanup script still works because Azure allows deleting a vault that holds only soft-deleted items. A Backup vault created in the Portal is AlwaysOn too, which is why the lab creates its Backup vault with Az PowerShell or the Bicep.
   </details>

2. **Can you change the vault redundancy (LRS to GRS) after backups are taken?**
   <details>
     <summary>**Click to see the answer**</summary>

   **Answer**: No. Redundancy must be configured before the first backup is stored. To change it later, you must delete all items and start over.
   </details>

3. **Why does an alert processing rule need the Rule type "Apply action group" here?**
   <details>
     <summary>**Click to see the answer**</summary>

   **Answer**: Azure Backup's built-in alerts are not fired by an alert rule you own, so there is no rule to attach an action group to. An alert processing rule with type **Apply action group** adds `skycraft-ops-ag` to every alert that matches its scope and filter. The other type, **Suppress notifications** (the Portal's default), removes the action groups and silences the alerts.
   </details>

4. **Why must Backup Management Service, not the vault's identity, get a role on the key vault?**
   <details>
     <summary>**Click to see the answer**</summary>

   **Answer**: For an ADE-encrypted VM, Azure Backup copies the disk encryption keys and secrets with the Microsoft Entra app *Backup Management Service*. With a key vault on the Azure RBAC model, that app needs **Key Vault Administrator**; without it *Enable backup* fails with `400198 UserErrorKeyVaultPermissionsNotConfigured`.
   </details>

5. **Why does the lab replicate the unencrypted world VM, and why must the target group exist before the wizard runs?**
   <details>
     <summary>**Click to see the answer**</summary>

   **Answer**: An Azure Disk Encryption VM needs a target key vault and a copy of its secrets before Site Recovery replicates it, which the lab avoids by encrypting only the auth VM. The wizard's default groups carry no tags, so Lab 1.3's `Require-Environment-Tag-RG` denies them; a tagged group chosen as both the VM group and the vault group gives every resource a place to be created.
   </details>

6. **What does a test failover change on the source VM, and why do you clean it up?**
   <details>
     <summary>**Click to see the answer**</summary>

   **Answer**: Nothing: the source VM keeps running and the replication keeps going, because the copy starts in the target region from a recovery point, in the network you choose. The cleanup deletes the test VM and its disks; until then they cost money, and a test failover left in place blocks disabling the replication.
   </details>

---

## 📚 Additional Resources

- [Azure Backup Overview](https://learn.microsoft.com/en-us/azure/backup/backup-overview)
- [Recovery Services Vault Documentation](https://learn.microsoft.com/en-us/azure/backup/backup-azure-recovery-services-vault-overview)
- [Azure VM Backup Tutorial](https://learn.microsoft.com/en-us/azure/backup/quick-backup-vm-portal)
- [File Recovery from Azure VM Backup](https://learn.microsoft.com/en-us/azure/backup/backup-azure-restore-files-from-vm)
- [Back up and restore encrypted Azure VMs](https://learn.microsoft.com/en-us/azure/backup/backup-azure-vms-encryption)
- [Overview of Azure Blob backup](https://learn.microsoft.com/en-us/azure/backup/blob-backup-overview)
- [Alert processing rules](https://learn.microsoft.com/en-us/azure/azure-monitor/alerts/alerts-processing-rules)
- [Enable Azure VM disaster recovery between regions](https://learn.microsoft.com/en-us/azure/site-recovery/azure-to-azure-tutorial-enable-replication)
- [Run a disaster recovery drill for Azure VMs](https://learn.microsoft.com/en-us/azure/site-recovery/azure-to-azure-tutorial-dr-drill)
- [Support matrix for Azure VM disaster recovery between Azure regions](https://learn.microsoft.com/en-us/azure/site-recovery/azure-to-azure-support-matrix)
- [Set up disaster recovery for Azure VMs using Azure PowerShell](https://learn.microsoft.com/en-us/azure/site-recovery/azure-to-azure-powershell)

---

## 📌 Module Navigation

[Lab 5.1 Azure Monitor ←](../5.1-azure-monitor/lab-guide-5.1.md) | [Next Lab: 5.3 Network Monitoring →](../5.3-network-monitoring/lab-guide-5.3.md)

---

## 📝 Lab Summary

**What You Accomplished:**

✅ Deployed a **Recovery Services Vault** for VM snapshots
✅ Deployed a **Backup Vault** for Blob Storage protection
✅ Configured backup policies for both Compute and Storage
✅ Enabled **Azure Site Recovery** to replicate `dev-skycraft-swc-world-vm` to North Europe, into one tagged group
✅ Optionally performed a **Test Failover** in the source VM's size and cleaned it up (skipped where the subscription cannot start the failover VM)
✅ Configured **Backup Reports** through the `rsv-backup-reports-diag` and `bv-backup-reports-diag` diagnostic settings
✅ Routed Critical backup alerts to `skycraft-ops-ag` with the alert processing rule `skycraft-backup-critical-apr`
✅ Granted *Backup Management Service* the key vault role an ADE-encrypted VM backup needs
✅ Restored a single file from a Linux VM's recovery point

**Time Spent**: ~2.5 hours

**Ready for Lab 5.3?** Next, you'll use Network Watcher to diagnose and troubleshoot connectivity issues.
