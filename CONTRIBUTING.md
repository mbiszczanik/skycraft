# Contributing to SkyCraft

Thank you for your interest in contributing to SkyCraft! We welcome contributions from the community to help make this the best Azure learning project available.

## 📋 Standards and Guidelines

Before submitting a Pull Request (PR), please review our project standards to ensure your contribution aligns with the project's structure and style:

- **[General Standards](docs/project-standards.md)**: Naming conventions, directory structure, and tagging strategy.
- **[PowerShell Standards](docs/powershell-standards.md)**: Scripting style, error handling, and formatting.
- **[Bicep Standards](docs/bicep-standards.md)**: Infrastructure as Code modules and parameters.
- **[Dry-Run Harness](docs/dry-run-harness.md)**: The offline pre-push gate and the live checks it deliberately leaves to you.
- **[Lab acceptance evidence](docs/lab-acceptance.md)**: Required test conditions, separate script and Portal results, negative and missing-result checks, and actual fallback deployment evidence. Fill the PR record before acceptance; the PR gate rejects incomplete entries.

## 🌿 Branching & PR workflow

SkyCraft follows **GitHub Flow** (see [ADR-0001](docs/adr/0001-use-github-flow.md)):

- `main` is the only long-lived branch.
- All work happens on short-lived branches: `feature/*`, `fix/*`, `docs/*`, `chore/*`.
- Changes land on `main` exclusively via Pull Request, **squash-merged** for linear history.
- Branch protection rules on `main` are documented in [ADR-0002](docs/adr/0002-branch-protection-rules.md).
- A PR that touches lab content (`module-*/` except a lab's own `tests/`, `scripts/`, the lab cycle tooling in `tools/`) must declare its live verification in its body - `Live-verified: <what ran, where, date, exit codes>` or `Live-verification: deferred -> #<issue>` - and a deferred PR is opened as a **draft** and links its issue with `Refs #N`, never `Closes #N`. A deferred PR can merge only once the maintainer adds the label `live-deferral-approved`, the decision that it may merge before its live pass. The `Live Verification Declared` check enforces it; see [ADR-0006](docs/adr/0006-pr-live-verification-gate.md).
- A lab fix is done when it ran live on its branch (ADR-0006, decision 6):
  - Before asking to merge, re-run on the PR's branch the live check that found the defect (the failing steps, `Test-Lab.ps1` of the affected labs) and declare `Live-verified: <what ran, where, date, exit codes>`.
  - Defer only when the maintainer's test environment cannot run the check (a brand-new subscription, an account that has not consented yet, Cloud Shell), and say why on one more line: `Live-verification-blocker: <why the live check cannot run in the test environment>`. The gate fails a deferred PR without it.
  - The check is not repeated on `main`. If the branch changes after the check, run it again or state in the PR why the change cannot affect it.
  - A PR closes an issue (`Closes #N`) only when every live item of that issue ran on its branch, or the issue has none; otherwise it links `Refs #N` and lists what is still owed, with no closing keyword next to that number in the PR body or in a commit message that reaches `main` (ADR-0006 decision 6c). An issue that only tracks live checks is closed by hand with a comment citing the evidence.
  - The offline evidence is the full test set CI runs (`./tests` and every `module-*/**/tests` suite) plus the green CI run id at the PR's head, never a subset.

For multi-commit work — and for any work driven by an automated agent — use a
`git worktree` to isolate the feature from the main checkout (see
[ADR-0003](docs/adr/0003-worktree-branch-discipline.md) for the rationale and
the exact commands). Install the repository's pre-commit hook once per clone:

```powershell
git config core.hooksPath tools/git-hooks
```

It refuses a commit on `main`, and a commit in the main checkout while another
worktree exists (issue #303). A person who knows why may pass `--no-verify`; an
agent never does.

## 🛠️ How to Contribute

1.  **Fork the Repository**: Create your own copy of the project.
2.  **Create a Branch off `main`**: Use a descriptive name (e.g., `feature/lab-3.1-vm`, `fix/typo-lab-1.2`).
3.  **Make Changes**: Implement your feature or fix.
4.  **Verify**: Run `.\tools\Invoke-DryRun.ps1` (the offline gate that mirrors CI without needing `az login`), plus the relevant `Test-Lab.ps1` scripts to ensure no regressions.
5.  **Submit a Pull Request against `main`**: Title it as a Conventional Commit (see the Releases section below); the title becomes the squash-commit title and a line in the release notes. Describe your changes clearly and link to any relevant issues. PRs are squash-merged. If you changed lab content, fill in the **Live verification** section of the template; if you could not run the live checks, open the PR as a draft, link the issue with `Refs #N`, and name the issue that tracks the live pass.

## 🧪 Testing

All new labs and scripts must include validation steps.

- **Before pushing**: Run `.\tools\Invoke-DryRun.ps1`. It parses every PowerShell file, runs PSScriptAnalyzer, and compiles every Bicep template and parameter file — the whole offline half of CI, no Azure authentication required. See [docs/dry-run-harness.md](docs/dry-run-harness.md).
- **PowerShell**: Use `Test-Lab.ps1` scripts for Pester-like validation.
- **Live, unattended**: the workflow `Lab cycle (live)` deploys, validates and tears down the labs you name in the test subscription, signed in with OIDC; setup and use in [docs/lab-cycle-workflow.md](docs/lab-cycle-workflow.md).
- **Documentation**: Ensure all links work and screenshots are placed in the correct `images/` directory.
- **Portal steps**: when a lab is revised, `.\tools\Invoke-GuideDrift.ps1 -SubscriptionId <id> -Lab X.Y` (an Entra-only lab such as 1.1 can use `-TenantId <id>` instead, for a tenant without a subscription) performs its portal steps in a visible browser and reports what no longer matches the Portal; only labs with a recording in `tools/guide-drift/recordings/` can run, and the run makes real changes in the tenant, so use one where that is acceptable (the procedure for checking many labs in one campaign is [docs/guide-drift-campaign.md](docs/guide-drift-campaign.md)). A guide edit that changes a portal label updates the lab's recording in `tools/guide-drift/recordings/` in the same PR (`tests/Guide-Drift-Recording.Tests.ps1` enforces it).

## 🚀 Releases

Releases are automated with [release-please](https://github.com/googleapis/release-please).
The title of your pull request is the squash-commit title on `main`, and the bot reads
those titles to decide the next version and to write the release notes. The title is
also **all** that reaches `main`: the squash body is blank (repository setting
`squash_merge_commit_message = BLANK`, issue #302). release-please lists every issue a
commit mentions as "closes #N" in the Release PR, so with the PR body in the commit a
deferred PR's `Refs #N` closed the issue still tracking its live pass when the release
merged. A `Closes #N` in the PR description still closes `#N` when the PR itself merges;
that link is GitHub's, not the commit's.

- **Title your PR as a Conventional Commit**: `type(scope): subject`, scope optional,
  subject lowercase by convention (e.g. `docs(5.2): say how Deploy-Bicep.ps1 creates
  backup policies`). The `PR Title (Conventional Commits)` check refuses a title that is
  not in that form or whose type is not in the table below; it does not check the
  subject's case, so keep it lowercase yourself. Allowed types and what they do while
  the project is at `0.y.z`:

  | Type | Version bump | In the release notes |
  |---|---|---|
  | `fix`, `perf`, `revert`, `docs` | patch | yes |
  | `feat` | minor | yes |
  | `feat!` (a `!` before the colon in the title; the only way to declare a breaking change) | minor | yes |
  | `test`, `chore`, `ci`, `refactor`, `build` | none | no |

- **What happens automatically**: after every merge to `main` the
  [Release Please workflow](.github/workflows/release-please.yml) opens or refreshes a
  pull request titled `chore(main): release X.Y.Z` that bumps `version.txt`,
  `.release-please-manifest.json` and prepends the new section to `CHANGELOG.md`.
  Merging that PR creates the `vX.Y.Z` tag and the GitHub Release with the section as
  the notes. Nothing to type anywhere.
- **To cut a release**: merge the open `chore(main): release X.Y.Z` pull request.
- **To force a version** (for example the jump to 1.0.0): merge a `chore` PR that adds
  `"release-as": "1.0.0"` to the `"."` package in `release-please-config.json`; the bot
  then proposes that version. Once the Release PR has merged, remove the key in the next
  PR, or every later Release PR proposes 1.0.0 again. A `Release-As:` footer in a PR
  description no longer works, because the description does not reach `main`. Hand edits
  to the Release PR are overwritten on the bot's next run (every push to `main`), so do
  not bump the version there.
- **If a run failed** (an API error after the Release PR merged, a stale Release PR):
  re-run the workflow from the Actions tab (`workflow_dispatch`); release-please is
  idempotent and finishes what was left. If it aborts with "untagged, merged release PRs
  outstanding", remove the `autorelease: pending` label from the already-released PR
  and re-run.
- **If the run fails on the token step**: the GitHub App `skycraft-release` key or
  Client ID is missing or was rotated. On the App's page generate a new private key,
  then `gh secret set RELEASE_APP_PRIVATE_KEY --repo mbiszczanik/skycraft < key.pem`
  (and `gh secret set RELEASE_APP_ID --repo mbiszczanik/skycraft --body "<Client ID>"`
  if that changed), delete the local `.pem`, re-run the workflow, and once it is green
  delete the old key on the App's page.
- **If the App itself is gone**: create a new GitHub App under Settings → Developer
  settings → GitHub Apps, named `skycraft-release`, webhook **Active** unticked,
  repository permissions **Contents** and **Pull requests** set to *Read and write* and
  nothing else, installable *Only on this account*. Install it on `mbiszczanik/skycraft`
  only, generate a private key and set both secrets as above; `RELEASE_APP_ID` takes the
  App's **Client ID** from its *General* page, not the numeric App ID. Do not add the App
  to the ruleset's bypass list: its Release PR passes the required checks like any other.

Sections up to 0.9.0 in `CHANGELOG.md` were written by hand in Keep a Changelog form and
stay as they are. The reasoning is in [ADR-0007](docs/adr/0007-release-with-release-please.md).

## 📦 AVM module versions

The Bicep templates consume [Azure Verified Modules](https://aka.ms/avm) pinned to exact
versions, and Dependabot does not read Bicep registry references, so the pins have no
update signal of their own. Two things stand in for it:

- `.\tools\Get-AvmModuleUpdate.ps1` lists every pin next to the newest version
  `br/public` publishes. The [AVM Module Update Check workflow](.github/workflows/avm-module-update.yml)
  runs it on the first day of each quarter and fails - which notifies the maintainer -
  when any module has a newer version. Run it by hand any time; it needs no Azure login.
- Upgrading a module is a normal PR: update every reference **and** the catalogue in
  [docs/bicep-standards.md §4.4](docs/bicep-standards.md#44-avm-version-catalogue) together.
  `tests/Avm-Module-Pinning.Tests.ps1` and `tests/Avm-Module-Update.Tests.ps1` fail the
  PR if either side is left behind or a pin is not published.

## 🐛 Reporting Issues

If you find a bug or have a suggestion, please open an Issue using the provided templates. Include:

- Description of the issue
- Steps to reproduce
- Expected behavior vs. Actual behavior
- Screenshots (if applicable)

Thank you for helping us build SkyCraft!
