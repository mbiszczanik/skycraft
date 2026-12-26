<#
.SYNOPSIS
    Pester 5 tests for the lab cycle orchestrator and its teardown.

.DESCRIPTION
    Everything here runs OFFLINE. Not one test needs an Azure context, a credential or a
    subscription, which is what makes the suite runnable in CI and on a machine that has never
    logged in. Anything that would reach Azure goes through one of the engine's injectable probes.

    And that is enforced, not assumed (#152). The file runs the orchestrators in-process, often on
    a machine that IS logged in, and their defaults are the real thing. BeforeAll poisons every
    probe and runner default and every Az command they name; a poison records its name before it
    throws, and the last test fails if anything reached one.

    Three kinds of test, and the split matters:

      MANIFEST INTEGRITY - the manifest is data, and data that disagrees with the scripts it
      describes fails at hour two of a live run rather than here. Every argument it passes is
      checked against the target script's own parameter block, every path it names is checked to
      exist, and every .bicepparam in the repository must be accounted for exactly once.

      ENGINE BEHAVIOUR - ordering, what a failure takes down with it, retry classification, the
      version floor, the JSONL writer. Pure functions over fixture data, so they are fast and they
      test the shipped code rather than a copy of it.

      STANDARDS - issue #73 requires both scripts to meet the gold path. Asserted here rather than
      assumed, because the repository's existing standards tests only scan module-*/**/scripts/.

.EXAMPLE
    Invoke-Pester -Path .\tests\LabCycle.Tests.ps1

.NOTES
    Project: SkyCraft
    Issue:   #73
#>

#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

# ---------------------------------------------------------------------------------------------
# Discovery-time state. Pester 5 runs the file body once to discover tests and again to run them,
# and -ForEach cases must be built during discovery. Anything a case list is derived from
# therefore has to be computed HERE, at file level, not in a BeforeAll - a BeforeAll runs after
# discovery, and a case list built from a variable it sets is empty, which produces a Describe
# with no tests and a run that passes by having asserted nothing.
# ---------------------------------------------------------------------------------------------

$RepoRoot     = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$ToolsDir     = Join-Path $RepoRoot 'tools'
$ManifestPath = Join-Path $ToolsDir 'lab-cycle-manifest.psd1'
$Manifest     = Import-PowerShellDataFile -LiteralPath $ManifestPath

# The order issue #73 states, and the order the v0.8.0 live cycle measured. Held as a literal
# rather than derived from the manifest: a test that computes its expectation from the thing under
# test cannot fail.
$ExpectedOrder = @('1.2', '1.3', '2.1', '2.2', '2.3', '3.1', '3.2', '3.3', '3.4', '4.1', '4.2', '4.3', '4.4', '5.1', '5.2', '5.3')

function Get-ScriptParameterName {
    <#
        Returns the parameter names a script declares. Read from the AST rather than by running
        Get-Help or dot-sourcing, because dot-sourcing a lab script executes it.
    #>
    param([string]$Path)

    $ast = [System.Management.Automation.Language.Parser]::ParseFile($Path, [ref]$null, [ref]$null)
    if (-not $ast.ParamBlock) { return @() }
    @($ast.ParamBlock.Parameters | ForEach-Object { $_.Name.VariablePath.UserPath })
}

# Every argument the manifest passes, flattened into one case per argument, so a failure names the
# phase, the script and the parameter rather than saying 'the manifest is wrong somewhere'.
$ArgumentCases = @(
    foreach ($phase in $Manifest.Phases) {
        if ($phase.Excluded) { continue }
        $labDir = Join-Path (Join-Path $RepoRoot $phase.Lab) 'scripts'

        $steps = @(
            @{ Script = $(if ($phase.DeployScript) { $phase.DeployScript } else { 'Deploy-Bicep.ps1' }); Arguments = $phase.Deploy }
            @{ Script = 'Test-Lab.ps1';     Arguments = $phase.Test }
        )
        if ($phase.PostDeploy) {
            $steps += @{ Script = $phase.PostDeploy.Script; Arguments = $phase.PostDeploy.Arguments }
        }
        # RequiresOpsEmail is not in Deploy, because the orchestrator supplies the value. The
        # parameter still has to exist on the script, so it is checked like any other argument.
        if ($phase.RequiresOpsEmail) {
            $steps += @{ Script = 'Deploy-Bicep.ps1'; Arguments = @{ OpsEmail = 'checked-for-existence-only' } }
        }

        foreach ($step in $steps) {
            if (-not $step.Arguments) { continue }
            foreach ($name in $step.Arguments.Keys) {
                @{
                    PhaseId   = $phase.Id
                    Script    = $step.Script
                    Parameter = $name
                    Path      = (Join-Path $labDir $step.Script)
                }
            }
        }
    }
)

$TeardownArgumentCases = @(
    foreach ($entry in $Manifest.Teardowns) {
        $path = Join-Path (Join-Path (Join-Path $RepoRoot $entry.Lab) 'scripts') 'Remove-LabResource.ps1'
        foreach ($invocation in @($entry.Invocations)) {
            foreach ($name in $invocation.Keys) {
                @{ Lab = $entry.Lab; Parameter = $name; Path = $path; Value = $invocation[$name] }
            }
        }
    }
)

# Every script a -UniqueNames value is passed to must declare the parameter, or the run fails on
# parameter binding an hour in (#438). The entry's Steps say which scripts get it (default Deploy,
# Test and Remove), its ScriptParameter what the scripts call it, and the PostDeploy step runs the
# script its phase names.
$UniqueNameCases = @(
    foreach ($entry in @($Manifest.UniqueNames)) {
        $steps = if ($entry.Steps) { @($entry.Steps) } else { @('Deploy', 'Test', 'Remove') }
        $declared = if ($entry.ScriptParameter) { $entry.ScriptParameter } else { $entry.Parameter }
        foreach ($step in $steps) {
            $script = switch ($step) {
                'Deploy' { 'Deploy-Bicep.ps1' }
                'Test' { 'Test-Lab.ps1' }
                'Remove' { 'Remove-LabResource.ps1' }
                'PostDeploy' { @($Manifest.Phases | Where-Object { $_.Lab -eq $entry.Lab })[0].PostDeploy.Script }
            }
            @{ Lab = $entry.Lab; Parameter = $declared; Script = $script; Path = (Join-Path (Join-Path (Join-Path $RepoRoot $entry.Lab) 'scripts') $script) }
        }
    }
)

$PhasePathCases = @(
    foreach ($phase in $Manifest.Phases) {
        @{
            PhaseId   = $phase.Id
            LabPath   = (Join-Path $RepoRoot $phase.Lab)
            ParamPath = if ($phase.ParamFile) { Join-Path (Join-Path $RepoRoot $phase.Lab) $phase.ParamFile } else { $null }
        }
    }
)

$ToolScriptCases = @(
    @{ Name = 'Invoke-LabCycle.ps1';  Path = (Join-Path $ToolsDir 'Invoke-LabCycle.ps1') }
    @{ Name = 'Remove-LabCycle.ps1';  Path = (Join-Path $ToolsDir 'Remove-LabCycle.ps1') }
    @{ Name = 'Invoke-LabScript.ps1'; Path = (Join-Path $ToolsDir 'Invoke-LabScript.ps1') }
)

# What the isolation guard in BeforeAll has to poison (#152), read from the orchestrators' own AST
# so the case lists grow when they do. The guard is installed in BeforeAll; these only give each
# poisoned name its own case, so a failure names it.
Import-Module (Join-Path (Join-Path $PSScriptRoot 'Support') 'LabCycleIsolation.psm1') -Force
$OrchestratorPaths = @((Join-Path $ToolsDir 'Invoke-LabCycle.ps1'), (Join-Path $ToolsDir 'Remove-LabCycle.ps1'))
$AzCommandCases = @(
    Get-LabCycleAzCommand -Path ($OrchestratorPaths + (Join-Path $ToolsDir 'LabCycle.psm1')) |
        ForEach-Object { @{ Name = $_ } }
)
$PoisonedParameterCases = @(Get-LabCycleScriptblockParameter -Path $OrchestratorPaths | ForEach-Object { @{ Key = $_.Key } })

BeforeAll {
    $script:RepoRoot     = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
    $script:ToolsDir     = Join-Path $script:RepoRoot 'tools'
    $script:ManifestPath = Join-Path $script:ToolsDir 'lab-cycle-manifest.psd1'
    $script:Manifest     = Import-PowerShellDataFile -LiteralPath $script:ManifestPath
    # The default cycle: OnlyWhenNamed phases (#527) run only when -Labs names them.
    $script:LivePhases   = @($script:Manifest.Phases | Where-Object { -not $_.Excluded -and -not $_.OnlyWhenNamed })

    Import-Module (Join-Path $script:ToolsDir 'LabCycle.psm1') -Force

    # -- Isolation guard (#152) -------------------------------------------------------------------
    # Every orchestrator call in this file overrides the probes that reach Azure, and nothing but
    # care made that true. The DEFAULTS are Remove-AzResourceGroup -Force, Get-AzContext, and
    # runners that start the real lab scripts in a child pwsh; and tools/Invoke-DryRun.ps1
    # -Check Pester runs this file in-process on a developer box that is signed in. A call that
    # forgot one override would have deleted a resource group, not failed a test.
    #
    # Two layers, each covering something the other cannot reach:
    #
    #   1. Every [scriptblock] parameter of both orchestrators gets a poisoned default through
    #      $PSDefaultParameterValues. An explicit or splatted value still wins, so no existing
    #      test changes meaning; a forgotten one gets the poison instead of the real default. This
    #      is the only layer that covers the runners, whose real default is a child process that
    #      no in-process stub reaches - and the handoff from Invoke-LabCycle.ps1 to the real
    #      Remove-LabCycle.ps1, which passes no probes at all.
    #   2. Every Az command the orchestrators and LabCycle.psm1 name is shadowed by a global
    #      function. A function outranks a cmdlet, including when called from inside the module,
    #      which is where Test-LabCyclePreflight calls Get-AzKeyVault and Invoke-AzRestMethod with
    #      no parameter to override. None of the names is an alias today; an alias would outrank
    #      the function, which is why the first Describe checks resolution rather than assuming it.
    #
    # A poison RECORDS before it throws, because throwing is not enough: Remove-LabCycle.ps1 calls
    # the remover inside try/catch and reports the error as a failed sweep entry, so a test that
    # does not look at the exit code would stay green. The last Describe asserts the ledger empty.
    Import-Module (Join-Path (Join-Path $PSScriptRoot 'Support') 'LabCycleIsolation.psm1') -Force

    $script:PoisonLedger = [System.Collections.Generic.List[string]]::new()
    function Get-Poison {
        param([Parameter(Mandatory)][string]$Name)
        # Copied to locals so GetNewClosure captures them; a closure over the parameter itself
        # works too, but the analyzer cannot see the use and reports it unused.
        $ledger = $script:PoisonLedger
        $label  = $Name
        { $ledger.Add($label); throw "LabCycle.Tests reached '$label', a real default that talks to Azure or starts a lab script. Override it in the call." }.GetNewClosure()
    }

    function Measure-PoisonHit {
        <#
            Runs an action that is EXPECTED to reach a poison, and returns the names it reached.
            Removes them from the ledger again, so a deliberate hit here is not reported as an
            accidental one by the check at the end of the file.
        #>
        param([Parameter(Mandatory)][scriptblock]$Action)

        $before = $script:PoisonLedger.Count
        try { & $Action *> $null } catch { $null = $_ }
        $hits = @($script:PoisonLedger.GetRange($before, $script:PoisonLedger.Count - $before))
        $script:PoisonLedger.RemoveRange($before, $hits.Count)
        , $hits
    }

    # An Az getter as a default probe meets it, in place of the poison for one test (#290). A
    # failure is reported with Write-Error, as the real cmdlet does, so the probe's own
    # -ErrorAction decides whether it is seen. Put back by Restore-AzPoison, in an AfterEach.
    function Use-AzStub {
        param([Parameter(Mandatory)][string]$Name, [object[]]$Value = @(), [switch]$Fail)
        $items = $Value
        $failing = [bool]$Fail
        $stub = {
            [CmdletBinding()]
            param([Parameter(ValueFromRemainingArguments)]$Rest)
            $null = $Rest   # the probes pass -ResourceType and the like; none of them matters here
            if ($failing) {
                Write-Error -ErrorId 'AuthorizationFailed' -Message "The client 'fixture' does not have authorization to perform action 'read' over scope '/subscriptions/fixture-subscription'."
                return
            }
            $items
        }.GetNewClosure()
        Set-Item -LiteralPath "Function:\global:$Name" -Value $stub
    }
    function Restore-AzPoison {
        param([Parameter(Mandatory)][string[]]$Name)
        foreach ($one in $Name) { Set-Item -LiteralPath "Function:\global:$one" -Value (Get-Poison -Name $one) }
    }

    $orchestrators =@((Join-Path $script:ToolsDir 'Invoke-LabCycle.ps1'), (Join-Path $script:ToolsDir 'Remove-LabCycle.ps1'))

    # Layer 1. The developer's own global defaults are copied in first, so they still apply; the
    # copy lives in this file's scope and goes away with it.
    #
    # Each entry is a scriptblock that RETURNS the poison, not the poison itself. PowerShell
    # evaluates a scriptblock found in $PSDefaultParameterValues at bind time, for every parameter
    # the call left unbound, and binds the result. Registered bare, the poison fired on binding -
    # for SleepRunner on every engine call, although only a retry ever sleeps. Measured, not read.
    $defaults = @{}
    foreach ($key in @($global:PSDefaultParameterValues.Keys)) { $defaults[$key] = $global:PSDefaultParameterValues[$key] }
    $script:PoisonedParameters = @(Get-LabCycleScriptblockParameter -Path $orchestrators | ForEach-Object { $_.Key })
    foreach ($key in $script:PoisonedParameters) {
        $poison = Get-Poison -Name $key
        $defaults[$key] = { $poison }.GetNewClosure()
    }
    $script:PSDefaultParameterValues = $defaults

    # Layer 2. Global, because LabCycle.psm1 resolves commands from its own session state, which
    # sees the global scope and not this one. Removed in AfterAll; a module function this shadows
    # (Az.DataProtection exports functions) resolves again once the shadow is gone.
    $script:AzCommands = @(Get-LabCycleAzCommand -Path ($orchestrators + (Join-Path $script:ToolsDir 'LabCycle.psm1')))
    foreach ($name in $script:AzCommands) {
        Set-Item -LiteralPath "Function:\global:$name" -Value (Get-Poison -Name $name)
    }

    # Re-declared for the run phase. Pester 5 executes this file once to discover and again to run,
    # and a file-level variable set during discovery is not what an It body reads.
    $script:ExpectedOrder = @('1.2', '1.3', '2.1', '2.2', '2.3', '3.1', '3.2', '3.3', '3.4', '4.1', '4.2', '4.3', '4.4', '5.1', '5.2', '5.3')

    function Get-ScriptParameterName {
        <#
            Returns the parameter names a script declares. Read from the AST rather than by running
            Get-Help or dot-sourcing, because dot-sourcing a lab script executes it.
        #>
        param([string]$Path)

        $ast = [System.Management.Automation.Language.Parser]::ParseFile($Path, [ref]$null, [ref]$null)
        if (-not $ast.ParamBlock) { return @() }
        @($ast.ParamBlock.Parameters | ForEach-Object { $_.Name.VariablePath.UserPath })
    }

    function New-CallCounter {
        <#
            A counter a closure can actually increment.

            $count++ inside a .GetNewClosure() scriptblock does NOT update the captured variable:
            the assignment creates a local in the invocation's own scope, the closure's copy stays
            at its initial value, and a test asserting 'this never ran' then passes without having
            checked anything. Measured here, not assumed - three tests in this file passed that way
            before this helper existed. A hashtable is mutated rather than assigned, so it works.
        #>
        [System.Collections.Hashtable]@{ Count = 0 }
    }

    # A context the engine accepts, so tests that are not about the subscription guard do not have
    # to think about it.
    $script:GoodContext = { [pscustomobject]@{ Subscription = [pscustomobject]@{ Id = 'fixture-subscription'; Name = 'fixture' } } }

    # Every offline engine test writes here rather than into the repository. Asserted separately,
    # because a suite that quietly leaves state files in tools/ is one whose next run starts dirty.
    $script:Scratch = Join-Path ([System.IO.Path]::GetTempPath()) "labcycle-tests-$([guid]::NewGuid().ToString('N'))"
    New-Item -ItemType Directory -Path $script:Scratch -Force | Out-Null

    $script:InvokeCycle = Join-Path $script:ToolsDir 'Invoke-LabCycle.ps1'
    $script:RemoveCycle = Join-Path $script:ToolsDir 'Remove-LabCycle.ps1'

    # Snapshotted BEFORE any test runs, because the question at the end is 'did this suite create
    # one of these', not 'does one exist'. A working tree where somebody has legitimately run a
    # real cycle already holds a state file and a report - both gitignored - and a test that reads
    # the second question as the first fails on a perfectly good checkout. It did.
    $script:RunArtefacts = 'lab-cycle-logs', 'lab-cycle-report.md', '.lab-cycle-lock.json', '.lab-cycle-state.json'
    $script:ArtefactsBefore = @{}
    foreach ($name in $script:RunArtefacts) {
        $script:ArtefactsBefore[$name] = Test-Path -LiteralPath (Join-Path $script:ToolsDir $name)
    }

    # Paths every engine test redirects at, so nothing lands beside the real orchestrator.
    $script:OfflinePaths = @{
        LogDirectory = (Join-Path $script:Scratch 'logs')
        ReportPath   = (Join-Path $script:Scratch 'report.md')
        ResultsPath  = (Join-Path $script:Scratch 'results.jsonl')
        LockPath     = (Join-Path $script:Scratch 'lock.json')
        StatePath    = (Join-Path $script:Scratch 'state.json')
    }

    function New-FixtureManifest {
        <#
            Writes a manifest to the scratch directory and returns its path. Fixture graphs rather
            than the real manifest, so an engine test that wants a failure can have one without
            anything in the repository having to be broken.
        #>
        param([Parameter(Mandatory)][string]$Body, [string]$Name = "manifest-$([guid]::NewGuid().ToString('N')).psd1")

        $path = Join-Path $script:Scratch $Name
        Set-Content -LiteralPath $path -Value $Body
        $path
    }
}

AfterAll {
    if ($script:Scratch -and (Test-Path -LiteralPath $script:Scratch)) {
        Remove-Item -LiteralPath $script:Scratch -Recurse -Force -ErrorAction SilentlyContinue
    }
    # The Az shadows are global and would outlive the run in an in-process Invoke-Pester. Removed
    # WITHOUT the 'global:' qualifier: Remove-Item ignores it on the Function drive and removes
    # nothing, silently. Unqualified, it removes the nearest definition, which from here is the
    # shadow; a module function it hid (Az.DataProtection) resolves again afterwards. Measured.
    foreach ($name in @($script:AzCommands)) {
        Remove-Item -LiteralPath "Function:\$name" -ErrorAction SilentlyContinue
    }
}

# =============================================================================================
# Isolation - runs first, so a guard that failed to install is reported before anything relies
# on it (#152)
# =============================================================================================

Describe 'Isolation - the suite cannot reach Azure' {
    It 'shadows <Name>, which the orchestrators call, with a stub that records and throws' -ForEach $AzCommandCases {
        (Get-Command -Name $Name).CommandType | Should -Be 'Function' -Because 'an alias or a cmdlet here means the real Az command wins'

        # Resolved again from inside LabCycle.psm1, whose own calls see the global scope and not
        # this file's.
        $module = @(Get-Module -Name LabCycle)[0]
        (& $module { param($n) (Get-Command -Name $n).CommandType } $Name) | Should -Be 'Function'

        $hits = Measure-PoisonHit { & $Name }
        $hits | Should -Be @($Name)
    }

    It 'gives <Key> a poisoned default that fires on use, not on binding' -ForEach $PoisonedParameterCases {
        # What binding sees: the wrapper runs, records nothing, and hands back the poison.
        $bound = Measure-PoisonHit { $script:BoundDefault = & $PSDefaultParameterValues[$Key] }
        $bound | Should -BeNullOrEmpty -Because 'a default that fired on binding would fail every call that leaves the parameter unused'
        $script:BoundDefault | Should -BeOfType [scriptblock]

        # What the orchestrator gets if it calls that default.
        $used = Measure-PoisonHit { & $script:BoundDefault }
        $used | Should -Be @($Key)
    }

    It 'derives a surface that includes what the issue was about, so the cases above cannot pass by vacuity' {
        # Read from the run-phase copies: the -ForEach lists above are discovery-time state, and
        # an It body does not see them.
        $script:AzCommands | Should -Contain 'Remove-AzResourceGroup'
        $script:AzCommands | Should -Contain 'Get-AzContext'
        $script:AzCommands | Should -Contain 'Get-AzAccessToken'
        foreach ($key in 'Remove-LabCycle.ps1:ResourceGroupRemover', 'Remove-LabCycle.ps1:TeardownRunner',
                         'Remove-LabCycle.ps1:ContextProbe', 'Invoke-LabCycle.ps1:PhaseRunner',
                         'Invoke-LabCycle.ps1:PreflightRunner', 'Invoke-LabCycle.ps1:ContextProbe',
                         'Invoke-LabCycle.ps1:TokenProbe') {
            $script:PoisonedParameters | Should -Contain $key
        }
    }

    It 'a Remove-LabCycle.ps1 call that forgets -ResourceGroupRemover reaches the poison, not Remove-AzResourceGroup' {
        # The exact failure #152 describes. Remove-LabCycle.ps1 catches the remover's error and
        # reports it as a failed sweep entry, so this is also the proof that the ledger - not the
        # throw - is what makes the miss visible.
        $manifest = New-FixtureManifest -Body @'
@{
    Phases = @()
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @()
    ResidualSweep = @{ BackupResourceGroupPrefix = 'AzureBackupRG_'; AssertAbsent = @(); ResourceGroups = @('fixture-rg') }
    ToolingFloor = @{ AzCli = '2.75.0'; AzPowerShell = '7.5.0' }
}
'@
        $hits = Measure-PoisonHit {
            & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $manifest -Confirm:$false `
                -LogDirectory $script:OfflinePaths.LogDirectory -ResultsPath $script:OfflinePaths.ResultsPath `
                -ContextProbe $script:GoodContext -ToolingFloorRunner { @() } -TeardownRunner { 0 } `
                -BackupResourceGroupProbe { @() } -ResourceGroupProbe { 'still here' } -VaultProbe { $null } `
                -DiagnosticTargetProbe { @() } -DiagnosticSettingProbe { @() } -DiagnosticSettingRemover { 0 }
        }

        $hits | Should -Contain 'Remove-LabCycle.ps1:ResourceGroupRemover'
        $hits | Should -Not -Contain 'Remove-AzResourceGroup' -Because 'the parameter poison has to stop it before the Az layer is needed'
    }

    It 'an Invoke-LabCycle.ps1 call that forgets -SkipCleanup reaches the real teardown''s poisons, not Azure' {
        # The handoff passes the teardown no probes at all, so without the guard the real
        # Remove-LabCycle.ps1 would run on its real defaults.
        $manifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = 'a'; Lab = 'module-1-identities-governance/1.2-rbac'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
    )
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @()
    ResidualSweep = @{ BackupResourceGroupPrefix = 'AzureBackupRG_'; AssertAbsent = @(); ResourceGroups = @('fixture-rg') }
    ToolingFloor = @{ AzCli = '2.75.0'; AzPowerShell = '7.5.0' }
}
'@
        # Own lock and state paths: this run is expected to die half way, and a lock it leaves
        # behind must not be the one every other engine test checks.
        $paths = @{} + $script:OfflinePaths
        $paths.LockPath  = Join-Path $script:Scratch "lock-$([guid]::NewGuid().ToString('N')).json"
        $paths.StatePath = Join-Path $script:Scratch "state-$([guid]::NewGuid().ToString('N')).json"

        $hits = Measure-PoisonHit {
            & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $manifest `
                -PhaseRunner { 0 } -PreflightRunner { @() } -ContextProbe $script:GoodContext -Yes @paths
        }

        @($hits | Where-Object { $_ -like 'Remove-LabCycle.ps1:*' }).Count | Should -BeGreaterThan 0
        @($hits | Where-Object { $_ -like '*-Az*' }) | Should -BeNullOrEmpty
    }
}

# =============================================================================================
# Manifest integrity
# =============================================================================================

Describe 'Manifest - accounts for every parameter file in the repository' {
    It 'has at least one phase, so an empty manifest cannot pass the checks below by vacuity' {
        @($script:Manifest.Phases).Count | Should -BeGreaterThan 0
    }

    It 'names every .bicepparam in the repository exactly once, across Phases and CompileOnly' {
        $onDisk = @(
            Import-Module (Join-Path $PSScriptRoot 'Support/RepoFiles.psm1') -Force -Verbose:$false
            Get-RepoFile -Root $script:RepoRoot -Filter '*.bicepparam' |
                ForEach-Object { $_.FullName.Substring($script:RepoRoot.Length + 1).Replace([char]92, [char]47) }
        ) | Sort-Object

        $claimed = @(
            foreach ($phase in @($script:Manifest.Phases | Where-Object { $_.ParamFile })) { "$($phase.Lab)/$($phase.ParamFile)" }
            foreach ($entry in @($script:Manifest.CompileOnly)) { "$($entry.Lab)/$($entry.ParamFile)" }
        ) | Sort-Object

        # Compared both ways on purpose. A file on disk that the manifest does not name is coverage
        # nobody knows is missing; a file the manifest names that is not on disk is a phase that
        # will fail on a path.
        ($claimed | Where-Object { $_ -notin $onDisk }) | Should -BeNullOrEmpty -Because 'the manifest names a parameter file that does not exist'
        ($onDisk | Where-Object { $_ -notin $claimed }) | Should -BeNullOrEmpty -Because 'a parameter file exists that the manifest neither deploys nor records as compile-only'
    }

    It 'gives every CompileOnly entry a reason' {
        foreach ($entry in @($script:Manifest.CompileOnly)) {
            $entry.Reason | Should -Not -BeNullOrEmpty -Because "$($entry.Lab)/$($entry.ParamFile) is not deployed, and a count without a reason is not an explanation"
        }
    }

    It 'gives every phase a unique id' {
        $ids = @($script:Manifest.Phases | ForEach-Object { $_.Id })
        ($ids | Sort-Object -Unique).Count | Should -Be $ids.Count
    }
}

Describe 'Manifest - every path it names exists' {
    It "'<PhaseId>' names a lab directory that exists" -ForEach $PhasePathCases {
        Test-Path -LiteralPath $LabPath | Should -BeTrue
    }

    # A phase with a DeployScript and no Bicep (Lab 1.1, #527) has no parameter file to name.
    It "'<PhaseId>' names a parameter file that exists" -ForEach @($PhasePathCases | Where-Object { $_.ParamPath }) {
        Test-Path -LiteralPath $ParamPath | Should -BeTrue
    }
}

Describe 'Manifest - every argument is a real parameter of the script it is passed to' {
    It "'<PhaseId>' passes -<Parameter> to <Script>, which declares it" -ForEach $ArgumentCases {
        Test-Path -LiteralPath $Path | Should -BeTrue -Because "the manifest points at $Path"
        (Get-ScriptParameterName -Path $Path) | Should -Contain $Parameter
    }

    It "teardown of <Lab> passes -<Parameter>, which Remove-LabResource.ps1 declares" -ForEach $TeardownArgumentCases {
        Test-Path -LiteralPath $Path | Should -BeTrue
        (Get-ScriptParameterName -Path $Path) | Should -Contain $Parameter
    }

    It "-UniqueNames passes -<Parameter> to <Script> of <Lab>, which declares it" -ForEach $UniqueNameCases {
        Test-Path -LiteralPath $Path | Should -BeTrue
        (Get-ScriptParameterName -Path $Path) | Should -Contain $Parameter
    }
}

Describe 'Manifest - unique names (#438)' {
    It 'declares the names unique across Azure that labs 3.2-3.4 and 4.1 create, and the labs 4.2-5.3 that use them' {
        @($script:Manifest.UniqueNames | ForEach-Object { $_.Parameter } | Select-Object -Unique) |
            Should -Be @('KeyVaultName', 'AcrName', 'AppName', 'PlatformSaName', 'DevSaName', 'ProdSaName')
        # The three storage accounts are used by these labs and by no others; 5.1 finds its account
        # in the platform resource group and takes no name.
        $storage = @($script:Manifest.UniqueNames | Where-Object { $_.Parameter -like '*SaName' } | ForEach-Object { ($_.Lab -split '/')[1] -replace '^(\d\.\d).*', '$1' } | Select-Object -Unique)
        $storage | Should -Be @('4.1', '4.2', '4.3', '4.4', '5.2', '5.3')
    }

    It 'gives the storage account of every lab the key says it is' {
        # The key names the account, not the lab; the default is that account's name.
        $defaults = @{ PlatformSaName = 'platformskycraftswcsa'; DevSaName = 'devskycraftswcsa'; ProdSaName = 'prodskycraftswcsa' }
        foreach ($entry in @($script:Manifest.UniqueNames | Where-Object { $_.Parameter -like '*SaName' })) {
            $entry.Default | Should -Be $defaults[$entry.Parameter] -Because "$($entry.Parameter) of $($entry.Lab)"
        }
    }

    It 'runs the labs that take one -StorageAccountName on the environment the key names' {
        # ProdSaName reaches Labs 4.3 and 4.4 as -StorageAccountName, which is the prod account only
        # while their Deploy, Test and teardown run on prod (their default, and the cycle's).
        foreach ($lab in 'module-4-storage/4.3-azure-files', 'module-4-storage/4.4-storage-security') {
            $entry = @($script:Manifest.UniqueNames | Where-Object { $_.Lab -eq $lab })
            $entry.Count | Should -Be 1
            $entry[0].Parameter | Should -Be 'ProdSaName'
            $entry[0].ScriptParameter | Should -Be 'StorageAccountName'
            $phase = @($script:Manifest.Phases | Where-Object { $_.Lab -eq $lab })[0]
            $phase.Deploy.Keys | Should -Not -Contain 'Environment' -Because "$lab deploys its default, prod"
            $phase.Test.Keys | Should -Not -Contain 'Environment'
            $teardown = @($script:Manifest.Teardowns | Where-Object { $_.Lab -eq $lab })[0]
            $teardown.Invocations[0].Environment | Should -Be 'prod'
        }
    }

    It 'runs Lab 4.1 with -All, so the three names are all deployed' {
        $phase = @($script:Manifest.Phases | Where-Object { $_.Lab -eq 'module-4-storage/4.1-storage-accounts' })[0]
        $phase.Deploy.All | Should -BeTrue
        @($script:Manifest.Teardowns | Where-Object { $_.Lab -eq 'module-4-storage/4.1-storage-accounts' })[0].Invocations[0].Environment | Should -Be 'all'
    }

    It 'gives Lab 5.2''s PostDeploy script the production name and Lab 5.3''s Deploy the platform name' {
        $m52 = @($script:Manifest.UniqueNames | Where-Object { $_.Lab -like '*5.2-business-continuity' })
        $m52.Steps | Should -Be @('PostDeploy', 'Test', 'Remove')
        $m53 = @($script:Manifest.UniqueNames | Where-Object { $_.Lab -like '*5.3-network-monitoring' })
        $m53.Steps | Should -Be @('Deploy')
    }

    It 'passes the vault name to Lab 5.2 as well as Lab 3.2 (#366)' {
        $row = @($script:Manifest.UniqueNames | Where-Object { $_.Parameter -eq 'KeyVaultName' -and $_.Lab -like '*5.2-business-continuity' })
        $row.Count | Should -Be 1
        $row[0].Default | Should -Be 'dev-skycraft-swc-kv'
    }

    It 'gives each lab it names a live phase and exactly one teardown invocation' {
        # The value replaces the name in every invocation of the lab, so a second invocation for
        # another environment would get the dev name.
        foreach ($entry in @($script:Manifest.UniqueNames)) {
            @($script:LivePhases | Where-Object { $_.Lab -eq $entry.Lab }).Count | Should -Be 1 -Because "$($entry.Parameter) belongs to $($entry.Lab)"
            $teardown = @($script:Manifest.Teardowns | Where-Object { $_.Lab -eq $entry.Lab })
            @($teardown.Invocations).Count | Should -Be 1 -Because "$($entry.Lab) is torn down once, in dev"
        }
    }

    It 'names, as the vault default, the name lab 3.2''s dev soft-delete guard checks' {
        # Otherwise the guard keeps checking the default while the run deploys another name.
        $vault = $script:Manifest.UniqueNames | Where-Object { $_.Parameter -eq 'KeyVaultName' -and $_.Lab -like '*3.2-virtual-machines' }
        @($script:Manifest.SoftDeleteGuards | Where-Object { $_.Lab -eq $vault.Lab -and $_.Name -eq $vault.Default }).Count | Should -Be 1
    }
}

Describe 'Manifest - the dependency graph is sound' {
    It 'has no phase depending on an id that is not in the manifest' {
        $ids = @($script:Manifest.Phases | ForEach-Object { $_.Id })
        foreach ($phase in $script:Manifest.Phases) {
            foreach ($dependency in @($phase.DependsOn)) {
                $ids | Should -Contain $dependency -Because "phase $($phase.Id) depends on it"
            }
        }
    }

    It 'orders without throwing, which is what proves it acyclic' {
        { Get-PhaseOrder -Phases $script:LivePhases } | Should -Not -Throw
    }

    It 'produces exactly the order issue #73 states' {
        # The whole point of the declaration-order tie-break. If this fails, the cycle is running
        # an order nobody has verified live, whatever else still passes.
        @(Get-PhaseOrder -Phases $script:LivePhases) | Should -Be $script:ExpectedOrder
    }

    It 'places no phase before something it depends on' {
        $order = @(Get-PhaseOrder -Phases $script:LivePhases)
        $position = @{}
        for ($i = 0; $i -lt $order.Count; $i++) { $position[$order[$i]] = $i }

        foreach ($phase in $script:LivePhases) {
            foreach ($dependency in @($phase.DependsOn)) {
                $position[$dependency] | Should -BeLessThan $position[$phase.Id] -Because "$($phase.Id) depends on $dependency"
            }
        }
    }

    # Every edge a lab enforces with a hard gate ([ERROR] plus exit 1), from the sweep of all
    # sixteen Deploy-Bicep.ps1 preflights and the PostDeploy scripts. A gate missing from the graph
    # does not break a full cycle - the order happens to satisfy it - but when the prerequisite
    # fails, the dependent phase runs anyway and dies on a resource name instead of being skipped
    # (#166). Asked of Get-DependentPhase, the function the orchestrator skips by, so an edge
    # reached through another phase (3.2 reaches 2.1 through 2.3) counts, exactly as it does live.
    It "skips <Lab> when <Dependency>, which its gate needs, fails to deploy" -ForEach @(
        @{ Lab = '3.2'; Dependency = '2.1' }   # dev resource group and VNet
        @{ Lab = '3.2'; Dependency = '2.3' }   # load balancer 'dev-skycraft-swc-lb' (or 3.1)
        @{ Lab = '3.2'; Dependency = '2.2' }   # dev ASGs the VM NICs join (#353)
        @{ Lab = '5.1'; Dependency = '3.2' }
        @{ Lab = '5.1'; Dependency = '4.1' }
        @{ Lab = '5.2'; Dependency = '4.1' }   # PostDeploy New-LabBlobBackup.ps1
        @{ Lab = '5.2'; Dependency = '5.1' }
        @{ Lab = '5.3'; Dependency = '2.1' }
        @{ Lab = '5.3'; Dependency = '3.2' }
        @{ Lab = '5.3'; Dependency = '4.1' }
        @{ Lab = '5.3'; Dependency = '5.1' }
    ) {
        @(Get-DependentPhase -Phases $script:LivePhases -Id $Dependency) | Should -Contain $Lab -Because "lab $Lab exits 1 without what $Dependency creates"
    }
}

Describe 'Manifest - teardown covers what the cycle deploys' {
    It 'has a teardown entry for every lab that has a live phase' {
        $deployedLabs = @($script:LivePhases | ForEach-Object { $_.Lab } | Sort-Object -Unique)
        $tornDown     = @($script:Manifest.Teardowns | ForEach-Object { $_.Lab } | Sort-Object -Unique)

        ($deployedLabs | Where-Object { $_ -notin $tornDown }) | Should -BeNullOrEmpty -Because 'a lab the cycle deploys and never removes is what accumulates into the next run''s preflight failure'
    }

    It 'has exactly one teardown entry per lab, never one per phase' {
        $labs = @($script:Manifest.Teardowns | ForEach-Object { $_.Lab })
        ($labs | Sort-Object -Unique).Count | Should -Be $labs.Count -Because 'a second entry for one lab runs its teardown twice, and the second run deletes nothing under $ErrorActionPreference = ''Stop'''
    }

    It 'tears lab 1.3 down first, because it owns the locks' {
        # Not cosmetic ordering. A CanNotDelete lock left in place turns every delete below it into
        # a failure that reads like a permissions problem.
        $script:Manifest.Teardowns[0].Lab | Should -Be 'module-1-identities-governance/1.3-governance'
    }

    It 'gives lab 3.3 a teardown limit above the 20 minutes that killed it' {
        # Set from a measured failure rather than from caution: on 2026-08-30 the Container Apps
        # Environment delete was still running when the old 20-minute limit killed it, and that
        # was the single teardown failure in an otherwise clean cycle. A teardown that reports a
        # failure on every clean run teaches its operator to discount failures.
        $containers = $script:Manifest.Teardowns | Where-Object { $_.Lab -eq 'module-3-compute/3.3-containers' }
        $containers.TimeoutMs | Should -BeGreaterThan 1200000
    }

    It 'gives lab 5.1 a phase limit above the longest wait of its validator' {
        # Test-Lab.ps1 waits up to -NewWorkspaceWaitMinutes (45) for the Heartbeat table and then up
        # to -HeartbeatWaitMinutes (10) for a row where the install time is unreadable (#369).
        $phase = $script:LivePhases | Where-Object { $_.Id -eq '5.1' }
        $phase.TimeoutMs | Should -BeGreaterThan ((45 + 10) * 60 * 1000)
    }

    It 'tears the remaining labs down in the reverse of the deploy order' {
        $deployOrder = @(Get-PhaseOrder -Phases $script:LivePhases | ForEach-Object {
            ($script:LivePhases | Where-Object { $_.Id -eq $_ }) })

        $byId = @{}
        foreach ($phase in $script:LivePhases) { $byId[$phase.Id] = $phase.Lab }
        $labsInDeployOrder = @(Get-PhaseOrder -Phases $script:LivePhases | ForEach-Object { $byId[$_] })

        $locks    = 'module-1-identities-governance/1.3-governance'
        $expected = @($labsInDeployOrder | Where-Object { $_ -ne $locks })
        [array]::Reverse($expected)

        $actual = @($script:Manifest.Teardowns | Where-Object { -not $_.OnlyWhenNamed } | ForEach-Object { $_.Lab } | Where-Object { $_ -ne $locks })
        $actual | Should -Be $expected
    }
}

Describe 'Manifest - long steps the cycle does not need are skipped, and limits cover the validators (#543)' {
    BeforeAll {
        # Static read of a script's param defaults, no Azure: parameter name -> default as text.
        function Get-ScriptParameterDefault {
            param([string]$Path)
            $ast = [System.Management.Automation.Language.Parser]::ParseFile($Path, [ref]$null, [ref]$null)
            $defaults = @{}
            if ($ast.ParamBlock) {
                foreach ($p in $ast.ParamBlock.Parameters) {
                    if ($p.DefaultValue) { $defaults[$p.Name.VariablePath.UserPath] = $p.DefaultValue.Extent.Text }
                }
            }
            $defaults
        }
    }

    It 'passes -SkipEncryption to Lab 3.2, which the cycle does not need encrypted (about 2 hours)' {
        $phase = $script:LivePhases | Where-Object { $_.Id -eq '3.2' }
        $phase.Deploy.SkipEncryption | Should -BeTrue
        $phase.Deploy.VmSize | Should -Be 'Standard_D2als_v6' -Because 'the test subscription has no Bsv2 or Basv2 cores in Sweden Central (#726)'
        $phase.TimeoutMs | Should -BeLessThan 14400000 -Because 'the 4 hour limit was for the encryption'
        $phase.TimeoutMs | Should -BeGreaterThan (10 * 60 * 1000)
    }

    It 'passes -SkipSiteRecovery to both the deploy and the validator of Lab 5.2' {
        $phase = $script:LivePhases | Where-Object { $_.Id -eq '5.2' }
        $phase.Deploy.SkipSiteRecovery | Should -BeTrue
        $phase.Test.SkipSiteRecovery | Should -BeTrue -Because 'without it the validator fails the three replication checks'
        $phase.TimeoutMs | Should -BeLessThan 5400000 -Because 'the 90 minute limit was for the replication wait'
    }

    It 'declares -SkipSiteRecovery on the Lab 5.2 validator and prints the skipped checks as [SKIP]' {
        $path = Join-Path $script:RepoRoot 'module-5-monitoring-maintenance/5.2-business-continuity/scripts/Test-Lab.ps1'
        (Get-ScriptParameterName -Path $path) | Should -Contain 'SkipSiteRecovery'
        (Get-Content -Raw -LiteralPath $path) | Should -Match '\[SKIP\]'
    }

    It 'gives every phase a limit at least as long as the longest wait its validator defaults to' {
        $bad = foreach ($phase in $script:LivePhases) {
            $path = Join-Path (Join-Path (Join-Path $script:RepoRoot $phase.Lab) 'scripts') 'Test-Lab.ps1'
            $waits = foreach ($entry in (Get-ScriptParameterDefault -Path $path).GetEnumerator()) {
                if ($entry.Key -like '*Minutes' -and $entry.Value -match '^\d+$') { [int]$entry.Value }
            }
            $longest = if ($waits) { ($waits | Measure-Object -Maximum).Maximum } else { 0 }
            if ($phase.TimeoutMs -lt $longest * 60 * 1000) { "$($phase.Id): TimeoutMs $($phase.TimeoutMs) < $longest minutes" }
        }
        @($bad) | Should -BeNullOrEmpty
    }

    It 'gives Lab 5.1 room for the 90 minute agent wait plus its deploy' {
        $phase = $script:LivePhases | Where-Object { $_.Id -eq '5.1' }
        $phase.TimeoutMs | Should -BeGreaterThan ((90 + 15) * 60 * 1000)
    }

    It 'lists the checks the cycle does not run in the manifest' {
        $names = @($script:Manifest.NotRun | ForEach-Object { $_.Name })
        ($names -match 'Lab 1\.1').Count | Should -BeGreaterThan 0
        ($names -match 'role assignment').Count | Should -BeGreaterThan 0
        @($script:Manifest.NotRun | Where-Object { -not $_.Reason }) | Should -BeNullOrEmpty
    }

    It 'prints a Not run section in the report, and says None when nothing was skipped' {
        $file = Join-Path $script:Scratch "notrun-$([guid]::NewGuid().ToString('N')).md"
        Write-LabCycleReport -Path $file -SubscriptionId 'fixture' -NotRun @(@{ Name = 'Lab 1.1 identities'; Reason = 'not a phase' })
        $text = Get-Content -Raw -LiteralPath $file
        $text | Should -Match '## Not run'
        $text | Should -Match 'Lab 1\.1 identities - not a phase'

        Write-LabCycleReport -Path $file -SubscriptionId 'fixture'
        (Get-Content -Raw -LiteralPath $file) | Should -Match '(?s)## Not run\s+None\.'
    }

    It 'carries the manifest''s Not run list into the cycle report' {
        $paths = @{} + $script:OfflinePaths
        $paths.ReportPath = Join-Path $script:Scratch "report-$([guid]::NewGuid().ToString('N')).md"
        $manifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = 'a'; Lab = 'module-1-identities-governance/1.2-rbac'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
    )
    NotRun = @(
        @{ Name = 'fixture check'; Reason = 'fixture reason' }
        @{ Name = 'bound check'; Reason = 'bound reason'; Phase = 'a' }
        @{ Name = 'other phase check'; Reason = 'other reason'; Phase = 'zzz' }
    )
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @()
    ResidualSweep = @{ BackupResourceGroupPrefix = 'AzureBackupRG_'; AssertAbsent = @(); ResourceGroups = @('fixture-rg') }
    ToolingFloor = @{ AzCli = '2.75.0'; AzPowerShell = '7.5.0' }
}
'@
        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $manifest `
            -PhaseRunner { 0 } -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @paths | Out-Null
        $text = Get-Content -Raw -LiteralPath $paths.ReportPath
        $text | Should -Match 'fixture check - fixture reason'
        $text | Should -Match 'bound check - bound reason'
        $text | Should -Not -Match 'other phase check'
    }

    It 'names a check the validator skipped under Not run, and does not count it as proven (#530, #550)' {
        $paths = @{} + $script:OfflinePaths
        $paths.ReportPath = Join-Path $script:Scratch "report-$([guid]::NewGuid().ToString('N')).md"
        $manifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = 'a'; Lab = 'module-1-identities-governance/1.2-rbac'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
    )
    NotRun = @()
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @()
    ResidualSweep = @{ BackupResourceGroupPrefix = 'AzureBackupRG_'; AssertAbsent = @(); ResourceGroups = @('fixture-rg') }
    ToolingFloor = @{ AzCli = '2.75.0'; AzPowerShell = '7.5.0' }
}
'@
        $runner = { [pscustomobject]@{ ExitCode = 0; TimedOut = $false; Output = "  Testing: Heartbeat query... SKIPPED (no Log Analytics token)`n  [PASS] other`n" } }
        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $manifest `
            -PhaseRunner $runner -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @paths | Out-Null
        $text = Get-Content -Raw -LiteralPath $paths.ReportPath
        $text | Should -Match 'a check: Heartbeat query - skipped, not proven: no Log Analytics token'
    }

    It 'lists nothing under Not run for a validator that skipped nothing' {
        $paths = @{} + $script:OfflinePaths
        $paths.ReportPath = Join-Path $script:Scratch "report-$([guid]::NewGuid().ToString('N')).md"
        $manifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = 'a'; Lab = 'module-1-identities-governance/1.2-rbac'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
    )
    NotRun = @()
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @()
    ResidualSweep = @{ BackupResourceGroupPrefix = 'AzureBackupRG_'; AssertAbsent = @(); ResourceGroups = @('fixture-rg') }
    ToolingFloor = @{ AzCli = '2.75.0'; AzPowerShell = '7.5.0' }
}
'@
        $runner = { [pscustomobject]@{ ExitCode = 0; TimedOut = $false; Output = "  [PASS] one`n  Testing: x... PASS`n" } }
        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $manifest `
            -PhaseRunner $runner -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @paths | Out-Null
        (Get-Content -Raw -LiteralPath $paths.ReportPath) | Should -Match '(?s)## Not run\s+None\.'
    }
}

