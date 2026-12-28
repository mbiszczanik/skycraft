<#
.SYNOPSIS
    Pester 5 tests for scripts/Test-StudentSubscription.ps1, the subscription check before the first lab (#387).

.DESCRIPTION
    Runs the real script in a child process with Get-AzContext and Invoke-AzRestMethod replaced by a stub
    that answers from a fixture (tests/Support/LabScriptStub.psm1). Nothing reaches Azure.

.EXAMPLE
    Invoke-Pester -Path .\tests\Student-Subscription.Tests.ps1

.NOTES
    Project: SkyCraft
    Issue: #387
#>

#Requires -Version 7.0
#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

BeforeAll {
    $script:RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
    $script:ScriptPath = Join-Path $script:RepoRoot 'scripts' 'Test-StudentSubscription.ps1'
    Import-Module (Join-Path $PSScriptRoot 'Support' 'LabScriptStub.psm1') -Force

    $script:Stub = Initialize-LabScriptStub -Name 'SkyCraftStudentStub' -Command 'Get-AzContext', 'Invoke-AzRestMethod' -RequiredModule 'Az.Accounts' -Body @'
function Get-AzContext { [pscustomobject]@{ Subscription = [pscustomobject]@{ Id = '00000000-0000-0000-0000-000000000000' } } }
function Invoke-AzRestMethod {
    param($Method, $Path, $Uri, $ErrorAction)
    if ($Method -ne 'GET') { throw "The check must only read, it sent $Method" }
    $fixture = Get-Content -LiteralPath $env:SKYCRAFT_TEST_FIXTURE -Raw | ConvertFrom-Json -AsHashtable
    $key = switch -Regex ("$Path$Uri") {
        'graph\.microsoft\.com'       { 'roles'; break }
        'policyAssignments.*\$filter=atScope\(\)' { 'policies'; break }
        'locations/([a-z]+)/usages'   { "usage:$($Matches[1])"; break }
        "skus\?.*location eq '(\w+)'" { "sku:$($Matches[1])"; break }
        default                       { 'subscription' }
    }
    if (-not $fixture.ContainsKey($key)) { throw "no fixture for $key" }
    $answer = $fixture[$key]
    $status = if ($answer -is [hashtable] -and $answer.ContainsKey('error')) { 409 } else { 200 }
    [pscustomobject]@{ StatusCode = $status; Content = ($answer | ConvertTo-Json -Depth 12) }
}
'@

    function Get-UsageFixture {
        param([int]$Cores, [int]$Family)
        @{ value = @(@{ name = @{ value = 'cores' }; limit = $Cores; currentValue = 0 }, @{ name = @{ value = 'standardBasv2Family' }; limit = $Family; currentValue = 0 }) }
    }
    function Get-SkuFixture {
        param([object[]]$Restriction = @())
        @{ value = @(@{ resourceType = 'virtualMachines'; name = 'Standard_B2als_v2'; family = 'standardBasv2Family'
                    capabilities = @(@{ name = 'vCPUs'; value = '2' }); locationInfo = @(@{ zones = @('1', '2', '3') }); restrictions = $Restriction }) }
    }
    function Get-PolicyFixture {
        param([string]$Name, [string]$Parameter, [string[]]$Region, [string]$Mode = 'Default')
        @{ properties = @{ displayName = $Name; enforcementMode = $Mode; parameters = @{ $Parameter = @{ value = $Region } } } }
    }
    function Invoke-Check {
        param([hashtable]$Change = @{}, [string[]]$Argument = @())
        $fixture = @{
            subscription          = @{ displayName = 'x'; state = 'Enabled'; subscriptionPolicies = @{ quotaId = 'AzureForStudents_2018-01-01'; spendingLimit = 'On' } }
            policies              = @{ value = @(Get-PolicyFixture -Name 'Allowed resource deployment regions' -Parameter 'anyName' -Region 'swedencentral', 'polandcentral') }
            'usage:swedencentral' = Get-UsageFixture 6 4
            'sku:swedencentral'   = Get-SkuFixture
            'usage:polandcentral' = Get-UsageFixture 6 4
            'sku:polandcentral'   = Get-SkuFixture
            roles                 = @{ value = @(@{ displayName = 'Global Administrator' }) }
        }
        foreach ($key in $Change.Keys) { $fixture[$key] = $Change[$key] }
        $env:SKYCRAFT_TEST_FIXTURE = Join-Path $TestDrive 'fixture.json'
        $fixture | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $env:SKYCRAFT_TEST_FIXTURE
        try { $run = Invoke-LabScriptWithStub -Stub $script:Stub -ScriptPath $script:ScriptPath -ArgumentList $Argument }
        finally { Remove-Item Env:SKYCRAFT_TEST_FIXTURE }
        $run.Refused | Should -BeFalse
        $run
    }
}

Describe 'Test-StudentSubscription.ps1' {
    It 'passes a student subscription with an allowed region and quota, and names the size to use' {
        $run = Invoke-Check
        $run.ExitCode | Should -Be 0 -Because $run.Output
        $run.Output | Should -Match 'Allowed regions: polandcentral, swedencentral'
        $run.Output | Should -Match '-VmSize Standard_B2als_v2\.'
        $run.Output | Should -Match '\[PASS\] You can create users'
    }

    It 'fails when the region is not allowed, and recommends an allowed one with quota' {
        $run = Invoke-Check @{ policies = @{ value = @(Get-PolicyFixture -Name 'Allowed resource deployment regions' -Parameter 'anyName' -Region 'francecentral', 'Poland Central') }
            'usage:francecentral' = Get-UsageFixture 0 0; 'sku:francecentral' = Get-SkuFixture }
        $run.ExitCode | Should -Be 1
        $run.Output | Should -Match '\[FAIL\] swedencentral is not allowed'
        $run.Output | Should -Match 'Recommended region: polandcentral, with VM size Standard_B2als_v2'
    }

    It 'names a second region of its own when it recommends North Europe' {
        $run = Invoke-Check @{ policies = @{ value = @(Get-PolicyFixture -Name 'Allowed resource deployment regions' -Parameter 'anyName' -Region 'northeurope', 'polandcentral') }
            'usage:northeurope' = Get-UsageFixture 6 4; 'sku:northeurope' = Get-SkuFixture }
        $run.Output | Should -Match "SKYCRAFT_LOCATION = 'northeurope'"
        $run.Output | Should -Match "SKYCRAFT_SECONDARY_LOCATION = 'polandcentral'"
    }

    It 'fails when <case>' -ForEach @(
        @{ case = 'the region has too few vCPUs left'; cores = 3; family = 4; restriction = @() }
        @{ case = 'the size family has too few vCPUs left'; cores = 6; family = 2; restriction = @() }
        @{ case = 'the size is blocked for the subscription'; cores = 6; family = 4; restriction = @(@{ type = 'Location'; reasonCode = 'NotAvailableForSubscription' }) }
    ) {
        $run = Invoke-Check @{ 'usage:swedencentral' = Get-UsageFixture $cores $family; 'sku:swedencentral' = Get-SkuFixture $restriction }
        $run.ExitCode | Should -Be 1
        $run.Output | Should -Match '\[FAIL\] swedencentral has no quota for two VMs'
    }

    It 'warns when a zone Lab 3.2 uses is closed' {
        $run = Invoke-Check @{ 'sku:swedencentral' = Get-SkuFixture @(@{ type = 'Zone'; reasonCode = 'NotAvailableForSubscription'; restrictionInfo = @{ zones = @('2') } }) }
        $run.ExitCode | Should -Be 0 -Because $run.Output
        $run.Output | Should -Match 'not offered in availability zone 2'
    }

    It 'says how to turn the student profile on' {
        (Invoke-Check).Output | Should -Match "\[WARN\] The student profile is off.*SKYCRAFT_PROFILE = 'Student'"
    }

    It 'checks for the student profile when it is on: its size, and no zones' {
        $env:SKYCRAFT_PROFILE = 'Student'
        try { $run = Invoke-Check @{ 'sku:swedencentral' = Get-SkuFixture @(@{ type = 'Zone'; reasonCode = 'NotAvailableForSubscription'; restrictionInfo = @{ zones = @('2') } }) } }
        finally { Remove-Item Env:SKYCRAFT_PROFILE }
        $run.ExitCode | Should -Be 0 -Because $run.Output
        $run.Output | Should -Match 'The student profile is on'
        $run.Output | Should -Not -Match 'cannot be used|availability zone 2'
    }

    It 'fails on a profile name the lab scripts would ignore' {
        $env:SKYCRAFT_PROFILE = 'Studnet'
        try { $run = Invoke-Check } finally { Remove-Item Env:SKYCRAFT_PROFILE }
        $run.ExitCode | Should -Be 1
        $run.Output | Should -Match "SKYCRAFT_PROFILE is 'Studnet'"
    }

    It 'checks the region given in -Location, and warns that the labs name Sweden Central' {
        $run = Invoke-Check -Argument '-Location', 'PolandCentral' -Change @{ 'usage:swedencentral' = Get-UsageFixture 0 0 }
        $run.ExitCode | Should -Be 0 -Because $run.Output
        $run.Output | Should -Match '\[PASS\] polandcentral is allowed'
        $run.Output | Should -Match "\[WARN\] The lab scripts deploy to swedencentral.*SKYCRAFT_LOCATION = 'polandcentral'"
        $run.Output | Should -Match '\[WARN\] The labs were not checked outside Sweden Central'
    }

    It 'takes the region the lab scripts use from SKYCRAFT_LOCATION, and checks the second region' {
        $env:SKYCRAFT_LOCATION = 'polandcentral'
        try { $run = Invoke-Check @{ 'usage:swedencentral' = Get-UsageFixture 0 0 } }
        finally { Remove-Item Env:SKYCRAFT_LOCATION }
        $run.ExitCode | Should -Be 0 -Because $run.Output
        $run.Output | Should -Match '\[PASS\] polandcentral is allowed'
        $run.Output | Should -Not -Match 'The lab scripts deploy to'
        $run.Output | Should -Match '\[WARN\] The second region, northeurope, is not allowed'
    }

    It 'keeps only the regions every enforced policy allows' {
        $student = Get-PolicyFixture -Name 'Allowed resource deployment regions' -Parameter 'anyName' -Region 'polandcentral', 'francecentral'
        $lab = Get-PolicyFixture -Name 'Restrict-Azure-Regions' -Parameter 'listOfAllowedLocations' -Region 'swedencentral', 'northeurope'
        $run = Invoke-Check @{ policies = @{ value = @($student, $lab) } }
        $run.ExitCode | Should -Be 1
        $run.Output | Should -Match 'no region in common'
        $lab.properties.enforcementMode = 'DoNotEnforce'
        (Invoke-Check @{ policies = @{ value = @($student, $lab) } }).Output | Should -Match 'Allowed regions: francecentral, polandcentral'
    }

    It 'fails, and says how to go on, when Azure refuses the quota read or returns none' {
        $run = Invoke-Check @{ 'usage:swedencentral' = @{ error = @{ code = 'MissingSubscriptionRegistration'; message = 'not registered' } } }
        $run.ExitCode | Should -Be 1
        $run.Output | Should -Match 'Register-AzResourceProvider -ProviderNamespace Microsoft.Compute'
        $run = Invoke-Check @{ 'usage:swedencentral' = @{ value = @() } }
        $run.ExitCode | Should -Be 1
        $run.Output | Should -Match 'no regional vCPU quota'
    }

    It 'hides the sign-in name and the ids of an authorization error in <key>' -ForEach @(
        @{ key = 'subscription' }, @{ key = 'usage:swedencentral' }
    ) {
        $id = '11111111-1111-1111-1111-111111111111'
        $message = "The client 'learner.example' with object id '$id' does not have authorization over scope '/subscriptions/$id'."
        $run = Invoke-Check @{ $key = @{ error = @{ code = 'AuthorizationFailed'; message = $message } } }
        $run.ExitCode | Should -Be 1
        $run.Output | Should -Match "The client '<user>' with object id '<id>'"
        $run.Output | Should -Not -Match "learner\.example|$id"
    }

    It 'warns, and does not pass, when the region policy or the directory role is missing' {
        $run = Invoke-Check @{ policies = @{ value = @() }; roles = @{ value = @() } }
        $run.ExitCode | Should -Be 0 -Because $run.Output
        $run.Output | Should -Match '\[WARN\] No region policy was found'
        $run.Output | Should -Match '\[WARN\] You are neither Global Administrator'
    }

    It 'looks for exactly the sizes Lab 3.2 accepts' {
        $lab = Get-Content -LiteralPath (Join-Path $script:RepoRoot 'module-3-compute' '3.2-virtual-machines' 'scripts' 'Deploy-Bicep.ps1') -Raw
        $check = Get-Content -LiteralPath $script:ScriptPath -Raw
        $wanted = [regex]::Match($lab, "\[ValidateSet\(('Standard_[^)]+)\)\]").Groups[1].Value
        $wanted | Should -Not -BeNullOrEmpty
        [regex]::Match($check, '\$VmSize = @\(([^)]+)\)').Groups[1].Value | Should -Be $wanted
    }
}
