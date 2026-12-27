# SkyCraft PowerShell Standards

> **Source of Truth** for automation and deployment script development.

This document outlines the strict coding conventions for PowerShell scripts in the SkyCraft project. All automation must adhere to these standards to ensure readability, consistent user experience, and robust error handling.

> [!NOTE]
> These standards follow the official [PowerShell cmdlet development guidelines](https://learn.microsoft.com/powershell/scripting/developer/cmdlet/strongly-encouraged-development-guidelines) with a small number of **conscious divergences** documented in [Section 7](#7-conscious-divergences-from-microsoft-guidance).

---

## 1. File Structure & Header (Comment-Based Help)

Every PowerShell script must start with a standardized **Comment-Based Help (CBH)** block. This enables the use of `Get-Help` and provides immediate context.

Directly after the CBH block, declare requirements with `#Requires` statements so the script fails fast on an unsupported host:

```powershell
<#
.SYNOPSIS
    [Short Description of the script's purpose]

.DESCRIPTION
    [Detailed explanation of what the script does and any side effects]

.PARAMETER [ParameterName]
    [Description of what the parameter does and its default value if applicable]

.EXAMPLE
    .\Script-Name.ps1 -ParameterValue "Example"
    [Explanation of what this example does]

.NOTES
    Project: SkyCraft
    Author: [Name]
    Date: [YYYY-MM-DD]
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts

[CmdletBinding()]
param(...)
```

- `#Requires -Version 7.0` is mandatory in every script.
- Add `#Requires -Modules <Name>` for each Az module the script imports (e.g., `Az.Accounts`, `Az.Network`). Scripts that only shell out to the `az` CLI omit the module requirement.
- A module that Azure Cloud Shell does not ship (today `Microsoft.Graph.Users`, which the Lab 1.1 scripts and Lab 1.2's `New-LabRoleAssignment.ps1` call) goes in a `$labModule` list imported with `Import-LabModule` from [`tools/LabCommon.psm1`](../tools/LabCommon.psm1), not in `#Requires` (issue #375). `#Requires` stops the script with PowerShell's own error, which names no install command; `Import-LabModule` names a missing module and prints the `Install-Module` line for it, and the script ends itself with `Exit-Lab`. It also imports the Microsoft Graph modules at one version: each pins `Microsoft.Graph.Authentication` to its own version and a session loads only one, so a plain `Import-Module -Name $labModule` after `Install-Module Microsoft.Graph.Users` in Cloud Shell can stop with "Assembly with same name is already loaded". When no version is installed for all of them, it prints `Install-Module <name> -RequiredVersion <version> -Scope CurrentUser` instead. Keep a script's Microsoft Graph modules together in that list, in the order `#Requires` imported them, right after the `LabCommon` import, and do not import them again by name:

  ```powershell
  $labModule = @('Microsoft.Graph.Authentication', 'Microsoft.Graph.Users')
  if (-not (Import-LabModule -Name $labModule)) { Exit-Lab -FailureCount 1 }
  ```

  [`tests/Module1-Graph-Modules.Tests.ps1`](../tests/Module1-Graph-Modules.Tests.ps1) fails a `module-*` script that declares a `Microsoft.Graph.*` module in `#Requires`, a list that misses a module the script calls or names one it does not, and Module 1 prerequisites that do not name every module and its install command.

## 2. Naming Conventions

Consistency in naming helps distinguish between external inputs and internal logic. We enforce the **Verb-Noun** pattern for all scripts.

| Object Type         | Convention             | Allowed Verbs | Examples                                           |
| :------------------ | :--------------------- | :------------ | :------------------------------------------------- |
| **Creation Script** | `New-Lab[Noun].ps1`    | `New`         | `New-LabUser.ps1`<br>`New-LabResourceGroup.ps1`    |
| **Cleanup Script**  | `Remove-Lab[Noun].ps1` | `Remove`      | `Remove-LabResource.ps1`<br>`Remove-LabPolicy.ps1` |
| **Test Script**     | `Test-Lab.ps1`         | `Test`        | `Test-Lab.ps1` (Standard validation script)        |
| **Action Script**   | `Invoke-Lab[Noun].ps1` | `Invoke`      | `Invoke-LabGovernance.ps1`                         |
| **Deployment**      | `Deploy-[Noun].ps1`    | `Deploy`      | `Deploy-Bicep.ps1`<br>`Deploy-Networking.ps1`      |

### Internal Objects

| Object Type    | Convention   | Example                                  |
| :------------- | :----------- | :--------------------------------------- |
| **Parameters** | `PascalCase` | `$ResourceGroupName`, `$Location`        |
| **Variables**  | `camelCase`  | `$vnet`, `$nsgProd`, `$retries`          |
| **Functions**  | `Verb-Noun`  | `Get-ProjectStatus`, `Test-AzConnection` |

### Language Rules

- **No aliases in scripts**: Always use full cmdlet and parameter names (`Get-ChildItem`, not `gci`/`ls`; `Where-Object`, not `?`; `ForEach-Object`, not `%`). Aliases are for the interactive prompt only. Enforced by the `PSAvoidUsingCmdletAliases` analyzer rule.
- **Approved verbs only**: Script and function verbs must come from `Get-Verb` (enforced by `PSUseApprovedVerbs`).

### Parameter Validation

Constrain parameters declaratively instead of validating them in the body. This gives the caller an immediate, well-formatted error and self-documents the contract:

```powershell
param(
    [Parameter(Mandatory = $false)]
    [ValidatePattern('^[a-z0-9]+$')]
    [string]$Location = ($env:SKYCRAFT_LOCATION ?? 'swedencentral'),

    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$ResourceGroupName,

    [Parameter(Mandatory = $false)]
    [ValidateRange(1, 3)]
    [int]$VmCount = 1
)
```

## 3. User Interface & Output

We use a standardized color scheme for `Write-Host` to provide a premium and consistent CLI experience.

> [!NOTE]
> Microsoft guidance discourages `Write-Host` in favour of `Write-Information`/`Write-Verbose`. We deliberately diverge for these learner-facing lab scripts — see [Section 7.1](#71-write-host-for-learner-facing-output).

| Output Type         | Color Style | Purpose                                  |
| :------------------ | :---------- | :--------------------------------------- |
| **Section Header**  | `Cyan`      | Main tasks or module headers             |
| **Action/Progress** | `Yellow`    | Current operation or "Wait" messages     |
| **Success**         | `Green`     | Completed tasks or positive validation   |
| **Error**           | `Red`       | Failures or exceptions                   |
| **Warning**         | `Yellow`    | Potential issues or safety confirmations |
| **Information**     | `Gray`      | Background details or skipping messages  |

### Example Implementation

```powershell
Write-Host "=== Task 1: Starting Deployment ===" -ForegroundColor Cyan
Write-Host "Creating resource..." -ForegroundColor Yellow
Write-Host "  -> Resource created successfully" -ForegroundColor Green
```

## 4. Robust Error Handling

Scripts interacting with Azure **must** use `try...catch` blocks to handle API failures gracefully.

### Mandatory Pattern

1. Set `$ErrorActionPreference = 'Stop'` at the top of every script (right after the `param` block), so unhandled errors terminate instead of silently continuing.
2. Use `try...catch` for all Azure cmdlets.
3. Do not read a lookup that failed as "absent". `-ErrorAction SilentlyContinue` on an existence check turns a 403, throttling or a transient ARM error into "not found", and a cleanup then skips a resource that still exists and exits `0` (issue #255). Look up with `-ErrorAction Stop` and tell the two apart: the lab cleanups run each lookup through `Invoke-LabLookup`, which reads "found nothing" and a not-found error (`Test-LabNotFoundError`) as absent, and reports any other error as `[ERROR]`, counted like a failed delete - and the resource it could not see is left alone. `Test-LabNotFoundError` recognises the ARM not-found shapes (`ResourceNotFound`, `ResourceGroupNotFound`, a 404 status), not every cmdlet's own wording: `Get-AzResourceGroup -Name` reports a missing group as "Provided resource group does not exist.", and `Get-AzStorageContainer -Name` a missing container as "Can not find the container", which both read as a failed lookup. Generated cmdlets can do the same: `Get-AzAutoscaleSetting -Name` reports a missing setting as a plain exception with no status. List instead and pick by name (`Get-AzResourceGroup`; for containers `Get-AzRmStorageContainer`, a control-plane call the storage firewall does not block; the Az.Monitor objects in Lab 5.1), so a missing object is an empty match rather than an error to interpret. Each cleanup carries its own copy of the two helpers (§7.5). [`tests/Lab-Cleanup-Lookup.Tests.ps1`](../tests/Lab-Cleanup-Lookup.Tests.ps1) holds every copy to the same contract, and fails any cleanup that silences a lookup another way: a `*-Az*` command given `-ErrorAction SilentlyContinue` or `Ignore`, directly or through a splatted hashtable the script builds; `$ErrorActionPreference` set to either, at any scope; a `$PSDefaultParameterValues` entry that gives Az commands either as their `ErrorAction`; or a catch clause around a `*-Az*` command (`Invoke-AzRestMethod` aside) that, on the path a failure takes, neither counts the error (`++` or `+=` on `$script:cleanupFailures`, scope written out) nor throws or exits - the way Labs 3.1 and 4.4 read any error as "not there" before #297. `Test-LabNotFoundError` satisfies that rule only as the test that decides which branch is the failure path; `if (Test-LabNotFoundError $_) { }` on its own is flagged. A few diagnostics report a failure as `[WARN]` on purpose, because their answer must not change the exit code; the suite lists those catch clauses by file and command, and fails an entry that no longer matches. It reads all of this from the syntax tree, never from comments or strings, and only in the spellings its fixtures cover; a value held in another variable is not resolved. The catch rule sees only commands written inside the `try` block: a scriptblock invoked with `&` inside it, and a `trap`, are not read. Nor is an error hidden without silencing the command: `-ErrorAction Continue` with `2>$null` or `*>$null`, or `$ErrorActionPreference = 'Continue'`. The lab cycle's `tools/Remove-LabCycle.ps1`, which asserts what the cleanups left behind, and `tools/LabCycle.psm1`, whose preflight checks for leftovers before a run, are held to the same rules except the one about catch clauses: they report a check that failed as a failed result or a failed preflight check, not in `$script:cleanupFailures`. No lab is exempt from these rules, only the listed diagnostic catch clauses are: a new lab's cleanup meets them from its first commit.
4. A cleanup that deletes a resource removes its diagnostic settings first (issue #373). Deleting a resource leaves its settings behind, and they re-attach to the next resource created with the same id. List them on the resource (and, for a storage account, on its blob, file, queue and table services) with `Get-AzDiagnosticSetting` through `Invoke-LabLookup`, remove each whatever its name with `Remove-AzDiagnosticSetting`, count a failed listing or removal, and keep the resource when one failed (Labs 4.1 and 5.2 carry `Remove-LabDiagnosticSetting`). Lab 5.1 removes only its own named setting because it deletes the workspace, not the account.
5. Use `-ErrorAction Stop` when a failure should trigger the `catch` block for retries or termination.
6. End a lab script with `Exit-Lab -FailureCount <n>` from [`tools/LabCommon.psm1`](../tools/LabCommon.psm1), never with a non-zero `exit` or `$Host.SetShouldExit`. A lab script has two callers: the learner, who runs it at the prompt (`.\scripts\Test-Lab.ps1`) and keeps working in that session, and the lab cycle or CI, which start it as a process. PowerShell 7 discards `exit <code>` from a script run as `pwsh -File` when the script declares `#Requires -Modules` for a module it has to auto-import - `Az.Accounts` qualifies - so the process exits `0` and a failed run looks clean (issue #104). `$Host.SetShouldExit(<code>)` carries the code out, but it ends the whole process: at the prompt it closes the learner's PowerShell window, even with code `0` (issue #257). `Exit-Lab` exits `1` when the count is above zero and `0` otherwise, and calls `$Host.SetShouldExit` only when the script is the entry point of a `pwsh -File` process (`-File` on the command line, no `-NoExit`, and the script at the bottom of the call stack). At a prompt, under `-Command` and inside the lab cycle's launcher shim it is a plain `exit`: the session stays open and `$LASTEXITCODE` holds the code. Pass the failure count, not an exit code: `exit $failCount` wraps to `0` at 256 failures. `exit 0` stays as it is. The successful run ends through it too: the last top-level statement of a lab script is `Exit-Lab -FailureCount <n>` (`Exit-Lab -FailureCount 0` after the failure paths have exited) or an `exit`, not a closing `Write-Host` or a `try`/`if` block. A script that falls off its end leaves `$LASTEXITCODE` as the previous command set it, so a passing re-run in the same session still reads `1` (issue #398). Report a failure with `Write-Host "[ERROR] <message>" -ForegroundColor Red` before that `Exit-Lab`, not with `Write-Error`: under `$ErrorActionPreference = 'Stop'` a `Write-Error` ends the script before `Exit-Lab` runs, so at the prompt a failed run keeps the previous run's `$LASTEXITCODE` and reads as a pass. Import the module right after `$ErrorActionPreference`, by a path relative to the script so it holds in any clone and in Cloud Shell, and call `Exit-Lab` from the script itself, not from a file it dot-sources:

   ```powershell
   $ErrorActionPreference = 'Stop'
   # Exit-Lab ends the script with exit code 0 or 1 and leaves an interactive session open (#257).
   Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false
   ```

   [`tests/Exit-Code-Propagation.Tests.ps1`](../tests/Exit-Code-Propagation.Tests.ps1) enforces this on every `module-*/**/scripts/*.ps1` and `scripts/*.ps1` (a helper that the lab's other scripts dot-source excepted, §7.5), and proves both callers with real `pwsh` processes: `pwsh -File` returns `1` for a failed run, and an interactive session keeps running after it with `$LASTEXITCODE` `1`. Both rules are read from each script's syntax tree (issue #398). The last-statement rule applies to the lab folders listed in `$ConvertedLabs` in that suite, Modules 1 to 3 and `scripts/` today; the pull request that converts a module's scripts adds its lab folders there. The `Write-Error` rule applies to every lab script except the folders in `$WriteErrorPendingLabs`, none today, and fails if a listed folder no longer holds a violation. The maintainer tools under `tools/` are process entry points with exit codes above `1` and keep the #104 rule: a tools script that declares `#Requires -Modules` precedes every non-zero `exit <code>` with `$Host.SetShouldExit(<code>)`; one that declares none carries its exit code out unaided (issue #124). Run them with `pwsh -File`, not at the prompt.
   `tools/LabCommon.psm1` also holds the other shared helpers (issues #301, #530, #290). A new or changed script uses them instead of its own copy:

   - `Invoke-LabCheck -Name <n> -Test { ... }` runs a check, prints `[PASS]`, `[FAIL]` or `[SKIPPED]` and counts it; read the totals with `Get-LabCheckCount` and end with `Exit-Lab -FailureCount`. A check that cannot run because the session lacks a token calls `Skip-LabCheck -Reason <why>`: it is counted as skipped, never as passed, and the lab cycle lists it under Not run.
   - `Get-LabResourceOrFail -Description <what> -Script { ... }` returns `$null` for an object that is absent and throws for a lookup that failed (403, throttling, expired token), so a failed lookup is never read as absent.
   - `Assert-LabSubscription -SubscriptionId <id>` stops a script started by hand when the context is on another subscription.
   - `Invoke-LabRoleRetry -Description <what> -Script { ... }` retries a call that depends on a role assignment made moments earlier, for up to 10 minutes, instead of a fixed sleep.

   [`tests/LabCommon-Check.Tests.ps1`](../tests/LabCommon-Check.Tests.ps1) covers them. Most scripts still carry their own copy of these shapes; moving them over is tracked in #301.

   [`tests/Lab-Common-Usage.Tests.ps1`](../tests/Lab-Common-Usage.Tests.ps1) adds the gate for the shared module (issue #301): over every script under `module-*/*/scripts/`, subfolders included, it fails on a script that does not import `tools/LabCommon.psm1`, calls `$Host.SetShouldExit` itself or ends with a non-zero `exit`. A script that breaks a rule before it is moved over is listed with its rule and reason in [`tests/lab-common-usage-allowlist.psd1`](../tests/lab-common-usage-allowlist.psd1); an entry whose script no longer breaks the rule fails the suite.
7. A `Test-Lab.ps1` checks the state a learner reaches on any path - the Portal steps, the Az PowerShell blocks or the Bicep (issue #355). Look a resource up by a literal name only where the guide has the learner type that name and its resource group. Find a resource the Portal names itself through what it belongs to: an autoscale setting through the plan it targets (Lab 3.4), a data collection rule through the VM it is associated with (Lab 5.1), a container through the stored access policy the guide names (Lab 4.4), a VM's network interface through the VM. Lab 3.2's script finds its network interfaces and data disk through its VMs (issue #353). Read a property the Portal leaves unset (`$null`) as that property's default, not as a failure (Lab 4.2's blob versioning). A lookup that fails is a counted `[FAIL]` that prints the error, never a crash before the summary: do not index into a lookup's result (`.IpConfigurations[0]`, `$tags['Project']`) without first making sure it is there.
8. Gate every deployment on its result. `New-Az*Deployment` does not throw for every unhappy ending - a deployment whose resources fail to provision returns an object with `ProvisioningState` set to `Failed` or `Canceled` and the pipeline carries on. Assign the result to a variable and end the script with `Exit-Lab -FailureCount 1` (or a non-zero `exit` in a tool) when it is not `Succeeded`; a deployment piped to `Out-Null` cannot be checked at all. Enforced by [`tests/Deployment-State-Gating.Tests.ps1`](../tests/Deployment-State-Gating.Tests.ps1) (issue #75).

```powershell
$deployment = New-AzSubscriptionDeployment @deployParams

if ($deployment.ProvisioningState -ne 'Succeeded') {
    Write-Host "[FAILED] Deployment finished with state: $($deployment.ProvisioningState)" -ForegroundColor Red
    Exit-Lab -FailureCount 1
}
```

```powershell
$ErrorActionPreference = 'Stop'

try {
    Remove-AzResource -Name "Example" -Force -ErrorAction Stop
}
catch {
    Write-Host "  -> [ERROR] Failed to remove resource" -ForegroundColor Red
    Write-Host $_.Exception.Message -ForegroundColor Red
}
```

```powershell
$vnetLookup = Invoke-LabLookup -Target "VNet $vnetName" -Lookup {
    Get-AzVirtualNetwork -Name $vnetName -ResourceGroupName $rgName -ErrorAction Stop
}
if ($vnetLookup.Failed) { return }      # [ERROR], counted: the VNet may still exist
if ($vnetLookup.Value.Count -eq 0) {    # found nothing, or reported as not found
    Write-Host "  -> [INFO] VNet $vnetName not found." -ForegroundColor Gray
    return
}
```

```powershell
if ($script:cleanupFailures -gt 0) {
    Write-Host "Cleanup finished with $($script:cleanupFailures) failure(s)." -ForegroundColor Red
}
Exit-Lab -FailureCount $script:cleanupFailures   # 1 when anything failed, 0 otherwise
```

## 5. Best Practices

- **`SupportsShouldProcess` for destructive scripts**: Every `Remove-Lab*` script (and any `Invoke-Lab*` script that changes state irreversibly) must declare `[CmdletBinding(SupportsShouldProcess)]` and wrap each destructive operation in `$PSCmdlet.ShouldProcess()`. This provides `-WhatIf` and `-Confirm` for free — do not reimplement them with manual `Read-Host` prompts:

  ```powershell
  [CmdletBinding(SupportsShouldProcess, ConfirmImpact = 'High')]
  param(
      [Parameter(Mandatory = $true)]
      [string]$ResourceGroupName,

      [switch]$Force
  )

  $ErrorActionPreference = 'Stop'
  if ($Force) { $ConfirmPreference = 'None' }

  if ($PSCmdlet.ShouldProcess($ResourceGroupName, 'Remove resource group')) {
      Remove-AzResourceGroup -Name $ResourceGroupName -Force
  }
  ```

  Callers skip the confirmation prompt with `-Confirm:$false`. SkyCraft `Remove-Lab*` scripts additionally retain a `-Force` switch — the backward-compatible, learner-facing equivalent that sets `$ConfirmPreference = 'None'` so existing `-Force` usage keeps working without a manual `Read-Host`. Keeping `-Force` is a conscious divergence — see [§7.4](#74--force-switch-on-destructive-scripts).

- **Secrets handling**: Never accept or store credentials as plain `[string]`. Use `[SecureString]` / `[PSCredential]` parameters (`Get-Credential`), and never echo secret values with `Write-Host`. Generated passwords go to Key Vault, not to the console or a file.

- **Az PowerShell vs. `az` CLI**: Prefer **Az PowerShell cmdlets** (`Get-AzContext`, `New-AzSubscriptionDeployment`, ...) as the default in scripts — they return objects, not text. Dropping to the **`az` CLI** is acceptable where its coverage is better (e.g., `az backup`, `az bicep`), but never mix both for the *same* resource within one script, and always follow the `--output json` rule below. The same rule governs the course material that is **operational** rather than educational — lab checklists ([checklist-standards.md](checklist-standards.md) section 3.2) and the prerequisite checks in each `module-*/README.md`: both gate a deployment `Deploy-Bicep.ps1` then makes under the Az context, so an `az` block silently checks a different subscription. `tests/Docs-Az-PowerShell.Tests.ps1` pins both surfaces. Lab guides are **partly** in scope (#141): their teaching steps stay multi-modal — Portal, CLI and PowerShell side by side ([lab-guide-standards.md](lab-guide-standards.md)) — but a guide step that deploys, exports or deletes the lab's own infrastructure is operational like a checklist, and uses the lab's `scripts/` or an Az cmdlet. The same test pins that, as a fixed list of operational `az` verbs rather than a blanket ban, so `az vm resize`, `az storage ...` and the "Option 2: Azure CLI" blocks are untouched. `az bicep` (in lab guides only) and `az acr build` remain accepted exceptions: the first is a local compile that never reaches a subscription, the second has no cmdlet that builds an image from source. Repository tooling and Pester suites do not call `az bicep`: they compile through the standalone CLI that `tools/BicepCli.psm1` resolves, the same binary the Az deployment cmdlets use (#144), and `tests/Bicep-Cli.Tests.ps1` enforces it.

- **Role assignments through the ARM API, not the Az role cmdlets**: A lab script reads, creates and removes role assignments with `Get-LabArmRoleAssignment`, `New-LabArmRoleAssignment` and `Remove-LabArmRoleAssignment` from `tools/LabCommon.psm1`, never with `Get-AzRoleAssignment`, `New-AzRoleAssignment` or `Remove-AzRoleAssignment`. Every form of those cmdlets, `-Scope` alone included, calls Microsoft Graph to resolve the principals; where the tenant asks for interaction before it issues a Graph token to Azure PowerShell, they fail although the Azure Resource Manager token works (#397). The helpers call the role assignments API through `Invoke-AzRestMethod`, and a status outside 2xx throws, so a failed read is counted and printed, never read as "no assignment". A script that still needs Graph to find a user or group by name says so in its help and names the sign-in in its failure message (`Get-LabGraphSignInHint`). `tests/Role-Assignment-Arm.Tests.ps1` enforces the rule for every script under `module-*/*/scripts/` and `tools/`. The guides and checklists may keep the cmdlets in blocks a learner types, because those blocks teach them; but the cmdlets fail there in the same way, since Az does not prompt for the Graph sign-in in the middle of a command. So a guide or checklist with such a block names `MicrosoftGraphEndpointResourceId` next to it and points to the [TROUBLESHOOTING.md](../TROUBLESHOOTING.md) entry, which gives the sign-in that provides the token (`Connect-AzAccount -AuthScope MicrosoftGraphEndpointResourceId`); the same test enforces that.

- **Budgets through the Consumption API, not Az.Billing**: A lab script lists and deletes budgets with `Get-LabArmBudget` and `Remove-LabArmBudget` from `tools/LabCommon.psm1`, never with `Get-AzConsumptionBudget`, `New-AzConsumptionBudget`, `Set-AzConsumptionBudget` or `Remove-AzConsumptionBudget`. Az.Billing 2.3.0 sends every Consumption request at api-version `2018-01-31`, which current subscriptions refuse with 422 ("Please use version 2018-12-01-preview or later") (#411). The helpers call the budgets API through `Invoke-AzRestMethod` at `2023-05-01`, and a status outside 2xx throws with the status and the service's message, so a failed read is counted and printed, never read as "no budget", and a script names no cause the message does not give. Unlike the role cmdlets, the budget cmdlets cannot stay in a guide or checklist either: they fail for every learner, not only in some tenants, so a learner's budget check uses the Portal or the same API through `Invoke-AzRestMethod`. `tests/Budget-Consumption-Api.Tests.ps1` enforces the rule for every script under `module-*/*/scripts/` and `tools/`, for the guides and checklists, and for any budgets path written with an api-version before `2019-01-01`.

- **Deletes in a group Lab 1.3 locks**: Lab 1.3 puts a `CanNotDelete` lock on `platform-skycraft-swc-rg` (`lock-no-delete-platform`) and `prod-skycraft-swc-rg` (`lock-no-delete-prod`) only when the learner creates them (Portal Step 1.3.11) or runs `Invoke-LabGovernance.ps1 -ApplyLocks`; Step 1.3.14 removes them, and while they are there every delete in the group fails with `ScopeLocked`, a child resource or a role assignment included (#372). A cleanup looks up what it will delete first, then runs the deletes in those groups inside `Invoke-LabWithoutLock` from `tools/LabCommon.psm1`, which lifts Lab 1.3's lock, waits for ARM, runs them and puts the lock back with the same name, level and notes in a `finally` block. It touches no other lock (Azure Backup's on a protected account stays, and the delete fails as before). A lock it cannot read, lift or restore is an `[ERROR]`; it runs no delete when it could not read or lift one, and prints the command that recreates a lock it could not restore. Pass `-WhatIf:$WhatIfPreference` (a module function does not see the script's `-WhatIf`), name only the groups the cleanup found something to delete in, count the failures in `$script:` variables inside the block, and add the returned count in a statement of its own: `$script:cleanupFailures += Invoke-LabWithoutLock ...` reads the count before the block raises it. Decide by what a delete removes, not where the resource lives: deleting Lab 5.3's flow log (in `NetworkWatcherRG`) also deletes the lifecycle policy on the platform storage account, so it runs inside the helper with the platform group.

  ```powershell
  $lockFailures = Invoke-LabWithoutLock -ResourceGroupName $groups -WhatIf:$WhatIfPreference -Action {
      foreach ($share in $presentShares) { <# ShouldProcess, delete, $script:cleanupFailures++ on error #> }
  }
  $script:cleanupFailures += $lockFailures
  ```

  [`tests/LabCommon-ResourceLock.Tests.ps1`](../tests/LabCommon-ResourceLock.Tests.ps1) pins the helper and holds the Lab 4.1-5.3 cleanups to that call; their own suites run them against Lab 1.3's locks through the `Lock` route of the ARM fake (`Get-LabArmStub -Api Lock`). Labs 2.1-3.4 still delete under the lock and are owed the same change (#372).

- **Resources by id with an explicit `-ApiVersion`**: A lab script, tool, guide or checklist calls `Get-AzResource -ResourceId`, `Get-AzResource` with `-Name`, `-ResourceGroupName` and `-ResourceType` (Az.Resources builds the id and reads by id), `New-AzResource`, `Set-AzResource` and `Remove-AzResource` with `-ApiVersion` set to a GA version that Sweden Central serves (take the one the lab's Bicep already uses for the type, or one the provider lists as GA). It never lists with `Get-AzResource -ExpandProperties`, which reads each listed resource at the provider's newest version and sends any `-ApiVersion` to the listing itself: list without it, then read each resource by id with `-ApiVersion`. Without it Az.Resources uses the newest version the provider lists, and a region may not serve that yet: on 2026-10-28 `2026-07-01` for connection monitors failed every Lab 5.3 lookup (#452). In `Test-Lab.ps1`, read through a helper that returns `$null` only for a not-found error and throws any other error (see `Get-LabArmResource` in Lab 5.1-5.3), never `-ErrorAction SilentlyContinue`, so a failed lookup is reported as an error and not as a missing resource. `tests/Arm-Api-Version.Tests.ps1` fails on a call without `-ApiVersion`; the calls in Modules 1 to 3, pinned by the running course (#300), are listed there as owed and the list can only shrink.

- **Retry Logic**: Implement retry loops for "stubborn" Azure resources (like NSGs) that suffer from eventual consistency delays.

- **Dependencies First**: Dissociate resources (e.g., NSG from Subnet) before attempting deletion.

- **No Hardcoding**: Default parameter values are acceptable, but hardcoded strings inside logic are discouraged.

- **Always Specify `--output json` for `az` → `ConvertFrom-Json` Pipelines**: The Azure CLI defaults to table/text output based on the user's local config (`AZURE_DEFAULTS_OUTPUT`). When using `az` output with `ConvertFrom-Json`, **always** explicitly pass `--output json`. Without it, the command will produce a `Conversion from JSON failed` error for any user whose default output format is not `json`.

  ```powershell
  # ❌ WRONG — breaks if user's default output format is 'table' or 'tsv'
  $account = az account show 2>$null | ConvertFrom-Json

  # ✅ CORRECT — always works regardless of az CLI configuration
  $account = az account show --output json 2>$null | ConvertFrom-Json
  ```

- **WhatIf Deployment Pattern**: Every `Deploy-Bicep.ps1` declares a `[switch]$WhatIf` and branches on it **around one shared splat**, so the preview is built from exactly the arguments the deployment would use. Build the hashtable once, then pick the cmdlet:

  ```powershell
  # ✅ CORRECT — one splat, two cmdlets
  $deployParams = @{
      Name         = $deploymentName
      Location     = $Location
      TemplateFile = $templateFile
      ErrorAction  = 'Stop'
  }

  if ($WhatIf) {
      Write-Host "  Running in what-if mode (dry run)..." -ForegroundColor Cyan
      Get-AzSubscriptionDeploymentWhatIfResult @deployParams
      Write-Host "`n  What-if completed. Review the changes above - nothing was deployed." -ForegroundColor Cyan
      exit 0
  }

  $deployment = New-AzSubscriptionDeployment @deployParams
  ```

  Template parameters go in the same hashtable, either as `TemplateParameterFile` /
  `TemplateParameterObject` or as the cmdlet's dynamic `par*` parameters — both bind on the
  what-if cmdlet too.

  Two things this rules out, both of which shipped before issue #74:

  ```powershell
  # ❌ WRONG — a message is not a preview. Exits 0 having checked nothing.
  if ($WhatIf) { Write-Host "What-if mode: run 'az deployment sub what-if' by hand."; exit 0 }

  # ❌ WRONG — SupportsShouldProcess makes -WhatIf skip the call, not preview it.
  if ($PSCmdlet.ShouldProcess('resources', 'Deploy')) { New-AzSubscriptionDeployment @deployParams }
  ```

  `tests/Script-Standards.Tests.ps1` enforces this: it parses each deploy script, finds the body of
  its `if ($WhatIf)` branch, and asserts that the branch calls `Get-AzSubscriptionDeploymentWhatIfResult`
  and deploys nothing.

## 6. Static Analysis & Testing

### PSScriptAnalyzer

All scripts must pass **PSScriptAnalyzer** using the repo-root [`PSScriptAnalyzerSettings.psd1`](../PSScriptAnalyzerSettings.psd1):

```powershell
Invoke-ScriptAnalyzer -Path . -Recurse -Settings .\PSScriptAnalyzerSettings.psd1
```

- `Error`-severity findings block merge (enforced in CI).
- `Warning`-severity findings should be fixed or justified in the PR description.
- The settings file excludes `PSAvoidUsingWriteHost` (see [Section 7.1](#71-write-host-for-learner-facing-output)) — do not suppress other rules inline without a comment explaining why.

### Pester (Repository Standards Tests)

Repo-wide conventions are enforced by **Pester 5** tests in [`tests/`](../tests/) (API version policy, CBH coverage, README casing, etc.). Run them — together with the lab-local suites described below — before pushing:

```powershell
Invoke-Pester -CI -Path (@('.\tests') + (Get-ChildItem -Directory -Filter 'module-*' | Get-ChildItem -Recurse -File -Filter '*.Tests.ps1').FullName)
```

Take the outcome from the process exit code, never from the console output, and run Pester with `-CI` (without it `Invoke-Pester` exits 0 on failed tests); CI decides the outcome explicitly, see the exit handling in [`lint.yml`](../.github/workflows/lint.yml).

(Module directories first, then recurse — `Get-ChildItem -Path 'module-*' -Recurse -File -Filter '*.Tests.ps1'` silently returns nothing on pwsh 7.6.)

New repo-wide rules should be added as Pester tests, not as manual checklist items. Lab-level `Test-Lab.ps1` scripts intentionally remain procedural — see [Section 7.2](#72-procedural-test-labps1-scripts).

#### Where a suite lives

A Pester suite has exactly two valid homes, chosen by what it exercises — not by whether it should run in CI, because CI runs both:

| Suite exercises | Location | Example |
| --- | --- | --- |
| A rule that applies across the repository (every script, every README, every Bicep file) | `tests/` | `tests/Cbh-Coverage.Tests.ps1` |
| The files of one lab only (its scripts, its Bicep, its README) | `<lab>/tests/` (or `<module>/tests/` for a module-level README) | `module-3-compute/3.1-infrastructure-as-code/tests/Standards.Tests.ps1` |

The `pester` job in [`lint.yml`](../.github/workflows/lint.yml) runs `tests/` **and** every `module-*/**/tests/*.Tests.ps1`, so a lab-local suite gates merges exactly like a repo-wide one (#77). A suite placed anywhere else is never run — [`tests/Pester-Discovery.Tests.ps1`](../tests/Pester-Discovery.Tests.ps1) fails when one appears.

Because every suite runs on the `ubuntu-latest` runner without an Azure login, each one must be **CI-safe**: no `Connect-Az*` / `Connect-MgGraph`, no absolute Windows paths, paths built with `Join-Path` from `$PSScriptRoot`, and any tooling it shells out to (`bicep` via `tools/BicepCli.psm1`, `pwsh`) present on the runner. A suite that needs live Azure belongs in a lab's `Test-Lab.ps1`, not in Pester.

A lab-local suite must not restate a repo-wide rule: when a `tests/` suite comes to cover the same check, delete the lab-local copy. Module 1's `Readme-Architecture.Tests.ps1` was removed for that reason — it required a Mermaid block while `tests/Module-Readme-L004.Tests.ps1` forbids one (ADR-0004), and nothing ran it to notice.

#### Suites that run a lab script in a child process

A suite that executes a real lab script — `Remove-LabResource.ps1` above all, since every one of them is destructive — in a child `pwsh` must run it through [`tests/Support/LabScriptStub.psm1`](../tests/Support/LabScriptStub.psm1) (#112). CI-safe is not enough here: the suite also runs on a developer's box through `tools/Invoke-DryRun.ps1`, where Az is installed and `Get-AzContext` returns a real subscription, and a stub that is silently not in effect is a real teardown, not a red test.

Two PowerShell behaviours make the obvious approaches fail without an error:

- **`PSModulePath` is not an isolation mechanism.** pwsh 7 prepends the CurrentUser and AllUsers module directories to any inherited `PSModulePath`, so a stub directory placed first by the parent is not first in the child and an installed Az wins resolution.
- **Importing a stub module before the script is not enough.** The script's `#Requires -Modules` line imports the real modules *after* the stub, and among same-kind commands the later import wins. Modules that export cmdlets stay shadowed (a function outranks a cmdlet); autorest-generated modules such as `Az.DataProtection` export functions, so theirs replace the stub's. The session is half real.

The helper therefore does, inside the child and in this order: import every module the script requires, import the stub **last**, assert that every stubbed command's `Source` is the stub module, and `exit 99` without running the script if any is not. It also writes manifest-only `Az.*` placeholders so `#Requires -Modules` is satisfiable on the `ubuntu-latest` runner, which installs no Az. The stub must export **functions** (not aliases or cmdlets), listed explicitly in the manifest, and `-RequiredModule` must be the script's `#Requires -Modules` line exactly, followed by its `$labModule` list where it has one (§1) — a module missing from that list is the second failure above, one lab at a time. The placeholders are on `PSModulePath` in the child, so `Import-LabModule` finds them on a runner without the real modules.

```powershell
Import-Module (Join-Path $PSScriptRoot '..' '..' '..' 'tests' 'Support' 'LabScriptStub.psm1') -Force

$stub = Initialize-LabScriptStub -Name 'SkyCraftAzStub' -Command $stubCommands -Body $stubBody `
    -RequiredModule 'Az.Accounts', 'Az.Resources'
$run  = Invoke-LabScriptWithStub -Stub $stub -ScriptPath $scriptPath -ArgumentList '-Force'

$run.Refused  | Should -BeFalse   # 99 = the child refused; the stub was not in effect
$run.ExitCode | Should -Be 0
```

[`tests/Lab-Script-Harness-Guard.Tests.ps1`](../tests/Lab-Script-Harness-Guard.Tests.ps1) fails any suite that launches `pwsh` at a lab script without the helper (or without the same `Source` assertion and `exit 99` inline), and proves the refusal fires. The reference consumer is [Lab 5.2's `Remove-LabResource.Tests.ps1`](../module-5-monitoring-maintenance/5.2-business-continuity/tests/Remove-LabResource.Tests.ps1). A suite that only needs a script's pure helper functions should lift them from the AST instead (`tests/Lab53-Cleanup-Logic.Tests.ps1`) and never execute the script body at all.

## 7. Conscious Divergences from Microsoft Guidance

These are deliberate decisions where SkyCraft departs from the official Microsoft gold path, trading production-grade convention for the learning experience. **Do not "fix" these in code review** — if you want to change one, update this document first.

### 7.1 `Write-Host` for Learner-Facing Output

- **Microsoft says**: Avoid `Write-Host`; use `Write-Output` for data, `Write-Verbose`/`Write-Information` for status (analyzer rule `PSAvoidUsingWriteHost`).
- **We do**: Color-coded `Write-Host` throughout ([Section 3](#3-user-interface--output)).
- **Why**: Lab scripts are interactive teaching tools, not pipeline building blocks. The fixed color scheme (Cyan/Yellow/Green/Red/Gray) is part of the curriculum's UX and must render identically for every student regardless of preference variables. `PSAvoidUsingWriteHost` is excluded in `PSScriptAnalyzerSettings.psd1` for this reason.

### 7.2 Procedural `Test-Lab.ps1` Scripts

- **Microsoft says**: Infrastructure validation belongs in a test framework (Pester).
- **We do**: Procedural `Test-Lab.ps1` scripts with color-coded pass/fail output; Pester is reserved for repo-standards tests in `tests/`.
- **Why**: Students run `Test-Lab.ps1` *before* the testing module is taught; the linear, narrated output doubles as a learning aid showing *what* is being verified and *how* (which cmdlets query which resources).

### 7.3 Duplicated Connection Checks per Lab

- **Microsoft says**: Don't repeat yourself; factor shared setup (the `Get-AzContext` / `Connect-AzAccount` / `az account show` connection check) into a single shared module dot-sourced by every script.
- **We do**: Each lab's scripts carry their own self-contained connection-check block.
- **Why**: Every lab folder must be readable end-to-end without chasing a shared helper up the tree. (It runs inside a clone of the repository: the one shared module, `tools/LabCommon.psm1`, only ends the script with the right exit code - §7.5.) The connection step is itself part of the lesson — students should see *how* a script verifies it is authenticated before acting. A shared `Common.ps1` would couple labs together and hide a teaching moment behind an abstraction.
- **Across labs**: when one lab's scripts must reach another lab's objects the same way, they carry byte-identical copies of the other lab's function, and a repository test fails when a copy drifts. Lab 1.2's `New-LabRoleAssignment.ps1` signs in to Microsoft Graph with Lab 1.1's `Get-LabGraphAuthPlan` and `Connect-LabGraph` ([`tests/Lab11-Graph-Auth.Tests.ps1`](../tests/Lab11-Graph-Auth.Tests.ps1), issue #273), and it and Lab 1.2's `Deploy-Bicep.ps1` pick the tenant's initial domain with Lab 1.1's `Select-LabInitialDomain` ([`tests/Module1-Initial-Domain.Tests.ps1`](../tests/Module1-Initial-Domain.Tests.ps1), issue #237).

- **One region for all labs**: every script takes its region from the `SKYCRAFT_LOCATION` environment variable in its own parameter default (`($env:SKYCRAFT_LOCATION ?? 'swedencentral')`), and the second region of Labs 1.3 and 5.2 from `SKYCRAFT_SECONDARY_LOCATION` (default `northeurope`). Parameter files read the same variables with `readEnvironmentVariable()`. No shared helper is needed, and `tests/Region-Source.Tests.ps1` fails when a script names a region any other way (issue #387). The `swc` in resource names is part of the name and stays the same in every region.
- **One student profile**: a script whose resources a student subscription cannot run or afford reads `$env:SKYCRAFT_PROFILE -eq 'Student'` for its own defaults, and a value the learner passes still wins. Unset means the full lab; `scripts/Test-StudentSubscription.ps1` fails on any other value. `tests/Student-Profile.Tests.ps1` covers it (issue #387).

### 7.4 `-Force` Switch on Destructive Scripts

- **Microsoft says**: `SupportsShouldProcess` already provides `-Confirm:$false`; a custom `-Force` switch is redundant and should not be reintroduced.
- **We do**: Every `Remove-Lab*` script keeps a `[switch]$Force` that sets `$ConfirmPreference = 'None'` (alongside full `SupportsShouldProcess` support, so `-WhatIf` / `-Confirm:$false` also work).
- **Why**: `-Force` shipped in earlier lab guides, READMEs, and student muscle memory. Removing it would be a breaking change to the documented learner interface for no functional gain. Retaining it as a thin alias over `$ConfirmPreference` keeps the scripts backward compatible while still routing every deletion through `$PSCmdlet.ShouldProcess()` (no manual `Read-Host`). `PSReviewUnusedParameter` may flag `-Force` where a script reads it only via the preference assignment — suppress with a justification rather than deleting the switch.

### 7.5 Duplicated Lookup Helpers in Every Lab Cleanup

- **Microsoft says**: Don't repeat yourself; a helper used by many scripts belongs in one module that they import.
- **We do**: Every `Remove-LabResource.ps1` that looks resources up carries its own copy of `Test-LabNotFoundError` and `Invoke-LabLookup` (rule 3 in §4). A copy may recognise extra not-found shapes its own getters produce (Lab 1.3 adds `PolicyAssignmentNotFound`); the common behaviour is the same in all of them.
- **Why**: The reason in §7.3 holds here too: a lab folder must read on its own, and the lookup is part of what it teaches. The cost of copies is drift, so [`tests/Lab-Cleanup-Lookup.Tests.ps1`](../tests/Lab-Cleanup-Lookup.Tests.ps1) lifts every copy with the parser and runs it on the same error shapes, and requires both helpers in every cleanup that calls `Invoke-LabLookup`.
- **Within one lab**: the rule is about the lab folder, not the file. Scripts of the same lab may dot-source a helper file kept in that lab's own `scripts/` folder when they must give the same answer: Lab 1.3's `Test-Lab.ps1`, `Remove-LabResource.ps1` and `Invoke-LabGovernance.ps1` share `scripts/LabPolicyAssignment.ps1`, which decides which policy assignment is the guide's (issue #330). The lab still reads on its own and runs inside a clone like any other (§7.3), and the file meets every rule a lab script does (help header, `#Requires -Version 7.0`, `[CmdletBinding()]`, `$ErrorActionPreference = 'Stop'`) except rule 5 of §4: it ends nothing, so it neither imports `tools/LabCommon.psm1` nor calls `Exit-Lab` or `exit` - the script that dot-sources it does. `tests/Exit-Code-Propagation.Tests.ps1` lists such helpers by path and fails an entry that no sibling dot-sources or that ends anything. A cleanup's `Test-LabNotFoundError` and `Invoke-LabLookup` stay in the cleanup itself, where `tests/Lab-Cleanup-Lookup.Tests.ps1` reads them.
- **The one shared module**: every lab script imports [`tools/LabCommon.psm1`](../tools/LabCommon.psm1) for `Exit-Lab` (rule 6 in §4, issues #257 and #301), and a script that needs a module Cloud Shell does not ship uses its `Import-LabModule` (§1, issue #375). How a script hands its exit code to two different callers teaches nothing about Azure, and getting it wrong in one of 60 copies either closes the learner's session or hides a failure from the lab cycle, so it lives in one place. A lab folder therefore runs inside a clone of the repository (Cloud Shell included), not copied out on its own. Connection checks and lookups stay in each lab.

## 8. Script Boilerplate

```powershell
<#
.SYNOPSIS
    [Summary]
.DESCRIPTION
    [Detailed Description]
.PARAMETER Location
    Azure region for all resources. Default: the SKYCRAFT_LOCATION environment variable, else swedencentral.
.EXAMPLE
    .\Script-Name.ps1 -Location swedencentral
.NOTES
    Project: SkyCraft
    Date: [Current Date]
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts

[CmdletBinding()]
param(
    [Parameter(Mandatory = $false)]
    [ValidateNotNullOrEmpty()]
    [string]$Location = ($env:SKYCRAFT_LOCATION ?? 'swedencentral')
)

$ErrorActionPreference = 'Stop'
# Exit-Lab ends the script with exit code 0 or 1 and leaves an interactive session open (#257).
Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false

Write-Host "=== Script Title ===" -ForegroundColor Cyan

# 1. Verify Connection
$context = Get-AzContext
if (-not $context) {
    Write-Host "Not logged in." -ForegroundColor Red; Exit-Lab -FailureCount 1
}

# 2. Logic with Error Handling
try {
    Write-Host "Performing action..." -ForegroundColor Yellow
    # Action here
    Write-Host "Success!" -ForegroundColor Green
}
catch {
    Write-Host "Failed!" -ForegroundColor Red
    Write-Host $_.Exception.Message -ForegroundColor Red
    Exit-Lab -FailureCount 1
}

Exit-Lab -FailureCount 0
```

### Destructive Script Boilerplate (`Remove-Lab*.ps1`)

```powershell
<#
.SYNOPSIS
    Removes [Lab Resources].
.DESCRIPTION
    [Detailed Description]
.PARAMETER ResourceGroupName
    Name of the resource group to remove.
.EXAMPLE
    .\Remove-LabExample.ps1 -ResourceGroupName 'dev-skycraft-swc-rg' -WhatIf
    Previews the removal without deleting anything.
.NOTES
    Project: SkyCraft
    Date: [Current Date]
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts, Az.Resources

[CmdletBinding(SupportsShouldProcess, ConfirmImpact = 'High')]
param(
    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$ResourceGroupName
)

$ErrorActionPreference = 'Stop'
# Exit-Lab ends the script with exit code 0 or 1 and leaves an interactive session open (#257).
Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false

Write-Host "=== Cleanup: $ResourceGroupName ===" -ForegroundColor Cyan

try {
    if ($PSCmdlet.ShouldProcess($ResourceGroupName, 'Remove resource group')) {
        Write-Host "Removing resource group..." -ForegroundColor Yellow
        Remove-AzResourceGroup -Name $ResourceGroupName -Force
        Write-Host "  -> Removed" -ForegroundColor Green
    }
}
catch {
    Write-Host "  -> [ERROR] $($_.Exception.Message)" -ForegroundColor Red
    Exit-Lab -FailureCount 1
}

Exit-Lab -FailureCount 0
```