Describe 'Manifest - the soft-delete guards name resources the labs really create' {
    It 'finds each guard''s needle somewhere in the lab it is attributed to' {
        foreach ($guard in @($script:Manifest.SoftDeleteGuards)) {
            $labPath = Join-Path $script:RepoRoot $guard.Lab
            $hit = @(Get-ChildItem -Path $labPath -Recurse -File -Include '*.ps1', '*.bicep', '*.bicepparam' -ErrorAction SilentlyContinue |
                Select-String -SimpleMatch -Pattern $guard.Needle -List)
            $hit | Should -Not -BeNullOrEmpty -Because "guard '$($guard.Name)' claims lab $($guard.Lab) creates it, and nothing in that lab mentions '$($guard.Needle)'"
        }
    }
}

Describe 'Manifest - what the cycle deletes, and what it only checks' {
    It 'knows the AzureBackupRG_ prefix, which it uses to check rather than to delete' {
        # Lab 5.2's own Remove-LabResource.ps1 owns that removal (#111 for #105) and filters by
        # ownership, which matters because the group is shared. This prefix drives an assertion.
        $script:Manifest.ResidualSweep.BackupResourceGroupPrefix | Should -Be 'AzureBackupRG_'
    }

    It 'lists only the lab resource groups as things to delete' {
        # The blast radius, asserted. Anything else appearing here is a resource group this cycle
        # would start deleting, and that is worth noticing in review rather than in production.
        # The fourth is lab 5.2's own instant-restore snapshot group (#184): SkyCraft creates it
        # and the backup policy names it, so - unlike AzureBackupRG_* - nothing else lives there.
        @($script:Manifest.ResidualSweep.ResourceGroups) | Should -Be @(
            'dev-skycraft-swc-rg'
            'prod-skycraft-swc-rg'
            'platform-skycraft-swc-rg'
            'platform-skycraft-swc-rpc1-rg'
        )
    }

    It 'never lists NetworkWatcherRG among the resource groups it deletes' {
        # Deleting it would take Network Watcher out for every other workload in the subscription.
        # Lab 5.3's own teardown removes this repository's children from inside it, which is the
        # correct scope.
        @($script:Manifest.ResidualSweep.ResourceGroups) | Should -Not -Contain 'NetworkWatcherRG'
    }

    It 'asserts both vaults absent rather than recording either as expected residue' {
        $kinds = @($script:Manifest.ResidualSweep.AssertAbsent | ForEach-Object { $_.Kind })
        $kinds | Should -Contain 'RecoveryServicesVault'
        $kinds | Should -Contain 'DataProtectionBackupVault'
    }

    It 'records a tooling floor for both az CLI and Az PowerShell' {
        $script:Manifest.ToolingFloor.AzCli | Should -Be '2.75.0'
        $script:Manifest.ToolingFloor.AzPowerShell | Should -Be '7.5.0'
    }
}

