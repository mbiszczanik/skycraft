<#
.SYNOPSIS
    Pester 5 tests: every guide drift recording refers only to steps and labels its guide has.

.DESCRIPTION
    tools/guide-drift/recordings/lab-X.Y.json is the committed memory of supervised runs
    (issue #189). A guide edit that renames a portal label must update the recording in the same
    PR, or the next run asks the person again for something already decided - or worse, replays
    a click on the wrong thing. This suite parses each recording's guide with parse.py and
    requires every recorded step id and label to exist there, as a label the runner asks about:
    a resource name that a navigation chain gives in a code span is opened by name and never
    asked about, so a decision for one is rejected (issue #199).

    A field value parse.py marks '"literal": false' (an instruction such as 'Click the "..."
    button', or a value with a bracket token) is never typed by the runner unless the recording
    resolves it (issue #202). So for every field of the guide with that mark, the runner's own
    decision (recording.field_action) must be to type it: the recording gives the field a
    valueOverride, or placeholders that make the value a literal - for '[yourtenant]' in an
    address, a placeholder for the token. A guide edit that adds such a value fails here
    instead of in a live run.

    A step entry may carry '"skip": "<reason>"' (issue #200): the runner never performs that step
    and lists it as skipped with the reason. The reason must be a string with text in it; anything
    else would leave the summary without a reason, and run.py refuses such a recording. The rest of
    a skipped step's entry is checked as for any other step, as it is replayed again once the skip
    is removed; a skip for a step the guide does not have, or for a step with no portal part, fails
    like any other entry for such a step.

    It also keeps tenant data out of this public repository: for every recording, no e-mail
    address, tenant domain or GUID, and only query-free portal.azure.com blade addresses, read
    percent-decoded, without an address, a guest user principal name, an id with or without
    hyphens (issue #206) or a generated resource name, a path segment of 20 or more hex digits
    such as a Policy assignment's name (issue #342); for lab 1.1, the tenant prefix and the guest address of step 1.1.5 are
    environment references. A decision's rejected candidates are the Portal's labels only (issue
    #317): each is 'role "name"', its role one of recording.LABEL_ROLES (no table cell, option or
    tree item, which name a list's entries), and its name not a list row's check box ('Select row
    <display name>'), which names users and service principals of the tenant.

    A step entry may carry '"lateLabels": {"<label>": <minutes>}' (issue #342): a view that lists the
    label only later (step 1.3.10's Policy Compliance grid) is refreshed for up to that many whole
    minutes, from 1 to 60, before the label is reported or asked about. run.py refuses to start on
    any other value, and the label must be one of the step's labels, or the runner would never wait
    for it.

    A step entry may carry '"startBlade": "<blade>"' (issue #207): the blade part of the view the
    step starts on (for a HubsExtension Browse blade, with the resource type it lists), which the
    runner compares the open blade with. It is optional (absent or null is 'not recorded yet');
    when present it must be a non-empty string, which run.py also requires before it starts, and
    it is read as the view it was cut from, by the same rules as a viewUrl.

    A valueOverride reads from the environment ('${NAME}') only an address variable or the tenant
    prefix, or else into a field that names a secret; a placeholder reads only an address
    variable or the tenant prefix, as it fills any label (issue #210). The run masks or redacts
    every value it reads from the environment, in the prompt and in its records. The names and
    the secret field pattern live in tools/guide-drift/recording.py (ADDRESS_ENV,
    TENANT_PREFIX_ENV, SECRET_FIELD), and recording.env_override_problems applies the rule.

.EXAMPLE
    Invoke-Pester -Path .\tests\Guide-Drift-Recording.Tests.ps1

.NOTES
    Project: SkyCraft
    Issue:   #189, #199, #200, #202, #206, #207, #317, #320, #342
#>

#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Parser   = Join-Path $RepoRoot 'tools/guide-drift/parse.py'
$Python   = if ($IsWindows) { 'python' } else { 'python3' }
# Prints, as a JSON array, why each valueOverride of the recording (argv[2]) that reads the
# environment may not (#210): recording.env_override_problems, beside the names it allows.
$EnvOverrideCheck = @'
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from recording import env_override_problems
print(json.dumps(env_override_problems(json.loads(Path(sys.argv[2]).read_bytes()))))
'@

# The problems $EnvOverrideCheck finds in the recording at $Path; nothing when there is none.
function Get-EnvOverrideProblem {
    param([string]$Path)
    $json = & $Python -B -c $EnvOverrideCheck (Join-Path $RepoRoot 'tools/guide-drift') $Path
    if ($LASTEXITCODE -ne 0) { throw "the environment check of '$Path' failed (python exit code $LASTEXITCODE)" }
    @(($json -join "`n") | ConvertFrom-Json)
}

# Example data only: made-up variable names besides the ones recording.py allows.
$EnvOverrideRuleCases = @(
    @{ json = '{ "steps": { "1.1.5": { "valueOverrides": { "Email": "${SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL}" } } } }'; problem = '' }
    @{ json = '{ "steps": { "1.1.2": { "valueOverrides": { "Domain": "${SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX}.example" } } } }'; problem = '' }
    @{ json = '{ "steps": { "1.1.2": { "valueOverrides": { "Password": "${SKYCRAFT_TEST_PASSWORD}" } } } }'; problem = '' }
    @{ json = '{ "steps": { "1.1.4": { "valueOverrides": { "Display name": "${SKYCRAFT_TEST_DISPLAY}" } } } }'; problem = "step 1.1.4 valueOverride 'Display name' reads `${SKYCRAFT_TEST_DISPLAY}, which is neither an address variable nor the tenant prefix, and 'Display name' names no secret: its value is masked or redacted in every run log" }
    @{ json = '{ "placeholders": { "[yourtenant]": "${SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX}", "[guest]": "${SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL}" }, "steps": {} }'; problem = '' }
    @{ json = '{ "steps": { "1.2.3": { "valueOverrides": { "Subscription": "${SKYCRAFT_GUIDE_DRIFT_SUBSCRIPTION}" } } } }'; problem = "step 1.2.3 valueOverride 'Subscription' reads `${SKYCRAFT_GUIDE_DRIFT_SUBSCRIPTION}, which is neither an address variable nor the tenant prefix, and 'Subscription' names no secret: its value is masked or redacted in every run log" }
    @{ json = '{ "steps": { "4.4.7": { "valueOverrides": { "Search": "${SKYCRAFT_GUIDE_DRIFT_ACCOUNT}" } } } }'; problem = "step 4.4.7 valueOverride 'Search' reads `${SKYCRAFT_GUIDE_DRIFT_ACCOUNT}, which is neither an address variable nor the tenant prefix, and 'Search' names no secret: its value is masked or redacted in every run log" }
    @{ json = '{ "placeholders": { "[password]": "${SKYCRAFT_TEST_PASSWORD}" }, "steps": {} }'; problem = "placeholder '[password]' reads `${SKYCRAFT_TEST_PASSWORD}, which is neither an address variable nor the tenant prefix: a placeholder fills any label, and its value is masked or redacted in every run log" }
) | ForEach-Object {
    $file = [System.IO.Path]::GetTempFileName()
    try {
        Set-Content -LiteralPath $file -Value $_.json -Encoding utf8NoBOM
        $_.actual = @(Get-EnvOverrideProblem -Path $file) -join '; '
    } finally { Remove-Item -LiteralPath $file -ErrorAction SilentlyContinue }
    $_
}

# Prints, as a JSON array, every field of the parsed guide (argv[3]) that is marked
# '"literal": false' and that recording.field_action - the runner's own decision - would report
# rather than type with the recording (argv[2]). Each '${NAME}' the recording refers to is set to
# a dummy value first, as the environment is not set here and expand_env stops on a missing name.
$FieldActionCheck = @'
import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from recording import SUBSCRIPTION_ENV, env_names, field_action
recording = json.loads(Path(sys.argv[2]).read_bytes())
steps = json.loads(Path(sys.argv[3]).read_bytes())['steps']
os.environ.update({name: 'guide-drift-test' for name in env_names(recording)})
# The run's subscription (#236): every recording inherits the built-in that fills the Subscription
# field from it, as Invoke-GuideDrift.ps1 sets it. A made-up name.
os.environ[SUBSCRIPTION_ENV] = 'Fictional Subscription'
reported = []
for step in steps:
    for item in step['items']:
        if item['kind'] == 'field' and item.get('literal', True) is False:
            action = field_action(recording, step, item)[0]
            if action in ('instruction', 'unresolved'):
                reported.append({'step': step['id'], 'label': item['label'], 'value': item['value'], 'action': action})
print(json.dumps(reported))
'@

# The roles a rejected candidate may have (#317), read from recording.LABEL_ROLES so that the list
# lives in one place.
$LabelRolesJson = & $Python -B -c 'import json, sys; sys.path.insert(0, sys.argv[1]); from recording import LABEL_ROLES; print(json.dumps(sorted(LABEL_ROLES)))' (Join-Path $RepoRoot 'tools/guide-drift')
if ($LASTEXITCODE -ne 0) { throw "reading recording.LABEL_ROLES failed (python exit code $LASTEXITCODE)" }
$LabelRoles = @(($LabelRolesJson -join "`n") | ConvertFrom-Json)

# The labels of one parsed step: those run.py asks the decider about ('decided': navigation and
# action labels, field labels and the field whose picker a chain opens, #250; never tag names,
# which the runner does not look up by label), or the resource names a chain gives in code spans
# ('resource', #199), which the runner opens by name and never asks about, so a recorded decision
# for one would never be used.
function Get-StepLabel {
    param([object]$Step, [ValidateSet('decided', 'resource')][string]$Kind)
    foreach ($item in @($Step.items)) {
        if ($item.kind -eq 'tag') { continue }
        if ($item.kind -eq 'field') {
            if ($Kind -eq 'decided') { $item.label }
            continue
        }
        if ($Kind -eq 'decided' -and $item.field) { $item.field }
        $labels    = @($item.labels)
        $resources = @($item.resources | Where-Object { $null -ne $_ })
        for ($i = 0; $i -lt $labels.Count; $i++) {
            if (($resources -contains $i) -eq ($Kind -eq 'resource')) { $labels[$i] }
        }
    }
}

# Why a recorded decision for $Label in the parsed $Step can never be used; nothing when it can.
# A key '<label> #<n>' is the n-th time the step names the label (#634, decide.label_key).
function Get-LabelProblem {
    param([object]$Step, [string]$Label)
    if ($Label -cmatch '^(.+) #([2-9]|[1-9]\d+)$') {
        $base = $Matches[1]
        # Items naming the label, each once (decide.label_key counts the same way).
        $named = @(@($Step.items) | Where-Object {
                @(Get-StepLabel -Step ([pscustomobject]@{ items = @($_) }) -Kind decided) -ccontains $base }).Count
        if ($named -ge [int]$Matches[2]) { return }
        return "step $($Step.id) key '$Label' needs $($Matches[2]) items naming '$base', the step has $named"
    }
    if (@(Get-StepLabel -Step $Step -Kind decided) -ccontains $Label) { return }
    if (@(Get-StepLabel -Step $Step -Kind resource) -ccontains $Label) {
        "step $($Step.id) label '$Label' is a resource name, which the runner opens by name and never asks about"
    } else {
        "step $($Step.id) label '$Label' is not in the guide"
    }
}

# Get-LabelProblem on a parsed step with a chain that names a resource, a chain that picks a
# field's value, an action, a field and a tag. Computed here, at discovery: It blocks cannot call file-scope functions.
$LabelFixture = [pscustomobject]@{ id = '9.9.1'; items = @(
        [pscustomobject]@{ kind = 'navigation'; labels = @('Load balancers', 'dev-skycraft-swc-lb', 'Backend pools'); resources = @(1) }
        [pscustomobject]@{ kind = 'navigation'; field = 'Destination'; labels = @('Send to Log Analytics workspace', 'platform-skycraft-swc-law'); resources = @(1) }
        [pscustomobject]@{ kind = 'action'; labels = @('Save') }
        [pscustomobject]@{ kind = 'field'; label = 'Name'; value = 'x' }
        [pscustomobject]@{ kind = 'action'; labels = @('Save') }
        [pscustomobject]@{ kind = 'action'; labels = @('Close', 'Close') }
        [pscustomobject]@{ kind = 'tag'; name = 'Project'; value = 'SkyCraft' }
    )
}
$LabelRuleCases = @(
    @{ label = 'Backend pools'; problem = '' }
    @{ label = 'Save'; problem = '' }
    @{ label = 'Name'; problem = '' }
    @{ label = 'Destination'; problem = '' }
    @{ label = 'Send to Log Analytics workspace'; problem = '' }
    @{ label = 'platform-skycraft-swc-law'; problem = "step 9.9.1 label 'platform-skycraft-swc-law' is a resource name, which the runner opens by name and never asks about" }
    @{ label = 'dev-skycraft-swc-lb'; problem = "step 9.9.1 label 'dev-skycraft-swc-lb' is a resource name, which the runner opens by name and never asks about" }
    @{ label = 'Project'; problem = "step 9.9.1 label 'Project' is not in the guide" }
    @{ label = 'Save #2'; problem = '' }
    @{ label = 'Save #3'; problem = "step 9.9.1 key 'Save #3' needs 3 items naming 'Save', the step has 2" }
    @{ label = 'Name #2'; problem = "step 9.9.1 key 'Name #2' needs 2 items naming 'Name', the step has 1" }
    @{ label = 'Close #2'; problem = "step 9.9.1 key 'Close #2' needs 2 items naming 'Close', the step has 1" }
) | ForEach-Object { $_.actual = @(Get-LabelProblem -Step $LabelFixture -Label $_.label) -join '; '; $_ }

# Why a step entry's 'lateLabels' (#342) cannot be used: not an object of label to minutes, minutes
# that are not a whole number from 1 to 60, and, when the parsed $Step is given, a label that is not
# one of its labels (the runner would never wait for it). recording.late_label_problems, which
# run.py refuses to start with, applies the minutes rule.
function Get-LateLabelProblem {
    param([string]$StepId, [object]$Entry, [object]$Step)
    $late = $Entry.PSObject.Properties['lateLabels']
    if ($null -eq $late) { return }
    if ($late.Value -isnot [pscustomobject]) {
        return "step ${StepId}: 'lateLabels' must be an object of label to minutes"
    }
    foreach ($label in @($late.Value.PSObject.Properties)) {
        $minutes = $label.Value
        if (($minutes -isnot [int] -and $minutes -isnot [long]) -or $minutes -lt 1 -or $minutes -gt 60) {
            "step ${StepId}: 'lateLabels' '$($label.Name)' must be whole minutes from 1 to 60"
        }
        if ($Step -and @(Get-StepLabel -Step $Step -Kind decided) -cnotcontains $label.Name) {
            "step ${StepId}: 'lateLabels' '$($label.Name)' is not a label of the step"
        }
    }
}

$LateRuleCases = @(
    @{ json = '{ "lateLabels": { "Save": 30 } }'; problem = '' }
    @{ json = '{ "lateLabels": { "Save": 1, "Name": 60 } }'; problem = '' }
    @{ json = '{ "labels": {} }'; problem = '' }
    @{ json = '{ "lateLabels": { "Save": 0 } }'; problem = "step 9.9.1: 'lateLabels' 'Save' must be whole minutes from 1 to 60" }
    @{ json = '{ "lateLabels": { "Save": 61 } }'; problem = "step 9.9.1: 'lateLabels' 'Save' must be whole minutes from 1 to 60" }
    @{ json = '{ "lateLabels": { "Save": "30" } }'; problem = "step 9.9.1: 'lateLabels' 'Save' must be whole minutes from 1 to 60" }
    @{ json = '{ "lateLabels": { "Save": 1.5 } }'; problem = "step 9.9.1: 'lateLabels' 'Save' must be whole minutes from 1 to 60" }
    @{ json = '{ "lateLabels": { "Save": true } }'; problem = "step 9.9.1: 'lateLabels' 'Save' must be whole minutes from 1 to 60" }
    @{ json = '{ "lateLabels": { "Cancel": 30 } }'; problem = "step 9.9.1: 'lateLabels' 'Cancel' is not a label of the step" }
    @{ json = '{ "lateLabels": [30] }'; problem = "step 9.9.1: 'lateLabels' must be an object of label to minutes" }
) | ForEach-Object { $_.actual = @(Get-LateLabelProblem -StepId '9.9.1' -Entry ($_.json | ConvertFrom-Json) -Step $LabelFixture) -join '; '; $_ }

# Why a step entry's 'skip' (#200) is malformed; nothing when the entry has none or a reason.
# recording.skip_reason, which run.py checks every entry with, applies the same rule.
function Get-SkipProblem {
    param([string]$StepId, [object]$Entry)
    $skip = $Entry.PSObject.Properties['skip']
    if ($null -eq $skip) { return }
    if ($skip.Value -isnot [string] -or [string]::IsNullOrWhiteSpace($skip.Value)) {
        "step ${StepId}: 'skip' must be the reason the step is skipped, a non-empty string"
    }
}

$SkipRuleCases = @(
    @{ json = '{ "labels": {} }'; problem = '' }
    @{ json = '{ "skip": "Optional: creates a CNAME record no later step uses" }'; problem = '' }
    # The skip wins, and the rest of the entry is kept for the day it is removed.
    @{ json = '{ "skip": "Conceptual", "labels": { "Save": { "decision": "use", "role": "button", "name": "Save" } } }'; problem = '' }
    @{ json = '{ "skip": "" }'; problem = "step 9.9.1: 'skip' must be the reason the step is skipped, a non-empty string" }
    @{ json = '{ "skip": "   " }'; problem = "step 9.9.1: 'skip' must be the reason the step is skipped, a non-empty string" }
    @{ json = '{ "skip": null }'; problem = "step 9.9.1: 'skip' must be the reason the step is skipped, a non-empty string" }
    @{ json = '{ "skip": true }'; problem = "step 9.9.1: 'skip' must be the reason the step is skipped, a non-empty string" }
    @{ json = '{ "skip": 1 }'; problem = "step 9.9.1: 'skip' must be the reason the step is skipped, a non-empty string" }
    @{ json = '{ "skip": ["optional"] }'; problem = "step 9.9.1: 'skip' must be the reason the step is skipped, a non-empty string" }
) | ForEach-Object { $_.actual = @(Get-SkipProblem -StepId '9.9.1' -Entry ($_.json | ConvertFrom-Json)) -join '; '; $_ }

# Why a step's recorded viewUrl must not be in this public repository; nothing when it may. A
# recorded address is the Portal's URL for a blade; the runner (recording.Redactor.view_url)
# leaves out tenant data, ids and query strings, also percent-encoded ones, and this is the
# backstop. Every check reads the address fully decoded, as recording.fully_decoded does: decoded
# until it stops changing ('%40' and the Portal's double-encoded '%2540' are '@', '%2523EXT%2523'
# a guest's '#EXT#'), at most 5 rounds, then NFKC-normalised (a fullwidth at sign, U+FF20, is '@').
function Get-ViewUrlProblem {
    param([string]$StepId, [object]$Url, [string]$Key = 'viewUrl')
    if ($null -eq $Url) { return }
    if ($Url -isnot [string] -or -not $Url.StartsWith('https://portal.azure.com/#', [System.StringComparison]::Ordinal)) {
        return "step $StepId $Key does not start with https://portal.azure.com/#"
    }
    $decoded = $Url
    $settled = $false
    for ($round = 0; $round -lt 5; $round++) {
        $next = [uri]::UnescapeDataString($decoded)
        if ($next -ceq $decoded) { $settled = $true; break }
        $decoded = $next
    }
    if (-not $settled) { return "step $StepId $Key does not stop decoding after 5 rounds" }
    $decoded = $decoded.Normalize([System.Text.NormalizationForm]::FormKC)
    if ($decoded.Contains('@') -or $decoded.Contains('?')) { "step $StepId $Key contains '@' or '?' (also percent-encoded)" }
    if ($decoded -match '#EXT#') { "step $StepId $Key contains a guest user principal name (#EXT#)" }
    if ($decoded -match '[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}' -or $decoded -match '(?<![0-9a-fA-F])[0-9a-fA-F]{32}(?![0-9a-fA-F])') {
        "step $StepId $Key contains an id (with or without hyphens)"
    } elseif ($decoded -match '/[0-9a-fA-F]{20,}(?![0-9A-Za-z])') {
        # A generated resource name (issue #342): a Policy assignment is named with 24 hex digits.
        "step $StepId $Key contains a generated resource name (a path segment of 20 or more hex digits)"
    }
}

# Why a step entry's startBlade (#207) is malformed or must not be in this public repository;
# nothing when the entry has none (absent or null: not recorded yet) or a well-formed one. The
# runner records the blade part of a redacted view (recording.view_blade) and refuses a
# startBlade that is not a non-empty string (recording.start_blade); a blade is read as the view
# it was cut from, by Get-ViewUrlProblem.
function Get-StartBladeProblem {
    param([string]$StepId, [object]$Entry)
    $blade = $Entry.PSObject.Properties['startBlade']
    if ($null -eq $blade -or $null -eq $blade.Value) { return }
    if ($blade.Value -isnot [string] -or [string]::IsNullOrWhiteSpace($blade.Value)) {
        return "step ${StepId}: 'startBlade' must be the blade part of a Portal view, a non-empty string"
    }
    Get-ViewUrlProblem -StepId $StepId -Url ('https://portal.azure.com/#' + $blade.Value) -Key 'startBlade'
}

# Example data only: made-up ids and example.com.
$StartBladeRuleCases = @(
    @{ json = '{ "labels": {} }'; problem = '' }
    @{ json = '{ "startBlade": null }'; problem = '' }
    @{ json = '{ "startBlade": "Microsoft_AAD_IAM/GroupDetailsMenuBlade/~/Members" }'; problem = '' }
    @{ json = '{ "startBlade": "resource/subscriptions/<id>/resourceGroups/dev-skycraft-swc-rg/providers/Microsoft.Network/loadBalancers/dev-skycraft-swc-lb/backendPools" }'; problem = '' }
    # A Browse blade keeps the resource type it lists (percent-encoded '/'), which is no tenant data.
    @{ json = '{ "startBlade": "HubsExtension/BrowseResource.ReactView/resourceType/Microsoft.Network%2FloadBalancers" }'; problem = '' }
    @{ json = '{ "startBlade": "HubsExtension/BrowseResource/resourceType/someone%2540example.com" }'; problem = "step 9.9.1 startBlade contains '@' or '?' (also percent-encoded)" }
    @{ json = '{ "startBlade": "HubsExtension/BrowseResource/resourceType/1111111122223333444455555555aaaa" }'; problem = 'step 9.9.1 startBlade contains an id (with or without hyphens)' }
    @{ json = '{ "startBlade": "" }'; problem = "step 9.9.1: 'startBlade' must be the blade part of a Portal view, a non-empty string" }
    @{ json = '{ "startBlade": "   " }'; problem = "step 9.9.1: 'startBlade' must be the blade part of a Portal view, a non-empty string" }
    @{ json = '{ "startBlade": true }'; problem = "step 9.9.1: 'startBlade' must be the blade part of a Portal view, a non-empty string" }
    @{ json = '{ "startBlade": 1 }'; problem = "step 9.9.1: 'startBlade' must be the blade part of a Portal view, a non-empty string" }
    @{ json = '{ "startBlade": "UserBlade/upn/someone%2540example.com" }'; problem = "step 9.9.1 startBlade contains '@' or '?' (also percent-encoded)" }
    @{ json = '{ "startBlade": "Blade/id/11111111-2222-3333-4444-555555555555" }'; problem = 'step 9.9.1 startBlade contains an id (with or without hyphens)' }
) | ForEach-Object { $_.actual = @(Get-StartBladeProblem -StepId '9.9.1' -Entry ($_.json | ConvertFrom-Json)) -join '; '; $_ }

# Example data only: example.com and made-up ids.
$ViewUrlRuleCases = @(
    @{ url = 'https://portal.azure.com/#view/Microsoft_AAD_IAM/GroupsManagementMenuBlade/~/AllGroups'; problem = '' }
    @{ url = 'https://portal.azure.com/#view/Group/groupId/<id>'; problem = '' }
    @{ url = 'https://portal.azure.com/#view/Group/name/SkyCraft%20Admins'; problem = '' }
    @{ url = 'https://example.com/#view/One'; problem = 'step 9.9.1 viewUrl does not start with https://portal.azure.com/#' }
    @{ url = 'https://portal.azure.com/#view/User/upn/someone@example.com'; problem = "step 9.9.1 viewUrl contains '@' or '?' (also percent-encoded)" }
    @{ url = 'https://portal.azure.com/#view/User/upn/someone%40example.com'; problem = "step 9.9.1 viewUrl contains '@' or '?' (also percent-encoded)" }
    @{ url = 'https://portal.azure.com/#view/Blade/filter%3Fname'; problem = "step 9.9.1 viewUrl contains '@' or '?' (also percent-encoded)" }
    @{ url = 'https://portal.azure.com/#view/User/upn/someone_example.com%23EXT%23'; problem = 'step 9.9.1 viewUrl contains a guest user principal name (#EXT#)' }
    @{ url = 'https://portal.azure.com/#view/Blade/id/11111111-2222-3333-4444-555555555555'; problem = 'step 9.9.1 viewUrl contains an id (with or without hyphens)' }
    @{ url = 'https://portal.azure.com/#view/Blade/id/1111111122223333444455555555aaaa'; problem = 'step 9.9.1 viewUrl contains an id (with or without hyphens)' }
    @{ url = 'https://portal.azure.com/#view/Blade/id/%2F1111111122223333444455555555aaaa'; problem = 'step 9.9.1 viewUrl contains an id (with or without hyphens)' }
    # Double-encoded, as the Portal encodes blade inputs, and a fullwidth at sign (U+FF20).
    @{ url = 'https://portal.azure.com/#view/User/upn/someone%2540example.com'; problem = "step 9.9.1 viewUrl contains '@' or '?' (also percent-encoded)" }
    @{ url = 'https://portal.azure.com/#view/User/u/someone%2540example%252Ecom'; problem = "step 9.9.1 viewUrl contains '@' or '?' (also percent-encoded)" }
    @{ url = 'https://portal.azure.com/#view/User/upn/someone_example.com%2523EXT%2523'; problem = 'step 9.9.1 viewUrl contains a guest user principal name (#EXT#)' }
    @{ url = 'https://portal.azure.com/#view/Blade/id/%252F1111111122223333444455555555aaaa'; problem = 'step 9.9.1 viewUrl contains an id (with or without hyphens)' }
    @{ url = 'https://portal.azure.com/#view/User/upn/someone%EF%BC%A0example.com'; problem = "step 9.9.1 viewUrl contains '@' or '?' (also percent-encoded)" }
    @{ url = 'https://portal.azure.com/#view/User/upn/x%2525252525252540example.com'; problem = 'step 9.9.1 viewUrl does not stop decoding after 5 rounds' }
    # A generated resource name, 24 hex digits made up here, also percent-encoded; fewer digits, or
    # inside a longer word, is none.
    @{ url = 'https://portal.azure.com/#view/Blade/assignmentId/%2Fproviders%2Fpolicyassignments%2F0123456789abcdef01234567/scopes~/x'; problem = 'step 9.9.1 viewUrl contains a generated resource name (a path segment of 20 or more hex digits)' }
    @{ url = 'https://portal.azure.com/#view/Blade/policyassignments%252F0123456789ABCDEF01234567'; problem = 'step 9.9.1 viewUrl contains a generated resource name (a path segment of 20 or more hex digits)' }
    @{ url = 'https://portal.azure.com/#view/Blade/policyassignments%2F<id>/scopes~/x'; problem = '' }
    @{ url = 'https://portal.azure.com/#view/Blade/name/1111111111111111111'; problem = '' }
    @{ url = 'https://portal.azure.com/#view/Blade/name/x0123456789abcdef01234567'; problem = '' }
) | ForEach-Object { $_.actual = @(Get-ViewUrlProblem -StepId '9.9.1' -Url $_.url) -join '; '; $_ }

# Why a decision's rejected candidates must not be in this public repository; nothing when they may
# (#317). The runner keeps only the Portal's labels (recording.rejected_candidates): an entry is
# 'role "name"' with ' (xN)' when several elements share it, the role one of $LabelRoles, and the
# name no list row's check box ('Select row ' and the row's display name, in any role or case). A
# problem names the entry by its position, never by its text, so that a failure does not print a
# directory object's name into a CI log.
function Get-RejectedProblem {
    param([string]$StepId, [string]$Label, [object]$Entry, [string[]]$Roles)
    $rejected = $Entry.PSObject.Properties['rejected']
    if ($null -eq $rejected -or $null -eq $rejected.Value) { return }
    $entries = @($rejected.Value)
    for ($i = 0; $i -lt $entries.Count; $i++) {
        $at = "step $StepId label '$Label': rejected entry $($i + 1)"
        if ($entries[$i] -isnot [string] -or $entries[$i] -cnotmatch '^(?<role>[a-z]+) "(?<name>.*)"(?: \(x\d+\))?$') {
            "$at is not 'role ""name""'"
            continue
        }
        if ($Matches.role -cnotin $Roles) { "$at has the role '$($Matches.role)', which names a list's entry, not a label" }
        if ($Matches.name -match '^\s*select row\b') { "$at is a list row's check box ('Select row ...'), named after the row's data" }
    }
}

# Example data only: the lab's fictional names and contoso.
$RejectedRuleCases = @(
    @{ json = '{ "decision": "ignore" }'; problem = '' }
    @{ json = '{ "rejected": [] }'; problem = '' }
    @{ json = '{ "rejected": ["button \"Add members\"", "tab \"Basics\" (x2)", "textbox \"Email information *\"", "checkbox \"Select all\"", "button \"Select rows to compare\""] }'; problem = '' }
    @{ json = '{ "rejected": ["button \"Add\"", "checkbox \"Select row Illidan Stormrage\""] }'; problem = "step 9.9.1 label 'Malfurion Stormrage': rejected entry 2 is a list row's check box ('Select row ...'), named after the row's data" }
    @{ json = '{ "rejected": ["checkbox \"select row Contoso Reporting\" (x2)"] }'; problem = "step 9.9.1 label 'Malfurion Stormrage': rejected entry 1 is a list row's check box ('Select row ...'), named after the row's data" }
    @{ json = '{ "rejected": ["link \"Select row Khadgar Archmage\""] }'; problem = "step 9.9.1 label 'Malfurion Stormrage': rejected entry 1 is a list row's check box ('Select row ...'), named after the row's data" }
    @{ json = '{ "rejected": ["cell \"Chromie Timewalker\""] }'; problem = "step 9.9.1 label 'Malfurion Stormrage': rejected entry 1 has the role 'cell', which names a list's entry, not a label" }
    @{ json = '{ "rejected": ["option \"Illidan Stormrage\""] }'; problem = "step 9.9.1 label 'Malfurion Stormrage': rejected entry 1 has the role 'option', which names a list's entry, not a label" }
    @{ json = '{ "rejected": ["treeitem \"Contoso Root Group\""] }'; problem = "step 9.9.1 label 'Malfurion Stormrage': rejected entry 1 has the role 'treeitem', which names a list's entry, not a label" }
    @{ json = '{ "rejected": ["gridcell \"Select row Khadgar Archmage\""] }'; problem = "step 9.9.1 label 'Malfurion Stormrage': rejected entry 1 has the role 'gridcell', which names a list's entry, not a label; step 9.9.1 label 'Malfurion Stormrage': rejected entry 1 is a list row's check box ('Select row ...'), named after the row's data" }
    @{ json = '{ "rejected": ["Illidan Stormrage", 1] }'; problem = "step 9.9.1 label 'Malfurion Stormrage': rejected entry 1 is not 'role ""name""'; step 9.9.1 label 'Malfurion Stormrage': rejected entry 2 is not 'role ""name""'" }
) | ForEach-Object { $_.actual = @(Get-RejectedProblem -StepId '9.9.1' -Label 'Malfurion Stormrage' -Entry ($_.json | ConvertFrom-Json) -Roles $LabelRoles) -join '; '; $_ }

# Why a step's recorded viewUrl, startBlade or result.text may name a person (#320); nothing when it
# may. The words of the lab's own guide are the lab's resource and fictional user names; the
# runner refuses any display name it saw (run.py, Runner.holds_name), and this is the backstop for
# what it could not see. A result's text may hold only words the guide holds (compared regardless
# of case). A view or blade is read fully decoded, and a path segment that reads as prose (it has
# a space and is no JSON value) may hold only such words too; a blade's own names ('UserBlade',
# 'Microsoft_AAD_IAM') have no space. A problem names the entry by its position, never by its
# text, so a failure prints no name into a CI log.
function Get-NameProblem {
    param([string]$StepId, [string]$Key, [object]$Text, [string[]]$GuideWords)
    if ($Text -isnot [string] -or [string]::IsNullOrEmpty($Text)) { return }
    $allowed = @{}
    foreach ($word in $GuideWords) { $allowed[$word.ToLowerInvariant()] = $true }
    if ($Key -eq 'result.text') {
        $position = 0
        foreach ($m in [regex]::Matches($Text, '[\p{L}\p{N}]+')) {
            $position++
            if (-not $allowed.ContainsKey($m.Value.ToLowerInvariant())) {
                "step $StepId $Key word $position is not in the lab's guide: only the lab's own resource and fictional user names may be recorded"
            }
        }
        return
    }
    $decoded = $Text
    for ($round = 0; $round -lt 5; $round++) {
        $next = [uri]::UnescapeDataString($decoded)
        if ($next -ceq $decoded) { break }
        $decoded = $next
    }
    $segment = 0
    foreach ($part in ($decoded -split '/')) {
        $segment++
        if ($part -notmatch '\s' -or $part -match '^\s*[\{\["]') { continue }
        $position = 0
        foreach ($m in [regex]::Matches($part, '[\p{L}\p{N}]+')) {
            $position++
            if (-not $allowed.ContainsKey($m.Value.ToLowerInvariant())) {
                "step $StepId $Key segment $segment word $position is not in the lab's guide: only the lab's own resource and fictional user names may be recorded"
            }
        }
    }
}

# Example data only: the lab's fictional names, and made-up ones that are in no guide.
$NameRuleWords = @('Group', 'Malfurion', 'Stormrage', 'SkyCraft', 'Admins', 'Users')
$NameRuleCases = @(
    @{ key = 'result.text'; text = 'Malfurion Stormrage'; problem = '' }
    @{ key = 'result.text'; text = 'group skycraft-admins'; problem = '' }
    @{ key = 'result.text'; text = 'Khadgar Archmage'; problem = "step 9.9.1 result.text word 1 is not in the lab's guide: only the lab's own resource and fictional user names may be recorded; step 9.9.1 result.text word 2 is not in the lab's guide: only the lab's own resource and fictional user names may be recorded" }
    @{ key = 'result.text'; text = 'Users of Jaina Proudmoore'; problem = "step 9.9.1 result.text word 2 is not in the lab's guide: only the lab's own resource and fictional user names may be recorded; step 9.9.1 result.text word 3 is not in the lab's guide: only the lab's own resource and fictional user names may be recorded; step 9.9.1 result.text word 4 is not in the lab's guide: only the lab's own resource and fictional user names may be recorded" }
    @{ key = 'viewUrl'; text = 'https://portal.azure.com/#view/Microsoft_AAD_IAM/GroupsManagementMenuBlade/~/AllGroups'; problem = '' }
    @{ key = 'viewUrl'; text = 'https://portal.azure.com/#view/Group/name/SkyCraft%20Admins'; problem = '' }
    @{ key = 'viewUrl'; text = 'https://portal.azure.com/#view/UserProfile/name/Khadgar%20Archmage'; problem = "step 9.9.1 viewUrl segment 7 word 1 is not in the lab's guide: only the lab's own resource and fictional user names may be recorded; step 9.9.1 viewUrl segment 7 word 2 is not in the lab's guide: only the lab's own resource and fictional user names may be recorded" }
    @{ key = 'startBlade'; text = 'https://portal.azure.com/#UserProfile/name/Jaina%2520Proudmoore'; problem = "step 9.9.1 startBlade segment 6 word 1 is not in the lab's guide: only the lab's own resource and fictional user names may be recorded; step 9.9.1 startBlade segment 6 word 2 is not in the lab's guide: only the lab's own resource and fictional user names may be recorded" }
) | ForEach-Object { $_.actual = @(Get-NameProblem -StepId '9.9.1' -Key $_.key -Text $_.text -GuideWords $NameRuleWords) -join '; '; $_ }

$RecordingCases = Get-ChildItem -Path (Join-Path $RepoRoot 'tools/guide-drift/recordings') -Filter 'lab-*.json' |
    ForEach-Object {
        $file      = $_
        $raw       = Get-Content -Raw -LiteralPath $file.FullName
        $recording = $raw | ConvertFrom-Json
        $guidePath = Join-Path $RepoRoot $recording.guide
        # Read through --out, never stdout: on Windows a piped stdout is decoded with the console
        # code page, and guides contain characters outside it (see Guide-Drift-Parser.Tests.ps1).
        $parsed   = $null
        $reported = @()
        if (Test-Path -LiteralPath $guidePath) {
            $out = [System.IO.Path]::GetTempFileName()
            try {
                & $Python $Parser $guidePath --out $out --repo-root $RepoRoot
                if ($LASTEXITCODE -eq 0) {
                    $parsed = Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json
                    # json.dumps escapes non-ASCII, so the console code page cannot garble stdout.
                    $reportedJson = & $Python -B -c $FieldActionCheck (Join-Path $RepoRoot 'tools/guide-drift') $file.FullName $out
                    if ($LASTEXITCODE -ne 0) {
                        throw "the field_action check of '$($file.Name)' failed (python exit code $LASTEXITCODE)"
                    }
                    $reported = @(($reportedJson -join "`n") | ConvertFrom-Json)
                }
            } finally { Remove-Item -LiteralPath $out -ErrorAction SilentlyContinue }
        }

        # Per parsed step: the step itself (its labels are checked by Get-LabelProblem), the keys a
        # value override can name (field labels and tag names), and every text a placeholder can
        # appear in (field and tag values, and resource names, #199).
        $stepById  = @{}
        $valueKeys = @{}
        $allValues = [System.Collections.Generic.List[string]]::new()
        if ($parsed) {
            foreach ($step in @($parsed.steps)) {
                $stepById[$step.id] = $step
                $valueKeys[$step.id] = @($step.items | ForEach-Object {
                        if ($_.kind -eq 'field') { $_.label } elseif ($_.kind -eq 'tag') { $_.name }
                    })
                foreach ($item in @($step.items)) {
                    if ($item.kind -in 'field', 'tag' -and $item.value) { $allValues.Add([string]$item.value) }
                }
                foreach ($name in @(Get-StepLabel -Step $step -Kind resource)) { $allValues.Add([string]$name) }
            }
        }

        $malformed = @(
            foreach ($prop in $recording.steps.PSObject.Properties) {
                Get-SkipProblem -StepId $prop.Name -Entry $prop.Value
                Get-LateLabelProblem -StepId $prop.Name -Entry $prop.Value -Step $stepById[$prop.Name]
                $labelsObject = $prop.Value.labels
                if ($null -ne $labelsObject) {
                    foreach ($entry in @($labelsObject.PSObject.Properties)) {
                        $d = $entry.Value
                        if ($d.decision -cnotin 'use', 'ignore', 'gone') { "step $($prop.Name) label '$($entry.Name)': decision '$($d.decision)'" }
                        if ($d.decision -ceq 'use' -and (-not $d.name -or -not $d.role)) { "step $($prop.Name) label '$($entry.Name)': 'use' needs a name and a role" }
                        if ($d.decision -ceq 'use' -and $d.severity -and $d.severity -cnotin 'misleading', 'cosmetic') { "step $($prop.Name) label '$($entry.Name)': severity '$($d.severity)'" }
                    }
                }
                $result = $prop.Value.result
                if ($null -ne $result -and ($result.text -isnot [string] -or [string]::IsNullOrWhiteSpace($result.text))) {
                    "step $($prop.Name): result must be null or an object with a non-empty text"
                }
            }
        )

        $missing = @(
            foreach ($prop in $recording.steps.PSObject.Properties) {
                $id = $prop.Name
                if (-not $stepById.ContainsKey($id)) { "step $id is not in the guide"; continue }
                if ($stepById[$id].portal -eq $false) { "step $id is not a portal step, so its entry is never used" }
                $labelsObject = $prop.Value.labels
                if ($null -ne $labelsObject) {
                    foreach ($label in @($labelsObject.PSObject.Properties | ForEach-Object { $_.Name })) {
                        Get-LabelProblem -Step $stepById[$id] -Label $label
                    }
                }
                $overrides = $prop.Value.valueOverrides
                if ($null -ne $overrides) {
                    foreach ($key in @($overrides.PSObject.Properties | ForEach-Object { $_.Name })) {
                        if ($valueKeys[$id] -cnotcontains $key) { "step $id override '$key' is not a field or tag of the step" }
                    }
                }
            }
            if ($parsed -and $null -ne $recording.placeholders) {
                foreach ($key in @($recording.placeholders.PSObject.Properties | ForEach-Object { $_.Name })) {
                    if (-not @($allValues | Where-Object { $_.Contains($key) })) { "placeholder '$key' appears in no field value, tag value or resource name of the guide" }
                }
            }
        )

        # Every field the guide marks '"literal": false' needs a valueOverride, or placeholders
        # that leave a literal (#202): field_action, run in Python above, reports the others.
        $unresolved = @(
            foreach ($field in $reported) {
                "step $($field.step) field '$($field.label)': '$($field.value)' would be reported as $($field.action), not typed; add a valueOverride, or a placeholder for each [token]"
            }
        )

        # A value from the environment the run would mask in a field that names no secret (#210).
        $badEnvRefs = @(Get-EnvOverrideProblem -Path $file.FullName)

        $badUrls = @(
            foreach ($prop in $recording.steps.PSObject.Properties) {
                Get-ViewUrlProblem -StepId $prop.Name -Url $prop.Value.viewUrl
            }
        )

        $badBlades = @(
            foreach ($prop in $recording.steps.PSObject.Properties) {
                Get-StartBladeProblem -StepId $prop.Name -Entry $prop.Value
            }
        )

        $badRejected = @(
            foreach ($prop in $recording.steps.PSObject.Properties) {
                $labelsObject = $prop.Value.labels
                if ($null -eq $labelsObject) { continue }
                foreach ($entry in @($labelsObject.PSObject.Properties)) {
                    Get-RejectedProblem -StepId $prop.Name -Label $entry.Name -Entry $entry.Value -Roles $LabelRoles
                }
            }
        )

        # The words of the lab's own guide: its resource and fictional user names (#320).
        $guideWords = @()
        if (Test-Path -LiteralPath $guidePath) {
            $guideWords = @([regex]::Matches((Get-Content -Raw -Encoding utf8 -LiteralPath $guidePath), '[\p{L}\p{N}]+') |
                    ForEach-Object { $_.Value } | Sort-Object -Unique)
        }
        $badNames = @(
            foreach ($prop in $recording.steps.PSObject.Properties) {
                $entry = $prop.Value
                Get-NameProblem -StepId $prop.Name -Key 'viewUrl' -Text $entry.viewUrl -GuideWords $guideWords
                $blade = $entry.PSObject.Properties['startBlade']
                if ($blade) { Get-NameProblem -StepId $prop.Name -Key 'startBlade' -Text ('https://portal.azure.com/#' + $blade.Value) -GuideWords $guideWords }
                $result = $entry.PSObject.Properties['result']
                if ($result -and $result.Value -and $result.Value.PSObject.Properties['text']) {
                    Get-NameProblem -StepId $prop.Name -Key 'result.text' -Text $result.Value.text -GuideWords $guideWords
                }
            }
        )

        @{
            file        = $file.Name
            lab         = $recording.lab
            guidePath   = $guidePath
            guideExists = (Test-Path -LiteralPath $guidePath)
            parsed      = [bool]$parsed
            labMatches  = [bool]($parsed -and $recording.lab -eq $parsed.lab)
            nameMatches = ($file.BaseName -ceq "lab-$($recording.lab)")
            missing     = $missing
            unresolved  = $unresolved
            badEnvRefs  = $badEnvRefs
            malformed   = $malformed
            badUrls     = $badUrls
            badBlades   = $badBlades
            badRejected = $badRejected
            badNames    = $badNames
            guideWordCount = $guideWords.Count
            raw         = $raw
        }
    }

Describe 'Guide drift recordings - every one refers to a real guide' {
    It 'has recordings to check' -ForEach @(@{ count = @($RecordingCases).Count }) {
        $count | Should -BeGreaterThan 0
    }

    It "'<file>' is named lab-<lab>.json and names a guide that exists, parses and carries its lab number" -ForEach $RecordingCases {
        $nameMatches | Should -BeTrue -Because "the file name must be lab-$lab.json"
        $guideExists | Should -BeTrue -Because "the guide '$guidePath' must exist"
        $parsed      | Should -BeTrue -Because "parse.py must parse '$guidePath'"
        $labMatches  | Should -BeTrue -Because "the guide's lab number must be $lab"
    }

    It "'<file>' refers only to steps, labels, fields and placeholders the parser finds in that guide" -ForEach $RecordingCases {
        $missing | Should -BeNullOrEmpty -Because ($missing -join '; ')
    }
}

Describe 'Guide drift recordings - a decision is recorded only for a label the runner asks about' {
    It "reports a recorded decision for '<label>' as '<problem>' (empty: it can be replayed)" -ForEach $LabelRuleCases {
        # A resource name (#199) is opened by name and never asked about, so a hand-written
        # decision for it fails here instead of passing and never being replayed.
        $actual | Should -Be $problem
    }
}

Describe 'Guide drift recordings - every value the runner types is a literal' {
    It "'<file>' resolves every field its guide marks literal: false, by a valueOverride or placeholders" -ForEach $RecordingCases {
        $unresolved | Should -BeNullOrEmpty -Because ($unresolved -join '; ')
    }
}

Describe 'Guide drift recordings - a value from the environment is an address, the tenant prefix or a secret' {
    It "'<file>' reads any other environment variable only into a field that names a secret" -ForEach $RecordingCases {
        # The run shows such a value as [secret] (recording.typed_secrets), so a plain field reading
        # one would be reported under a mask. A problem names the variable, never its value.
        $badEnvRefs | Should -BeNullOrEmpty -Because ($badEnvRefs -join '; ')
    }

    It "reports the recording <json> as '<problem>' (empty: it may read the environment so)" -ForEach $EnvOverrideRuleCases {
        $actual | Should -Be $problem
    }
}

Describe 'Guide drift recordings - a skip gives its reason' {
    It "reports the step entry <json> as '<problem>' (empty: well-formed)" -ForEach $SkipRuleCases {
        # A skip without a reason leaves the summary silent on why the step was not checked, and
        # run.py refuses to start on such a recording: it fails here, not at the start of a run.
        $actual | Should -Be $problem
    }
}

Describe 'Guide drift recordings - a late label waits whole minutes for a label of its step' {
    It "reports the step entry <json> as '<problem>' (empty: well-formed)" -ForEach $LateRuleCases {
        # run.py refuses to start on minutes outside 1..60 (recording.late_label_problems); a label
        # the step does not have would never be waited for. Both fail here, not in a live run.
        $actual | Should -Be $problem
    }
}

Describe 'Guide drift recordings - every decision is one replay can act on' {
    It "'<file>' records only use (with name and role), ignore or gone decisions, a well-formed result, skip and late labels" -ForEach $RecordingCases {
        # ReplayDecider indexes entry['decision'] and entry['name'] directly, so a missing key
        # raises KeyError, and a use entry without a role matches any role. An unrecognised
        # decision value is treated as no answer. A hand edit that breaks the shape must fail here,
        # not in the middle of a supervised run.
        $malformed | Should -BeNullOrEmpty -Because ($malformed -join '; ')
    }
}

Describe 'Guide drift recordings - nothing tenant-specific is literal (this repository is public)' {
    It "'<file>' contains no e-mail address" -ForEach $RecordingCases {
        ($raw -match '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}') | Should -BeFalse -Because 'an address belongs in the environment (${NAME}), not in a public file'
    }

    It "'<file>' contains no literal tenant domain" -ForEach $RecordingCases {
        # [yourtenant].onmicrosoft.com and ${...}.onmicrosoft.com are fine: ] and } are not matched.
        # The match is asserted as a boolean so a failure never prints the recording into a CI log.
        ($raw -match '[A-Za-z0-9-]+\.onmicrosoft\.com') | Should -BeFalse -Because 'a tenant domain belongs in the environment (${NAME}), not in a public file'
    }

    It "'<file>' contains no GUID" -ForEach $RecordingCases {
        ($raw -match '[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}') | Should -BeFalse -Because 'a tenant, subscription or object id must not be recorded'
    }

    It "'<file>' contains no guest user principal name" -ForEach $RecordingCases {
        # A guest UPN ('me_example.com#EXT#@[tenantdomain]') passes the e-mail check once the
        # tenant domain is redacted, yet still names a real person; the runner records it as
        # ${NAME|upn} instead.
        ($raw -match '#EXT#') | Should -BeFalse -Because 'a guest address belongs in the environment (${NAME}), not in a public file'
    }

    It "'<file>' records only portal.azure.com blade addresses without query or tenant" -ForEach $RecordingCases {
        $badUrls | Should -BeNullOrEmpty -Because ($badUrls -join '; ')
    }

    It "reports the viewUrl <url> as '<problem>' (empty: it may be recorded)" -ForEach $ViewUrlRuleCases {
        $actual | Should -Be $problem
    }

    It "'<file>' records only start blades that are the blade part of a Portal view, without query, tenant or id" -ForEach $RecordingCases {
        $badBlades | Should -BeNullOrEmpty -Because ($badBlades -join '; ')
    }

    It "reports the step entry <json> as '<problem>' (empty: its startBlade may be recorded)" -ForEach $StartBladeRuleCases {
        # A startBlade run.py refuses fails here, not at the start of a run; one with tenant or
        # personal data fails like a viewUrl that holds them.
        $actual | Should -Be $problem
    }

    It "'<file>' rejects only the Portal's labels, no list entry and no list row's check box" -ForEach $RecordingCases {
        # A problem names the entry by position only, so this failure prints no directory object.
        $badRejected | Should -BeNullOrEmpty -Because ($badRejected -join '; ')
    }

    It "reports the decision <json> as '<problem>' (empty: its rejected candidates may be recorded)" -ForEach $RejectedRuleCases {
        $actual | Should -Be $problem
    }

    It "'<file>' records in viewUrl, startBlade and result.text only the lab's own resource and fictional user names" -ForEach $RecordingCases {
        # Read the guide's words before judging: an empty set would flag everything, or nothing.
        $guideWordCount | Should -BeGreaterThan 0
        # A problem names the entry by position only, so this failure prints no name.
        $badNames | Should -BeNullOrEmpty -Because ($badNames -join '; ')
    }

    It "reports the <key> '<text>' as '<problem>' (empty: it may be recorded)" -ForEach $NameRuleCases {
        $actual | Should -Be $problem
    }
}

Describe 'Guide drift recording for lab 1.1 - tenant values come from the environment' {
    BeforeAll {
        $repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
        $script:Lab11 = Get-Content -Raw -LiteralPath (Join-Path $repoRoot 'tools/guide-drift/recordings/lab-1.1.json') | ConvertFrom-Json
    }

    It 'replaces [yourtenant] from the environment' {
        $script:Lab11.placeholders.'[yourtenant]' | Should -Be '${SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX}'
    }

    It 'overrides the guest address of step 1.1.5 from the environment' {
        $script:Lab11.steps.'1.1.5'.valueOverrides.Email | Should -Be '${SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL}'
    }
}
