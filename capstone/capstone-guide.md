# Capstone: Rebuild SkyCraft From an Empty Subscription (4 hours)

You have built SkyCraft lab by lab. Now build it once more in one sitting, from a subscription without SkyCraft resources, with only the scripts and Bicep of the labs. At the end, the monitoring of Module 5 tells you whether it works.

This is an exercise, not a walkthrough. Each stage states the goal and the check that proves it. Try to name the scripts and their order yourself, then open the solution.

---

## 🎯 Learning Objectives

By completing the capstone, you will:

- Derive the deployment order of a platform from its dependencies
- Deploy governance, networking, compute and monitoring with Bicep and PowerShell only
- Verify each layer before you build the next one on top of it
- Prove with collected telemetry that a virtual machine is alive
- Remove the whole platform and show that nothing is left

---

## 📋 Scope

The workload (virtual machines, containers, web app) runs in one environment, **dev**.

| In scope | Labs |
| --- | --- |
| Resource groups, policies, tags, locks | 1.2, 1.3 |
| Hub and spoke networks, security groups, DNS, load balancers | 2.1, 2.2, 2.3 |
| Virtual machines, containers, web app | 3.2, 3.3, 3.4 |
| The platform storage account, which Lab 5.1 needs for its diagnostic setting | 4.1, platform part only |
| Log Analytics workspace, agent, alerts | 5.1 |

Three things to know before you start:

- The scripts of Labs 1.2 and 2.1 to 2.3 also build the empty prod network and the platform hub. That is expected. No workload runs in prod.
- Lab 3.1 builds the dev network and load balancer that Labs 2.1 and 2.3 already give you, so the capstone leaves it out.
- Left out because each adds 45 minutes to 2 hours of waiting: disk encryption (Lab 3.2), backup and Site Recovery (Lab 5.2).

**Optional part 2**: after Stage 3 you can [run a real game server](./azerothcore/azerothcore-guide.md) on the two virtual machines (1.5 hours more). If you plan to, read its Step 1 before Stage 3, because it recommends another VM size.

**Manual steps**: signing in, creating the SSH key and writing the runbook. Everything else is code from this repository.

---

## ⏱️ Estimated Time: 4 hours

- **Stage 0**: Prepare and plan (30 min)
- **Stage 1**: Governance (25 min)
- **Stage 2**: Network (35 min)
- **Stage 3**: Compute (50 min)
- **Stage 4**: Monitoring and proof (40 min)
- **Stage 5**: Runbook (30 min)
- **Stage 6**: Clean-up (30 min)

The scripts themselves are the smaller part: in a full run in December 2026, Stages 1 to 4 took about 42 minutes of script time, 19 of them for the Lab 3.3 deployment. The rest is your time to plan, decide, read the results and fix what fails.

> **Platform wait**: the first `Heartbeat` row of Stage 4 can take 5 to 85 minutes to arrive in a new workspace. That wait is Azure's and is not in the 4 hours. Write the runbook (Stage 5) while you wait.

**Cost**: the platform costs about 8 EUR for each full day it exists, by the daily figures in the lab guides, plus the logs it collects. The same full run cost at most 0.73 EUR: it stood for about two hours and was cleaned up at once. Yours stands longer and costs more. Do the capstone in one day and finish with Stage 6.

---

## ✅ Prerequisites

- [ ] Modules 1 to 3, Lab 4.1 and Lab 5.1 completed once
- [ ] **Owner** role on the subscription (Lab 1.3 assigns a role to a policy identity)
- [ ] PowerShell 7+, the `Az` module and the Bicep CLI on `PATH`
- [ ] A clone of this repository, and a PowerShell session in its root folder

---

## Stage 0: Prepare and Plan (30 minutes)

### Step 1: Sign in and check that the subscription is empty

```powershell
Connect-AzAccount
Get-AzContext | Select-Object Account, Subscription
Get-AzResourceGroup | Where-Object ResourceGroupName -like '*skycraft*' | Select-Object ResourceGroupName
```