Describe 'Manifest - the one lab that still needs a canned answer, and only that one' {
    It 'feeds stdin to lab 2.2 and to nothing else' {
        # 3.2, 5.1, 5.2 and 5.3 all grew a real -Force. The moment 2.2 does too, this test is what
        # says the workaround can go.
        # '$null -ne' rather than plain truthiness: lab 2.2's answers are @(''), a one-element array
        # holding an empty string, and PowerShell unwraps a single-element array before testing it -
        # so `if ($_.StdinAnswers)` is FALSE for exactly the phase this is looking for.
        $withStdin = @($script:Manifest.Phases | Where-Object { $null -ne $_.StdinAnswers } | ForEach-Object { $_.Id })
        $withStdin | Should -Be @('2.2')
    }

    It 'answers the Bastion prompt with the default, which is no' {
        $bastion = $script:Manifest.Phases | Where-Object { $_.Id -eq '2.2' }
        @($bastion.StdinAnswers)[0] | Should -Be '' -Because 'Bastion is the one resource here with a standing hourly cost, and an unattended cycle must not start it'
    }

    It 'passes -Force to every deploy script that declares one and is reached unattended' {
        foreach ($id in '3.2', '5.1', '5.2', '5.3') {
            $phase = $script:Manifest.Phases | Where-Object { $_.Id -eq $id }
            $phase.Deploy.Force | Should -BeTrue -Because "$id prompts without it, and a prompt in an unattended chain is a phase that never runs"
        }
    }
}

# =============================================================================================
# Engine
# =============================================================================================

Describe 'Phase ordering - pure logic, against fixture graphs' {
    It 'returns the declared order when nothing constrains it' {
        $phases = @(
            @{ Id = 'c'; DependsOn = @() }
            @{ Id = 'a'; DependsOn = @() }
            @{ Id = 'b'; DependsOn = @() }
        )
        @(Get-PhaseOrder -Phases $phases) | Should -Be @('c', 'a', 'b')
    }

    It 'puts a dependency first even when it was declared last' {
        $phases = @(
            @{ Id = 'child';  DependsOn = @('parent') }
            @{ Id = 'parent'; DependsOn = @() }
        )
        @(Get-PhaseOrder -Phases $phases) | Should -Be @('parent', 'child')
    }

    It 'lets a phase unblocked mid-walk take its declared place' {
        # The exact shape that made the batch-emitting version produce the wrong order: once 'a' is
        # placed, 'b' and 'z' both become ready, and 'b' must come first because it was declared
        # first - not merely be in the same batch as 'z'.
        $phases = @(
            @{ Id = 'a'; DependsOn = @() }
            @{ Id = 'b'; DependsOn = @('a') }
            @{ Id = 'z'; DependsOn = @() }
        )
        @(Get-PhaseOrder -Phases $phases) | Should -Be @('a', 'b', 'z')
    }

    It 'throws on a cycle, naming the phases that cannot be ordered' {
        $phases = @(
            @{ Id = 'x'; DependsOn = @('y') }
            @{ Id = 'y'; DependsOn = @('x') }
        )
        { Get-PhaseOrder -Phases $phases } | Should -Throw -ExpectedMessage '*x, y*'
    }

    It 'ignores a dependency on an id outside the set, which is what makes -Labs work' {
        $phases = @(@{ Id = '5.2'; DependsOn = @('5.1') })
        @(Get-PhaseOrder -Phases $phases) | Should -Be @('5.2')
    }

    It 'returns nothing for an empty set rather than throwing' {
        @(Get-PhaseOrder -Phases @()).Count | Should -Be 0
    }
}

Describe 'Dependent phases - what a failure takes down with it' {
    BeforeAll {
        $script:Diamond = @(
            @{ Id = 'root';  DependsOn = @() }
            @{ Id = 'left';  DependsOn = @('root') }
            @{ Id = 'right'; DependsOn = @('root') }
            @{ Id = 'join';  DependsOn = @('left', 'right') }
            @{ Id = 'alone'; DependsOn = @() }
        )
    }

    It 'is transitive' {
        @(Get-DependentPhase -Phases $script:Diamond -Id 'root' | Sort-Object) | Should -Be @('join', 'left', 'right')
    }

    It 'leaves an independent branch alone' {
        @(Get-DependentPhase -Phases $script:Diamond -Id 'root') | Should -Not -Contain 'alone'
    }

    It 'walks a diamond once rather than twice' {
        @(Get-DependentPhase -Phases $script:Diamond -Id 'root').Count | Should -Be 3
    }
}

Describe 'Failure classifier - retryable only when the platform asked us to wait' {
    It 'retries <Signal>' -ForEach @(
        @{ Signal = 'SkuNotAvailable' }
        @{ Signal = 'AllocationFailed' }
        @{ Signal = 'TooManyRequests' }
    ) {
        (Get-LabCycleFailureClass -Text "Deployment failed: $Signal in swedencentral").Retryable | Should -BeTrue
    }

    It 'reads Azure''s own Retry-After when it named one' {
        $text = "TooManyRequests`nRetry-After: 90`n"
        (Get-LabCycleFailureClass -Text $text).RetryAfterSeconds | Should -Be 90
    }

    It 'does not retry an assertion failure' {
        (Get-LabCycleFailureClass -Text '[FAIL] expected 3 subnets, found 2').Retryable | Should -BeFalse
    }

    It 'does not retry a policy denial' {
        (Get-LabCycleFailureClass -Text 'RequestDisallowedByPolicy: Enforce-Project-Tag').Retryable | Should -BeFalse
    }

    It 'never retries a timeout, whatever its output happened to contain' {
        # A killed phase says nothing about whether another attempt would finish inside the same
        # limit. The fix is a longer limit, not another forty minutes learning the same thing.
        (Get-LabCycleFailureClass -Text 'TooManyRequests' -TimedOut).Retryable | Should -BeFalse
    }

    It 'does not read a bare 429 out of an unrelated identifier' {
        (Get-LabCycleFailureClass -Text 'resource sku429x not found').Retryable | Should -BeFalse
    }

    It 'returns a definite answer for empty output rather than throwing' {
        (Get-LabCycleFailureClass -Text '').Retryable | Should -BeFalse
    }
}

Describe 'Version comparison - the teardown''s floor' {
    It '<Observed> against <Minimum> is <Expected>' -ForEach @(
        @{ Observed = '2.86.0';  Minimum = '2.75.0'; Expected = $true }
        @{ Observed = '2.75.0';  Minimum = '2.75.0'; Expected = $true }
        @{ Observed = '2.74.9';  Minimum = '2.75.0'; Expected = $false }
        @{ Observed = '14.0.0';  Minimum = '7.5.0';  Expected = $true }
        @{ Observed = '7.5';     Minimum = '7.5.0';  Expected = $true }
        @{ Observed = '2.86.0-preview'; Minimum = '2.75.0'; Expected = $true }
        @{ Observed = '';        Minimum = '2.75.0'; Expected = $false }
        @{ Observed = 'unknown'; Minimum = '2.75.0'; Expected = $false }
    ) {
        Compare-LabCycleVersion -Observed $Observed -Minimum $Minimum | Should -Be $Expected
    }

    It 'treats an unreadable version as not meeting the floor, never as fine' {
        # The direction a version gate must not fail in: a caller that cannot read a version has
        # not established anything.
        Compare-LabCycleVersion -Observed $null -Minimum '2.75.0' | Should -BeFalse
    }
}

Describe 'Tooling floor - what the teardown refuses to start without' {
    It 'passes when both tools are new enough' {
        $checks = Test-LabCycleToolingFloor -MinimumAzCli '2.75.0' -MinimumAzPowerShell '7.5.0' `
            -AzCliVersionProbe { '2.86.0' } -AzPowerShellVersionProbe { '14.0.0' }
        @($checks | Where-Object { -not $_.Ok }) | Should -BeNullOrEmpty
    }

    It 'fails on an old az CLI, and says why it matters' {
        $checks = Test-LabCycleToolingFloor -MinimumAzCli '2.75.0' -MinimumAzPowerShell '7.5.0' `
            -AzCliVersionProbe { '2.60.0' } -AzPowerShellVersionProbe { '14.0.0' }
        $failed = @($checks | Where-Object { -not $_.Ok })
        $failed.Count | Should -Be 1
        $failed[0].Detail | Should -Match 'soft-deleted'
    }

    It 'fails on old Az PowerShell' {
        $checks = Test-LabCycleToolingFloor -MinimumAzCli '2.75.0' -MinimumAzPowerShell '7.5.0' `
            -AzCliVersionProbe { '2.86.0' } -AzPowerShellVersionProbe { '6.0.0' }
        @($checks | Where-Object { -not $_.Ok }).Count | Should -Be 1
    }

    It 'reports both when both are old, rather than stopping at the first' {
        $checks = Test-LabCycleToolingFloor -MinimumAzCli '2.75.0' -MinimumAzPowerShell '7.5.0' `
            -AzCliVersionProbe { '1.0.0' } -AzPowerShellVersionProbe { '1.0.0' }
        @($checks | Where-Object { -not $_.Ok }).Count | Should -Be 2
    }

    It 'fails when a tool is absent rather than treating absence as satisfied' {
        $checks = Test-LabCycleToolingFloor -MinimumAzCli '2.75.0' -MinimumAzPowerShell '7.5.0' `
            -AzCliVersionProbe { $null } -AzPowerShellVersionProbe { '14.0.0' }
        @($checks | Where-Object { -not $_.Ok })[0].Detail | Should -Match 'not found'
    }
}

Describe 'Results file - append-only, one JSON object per line' {
    BeforeEach {
        $script:ResultsFile = Join-Path $script:Scratch "results-$([guid]::NewGuid().ToString('N')).jsonl"
    }

    It 'writes one line per record' {
        Write-LabCycleResultLine -Path $script:ResultsFile -Record @{ Id = '1.2'; Status = 'Succeeded' }
        Write-LabCycleResultLine -Path $script:ResultsFile -Record @{ Id = '1.3'; Status = 'Failed' }

        @(Get-Content -LiteralPath $script:ResultsFile).Count | Should -Be 2
    }

    It 'writes lines that each parse as JSON on their own' {
        # The property that makes a partial file useful: a run killed mid-write costs the last
        # line, not the file.
        Write-LabCycleResultLine -Path $script:ResultsFile -Record @{ Id = '2.1'; Nested = @{ Deep = 'value' } }
        foreach ($line in Get-Content -LiteralPath $script:ResultsFile) {
            { $line | ConvertFrom-Json } | Should -Not -Throw
        }
    }

    It 'appends rather than rewriting' {
        Write-LabCycleResultLine -Path $script:ResultsFile -Record @{ Id = 'first' }
        Write-LabCycleResultLine -Path $script:ResultsFile -Record @{ Id = 'second' }
        (Get-Content -LiteralPath $script:ResultsFile)[0] | Should -Match 'first'
    }

    It 'creates the directory it was pointed at' {
        $nested = Join-Path $script:Scratch "nested-$([guid]::NewGuid().ToString('N'))/results.jsonl"
        Write-LabCycleResultLine -Path $nested -Record @{ Id = 'x' }
        Test-Path -LiteralPath $nested | Should -BeTrue
    }

    It 'writes nothing under -WhatIf' {
        $path = Join-Path $script:Scratch "whatif-$([guid]::NewGuid().ToString('N')).jsonl"
        Write-LabCycleResultLine -Path $path -Record @{ Id = 'x' } -WhatIf
        Test-Path -LiteralPath $path | Should -BeFalse
    }
}

Describe 'Report - says what the run cannot claim, as well as what it did' {
    BeforeEach {
        $script:ReportFile = Join-Path $script:Scratch "report-$([guid]::NewGuid().ToString('N')).md"
    }

    It 'renders a passing assertion set as evidence rather than as a bare count' {
        Write-LabCycleReport -Path $script:ReportFile -SubscriptionId 'fixture' `
            -Assertions @(
                @{ Name = 'RecoveryServicesVault absent'; Ok = $true; Detail = 'platform-skycraft-swc-rsv is gone' }
                @{ Name = 'no SkyCraft restore point collection left'; Ok = $true; Detail = 'none' }
            )

        $text = Get-Content -Raw -LiteralPath $script:ReportFile
        $text | Should -Match '## Teardown assertions'
        $text | Should -Match 'All 2 passed'
        $text | Should -Match 'platform-skycraft-swc-rsv is gone'
    }

    It 'makes a failed assertion impossible to skim past' {
        # The whole reason this section exists: every delete can report success while the
        # subscription disagrees, and that is not residue.
        Write-LabCycleReport -Path $script:ReportFile -SubscriptionId 'fixture' `
            -Assertions @(
                @{ Name = 'RecoveryServicesVault absent'; Ok = $false; Detail = 'it is still there' }
                @{ Name = 'no SkyCraft restore point collection left'; Ok = $true; Detail = 'none' }
            )

        $text = Get-Content -Raw -LiteralPath $script:ReportFile
        $text | Should -Match '\*\*1 of 2 FAILED'
        $text | Should -Match '\*\*FAIL\*\* - RecoveryServicesVault absent'
    }

    It 'says nothing was checked rather than implying everything passed' {
        # A partial teardown asserts nothing. An empty section that read 'All 0 passed' would be
        # a clean bill of health for a check that never ran.
        Write-LabCycleReport -Path $script:ReportFile -SubscriptionId 'fixture' -Assertions @()

        (Get-Content -Raw -LiteralPath $script:ReportFile) | Should -Match 'Not checked'
    }

    It 'calls a teardown timeout a timeout rather than printing a bare exit 124' {
        # 124 is the runner's sentinel. 'Still running when we stopped waiting' and 'the delete
        # failed' send someone to different places - a longer TimeoutMs, or Azure.
        Write-LabCycleReport -Path $script:ReportFile -SubscriptionId 'fixture' `
            -Teardowns @(@{ Lab = 'module-3-compute/3.3-containers'; Status = 'Failed'; ExitCode = 124 })

        (Get-Content -Raw -LiteralPath $script:ReportFile) | Should -Match 'timed out'
    }

    It 'writes nothing under -WhatIf' {
        Write-LabCycleReport -Path $script:ReportFile -SubscriptionId 'fixture' -WhatIf
        Test-Path -LiteralPath $script:ReportFile | Should -BeFalse
    }
}

Describe 'RBAC matcher - only ''*'' is a wildcard, and it spans ''/''' {
    It 'grants through a bare wildcard' {
        Test-LabCycleActionAllowed -Permissions @(@{ actions = @('*'); notActions = @() }) -Action 'Microsoft.Resources/deployments/write' | Should -BeTrue
    }

    It 'grants through a wildcard that spans a slash' {
        Test-LabCycleActionAllowed -Permissions @(@{ actions = @('*/write'); notActions = @() }) -Action 'Microsoft.Resources/deployments/write' | Should -BeTrue
    }

    It 'refuses a read-only principal' {
        Test-LabCycleActionAllowed -Permissions @(@{ actions = @('*/read'); notActions = @() }) -Action 'Microsoft.Resources/deployments/write' | Should -BeFalse
    }

    It 'honours notActions on the same entry' {
        Test-LabCycleActionAllowed -Permissions @(@{ actions = @('*'); notActions = @('Microsoft.Resources/deployments/write') }) -Action 'Microsoft.Resources/deployments/write' | Should -BeFalse
    }

    It 'matches case-insensitively, so a differently-cased notActions still denies' {
        Test-LabCycleActionAllowed -Permissions @(@{ actions = @('*'); notActions = @('MICROSOFT.RESOURCES/*/WRITE') }) -Action 'Microsoft.Resources/deployments/write' | Should -BeFalse
    }

    It 'refuses when no entry grants anything' {
        Test-LabCycleActionAllowed -Permissions @() -Action 'Microsoft.Resources/deployments/write' | Should -BeFalse
    }
}

Describe 'Subscription guard - compares ids, never names' {
    It 'accepts the subscription the run was given' {
        (Test-LabCycleSubscription -SubscriptionId 'fixture-subscription' -ContextProbe $script:GoodContext).Ok | Should -BeTrue
    }

    It 'refuses a different subscription that shares a display name' {
        $other = { [pscustomobject]@{ Subscription = [pscustomobject]@{ Id = 'someone-elses'; Name = 'fixture' } } }
        (Test-LabCycleSubscription -SubscriptionId 'fixture-subscription' -ContextProbe $other).Ok | Should -BeFalse
    }

    It 'refuses when there is no context at all' {
        (Test-LabCycleSubscription -SubscriptionId 'fixture-subscription' -ContextProbe { $null }).Ok | Should -BeFalse
    }
}

# =============================================================================================
# Orchestrator, driven offline through the injected runner
# =============================================================================================

