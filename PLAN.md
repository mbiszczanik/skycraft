# Plan: lab tests without the maintainer at the screen (#527)

Branch `feature/527-lab-cycle-oidc`. This file never reaches `main`; delete it in the last PR's last commit.

Maintainer's decisions of 2026-11-30 (chat): GitHub Actions with OIDC (no stored secret), the shared test tenant guarded by a hold marker, no schedule (started by hand, `workflow_dispatch`), the agent writes the identity setup script and the maintainer runs it once. This unparks #527 (burndown decision D8 said park).

## What runs unattended and what does not

- Unattended: the scripted path of every lab (`tools/Invoke-LabCycle.ps1`: deploy, `Test-Lab.ps1`, teardown), Lab 1.1's users and groups and Lab 1.2's role assignments included, with the Graph token taken from the workflow's Az sign-in.
- Not unattended: the Portal replay (`tools/Invoke-GuideDrift.ps1`). The Portal accepts only a person with MFA; a saved browser session shortens it to a sign-in when the session expires. Out of scope here.

## Block A, offline: Graph sign-in from the Az context (PR 1)

- When `SKYCRAFT_GRAPH_FROM_AZ` is set and no SKYCRAFT_GRAPH_* principal is configured, `Get-LabGraphAuthPlan` shall return the token plan (`Get-AzAccessToken -ResourceTypeName MSGraph`) that Cloud Shell uses, in all four copies (Lab 1.1 x3, Lab 1.2 `New-LabRoleAssignment.ps1`).
- When the token is app-only, the scope check shall read the token's application roles, so a principal granted `User.ReadWrite.All` passes and one without it stops before any change.
- `tests/Lab11-Graph-Auth.Tests.ps1` covers both sentences; the four copies stay identical.

## Block B, offline: identity setup script (PR 2)

- `tools/New-LabCycleIdentity.ps1` (run once by the maintainer, interactive, `-WhatIf` first) shall create the app registration `skycraft-lab-cycle`, its service principal, one federated credential for `repo:mbiszczanik/skycraft:environment:lab-cycle`, Owner on the named subscription, the Graph application roles the Module 1 scripts need, and admin consent for them; it prints the three values the workflow needs (client id, tenant id, subscription id) as GitHub environment variables, not secrets.
- If any object already exists, the script shall reuse it and say so; it never creates a second one.
- Pester with stubbed Az and Graph commands; no live call in CI.

## Block C: the workflow (PR 3)

- `.github/workflows/lab-cycle.yml`, `workflow_dispatch` only, inputs `labs` (default `1.1,1.2,1.3`) and `teardown` (default true), GitHub environment `lab-cycle`, `permissions: id-token: write, contents: read, issues: write`, one run at a time (`concurrency`).
- Before any change, the workflow shall read the hold marker (subscription tag `SkyCraftHold`); while it names another holder, the run stops as not executed.
- The run shall set the hold tag for its duration and remove it at the end, also on failure.
- The verdict comes from `tools/Get-LabCycleVerdict.ps1` (draft #597): passed, failed or not executed; a failure opens or updates one tracking issue; the results and report are an artifact and the job summary.
- Manifest: a Lab 1.1 phase (`New-LabUser.ps1`, its `Test-Lab.ps1`, `Remove-LabResource.ps1`), and Lab 1.2 with role assignments when Lab 1.1 ran.

## Block D: first live run (needs the maintainer)

- The maintainer runs `New-LabCycleIdentity.ps1`, creates the `lab-cycle` environment variables it prints, and starts the workflow once with labs `1.1,1.2,1.3`.
- Evidence: run id, verdict line, Test-Lab counts per lab, empty subscription after teardown.

## Needs the maintainer

- Run the identity script once and click the admin consent if the script cannot grant it.
- Create the GitHub environment `lab-cycle` (or allow the agent to create it with `gh api`).
- Tell the course session about the `SkyCraftHold` tag (the agent can message it).

## Decisions

- [x] D1: Where does it run? -> GitHub Actions with OIDC (2026-11-30)
- [x] D2: Which subscription? -> the shared test tenant with a hold marker (2026-11-30)
- [x] D3: Schedule? -> none, started by hand (2026-11-30)
- [x] D4: Identity setup? -> agent writes the script, maintainer runs it (2026-11-30)
