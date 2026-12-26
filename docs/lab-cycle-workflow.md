# Lab cycle workflow (live, without anyone at the screen)

The workflow [`.github/workflows/lab-cycle.yml`](../.github/workflows/lab-cycle.yml) runs the scripted path of the labs you name in the test subscription: each lab's deploy script, its `Test-Lab.ps1`, then the teardown, and reports **passed**, **failed** or **not executed** (#527). It is started by hand (**Actions > Lab cycle (live) > Run workflow**) and has no schedule.

It does not replace the Portal pass: the Portal accepts only a person with MFA, so [`tools/Invoke-GuideDrift.ps1`](guide-drift-campaign.md) stays a run at the screen.

## One-time setup (maintainer)

1. Sign in to Az as an administrator of the test tenant: `Connect-AzAccount -Tenant <tenant-id> -Subscription <subscription-id>`.
2. Preview, then create the identity:

    ```powershell
    .\tools\New-LabCycleIdentity.ps1 -TenantId <tenant-id> -SubscriptionId <subscription-id> -WhatIf
    .\tools\New-LabCycleIdentity.ps1 -TenantId <tenant-id> -SubscriptionId <subscription-id>
    ```

    It creates or reuses the app registration `skycraft-lab-cycle`, a federated credential that trusts only the GitHub environment `lab-cycle` of this repository (no secret exists), the Microsoft Graph application permissions Module 1 needs with admin consent, and Owner on the subscription.
3. Create the GitHub environment `lab-cycle` (**Settings > Environments**) and run the three `gh secret set` lines the script prints. The values are ids, not credentials, but only a secret is masked from the first line of a public run log.

## Running it

- **labs**: phase ids from [`tools/lab-cycle-manifest.psd1`](../tools/lab-cycle-manifest.psd1), comma-separated. `1.1` (users, guest, groups) and `1.2r` (Lab 1.2's role assignments with the full `Test-Lab.ps1`) run only when named; they use the Graph token of the workflow's Az sign-in (`SKYCRAFT_GRAPH_FROM_AZ`, see [TROUBLESHOOTING.md](../TROUBLESHOOTING.md)).
- **teardown**: on by default. Off leaves the labs standing for a look in the Portal; tear them down later with `tools/Remove-LabCycle.ps1`.
- **ops_email**: only for the alert labs (5.1). The run masks it in the log.

Before it prints the plan, the cycle checks that the current Azure PowerShell session can obtain the tokens required by the selected labs. Phases `1.2r` and `5.2` require a Microsoft Graph token; phase `1.2` needs it only for its teardown, so not with `-SkipCleanup`, but also when `-Resume` skips the phase; phase `1.1` needs it only when it takes its Graph token from the Az sign-in (no app credential configured, and Cloud Shell or `SKYCRAFT_GRAPH_FROM_AZ` set to a non-blank value). Phase `5.1` requires a Log Analytics token. If a required token is missing, expires within five minutes, or its probe fails or runs past 30 seconds, the cycle exits with code 3 and lists the token and all selected phases that need it. The check reports availability only.

For a token-only session, give the workflow's **labs** input (or the script's `-Labs` parameter) an explicit list of phases that the session supports. Omit `1.2r` and `5.2` (and `1.2` unless you pass `-SkipCleanup`) if Microsoft Graph is unavailable, and `1.1` too when it takes its token from the Az sign-in (Cloud Shell or `SKYCRAFT_GRAPH_FROM_AZ`, no app credential), and omit `5.1` if Log Analytics is unavailable. For example, use `1.3,2.1` if neither token is available and the prerequisites for those phases already exist. The cycle treats dependencies outside the selection as already satisfied. This applies to running the script yourself: the GitHub Actions workflow takes a Graph token in its own step before the cycle starts, whatever the labs input says. The check uses the token of the current Az context, not the tenant `SKYCRAFT_GRAPH_TENANT_ID` names, so it cannot tell when a run asks for another tenant.

## The shared subscription

The course and agent sessions build in the same subscription. Before it changes anything, the run takes the subscription tag `SkyCraftHold` = `<holder> until <UTC time>` with [`tools/Set-LabTenantHold.ps1`](../tools/Set-LabTenantHold.ps1); while another holder's hold has not expired, the run stops as **not executed**. It releases the tag at the end, also after a failure. A hold that was never released expires after its hours. The tag is a convention, not a lock: reading and writing it are two calls, so two holders that start within seconds of each other can both take it. Sessions that build by hand take and release the same tag:

```powershell
.\tools\Set-LabTenantHold.ps1 -SubscriptionId <subscription-id> -Holder course-session -Action Acquire
.\tools\Set-LabTenantHold.ps1 -SubscriptionId <subscription-id> -Holder course-session -Action Release
```

## Results

- The job summary holds the verdict and a table of the phases (status, exit code, failed step, minutes), no report or transcript text. A failed run opens or updates one tracking issue, whose body names the run id, the exit code and the lab ids, and no transcript.
- The repository is public, and so are the run's logs: the subscription, tenant and client ids are environment secrets, the workflow masks the tenant's domains before any lab script runs, and it uploads no transcript. A lab script can still print an object or role assignment id it creates; those name throwaway lab objects.