Describe 'Engine - runs phases in order and reports what happened' {
    BeforeAll {
        $script:ChainManifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = 'first';  Lab = 'module-1-identities-governance/1.2-rbac'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @();         TimeoutMs = 1000; Excluded = $null }
        @{ Id = 'second'; Lab = 'module-1-identities-governance/1.3-governance'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @('first'); TimeoutMs = 1000; Excluded = $null }
        @{ Id = 'other';  Lab = 'module-2-networking/2.1-virtual-networks'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @();         TimeoutMs = 1000; Excluded = $null }
    )
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @()
}
'@
    }

    It 'runs them in the manifest''s order' {
        $seen = [System.Collections.Generic.List[string]]::new()
        $runner = { param($Invocation) if ($Invocation.Kind -eq 'Deploy') { $seen.Add($Invocation.Phase.Id) }; 0 }.GetNewClosure()

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:ChainManifest `
            -PhaseRunner $runner -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @script:OfflinePaths | Out-Null

        @($seen) | Should -Be @('first', 'second', 'other')
    }

    It 'exits 0 when every phase succeeded' {
        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:ChainManifest `
            -PhaseRunner { 0 } -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @script:OfflinePaths | Out-Null
        $LASTEXITCODE | Should -Be 0
    }

    It 'skips what depends on a failure, and nothing else' {
        $result = & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:ChainManifest `
            -PhaseRunner { param($Invocation) if ($Invocation.Phase.Id -eq 'first') { 1 } else { 0 } } `
            -PreflightRunner { @() } -ContextProbe $script:GoodContext -Yes -SkipCleanup @script:OfflinePaths

        ($result.Phases | Where-Object { $_.Id -eq 'second' }).Status | Should -Be 'Skipped'
        ($result.Phases | Where-Object { $_.Id -eq 'other' }).Status  | Should -Be 'Succeeded'
    }

    It 'names the phase that actually failed as the cause of a skip' {
        $result = & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:ChainManifest `
            -PhaseRunner { param($Invocation) if ($Invocation.Phase.Id -eq 'first') { 1 } else { 0 } } `
            -PreflightRunner { @() } -ContextProbe $script:GoodContext -Yes -SkipCleanup @script:OfflinePaths

        ($result.Phases | Where-Object { $_.Id -eq 'second' }).Cause | Should -Be 'first'
    }

    It 'exits with the number of failures, which is the whole point' {
        # A run that reports success while phases failed is invisible from inside the process. This
        # is the assertion that issues #104 and #105 existed for.
        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:ChainManifest `
            -PhaseRunner { param($Invocation) if ($Invocation.Phase.Id -eq 'other') { 1 } else { 0 } } `
            -PreflightRunner { @() } -ContextProbe $script:GoodContext -Yes -SkipCleanup @script:OfflinePaths | Out-Null
        $LASTEXITCODE | Should -Be 1
    }

    It 'runs deploy then test, and stops the phase at the first non-zero' {
        $kinds = [System.Collections.Generic.List[string]]::new()
        $runner = { param($Invocation) $kinds.Add("$($Invocation.Phase.Id):$($Invocation.Kind)"); if ($Invocation.Kind -eq 'Deploy' -and $Invocation.Phase.Id -eq 'first') { 1 } else { 0 } }.GetNewClosure()

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:ChainManifest `
            -PhaseRunner $runner -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @script:OfflinePaths | Out-Null

        # Validating a deployment that failed reports a second failure for one cause.
        @($kinds) | Should -Not -Contain 'first:Test'
        @($kinds) | Should -Contain 'other:Test'
    }

    It 'writes a JSONL line for every phase, including the skipped one' {
        $results = Join-Path $script:Scratch "jsonl-$([guid]::NewGuid().ToString('N')).jsonl"
        $paths = @{} + $script:OfflinePaths
        $paths.ResultsPath = $results

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:ChainManifest `
            -PhaseRunner { param($Invocation) if ($Invocation.Phase.Id -eq 'first') { 1 } else { 0 } } `
            -PreflightRunner { @() } -ContextProbe $script:GoodContext -Yes -SkipCleanup @paths | Out-Null

        $lines = @(Get-Content -LiteralPath $results | ForEach-Object { $_ | ConvertFrom-Json })
        @($lines | ForEach-Object { $_.Id } | Sort-Object) | Should -Be @('first', 'other', 'second')
        ($lines | Where-Object { $_.Id -eq 'second' }).Status | Should -Be 'Skipped'
    }

    It 'refuses a plan it was not confirmed for' {
        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:ChainManifest `
            -PhaseRunner { 0 } -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -ConfirmRunner { 'n' } -SkipCleanup @script:OfflinePaths | Out-Null
        $LASTEXITCODE | Should -Be 4
    }

    It 'stops on a failed preflight check without running a phase' {
        $ran = New-CallCounter
        $runner = { $ran.Count++; 0 }.GetNewClosure()
        $failing = { @(@{ Name = 'subscription'; Ok = $false; Detail = 'wrong subscription'; Severity = 'Info' }) }

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:ChainManifest `
            -PhaseRunner $runner -PreflightRunner $failing -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @script:OfflinePaths | Out-Null

        $LASTEXITCODE | Should -Be 3
        $ran.Count | Should -Be 0 -Because 'the later checks assume the earlier ones held, so continuing past one asks a question whose answer cannot be trusted'
    }

    It 'continues past a preflight check that only warns' {
        # Lab 5.1's teardown reserves its Log Analytics name on every clean run. Treating that as
        # fatal would mean a successful run stopped the next one from ever starting.
        $warning = { @(@{ Name = 'leftovers'; Ok = $true; Detail = 'reserved but recoverable'; Severity = 'Warning' }) }
        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:ChainManifest `
            -PhaseRunner { 0 } -PreflightRunner $warning -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @script:OfflinePaths | Out-Null
        $LASTEXITCODE | Should -Be 0
    }

    It 'touches nothing on a dry run' {
        $ran = New-CallCounter
        $runner = { $ran.Count++; 0 }.GetNewClosure()
        $result = & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:ChainManifest `
            -PhaseRunner $runner -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -Yes -DryRun @script:OfflinePaths

        @($result.Phases | Where-Object { $_.Status -eq 'DryRun' }).Count | Should -Be 3
        $ran.Count | Should -Be 0 -Because 'a dry run that deployed anything would be the one mistake -DryRun exists to prevent'
    }

    It 'stops rather than deploying when the subscription drifts mid-run' {
        # The 2026-08-02 incident, as a test: a context that changes identity between phases must
        # end the run, not carry on into whatever subscription it now names.
        $calls = New-CallCounter
        $drifting = {
            $calls.Count++
            $id = if ($calls.Count -le 1) { 'fixture-subscription' } else { 'someone-elses' }
            [pscustomobject]@{ Subscription = [pscustomobject]@{ Id = $id; Name = 'fixture' } }
        }.GetNewClosure()

        { & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:ChainManifest `
            -PhaseRunner { 0 } -PreflightRunner { @() } -ContextProbe $drifting `
            -Yes -SkipCleanup @script:OfflinePaths } | Should -Throw '*drifted*'
    }
}

Describe 'Failure status - the step that failed decides what it blocks (#259)' {
    It 'calls a failed <Step> step <Expected><TimeoutText>' -ForEach @(
        @{ Step = 'Deploy';     TimedOut = $false; Expected = 'Failed';               Blocks = $true;  TimeoutText = '' }
        @{ Step = 'Deploy';     TimedOut = $true;  Expected = 'Failed(Timeout)';      Blocks = $true;  TimeoutText = ', when it timed out' }
        @{ Step = 'PostDeploy'; TimedOut = $false; Expected = 'Failed';               Blocks = $true;  TimeoutText = '' }
        @{ Step = 'PostDeploy'; TimedOut = $true;  Expected = 'Failed(Timeout)';      Blocks = $true;  TimeoutText = ', when it timed out' }
        @{ Step = 'Test';       TimedOut = $false; Expected = 'Failed(Test)';         Blocks = $false; TimeoutText = '' }
        @{ Step = 'Test';       TimedOut = $true;  Expected = 'Failed(Test,Timeout)'; Blocks = $false; TimeoutText = ', when it timed out' }
    ) {
        $status = Get-LabCycleFailedStatus -FailedStep $Step -TimedOut:$TimedOut
        $status | Should -Be $Expected
        Test-LabCycleStatusBlocksDependent -Status $status | Should -Be $Blocks
    }

    It 'gives a step it does not know a blocking status, because an unknown step is no evidence the deploy succeeded' {
        Test-LabCycleStatusBlocksDependent -Status (Get-LabCycleFailedStatus -FailedStep 'Something') | Should -BeTrue
        Test-LabCycleStatusBlocksDependent -Status (Get-LabCycleFailedStatus -FailedStep $null) | Should -BeTrue
    }

    It 'blocks on a Failed status added later, until someone decides it should not' {
        # Fails closed: only the two validation statuses are let through by name.
        Test-LabCycleStatusBlocksDependent -Status 'Failed(Quota)' | Should -BeTrue
    }

    It 'blocks on <Status>' -ForEach @(
        @{ Status = 'Skipped' }
        @{ Status = 'Failed' }
        @{ Status = 'Failed(Timeout)' }
    ) {
        Test-LabCycleStatusBlocksDependent -Status $Status | Should -BeTrue
    }

    It 'does not block on <Label>' -ForEach @(
        @{ Status = 'Succeeded'; Label = 'Succeeded' }
        @{ Status = 'DryRun';    Label = 'DryRun' }
        @{ Status = $null;       Label = 'a phase this run never saw, which is what -Labs relies on' }
    ) {
        Test-LabCycleStatusBlocksDependent -Status $Status | Should -BeFalse
    }
}

Describe 'Engine - stop on a failed deploy, continue past a failed validation (#73, #259)' {
    BeforeAll {
        # 'second' depends on 'first', 'third' on 'second', so a skip that should have been a run
        # shows up two edges down as well as one. 'staged' has a PostDeploy step, like lab 5.2,
        # and 'after-staged' depends on it.
        $script:StepManifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = 'first';        Lab = 'module-1-identities-governance/1.2-rbac'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @();         TimeoutMs = 1000; Excluded = $null }
        @{ Id = 'second';       Lab = 'module-1-identities-governance/1.3-governance'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @('first'); TimeoutMs = 1000; Excluded = $null }
        @{ Id = 'third';        Lab = 'module-2-networking/2.1-virtual-networks'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @('second'); TimeoutMs = 1000; Excluded = $null }
        @{ Id = 'staged';       Lab = 'module-5-monitoring-maintenance/5.2-business-continuity'; ParamFile = 'x'; Deploy = @{}; PostDeploy = @{ Script = 'New-LabBlobBackup.ps1'; Arguments = @{} }; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
        @{ Id = 'after-staged'; Lab = 'module-5-monitoring-maintenance/5.3-network-monitoring'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @('staged'); TimeoutMs = 1000; Excluded = $null }
    )
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @()
}
'@

        # A runner that fails one phase at one step and records every step it was asked to run.
        # -TimedOut hands back the shape the real runner returns for a killed process.
        # Parameters copied into locals before the closure, which PSScriptAnalyzer can follow.
        function Get-StepRunner {
            param([string]$PhaseId, [string]$Kind, [switch]$TimedOut, [string[]]$AlsoFailTest = @())
            $seen = [System.Collections.Generic.List[string]]::new()
            $failPhase = $PhaseId
            $failKind = $Kind
            $failTests = @($AlsoFailTest)
            $killed = [bool]$TimedOut
            $runner = {
                param($Invocation)
                $seen.Add("$($Invocation.Phase.Id):$($Invocation.Kind)")
                $hit = ($Invocation.Phase.Id -eq $failPhase -and $Invocation.Kind -eq $failKind) -or
                       ($Invocation.Kind -eq 'Test' -and $Invocation.Phase.Id -in $failTests)
                if (-not $hit) { return 0 }
                if ($killed) { return [pscustomobject]@{ ExitCode = 124; TimedOut = $true; Output = '' } }
                1
            }.GetNewClosure()
            @{ Runner = $runner; Seen = $seen }
        }

        function Invoke-StepCycle {
            param([scriptblock]$Runner, [hashtable]$Paths = $script:OfflinePaths)
            & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:StepManifest `
                -PhaseRunner $Runner -PreflightRunner { @() } -ContextProbe $script:GoodContext `
                -Yes -SkipCleanup @Paths
        }

        function Get-PhaseResult {
            param($Result, [string]$Id)
            $Result.Phases | Where-Object { $_.Id -eq $Id }
        }

        # Two runs against one state file: the first with -FirstRunner, then a -Resume with
        # -SecondRunner, which by default fails nothing. Returns the resume's result, the steps it
        # ran and its exit code.
        function Invoke-ResumedCycle {
            param([hashtable]$FirstRunner, [hashtable]$SecondRunner = (Get-StepRunner -PhaseId 'none' -Kind 'none'))
            $paths = @{} + $script:OfflinePaths
            $paths.StatePath = Join-Path $script:Scratch "state-$([guid]::NewGuid().ToString('N')).json"
            Invoke-StepCycle -Runner $FirstRunner.Runner -Paths $paths | Out-Null

            $result = & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:StepManifest `
                -PhaseRunner $SecondRunner.Runner -PreflightRunner { @() } -ContextProbe $script:GoodContext `
                -Yes -SkipCleanup -Resume @paths
            @{ Result = $result; Seen = $SecondRunner.Seen; Exit = $LASTEXITCODE }
        }
    }

    It 'runs the dependents of a phase whose validation failed after a good deploy' {
        $fake = Get-StepRunner -PhaseId 'first' -Kind 'Test'
        $result = Invoke-StepCycle -Runner $fake.Runner

        (Get-PhaseResult $result 'first').Status     | Should -Be 'Failed(Test)'
        (Get-PhaseResult $result 'first').FailedStep | Should -Be 'Test'
        (Get-PhaseResult $result 'second').Status    | Should -Be 'Succeeded' -Because 'everything second builds on was deployed'
        (Get-PhaseResult $result 'third').Status     | Should -Be 'Succeeded'
        @($fake.Seen) | Should -Contain 'second:Deploy'
        @($fake.Seen) | Should -Contain 'third:Test'
    }

    It 'still counts a failed validation in the exit code and the result' {
        $fake = Get-StepRunner -PhaseId 'first' -Kind 'Test'
        $result = Invoke-StepCycle -Runner $fake.Runner
        $exit = $LASTEXITCODE

        $exit | Should -Be 1 -Because 'not blocking the graph is not the same as not failing'
        $result.FailedCount           | Should -Be 1
        $result.ValidationFailedCount | Should -Be 1
        $result.SkippedCount          | Should -Be 0
        $result.Coverage.Failed       | Should -Be 1
    }

    It 'counts every failed validation, which a run that carries on past them can now collect' {
        $fake = Get-StepRunner -PhaseId 'first' -Kind 'Test' -AlsoFailTest 'second', 'third'
        $result = Invoke-StepCycle -Runner $fake.Runner
        $exit = $LASTEXITCODE

        @($result.Phases | Where-Object { $_.Status -eq 'Failed(Test)' }).Count | Should -Be 3
        $exit | Should -Be 3
    }

    It 'skips the dependents of a failed deploy, two edges down as well as one, and does not validate it' {
        $fake = Get-StepRunner -PhaseId 'first' -Kind 'Deploy'
        $result = Invoke-StepCycle -Runner $fake.Runner
        $exit = $LASTEXITCODE

        (Get-PhaseResult $result 'first').Status     | Should -Be 'Failed'
        (Get-PhaseResult $result 'first').FailedStep | Should -Be 'Deploy'
        (Get-PhaseResult $result 'second').Status    | Should -Be 'Skipped'
        (Get-PhaseResult $result 'third').Status     | Should -Be 'Skipped'
        (Get-PhaseResult $result 'third').Cause      | Should -Be 'first'
        @($fake.Seen) | Should -Not -Contain 'first:Test'
        @($fake.Seen) | Should -Not -Contain 'second:Deploy'
        $result.ValidationFailedCount | Should -Be 0
        $exit | Should -Be 1
    }

    It 'skips the dependents of a failed PostDeploy step, which is part of deploying the lab' {
        $fake = Get-StepRunner -PhaseId 'staged' -Kind 'PostDeploy'
        $result = Invoke-StepCycle -Runner $fake.Runner

        (Get-PhaseResult $result 'staged').Status          | Should -Be 'Failed'
        (Get-PhaseResult $result 'staged').FailedStep      | Should -Be 'PostDeploy'
        (Get-PhaseResult $result 'after-staged').Status    | Should -Be 'Skipped'
        (Get-PhaseResult $result 'after-staged').Cause     | Should -Be 'staged'
        @($fake.Seen) | Should -Not -Contain 'staged:Test'
    }

    It 'runs the dependents of a phase whose PostDeploy succeeded and whose validation failed' {
        $fake = Get-StepRunner -PhaseId 'staged' -Kind 'Test'
        $result = Invoke-StepCycle -Runner $fake.Runner

        (Get-PhaseResult $result 'staged').Status       | Should -Be 'Failed(Test)'
        (Get-PhaseResult $result 'after-staged').Status | Should -Be 'Succeeded'
        @($fake.Seen) | Should -Contain 'staged:PostDeploy'
    }

    It 'calls a validator killed at its timeout Failed(Test,Timeout), and runs the dependents' {
        $fake = Get-StepRunner -PhaseId 'first' -Kind 'Test' -TimedOut
        $result = Invoke-StepCycle -Runner $fake.Runner
        $exit = $LASTEXITCODE

        (Get-PhaseResult $result 'first').Status   | Should -Be 'Failed(Test,Timeout)'
        (Get-PhaseResult $result 'first').ExitCode | Should -Be 124
        (Get-PhaseResult $result 'second').Status  | Should -Be 'Succeeded' -Because 'the deploy finished before the validator started'
        $exit | Should -Be 1
    }

    It 'calls a deploy killed at its timeout Failed(Timeout), and skips the dependents' {
        $fake = Get-StepRunner -PhaseId 'first' -Kind 'Deploy' -TimedOut
        $result = Invoke-StepCycle -Runner $fake.Runner

        (Get-PhaseResult $result 'first').Status  | Should -Be 'Failed(Timeout)'
        (Get-PhaseResult $result 'second').Status | Should -Be 'Skipped' -Because 'a deploy killed part-way left behind something unknown'
        (Get-PhaseResult $result 'second').Cause  | Should -Be 'first'
    }

    It 'calls a PostDeploy step killed at its timeout Failed(Timeout), and skips the dependents' {
        $fake = Get-StepRunner -PhaseId 'staged' -Kind 'PostDeploy' -TimedOut
        $result = Invoke-StepCycle -Runner $fake.Runner

        (Get-PhaseResult $result 'staged').Status       | Should -Be 'Failed(Timeout)'
        (Get-PhaseResult $result 'after-staged').Status | Should -Be 'Skipped'
    }

    It 'writes Failed(Test) to the state file and the results file' {
        $paths = @{} + $script:OfflinePaths
        $paths.StatePath   = Join-Path $script:Scratch "state-$([guid]::NewGuid().ToString('N')).json"
        $paths.ResultsPath = Join-Path $script:Scratch "results-$([guid]::NewGuid().ToString('N')).jsonl"
        $fake = Get-StepRunner -PhaseId 'first' -Kind 'Test'
        Invoke-StepCycle -Runner $fake.Runner -Paths $paths | Out-Null

        $state = Get-Content -Raw -LiteralPath $paths.StatePath | ConvertFrom-Json
        $state.Phases.first.Status  | Should -Be 'Failed(Test)'
        $state.Phases.second.Status | Should -Be 'Succeeded'

        $lines = @(Get-Content -LiteralPath $paths.ResultsPath | ForEach-Object { $_ | ConvertFrom-Json })
        ($lines | Where-Object { $_.Id -eq 'first' }).Status     | Should -Be 'Failed(Test)'
        ($lines | Where-Object { $_.Id -eq 'first' }).FailedStep | Should -Be 'Test'
    }

    It 'on -Resume, re-runs a Failed(Test) phase whole, and its dependent that succeeded' {
        # The dependent succeeded on top of the old deploy. Re-deploying underneath it can undo
        # what it applied (2.1 re-declares subnets without 2.2's NSGs), so its recorded success
        # no longer describes the subscription.
        $run = Invoke-ResumedCycle -FirstRunner (Get-StepRunner -PhaseId 'first' -Kind 'Test')

        # Whole, deploy included: the fix for a failed check may be in the template.
        @($run.Seen) | Should -Contain 'first:Deploy'
        @($run.Seen) | Should -Contain 'first:Test'
        @($run.Seen) | Should -Contain 'second:Deploy'
        (Get-PhaseResult $run.Result 'first').Status  | Should -Be 'Succeeded'
        (Get-PhaseResult $run.Result 'second').Status | Should -Be 'Succeeded' -Because 'it was run again, not resumed'
        $run.Exit | Should -Be 0
    }

    It 'on -Resume, carries the re-run two edges down, and leaves an unrelated branch resumed' {
        $run = Invoke-ResumedCycle -FirstRunner (Get-StepRunner -PhaseId 'first' -Kind 'Test')

        @($run.Seen) | Should -Contain 'third:Deploy' -Because 'third depends on second, which this run re-ran'
        (Get-PhaseResult $run.Result 'third').Status        | Should -Be 'Succeeded'
        @($run.Seen | Where-Object { $_ -like 'staged:*' -or $_ -like 'after-staged:*' }) | Should -BeNullOrEmpty
        (Get-PhaseResult $run.Result 'staged').Status       | Should -Be 'Succeeded(Resumed)'
        (Get-PhaseResult $run.Result 'after-staged').Status | Should -Be 'Succeeded(Resumed)' -Because 'nothing it depends on was touched'
    }

    It 'on -Resume, skips a previously succeeded dependent when the re-run deploy now fails' {
        # Not Succeeded(Resumed): what it was built on was just re-deployed, and that failed.
        $run = Invoke-ResumedCycle -FirstRunner (Get-StepRunner -PhaseId 'first' -Kind 'Test') `
                                   -SecondRunner (Get-StepRunner -PhaseId 'first' -Kind 'Deploy')

        (Get-PhaseResult $run.Result 'first').Status  | Should -Be 'Failed'
        (Get-PhaseResult $run.Result 'second').Status | Should -Be 'Skipped'
        (Get-PhaseResult $run.Result 'third').Status  | Should -Be 'Skipped'
        (Get-PhaseResult $run.Result 'third').Cause   | Should -Be 'first'
    }

    It 'on -Resume, re-runs what a failed deploy skipped' {
        $run = Invoke-ResumedCycle -FirstRunner (Get-StepRunner -PhaseId 'first' -Kind 'Deploy')

        @($run.Seen) | Should -Contain 'second:Deploy'
        (Get-PhaseResult $run.Result 'third').Status  | Should -Be 'Succeeded'
        (Get-PhaseResult $run.Result 'staged').Status | Should -Be 'Succeeded(Resumed)'
    }

    It 'says "timed out" in the report rather than printing the sentinel as an exit code, for <Kind>' -ForEach @(
        @{ PhaseId = 'first';  Kind = 'Test';       Expected = 'Failed\(Test,Timeout\), Test timed out' }
        @{ PhaseId = 'first';  Kind = 'Deploy';     Expected = 'Failed\(Timeout\), Deploy timed out' }
        @{ PhaseId = 'staged'; Kind = 'PostDeploy'; Expected = 'Failed\(Timeout\), PostDeploy timed out' }
    ) {
        $paths = @{} + $script:OfflinePaths
        $paths.ReportPath = Join-Path $script:Scratch "report-$([guid]::NewGuid().ToString('N')).md"
        $fake = Get-StepRunner -PhaseId $PhaseId -Kind $Kind -TimedOut
        Invoke-StepCycle -Runner $fake.Runner -Paths $paths | Out-Null

        $text = Get-Content -Raw -LiteralPath $paths.ReportPath
        $text | Should -Match $Expected
        $text | Should -Not -Match "$Kind exited"
    }

    It 'says in the report that a failed validation cost nothing, and points at the Test transcript' {
        $paths = @{} + $script:OfflinePaths
        $paths.ReportPath = Join-Path $script:Scratch "report-$([guid]::NewGuid().ToString('N')).md"
        $fake = Get-StepRunner -PhaseId 'first' -Kind 'Test'
        Invoke-StepCycle -Runner $fake.Runner -Paths $paths | Out-Null

        $text = Get-Content -Raw -LiteralPath $paths.ReportPath
        $text | Should -Match '\*\*first\*\* \([^)]+\) - Failed\(Test\), Test exited 1; the deploy succeeded, so this does not block its dependents'
        $text | Should -Not -Match 'cost 2 phase\(s\): second, third'
        $text | Should -Match 'of which failed validation after a successful deploy, so they do not block their dependents: 1'
        $text | Should -Match '\| first \|[^\r\n]*\| first\.test\.log \|'
    }

    It 'says in the report what a failed deploy cost, as before' {
        $paths = @{} + $script:OfflinePaths
        $paths.ReportPath = Join-Path $script:Scratch "report-$([guid]::NewGuid().ToString('N')).md"
        $fake = Get-StepRunner -PhaseId 'first' -Kind 'Deploy'
        Invoke-StepCycle -Runner $fake.Runner -Paths $paths | Out-Null

        $text = Get-Content -Raw -LiteralPath $paths.ReportPath
        $text | Should -Match '\*\*first\*\* \([^)]+\) - Failed, Deploy exited 1; cost 2 phase\(s\): second, third'
        $text | Should -Not -Match 'of which failed validation'
    }
}