**Expected Result**: the subscription you mean to use, and no resource group in the last list. If groups are listed, remove what your earlier labs built first: run `scripts/Remove-LabResource.ps1` of Lab 1.3 (it removes the locks), then of every other lab you built, the last one first and Lab 1.2 at the end. Stage 6 alone is not enough, because it covers only the labs and names of the capstone. The scripts delete what the labs built, so save what you want to keep.

### Step 2: Check the SSH key

```powershell
Test-Path "$HOME\.ssh\skycraft-dev.pub"
```

**Expected Result**: `True`. If it is `False`, create the key as in Lab 3.2, Step 3.2.1.

### Step 3: Choose names that are free in all of Azure

Four names must be unique across all Azure customers. Put your initials or a few digits in `$suffix` and keep this session open until the end, because later stages use these variables:

```powershell
$suffix    = 'ab12'   # 2 to 4 lowercase letters or digits
$kvName    = "dev-skycraft-kv-$suffix"
$acrName   = "devskycraftacr$suffix"
$appName   = "dev-skycraft-app-$suffix"
$saName    = "platskycraftsa$suffix"
$opsEmail  = '<your e-mail address for alerts>'
```

### Step 4: Draw the order

On paper, write down the ten labs of the scope table and draw an arrow from each lab to the labs it needs. Then answer:

1. Which lab must be first, and why?
2. What does Lab 3.2 need from Lab 2.2, and what from Lab 2.3?
3. After governance (Labs 1.2 and 1.3), which two labs need no network at all?

<details>
  <summary>Click to see the answers</summary>

1. Lab 1.2: it creates the resource groups that everything else is deployed into.
2. From Lab 2.2 the application security groups `dev-skycraft-swc-asg-auth` and `-asg-world`, from Lab 2.3 the load balancer `dev-skycraft-swc-lb`. Without them, the Lab 3.2 script stops.
3. Labs 3.3 and 4.1. The containers use public endpoints, and the platform storage account has no network rule here.

One order that works: 1.2, 1.3, 2.1, 2.2, 2.3, 3.2, 3.3, 3.4, 4.1, 5.1.
</details>

### The rule for every stage

After each deployment, run the `Test-Lab.ps1` of the same lab and read its exit code:

```powershell
$LASTEXITCODE
```

`0` means every check passed. **If it is not `0`, stop.** Read the `[FAIL]` lines and fix that stage before you go on. A later stage on top of a broken one fails in a place that hides the cause.

---

## Stage 1: Governance (25 minutes)

**Goal**: three tagged resource groups, and policies that refuse untagged resources and other regions.

**Proof**: `Test-Lab.ps1` of Labs 1.2 and 1.3 exit with `0`.

<details>
  <summary>Click to see the solution</summary>

```powershell
# Lab 1.2: resource groups
./module-1-identities-governance/1.2-rbac/scripts/Deploy-Bicep.ps1
./module-1-identities-governance/1.2-rbac/scripts/Test-Lab.ps1 -SkipRoleAssignments
$LASTEXITCODE

# Lab 1.3: policies, tags, locks
./module-1-identities-governance/1.3-governance/scripts/Deploy-Bicep.ps1
./module-1-identities-governance/1.3-governance/scripts/Test-Lab.ps1
$LASTEXITCODE
```

`-SkipRoleAssignments` leaves out the roles for the users of Lab 1.1. Those users live in the tenant, not in the subscription, so they are not part of the rebuild. If they still exist, you can add `-IncludeRoleAssignments` to the deployment and drop the switch from the test.
</details>

---

## Stage 2: Network (35 minutes)

**Goal**: a hub and two spokes with peering, security groups on the subnets, a private and a public DNS zone, and the load balancers.

**Proof**: `Test-Lab.ps1` of Labs 2.1, 2.2 and 2.3 exit with `0`.

**Decide**: the Lab 2.2 script asks whether to deploy Azure Bastion. What do you answer, and what does the other answer cost?

<details>
  <summary>Click to see the solution</summary>

