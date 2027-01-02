<#
.SYNOPSIS
    Pester 5 tests for tools/guide-drift/parse.py, the guide-to-steps parser of the guide drift tool.

.DESCRIPTION
    The parser is Python standard library only, so this suite runs on the ubuntu-latest runner
    without a browser. Two kinds of test:

      FIXTURES - small guides written here, parsed through a temp file, asserting the rules of
      issue #189: only '### Step X.Y.N:' sections are read; fenced code is skipped; where a step
      has '#### Option 1:' or '#### Option A:' headings only one option is read (plus the step's
      Expected Result), the first with an item, named in the step's "option" (#201; pinned on
      lab 3.2, rules in test_parse.py); bold spans that are not UI elements are dropped;
      'A -> B' chains become navigation; 'Search for **X**' becomes a search of the Portal;
      '- **Label**: value' list items and Field | Value tables become fields, and so does
      '- Label: value' when the value is a bold or code span (#198); a field value that is an
      instruction or holds a bracket token is marked literal: false (#202);
      Name | Value and Tag | Value tables become tags; the images a step references are collected.
      A list after 'verify:' or after an Expected Result ending in a colon holds checks for the
      Expected Result, not steps (#224; pinned on labs 2.2 and 4.1, rules in test_parse.py), and
      so does a list or a form table after a line that starts with 'Verify' or 'Confirm' and
      ends in a colon (#246; pinned on labs 2.2, 3.2, 4.1 and 5.2).
      A chain step that is one code span is a resource name among the chain's labels, its index
      in "resources" (#199; pinned on labs 3.2, 4.2 and 5.2, rules in test_parse.py), and so is
      one with a verb and the resource's kind around its code span, one name per segment of a
      path; a chain after a plain field label picks that field's value ("field"); and a chain
      ends at the full stop that ends its sentence (#250; pinned on labs 4.2, 4.3, 5.1, 5.2 and
      5.3, rules in test_parse.py). A caption before a description gives no item, a caption of
      one lab is no label in that lab only, and lines outside every option are read; the guide
      lines of labs 3.3-5.3 that left a step without its navigation are pinned (#203). A label
      right after 'check', 'uncheck', 'enable' and the other verbs that state a check box's state
      carries that state ("checked", "unchecked"), so the runner sets the box instead of toggling
      it; a switch set to a value ('Toggle **X** to **Enabled**') carries the value's state and the
      value is no label, a label that 'Leave' or 'Make sure' gives a state word ('Leave **X**
      unchecked') carries that state, and a place after 'under' ('Under **Settings**, ...') is no
      label.
      One guide line of each shape in use is pinned, and so is the whole list of stated labels
      (#296; rules in test_parse.py).

      THE 17 GUIDES - every module-*/X.Y-*/lab-guide-X.Y.md parses, its step ids match its
      headings in order, and no label or value carries markup or comment residue. This does NOT
      enforce the multi-modal structure of docs/lab-guide-standards.md section 5; only 3 guides
      use it today.

    -ForEach cases are computed at discovery time (file scope), as every suite in this directory
    does; fixtures are parsed in BeforeAll, because It blocks cannot see file-scope variables.

.EXAMPLE
    Invoke-Pester -Path .\tests\Guide-Drift-Parser.Tests.ps1

.NOTES
    Project: SkyCraft
    Issue:   #189
#>

#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

# Pester 5 runs It blocks in a later phase than file scope, so everything they use is set up in
# BeforeAll. Only -ForEach case data must be computed at file scope (discovery time).
BeforeAll {
    $script:RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
    $script:Parser   = Join-Path $script:RepoRoot 'tools/guide-drift/parse.py'
    $script:Python   = if ($IsWindows) { 'python' } else { 'python3' }

    # Parses markdown text through a temp file and returns the steps object. Images are resolved
    # relative to the temp file's directory, so fixtures that need images create them beside it.
    function ConvertFrom-GuideFixture {
        param([string]$Markdown, [string]$Directory = (Join-Path $TestDrive ("guide-" + [guid]::NewGuid())))
        New-Item -ItemType Directory -Path $Directory -Force | Out-Null
        $guide = Join-Path $Directory 'lab-guide-9.9.md'
        $out   = Join-Path $Directory 'steps.json'
        $err   = Join-Path $Directory 'stderr.txt'
        Set-Content -LiteralPath $guide -Value $Markdown -Encoding utf8 -NoNewline
        # The JSON goes through --out and is read back as UTF-8: a piped stdout is re-encoded
        # by the console code page on Windows, which this test must not depend on.
        & $script:Python $script:Parser $guide --out $out 2> $err
        if ($LASTEXITCODE -ne 0) { throw "parse.py failed ($LASTEXITCODE): $(Get-Content -Raw -LiteralPath $err)" }
        Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json
    }

    $script:CoreFixture = @'
# Lab 9.9: Fixture

- Click **Situation** before any step

### Step 9.9.1: Navigate and act

1. In the left sidebar, click **Users** → **All users**
2. Click **+ New user** → **Create new user**
3. Search for **"Microsoft Entra ID"** in the search bar
4. **Note**: a **Tip** is not a UI element, nor is **Important** or **Why** or **SkyCraft Choice** or **Remember:**
5. Search for **“Curly Label”**
6. Click **Save** -> **Close**
7. Open **Settings** > **Advanced**

```powershell
Write-Host "**InFence** is never read"
1. Click **InFence**
### Step 9.9.8: Fake
```

**Expected Result**: New user appears in the list.

### Step 9.9.2: Options

#### Option 1: Azure Portal (GUI)

1. Navigate to **Storage accounts**
2. Click **+ File share**

#### Option 2: Azure CLI

1. Run **OnlyInCli** here

**Expected Result**: Share appears.

### Step 9.9.3: No portal part

1. Run the script and read the output.

## Checklist

- [ ] **NotAStep** bold after the last step is ignored
'@

    $script:Core = ConvertFrom-GuideFixture -Markdown $script:CoreFixture
}

Describe 'parse.py - step sections' {
    It 'reads exactly the "### Step X.Y.N:" sections, in order' {
        @($script:Core.steps.id) | Should -Be @('9.9.1', '9.9.2', '9.9.3')
        $script:Core.steps[0].title | Should -Be 'Navigate and act'
        $script:Core.lab | Should -Be '9.9'
    }

    It 'splits an arrow chain into one navigation item with several labels' {
        $nav = $script:Core.steps[0].items[0]
        $nav.kind | Should -Be 'navigation'
        @($nav.labels) | Should -Be @('Users', 'All users')
        $nav.line | Should -Be 7    # line 1 is the title, line 5 the step heading, line 7 the first item
    }

    It 'keeps a leading "+" in a label and strips surrounding quotes' {
        @($script:Core.steps[0].items[1].labels) | Should -Be @('+ New user', 'Create new user')
        @($script:Core.steps[0].items[2].labels) | Should -Be @('Microsoft Entra ID')
        @($script:Core.steps[0].items[3].labels) | Should -Be @('Curly Label')
    }

    It 'reads "Search for **X**" as one search item, with or without where to search' {
        foreach ($i in 2, 3) {
            $script:Core.steps[0].items[$i].kind | Should -Be 'search'
        }
        $script:Core.steps[0].items[2].scope | Should -Be 'global' -Because 'it says "in the search bar"'
        $script:Core.steps[0].items[3].scope | Should -Be 'blade' -Because 'it names no Portal search'
    }

    It 'reads "Search for" only at the start of the item, after "In Azure Portal,", and only before the first bold; what follows is an item of its own' {
        $guide = ConvertFrom-GuideFixture -Markdown (@(
                '### Step 9.9.1: Searches',
                '',
                '1. search for **Backup vaults**.',
                '2. In Azure Portal, search for **Policy**',
                '3. Open **Settings** and search for **Advanced**',
                '4. Search for **Container Apps** in the portal and click **+ Create**.',
                '5. Search for **"Khadgar Archmage"** (individual user)',
                '6. Search for the **Owner** role',
                '7. Search for **Network Watcher** in Azure Portal'
            ) -join "`n")
        @($guide.steps[0].items.kind) | Should -Be @('search', 'search', 'action', 'search', 'action', 'action', 'action', 'search')
        @($guide.steps[0].items[0].labels) | Should -Be @('Backup vaults')
        @($guide.steps[0].items[1].labels) | Should -Be @('Policy')
        @($guide.steps[0].items | Where-Object kind -eq 'search' | ForEach-Object { $_.scope }) | Should -Be @('blade', 'global', 'global', 'global')
        @($guide.steps[0].items[3].labels) | Should -Be @('Container Apps')
        @($guide.steps[0].items[4].labels) | Should -Be @('+ Create')
        @($guide.steps[0].items[7].labels) | Should -Be @('Network Watcher')
    }

    It 'treats the ASCII arrow and " > " as chain separators too' {
        foreach ($i in 4, 5) {
            $script:Core.steps[0].items[$i].kind | Should -Be 'navigation'
        }
        @($script:Core.steps[0].items[4].labels) | Should -Be @('Save', 'Close')
        @($script:Core.steps[0].items[5].labels) | Should -Be @('Settings', 'Advanced')
    }

    It 'drops bold spans that are not UI elements, and bold inside code fences' {
        $labels = @($script:Core.steps[0].items | ForEach-Object { $_.labels })
        @($script:Core.steps[0].items).Count | Should -Be 6 -Because 'the Note item has no UI label left and is dropped'
        foreach ($notUi in 'Note', 'Tip', 'Important', 'Why', 'SkyCraft Choice', 'Remember:', 'InFence', 'Expected Result') {
            $labels | Should -Not -Contain $notUi
        }
    }

    It 'captures the Expected Result text' {
        $script:Core.steps[0].expected | Should -Be 'New user appears in the list.'
    }

    It 'reads only Option 1 of a multi-option step, plus its Expected Result, and names it' {
        $labels = @($script:Core.steps[1].items | ForEach-Object { $_.labels })
        $labels | Should -Be @('Storage accounts', '+ File share')
        $script:Core.steps[1].expected | Should -Be 'Share appears.'
        $script:Core.steps[1].option | Should -Be '1'
        $script:Core.steps[0].PSObject.Properties.Name | Should -Not -Contain 'option'
    }

    It 'marks a step with no UI element as portal: false' {
        $script:Core.steps[2].portal | Should -BeFalse
        $script:Core.steps[0].portal | Should -BeTrue
    }

    It 'ignores bold text before the first step and after the last section' {
        $all = @($script:Core.steps | ForEach-Object { $_.items } | ForEach-Object { $_.labels })
        $all | Should -Not -Contain 'Situation'
        $all | Should -Not -Contain 'NotAStep'
    }
}

Describe 'parse.py - form tables, HTML comments and images' {
    BeforeAll {
        $tableFixture = @'
# Lab 9.9: Tables

### Step 9.9.1: Fill a form

1. Click **+ New group**
2. Fill in:

| Field             | Value                     |
| ----------------- | ------------------------- |
| Group type        | Security                  |
| `Group name`      | `SkyCraft-Admins`         |
<!-- | Hidden field | never read | -->
| Tier              | **Hot**                   |
| Region <!-- was: Location --> | Sweden Central |
| --sku             | Standard_LRS              |

3. Click **Create**

<!--
1. Click **CommentedOut**
-->

![Create group](./images/Step-9.9.1.png)
![Other](images/Step-9.9.1b.png)

### Step 9.9.2: Informational tables are not forms

| Subnet Name | Starting Address | Size |
| ----------- | ---------------- | ---- |
| AppSubnet   | 10.0.1.0         | /24  |

| Property  | Expected Value |
| --------- | -------------- |
| Location  | swedencentral  |

| Parameter | Value | Description |
| --------- | ----- | ----------- |
| --name    | x     | flag        |

| Setting | Value        | Notes                       |
| ------- | ------------ | --------------------------- |
| Region  | `westeurope` | three columns, still a form |

1. Click **Review + create**
'@
        $dir = Join-Path $TestDrive 'tables'
        $script:Table = ConvertFrom-GuideFixture -Markdown $tableFixture -Directory $dir
    }

    It 'turns Field | Value rows into fields, stripping markup from label and value' {
        $fields = @($script:Table.steps[0].items | Where-Object kind -eq 'field')
        @($fields.label) | Should -Be @('Group type', 'Group name', 'Tier', 'Region', '--sku') -Because 'a dash-led cell is a value, not a separator row'
        @($fields.value) | Should -Be @('Security', 'SkyCraft-Admins', 'Hot', 'Sweden Central', 'Standard_LRS')
    }

    It 'keeps actions before and after the table in document order' {
        @($script:Table.steps[0].items.kind) | Should -Be @('action', 'field', 'field', 'field', 'field', 'field', 'action')
        @($script:Table.steps[0].items[6].labels) | Should -Be @('Create')
    }

    It 'never reads text inside an HTML comment' {
        $all = @($script:Table.steps | ForEach-Object { $_.items } | ForEach-Object { if ($_.kind -eq 'field') { $_.label } else { $_.labels } })
        $all | Should -Not -Contain 'Hidden field'
        $all | Should -Not -Contain 'CommentedOut'
        @($all | Where-Object { $_ -like '<!--*' }) | Should -BeNullOrEmpty
    }

    It 'treats only tables whose second header is "Value" as forms' {
        $fields = @($script:Table.steps[1].items | Where-Object kind -eq 'field')
        @($fields.label) | Should -Be @('Region') -Because 'Subnet Name | Starting Address and Property | Expected Value are informational'
        $fields[0].value | Should -Be 'westeurope'
    }

    It 'does not read a Parameter | Value table (CLI flags) as a form' {
        $fields = @($script:Table.steps[1].items | Where-Object kind -eq 'field')
        @($fields.label) | Should -Be @('Region')
        @($fields.label) | Should -Not -Contain '--name'
    }

    It 'reads an empty HTML comment as a complete comment, not an opener' {
        $guide = ConvertFrom-GuideFixture -Markdown "### Step 9.9.1: Empty comments`n`n1. Click **First** <!--> and **Second** <!---> then **Third**`n2. Click **Fourth**`n"
        @($guide.steps[0].items.labels) | Should -Be @('First', 'Second', 'Third', 'Fourth')
    }

    It 'reads a separator row of single dashes, or with a trailing empty cell, as a separator' {
        $guide = ConvertFrom-GuideFixture -Markdown "### Step 9.9.1: Separators`n`n1. Click **Open**`n`n| Field | Value | |`n| :- | -: | |`n| Tier | Hot | |`n"
        @(($guide.steps[0].items | Where-Object kind -eq 'field').label) | Should -Be @('Tier')
    }

    It 'collects the images a step references, with and without "./"' {
        @($script:Table.steps[0].images) | Should -Be @('images/Step-9.9.1.png', 'images/Step-9.9.1b.png')
    }
}

Describe 'parse.py - forms and markers found in the real guides' {
    BeforeAll {
        $fixture = @'
# Lab 9.9: Real-guide shapes

### Step 9.9.1: List-item fields

1. Click **+ Create** → **Container App**
2. On the **Basics** tab:
   - **Resource group**: `dev-skycraft-swc-rg`
   - **Region**: **Sweden Central**
   - **\*Deployment source**: **Container Image**
   - **Note**: this is a caption, not a field
3. **Expected Result**: The app is created.

**Expected Result** (if the quota allows): A second result that must not win.

### Step 9.9.2: Lettered options

#### Option A: Portal

1. Click **Generate new key pair**

**Expected Result**: Option A result.

#### Option B: Store the key in Azure

1. Click **OnlyInOptionB**

**Expected Result**: Option B result.

### Step 9.9.3: Long fences

````markdown
```bash
1. Click **LeakedFromFence**
```
1. Click **LeakedFromFence**
````

1. Click **AfterFence**

### Step 9.9.4: Tags

1. Click **Tags**

| Name        | Value         |
| ----------- | ------------- |
| Environment | `Development` |
| Project     | SkyCraft      |

| Field | Value  |
| ----- | ------ |
| Owner | `ops`  |
'@
        $script:Real = ConvertFrom-GuideFixture -Markdown $fixture
    }

    It 'reads "- **Label**: value" list items as fields' {
        $fields = @($script:Real.steps[0].items | Where-Object kind -eq 'field')
        @($fields.label) | Should -Be @('Resource group', 'Region', 'Deployment source')
        @($fields.value) | Should -Be @('dev-skycraft-swc-rg', 'Sweden Central', 'Container Image')
    }

    It 'strips code spans and a final full stop from list-item field values' {
        $guide = ConvertFrom-GuideFixture -Markdown "### Step 9.9.1: Values`n`n- **Source**: ``staging``.`n- **Stored access policy**: Select ``DevRevokePolicy```n"
        @($guide.steps[0].items.value) | Should -Be @('staging', 'Select DevRevokePolicy')
    }

    It 'does not turn a caption such as **Note** into a field' {
        @($script:Real.steps[0].items | Where-Object { $_.kind -eq 'field' -and $_.label -eq 'Note' }) | Should -BeNullOrEmpty
    }

    It 'reads "- Label: value" with a plain label as a field when the value is a bold or code span (#198)' {
        $guide = ConvertFrom-GuideFixture -Markdown (@(
                '### Step 9.9.1: Plain labels',
                '',
                '1. Click **Locks** → **+ Add**',
                '2. Create lock:',
                '   - Lock name: `lock-no-delete-platform`',
                '   - Lock type: **Delete**',
                '   - Public IP: `prod-skycraft-swc-lb-pip` (use existing)',
                '   - Address space: 10.0.0.0/16',
                '   - Select your VM: `dev-skycraft-swc-auth-vm`.',
                '   - Note: `this` is a caption',
                '   - Logs: **StorageRead** and **StorageWrite**.',
                '3. Click **OK**'
            ) -join "`n")
        $items = @($guide.steps[0].items)
        @($items.kind) | Should -Be @('navigation', 'field', 'field', 'field', 'action', 'action')
        $fields = @($items | Where-Object kind -eq 'field')
        @($fields.label) | Should -Be @('Lock name', 'Lock type', 'Public IP')
        @($fields.value) | Should -Be @('lock-no-delete-platform', 'Delete', 'prod-skycraft-swc-lb-pip') -Because 'a remark after the span is not part of the value'
        @($items[4].labels) | Should -Be @('StorageRead', 'StorageWrite') -Because 'several bold spans after a plain label stay clicks'
        @($items | ForEach-Object { $_.labels }) | Should -Not -Contain 'Delete' -Because 'the value of a field is never clicked'
    }

    It 'keeps chains and actions around list-item fields' {
        @($script:Real.steps[0].items[0].labels) | Should -Be @('+ Create', 'Container App')
        $script:Real.steps[0].items[0].kind | Should -Be 'navigation'
        @($script:Real.steps[0].items[1].labels) | Should -Be @('Basics')
    }

    It 'takes the first Expected Result, including one written as a list item' {
        $script:Real.steps[0].expected | Should -Be 'The app is created.'
    }

    It 'reads only Option A of a lettered-option step, and its own Expected Result' {
        $labels = @($script:Real.steps[1].items | ForEach-Object { $_.labels })
        $labels | Should -Be @('Generate new key pair')
        $script:Real.steps[1].expected | Should -Be 'Option A result.'
        $script:Real.steps[1].option | Should -Be 'A'
    }

    It 'reads Name | Value and Tag | Value tables as tag pairs, and Field | Value as fields' {
        $items = @($script:Real.steps[3].items)
        @($items.kind) | Should -Be @('action', 'tag', 'tag', 'field')
        @(($items | Where-Object kind -eq 'tag').name)  | Should -Be @('Environment', 'Project')
        @(($items | Where-Object kind -eq 'tag').value) | Should -Be @('Development', 'SkyCraft')
        ($items | Where-Object kind -eq 'field').label  | Should -Be 'Owner'
    }

    It 'closes a fence only on a run at least as long as its opener' {
        $labels = @($script:Real.steps[2].items | ForEach-Object { $_.labels })
        $labels | Should -Not -Contain 'LeakedFromFence'
        $labels | Should -Contain 'AfterFence'
    }
}

Describe 'parse.py - Expected Result written as a list or with a qualifier' {
    BeforeAll {
        $fixture = @'
# Lab 9.9: Expected Result shapes

### Step 9.9.1: Result as a list

1. Click **Create**

**Expected Result**:

- Deployment **succeeds**
- Open **Services** -> **Repositories** and see `skycraft-auth`

Then continue:

1. Click **Next**

### Step 9.9.2: Result with a qualifier

1. Click **Save**

**Expected Result** (if the quota allows): The share is saved.
'@
        $script:Results = ConvertFrom-GuideFixture -Markdown $fixture
    }

    It 'joins the list after an empty Expected Result into its text, markup stripped' {
        $script:Results.steps[0].expected | Should -Be 'Deployment succeeds; Open Services -> Repositories and see skycraft-auth'
    }

    It 'does not read the Expected Result list as steps' {
        @($script:Results.steps[0].items | ForEach-Object { $_.labels }) | Should -Be @('Create', 'Next')
    }

    It 'reads an Expected Result with a qualifier before the colon' {
        $script:Results.steps[1].expected | Should -Be 'The share is saved.'
    }
}

# Discovery-time state for the per-guide cases. The file-level BeforeAll does not run at
# discovery, so these are defined here at file scope, as Guide-Step-Numbering.Tests.ps1 does.
$DiscoveryRepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$DiscoveryParser   = Join-Path $DiscoveryRepoRoot 'tools/guide-drift/parse.py'
$DiscoveryPython   = if ($IsWindows) { 'python' } else { 'python3' }

# Drops fenced code the way parse.py does: a fence closes only on a run of its own character at
# least as long as the opener, with nothing after the run but whitespace.
function ConvertTo-UnfencedText {
    param([string]$Text)
    $fence = $null
    $kept = foreach ($line in ($Text -split '\r?\n')) {
        $m = [regex]::Match($line, '^[ \t]*(`{3,}|~{3,})(.*)$')
        if ($null -eq $fence) {
            if ($m.Success) { $fence = $m.Groups[1].Value } else { $line }
        } elseif ($m.Success -and $m.Groups[1].Value[0] -eq $fence[0] -and
                  $m.Groups[1].Value.Length -ge $fence.Length -and -not $m.Groups[2].Value.Trim()) {
            $fence = $null
        }
    }
    $kept -join "`n"
}

# The step regex is the one tests/Guide-Step-Numbering.Tests.ps1 uses, narrowed to '###', so the
# parser is held to the same reading of a guide as the numbering test.
$GuideCases = Get-ChildItem -Path $DiscoveryRepoRoot -Directory -Filter 'module-*' |
    Get-ChildItem -Directory |
    Where-Object { $_.Name -match '^\d+\.\d+-' } |
    ForEach-Object {
        $num   = [regex]::Match($_.Name, '^\d+\.\d+').Value
        $guide = Join-Path $_.FullName "lab-guide-$num.md"
        if (-not (Test-Path -LiteralPath $guide)) { return }
        $text  = Get-Content -Raw -LiteralPath $guide
        $text  = ConvertTo-UnfencedText -Text $text
        # Closed HTML comments only (non-greedy): an unclosed '<!--' leaves later headings counted
        # here while the parser hides them, so the id comparison below catches it.
        $text  = [regex]::Replace($text, '(?s)<!--.*?-->', '')
        $headingIds = @([regex]::Matches($text, '(?m)^###[ \t]+Step[ \t]+(\d+\.\d+\.\d+):') | ForEach-Object { $_.Groups[1].Value })
        $out = [System.IO.Path]::GetTempFileName()
        try {
            $stderr = & $DiscoveryPython $DiscoveryParser $guide --out $out --repo-root $DiscoveryRepoRoot 2>&1
            $exit   = $LASTEXITCODE
            $parsed = if ($exit -eq 0) { Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json }
        } finally { Remove-Item -LiteralPath $out -ErrorAction SilentlyContinue }
        # Every text the runner acts on: action and navigation labels, field labels and values,
        # tag names and values.
        $texts = @($parsed.steps | ForEach-Object { $_.items } | ForEach-Object {
            $item = $_
            switch ($item.kind) {
                'field' { $item.label; $item.value }
                'tag'   { $item.name; $item.value }
                default { $item.labels }
            }
        })
        @{
            lab         = $num
            exitCode    = $exit
            output      = ($stderr -join "`n")
            headingIds  = $headingIds
            parsedIds   = @($parsed.steps.id)
            residue     = @($texts | Where-Object { $_ -match '\*\*|`|<!--' })
            guidePath   = $parsed.guide
        }
    }

Describe 'parse.py - every lab guide' {
    It 'has guides to check' -ForEach @(@{ count = @($GuideCases).Count }) {
        $count | Should -Be 17
    }

    It "'<lab>' parses" -ForEach $GuideCases {
        $exitCode | Should -Be 0 -Because $output
    }

    It "'<lab>' yields the same step ids as its headings, in order" -ForEach $GuideCases {
        $parsedIds | Should -Be $headingIds
    }

    It "'<lab>' reports a guide path relative to the repo root" -ForEach $GuideCases {
        $guidePath | Should -Match "^module-\d[^/]*/\d+\.\d+-[^/]+/lab-guide-$lab\.md$"
    }

    It "'<lab>' yields labels and values without markup or comment residue" -ForEach $GuideCases {
        $residue | Should -BeNullOrEmpty
    }
}

Describe 'parse.py - lab 1.1, the first recorded lab' {
    BeforeAll {
        $guide = Join-Path $script:RepoRoot 'module-1-identities-governance/1.1-entra-users-groups/lab-guide-1.1.md'
        $out   = Join-Path $TestDrive 'lab-1.1.json'
        & $script:Python $script:Parser $guide --out $out --repo-root $script:RepoRoot
        $script:Lab11 = Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json
    }

    It 'reads step 1.1.1 as one search for Microsoft Entra ID' {
        $step = $script:Lab11.steps | Where-Object id -eq '1.1.1'
        @($step.items.kind) | Should -Be @('search')
        @($step.items[0].labels) | Should -Be @('Microsoft Entra ID')
        $step.items[0].scope | Should -Be 'global'
    }

    It 'reads every search of lab 1.1 as the Portal''s global search' {
        $searches = @($script:Lab11.steps | ForEach-Object { $_.items } | Where-Object kind -eq 'search')
        $searches.Count | Should -BeGreaterThan 0
        @($searches | Where-Object scope -ne 'global') | Should -BeNullOrEmpty
    }

    It 'reads step 1.1.6 as the way back to Entra, + New group and four fields' {
        $step = $script:Lab11.steps | Where-Object id -eq '1.1.6'
        @($step.items.kind) | Should -Be @('search', 'navigation', 'action', 'field', 'field', 'field', 'field')
        @($step.items[0].labels) | Should -Be @('Microsoft Entra ID')
        @($step.items[1].labels) | Should -Be @('Groups', 'All groups')
        @($step.items[2].labels) | Should -Be @('+ New group')
        @(($step.items | Where-Object kind -eq 'field').label) | Should -Be @('Group type', 'Group name', 'Group description', 'Membership type')
    }

    It 'reads step 1.1.7 as picking the member in the New Group form, then Create and Refresh' {
        $step = $script:Lab11.steps | Where-Object id -eq '1.1.7'
        @($step.items | ForEach-Object { $_.labels }) | Should -Be @('No members selected', 'Malfurion Stormrage', 'Select', 'Create', 'Refresh')
    }

    It 'ends step <id> with the action that shows its Expected Result (#218)' -ForEach @(
        @{ id = '1.1.2'; label = 'Refresh' }
        @{ id = '1.1.9'; label = 'Refresh' }
        @{ id = '1.1.10'; label = 'Properties' }
    ) {
        $last = @(($script:Lab11.steps | Where-Object id -eq $id).items)[-1]
        $last.kind | Should -Be 'action'
        @($last.labels) | Should -Be @($label)
    }

    It 'keeps the guest invitation value of step 1.1.5 verbatim for the recording to override' {
        $email = ($script:Lab11.steps | Where-Object id -eq '1.1.5').items | Where-Object label -eq 'Email'
        $email.value | Should -Be 'istormrage@illidari.com'
    }

    It 'marks only the three [yourtenant] addresses literal: false, for the recording''s placeholder to resolve (#202)' {
        $marked = @($script:Lab11.steps | ForEach-Object { $_.items } | Where-Object { $_.kind -eq 'field' -and $_.literal -eq $false })
        @($marked.value) | Should -Be @('malfurion.stormrage@[yourtenant].onmicrosoft.com',
            'khadgar.archmage@[yourtenant].onmicrosoft.com', 'chromie.timewalker@[yourtenant].onmicrosoft.com')
    }

    It 'marks every one of the 14 steps as portal' {
        @($script:Lab11.steps | Where-Object portal).Count | Should -Be 14
    }
}

Describe 'parse.py - values that are instructions, placeholders or check box states (#202)' {
    BeforeAll {
        # The field a guide gives `label` in step `stepId`.
        function Get-GuideField {
            param([string]$Guide, [string]$StepId, [string]$Label)
            $out = Join-Path $TestDrive ([guid]::NewGuid().ToString() + '.json')
            & $script:Python $script:Parser (Join-Path $script:RepoRoot $Guide) --out $out --repo-root $script:RepoRoot
            $steps = (Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json).steps
            @(($steps | Where-Object id -eq $StepId).items | Where-Object { $_.kind -eq 'field' -and $_.label -ceq $Label })[0]
        }
    }

    It "marks '<label>' of step <step> literal: false" -ForEach @(
        @{ guide = 'module-1-identities-governance/1.3-governance/lab-guide-1.3.md'; step = '1.3.8'; label = 'Scope'; value = 'Your subscription' }
        @{ guide = 'module-1-identities-governance/1.3-governance/lab-guide-1.3.md'; step = '1.3.16'; label = 'Alert recipients (email)'; value = '[your email address]' }
        @{ guide = 'module-2-networking/2.3-name-resolution/lab-guide-2.3.md'; step = '2.3.2'; label = 'IP address'; value = '[IP of dev-skycraft-swc-lb-pip]' }
    ) {
        $field = Get-GuideField -Guide $guide -StepId $step -Label $label
        $field.value   | Should -Be $value
        $field.literal | Should -BeFalse
        $field.PSObject.Properties.Name | Should -Contain 'literal'
    }

    It "keeps the check box state '<value>' of step <step> a literal, for the runner to apply to the check box" -ForEach @(
        @{ guide = 'module-3-compute/3.3-containers/lab-guide-3.3.md'; step = '3.3.8'; label = 'Insecure connections'; value = 'Uncheck' }
        @{ guide = 'module-5-monitoring-maintenance/5.3-network-monitoring/lab-guide-5.3.md'; step = '5.3.5'; label = 'Enable traffic analytics'; value = 'checked' }
    ) {
        $field = Get-GuideField -Guide $guide -StepId $step -Label $label
        $field.value | Should -Be $value
        $field.PSObject.Properties.Name | Should -Not -Contain 'literal'
    }
}


Describe 'parse.py - lab 1.2, global and in-blade searches' {
    BeforeAll {
        $guide = Join-Path $script:RepoRoot 'module-1-identities-governance/1.2-rbac/lab-guide-1.2.md'
        $out   = Join-Path $TestDrive 'lab-1.2.json'
        & $script:Python $script:Parser $guide --out $out --repo-root $script:RepoRoot
        $script:Lab12 = Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json
    }

    It 'reads "In **Azure Portal**, search for" in step 1.2.1 as the global search for Resource groups' {
        $item = ($script:Lab12.steps | Where-Object id -eq '1.2.1').items[0]
        $item.kind | Should -Be 'search'
        $item.scope | Should -Be 'global'
        @($item.labels) | Should -Be @('Resource groups')
    }

    It 'reads the role and member searches of step 1.2.4 as searches in the open blade' {
        # The step opens the subscription with a global search first (#325); the role and the
        # member are then searched in the wizard's own boxes.
        $searches = @(($script:Lab12.steps | Where-Object id -eq '1.2.4').items | Where-Object kind -eq 'search')
        @($searches | ForEach-Object { $_.labels }) | Should -Be @('Subscriptions', 'Owner', 'Malfurion Stormrage')
        @($searches.scope) | Should -Be @('global', 'blade', 'blade')
    }

    It 'opens the Privileged administrator roles list before searching for Owner in step 1.2.4' {
        $labels = @(($script:Lab12.steps | Where-Object id -eq '1.2.4').items | ForEach-Object { $_.labels })
        $labels.IndexOf('Privileged administrator roles') | Should -BeGreaterOrEqual 0
        $labels.IndexOf('Privileged administrator roles') | Should -BeLessThan $labels.IndexOf('Owner')
        $labels | Should -Contain 'Allow user to assign all roles (highly privileged)'
    }

    It 'reads the four tags of each resource group in steps 1.2.1-1.2.3 as tag items' {
        # #329: a step that creates a resource sets the SkyCraft tags explicitly.
        foreach ($id in '1.2.1', '1.2.2', '1.2.3') {
            $tags = @(($script:Lab12.steps | Where-Object id -eq $id).items | Where-Object kind -eq 'tag')
            @($tags.name) | Should -Be @('Environment', 'Project', 'CostCenter', 'Owner') -Because "step $id"
        }
    }

    It 'opens the Review + assign tab by name after the optional Assignment type fields, with no Next between (<id>)' -ForEach @(
        @{ id = '1.2.4' }, @{ id = '1.2.6' }, @{ id = '1.2.7' }, @{ id = '1.2.8' }, @{ id = '1.2.9' }
    ) {
        # Without an Assignment type tab, a Next there would be one Next too many (#325 review);
        # clicking the tab by name works with the tab and without it.
        $items = @(($script:Lab12.steps | Where-Object id -eq $id).items)
        $duration = [array]::FindIndex([object[]]$items, [Predicate[object]] { param($i) $i.label -eq 'Assignment duration' })
        $duration | Should -BeGreaterOrEqual 0
        @($items[$duration + 1].labels) | Should -Be @('Review + assign', 'Review + assign')
        $items.Count | Should -Be ($duration + 2)
    }

    It 'closes each pane in step 1.2.11 with a click on Close' {
        $closes = @(($script:Lab12.steps | Where-Object id -eq '1.2.11').items | Where-Object { @($_.labels) -contains 'Close' })
        $closes.Count | Should -Be 3
    }
}

Describe 'parse.py - lab 1.3, a lock type is a field, not a click on Delete' {
    BeforeAll {
        $guide = Join-Path $script:RepoRoot 'module-1-identities-governance/1.3-governance/lab-guide-1.3.md'
        $out   = Join-Path $TestDrive 'lab-1.3.json'
        & $script:Python $script:Parser $guide --out $out --repo-root $script:RepoRoot
        $script:Lab13 = Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json
    }

    It 'reads step 1.3.13 as the lock form: name, type and notes as fields' {
        $step = $script:Lab13.steps | Where-Object id -eq '1.3.13'
        @($step.items.kind) | Should -Be @('search', 'action', 'navigation', 'field', 'field', 'field', 'action')
        @(($step.items | Where-Object kind -eq 'field').label) | Should -Be @('Lock name', 'Lock type', 'Notes')
        ($step.items | Where-Object label -eq 'Lock type').value | Should -Be 'Delete'
        @($step.items | ForEach-Object { $_.labels }) | Should -Not -Contain 'Delete'
    }
}

Describe 'parse.py - every guide, a step without numbered items gives no list clicks (#342)' {
    BeforeAll {
        $guides = Get-ChildItem -Path $script:RepoRoot -Directory -Filter 'module-*' |
            Get-ChildItem -Directory | Where-Object { $_.Name -match '^\d+\.\d+-' } |
            ForEach-Object { Get-ChildItem -LiteralPath $_.FullName -Filter 'lab-guide-*.md' }
        $script:Dropped = [System.Collections.Generic.List[string]]::new()
        $script:GuideCount = 0
        foreach ($guide in $guides) {
            $script:GuideCount++
            $out = Join-Path $TestDrive "dropped-$($guide.Name).json"
            & $script:Python $script:Parser $guide.FullName --out $out --repo-root $script:RepoRoot
            $parsed = Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json
            # Per step: a bold list item outside fenced code, and a numbered item outside it.
            $bold = @{}; $numbered = @{}; $step = $null; $fence = $false
            foreach ($line in (Get-Content -LiteralPath $guide.FullName -Encoding utf8)) {
                if ($line -match '^[ \t]*(`{3,}|~{3,})') { $fence = -not $fence; continue }
                if ($fence) { continue }
                if ($line -match '^###\s+Step\s+(\d+\.\d+\.\d+):') { $step = $Matches[1]; continue }
                if ($line -match '^#{1,3}\s') { $step = $null; continue }
                if (-not $step) { continue }
                if ($line -match '^\s*\d+\.\s') { $numbered[$step] = $true }
                if ($line -match '^\s*(?:[-*]|\d+\.)\s.*\*\*') { $bold[$step] = $true }
            }
            foreach ($s in $parsed.steps) {
                if (-not $s.portal -and $bold[$s.id] -and -not $numbered[$s.id]) { $script:Dropped.Add($s.id) }
            }
        }
    }

    It 'drops list clicks only in step 2.2.16 of every guide' {
        $script:GuideCount | Should -Be 17
        @($script:Dropped | Sort-Object) | Should -Be @('2.2.16')
    }
}

Describe 'parse.py - labs 2.2, 2.3 and 4.1, lists to verify are checks, not fields (#224)' {
    BeforeAll {
        $script:CheckLabs = @{}
        foreach ($guide in 'module-2-networking/2.2-secure-access/lab-guide-2.2.md',
                           'module-2-networking/2.3-name-resolution/lab-guide-2.3.md',
                           'module-4-storage/4.1-storage-accounts/lab-guide-4.1.md') {
            $lab = [regex]::Match($guide, 'lab-guide-(\d+\.\d+)\.md$').Groups[1].Value
            $out = Join-Path $TestDrive "checks-$lab.json"
            & $script:Python $script:Parser (Join-Path $script:RepoRoot $guide) --out $out --repo-root $script:RepoRoot
            $script:CheckLabs[$lab] = Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json
        }
    }

    It 'reads step <id> as <labels> and the list to verify as a check item after them (#292)' -ForEach @(
        @{ lab = '2.2'; id = '2.2.11'; labels = @('Bastions', 'platform-skycraft-swc-bas')
           expected = 'Bastion is operational and ready to provide secure connectivity to VMs in all peered VNets.'
           checks = @('Provisioning state: Succeeded; Virtual network/subnet: platform-skycraft-swc-vnet/AzureBastionSubnet; Public IPv4 address: platform-skycraft-swc-bas-pip; Tier: Basic') }
        # 'Under **Security + networking**, select **Encryption**' names the menu group as a place (#346, #358).
        @{ lab = '4.1'; id = '4.1.8'; labels = @('Storage accounts', 'Resources', 'prodskycraftswcsa', 'Encryption')
           expected = $null
           checks = @('Encryption type: Microsoft-managed keys; This is always enabled and cannot be disabled') }
        @{ lab = '4.1'; id = '4.1.10'; labels = @('Configuration')
           expected = $null
           checks = @('Minimum TLS version: Version 1.2; Secure transfer required: Enabled') }
        @{ lab = '4.1'; id = '4.1.11'; labels = @('Configuration')
           expected = 'The **Configuration** page of `prodskycraftswcsa` shows **Account kind** **StorageV2 (general purpose v2)**, **Performance** **Standard**, the values of Steps 4.1.10 and 4.1.11, and **Blob access tier (default)** **Hot**.'
           checks = @('Allow Blob anonymous access: Disabled; Allow storage account key access: Enabled') }
    ) {
        $step = $script:CheckLabs[$lab].steps | Where-Object id -eq $id
        @($step.items | Where-Object kind -eq 'field') | Should -BeNullOrEmpty
        @($step.items | Where-Object kind -ne 'check' | ForEach-Object { $_.labels }) | Should -Be $labels
        @($step.items | Where-Object kind -eq 'check' | ForEach-Object { $_.text }) | Should -Be $checks
        $step.expected | Should -Be $expected
    }

    It 'checks the Verify list of step <id> on the blade it opens, before the step moves on (#292)' -ForEach @(
        # The zone's Overview is checked before Recordsets; the record table after 'Verify records exist:' is informational.
        @{ id = '2.3.19'; labels = @('Private DNS zones', 'skycraft.internal', 'Overview', 'Recordsets')
           order = @('navigation', 'action', 'check', 'action')
           checks = @('Recordsets: 3 (the SOA record at @, which the Portal counts, and the two records you created: dev-db, prod-db); ' +
                      'Virtual Network Links: 3 (hub, dev, prod); Virtual Network Links With Registration: 2 (dev, prod)')
           expected = 'Private DNS configured for internal name resolution.' }
        # The dev load balancer is checked before the step opens prod, and prod on its own Overview (#691).
        @{ id = '2.3.20'; labels = @('Load balancers', 'dev-skycraft-swc-lb', 'Overview', 'Load balancer', 'prod-skycraft-swc-lb', 'Overview')
           order = @('navigation', 'action', 'check', 'search', 'action', 'action', 'check')
           checks = @(foreach ($tier in 'dev', 'prod') {
                   "Frontend IP: 1 ($tier-skycraft-swc-lb-frontend with public IP); Backend pools: 3 (world, auth, outbound); " +
                   'Load balancing rules: 2 (port 8085, port 3724); Health probes: 2 (world, auth); ' +
                   "Outbound rules: 1 ($tier-skycraft-swc-lb-outbound for the outbound pool; listed under Settings (expand it if it is collapsed) " +
                   [char]0x2192 + ' Outbound rules)' })
           expected = 'Both load balancers fully configured and ready to distribute traffic (VMs will be added in Module 3).' }
    ) {
        $step = $script:CheckLabs['2.3'].steps | Where-Object id -eq $id
        @($step.items | Where-Object kind -eq 'field') | Should -BeNullOrEmpty
        @($step.items | ForEach-Object { $_.kind }) | Should -Be $order
        @($step.items | Where-Object kind -ne 'check' | ForEach-Object { $_.labels }) | Should -Be $labels
        @($step.items | Where-Object kind -eq 'check' | ForEach-Object { $_.text }) | Should -Be $checks
        $step.expected | Should -Be $expected
    }

    It 'reads the list after the Expected Result of step 4.1.2 into its text, not as a Name field' {
        $step = $script:CheckLabs['4.1'].steps | Where-Object id -eq '4.1.2'
        # The checks of the Encryption table are an item of their own (#246, #292, pinned below).
        $step.expected | Should -BeExactly ('The deployment succeeds in about a minute. Navigate to the resource to verify: ' +
            'Name: platformskycraftswcsa; Location: Sweden Central; Replication: Geo-redundant storage (GRS); Access tier: Hot')
        @($step.items | Where-Object { $_.kind -eq 'field' -and $_.label -ceq 'Name' }) | Should -BeNullOrEmpty
        @($step.items)[-1].labels | Should -Be @('Create')
    }
}

Describe 'parse.py - labs 2.2, 3.2, 4.1 and 5.2, Verify and Confirm introduce checks (#246)' {
    BeforeAll {
        $script:IntroLabs = @{}
        foreach ($guide in 'module-2-networking/2.2-secure-access/lab-guide-2.2.md',
                           'module-3-compute/3.2-virtual-machines/lab-guide-3.2.md',
                           'module-4-storage/4.1-storage-accounts/lab-guide-4.1.md',
                           'module-5-monitoring-maintenance/5.2-business-continuity/lab-guide-5.2.md') {
            $lab = [regex]::Match($guide, 'lab-guide-(\d+\.\d+)\.md$').Groups[1].Value
            $out = Join-Path $TestDrive "intro-$lab.json"
            & $script:Python $script:Parser (Join-Path $script:RepoRoot $guide) --out $out --repo-root $script:RepoRoot
            $script:IntroLabs[$lab] = Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json
        }
    }

    It 'checks the Encryption table of step 4.1.2 instead of filling it, and still clicks the Encryption tab' {
        $step = $script:IntroLabs['4.1'].steps | Where-Object id -eq '4.1.2'
        # 'Click the **Encryption** tab', then 'Verify these values, ...:' and the table: the tab is
        # clicked, and nothing between it and the Tags tab is a field to fill (#358 split the line).
        $encryption = @($step.items | Where-Object { $_.kind -eq 'action' -and @($_.labels) -ceq 'Encryption' })
        $tags       = @($step.items | Where-Object { $_.kind -eq 'action' -and @($_.labels) -ceq 'Tags' })
        $encryption.Count | Should -Be 1
        $tags.Count | Should -Be 1
        @($step.items | Where-Object { $_.kind -eq 'field' -and $_.line -gt $encryption[0].line -and $_.line -lt $tags[0].line }) |
            Should -BeNullOrEmpty
        # The Encryption table is checked on the wizard's Encryption tab, between its click and the Tags tab (#292).
        $check = @($step.items | Where-Object kind -eq 'check')
        $check.Count | Should -Be 1
        $check[0].text | Should -Be ('Encryption type: Microsoft-managed keys (MMK); Enable support for customer-managed keys: Blobs and files only; ' +
            'Enable infrastructure encryption: unchecked')
        $check[0].line | Should -BeGreaterThan $encryption[0].line
        $check[0].line | Should -BeLessThan $tags[0].line
        $step.expected | Should -Be ('The deployment succeeds in about a minute. Navigate to the resource to verify: ' +
            'Name: platformskycraftswcsa; Location: Sweden Central; Replication: Geo-redundant storage (GRS); Access tier: Hot')
    }

    It 'reads step <id> as <labels> and what it introduces with Verify or Confirm as check items (#292)' -ForEach @(
        # #651: '**Settings** (expand it if it is collapsed)' is a menu group, no step.
        # 'Confirm **Service endpoints** shows:' names the setting to read, not a control to click,
        # on DatabaseSubnet and on WorldSubnet of both VNets (#283): WorldSubnet's 'Microsoft.Storage' is a check, not a click.
        @{ lab = '2.2'; id = '2.2.21'
           labels = @('dev-skycraft-swc-vnet', 'Subnets', 'DatabaseSubnet', 'Subnets', 'WorldSubnet',
                      'prod-skycraft-swc-vnet', 'Subnets', 'DatabaseSubnet', 'Subnets', 'WorldSubnet')
           expected = 'Database subnets can access Azure SQL and Storage over Microsoft backbone (private routing), and both `WorldSubnet`s carry `Microsoft.Storage` for Lab 4.4.'
           # One check per blade: each list follows the navigation to its subnet.
           checks = @('Microsoft.Sql; Microsoft.Storage', 'Microsoft.Storage', 'Microsoft.Sql; Microsoft.Storage', 'Microsoft.Storage')
           order = @('navigation', 'check', 'navigation', 'check', 'navigation', 'check', 'navigation', 'check') }
        # #344: the step then adds both VMs to the egress pool; ticking a row of the panel's table is no label.
        # #353: then both NICs into their ASGs, and the effective rules on the VM and the DB NSG.
        @{ lab = '3.2'; id = '3.2.13'
           labels = @('Virtual machines', 'Load balancers', 'dev-skycraft-swc-lb', 'Backend pools',
                      'Backend pools', 'dev-skycraft-swc-lb-be-outbound', '+ Add',
                      'dev-skycraft-swc-auth-vm', 'dev-skycraft-swc-world-vm', 'Add', 'Save',
                      'Virtual machines', 'dev-skycraft-swc-auth-vm', 'Networking', 'Application security groups',
                      'Add application security groups', 'dev-skycraft-swc-asg-auth', 'Add',
                      'Virtual machines', 'dev-skycraft-swc-world-vm', 'Networking', 'Application security groups',
                      'Add application security groups', 'dev-skycraft-swc-asg-world', 'Add',
                      'Virtual machines', 'dev-skycraft-swc-auth-vm', 'Networking', 'Network settings', 'Effective security rules',
                      'Network security groups', 'dev-skycraft-swc-db-nsg', 'Inbound security rules',
                      'Effective security rules')
           expected = 'Both VMs running in different availability zones, connected to respective load balancer backend pools, `dev-skycraft-swc-lb-be-outbound` lists 2 VMs (auth and world), and each VM''s network interface is in its application security group.'
           checks = @('dev-skycraft-swc-lb-be-auth: 1 VM; dev-skycraft-swc-lb-be-world: 1 VM') }
        # Step 5.2.9 left this list in #366: it creates an alert processing rule and has an Expected Result of its own.
    ) {
        $step = $script:IntroLabs[$lab].steps | Where-Object id -eq $id
        @($step.items | Where-Object kind -eq 'field') | Should -BeNullOrEmpty
        @($step.items | Where-Object kind -ne 'check' | ForEach-Object { $_.labels }) | Should -Be $labels
        @($step.items | Where-Object kind -eq 'check' | ForEach-Object { $_.text }) | Should -Be $checks
        if ($order) { @($step.items | ForEach-Object { $_.kind }) | Should -Be $order }
        $step.expected | Should -Be $expected
    }
}

Describe 'parse.py - labs 3.2, 4.2 and 5.2, resource names in navigation chains (#199)' {
    BeforeAll {
        $script:ChainLabs = @{}
        foreach ($guide in 'module-3-compute/3.2-virtual-machines/lab-guide-3.2.md',
                           'module-4-storage/4.2-blob-storage/lab-guide-4.2.md',
                           'module-5-monitoring-maintenance/5.2-business-continuity/lab-guide-5.2.md') {
            $lab = [regex]::Match($guide, 'lab-guide-(\d+\.\d+)\.md$').Groups[1].Value
            $out = Join-Path $TestDrive "chains-$lab.json"
            & $script:Python $script:Parser (Join-Path $script:RepoRoot $guide) --out $out --repo-root $script:RepoRoot
            $script:ChainLabs[$lab] = Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json
        }
    }

    It 'reads the chain of step <id> as <labels>, resource names at <resources>' -ForEach @(
        # Step 3.2.13 has six chains: the load balancer's pools, the egress pool (#344), each VM's
        # ASGs, the auth VM's effective rules and the DB NSG's rules (#353).
        @{ lab = '3.2'; id = '3.2.13'; labels = @('Load balancers', 'dev-skycraft-swc-lb', 'Backend pools'); resources = @(1); count = 6; index = 0 }
        @{ lab = '3.2'; id = '3.2.13'; labels = @('Backend pools', 'dev-skycraft-swc-lb-be-outbound'); resources = @(1); count = 6; index = 1 }
        @{ lab = '3.2'; id = '3.2.13'; labels = @('Network security groups', 'dev-skycraft-swc-db-nsg', 'Inbound security rules'); resources = @(1); count = 6; index = 5 }
        @{ lab = '3.2'; id = '3.2.14'; labels = @('Virtual machines', 'dev-skycraft-swc-world-vm'); resources = @(1) }
        # 4.2.11 uploads from the containers list's toolbar since #359; it no longer opens game-assets.
        @{ lab = '4.2'; id = '4.2.11'; labels = @('prodskycraftswcsa', 'Containers'); resources = @(0) }
        # 'waiting for 02:00: under **Protected items** ..., click **Backup items** -> ...': the group is a
        # place, and the chain keeps its resource (picker_field, #250). The key vault's IAM chain (#368) is first.
        # The item's name is not a link, so the chain goes on with View details (#366).
        @{ lab = '5.2'; id = '5.2.3'; labels = @('dev-skycraft-swc-kv', 'Access control (IAM)', '+ Add', 'Add role assignment'); resources = @(0); count = 2; index = 0 }
        @{ lab = '5.2'; id = '5.2.3'; labels = @('Backup items', 'Azure Virtual Machine', 'dev-skycraft-swc-auth-vm', 'View details', 'Backup now', 'OK'); resources = @(2); count = 2; index = 1 }
    ) {
        $chains = @(($script:ChainLabs[$lab].steps | Where-Object id -eq $id).items |
            Where-Object { $_.PSObject.Properties.Name -contains 'resources' })
        $chains.Count | Should -Be $(if ($count) { $count } else { 1 })
        $chain = $chains[$(if ($index) { $index } else { 0 })]
        $chain.kind | Should -Be 'navigation'
        @($chain.labels) | Should -Be $labels
        @($chain.resources) | Should -Be $resources
    }

    It 'adds "resources" only to an item that names a resource, so lab 1.1 reads as before' {
        $guide = Join-Path $script:RepoRoot 'module-1-identities-governance/1.1-entra-users-groups/lab-guide-1.1.md'
        $out   = Join-Path $TestDrive 'chains-1.1.json'
        & $script:Python $script:Parser $guide --out $out --repo-root $script:RepoRoot
        $items = @((Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json).steps | ForEach-Object { $_.items })
        @($items | Where-Object { $_.PSObject.Properties.Name -contains 'resources' }) | Should -BeNullOrEmpty
    }
}

Describe 'parse.py - labs 4.2, 4.3, 5.1, 5.2 and 5.3, pickers, worded resource steps and chains that end at a full stop (#250)' {
    BeforeAll {
        $script:PickerLabs = @{}
        foreach ($guide in 'module-4-storage/4.2-blob-storage/lab-guide-4.2.md',
                           'module-4-storage/4.3-azure-files/lab-guide-4.3.md',
                           'module-5-monitoring-maintenance/5.1-azure-monitor/lab-guide-5.1.md',
                           'module-5-monitoring-maintenance/5.2-business-continuity/lab-guide-5.2.md',
                           'module-5-monitoring-maintenance/5.3-network-monitoring/lab-guide-5.3.md') {
            $lab = [regex]::Match($guide, 'lab-guide-(\d+\.\d+)\.md$').Groups[1].Value
            $out = Join-Path $TestDrive "pickers-$lab.json"
            & $script:Python $script:Parser (Join-Path $script:RepoRoot $guide) --out $out --repo-root $script:RepoRoot
            $script:PickerLabs[$lab] = Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json
        }
    }

    It 'reads <count> chain(s) of step <id> as <labels>, resource names at <resources>, picking field "<field>"' -ForEach @(
        # '**+ Add virtual networks** -> `prod-skycraft-swc-vnet` (in Sweden Central) -> **Confirm selection**.' (#367):
        # the picker, the VNet, then the confirm button the Portal pass of 2026-11-01 read; the region in brackets is no label.
        @{ lab = '5.3'; id = '5.3.5'; count = 1; field = ''; labels = @('+ Add virtual networks', 'prod-skycraft-swc-vnet', 'Confirm selection'); resources = @(1) }
        # 'Browse to `common/config.txt`': a path opens each segment; 4.3.8 opens its share from the account.
        @{ lab = '4.3'; id = '4.3.6'; count = 1; field = ''; labels = @('common', 'config.txt', 'Restore'); resources = @(0, 1) }
        @{ lab = '4.3'; id = '4.3.8'; count = 1; field = ''; labels = @('prodskycraftswcsa', 'Classic file shares', 'skycraft-config', 'Overview', 'Connect'); resources = @(0, 2) }
        # '`public-demo` -> **Change access level**. The **Anonymous access level** dropdown lists ...':
        # the sentence after the chain describes the dialog.
        @{ lab = '4.2'; id = '4.2.12'; count = 1; field = ''; labels = @('public-demo', 'Change access level'); resources = @(0) }
    ) {
        $chains = @(($script:PickerLabs[$lab].steps | Where-Object id -eq $id).items |
            Where-Object { $_.kind -eq 'navigation' -and (@($_.labels) -join "`n") -ceq ($labels -join "`n") })
        $chains.Count | Should -Be $count
        foreach ($chain in $chains) {
            [string]$chain.field | Should -BeExactly $field
            @($chain.resources) | Should -Be $resources
        }
    }

    # Diagnostic settings: the check box, then the workspace as a field the runner picks from its
    # dropdown; the destination table is a click on its radio button, not a field (#294).
    It 'reads step <id>''s destination as a check box, the workspace field and <radio> click(s)' -ForEach @(
        @{ lab = '5.1'; id = '5.1.7'; count = 1; radio = 0 }
        @{ lab = '5.2'; id = '5.2.8'; count = 2; radio = 1 }
    ) {
        $items = @(($script:PickerLabs[$lab].steps | Where-Object id -eq $id).items)
        @($items | Where-Object { $_.kind -eq 'action' -and (@($_.labels) -join "`n") -ceq 'Send to Log Analytics workspace' }).Count | Should -Be $count
        $workspace = @($items | Where-Object { $_.kind -eq 'field' -and $_.label -ceq 'Log Analytics workspace' })
        $workspace.Count | Should -Be $count
        foreach ($field in $workspace) { $field.value | Should -BeExactly 'platform-skycraft-swc-law' }
        @($items | Where-Object { $_.kind -eq 'action' -and (@($_.labels) -join "`n") -ceq 'Resource specific' }).Count | Should -Be $radio
        @($items | Where-Object { $_.kind -eq 'field' -and $_.label -eq 'Destination table' }) | Should -BeNullOrEmpty
        @($items | Where-Object { $_.PSObject.Properties.Name -contains 'field' }) | Should -BeNullOrEmpty
    }

    It 'never clicks what the sentence after a chain describes in step <id>' -ForEach @(
        @{ lab = '4.2'; id = '4.2.12'; described = @('Anonymous access level', 'Private (no anonymous access)', 'Blob (anonymous read access for blobs only)', 'Container (anonymous read access for containers and blobs)') }
        @{ lab = '5.2'; id = '5.2.3'; described = @('Take Snapshot', 'In progress', 'Failed') }
    ) {
        $labels = @(($script:PickerLabs[$lab].steps | Where-Object id -eq $id).items | ForEach-Object { $_.labels })
        foreach ($label in $described) { $labels | Should -Not -Contain $label }
    }

    It 'leaves the upload pane''s local file in step 4.3.6 unread' {
        $step = $script:PickerLabs['4.3'].steps | Where-Object id -eq '4.3.6'
        $upload = @($step.items | Where-Object { @($_.labels) -contains 'Overwrite if files already exist' })
        $upload.Count | Should -Be 1
        @($upload[0].labels) | Should -Be @('Upload', 'Overwrite if files already exist', 'Upload')
        $upload[0].PSObject.Properties.Name | Should -Not -Contain 'resources'
    }
}

Describe 'parse.py - labs 3.3-5.3, captions, lines outside the options and guide lines that navigate (#203)' {
    BeforeAll {
        $script:GapLabs = @{}
        foreach ($guide in 'module-3-compute/3.3-containers/lab-guide-3.3.md',
                           'module-3-compute/3.4-app-service/lab-guide-3.4.md',
                           'module-4-storage/4.2-blob-storage/lab-guide-4.2.md',
                           'module-4-storage/4.3-azure-files/lab-guide-4.3.md',
                           'module-5-monitoring-maintenance/5.1-azure-monitor/lab-guide-5.1.md',
                           'module-5-monitoring-maintenance/5.2-business-continuity/lab-guide-5.2.md',
                           'module-5-monitoring-maintenance/5.3-network-monitoring/lab-guide-5.3.md') {
            $lab = [regex]::Match($guide, 'lab-guide-(\d+\.\d+)\.md$').Groups[1].Value
            $out = Join-Path $TestDrive "gaps-$lab.json"
            & $script:Python $script:Parser (Join-Path $script:RepoRoot $guide) --out $out --repo-root $script:RepoRoot
            $script:GapLabs[$lab] = Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json
        }
        # The items of one step, and the labels of its navigation and action items in order.
        function Get-GapStep { param([string]$Lab, [string]$Id) $script:GapLabs[$Lab].steps | Where-Object id -eq $Id }
    }

    It 'reads the caption **Result** of step 4.2.12 as a description: on and Private are not clicked' {
        $labels = @((Get-GapStep '4.2' '4.2.12').items | ForEach-Object { $_.labels })
        $labels | Should -Not -Contain 'on'
        $labels | Should -Not -Contain 'Private'
    }

    It 'never clicks Save or a switch value in step 4.2.12, and checks the account switch instead' {
        $step = Get-GapStep '4.2' '4.2.12'
        $labels = @($step.items | ForEach-Object { $_.labels; $_.label })
        foreach ($label in 'Save', 'Disabled', 'Allow Blob anonymous access', 'Deny', 'RequestDisallowedByPolicy') {
            $labels | Should -Not -Contain $label
        }
        $step.expected | Should -BeNullOrEmpty
        $check = @($step.items | Where-Object kind -eq 'check')
        $check.Count | Should -Be 1
        $check[0].text | Should -BeExactly 'Allow Blob anonymous access: Disabled'
    }

    It 'opens public-demo in step 4.2.12 before the upload, and opens the blob before copying its URL' {
        $items = @((Get-GapStep '4.2' '4.2.12').items)
        $open = @($items | Where-Object { (@($_.labels) -join "`n") -ceq "Containers`npublic-demo" })
        $open.Count | Should -Be 1
        @($open[0].resources) | Should -Be @(1)
        $copy = @($items | Where-Object { (@($_.labels) -join "`n") -ceq "file.txt`nOverview`nURL" })
        $copy.Count | Should -Be 1
        @($copy[0].resources) | Should -Be @(0)
        $index = [array]::IndexOf($items, $open[0])
        @($items[$index + 1].labels) | Should -Be @('Upload', 'Upload')
        $items[$index + 2] | Should -Be $copy[0]
        @($items | Where-Object { (@($_.labels) -join "`n") -ceq 'URL' }) | Should -BeNullOrEmpty
    }

    # Opening a share lands on its Browse view (step-4.3.4.png), whose toolbar has Add directory
    # and no Connect; Connect is on the share's page (Microsoft Learn), so 4.3.7 and 4.3.8 open
    # Overview first.
    It 'opens the skycraft-config share from the storage account first in step <id>, then <rest>' -ForEach @(
        @{ id = '4.3.4'; rest = @('Browse'); resources = @(0, 2) }
        @{ id = '4.3.5'; rest = @(); resources = @(0, 2) }
        @{ id = '4.3.6'; rest = @('Browse', 'common', 'config.txt'); resources = @(0, 2, 4, 5) }
        @{ id = '4.3.7'; rest = @('Overview'); resources = @(0, 2) }
        @{ id = '4.3.8'; rest = @('Overview', 'Connect'); resources = @(0, 2) }
    ) {
        $first = @((Get-GapStep '4.3' $id).items)[0]
        $first.kind | Should -Be 'navigation'
        @($first.labels) | Should -Be (@('prodskycraftswcsa', 'Classic file shares', 'skycraft-config') + $rest)
        @($first.resources) | Should -Be $resources
    }

    It 'names the new directory of step 4.3.4 in the dialog''s own field before OK' {
        $items = @((Get-GapStep '4.3' '4.3.4').items)
        $add = @($items | Where-Object { (@($_.labels) -join "`n") -ceq '+ Add directory' })
        $add.Count | Should -Be 1
        $index = [array]::IndexOf($items, $add[0])
        $items[$index + 1].kind | Should -Be 'field'
        $items[$index + 1].label | Should -BeExactly 'Name'
        $items[$index + 1].value | Should -BeExactly 'common'
        @($items[$index + 2].labels) | Should -Be @('OK')
    }

    It 'restores config.txt in step 4.3.6 from its File properties pane and confirms the overwrite' {
        $items = @((Get-GapStep '4.3' '4.3.6').items)
        $restore = @($items | Where-Object { (@($_.labels) -join "`n") -ceq "common`nconfig.txt`nRestore" })
        $restore.Count | Should -Be 1
        @($items[[array]::IndexOf($items, $restore[0]) + 1].labels) | Should -Be @('Overwrite original file', 'OK')
    }

    It 'opens the common directory in step 4.3.4 before the upload' {
        $items = @((Get-GapStep '4.3' '4.3.4').items)
        $open = @($items | Where-Object { (@($_.labels) -join "`n") -ceq "Browse`ncommon" })
        $open.Count | Should -Be 1
        @($open[0].resources) | Should -Be @(1)
        @($items[[array]::IndexOf($items, $open[0]) + 1].labels) | Should -Be @('Upload')
    }

    It 'opens the snapshot of step 4.3.5 in step 4.3.6 before browsing to the file to restore' {
        $items = @((Get-GapStep '4.3' '4.3.6').items)
        $open = @($items | Where-Object { (@($_.labels) -join "`n") -ceq "Snapshots`nPre-update backup" })
        $open.Count | Should -Be 1
        @($open[0].resources) | Should -Be @(1)
        @($items[[array]::IndexOf($items, $open[0]) + 1].labels)[0] | Should -Be 'common'
    }

    It 'reads the scope of step 5.1.5 as the tab, the scope level and the scope pane, not as one field' {
        $items = @((Get-GapStep '5.1' '5.1.5').items)
        @($items | Where-Object { $_.kind -eq 'field' -and $_.label -eq 'Scope' }) | Should -BeNullOrEmpty
        $tab = @($items | Where-Object { $_.kind -eq 'action' -and (@($_.labels) -join "`n") -ceq 'Scope' })
        $tab.Count | Should -Be 1
        $index = [array]::IndexOf($items, $tab[0])
        $items[$index + 1].label | Should -BeExactly 'Scope level'
        $items[$index + 1].value | Should -BeExactly 'Subscription'
        @($items[$index + 2].labels) | Should -Be @('+ Select scope', 'dev-skycraft-swc-auth-vm', 'Apply')
    }

    It 'opens the vault platform-skycraft-swc-bv by name in step 5.2.5 before its policies and before + Backup' {
        $items = @((Get-GapStep '5.2' '5.2.5').items)
        foreach ($labels in @(@('platform-skycraft-swc-bv', 'Manage', 'Backup policies'), @('platform-skycraft-swc-bv', '+ Backup'))) {
            $chain = @($items | Where-Object { $_.kind -eq 'navigation' -and (@($_.labels) -join "`n") -ceq ($labels -join "`n") })
            $chain.Count | Should -Be 1 -Because ($labels -join ' > ')
            @($chain[0].resources) | Should -Be @(0)
        }
        @($items | ForEach-Object { $_.labels }) | Should -Not -Contain 'Backup Vault'
    }

    It 'assigns each role of step 5.2.5 on the storage account, one role per chain, through + Select members' {
        $items = @((Get-GapStep '5.2' '5.2.5').items)
        $open = @($items | Where-Object { (@($_.labels) -join "`n") -ceq "prodskycraftswcsa`nAccess Control (IAM)`n+ Add`nAdd role assignment" })
        $open.Count | Should -Be 1
        @($open[0].resources) | Should -Be @(0)
        $tail = @('Next', 'Managed identity', '+ Select members', 'platform-skycraft-swc-bv', 'Select', 'Review + assign', 'Review + assign')
        foreach ($case in @(@{ role = 'Storage Account Backup Contributor'; head = @() },
                            @{ role = 'Storage Blob Data Owner'; head = @('+ Add', 'Add role assignment') })) {
            $labels = @($case.head) + @($case.role) + $tail
            $chain = @($items | Where-Object { $_.kind -eq 'navigation' -and (@($_.labels) -join "`n") -ceq ($labels -join "`n") })
            $chain.Count | Should -Be 1 -Because $case.role
            @($chain[0].resources) | Should -Be @($labels.IndexOf('platform-skycraft-swc-bv'))
        }
        @($items | ForEach-Object { $_.labels }) | Should -Not -Contain 'Assign access to: Managed identity'
    }

    It 'keeps the final Create of step 5.3.6 out of the Create alert field' {
        $items = @((Get-GapStep '5.3' '5.3.6').items)
        $alert = @($items | Where-Object { $_.kind -eq 'field' -and $_.label -ceq 'Create alert' })
        $alert.Count | Should -Be 1
        $alert[0].value | Should -BeExactly 'leave unchecked'
        $alert[0].PSObject.Properties.Name | Should -Not -Contain 'literal'
        @($items[[array]::IndexOf($items, $alert[0]) + 1].labels) | Should -Be @('Review + create', 'Create')
        # The tab of the same name is opened first, so the check box is on screen when the field is
        # looked up, and find_field prefers the check box (a control) to a tab labelled the same.
        $tab = $items[[array]::IndexOf($items, $alert[0]) - 1]
        $tab.kind | Should -Be 'action'
        @($tab.labels) | Should -Be @('Create alert')
    }

    It 'fills the workspace, test group and test configuration of step 5.3.6 as fields, check boxes by their state' {
        $items = @((Get-GapStep '5.3' '5.3.6').items)
        $fields = @{}
        foreach ($field in @($items | Where-Object kind -eq 'field')) { $fields[$field.label] = $field }
        $expected = [ordered]@{
            'Workspace'                = 'platform-skycraft-swc-law'
            'Test group name'          = 'hub-spoke-ssh'
            'Test configuration name'  = 'tcp-22-every-5m'
            'Protocol'                 = 'TCP'
            'Destination port'         = '22'
            'Test Frequency'           = 'Every 5 minutes'
            'Checks failed (%)'        = '10'
            'Round trip time (ms)'     = '100'
            'Disable traceroute'       = 'leave unchecked'
            'Listen on port'           = 'leave unchecked'
        }
        foreach ($label in $expected.Keys) {
            $fields.ContainsKey($label) | Should -BeTrue -Because $label
            $fields[$label].value | Should -BeExactly $expected[$label]
            $fields[$label].PSObject.Properties.Name | Should -Not -Contain 'literal'
        }
        # Disable traceroute sits under Protocol, before Destination port.
        $protocol = [array]::IndexOf($items, $fields['Protocol'])
        [array]::IndexOf($items, $fields['Disable traceroute']) | Should -Be ($protocol + 1)
        [array]::IndexOf($items, $fields['Destination port']) | Should -Be ($protocol + 2)
        # The workspace is its own Workspace tab, after the test group (the maintainer's live pass, #183).
        $testGroups = @($items | Where-Object { (@($_.labels) -join "`n") -ceq "Test groups`n+ Add test group" })
        $testGroups.Count | Should -Be 1
        $tab = @($items | Where-Object { $_.kind -eq 'action' -and (@($_.labels) -join "`n") -ceq 'Workspace' })
        $tab.Count | Should -Be 1
        [array]::IndexOf($items, $tab[0]) | Should -BeGreaterThan ([array]::IndexOf($items, $fields['Test group name']))
        # Since #367 the tab holds a radio: Custom Workspace is clicked, then the workspace is picked.
        $custom = $items[[array]::IndexOf($items, $tab[0]) + 1]
        $custom.kind | Should -Be 'action'
        @($custom.labels) | Should -Be @('Custom Workspace')
        [array]::IndexOf($items, $fields['Workspace']) | Should -Be ([array]::IndexOf($items, $tab[0]) + 2)
        $labels = @($items | ForEach-Object { $_.labels })
        foreach ($label in 'Disable traceroute', 'Listen on port', 'Default (Recommended)', 'TCP', '22', '10', '100') {
            $labels | Should -Not -Contain $label
        }
    }

    It 'still clicks what the caption **Bind** of step 3.4.12 tells to click, and nothing for **Validation**' {
        $items = @((Get-GapStep '3.4' '3.4.12').items)
        @($items | Where-Object { (@($_.labels) -join "`n") -ceq "Validate`nAdd" }).Count | Should -Be 1
        @($items | ForEach-Object { $_.labels; $_.label }) | Should -Not -Contain 'Validation'
        @($items | ForEach-Object { $_.labels; $_.label }) | Should -Not -Contain 'Bind'
    }

    It 'reads the registry, image and tag of step 3.3.7 as three fields' {
        $fields = @((Get-GapStep '3.3' '3.3.7').items | Where-Object kind -eq 'field')
        ($fields | Where-Object label -ceq 'Registry').value | Should -BeExactly 'devskycraftswcacr01'
        ($fields | Where-Object label -ceq 'Image').value | Should -BeExactly 'skycraft-auth'
        ($fields | Where-Object label -ceq 'Image tag').value | Should -BeExactly 'v1'
    }

    It 'reads items before the first Option heading and under another "####" heading after the options' {
        $guide = ConvertFrom-GuideFixture -Markdown (@(
                '### Step 9.9.1: Shared lines',
                '',
                '1. Navigate to **Storage accounts**',
                '',
                '#### Option 1: Azure CLI',
                '',
                '```bash',
                'az storage account list',
                '```',
                '',
                '#### Option 2: Azure Portal',
                '',
                '1. Click **+ Create**',
                '',
                '#### Verify',
                '',
                '1. **Overview** → **Properties**'
            ) -join "`n")
        $step = $guide.steps[0]
        $step.option | Should -Be '2'
        @($step.items | ForEach-Object { $_.labels }) | Should -Be @('Storage accounts', '+ Create', 'Overview', 'Properties')
    }
}

Describe 'parse.py - only one option of a step is read, in every lab guide (#201)' {
    BeforeAll {
        # Bold spans of each step, by where they sit: 'read' (before the first Option heading,
        # under another '####' heading, or in the option the parser names in the step's "option")
        # and 'other' (any other option, up to the next heading). Fenced code is skipped as parse.py skips it; 'Expected Result' is a
        # caption, not a label. A bold span that only another option uses must never reach the
        # parser's labels, fields or tags. Lab 4.3 has Option headings in every step but its other
        # options hold only code; in 3.2.1 Option A is CLI-only, so Option B, the Portal, is read.
        $script:OtherOnly = [System.Collections.Generic.List[hashtable]]::new()
        $script:WithOptions = [System.Collections.Generic.List[hashtable]]::new()   # steps with Option headings
        $script:Parsed = @{}
        $guides = Get-ChildItem -Path $script:RepoRoot -Directory -Filter 'module-*' |
            Get-ChildItem -Directory | Where-Object { $_.Name -match '^\d+\.\d+-' } |
            ForEach-Object { Get-ChildItem -LiteralPath $_.FullName -Filter 'lab-guide-*.md' }
        foreach ($guide in $guides) {
            $lab = [regex]::Match($guide.Name, '\d+\.\d+').Value
            $out = Join-Path $TestDrive "lab-$lab.json"
            & $script:Python $script:Parser $guide.FullName --out $out --repo-root $script:RepoRoot
            $script:Parsed[$lab] = Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json
            $readOption = @{}
            foreach ($parsedStep in $script:Parsed[$lab].steps) {
                if ($parsedStep.PSObject.Properties.Name -contains 'option') { $readOption[$parsedStep.id] = $parsedStep.option }
            }

            $read = @{}; $other = @{}
            $step = $null; $zone = 'read'; $fence = $null
            foreach ($line in (Get-Content -LiteralPath $guide.FullName -Encoding utf8)) {
                $m = [regex]::Match($line, '^[ \t]*(`{3,}|~{3,})(.*)$')
                if ($null -eq $fence) {
                    if ($m.Success) { $fence = $m.Groups[1].Value; continue }
                } else {
                    if ($m.Success -and $m.Groups[1].Value[0] -eq $fence[0] -and
                        $m.Groups[1].Value.Length -ge $fence.Length -and -not $m.Groups[2].Value.Trim()) { $fence = $null }
                    continue
                }
                if ($line -match '^###\s+Step\s+(\d+\.\d+\.\d+):') {
                    $step = $Matches[1]; $zone = 'read'
                    $read[$step] = [System.Collections.Generic.List[string]]::new()
                    $other[$step] = [System.Collections.Generic.List[string]]::new()
                    continue
                }
                if ($line -match '^##\s') { $step = $null; continue }
                if (-not $step) { continue }
                if ($line -match '^####\s+Option\s+(\d+|[A-Z])\b') {
                    $zone = if ($Matches[1] -ceq $readOption[$step]) { 'read' } else { 'other' }
                    if (-not ($script:WithOptions | Where-Object { $_.lab -eq $lab -and $_.step -eq $step })) {
                        $script:WithOptions.Add(@{ lab = $lab; step = $step })
                    }
                    continue
                }
                # Another '####' heading ends an option's body; what follows it is read (#203).
                if ($line -match '^####\s') { $zone = 'read'; continue }
                foreach ($bold in [regex]::Matches($line, '\*\*(.+?)\*\*')) {
                    if ($zone -eq 'read') { $read[$step].Add($bold.Groups[1].Value) } else { $other[$step].Add($bold.Groups[1].Value) }
                }
            }
            foreach ($id in $other.Keys) {
                foreach ($bold in ($other[$id] | Select-Object -Unique)) {
                    if ($bold -cne 'Expected Result' -and $read[$id] -cnotcontains $bold) {
                        $script:OtherOnly.Add(@{ lab = $lab; step = $id; bold = $bold })
                    }
                }
            }
        }
    }

    It 'finds bold text that only an option not read uses, in lab 4.3 and in step 3.2.1' {
        @($script:OtherOnly | Where-Object { $_.lab -eq '4.3' }).Count | Should -BeGreaterThan 0
        @($script:OtherOnly | Where-Object { $_.step -eq '3.2.1' }).Count | Should -BeGreaterThan 0
    }

    It 'reads step 3.2.1 from Option B, the Portal path, because Option A has no portal part' {
        $parsedStep = $script:Parsed['3.2'].steps | Where-Object id -eq '3.2.1'
        $parsedStep.option | Should -Be 'B'
        $parsedStep.portal | Should -BeTrue
        @(@($parsedStep.items)[0].labels) | Should -Be @('SSH keys')
        @(@($parsedStep.items)[1].labels) | Should -Be @('+ Create')
        ($parsedStep.items | Where-Object { $_.kind -eq 'field' -and $_.label -eq 'Key pair name' }).value |
            Should -Be 'platform-skycraft-swc-ssh'
        $parsedStep.expected | Should -Match '^`platform-skycraft-swc-ssh` appears under \*\*SSH keys\*\*'
    }

    It 'reads only real fields and clicks in step 3.2.1 Option B (#270)' {
        # The Region value without its read-only remark, no policy name among the labels, and no
        # pop-up title before the button that is clicked in it.
        $parsedStep = $script:Parsed['3.2'].steps | Where-Object id -eq '3.2.1'
        ($parsedStep.items | Where-Object { $_.kind -eq 'field' -and $_.label -eq 'Region' }).value |
            Should -Be 'Sweden Central'
        $labels = @($parsedStep.items | Where-Object { $_.PSObject.Properties.Name -contains 'labels' } |
                ForEach-Object { $_.labels })
        $labels | Should -Not -Contain 'Enforce Project Tag Value'
        $labels | Should -Not -Contain 'Generate new key pair'
        @(@($parsedStep.items)[-1].labels) | Should -Be @('Download private key and create resource')
    }

    It 'reads the first option of every other step with Option headings, as each has a portal part' {
        $notFirst = @(foreach ($lab in $script:Parsed.Keys) {
                foreach ($parsedStep in $script:Parsed[$lab].steps) {
                    if ($parsedStep.PSObject.Properties.Name -contains 'option' -and
                        $parsedStep.option -notin '1', 'A' -and $parsedStep.id -ne '3.2.1') {
                        "step $($parsedStep.id): option $($parsedStep.option)"
                    }
                }
            })
        $notFirst | Should -BeNullOrEmpty -Because ($notFirst -join '; ')
    }

    It 'names the option read in every step that has Option headings, and in no other step' {
        $script:WithOptions.Count | Should -BeGreaterThan 0
        $unnamed = @(foreach ($case in $script:WithOptions) {
                $parsedStep = $script:Parsed[$case.lab].steps | Where-Object id -eq $case.step
                if ($parsedStep.PSObject.Properties.Name -notcontains 'option') { "step $($case.step)" }
            })
        $unnamed | Should -BeNullOrEmpty -Because ($unnamed -join '; ')
        $named = @(foreach ($lab in $script:Parsed.Keys) {
                $script:Parsed[$lab].steps | Where-Object { $_.PSObject.Properties.Name -contains 'option' }
            })
        $named.Count | Should -Be $script:WithOptions.Count
    }

    It 'reads no label, field or tag from the body of an option that is not read' {
        $leaks = @(foreach ($case in $script:OtherOnly) {
                $parsedStep = $script:Parsed[$case.lab].steps | Where-Object id -eq $case.step
                $texts = @($parsedStep.items | ForEach-Object {
                        $item = $_      # inside switch, $_ is the kind, not the item
                        switch ($item.kind) { 'field' { $item.label } 'tag' { $item.name } default { $item.labels } }
                    })
                if ($texts -ccontains $case.bold) { "step $($case.step): '$($case.bold)'" }
            })
        $leaks | Should -BeNullOrEmpty -Because ($leaks -join '; ')
    }
}

Describe 'parse.py - a label the guide says to check, uncheck, enable, switch or leave carries that state, and a place after "under" is no label, in every lab guide (#296)' {
    BeforeAll {
        $script:StateLabs = @{}
        $guides = Get-ChildItem -Path $script:RepoRoot -Directory -Filter 'module-*' |
            Get-ChildItem -Directory | Where-Object { $_.Name -match '^\d+\.\d+-' } |
            ForEach-Object { Get-ChildItem -LiteralPath $_.FullName -Filter 'lab-guide-*.md' }
        foreach ($guide in $guides) {
            $lab = [regex]::Match($guide.Name, '\d+\.\d+').Value
            $out = Join-Path $TestDrive "states-$lab.json"
            & $script:Python $script:Parser $guide.FullName --out $out --repo-root $script:RepoRoot
            $script:StateLabs[$lab] = Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json
        }
        function Get-StateStep { param([string]$Lab, [string]$Id) $script:StateLabs[$Lab].steps | Where-Object id -eq $Id }
        # 'step/labels joined by " | "/key=indices' of every item that carries a state.
        function Get-StatedItem {
            foreach ($lab in $script:StateLabs.Keys) {
                foreach ($step in $script:StateLabs[$lab].steps) {
                    foreach ($item in $step.items) {
                        foreach ($key in 'checked', 'unchecked', 'stateOnly') {
                            if ($item.PSObject.Properties.Name -contains $key) {
                                "$($step.id)/$(@($item.labels) -join ' | ')/$key=$(@($item.$key) -join ',')"
                            }
                        }
                    }
                }
            }
        }
    }

    # One guide line per stating verb a guide uses. Untick, clear, deselect, disable and turn on/off
    # are in no guide step; test_parse.py pins them on fixtures. <only>: the "stateOnly" indices.
    It 'reads step <id>''s "<text>" as <kind> <labels>, <key> at <indices>' -ForEach @(
        @{ lab = '4.4'; id = '4.4.2'; text = 'Under **Exceptions**, leave **Allow trusted Microsoft services to access this resource** checked'; kind = 'action'; labels = @('Allow trusted Microsoft services to access this resource'); key = 'checked'; indices = @(0); only = @(0) }
        @{ lab = '4.2'; id = '4.2.5'; text = 'Leave **Enable Azure Backup for blobs** unchecked - ...'; kind = 'action'; labels = @('Enable Azure Backup for blobs'); key = 'unchecked'; indices = @(0); only = @(0) }
        @{ lab = '3.3'; id = '3.3.7'; text = 'Uncheck **Use quickstart image**.'; kind = 'action'; labels = @('Use quickstart image'); key = 'unchecked'; indices = @(0); only = @() }
        @{ lab = '4.2'; id = '4.2.5'; text = 'Under **Recovery**, enable **Enable soft delete for blobs**'; kind = 'action'; labels = @('Enable soft delete for blobs'); key = 'checked'; indices = @(0); only = @() }
        @{ lab = '3.3'; id = '3.3.2'; text = 'Check **Admin user**.'; kind = 'action'; labels = @('Admin user'); key = 'checked'; indices = @(0); only = @() }
        @{ lab = '3.3'; id = '3.3.8'; text = 'Check **Ingress** (it is off by default).'; kind = 'action'; labels = @('Ingress'); key = 'checked'; indices = @(0); only = @() }
        @{ lab = '4.3'; id = '4.3.6'; text = '... -> check **Overwrite if files already exist** -> **Upload**'; kind = 'navigation'; labels = @('Upload', 'Overwrite if files already exist', 'Upload'); key = 'checked'; indices = @(1); only = @() }
        @{ lab = '1.3'; id = '1.3.9'; text = 'Open the **Allowed locations** list and tick **Sweden Central** and **North Europe**'; kind = 'action'; labels = @('Allowed locations', 'Sweden Central', 'North Europe'); key = 'checked'; indices = @(1, 2); only = @() }
        @{ lab = '4.3'; id = '4.3.3'; text = 'Make sure **Soft delete for all classic file shares** is enabled'; kind = 'action'; labels = @('Soft delete for all classic file shares'); key = 'checked'; indices = @(0); only = @(0) }
        @{ lab = '5.1'; id = '5.1.3'; text = 'Toggle **Agent** to **Off**, and confirm *Discard changes* ...'; kind = 'action'; labels = @('Agent'); key = 'unchecked'; indices = @(0); only = @(0) }
    ) {
        $items = @(($script:StateLabs[$lab].steps | Where-Object id -eq $id).items |
            Where-Object { (@($_.labels) -join "`n") -ceq ($labels -join "`n") })
        $items.Count | Should -Be 1
        $items[0].kind | Should -Be $kind
        @($items[0].$key) | Should -Be $indices
        $other = if ($key -eq 'checked') { 'unchecked' } else { 'checked' }
        $items[0].PSObject.Properties.Name | Should -Not -Contain $other
        if ($only.Count) { @($items[0].stateOnly) | Should -Be $only }
        else { $items[0].PSObject.Properties.Name | Should -Not -Contain 'stateOnly' }
    }

    # 'Under **Logs**, check **A**, **B**, **C** and **D** - ... Leave the **Health** metric (under
    # **Metrics**) unchecked - ...': on the Edit setting path the logs are ticked already and
    # Health is not, so a click on any of them would put it in the wrong state.
    It 'reads step 5.2.8''s Backup Vault logs as checked and its Health metric as unchecked' {
        $labels = @('Core Azure Backup Data', 'Addon Azure Backup Job Data', 'Addon Azure Backup Policy Data',
            'Addon Azure Backup Protected Instance Data', 'Health')
        $items = @((Get-StateStep '5.2' '5.2.8').items | Where-Object { (@($_.labels) -join "`n") -ceq ($labels -join "`n") })
        $items.Count | Should -Be 1
        @($items[0].checked) | Should -Be @(0, 1, 2, 3)
        @($items[0].unchecked) | Should -Be @(4)
        @($items[0].labels) | Should -Not -Contain 'Logs'
        @($items[0].labels) | Should -Not -Contain 'Metrics'
    }

    # The other two log lists of a diagnostic setting: 'Check **X** (`Category`)' per item of the
    # Recovery Services vault's list (5.2.8), and 'Under **Logs**, check **A** and **B**.' (5.1.7).
    It 'reads every log category of step <id> as checked and Logs as no label' -ForEach @(
        @{ lab = '5.2'; id = '5.2.8'; categories = @('Core Azure Backup Data', 'Addon Azure Backup Job Data', 'Addon Azure Backup Policy Data', 'Addon Azure Backup Storage Data', 'Addon Azure Backup Protected Instance Data', 'Azure Backup Operations'); perItem = $true }
        @{ lab = '5.1'; id = '5.1.7'; categories = @('Storage Read', 'Storage Write'); perItem = $false }
    ) {
        $items = @((Get-StateStep $lab $id).items)
        if ($perItem) {
            foreach ($category in $categories) {
                $item = @($items | Where-Object { (@($_.labels) -join "`n") -ceq $category })
                $item.Count | Should -Be 1 -Because $category
                @($item[0].checked) | Should -Be @(0) -Because $category
            }
        } else {
            $item = @($items | Where-Object { (@($_.labels) -join "`n") -ceq ($categories -join "`n") })
            $item.Count | Should -Be 1
            @($item[0].checked) | Should -Be @(0..($categories.Count - 1))
        }
        @($items | ForEach-Object { $_.labels }) | Should -Not -Contain 'Logs'
    }

    # An older rsv-backup-reports-diag still carries the legacy category: the run clears it on the
    # Edit setting path, and never clicks it, which would tick it on a new setting.
    It 'reads step 5.2.8''s legacy Azure Backup Reporting Data as unchecked and never clicked' {
        $item = @((Get-StateStep '5.2' '5.2.8').items | Where-Object { (@($_.labels) -join "`n") -ceq 'Azure Backup Reporting Data' })
        $item.Count | Should -Be 1
        @($item[0].unchecked) | Should -Be @(0)
        @($item[0].stateOnly) | Should -Be @(0)
    }

    # 'Select', 'Click **Enable**' and 'Check that ...' give no state; a guide line added with a
    # stating verb is added here.
    It 'gives a state to these labels only' {
        $expected = @(
            # Inherit-Project-Tag (#350): open the Remediation tab, leave the task box unticked.
            '1.3.8/Remediation | Create a remediation task/unchecked=1'
            '1.3.8/Remediation | Create a remediation task/stateOnly=1'
            '1.3.9/Allowed locations | Sweden Central | North Europe/checked=1,2'
            # 2.1.1 'Leave A, B, C and D unticked': the word after the list states every box (#730).
            '2.1.1/Next | Security | Virtual network encryption | Enable Azure Bastion | Enable Azure Firewall | Enable Azure DDoS Network Protection/unchecked=2,3,4,5'
            '2.1.1/Next | Security | Virtual network encryption | Enable Azure Bastion | Enable Azure Firewall | Enable Azure DDoS Network Protection/stateOnly=2,3,4,5'
            # 2.1.9's Box tables (#680): access stays ticked, forwarded traffic is ticked.
            "2.1.9/Allow 'dev-skycraft-swc-vnet' to access 'platform-skycraft-swc-vnet'/checked=0"
            "2.1.9/Allow 'dev-skycraft-swc-vnet' to access 'platform-skycraft-swc-vnet'/stateOnly=0"
            "2.1.9/Allow 'dev-skycraft-swc-vnet' to receive forwarded traffic from 'platform-skycraft-swc-vnet'/checked=0"
            "2.1.9/Allow 'platform-skycraft-swc-vnet' to access 'dev-skycraft-swc-vnet'/checked=0"
            "2.1.9/Allow 'platform-skycraft-swc-vnet' to access 'dev-skycraft-swc-vnet'/stateOnly=0"
            "2.1.9/Allow 'platform-skycraft-swc-vnet' to receive forwarded traffic from 'dev-skycraft-swc-vnet'/checked=0"
            # 2.1.6 has the same shape as 2.1.8 (#680).
            "2.1.6/Enable private subnet (no default outbound access) | Add/checked=0"
            "2.1.6/Enable private subnet (no default outbound access) | Add/stateOnly=0"
            "2.1.6/Enable private subnet (no default outbound access) | Add/checked=0"
            "2.1.6/Enable private subnet (no default outbound access) | Add/stateOnly=0"
            "2.1.6/Enable private subnet (no default outbound access) | Add/checked=0"
            "2.1.6/Enable private subnet (no default outbound access) | Add/stateOnly=0"
            "2.1.6/Enable private subnet (no default outbound access) | Add/checked=0"
            "2.1.6/Enable private subnet (no default outbound access) | Add/stateOnly=0"
            # 2.1.8's four subnets each end with 'Leave the private subnet box ticked and click Add' (#680).
            "2.1.8/Enable private subnet (no default outbound access) | Add/checked=0"
            "2.1.8/Enable private subnet (no default outbound access) | Add/stateOnly=0"
            "2.1.8/Enable private subnet (no default outbound access) | Add/checked=0"
            "2.1.8/Enable private subnet (no default outbound access) | Add/stateOnly=0"
            "2.1.8/Enable private subnet (no default outbound access) | Add/checked=0"
            "2.1.8/Enable private subnet (no default outbound access) | Add/stateOnly=0"
            "2.1.8/Enable private subnet (no default outbound access) | Add/checked=0"
            "2.1.8/Enable private subnet (no default outbound access) | Add/stateOnly=0"
            # 2.1.10 has the same four sections for prod (the grid table became Box tables, #680).
            "2.1.10/Allow 'prod-skycraft-swc-vnet' to access 'platform-skycraft-swc-vnet'/checked=0"
            "2.1.10/Allow 'prod-skycraft-swc-vnet' to access 'platform-skycraft-swc-vnet'/stateOnly=0"
            "2.1.10/Allow 'prod-skycraft-swc-vnet' to receive forwarded traffic from 'platform-skycraft-swc-vnet'/checked=0"
            "2.1.10/Allow 'platform-skycraft-swc-vnet' to access 'prod-skycraft-swc-vnet'/checked=0"
            "2.1.10/Allow 'platform-skycraft-swc-vnet' to access 'prod-skycraft-swc-vnet'/stateOnly=0"
            "2.1.10/Allow 'platform-skycraft-swc-vnet' to receive forwarded traffic from 'prod-skycraft-swc-vnet'/checked=0"
            '2.3.11/Enable TCP Reset/checked=0'
            '2.3.12/Enable TCP Reset/checked=0'
            # One per production load balancing rule (world, auth).
            '2.3.16/Enable TCP Reset/checked=0'
            '2.3.16/Enable TCP Reset/checked=0'
            # A code name after 'check', 'tick' or 'select only'.
            '2.1.14/Scope | Resource Groups | Select All | dev-skycraft-swc-rg | Save/checked=3'
            '3.2.13/dev-skycraft-swc-auth-vm | dev-skycraft-swc-world-vm/checked=0,1'
            '3.2.13/Add application security groups | dev-skycraft-swc-asg-auth | Add/checked=1'
            '3.2.13/Add application security groups | dev-skycraft-swc-asg-world | Add/checked=1'
            '5.1.2/Resources | + Add resources | dev-skycraft-swc-auth-vm | Apply/checked=2'
            '5.1.5/+ Select scope | dev-skycraft-swc-auth-vm | Apply/checked=1'
            '5.1.8/+ Select scope | dev-skycraft-swc-auth-vm | Apply/checked=1'
            '5.1.8/Actions | Use quick actions (preview) | Use action groups | Select action groups | skycraft-ops-ag | Select/checked=4'
            '5.2.3/Add | dev-skycraft-swc-auth-vm | dev-skycraft-swc-world-vm | OK/checked=1,2'
            '5.3.3/Scope | Select Scope | Resource Groups | Resource Groups | Select All | dev-skycraft-swc-rg | Save | Save | 1 locations shown/checked=5'
            # Export template (#354): leave the default tick, never click it.
            '3.1.1/Include parameters/checked=0'
            '3.1.1/Include parameters/stateOnly=0'
            '3.3.7/Use quickstart image/unchecked=0'
            '3.3.2/Admin user/checked=0'
            '3.3.8/Ingress/checked=0'
            # The two check boxes under Redundancy that cost money stay unticked (#358).
            '4.1.2/Make read access to data available in the event of regional unavailability/unchecked=0'
            '4.1.2/Make read access to data available in the event of regional unavailability/stateOnly=0'
            '4.1.2/Geo priority replication/unchecked=0'
            '4.1.2/Geo priority replication/stateOnly=0'
            '4.1.4/Make read access to data available in the event of regional unavailability/unchecked=0'
            '4.1.4/Make read access to data available in the event of regional unavailability/stateOnly=0'
            '4.1.4/Geo priority replication/unchecked=0'
            '4.1.4/Geo priority replication/stateOnly=0'
            '4.2.5/Enable soft delete for blobs/checked=0'
            # The Recovery boxes that cost money or erase data stay unticked (#359).
            '4.2.5/Enable Azure Backup for blobs/unchecked=0'
            '4.2.5/Enable Azure Backup for blobs/stateOnly=0'
            '4.2.5/Enable point-in-time restore for containers/unchecked=0'
            '4.2.5/Enable point-in-time restore for containers/stateOnly=0'
            '4.2.5/Enable permanent delete for soft deleted items/unchecked=0'
            '4.2.5/Enable permanent delete for soft deleted items/stateOnly=0'
            '4.2.6/Enable soft delete for containers/checked=0'
            '4.2.7/Enable versioning for blobs/checked=0'
            '4.2.7/Enable blob change feed/unchecked=0'
            '4.2.7/Enable blob change feed/stateOnly=0'
            # The archive block's rehydration box is ticked by default and stays so (#359).
            '4.2.8/Skip blobs that have been rehydrated in the last/checked=0'
            '4.2.8/Skip blobs that have been rehydrated in the last/stateOnly=0'
            '4.2.9/Skip blobs that have been rehydrated in the last/checked=0'
            '4.2.9/Skip blobs that have been rehydrated in the last/stateOnly=0'
            '4.2.13/Overwrite if files already exist/checked=0'
            # The Backup tab ticks Enable backup by default (#360); soft delete stays on (4.3.3).
            '4.3.1/Enable backup/unchecked=0'
            '4.3.2/Enable backup/unchecked=0'
            '4.3.3/Soft delete for all classic file shares/checked=0'
            '4.3.3/Soft delete for all classic file shares/stateOnly=0'
            '4.3.6/Upload | Overwrite if files already exist | Upload/checked=1'
            # 4.4.2 (#361): the public network access radio stays on Enable; the trusted services exception stays ticked.
            '4.4.2/Enable/checked=0'
            '4.4.2/Enable/stateOnly=0'
            '4.4.2/Allow trusted Microsoft services to access this resource/checked=0'
            '4.4.2/Allow trusted Microsoft services to access this resource/stateOnly=0'
            # 4.4.3 (#745): 'Select **Read** and **List** only' in the SAS Permissions list ticks two options and clears no other.
            '4.4.3/Read | List/checked=0,1'
            '4.4.3/Read | List/stateOnly=0,1'
            # 5.1.3 (#365): Logs opens in Agent mode; the switch ends Off. The action group's e-mail box
            # (5.1.5) and the log search alert's two Advanced options (5.1.8, #357) end ticked.
            '5.1.3/Agent/unchecked=0'
            '5.1.3/Agent/stateOnly=0'
            '5.1.5/Email/checked=0'
            '5.1.7/Storage Read | Storage Write/checked=0,1'
            '5.1.8/Enable upon creation | Automatically resolve alerts/checked=0,1'
            '5.1.7/Send to Log Analytics workspace/checked=0'
            # Step 5.2.7 (#366): tick the box that deletes the test failover VM.
            '5.2.7/Cleanup test failover | Testing is complete. Delete test failover virtual machine(s) | OK/checked=1'
            '5.2.8/Core Azure Backup Data/checked=0'
            '5.2.8/Addon Azure Backup Job Data/checked=0'
            '5.2.8/Addon Azure Backup Policy Data/checked=0'
            '5.2.8/Addon Azure Backup Storage Data/checked=0'
            '5.2.8/Addon Azure Backup Protected Instance Data/checked=0'
            '5.2.8/Azure Backup Operations/checked=0'
            '5.2.8/Azure Backup Reporting Data/unchecked=0'
            '5.2.8/Azure Backup Reporting Data/stateOnly=0'
            '5.2.8/Send to Log Analytics workspace/checked=0'
            '5.2.8/Send to Log Analytics workspace/checked=0'
            '5.2.8/Core Azure Backup Data | Addon Azure Backup Job Data | Addon Azure Backup Policy Data | Addon Azure Backup Protected Instance Data | Health/checked=0,1,2,3'
            '5.2.8/Core Azure Backup Data | Addon Azure Backup Job Data | Addon Azure Backup Policy Data | Addon Azure Backup Protected Instance Data | Health/unchecked=4'
            '5.2.8/Core Azure Backup Data | Addon Azure Backup Job Data | Addon Azure Backup Policy Data | Addon Azure Backup Protected Instance Data | Health/stateOnly=4'
        )
        @(Get-StatedItem | Sort-Object) | Should -Be @($expected | Sort-Object)
    }

    # Step 3.3.2 said 'Toggle **Admin user** to **Enabled**.' until the Portal pass of 2026-10-15
    # found a check box (#229); step 5.1.3's 'Toggle **Agent** to **Off**' now pins that shape.
    It 'never clicks a state word in step 3.3.2: Access keys is opened, then Admin user is ticked' {
        $items  = @((Get-StateStep '3.3' '3.3.2').items)
        $labels = @($items | ForEach-Object { $_.labels })
        $labels | Should -Not -Contain 'Enabled'
        $labels | Should -Contain 'Access keys'
        $access = @($items | Where-Object { (@($_.labels) -join "`n") -ceq 'Access keys' })[0]
        $admin  = @($items | Where-Object { (@($_.labels) -join "`n") -ceq 'Admin user' })[0]
        [array]::IndexOf($items, $admin) | Should -BeGreaterThan ([array]::IndexOf($items, $access))
    }

    # A menu group or a section heading: clicking a Portal menu group collapses it.
    It 'reads step <id>''s "<text>" as <labels>, the place no label' -ForEach @(
        @{ lab = '1.3'; id = '1.3.18'; text = 'Under **Cost Management** click **Cost analysis**'; labels = @('Cost analysis') }
        @{ lab = '3.4'; id = '3.4.10'; text = 'Under **Settings**, select **Networking**.'; labels = @('Networking'); count = 2 }
        @{ lab = '3.4'; id = '3.4.10'; text = 'Under **Outbound traffic configuration**, click **Not configured** (the value of _Virtual network integration_).'; labels = @('Not configured'); count = 2 }
        @{ lab = '3.3'; id = '3.3.2'; text = 'In the left menu, under **Settings** (expand it if it is collapsed), click **Access keys**.'; labels = @('Access keys') }
        @{ lab = '4.2'; id = '4.2.6'; text = 'On the same page, under **Recovery**, enable **Enable soft delete for containers** ...'; labels = @('Enable soft delete for containers') }
        @{ lab = '5.2'; id = '5.2.9'; text = 'Search for **Resiliency** and, under **Backup and recovery**, click **Alerts**.'; labels = @('Alerts') }
    ) {
        $items = @((Get-StateStep $lab $id).items | Where-Object { (@($_.labels) -join "`n") -ceq ($labels -join "`n") })
        $items.Count | Should -Be ($(if ($count) { $count } else { 1 }))
    }

    # Since #359 step 4.2.4 only looks at the default tier: 'Verify:' then
    # '- **Blob access tier (default)**: **Hot**' is a check, and nothing on the page is clicked.
    It 'reads step 4.2.4''s default tier as a check and clicks nothing on the Configuration page' {
        $step = Get-StateStep '4.2' '4.2.4'
        $labels = @($step.items | ForEach-Object { $_.labels; $_.label })
        foreach ($label in 'Blob access tier (default)', 'Hot', 'Save') { $labels | Should -Not -Contain $label }
        $labels | Should -Contain 'Configuration'
        @($step.items | Where-Object kind -eq 'check').text | Should -Match 'Blob access tier \(default\): Hot'
    }

    # Since the #359 review, step 4.2.8 fills its four If/Then blocks one item at a time: the
    # informational table above them gives no item, so each block's days and action are list items.
    It 'reads every block of step 4.2.8: days, action and + Add conditions in the order the Portal needs' {
        $items = @((Get-StateStep '4.2' '4.2.8').items)
        $sequence = @($items | ForEach-Object {
                if ($_.kind -eq 'field' -and $_.label -ceq 'More than (days ago)') { "days=$($_.value)" }
                elseif ($_.kind -eq 'field' -and $_.label -ceq 'Then') { $_.value }
                elseif ($_.kind -eq 'action' -and (@($_.labels) -join "`n") -ceq '+ Add conditions') { $_.labels[0] }
            })
        $sequence | Should -Be @('days=30', 'Move to cool storage', '+ Add conditions', 'days=90', 'Move to cold storage',
            '+ Add conditions', 'days=180', 'Move to archive storage', '+ Add conditions', 'days=365', 'Delete the blob')
    }

    It 'gives no item of any guide a label its line puts right after "under"' {
        $leaks = @(foreach ($lab in $script:StateLabs.Keys) {
                $lines = Get-Content -LiteralPath (Join-Path $script:RepoRoot $script:StateLabs[$lab].guide) -Encoding utf8
                foreach ($step in $script:StateLabs[$lab].steps) {
                    foreach ($item in $step.items) {
                        foreach ($m in [regex]::Matches($lines[$item.line - 1], '(?i)\bunder\s+(?:the\s+)?\*\*(.+?)\*\*')) {
                            if (@($item.labels) -ccontains $m.Groups[1].Value) { "step $($step.id) line $($item.line): '$($m.Groups[1].Value)'" }
                        }
                    }
                }
            })
        $leaks | Should -BeNullOrEmpty -Because ($leaks -join '; ')
    }
}

Describe 'parse.py - lab 1.1, an image outside a step is attached to the step after it (#214)' {
    BeforeAll {
        $guide = Join-Path $script:RepoRoot 'module-1-identities-governance/1.1-entra-users-groups/lab-guide-1.1.md'
        $out   = Join-Path $TestDrive 'lab-1.1-images.json'
        & $script:Python $script:Parser $guide --out $out --repo-root $script:RepoRoot
        $script:Lab11 = Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json
    }

    It 'gives step 1.1.10 the section banner it sits under, so no screenshot is skipped' {
        $step = $script:Lab11.steps | Where-Object id -eq '1.1.10'
        @($step.sectionImages) | Should -Be @('images/Step-1.1.10a.png')
    }

    It 'gives no step an image twice' {
        $all = @($script:Lab11.steps | ForEach-Object { $_.images; $_.sectionImages } | Where-Object { $_ })
        @($all | Select-Object -Unique).Count | Should -Be $all.Count
    }
}

Describe "parse.py - 'In the Azure Portal, search for' (#646)" {
    It 'reads <Guide> line <Line> as a global search for <Label>' -ForEach @(
        @{ Guide = 'module-2-networking/2.2-secure-access/lab-guide-2.2.md'; Line = 568; Label = 'Bastions' }
        @{ Guide = 'module-2-networking/2.3-name-resolution/lab-guide-2.3.md'; Line = 294; Label = 'Private DNS zones' }
        @{ Guide = 'module-3-compute/3.3-containers/lab-guide-3.3.md'; Line = 100; Label = 'Container registries' }
        @{ Guide = 'module-3-compute/3.3-containers/lab-guide-3.3.md'; Line = 222; Label = 'Container instances' }
        @{ Guide = 'module-3-compute/3.3-containers/lab-guide-3.3.md'; Line = 342; Label = 'Container Apps' }
    ) {
        $out = Join-Path $TestDrive "search-the-$Line.json"
        & $script:Python $script:Parser (Join-Path $script:RepoRoot $Guide) --out $out --repo-root $script:RepoRoot
        $items = @((Get-Content -Raw -Encoding utf8 -LiteralPath $out | ConvertFrom-Json).steps | ForEach-Object { $_.items })
        $item = $items | Where-Object line -eq $Line
        $item.kind | Should -Be 'search'
        $item.scope | Should -Be 'global'
        @($item.labels) | Should -Be @($Label)
    }
}