Describe 'Engine - -Labs' {
    BeforeAll {
        $script:LabsManifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = 'a'; Lab = 'module-1-identities-governance/1.2-rbac'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @();    TimeoutMs = 1000; Excluded = $null }
        @{ Id = 'b'; Lab = 'module-1-identities-governance/1.3-governance'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @('a'); TimeoutMs = 1000; Excluded = $null }
    )
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @()
}
'@
    }

    It 'runs only what was named' {
        $seen = [System.Collections.Generic.List[string]]::new()
        $runner = { param($Invocation) if ($Invocation.Kind -eq 'Deploy') { $seen.Add($Invocation.Phase.Id) }; 0 }.GetNewClosure()

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:LabsManifest `
            -Labs 'b' -PhaseRunner $runner -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @script:OfflinePaths | Out-Null

        @($seen) | Should -Be @('b')
    }

    It 'treats a dependency outside the selection as already satisfied rather than refusing' {
        # What the switch is for: re-running one lab after fixing it, against what the last run
        # left standing.
        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:LabsManifest `
            -Labs 'b' -PhaseRunner { 0 } -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @script:OfflinePaths | Out-Null
        $LASTEXITCODE | Should -Be 0
    }

    It 'refuses a phase id the manifest does not have, rather than silently running nothing' {
        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:LabsManifest `
            -Labs 'not-a-phase' -PhaseRunner { 0 } -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @script:OfflinePaths | Out-Null
        $LASTEXITCODE | Should -Be 2
    }
}

Describe 'Engine - -OpsEmail is demanded before the run, not an hour into it' {
    BeforeAll {
        $script:OpsManifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = 'needs-email'; Lab = 'module-5-monitoring-maintenance/5.1-azure-monitor'; ParamFile = 'x'; Deploy = @{ Force = $true }; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null; RequiresOpsEmail = $true }
        @{ Id = 'does-not';    Lab = 'module-2-networking/2.1-virtual-networks'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
    )
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @()
}
'@
    }

    It 'refuses to start when a selected phase needs it and it was not given' {
        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:OpsManifest `
            -PhaseRunner { 0 } -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @script:OfflinePaths | Out-Null
        $LASTEXITCODE | Should -Be 2
    }

    It 'does not demand it when the selection has no use for it' {
        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:OpsManifest `
            -Labs 'does-not' -PhaseRunner { 0 } -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @script:OfflinePaths | Out-Null
        $LASTEXITCODE | Should -Be 0
    }

    It 'merges it into the deploy arguments of the phase that needs it, and only that phase' {
        $captured = @{}
        $runner = { param($Invocation) if ($Invocation.Kind -eq 'Deploy') { $captured[$Invocation.Phase.Id] = $Invocation.Arguments }; 0 }.GetNewClosure()

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:OpsManifest `
            -OpsEmail 'ops@example.com' -PhaseRunner $runner -PreflightRunner { @() } `
            -ContextProbe $script:GoodContext -Yes -SkipCleanup @script:OfflinePaths | Out-Null

        $captured['needs-email'].OpsEmail | Should -Be 'ops@example.com'
        $captured['does-not'].Keys | Should -Not -Contain 'OpsEmail'
    }

    It 'leaves the manifest''s own Deploy hashtable unmutated' {
        # The reason the arguments are copied. A manifest mutated in place carries -OpsEmail into
        # every later read of that phase, including a -Resume in the same process.
        $captured = @{}
        $runner = { param($Invocation) if ($Invocation.Kind -eq 'Deploy') { $captured[$Invocation.Phase.Id] = $Invocation.Phase.Deploy }; 0 }.GetNewClosure()

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:OpsManifest `
            -OpsEmail 'ops@example.com' -PhaseRunner $runner -PreflightRunner { @() } `
            -ContextProbe $script:GoodContext -Yes -SkipCleanup @script:OfflinePaths | Out-Null

        $captured['needs-email'].Keys | Should -Not -Contain 'OpsEmail'
    }
}

Describe 'Engine - -UniqueNames (#438)' {
    BeforeAll {
        $script:NamesManifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = 'vault'; Lab = 'module-3-compute/3.2-virtual-machines'; ParamFile = 'x'; Deploy = @{ Force = $true }; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
        @{ Id = 'other'; Lab = 'module-2-networking/2.1-virtual-networks'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
    )
    SoftDeleteGuards = @(
        @{ Kind = 'KeyVault'; Name = 'dev-skycraft-swc-kv';  Needle = 'skycraft-swc-kv'; ResourceGroup = 'dev-skycraft-swc-rg';  Lab = 'module-3-compute/3.2-virtual-machines' }
        @{ Kind = 'KeyVault'; Name = 'prod-skycraft-swc-kv'; Needle = 'skycraft-swc-kv'; ResourceGroup = 'prod-skycraft-swc-rg'; Lab = 'module-3-compute/3.2-virtual-machines' }
    )
    UniqueNames = @(
        @{ Parameter = 'KeyVaultName'; Lab = 'module-3-compute/3.2-virtual-machines'; Default = 'dev-skycraft-swc-kv' }
    )
    CompileOnly = @()
    Teardowns = @()
}
'@
        $script:NamesRemove = Join-Path $script:Scratch 'Fake-Remove-Names.ps1'
        Set-Content -LiteralPath $script:NamesRemove -Value @'
[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$SubscriptionId, [string]$ManifestPath, [string]$LabRoot, [string]$LogDirectory,
    [string]$ResultsPath, [string]$RunId, [string[]]$Labs, [hashtable]$UniqueNames
)
Set-Content -LiteralPath (Join-Path $LogDirectory 'fake-remove-names.txt') -Value "$($UniqueNames.KeyVaultName)"
[pscustomobject]@{ Teardowns = @(); LeftBehind = @(); Assertions = @() }
'@
    }

    It 'passes the name to the Deploy and Test steps of its lab, and only that lab' {
        $captured = @{}
        $runner = { param($Invocation) $captured["$($Invocation.Phase.Id).$($Invocation.Kind)"] = $Invocation.Arguments; 0 }.GetNewClosure()

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:NamesManifest `
            -UniqueNames @{ KeyVaultName = 'dev-skycraft-swc-kv-ab' } -PhaseRunner $runner -PreflightRunner { @() } `
            -ContextProbe $script:GoodContext -Yes -SkipCleanup @script:OfflinePaths | Out-Null

        $LASTEXITCODE | Should -Be 0
        $captured['vault.Deploy'].KeyVaultName | Should -Be 'dev-skycraft-swc-kv-ab'
        $captured['vault.Deploy'].Force | Should -BeTrue -Because 'the manifest''s own arguments stay'
        $captured['vault.Test'].KeyVaultName | Should -Be 'dev-skycraft-swc-kv-ab'
        $captured['other.Deploy'].Keys | Should -Not -Contain 'KeyVaultName'
        $captured['other.Test'].Keys | Should -Not -Contain 'KeyVaultName'
    }

    It 'leaves the manifest''s own Deploy and Test hashtables unmutated' {
        $captured = @{}
        $runner = { param($Invocation) $captured[$Invocation.Kind] = $Invocation.Phase; 0 }.GetNewClosure()

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:NamesManifest -Labs 'vault' `
            -UniqueNames @{ KeyVaultName = 'dev-skycraft-swc-kv-ab' } -PhaseRunner $runner -PreflightRunner { @() } `
            -ContextProbe $script:GoodContext -Yes -SkipCleanup @script:OfflinePaths | Out-Null

        $captured['Deploy'].Deploy.Keys | Should -Not -Contain 'KeyVaultName'
        $captured['Test'].Test.Keys | Should -Not -Contain 'KeyVaultName'
    }

    It 'refuses to start on a key the manifest does not declare, and runs nothing' {
        $ran = [System.Collections.Generic.List[string]]::new()
        $runner = { param($Invocation) $ran.Add($Invocation.Phase.Id); 0 }.GetNewClosure()

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:NamesManifest `
            -UniqueNames @{ KeyVaultNmae = 'dev-skycraft-swc-kv-ab' } -PhaseRunner $runner -PreflightRunner { @() } `
            -ContextProbe $script:GoodContext -Yes -SkipCleanup @script:OfflinePaths | Out-Null

        $LASTEXITCODE | Should -Be 2
        $ran.Count | Should -Be 0
    }

    It 'passes a name to the steps its Steps list names, under its ScriptParameter' {
        $captured = @{}
        $runner = { param($Invocation) $captured["$($Invocation.Phase.Id).$($Invocation.Kind)"] = $Invocation.Arguments; 0 }.GetNewClosure()
        $manifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = 'acct'; Lab = 'module-4-storage/4.3-azure-files'; ParamFile = 'x'; Deploy = @{}; PostDeploy = @{ Script = 'Post.ps1'; Arguments = @{ Keep = $true } }; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
        @{ Id = 'later'; Lab = 'module-5-monitoring-maintenance/5.2-business-continuity'; ParamFile = 'x'; Deploy = @{}; PostDeploy = @{ Script = 'Post.ps1'; Arguments = @{} }; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
        @{ Id = 'read'; Lab = 'module-5-monitoring-maintenance/5.3-network-monitoring'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
    )
    SoftDeleteGuards = @()
    UniqueNames = @(
        @{ Parameter = 'ProdSaName'; Lab = 'module-4-storage/4.3-azure-files'; Default = 'prodskycraftswcsa'; ScriptParameter = 'StorageAccountName' }
        @{ Parameter = 'ProdSaName'; Lab = 'module-5-monitoring-maintenance/5.2-business-continuity'; Default = 'prodskycraftswcsa'; Steps = @('PostDeploy', 'Test') }
        @{ Parameter = 'PlatformSaName'; Lab = 'module-5-monitoring-maintenance/5.3-network-monitoring'; Default = 'platformskycraftswcsa'; Steps = @('Deploy') }
    )
    CompileOnly = @()
    Teardowns = @()
}
'@

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $manifest `
            -UniqueNames @{ ProdSaName = 'prodskycraftswcsaab'; PlatformSaName = 'platformskycraftswcsaab' } -PhaseRunner $runner -PreflightRunner { @() } `
            -ContextProbe $script:GoodContext -Yes -SkipCleanup @script:OfflinePaths | Out-Null

        $LASTEXITCODE | Should -Be 0
        # ScriptParameter: Lab 4.3 takes one -StorageAccountName, whatever the key is called. With no
        # Steps the name goes to Deploy and Test, and not to the PostDeploy script.
        $captured['acct.Deploy'].StorageAccountName | Should -Be 'prodskycraftswcsaab'
        $captured['acct.Deploy'].Keys | Should -Not -Contain 'ProdSaName'
        $captured['acct.Test'].StorageAccountName | Should -Be 'prodskycraftswcsaab'
        $captured['acct.PostDeploy'].Keys | Should -Not -Contain 'StorageAccountName'
        $captured['acct.PostDeploy'].Keep | Should -BeTrue -Because 'the manifest''s own arguments stay'
        # Steps: Lab 5.2 gets it on PostDeploy and Test only, Lab 5.3 on Deploy only.
        $captured['later.PostDeploy'].ProdSaName | Should -Be 'prodskycraftswcsaab'
        $captured['later.Test'].ProdSaName | Should -Be 'prodskycraftswcsaab'
        $captured['later.Deploy'].Keys | Should -Not -Contain 'ProdSaName'
        $captured['read.Deploy'].PlatformSaName | Should -Be 'platformskycraftswcsaab'
        $captured['read.Test'].Keys | Should -Not -Contain 'PlatformSaName'
        $captured['read.Deploy'].Keys | Should -Not -Contain 'ProdSaName'
    }

    It 'leaves the manifest''s PostDeploy arguments unmutated' {
        $captured = @{}
        $runner = { param($Invocation) if ($Invocation.Kind -eq 'PostDeploy') { $captured['post'] = $Invocation.Phase.PostDeploy.Arguments }; 0 }.GetNewClosure()
        $manifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = 'later'; Lab = 'module-5-monitoring-maintenance/5.2-business-continuity'; ParamFile = 'x'; Deploy = @{}; PostDeploy = @{ Script = 'Post.ps1'; Arguments = @{} }; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
    )
    SoftDeleteGuards = @()
    UniqueNames = @(
        @{ Parameter = 'ProdSaName'; Lab = 'module-5-monitoring-maintenance/5.2-business-continuity'; Default = 'prodskycraftswcsa'; Steps = @('PostDeploy') }
    )
    CompileOnly = @()
    Teardowns = @()
}
'@

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $manifest `
            -UniqueNames @{ ProdSaName = 'prodskycraftswcsaab' } -PhaseRunner $runner -PreflightRunner { @() } `
            -ContextProbe $script:GoodContext -Yes -SkipCleanup @script:OfflinePaths | Out-Null

        $captured['post'].Keys | Should -Not -Contain 'ProdSaName'
    }

    It 'asks Get-LabCycleUniqueNameArgument for one step, one script parameter name and no repeated key' {
        $declared = @(
            @{ Parameter = 'ProdSaName'; Lab = 'a'; Default = 'x'; ScriptParameter = 'StorageAccountName' }
            @{ Parameter = 'ProdSaName'; Lab = 'b'; Default = 'x'; Steps = @('Remove') }
            @{ Parameter = 'DevSaName'; Lab = 'b'; Default = 'y' }
        )
        $names = @{ ProdSaName = 'p'; DevSaName = 'd' }
        (Get-LabCycleUniqueNameArgument -Declared $declared -UniqueNames $names -Lab 'a').StorageAccountName | Should -Be 'p'
        (Get-LabCycleUniqueNameArgument -Declared $declared -UniqueNames $names -Lab 'b' -Step Deploy).Keys | Should -Be @('DevSaName')
        @((Get-LabCycleUniqueNameArgument -Declared $declared -UniqueNames $names -Lab 'b' -Step Remove).Keys | Sort-Object) | Should -Be @('DevSaName', 'ProdSaName')
        (Get-LabCycleUniqueNameArgument -Declared $declared -UniqueNames @{ DevSaName = 'd' } -Lab 'a').Count | Should -Be 0
        # A key several labs share is declared, and named once in the message.
        $problems = @(Get-LabCycleUnknownUniqueName -Declared $declared -UniqueNames @{ Nope = 'z' })
        $problems.Count | Should -Be 1
        $problems[0] | Should -Match '\(known: ProdSaName, DevSaName\)'
    }


    It 'refuses to start on a key given no value' {
        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:NamesManifest `
            -UniqueNames @{ KeyVaultName = ' ' } -PhaseRunner { 0 } -PreflightRunner { @() } `
            -ContextProbe $script:GoodContext -Yes -SkipCleanup @script:OfflinePaths | Out-Null
        $LASTEXITCODE | Should -Be 2
    }

    It 'hands the names to the teardown script' {
        $logs = Join-Path $script:Scratch "names-$([guid]::NewGuid().ToString('N'))"
        New-Item -ItemType Directory -Path $logs -Force | Out-Null
        $paths = @{} + $script:OfflinePaths
        $paths.LogDirectory = $logs

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:NamesManifest `
            -UniqueNames @{ KeyVaultName = 'dev-skycraft-swc-kv-ab' } -PhaseRunner { 0 } -PreflightRunner { @() } `
            -ContextProbe $script:GoodContext -RemoveScriptPath $script:NamesRemove -Yes @paths | Out-Null

        (Get-Content -Raw -LiteralPath (Join-Path $logs 'fake-remove-names.txt')).Trim() | Should -Be 'dev-skycraft-swc-kv-ab'
    }

    It 'checks the given vault name, not the default, in the soft-delete guard' {
        $manifest = Import-PowerShellDataFile -LiteralPath $script:NamesManifest
        $guards = @(Get-LabCycleSoftDeleteGuard -Guards $manifest.SoftDeleteGuards -Declared $manifest.UniqueNames -UniqueNames @{ KeyVaultName = 'dev-skycraft-swc-kv-ab' })

        @($guards | ForEach-Object { $_.Name }) | Should -Be @('dev-skycraft-swc-kv-ab', 'prod-skycraft-swc-kv') -Because 'only the guard naming the replaced default changes'
        $manifest.SoftDeleteGuards[0].Name | Should -Be 'dev-skycraft-swc-kv' -Because 'the guards are copied'
    }

    It 'drops the guards of labs outside the selection (#415)' {
        $guards = @(
            @{ Kind = 'KeyVault';     Name = 'a'; Lab = 'module-3-compute/3.2-virtual-machines' }
            @{ Kind = 'LogAnalytics'; Name = 'b'; Lab = 'module-5-monitoring-maintenance/5.1-azure-monitor' }
        )
        @(Get-LabCycleSoftDeleteGuard -Guards $guards -Labs @('module-1-identities-governance/1.2-rbac') | ForEach-Object { $_.Name }) | Should -BeNullOrEmpty
        @(Get-LabCycleSoftDeleteGuard -Guards $guards -Labs @('module-5-monitoring-maintenance/5.1-azure-monitor') | ForEach-Object { $_.Name }) | Should -Be @('b')
        @(Get-LabCycleSoftDeleteGuard -Guards $guards | ForEach-Object { $_.Name }) | Should -Be @('a', 'b') -Because 'without -Labs every guard stays'
    }

    It 'keeps every guard as it is without -UniqueNames' {
        $manifest = Import-PowerShellDataFile -LiteralPath $script:NamesManifest
        @(Get-LabCycleSoftDeleteGuard -Guards $manifest.SoftDeleteGuards -Declared $manifest.UniqueNames -UniqueNames @{} | ForEach-Object { $_.Name }) |
            Should -Be @('dev-skycraft-swc-kv', 'prod-skycraft-swc-kv')
    }
}

Describe 'Engine - hands off to the teardown script and carries its answer back' {
    BeforeAll {
        $script:HandoffManifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = 'only'; Lab = 'module-2-networking/2.1-virtual-networks'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
    )
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @()
}
'@
        # A stand-in for Remove-LabCycle.ps1. The handoff is what is under test here, not the
        # teardown itself - that has its own Describe below.
        #
        # SupportsShouldProcess is not decoration: the orchestrator passes -Confirm:$false so an
        # unattended cycle does not stop on the teardown's confirmation, and a replacement script
        # that does not declare it fails parameter binding. The first version of this fake did not,
        # and that is how the requirement was found - so any -RemoveScriptPath must honour it.
        $script:FakeRemove = Join-Path $script:Scratch 'Fake-Remove.ps1'
        Set-Content -LiteralPath $script:FakeRemove -Value @'
[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$SubscriptionId, [string]$ManifestPath, [string]$LabRoot, [string]$LogDirectory,
    [string]$ResultsPath, [string]$RunId, [string[]]$Labs
)
Set-Content -LiteralPath (Join-Path $LogDirectory 'fake-remove-was-called.txt') -Value $RunId
[pscustomobject]@{
    Teardowns  = @(@{ Lab = 'module-2-networking/2.1-virtual-networks'; Status = 'Removed'; ExitCode = 0 })
    LeftBehind = @(@{ Lab = '(sweep)'; What = 'something'; Why = 'a reason' })
    Assertions = @(
        @{ Name = 'RecoveryServicesVault absent'; Ok = $true;  Detail = 'gone' }
        @{ Name = 'lab resource group absent';    Ok = $false; Detail = "'dev-skycraft-swc-rg' still exists" }
    )
}
'@
    }

    It 'calls the teardown script when -SkipCleanup was not passed' {
        $logs = Join-Path $script:Scratch "handoff-$([guid]::NewGuid().ToString('N'))"
        New-Item -ItemType Directory -Path $logs -Force | Out-Null
        $paths = @{} + $script:OfflinePaths
        $paths.LogDirectory = $logs

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:HandoffManifest `
            -PhaseRunner { 0 } -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -RemoveScriptPath $script:FakeRemove -Yes @paths | Out-Null

        Test-Path -LiteralPath (Join-Path $logs 'fake-remove-was-called.txt') | Should -BeTrue
    }

    It 'does not call it under -SkipCleanup' {
        $logs = Join-Path $script:Scratch "handoff-$([guid]::NewGuid().ToString('N'))"
        New-Item -ItemType Directory -Path $logs -Force | Out-Null
        $paths = @{} + $script:OfflinePaths
        $paths.LogDirectory = $logs

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:HandoffManifest `
            -PhaseRunner { 0 } -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -RemoveScriptPath $script:FakeRemove -Yes -SkipCleanup @paths | Out-Null

        Test-Path -LiteralPath (Join-Path $logs 'fake-remove-was-called.txt') | Should -BeFalse
    }

    It 'carries the teardown''s assertions into its own result and report' {
        $report = Join-Path $script:Scratch "handoff-report-$([guid]::NewGuid().ToString('N')).md"
        $logs = Join-Path $script:Scratch "handoff-$([guid]::NewGuid().ToString('N'))"
        New-Item -ItemType Directory -Path $logs -Force | Out-Null
        $paths = @{} + $script:OfflinePaths
        $paths.LogDirectory = $logs
        $paths.ReportPath = $report

        $result = & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:HandoffManifest `
            -PhaseRunner { 0 } -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -RemoveScriptPath $script:FakeRemove -Yes @paths

        $result.AssertionFailedCount | Should -Be 1
        (Get-Content -Raw -LiteralPath $report) | Should -Match '\*\*FAIL\*\* - lab resource group absent'
    }

    It 'keeps a failed teardown assertion out of the deploy exit code' {
        # 'The lab failed' and 'the lab could not be removed' are different facts with different
        # remedies. The assertion is reported loudly; it does not turn a clean deploy into a
        # failed one.
        # Its own log directory, created up front: the fake writes its marker there, and unlike a
        # real teardown it does not create the directory first.
        $logs = Join-Path $script:Scratch "handoff-$([guid]::NewGuid().ToString('N'))"
        New-Item -ItemType Directory -Path $logs -Force | Out-Null
        $paths = @{} + $script:OfflinePaths
        $paths.LogDirectory = $logs

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:HandoffManifest `
            -PhaseRunner { 0 } -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -RemoveScriptPath $script:FakeRemove -Yes @paths | Out-Null

        $LASTEXITCODE | Should -Be 0
    }
}

Describe 'Engine - stdin answers reach the runner' {
    It 'passes the manifest''s canned answers through to the step' {
        $manifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = 'prompts'; Lab = 'module-2-networking/2.2-secure-access'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; StdinAnswers = @(''); Excluded = $null }
    )
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @()
}
'@
        $captured = $null
        $runner = { param($Invocation) if ($Invocation.Kind -eq 'Deploy') { $captured = $Invocation.StdinAnswers }; 0 }.GetNewClosure()

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $manifest `
            -PhaseRunner $runner -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @script:OfflinePaths | Out-Null

        @($captured).Count | Should -Be 1
    }
}