```powershell
# Lab 2.1: virtual networks, subnets, peerings, public IPs
./module-2-networking/2.1-virtual-networks/scripts/Deploy-Bicep.ps1
./module-2-networking/2.1-virtual-networks/scripts/Test-Lab.ps1
$LASTEXITCODE

# Lab 2.2: security groups. Answer N to the Bastion question.
./module-2-networking/2.2-secure-access/scripts/Deploy-Bicep.ps1
./module-2-networking/2.2-secure-access/scripts/Test-Lab.ps1
$LASTEXITCODE

# Lab 2.3: DNS zones and load balancers
./module-2-networking/2.3-name-resolution/scripts/Deploy-Bicep.ps1
./module-2-networking/2.3-name-resolution/scripts/Test-Lab.ps1
$LASTEXITCODE
```

Answer **N**: Bastion with its public IP costs about 125 EUR a month for as long as it exists, and no check of the capstone needs it.
</details>

---

## Stage 3: Compute (50 minutes)

**Goal**: two virtual machines behind the dev load balancer, a container instance and a container app from your own registry, and a web app connected to the dev network.

**Proof**: `Test-Lab.ps1` of Labs 3.2, 3.3 and 3.4 exit with `0`.

**Decide**: which switch keeps the Lab 3.2 script from waiting about 2 hours, and what do you give up with it?

<details>
  <summary>Click to see the solution</summary>

```powershell
# Lab 3.2: virtual machines
./module-3-compute/3.2-virtual-machines/scripts/Deploy-Bicep.ps1 -SkipEncryption -KeyVaultName $kvName
./module-3-compute/3.2-virtual-machines/scripts/Test-Lab.ps1 -KeyVaultName $kvName
$LASTEXITCODE

# Lab 3.3: containers
./module-3-compute/3.3-containers/scripts/Deploy-Bicep.ps1 -AcrName $acrName
./module-3-compute/3.3-containers/scripts/Test-Lab.ps1 -AcrName $acrName
$LASTEXITCODE

# Lab 3.4: web app
./module-3-compute/3.4-app-service/scripts/Deploy-Bicep.ps1 -AppName $appName
./module-3-compute/3.4-app-service/scripts/Test-Lab.ps1 -AppName $appName
$LASTEXITCODE
```

`-SkipEncryption` skips Azure Disk Encryption of the auth VM. You give up the encrypted operating system disk; the disks still have Azure's default encryption at rest. `Test-Lab.ps1` reports the missing encryption as `[INFO]` and does not count it as a failure.

If your subscription has no quota for a size, the script stops and says so:

- Lab 3.2: add `-VmSize`, for example `-VmSize Standard_D2als_v6` (about twice the price).
- Lab 3.4: add `-PlanSku P0v3`.
</details>

---

## Stage 4: Monitoring and Proof (40 minutes)

**Goal**: a Log Analytics workspace that receives telemetry from the auth VM, and alerts that would tell you when it stops.

**Proof**: `Test-Lab.ps1` of Labs 4.1 and 5.1 exit with `0`, and you have seen the VM's `Heartbeat` yourself.

**Decide**: the Lab 5.1 script stops in a platform resource group without a storage account. Which lab gives you one, and how do you deploy only that part?

<details>
  <summary>Click to see the solution</summary>

```powershell
# Lab 4.1: the platform storage account only
./module-4-storage/4.1-storage-accounts/scripts/Deploy-Bicep.ps1 -Environment platform -PlatformSaName $saName
./module-4-storage/4.1-storage-accounts/scripts/Test-Lab.ps1 -Environment platform -PlatformSaName $saName
$LASTEXITCODE

# Lab 5.1: workspace, agent, alerts. Answer y to "Proceed with deployment?"; any other answer
# deploys nothing and still ends with exit code 0. The test waits for the first Heartbeat row.
./module-5-monitoring-maintenance/5.1-azure-monitor/scripts/Deploy-Bicep.ps1 -OpsEmail $opsEmail
./module-5-monitoring-maintenance/5.1-azure-monitor/scripts/Test-Lab.ps1
$LASTEXITCODE
```
</details>

### The final proof

Ask the workspace itself:

```powershell
$workspace = Get-AzOperationalInsightsWorkspace -ResourceGroupName platform-skycraft-swc-rg -Name platform-skycraft-swc-law
$query = 'Heartbeat | summarize LastSeen = max(TimeGenerated) by Computer'
(Invoke-AzOperationalInsightsQuery -WorkspaceId $workspace.CustomerId -Query $query).Results
```