Describe 'Process runner - carries a real exit code back, and feeds stdin' {
    BeforeAll {
        $script:Shim = Join-Path $script:ToolsDir 'Invoke-LabScript.ps1'
        $script:FixtureDir = Join-Path $script:Scratch 'fixtures'
        New-Item -ItemType Directory -Path $script:FixtureDir -Force | Out-Null

        # Declares '#Requires -Modules', which is the whole reason the shim exists: launched with
        # 'pwsh -File' directly, this script's exit code is discarded and the process reports 0.
        Set-Content -LiteralPath (Join-Path $script:FixtureDir 'exits-seven.ps1') -Value @'
#Requires -Version 7.0
#Requires -Modules Microsoft.PowerShell.Utility
Write-Host 'about to fail'
exit 7
'@
        Set-Content -LiteralPath (Join-Path $script:FixtureDir 'echoes-answer.ps1') -Value @'
#Requires -Version 7.0
$answer = Read-Host 'say something'
Write-Host "answered:[$answer]"
exit 0
'@
        Set-Content -LiteralPath (Join-Path $script:FixtureDir 'takes-argument.ps1') -Value @'
#Requires -Version 7.0
param([string]$Environment)
Write-Host "environment:[$Environment]"
exit 0
'@
    }

    It 'returns the target''s real exit code, which pwsh -File would have discarded' {
        $result = Invoke-LabScriptProcess -ShimPath $script:Shim `
            -ScriptPath (Join-Path $script:FixtureDir 'exits-seven.ps1') `
            -WorkingDirectory $script:FixtureDir -TimeoutMs 60000 `
            -TranscriptPath (Join-Path $script:Scratch 'exits-seven.log')

        $result.ExitCode | Should -Be 7
    }

    It 'writes a transcript containing what the target printed' {
        $transcript = Join-Path $script:Scratch 'transcript.log'
        Invoke-LabScriptProcess -ShimPath $script:Shim `
            -ScriptPath (Join-Path $script:FixtureDir 'exits-seven.ps1') `
            -WorkingDirectory $script:FixtureDir -TimeoutMs 60000 -TranscriptPath $transcript | Out-Null

        (Get-Content -Raw -LiteralPath $transcript) | Should -Match 'about to fail'
    }

    It 'feeds a canned answer to a Read-Host rather than leaving it to end-of-file' {
        # The one thing lab 2.2 needs. Read-Host on a closed stdin throws under
        # $ErrorActionPreference = 'Stop', so an unfed prompt fails on the prompt rather than on
        # anything to do with the lab.
        $result = Invoke-LabScriptProcess -ShimPath $script:Shim `
            -ScriptPath (Join-Path $script:FixtureDir 'echoes-answer.ps1') `
            -WorkingDirectory $script:FixtureDir -TimeoutMs 60000 `
            -TranscriptPath (Join-Path $script:Scratch 'answered.log') `
            -StdinAnswers @('n')

        $result.ExitCode | Should -Be 0
        $result.Output | Should -Match 'answered:\[n\]'
    }

    It 'splats named arguments rather than quoting them onto a command line' {
        $result = Invoke-LabScriptProcess -ShimPath $script:Shim `
            -ScriptPath (Join-Path $script:FixtureDir 'takes-argument.ps1') `
            -Arguments @{ Environment = 'platform' } `
            -WorkingDirectory $script:FixtureDir -TimeoutMs 60000 `
            -TranscriptPath (Join-Path $script:Scratch 'argument.log')

        $result.Output | Should -Match 'environment:\[platform\]'
    }
}

# =============================================================================================
# Teardown
# =============================================================================================

Describe 'Teardown - order, failure handling and -WhatIf' {
    BeforeAll {
        $script:TeardownManifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = '1.3'; Lab = 'module-1-identities-governance/1.3-governance'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
        @{ Id = '2.1'; Lab = 'module-2-networking/2.1-virtual-networks';      ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
    )
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @(
        @{ Lab = 'module-1-identities-governance/1.3-governance'; Invocations = @(@{ Force = $true }); TimeoutMs = 1000 }
        @{ Lab = 'module-2-networking/2.1-virtual-networks';      Invocations = @(@{ Force = $true }); TimeoutMs = 1000
           LeavesBehind = @(@{ What = 'a name'; Why = 'a reason' }) }
    )
    ResidualSweep = @{
        BackupResourceGroupPrefix = 'AzureBackupRG_'
        AssertAbsent = @(
            @{ Kind = 'RecoveryServicesVault'; Name = 'platform-skycraft-swc-rsv'; ResourceGroup = 'platform-skycraft-swc-rg' }
        )
        ResourceGroups = @('dev-skycraft-swc-rg')
    }
    ToolingFloor = @{ AzCli = '2.75.0'; AzPowerShell = '7.5.0' }
}
'@
        # A clean subscription, as the probes see it after a successful teardown.
        $script:CleanProbes = @{
            DiagnosticTargetProbe    = { @() }
            DiagnosticSettingProbe   = { @() }
            DiagnosticSettingRemover = { 0 }
            ContextProbe             = $script:GoodContext
            ToolingFloorRunner       = { @() }
            BackupResourceGroupProbe = { @() }
            ResourceGroupProbe       = { $null }
            VaultProbe               = { $null }
            ResourceGroupRemover     = { $null }
        }
    }

    It 'runs lab 1.3 first, because it owns the locks' {
        $seen = [System.Collections.Generic.List[string]]::new()
        $runner = { param($Invocation) $seen.Add($Invocation.Lab); 0 }.GetNewClosure()

        & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:TeardownManifest `
            -TeardownRunner $runner -Confirm:$false `
            -LogDirectory $script:OfflinePaths.LogDirectory -ResultsPath $script:OfflinePaths.ResultsPath `
            @script:CleanProbes | Out-Null

        $seen[0] | Should -Be 'module-1-identities-governance/1.3-governance'
    }

    It 'exits 0 on a clean teardown' {
        & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:TeardownManifest `
            -TeardownRunner { 0 } -Confirm:$false `
            -LogDirectory $script:OfflinePaths.LogDirectory -ResultsPath $script:OfflinePaths.ResultsPath `
            @script:CleanProbes | Out-Null
        $LASTEXITCODE | Should -Be 0
    }

    It 'keeps going after a lab fails, and still removes the rest' {
        # Leaving the other labs standing because the first delete failed is how a subscription
        # accumulates the leftovers that block the next run's preflight.
        $seen = [System.Collections.Generic.List[string]]::new()
        $runner = { param($Invocation) $seen.Add($Invocation.Lab); if ($seen.Count -eq 1) { 1 } else { 0 } }.GetNewClosure()

        $result = & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:TeardownManifest `
            -TeardownRunner $runner -Confirm:$false `
            -LogDirectory $script:OfflinePaths.LogDirectory -ResultsPath $script:OfflinePaths.ResultsPath `
            @script:CleanProbes

        $seen.Count | Should -Be 2
        $result.TeardownFailedCount | Should -Be 1
    }

    It 'exits with the failure count' {
        & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:TeardownManifest `
            -TeardownRunner { 1 } -Confirm:$false `
            -LogDirectory $script:OfflinePaths.LogDirectory -ResultsPath $script:OfflinePaths.ResultsPath `
            @script:CleanProbes | Out-Null
        $LASTEXITCODE | Should -Be 2
    }

    It 'passes a -UniqueNames value to its own lab''s invocation only (#438)' {
        $manifestPath = New-FixtureManifest -Body ((Get-Content -Raw -LiteralPath $script:TeardownManifest) -replace 'SoftDeleteGuards = @\(\)', @'
SoftDeleteGuards = @()
    UniqueNames = @(
        @{ Parameter = 'AcrName'; Lab = 'module-2-networking/2.1-virtual-networks'; Default = 'devskycraftswcacr01' }
    )
'@)
        $seen = @{}
        $runner = { param($Invocation) $seen[$Invocation.Lab] = $Invocation.Arguments; 0 }.GetNewClosure()

        & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $manifestPath `
            -UniqueNames @{ AcrName = 'devskycraftswcacr01ab' } -TeardownRunner $runner -Confirm:$false `
            -LogDirectory $script:OfflinePaths.LogDirectory -ResultsPath $script:OfflinePaths.ResultsPath `
            @script:CleanProbes | Out-Null

        $seen['module-2-networking/2.1-virtual-networks'].AcrName | Should -Be 'devskycraftswcacr01ab'
        $seen['module-2-networking/2.1-virtual-networks'].Force | Should -BeTrue
        $seen['module-1-identities-governance/1.3-governance'].Keys | Should -Not -Contain 'AcrName'
    }

    It 'refuses a -UniqueNames key the manifest does not declare, and deletes nothing (#438)' {
        $ran = [System.Collections.Generic.List[string]]::new()
        $runner = { param($Invocation) $ran.Add($Invocation.Lab); 0 }.GetNewClosure()

        & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:TeardownManifest `
            -UniqueNames @{ AcrName = 'devskycraftswcacr01ab' } -TeardownRunner $runner -Confirm:$false `
            -LogDirectory $script:OfflinePaths.LogDirectory -ResultsPath $script:OfflinePaths.ResultsPath `
            @script:CleanProbes | Out-Null

        $LASTEXITCODE | Should -Be 2
        $ran.Count | Should -Be 0
    }

    It 'reports documented residue without counting it as a failure' {
        $result = & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:TeardownManifest `
            -TeardownRunner { 0 } -Confirm:$false `
            -LogDirectory $script:OfflinePaths.LogDirectory -ResultsPath $script:OfflinePaths.ResultsPath `
            @script:CleanProbes

        @($result.LeftBehind).Count | Should -Be 1
        $result.TeardownFailedCount | Should -Be 0
    }

    It 'deletes nothing under -WhatIf' {
        $ran = New-CallCounter
        $runner = { $ran.Count++; 0 }.GetNewClosure()
        $deleted = New-CallCounter
        $remover = { $deleted.Count++; $null }.GetNewClosure()

        $probes = @{} + $script:CleanProbes
        $probes.ResourceGroupRemover = $remover
        $probes.ResourceGroupProbe   = { 'still here' }
        $probes.BackupResourceGroupProbe = { @(@{ Name = 'AzureBackupRG_swedencentral_1'; SkyCraftCollections = @() }) }

        & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:TeardownManifest `
            -TeardownRunner $runner -WhatIf `
            -LogDirectory $script:OfflinePaths.LogDirectory -ResultsPath $script:OfflinePaths.ResultsPath `
            @probes | Out-Null

        $ran.Count | Should -Be 0 -Because '-WhatIf must not run a lab''s teardown script'
        $deleted.Count | Should -Be 0 -Because '-WhatIf must not delete a resource group'
    }

    It 'refuses to start on an out-of-date az CLI, and deletes nothing' {
        $ran = New-CallCounter
        $runner = { $ran.Count++; 0 }.GetNewClosure()
        $probes = @{} + $script:CleanProbes
        $probes.ToolingFloorRunner = { @(@{ Name = 'az CLI version'; Ok = $false; Detail = 'too old'; Severity = 'Info' }) }

        & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:TeardownManifest `
            -TeardownRunner $runner -Confirm:$false `
            -LogDirectory $script:OfflinePaths.LogDirectory -ResultsPath $script:OfflinePaths.ResultsPath `
            @probes | Out-Null

        $LASTEXITCODE | Should -Be 3
        $ran.Count | Should -Be 0 -Because 'learning this after fifteen labs have been removed is the failure the up-front check exists to prevent'
    }

    It 'refuses to start when the context is on the wrong subscription' {
        $probes = @{} + $script:CleanProbes
        $probes.ContextProbe = { [pscustomobject]@{ Subscription = [pscustomobject]@{ Id = 'someone-elses'; Name = 'fixture' } } }

        & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:TeardownManifest `
            -TeardownRunner { 0 } -Confirm:$false `
            -LogDirectory $script:OfflinePaths.LogDirectory -ResultsPath $script:OfflinePaths.ResultsPath `
            @probes | Out-Null

        $LASTEXITCODE | Should -Be 3
    }
}

Describe 'Teardown - the residue sweep' {
    BeforeAll {
        $script:SweepManifest = New-FixtureManifest -Body @'
@{
    Phases = @()
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @()
    ResidualSweep = @{
        BackupResourceGroupPrefix = 'AzureBackupRG_'
        AssertAbsent = @(
            @{ Kind = 'RecoveryServicesVault'; Name = 'platform-skycraft-swc-rsv'; ResourceGroup = 'platform-skycraft-swc-rg' }
        )
        ResourceGroups = @('dev-skycraft-swc-rg')
    }
    ToolingFloor = @{ AzCli = '2.75.0'; AzPowerShell = '7.5.0' }
}
'@
        $script:SweepBase = @{
            DiagnosticTargetProbe    = { @() }
            DiagnosticSettingProbe   = { @() }
            DiagnosticSettingRemover = { 0 }
            ContextProbe       = $script:GoodContext
            ToolingFloorRunner = { @() }
            TeardownRunner     = { 0 }
        }
    }

    It 'never deletes an AzureBackupRG group, whatever is in it' {
        # THE GROUP IS SHARED. An earlier version of this script deleted any AzureBackupRG_* group
        # whose contents were restore point collections and nothing else - which never asks whose
        # collections they are, and on a subscription with an unrelated protected VM would have
        # taken that workload's group with it. Lab 5.2's own teardown removes SkyCraft's
        # collections by name and deletes the group only if that leaves it empty; this script
        # checks and does not duplicate that less safely.
        $deleted = [System.Collections.Generic.List[string]]::new()
        $probes = @{} + $script:SweepBase
        $probes.BackupResourceGroupProbe = { @(@{ Name = 'AzureBackupRG_swedencentral_1'; SkyCraftCollections = @() }) }
        $probes.ResourceGroupRemover = { param($Name) $deleted.Add($Name); $null }.GetNewClosure()
        $probes.ResourceGroupProbe = { $null }
        $probes.VaultProbe = { $null }

        & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:SweepManifest `
            -Confirm:$false -LogDirectory $script:OfflinePaths.LogDirectory `
            -ResultsPath $script:OfflinePaths.ResultsPath @probes | Out-Null

        @($deleted) | Should -Not -Contain 'AzureBackupRG_swedencentral_1'
    }

    It 'passes when the shared group survives with none of our collections in it' {
        # Something else in the subscription is using it. Asserting the group away would fail on a
        # subscription that is doing nothing wrong.
        $probes = @{} + $script:SweepBase
        $probes.BackupResourceGroupProbe = { @(@{ Name = 'AzureBackupRG_swedencentral_1'; SkyCraftCollections = @() }) }
        $probes.ResourceGroupRemover = { $null }
        $probes.ResourceGroupProbe = { $null }
        $probes.VaultProbe = { $null }

        $result = & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:SweepManifest `
            -Confirm:$false -LogDirectory $script:OfflinePaths.LogDirectory `
            -ResultsPath $script:OfflinePaths.ResultsPath @probes

        $result.AssertionFailedCount | Should -Be 0
    }

    It 'fails when a SkyCraft restore point collection is still parked in one' {
        # Our contribution surviving means lab 5.2's teardown did not finish, and the assertion
        # names that lab rather than leaving someone to work it out.
        $probes = @{} + $script:SweepBase
        $probes.BackupResourceGroupProbe = {
            @(@{ Name = 'AzureBackupRG_swedencentral_1'; SkyCraftCollections = @('AzureBackup_dev-skycraft-swc-auth-vm_77021405') })
        }
        $probes.ResourceGroupRemover = { $null }
        $probes.ResourceGroupProbe = { $null }
        $probes.VaultProbe = { $null }

        $result = & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:SweepManifest `
            -Confirm:$false -LogDirectory $script:OfflinePaths.LogDirectory `
            -ResultsPath $script:OfflinePaths.ResultsPath @probes

        $result.AssertionFailedCount | Should -BeGreaterThan 0
        @($result.Assertions | Where-Object { -not $_.Ok })[0].Detail | Should -Match 'Lab 5\.2'
    }

    It 'fails when a vault survived, rather than recording it as expected residue' {
        # The correction issue #73 carries: a surviving vault is a failure. Treating it as residue
        # is how this repository spent months believing in a 14-day wait that was not there.
        $probes = @{} + $script:SweepBase
        $probes.BackupResourceGroupProbe = { @() }
        $probes.ResourceGroupRemover = { $null }
        $probes.ResourceGroupProbe = { $null }
        $probes.VaultProbe = { 'the vault is still here' }

        $result = & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:SweepManifest `
            -Confirm:$false -LogDirectory $script:OfflinePaths.LogDirectory `
            -ResultsPath $script:OfflinePaths.ResultsPath @probes

        $result.AssertionFailedCount | Should -BeGreaterThan 0
        $LASTEXITCODE | Should -BeGreaterThan 0
    }

    It 'fails when a lab resource group survived' {
        $probes = @{} + $script:SweepBase
        $probes.BackupResourceGroupProbe = { @() }
        $probes.ResourceGroupRemover = { $null }
        # Present before the delete and still present after it: a delete that reported success and
        # did not happen.
        $probes.ResourceGroupProbe = { 'still here' }
        $probes.VaultProbe = { $null }

        $result = & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:SweepManifest `
            -Confirm:$false -LogDirectory $script:OfflinePaths.LogDirectory `
            -ResultsPath $script:OfflinePaths.ResultsPath @probes

        $result.AssertionFailedCount | Should -BeGreaterThan 0
    }

    It 'passes every assertion on a subscription that really is clean' {
        $probes = @{} + $script:SweepBase
        $probes.BackupResourceGroupProbe = { @() }
        $probes.ResourceGroupRemover = { $null }
        $probes.ResourceGroupProbe = { $null }
        $probes.VaultProbe = { $null }

        $result = & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:SweepManifest `
            -Confirm:$false -LogDirectory $script:OfflinePaths.LogDirectory `
            -ResultsPath $script:OfflinePaths.ResultsPath @probes

        $result.AssertionFailedCount | Should -Be 0
        @($result.Assertions | Where-Object { -not $_.Ok }) | Should -BeNullOrEmpty
    }

    It 'skips the sweep and the assertions for a partial teardown' {
        # A subscription that still holds the other labs on purpose is not one to assert empty.
        $deleted = New-CallCounter
        $partialManifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = '2.1'; Lab = 'module-2-networking/2.1-virtual-networks'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
    )
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @(
        @{ Lab = 'module-2-networking/2.1-virtual-networks'; Invocations = @(@{ Force = $true }); TimeoutMs = 1000 }
    )
    ResidualSweep = @{
        BackupResourceGroupPrefix = 'AzureBackupRG_'
        AssertAbsent = @(@{ Kind = 'RecoveryServicesVault'; Name = 'platform-skycraft-swc-rsv'; ResourceGroup = 'platform-skycraft-swc-rg' })
        ResourceGroups = @('dev-skycraft-swc-rg')
    }
    ToolingFloor = @{ AzCli = '2.75.0'; AzPowerShell = '7.5.0' }
}
'@
        $probes = @{} + $script:SweepBase
        $probes.BackupResourceGroupProbe = { @() }
        $probes.ResourceGroupRemover = { $deleted.Count++; $null }.GetNewClosure()
        $probes.ResourceGroupProbe = { 'still here' }
        $probes.VaultProbe = { 'still here' }

        $result = & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $partialManifest `
            -Labs '2.1' -Confirm:$false -LogDirectory $script:OfflinePaths.LogDirectory `
            -ResultsPath $script:OfflinePaths.ResultsPath @probes

        $deleted.Count | Should -Be 0
        @($result.Assertions).Count | Should -Be 0
        $LASTEXITCODE | Should -Be 0
    }
}

Describe 'Teardown - a check that fails is not "gone" (#290)' {
    # Until #290 the default probes looked up with -ErrorAction SilentlyContinue: a check that
    # failed - a 403, throttling, a transient ARM error - returned nothing, and nothing passed as
    # "gone". A probe now throws when it cannot tell, and the teardown reports that as a failure.
    BeforeAll {
        $script:CheckManifest = New-FixtureManifest -Body @'
@{
    Phases = @()
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @()
    ResidualSweep = @{
        BackupResourceGroupPrefix = 'AzureBackupRG_'
        AssertAbsent = @(
            @{ Kind = 'RecoveryServicesVault'; Name = 'platform-skycraft-swc-rsv'; ResourceGroup = 'platform-skycraft-swc-rg' }
            @{ Kind = 'DataProtectionBackupVault'; Name = 'platform-skycraft-swc-bv'; ResourceGroup = 'platform-skycraft-swc-rg' }
        )
        ResourceGroups = @('dev-skycraft-swc-rg')
    }
    ToolingFloor = @{ AzCli = '2.75.0'; AzPowerShell = '7.5.0' }
}
'@
        $script:CheckBase = @{
            DiagnosticTargetProbe    = { @() }
            DiagnosticSettingProbe   = { @() }
            DiagnosticSettingRemover = { 0 }
            ContextProbe             = $script:GoodContext
            ToolingFloorRunner       = { @() }
            TeardownRunner           = { 0 }
            BackupResourceGroupProbe = { @() }
            ResourceGroupProbe       = { $null }
            VaultProbe               = { $null }
            ResourceGroupRemover     = { $null }
        }

        function Invoke-RemoveCycleCheck {
            param([hashtable]$Probes)
            & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:CheckManifest `
                -Confirm:$false -LogDirectory $script:OfflinePaths.LogDirectory `
                -ResultsPath $script:OfflinePaths.ResultsPath @Probes
        }

        # The shipped default of one probe, lifted from the script's own param block: the code
        # under test is the real default, and a call that forgets to pass it still meets the poison.
        $script:RemoveCycleAst = [System.Management.Automation.Language.Parser]::ParseFile($script:RemoveCycle, [ref]$null, [ref]$null)
        function Get-DefaultProbe {
            param([Parameter(Mandatory)][string]$Name)
            $parameter = @($script:RemoveCycleAst.ParamBlock.Parameters | Where-Object { $_.Name.VariablePath.UserPath -eq $Name })[0]
            $parameter.DefaultValue.ScriptBlock.GetScriptBlock()
        }
    }

    Context 'the teardown reports a probe that throws' {

        It 'fails the vault assertion when the vault cannot be checked' {
            $probes = @{} + $script:CheckBase
            $probes.VaultProbe = { throw 'AuthorizationFailed: no read on the vault' }

            $result = Invoke-RemoveCycleCheck -Probes $probes

            $failed = @($result.Assertions | Where-Object { -not $_.Ok })
            $failed.Count | Should -Be 2 -Because 'both vaults are unchecked, so neither passes as gone'
            $failed[0].Detail | Should -Match "Could not check whether RecoveryServicesVault 'platform-skycraft-swc-rsv'.*AuthorizationFailed"
            $LASTEXITCODE | Should -Be 2
        }

        It 'fails the restore point assertion when the backup groups cannot be checked' {
            $probes = @{} + $script:CheckBase
            $probes.BackupResourceGroupProbe = { throw 'TooManyRequests' }

            $result = Invoke-RemoveCycleCheck -Probes $probes

            $failed = @($result.Assertions | Where-Object { -not $_.Ok })
            $failed.Count | Should -Be 1
            $failed[0].Name   | Should -Be 'no SkyCraft restore point collection left'
            $failed[0].Detail | Should -Match 'Could not check the AzureBackupRG_\* groups.*TooManyRequests'
            $LASTEXITCODE | Should -Be 1
        }

        It 'neither deletes nor passes a resource group whose existence cannot be checked' {
            $deleted = New-CallCounter
            $probes = @{} + $script:CheckBase
            $probes.ResourceGroupProbe   = { throw 'AuthorizationFailed: no read on the group' }
            $probes.ResourceGroupRemover = { $deleted.Count++; $null }.GetNewClosure()

            $result = Invoke-RemoveCycleCheck -Probes $probes

            $deleted.Count | Should -Be 0 -Because 'a check that failed is no licence to delete'
            $result.TeardownFailedCount | Should -Be 1 -Because 'the sweep could not check the group'
            @($result.Teardowns | Where-Object { $_.Status -eq 'Failed' })[0].Detail | Should -Match 'could not check whether it exists'
            @($result.Assertions | Where-Object { -not $_.Ok }).Count | Should -Be 1 -Because 'the assertion could not check it either'
            $LASTEXITCODE | Should -Be 2
        }
    }

    Context 'the default probes throw when the lookup fails, and list and pick by name' {

        AfterEach {
            Restore-AzPoison -Name 'Get-AzResourceGroup', 'Get-AzResource', 'Get-AzRecoveryServicesVault', 'Get-AzDataProtectionBackupVault'
        }

        It 'the resource group probe throws when the groups cannot be listed' {
            Use-AzStub -Name 'Get-AzResourceGroup' -Fail
            $probe = Get-DefaultProbe -Name 'ResourceGroupProbe'
            { & $probe 'dev-skycraft-swc-rg' } | Should -Throw -ExpectedMessage '*does not have authorization*'
        }

        It 'the resource group probe finds a group by name in the listing, and nothing for a missing one' {
            Use-AzStub -Name 'Get-AzResourceGroup' -Value @(
                [pscustomobject]@{ ResourceGroupName = 'dev-skycraft-swc-rg' }
                [pscustomobject]@{ ResourceGroupName = 'unrelated-rg' })
            $probe = Get-DefaultProbe -Name 'ResourceGroupProbe'
            @(& $probe 'dev-skycraft-swc-rg').Count  | Should -Be 1
            @(& $probe 'prod-skycraft-swc-rg').Count | Should -Be 0
        }

        It 'the vault probe throws when the <Kind> vaults cannot be listed' -ForEach @(
            @{ Kind = 'RecoveryServicesVault';     Command = 'Get-AzRecoveryServicesVault' }
            @{ Kind = 'DataProtectionBackupVault'; Command = 'Get-AzDataProtectionBackupVault' }
        ) {
            Use-AzStub -Name $Command -Fail
            $probe = Get-DefaultProbe -Name 'VaultProbe'
            { & $probe @{ Kind = $Kind; Name = 'platform-skycraft-swc-v'; ResourceGroup = 'platform-skycraft-swc-rg' } } |
                Should -Throw -ExpectedMessage '*does not have authorization*'
        }

        It 'the vault probe picks the vault by group and name from the subscription''s vaults' {
            Use-AzStub -Name 'Get-AzRecoveryServicesVault' -Value @(
                [pscustomobject]@{ Name = 'platform-skycraft-swc-rsv'; ResourceGroupName = 'someone-elses-rg' }
                [pscustomobject]@{ Name = 'platform-skycraft-swc-rsv'; ResourceGroupName = 'platform-skycraft-swc-rg' })
            Use-AzStub -Name 'Get-AzDataProtectionBackupVault' -Value @(
                [pscustomobject]@{ Name = 'platform-skycraft-swc-bv'; Id = '/subscriptions/fixture-subscription/resourceGroups/someone-elses-rg/providers/Microsoft.DataProtection/backupVaults/platform-skycraft-swc-bv' })
            $probe = Get-DefaultProbe -Name 'VaultProbe'
            @(& $probe @{ Kind = 'RecoveryServicesVault'; Name = 'platform-skycraft-swc-rsv'; ResourceGroup = 'platform-skycraft-swc-rg' }).Count | Should -Be 1
            @(& $probe @{ Kind = 'DataProtectionBackupVault'; Name = 'platform-skycraft-swc-bv'; ResourceGroup = 'platform-skycraft-swc-rg' }).Count | Should -Be 0
        }

        It 'the restore point probe throws when the collections cannot be listed' {
            Use-AzStub -Name 'Get-AzResource' -Fail
            $probe = Get-DefaultProbe -Name 'BackupResourceGroupProbe'
            { & $probe 'AzureBackupRG_' } | Should -Throw -ExpectedMessage '*does not have authorization*'
        }

        It 'the restore point probe reports only SkyCraft collections in the prefixed groups' {
            Use-AzStub -Name 'Get-AzResource' -Value @(
                [pscustomobject]@{ Name = 'AzureBackup_dev-skycraft-swc-auth-vm_1'; ResourceGroupName = 'AzureBackupRG_swedencentral_1'; ResourceType = 'Microsoft.Compute/restorePointCollections' }
                [pscustomobject]@{ Name = 'AzureBackup_unrelated-vm_2';             ResourceGroupName = 'AzureBackupRG_swedencentral_1'; ResourceType = 'Microsoft.Compute/restorePointCollections' }
                [pscustomobject]@{ Name = 'AzureBackup_prod-skycraft-swc-auth-vm_3'; ResourceGroupName = 'skycraft-snapshots-rg';         ResourceType = 'Microsoft.Compute/restorePointCollections' })
            $probe = Get-DefaultProbe -Name 'BackupResourceGroupProbe'
            $groups = @(& $probe 'AzureBackupRG_')
            $groups.Count | Should -Be 1
            $groups[0].Name | Should -Be 'AzureBackupRG_swedencentral_1'
            @($groups[0].SkyCraftCollections) | Should -Be @('AzureBackup_dev-skycraft-swc-auth-vm_1')
        }

        It 'a teardown on the default probes fails its assertions when every check fails' {
            Use-AzStub -Name 'Get-AzResourceGroup' -Fail
            Use-AzStub -Name 'Get-AzResource' -Fail
            Use-AzStub -Name 'Get-AzRecoveryServicesVault' -Fail
            Use-AzStub -Name 'Get-AzDataProtectionBackupVault' -Fail
            $deleted = New-CallCounter
            $probes = @{} + $script:CheckBase
            $probes.ResourceGroupProbe       = Get-DefaultProbe -Name 'ResourceGroupProbe'
            $probes.VaultProbe               = Get-DefaultProbe -Name 'VaultProbe'
            $probes.BackupResourceGroupProbe = Get-DefaultProbe -Name 'BackupResourceGroupProbe'
            $probes.ResourceGroupRemover     = { $deleted.Count++; $null }.GetNewClosure()

            $result = Invoke-RemoveCycleCheck -Probes $probes

            $deleted.Count | Should -Be 0
            $result.AssertionFailedCount | Should -Be 4 -Because 'two vaults, the restore points and one group: none of them could be checked'
            $result.TeardownFailedCount  | Should -Be 1
            $LASTEXITCODE | Should -Be 5
        }
    }
}

Describe 'Preflight - selected lab requirements and guarded names' {
    # Until #290 the default LeftoverProbe listed with -ErrorAction SilentlyContinue: a listing that
    # failed returned nothing, and the leftovers check reported every guarded name clear.
    BeforeAll {
        $script:SshKey = Join-Path $script:Scratch 'preflight-key.pub'
        Set-Content -LiteralPath $script:SshKey -Value 'ssh-ed25519 fixture'

        # Every check before 'leftovers' passes, so the leftovers answer is the one under test.
        $script:PreflightBase = @{
            SubscriptionId    = 'fixture-subscription'
            Guards            = @(
                @{ Kind = 'KeyVault';     Name = 'dev-skycraft-swc-kv';       ResourceGroup = 'dev-skycraft-swc-rg' }
                @{ Kind = 'LogAnalytics'; Name = 'platform-skycraft-swc-law'; ResourceGroup = 'platform-skycraft-swc-rg' }
            )
            SshKeyPath        = $script:SshKey
            LockPath          = (Join-Path $script:Scratch 'preflight-lock.json')
            ContextProbe      = $script:GoodContext
            PermissionProbe   = { @(@{ actions = @('*'); notActions = @() }) }
            CommandProbe      = { $true }
            BicepVersionProbe = { 'Bicep CLI version 0.0.0 (fixture)' }
            CanaryProbe       = { $true }
        }

        # The shipped default, lifted from Test-LabCyclePreflight's param block for the shape tests.
        $moduleAst = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $script:ToolsDir 'LabCycle.psm1'), [ref]$null, [ref]$null)
        $preflightAst = @($moduleAst.FindAll({
            $args[0] -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $args[0].Name -eq 'Test-LabCyclePreflight'
        }, $true))[0]
        $script:DefaultLeftoverProbe = @($preflightAst.Body.ParamBlock.Parameters |
            Where-Object { $_.Name.VariablePath.UserPath -eq 'LeftoverProbe' })[0].DefaultValue.ScriptBlock.GetScriptBlock()
    }

    AfterEach {
        Restore-AzPoison -Name 'Get-AzAccessToken', 'Get-AzKeyVault', 'Get-AzResource'
    }

    It 'checks selected lab tokens when <Case>' -ForEach @(
        @{ Case = 'both tokens are present'; Missing = @(); Fails = $false; TimesOut = $false }
        @{ Case = 'Graph is missing'; Missing = @('MSGraph'); Fails = $false; TimesOut = $false }
        @{ Case = 'Log Analytics is missing'; Missing = @('OperationalInsights'); Fails = $false; TimesOut = $false }
        @{ Case = 'both tokens are missing'; Missing = @('MSGraph', 'OperationalInsights'); Fails = $false; TimesOut = $false }
        @{ Case = 'the Graph probe throws'; Missing = @('MSGraph'); Fails = $true; TimesOut = $false }
        @{ Case = 'the Graph probe times out'; Missing = @('MSGraph'); Fails = $false; TimesOut = $true }
    ) {
        $probes = @{} + $script:PreflightBase
        $probes.LeftoverProbe = { @() }
        $manifest = Import-PowerShellDataFile -LiteralPath (Join-Path $script:ToolsDir 'lab-cycle-manifest.psd1')
        $probes.TokenRequirements = $manifest.TokenRequirements
        $probes.SelectedPhaseIds = @('1.2', '5.1', '5.2')
        $calls = [System.Collections.Generic.List[string]]::new()
        $probes.TokenProbe = {
            param($ResourceTypeName)
            $calls.Add($ResourceTypeName)
            if ($ResourceTypeName -eq 'MSGraph') {
                if ($Fails) { throw 'sensitive fixture error' }
                if ($TimesOut) { throw [System.TimeoutException]::new('sensitive fixture error') }
            }
            $ResourceTypeName -notin $Missing
        }.GetNewClosure()

        $results = @(Test-LabCyclePreflight @probes)

        $calls.ToArray() | Should -Be @('MSGraph', 'OperationalInsights')
        $check = $results | Where-Object Name -eq 'lab tokens'
        $check.Ok | Should -Be ($Missing.Count -eq 0)
        if ($Missing -contains 'MSGraph') {
            $check.Detail | Should -Match 'Microsoft Graph token missing for labs 1\.2, 5\.2'
            $check.Detail | Should -Not -Match '1\.2r'
        }
        else { $check.Detail | Should -Not -Match 'Microsoft Graph token missing' }
        if ($Missing -contains 'OperationalInsights') {
            $check.Detail | Should -Match 'Log Analytics token missing for labs 5\.1'
        }
        else { $check.Detail | Should -Not -Match 'Log Analytics token missing' }
        if ($Fails) { $check.Detail | Should -Match 'probe failed' }
        if ($TimesOut) {
            $check.Detail | Should -Match 'probe timed out'
            $check.Abandoned | Should -BeFalse -Because 'only the default probe leaves a thread behind, so only it may end the process'
        }
        $check.Detail | Should -Not -Match 'sensitive fixture error'
        if ($Missing.Count -eq 0) { $results[-1].Name | Should -Be 'pester canary' }
        else { $results[-1].Name | Should -Be 'lab tokens' }
    }

    It 'leaves preflight results unchanged when no selected lab needs a token' {
        $probes = @{} + $script:PreflightBase
        $probes.LeftoverProbe = { @() }
        $baseline = @(Test-LabCyclePreflight @probes)
        $manifest = Import-PowerShellDataFile -LiteralPath (Join-Path $script:ToolsDir 'lab-cycle-manifest.psd1')
        $calls = New-CallCounter
        $probe = { $calls.Count++; $false }.GetNewClosure()

        $results = @(Test-LabCyclePreflight @probes -TokenRequirements $manifest.TokenRequirements `
            -SelectedPhaseIds '1.3' -TokenProbe $probe)

        $calls.Count | Should -Be 0
        ConvertTo-Json -InputObject $results -Compress | Should -Be (ConvertTo-Json -InputObject $baseline -Compress)
    }

    It 'the default probe returns token availability without including the value in its result' {
        Use-AzStub -Name 'Get-AzAccessToken' -Value ([pscustomobject]@{ Token = 'sensitive fixture value' })
        $probes = @{} + $script:PreflightBase
        $probes.LeftoverProbe = { @() }
        $manifest = Import-PowerShellDataFile -LiteralPath (Join-Path $script:ToolsDir 'lab-cycle-manifest.psd1')

        $results = @(Test-LabCyclePreflight @probes -TokenRequirements $manifest.TokenRequirements -SelectedPhaseIds '1.2r' *>&1)

        ($results | Where-Object Name -eq 'lab tokens').Ok | Should -BeTrue
        ConvertTo-Json -InputObject $results -Compress | Should -Not -Match 'sensitive fixture value'
    }

    It 'the default probe treats a token that has expired or is about to as missing' -ForEach @(
        @{ Case = 'expired five minutes ago'; Minutes = -5; Ok = $false }
        @{ Case = 'expires in one minute'; Minutes = 1; Ok = $false }
        @{ Case = 'valid for an hour'; Minutes = 60; Ok = $true }
    ) {
        $expires = [DateTimeOffset]::UtcNow.AddMinutes($Minutes)
        Use-AzStub -Name 'Get-AzAccessToken' -Value ([pscustomobject]@{ Token = 'sensitive fixture value'; ExpiresOn = $expires })
        $probes = @{} + $script:PreflightBase
        $probes.LeftoverProbe = { @() }
        $manifest = Import-PowerShellDataFile -LiteralPath (Join-Path $script:ToolsDir 'lab-cycle-manifest.psd1')

        $results = @(Test-LabCyclePreflight @probes -TokenRequirements $manifest.TokenRequirements -SelectedPhaseIds '5.1')

        ($results | Where-Object Name -eq 'lab tokens').Ok | Should -Be $Ok
    }

    It 'the default probe gives up after its limit while the token call is still blocked' {
        # A compiled cmdlet, as the real one is: a PowerShell function stub is bound to this
        # session and cannot be stopped from another runspace. It blocks for 6 s, past the probe's
        # return; only the probe is timed.
        $source = 'using System.Management.Automation; [Cmdlet("Get", "AzAccessToken")] public class BlockedAzToken : PSCmdlet { [Parameter] public string ResourceTypeName; [Parameter] public SwitchParameter AsSecureString; protected override void ProcessRecord() { InvokeCommand.InvokeScript("Start-Sleep -Seconds 6"); } }'
        $blocked = Add-Type -TypeDefinition $source -ReferencedAssemblies ([System.Management.Automation.PSCmdlet].Assembly.Location) -PassThru
        $module = Import-Module -Assembly $blocked[0].Assembly -Global -PassThru
        Remove-Item -LiteralPath 'Function:\Get-AzAccessToken'   # a function would win over the cmdlet
        $probes = @{} + $script:PreflightBase
        $probes.LeftoverProbe = { @() }
        $manifest = Import-PowerShellDataFile -LiteralPath (Join-Path $script:ToolsDir 'lab-cycle-manifest.psd1')
        $watch = [System.Diagnostics.Stopwatch]::StartNew()

        try {
            $results = @(Test-LabCyclePreflight @probes -TokenRequirements $manifest.TokenRequirements `
                -SelectedPhaseIds '5.1' -TokenTimeoutSeconds 1)
        }
        finally { $watch.Stop(); Remove-Module -ModuleInfo $module -Force }

        $check = $results | Where-Object Name -eq 'lab tokens'
        $check.Ok | Should -BeFalse
        $check.Detail | Should -Match 'probe timed out'
        $check.Abandoned | Should -BeTrue -Because 'the orchestrator ends the process when a probe thread is left behind'
        $watch.Elapsed.TotalSeconds | Should -BeLessThan 4
    }

    It 'the default probe reports an error the token cmdlet wrote as a failed probe, not a missing token' {
        $source = 'using System.Management.Automation; [Cmdlet("Get", "AzAccessToken")] public class FailedAzToken : PSCmdlet { [Parameter] public string ResourceTypeName; [Parameter] public SwitchParameter AsSecureString; protected override void ProcessRecord() { WriteError(new ErrorRecord(new System.InvalidOperationException("sensitive fixture error"), "Fixture", ErrorCategory.InvalidOperation, null)); } }'
        $failed = Add-Type -TypeDefinition $source -ReferencedAssemblies ([System.Management.Automation.PSCmdlet].Assembly.Location) -PassThru
        $module = Import-Module -Assembly $failed[0].Assembly -Global -PassThru
        Remove-Item -LiteralPath 'Function:\Get-AzAccessToken'
        $probes = @{} + $script:PreflightBase
        $probes.LeftoverProbe = { @() }
        $manifest = Import-PowerShellDataFile -LiteralPath (Join-Path $script:ToolsDir 'lab-cycle-manifest.psd1')

        try {
            $results = @(Test-LabCyclePreflight @probes -TokenRequirements $manifest.TokenRequirements -SelectedPhaseIds '5.1')
        }
        finally { Remove-Module -ModuleInfo $module -Force }

        $check = $results | Where-Object Name -eq 'lab tokens'
        $check.Ok | Should -BeFalse
        $check.Detail | Should -Match 'probe failed'
        $check.Detail | Should -Not -Match 'sensitive fixture error'
    }

    It 'asks for a Graph token for <Phase> only when <Case>' -ForEach @(
        @{ Phase = '1.2'; Case = 'the run tears down'; Cleanup = $true; Env = @{}; Asked = $true }
        @{ Phase = '1.2'; Case = 'the run tears down (not with -SkipCleanup)'; Cleanup = $false; Env = @{}; Asked = $false }
        @{ Phase = '1.2r'; Case = 'the run tears down (always, even with -SkipCleanup)'; Cleanup = $false; Env = @{}; Asked = $true }
        @{ Phase = '1.1'; Case = 'SKYCRAFT_GRAPH_FROM_AZ is set'; Cleanup = $true; Env = @{ SKYCRAFT_GRAPH_FROM_AZ = '1' }; Asked = $true }
        @{ Phase = '1.1'; Case = 'it takes the Az token (nothing set: it signs in on its own)'; Cleanup = $true; Env = @{}; Asked = $false }
        @{ Phase = '1.1'; Case = 'it takes the Az token (a blank SKYCRAFT_GRAPH_FROM_AZ is not set)'; Cleanup = $true; Env = @{ SKYCRAFT_GRAPH_FROM_AZ = '   ' }; Asked = $false }
        @{ Phase = '1.1'; Case = 'it takes the Az token (an app credential wins over SKYCRAFT_GRAPH_FROM_AZ)'; Cleanup = $true; Env = @{ SKYCRAFT_GRAPH_FROM_AZ = '1'; SKYCRAFT_GRAPH_CLIENT_ID = 'fixture' }; Asked = $false }
        @{ Phase = '1.1'; Case = 'it takes the Az token (Cloud Shell does, without SKYCRAFT_GRAPH_FROM_AZ)'; Cleanup = $true; Env = @{ POWERSHELL_DISTRIBUTION_CHANNEL = 'CloudShell' }; Asked = $true }
    ) {
        $names = 'SKYCRAFT_GRAPH_FROM_AZ', 'SKYCRAFT_GRAPH_CLIENT_ID', 'SKYCRAFT_GRAPH_CLIENT_SECRET', 'SKYCRAFT_GRAPH_CERT_THUMBPRINT', 'POWERSHELL_DISTRIBUTION_CHANNEL', 'AZUREPS_HOST_ENVIRONMENT'
        $saved = @{}
        foreach ($name in $names) { $saved[$name] = [Environment]::GetEnvironmentVariable($name); [Environment]::SetEnvironmentVariable($name, $null) }
        try {
            foreach ($name in $Env.Keys) { [Environment]::SetEnvironmentVariable($name, $Env[$name]) }
            $probes = @{} + $script:PreflightBase
            $probes.LeftoverProbe = { @() }
            $manifest = Import-PowerShellDataFile -LiteralPath (Join-Path $script:ToolsDir 'lab-cycle-manifest.psd1')
            $calls = New-CallCounter
            $probe = { $calls.Count++; $false }.GetNewClosure()

            $results = @(Test-LabCyclePreflight @probes -TokenRequirements $manifest.TokenRequirements `
                -SelectedPhaseIds $Phase -CleanupPlanned $Cleanup -TokenProbe $probe)

            $calls.Count | Should -Be ([int]$Asked)
            ($results | Where-Object Name -eq 'lab tokens').Ok -eq $false | Should -Be $Asked
        }
        finally { foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name, $saved[$name]) } }
    }

    It 'lets -Labs 1.2 -SkipCleanup run without a Graph token' {
        $manifestPath = Join-Path $script:ToolsDir 'lab-cycle-manifest.psd1'
        $ran = New-CallCounter
        $runner = { $ran.Count++; 0 }.GetNewClosure()

        # The deploy permission check comes right after the token check, so reaching its
        # (poisoned) probe shows the token check let the run through.
        $hits = Measure-PoisonHit {
            $script:CycleOutput = & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $manifestPath `
                -Labs '1.2' -PhaseRunner $runner -PreflightRunner $null `
                -TokenProbe { $false } -ContextProbe $script:GoodContext -Yes -SkipCleanup @script:OfflinePaths 6>&1
        }

        $hits | Should -Contain 'Invoke-AzRestMethod'
        $script:CycleOutput -join "`n" | Should -Not -Match 'token missing'
    }

    It 'does not ask for a token for a phase that -Resume skips' {
        $manifestPath = Join-Path $script:ToolsDir 'lab-cycle-manifest.psd1'
        $paths = @{} + $script:OfflinePaths
        $paths.StatePath = Join-Path $script:Scratch "state-$([guid]::NewGuid().ToString('N')).json"
        $state = @{ SubscriptionId = 'fixture-subscription'; Phases = @{ '5.2' = @{ Status = 'Succeeded' } } }
        Set-Content -LiteralPath $paths.StatePath -Value (ConvertTo-Json -InputObject $state -Depth 4)
        $asked = New-CallCounter
        $probe = { $asked.Count++; $false }.GetNewClosure()

        $hits = Measure-PoisonHit {
            $script:CycleOutput = & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $manifestPath `
                -Labs '5.2' -PhaseRunner { 0 } -PreflightRunner $null -TokenProbe $probe `
                -ContextProbe $script:GoodContext -Yes -SkipCleanup -Resume @paths 6>&1
        }

        $asked.Count | Should -Be 0
        $hits | Should -Contain 'Invoke-AzRestMethod'
    }

    It 'asks for the Graph token the teardown of <Phase> needs, though -Resume skips the phase' -ForEach @(
        @{ Phase = '1.2' }
        @{ Phase = '1.2r' }
    ) {
        $paths = @{} + $script:OfflinePaths
        $paths.StatePath = Join-Path $script:Scratch "state-$([guid]::NewGuid().ToString('N')).json"
        $state = @{ SubscriptionId = 'fixture-subscription'; Phases = @{ $Phase = @{ Status = 'Succeeded' } } }
        Set-Content -LiteralPath $paths.StatePath -Value (ConvertTo-Json -InputObject $state -Depth 4)

        $null = Measure-PoisonHit {
            $script:CycleOutput = & $script:InvokeCycle -SubscriptionId 'fixture-subscription' `
                -ManifestPath (Join-Path $script:ToolsDir 'lab-cycle-manifest.psd1') `
                -Labs $Phase -PhaseRunner { 0 } -PreflightRunner $null -TokenProbe { $false } `
                -ContextProbe $script:GoodContext -Yes -Resume @paths 6>&1
        }

        $script:CycleOutput -join "`n" | Should -Match "Microsoft Graph token missing for labs $([regex]::Escape($Phase))"
    }

    It 'ends the process with exit 3 after an abandoned probe, even when GITHUB_OUTPUT cannot be written' {
        # A child process, because the hard exit would end this one. The runspace it leaves blocked
        # for 60 s is what a normal exit waits for; the output path is a directory.
        $child = Join-Path $script:Scratch 'abandoned-probe.ps1'
        Set-Content -LiteralPath $child -Value @'
param($Cycle, $Manifest, $Scratch)
$env:GITHUB_OUTPUT = $Scratch
$probe = {
    $worker = [powershell]::Create().AddScript('[System.Threading.Thread]::Sleep(60000)')
    $null = $worker.BeginInvoke()
    $timeout = [System.TimeoutException]::new()
    $timeout.Data['Abandoned'] = $true
    throw $timeout
}
$context = { [pscustomobject]@{ Subscription = [pscustomobject]@{ Id = 'fixture-subscription'; Name = 'fixture' } } }
& $Cycle -SubscriptionId 'fixture-subscription' -ManifestPath $Manifest -Labs '5.1' -OpsEmail 'ops@example.com' `
    -PhaseRunner { 0 } -TokenProbe $probe -ContextProbe $context -Yes -SkipCleanup `
    -LogDirectory "$Scratch/logs" -ReportPath "$Scratch/r.md" -ResultsPath "$Scratch/r.jsonl" `
    -LockPath "$Scratch/child-lock.json" -StatePath "$Scratch/child-state.json"
'@
        $watch = [System.Diagnostics.Stopwatch]::StartNew()
        $output = & pwsh -NoProfile -File $child $script:InvokeCycle (Join-Path $script:ToolsDir 'lab-cycle-manifest.psd1') $script:Scratch 2>&1
        $code = $LASTEXITCODE

        $output -join "`n" | Should -Match 'probe timed out'
        $code | Should -Be 3
        $watch.Elapsed.TotalSeconds | Should -BeLessThan 40
    }

    It 'stops with exit 3 before printing the plan or running a phase when <Token> is missing' -ForEach @(
        @{ Phase = '1.2r'; Token = 'Microsoft Graph' }
        @{ Phase = '5.1'; Token = 'Log Analytics' }
    ) {
        $manifestPath = Join-Path $script:ToolsDir 'lab-cycle-manifest.psd1'
        $ran = New-CallCounter
        $runner = { $ran.Count++; 0 }.GetNewClosure()

        $output = & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $manifestPath `
            -Labs $Phase -OpsEmail 'ops@example.com' -PhaseRunner $runner -PreflightRunner $null `
            -TokenProbe { $false } -ContextProbe $script:GoodContext -Yes -SkipCleanup @script:OfflinePaths 6>&1
        $code = $LASTEXITCODE

        $code | Should -Be 3
        $ran.Count | Should -Be 0
        $output -join "`n" | Should -Match "\[STOP\].*$Token token missing for labs $([regex]::Escape($Phase))"
        $output -join "`n" | Should -Not -Match '(?m)^  Plan\s*$'
    }

    It 'stops at the ssh key check when a selected lab needs the key and it is missing' {
        $probes = @{} + $script:PreflightBase
        $probes.SshKeyPath = Join-Path $script:Scratch 'no-such-key.pub'

        $results = @(Test-LabCyclePreflight @probes)

        $results[-1].Name | Should -Be 'ssh key'
        $results[-1].Ok   | Should -BeFalse
    }

    It 'passes the ssh key check, saying so, when no selected lab needs the key (#415)' {
        $probes = @{} + $script:PreflightBase
        $probes.SshKeyPath    = Join-Path $script:Scratch 'no-such-key.pub'
        $probes.RequireSshKey = $false
        $probes.LeftoverProbe = { @() }

        $results = @(Test-LabCyclePreflight @probes)

        ($results | Where-Object Name -eq 'ssh key').Ok | Should -BeTrue
        ($results | Where-Object Name -eq 'ssh key').Detail | Should -Match 'not needed'
        $results[-1].Name | Should -Be 'pester canary' -Because 'the run went on to the last check'
    }

    It 'stops at the leftovers check when the probe throws, and runs nothing after it' {
        $probes = @{} + $script:PreflightBase
        $probes.LeftoverProbe = { throw 'TooManyRequests: try again later' }

        $results = @(Test-LabCyclePreflight @probes)

        $results[-1].Name   | Should -Be 'leftovers'
        $results[-1].Ok     | Should -BeFalse
        $results[-1].Detail | Should -Match "could not check the 2 guarded name\(s\): TooManyRequests.*not 'clear'"
        $results.Name       | Should -Not -Contain 'pester canary'
    }

    It 'stops when the shipped default cannot list the <What>' -ForEach @(
        @{ What = 'soft-deleted key vaults'; Failing = 'Get-AzKeyVault'; Listing = 'Get-AzResource' }
        @{ What = 'resources by name';       Failing = 'Get-AzResource'; Listing = 'Get-AzKeyVault' }
    ) {
        Use-AzStub -Name $Failing -Fail
        Use-AzStub -Name $Listing

        # No -LeftoverProbe: the module's own default runs, and meets the stubs through the global
        # scope, as it would meet the real cmdlets.
        $results = @(Test-LabCyclePreflight @script:PreflightBase)

        $results[-1].Name   | Should -Be 'leftovers'
        $results[-1].Ok     | Should -BeFalse -Because 'a listing that failed must not read as every name clear'
        $results[-1].Detail | Should -Match 'could not check.*does not have authorization'
    }

    It 'passes when both listings succeed and hold none of the guarded names' {
        Use-AzStub -Name 'Get-AzKeyVault' -Value @([pscustomobject]@{ VaultName = 'someone-elses-kv'; Location = 'swedencentral'; EnablePurgeProtection = $false })
        Use-AzStub -Name 'Get-AzResource'

        $results = @(Test-LabCyclePreflight @script:PreflightBase)

        @($results | Where-Object { $_.Name -eq 'leftovers' })[0].Ok | Should -BeTrue
        $results[-1].Name | Should -Be 'pester canary'
    }

    It 'the default probe picks the guarded names exactly from what the getters list' {
        Use-AzStub -Name 'Get-AzKeyVault' -Value @(
            [pscustomobject]@{ VaultName = 'dev-skycraft-swc-kv';     Location = 'swedencentral'; EnablePurgeProtection = $true }
            [pscustomobject]@{ VaultName = 'dev-skycraft-swc-kv-old'; Location = 'swedencentral'; EnablePurgeProtection = $false })
        Use-AzStub -Name 'Get-AzResource' -Value @(
            [pscustomobject]@{ Name = 'platform-skycraft-swc-law';      ResourceId = '/subscriptions/fixture-subscription/resourceGroups/platform-skycraft-swc-rg/providers/Microsoft.OperationalInsights/workspaces/platform-skycraft-swc-law' }
            [pscustomobject]@{ Name = 'platform-skycraft-swc-law-copy'; ResourceId = '/subscriptions/fixture-subscription/resourceGroups/elsewhere-rg/providers/Microsoft.OperationalInsights/workspaces/platform-skycraft-swc-law-copy' })

        $found = @(& $script:DefaultLeftoverProbe $script:PreflightBase.Guards)

        $found.Count | Should -Be 2
        @($found | ForEach-Object { "$($_.Kind):$($_.Name)" }) | Should -Be @('KeyVault:dev-skycraft-swc-kv', 'LogAnalytics:platform-skycraft-swc-law')
        $found[0].Detail | Should -Match 'purge protection ON'
    }
}