**Expected Result**: one row for `dev-skycraft-swc-auth-vm`, with `LastSeen` (in UTC) a few minutes old. An empty answer is not a pass: wait for the platform (see Estimated Time), then ask again.

---

## Stage 5: Runbook (30 minutes)

Write one page for a colleague who has never seen SkyCraft. It is good enough when that person can answer these questions from the page alone:

- [ ] Which resource groups exist, and what is in each?
- [ ] In which order do you deploy, and what proves each step?
- [ ] An alert says that the auth VM sends no `Heartbeat`. What are the first three things to check?
- [ ] What does the platform cost per day, and which resource costs most?
- [ ] How do you remove everything?

---

## Stage 6: Clean-up (30 minutes)

**Goal**: a subscription without SkyCraft resources.

**Decide**: which lab must be removed first, although it was deployed second?

<details>
  <summary>Click to see the solution</summary>

Lab 1.3 goes first: its `CanNotDelete` locks block every delete below them. The rest goes in reverse order.

```powershell
./module-1-identities-governance/1.3-governance/scripts/Remove-LabResource.ps1
./module-5-monitoring-maintenance/5.1-azure-monitor/scripts/Remove-LabResource.ps1
./module-4-storage/4.1-storage-accounts/scripts/Remove-LabResource.ps1 -Environment platform -PlatformSaName $saName
./module-3-compute/3.4-app-service/scripts/Remove-LabResource.ps1 -AppName $appName
./module-3-compute/3.3-containers/scripts/Remove-LabResource.ps1 -AcrName $acrName
./module-3-compute/3.2-virtual-machines/scripts/Remove-LabResource.ps1 -IncludeKeyVault -KeyVaultName $kvName
./module-2-networking/2.3-name-resolution/scripts/Remove-LabResource.ps1
./module-2-networking/2.2-secure-access/scripts/Remove-LabResource.ps1
./module-2-networking/2.1-virtual-networks/scripts/Remove-LabResource.ps1
./module-1-identities-governance/1.2-rbac/scripts/Remove-LabResource.ps1
```

Each script names what it deletes and asks first. The Container Apps environment of Lab 3.3 takes up to 25 minutes to delete; you do not need to watch it.
</details>

**Proof**:

```powershell
Get-AzResourceGroup | Where-Object ResourceGroupName -like '*skycraft*' | Select-Object ResourceGroupName
Get-AzPolicyAssignment | Where-Object Name -in 'Require-Environment-Tag-RG', 'Enforce-Project-Tag', 'Inherit-Project-Tag', 'Restrict-Azure-Regions' | Select-Object Name
```

**Expected Result**: both commands print nothing. `NetworkWatcherRG` may remain: Azure creates it and it costs nothing. The scripts create no budget; if you made one in the Portal in Lab 1.3, it stays until you delete it there.

---

## 🔧 Troubleshooting

Every lab guide has its own troubleshooting section, and [TROUBLESHOOTING.md](../TROUBLESHOOTING.md) covers sign-in and token problems. These are the ones that appear when you build everything in a row:

| Symptom | Cause | Solution |
| --- | --- | --- |
| A name is already taken | Key vault, registry, web app and storage account names are shared by all Azure customers | Choose another `$suffix` and run the lab again with the new name |
| `$kvName` or another variable is empty | You opened a new PowerShell session | Run the block of Stage 0, Step 3 again with the same suffix |
| `RequestDisallowedByPolicy` | The policies of Stage 1 refuse a resource without tags or in another region | Read which policy the message names. The lab scripts set the tags; something you made by hand may not |
| A second run of the Lab 2.3 script says the load balancer is "not redeployed" | The virtual machines are already in its backend pools, and Azure refuses to write those again | Nothing to fix. To change the pools, remove Lab 3.2 first |
| `ScopeLocked` during the clean-up | The locks of Lab 1.3 are still there | Run the clean-up of Lab 1.3 first |

---

## 📌 Navigation

- [← Back to Course Home](../README.md)
- [← Previous: Module 5](../module-5-monitoring-maintenance/README.md)