# =============================================================================================
# Gold-path standards, which issue #73 requires of both scripts
# =============================================================================================

Describe 'Gold-path standards for the orchestrator scripts' {
    It '<Name> carries Comment-Based Help' -ForEach $ToolScriptCases {
        $head = (Get-Content -LiteralPath $Path -TotalCount 60) -join "`n"
        $head | Should -Match '\.SYNOPSIS'
        $head | Should -Match '\.DESCRIPTION'
    }

    It '<Name> names the project in .NOTES' -ForEach $ToolScriptCases {
        (Get-Content -Raw -LiteralPath $Path) | Should -Match '\.NOTES'
    }

    It '<Name> declares #Requires -Version 7.0' -ForEach $ToolScriptCases {
        (Get-Content -Raw -LiteralPath $Path) | Should -Match '(?m)^#Requires -Version 7\.0\s*$'
    }

    It '<Name> declares [CmdletBinding()]' -ForEach $ToolScriptCases {
        (Get-Content -Raw -LiteralPath $Path) | Should -Match '\[CmdletBinding\('
    }

    It '<Name> sets $ErrorActionPreference to Stop' -ForEach $ToolScriptCases {
        (Get-Content -Raw -LiteralPath $Path) | Should -Match "ErrorActionPreference\s*=\s*'Stop'"
    }

    It 'Remove-LabCycle.ps1 supports ShouldProcess' {
        (Get-Content -Raw -LiteralPath (Join-Path $script:ToolsDir 'Remove-LabCycle.ps1')) |
            Should -Match '\[CmdletBinding\(SupportsShouldProcess\)\]'
    }

    It 'Remove-LabCycle.ps1 calls no Read-Host' {
        # It runs unattended at the end of a multi-hour cycle. A prompt there is a teardown that
        # silently never happened.
        #
        # Read from the AST rather than by grepping the file, because the script's own help
        # explains that it contains no Read-Host - and a text match cannot tell an explanation
        # from a call. The first version of this test failed on that sentence.
        $ast = [System.Management.Automation.Language.Parser]::ParseFile(
            (Join-Path $script:ToolsDir 'Remove-LabCycle.ps1'), [ref]$null, [ref]$null)

        $calls = @($ast.FindAll({
            param($node)
            $node -is [System.Management.Automation.Language.CommandAst] -and
            $node.GetCommandName() -eq 'Read-Host'
        }, $true))

        $calls | Should -BeNullOrEmpty
    }

    It 'the launcher shim declares no #Requires -Modules, which is the entire reason it works' {
        # A script carrying '#Requires -Modules' launched with 'pwsh -File' has its exit code
        # discarded. The shim exists to be the one process that does not.
        (Get-Content -Raw -LiteralPath (Join-Path $script:ToolsDir 'Invoke-LabScript.ps1')) |
            Should -Not -Match '(?m)^#Requires -Modules'
    }

    It 'both orchestrator scripts set the exit code through $Host.SetShouldExit as well as exit' {
        foreach ($name in 'Invoke-LabCycle.ps1', 'Remove-LabCycle.ps1') {
            (Get-Content -Raw -LiteralPath (Join-Path $script:ToolsDir $name)) |
                Should -Match 'SetShouldExit' -Because "$name reports a count that a caller has to be able to read"
        }
    }
}

Describe 'The offline suite must not write into the repository' {
    It 'creates no run artefact beside the orchestrator that was not already there' {
        # Every engine test above redirects its paths at the scratch directory. This is what
        # catches one that forgot.
        #
        # WHAT IS ASSERTED IS THE CHANGE, not the presence. A working tree where somebody has run
        # a real cycle legitimately holds tools/.lab-cycle-state.json and tools/lab-cycle-report.md
        # - both gitignored, both none of this suite's business. Comparing against the snapshot
        # taken before the first test distinguishes 'this suite wrote it' from 'it was already
        # here', which is the only distinction that matters. Asserting absence outright made this
        # test fail on a checkout where the orchestrator had simply been used.
        $created = @(
            foreach ($name in $script:RunArtefacts) {
                $now = Test-Path -LiteralPath (Join-Path $script:ToolsDir $name)
                if ($now -and -not $script:ArtefactsBefore[$name]) { $name }
            }
        )

        $created | Should -BeNullOrEmpty -Because 'a test suite that writes into tools/ leaves the next real run starting dirty'
    }

    It 'is checking a non-empty set of artefacts, so the check above cannot pass by vacuity' {
        # A difference-based assertion over an empty list passes for ever and asserts nothing. This
        # is the guard against the snapshot silently failing to populate - which is exactly the
        # failure mode that makes a green suite worth less than no suite.
        @($script:RunArtefacts).Count | Should -BeGreaterThan 0
        $script:ArtefactsBefore.Keys.Count | Should -Be @($script:RunArtefacts).Count
    }
}

Describe 'Isolation - no test reached a real default' {
    It 'recorded no poison hit anywhere in the suite' {
        # Last in the file on purpose. A forgotten override inside a try/catch in the orchestrator
        # does not fail the test that made it; it lands here, named (#152).
        $script:PoisonLedger | Should -BeNullOrEmpty -Because 'every orchestrator call has to override every probe and runner, or a developer box that is signed in runs the real one'
    }
}

Describe 'Engine - OnlyWhenNamed and DeployScript phases (#527)' {
    BeforeAll {
        $script:NamedManifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = 'entra'; Lab = 'module-1-identities-governance/1.1-entra-users-groups'; DeployScript = 'New-LabUser.ps1'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null; OnlyWhenNamed = $true }
        @{ Id = 'rg';    Lab = 'module-1-identities-governance/1.2-rbac'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
    )
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @()
}
'@
    }

    It 'leaves an OnlyWhenNamed phase out of a cycle that does not name it' {
        $seen = [System.Collections.Generic.List[string]]::new()
        $runner = { param($Invocation) if ($Invocation.Kind -eq 'Deploy') { $seen.Add($Invocation.Phase.Id) }; 0 }.GetNewClosure()

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:NamedManifest `
            -PhaseRunner $runner -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @script:OfflinePaths | Out-Null

        @($seen) | Should -Be @('rg')
    }

    It 'runs it, with its DeployScript, when -Labs names it' {
        $deploys = [System.Collections.Generic.List[string]]::new()
        $runner = { param($Invocation) if ($Invocation.Kind -eq 'Deploy') { $deploys.Add("$($Invocation.Phase.Id):$($Invocation.Script)") }; 0 }.GetNewClosure()

        & $script:InvokeCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:NamedManifest -Labs 'entra', 'rg' `
            -PhaseRunner $runner -PreflightRunner { @() } -ContextProbe $script:GoodContext `
            -Yes -SkipCleanup @script:OfflinePaths | Out-Null

        @($deploys) | Should -Be @('entra:New-LabUser.ps1', 'rg:')
    }
}

Describe 'Manifest - Lab 1.1 runs and tears down only when named (#527)' {
    It 'marks phases 1.1 and 1.2r and the Lab 1.1 teardown OnlyWhenNamed' {
        @($script:Manifest.Phases | Where-Object { $_.Id -in '1.1', '1.2r' } | Where-Object { $_.OnlyWhenNamed -eq $true }).Count | Should -Be 2
        @($script:Manifest.Teardowns | Where-Object { $_.Lab -like '*1.1-entra-users-groups' })[0].OnlyWhenNamed | Should -BeTrue
    }

    It 'tears Lab 1.1 down last, after Lab 1.2 whose role assignments name its principals' {
        $labs = @($script:Manifest.Teardowns | ForEach-Object { $_.Lab })
        $labs[-1] | Should -BeLike '*1.1-entra-users-groups'
    }
}

Describe 'Teardown - an OnlyWhenNamed teardown runs only when -Labs names its phase (#527)' {
    BeforeAll {
        $script:NamedTeardownManifest = New-FixtureManifest -Body @'
@{
    Phases = @(
        @{ Id = '1.1'; Lab = 'module-1-identities-governance/1.1-entra-users-groups'; DeployScript = 'New-LabUser.ps1'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null; OnlyWhenNamed = $true }
        @{ Id = '1.2'; Lab = 'module-1-identities-governance/1.2-rbac'; ParamFile = 'x'; Deploy = @{}; PostDeploy = $null; Test = @{}; DependsOn = @(); TimeoutMs = 1000; Excluded = $null }
    )
    SoftDeleteGuards = @()
    CompileOnly = @()
    Teardowns = @(
        @{ Lab = 'module-1-identities-governance/1.2-rbac'; Invocations = @(@{ Force = $true }); TimeoutMs = 1000 }
        @{ Lab = 'module-1-identities-governance/1.1-entra-users-groups'; Invocations = @(@{ Force = $true }); TimeoutMs = 1000; OnlyWhenNamed = $true }
    )
    ResidualSweep = @{ BackupResourceGroupPrefix = 'AzureBackupRG_'; AssertAbsent = @(); ResourceGroups = @() }
    ToolingFloor = @{ AzCli = '2.75.0'; AzPowerShell = '7.5.0' }
}
'@
        $script:NamedProbes = @{
            DiagnosticTargetProbe = { @() }; DiagnosticSettingProbe = { @() }; DiagnosticSettingRemover = { 0 }
            ContextProbe = $script:GoodContext; ToolingFloorRunner = { @() }; BackupResourceGroupProbe = { @() }
            ResourceGroupProbe = { $null }; VaultProbe = { $null }; ResourceGroupRemover = { $null }
        }
    }

    It 'skips it when no -Labs is given' {
        $seen = [System.Collections.Generic.List[string]]::new()
        $runner = { param($Invocation) $seen.Add($Invocation.Lab); 0 }.GetNewClosure()
        & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:NamedTeardownManifest -TeardownRunner $runner -Confirm:$false `
            -LogDirectory $script:OfflinePaths.LogDirectory -ResultsPath $script:OfflinePaths.ResultsPath @script:NamedProbes | Out-Null
        @($seen) | Should -Be @('module-1-identities-governance/1.2-rbac')
    }

    It 'runs it, last, when -Labs names phase 1.1' {
        $seen = [System.Collections.Generic.List[string]]::new()
        $runner = { param($Invocation) $seen.Add($Invocation.Lab); 0 }.GetNewClosure()
        & $script:RemoveCycle -SubscriptionId 'fixture-subscription' -ManifestPath $script:NamedTeardownManifest -Labs '1.1', '1.2' -TeardownRunner $runner -Confirm:$false `
            -LogDirectory $script:OfflinePaths.LogDirectory -ResultsPath $script:OfflinePaths.ResultsPath @script:NamedProbes | Out-Null
        @($seen) | Should -Be @('module-1-identities-governance/1.2-rbac', 'module-1-identities-governance/1.1-entra-users-groups')
    }
}
