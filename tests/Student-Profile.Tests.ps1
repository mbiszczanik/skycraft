<#
.SYNOPSIS
    Pester 5 tests: SKYCRAFT_PROFILE = 'Student' makes the labs smaller, and unset it changes nothing (#387).

.DESCRIPTION
    Runs the real deployment scripts of Labs 2.1, 2.2 and 3.2 in a child process against stubbed Az commands
    (tests/Support/LabScriptStub.psm1) and reads what they hand to the deployment. For the other labs it
    evaluates the parameter defaults and compiles the parameter files. Nothing reaches Azure.

.EXAMPLE
    Invoke-Pester -Path .\tests\Student-Profile.Tests.ps1

.NOTES
    Project: SkyCraft
    Issue: #387
#>

#Requires -Version 7.0
#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

BeforeAll {
    $script:RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
    Import-Module (Join-Path $PSScriptRoot 'Support' 'LabScriptStub.psm1') -Force
    $script:SavedProfile = $env:SKYCRAFT_PROFILE

    $script:Commands = 'Get-AzContext', 'Get-AzVirtualNetwork', 'Get-AzPublicIpAddress', 'Get-AzResourceGroup', 'Get-AzLoadBalancer',
    'Get-AzApplicationSecurityGroup', 'Get-AzVMUsage', 'New-AzSubscriptionDeployment'
    # The deployment records its template parameters, whether they come as an object (2.1, 2.2) or by name (3.2).
    $script:Stub = Initialize-LabScriptStub -Name 'SkyCraftProfileStub' -Command $script:Commands -RequiredModule 'Az.Accounts', 'Az.Resources', 'Az.Network', 'Az.Compute' -Body @'
function Get-AzContext { [pscustomobject]@{ Account = [pscustomobject]@{ Id = 'stub' }; Subscription = [pscustomobject]@{ Name = 'stub' } } }
function Get-AzVirtualNetwork { [CmdletBinding()] param($Name, $ResourceGroupName) [pscustomobject]@{ Name = $Name; Subnets = @() } }
function Get-AzPublicIpAddress { [CmdletBinding()] param($Name, $ResourceGroupName) throw "The Resource '$Name' was not found." }
function Get-AzResourceGroup { [CmdletBinding()] param($Name) [pscustomobject]@{ ResourceGroupName = $Name } }
function Get-AzLoadBalancer { [CmdletBinding()] param($Name, $ResourceGroupName) [pscustomobject]@{ Name = $Name } }
function Get-AzApplicationSecurityGroup { [CmdletBinding()] param($Name, $ResourceGroupName) [pscustomobject]@{ Name = $Name } }
function Get-AzVMUsage { [CmdletBinding()] param($Location) }
function New-AzSubscriptionDeployment {
    [CmdletBinding()]
    param($Name, $Location, $TemplateFile, $TemplateParameterObject, $parLocation, $parEnvironment, $parVmSize, $parEncryptionStrategy, $parKeyVaultName, $parSshPublicKey,
        $parAvailabilityZoneAuth, $parAvailabilityZoneWorld)
    $sent = $TemplateParameterObject ?? @{ size = $parVmSize; auth = $parAvailabilityZoneAuth; world = $parAvailabilityZoneWorld }
    ConvertTo-Json $sent -Depth 5 | Set-Content -LiteralPath $env:SKYCRAFT_STUB_LOG
    [pscustomobject]@{ ProvisioningState = 'Succeeded'; Outputs = @{} }
}
'@
    $script:SshKey = Join-Path $script:Stub.Directory 'stub-key.pub'
    Set-Content -LiteralPath $script:SshKey -Value 'ssh-rsa AAAAstub stub@example'

    function Invoke-Deploy {
        param([string]$Lab, [AllowEmptyString()][string]$ProfileName, [string[]]$Argument = @())
        $log = Join-Path $script:Stub.Directory ([guid]::NewGuid().ToString('N') + '.json')
        $path = (Resolve-Path (Join-Path $script:RepoRoot $Lab 'scripts/Deploy-Bicep.ps1')).Path
        $run = Invoke-LabScriptWithStub -Stub $script:Stub -ScriptPath $path -ArgumentList $Argument -Environment @{ SKYCRAFT_STUB_LOG = $log; SKYCRAFT_PROFILE = $ProfileName }
        $run.Refused | Should -BeFalse -Because $run.Output
        $sent = if (Test-Path -LiteralPath $log) { Get-Content -Raw -LiteralPath $log | ConvertFrom-Json -AsHashtable }
        [pscustomobject]@{ ExitCode = $run.ExitCode; Output = $run.Output; Sent = $sent }
    }
    function Invoke-VmDeploy {
        param([string]$ProfileName, [string[]]$Argument = @())
        Invoke-Deploy -Lab 'module-3-compute/3.2-virtual-machines' -ProfileName $ProfileName -Argument (@('-Force', '-EncryptionStrategy', 'None', '-SshKeyPath', "'$($script:SshKey)'") + $Argument)
    }
}

AfterAll {
    $env:SKYCRAFT_PROFILE = $script:SavedProfile
    if ($script:Stub.Directory) { Remove-Item -LiteralPath $script:Stub.Directory -Recurse -Force -ErrorAction SilentlyContinue }
}

Describe 'The student profile' {
    It 'Lab 3.2 deploys B2als_v2 VMs without zones' {
        $run = Invoke-VmDeploy -ProfileName 'Student'
        $run.ExitCode | Should -Be 0 -Because $run.Output
        $run.Sent.size | Should -Be 'Standard_B2als_v2'
        $run.Sent.auth | Should -Be -1
        $run.Sent.world | Should -Be -1
    }

    It 'Lab 3.2 leaves size and zones to the full lab when the profile is unset' {
        $run = Invoke-VmDeploy -ProfileName ''
        $run.ExitCode | Should -Be 0 -Because $run.Output
        $run.Sent.size | Should -Be 'Standard_B2ls_v2'
        $run.Sent.auth | Should -BeNullOrEmpty
        $run.Sent.world | Should -BeNullOrEmpty
    }

    It 'Lab 3.2 keeps a size the learner passes' {
        (Invoke-VmDeploy -ProfileName 'Student' -Argument '-VmSize', 'Standard_B2ats_v2').Sent.size | Should -Be 'Standard_B2ats_v2'
    }

    It 'Lab 3.2 deploys nothing for <case>' -ForEach @(
        @{ case = 'prod'; arguments = @('-Environment', 'prod'); message = 'dev VMs only' }
        @{ case = 'a size above 4 vCPUs'; arguments = @('-VmSize', 'Standard_D4s_v6'); message = 'need 8 vCPUs' }
    ) {
        $run = Invoke-VmDeploy -ProfileName 'Student' -Argument $arguments
        $run.ExitCode | Should -Be 1
        $run.Output | Should -Match $message
        $run.Sent | Should -BeNullOrEmpty
    }

    It 'Lab 2.1 creates its public IPs <what> with the profile "<name>"' -ForEach @(
        @{ name = 'Student'; what = 'without zones'; passed = $true }
        @{ name = ''; what = 'in the zones of the template'; passed = $false }
    ) {
        $run = Invoke-Deploy -Lab 'module-2-networking/2.1-virtual-networks' -ProfileName $name
        $run.ExitCode | Should -Be 0 -Because $run.Output
        $run.Sent.ContainsKey('parPublicIpZones') | Should -Be $passed
        @($run.Sent.parPublicIpZones | Where-Object { $_ }) | Should -HaveCount 0
    }

    It 'Lab 2.2 leaves Bastion out without asking' {
        $run = Invoke-Deploy -Lab 'module-2-networking/2.2-secure-access' -ProfileName 'Student'
        $run.ExitCode | Should -Be 0 -Because $run.Output
        $run.Sent.parDeployBastion | Should -BeFalse
        $run.Output | Should -Match 'free Developer tier'
    }

    It 'the parameter default of <script> $<parameter> is <student> in the profile, else <full>' -ForEach @(
        @{ script = 'module-3-compute/3.4-app-service/scripts/Deploy-Bicep.ps1'; parameter = 'PlanSku'; student = 'S1'; full = 'P0v4' }
        @{ script = 'module-5-monitoring-maintenance/5.2-business-continuity/scripts/Deploy-Bicep.ps1'; parameter = 'SkipSiteRecovery'; student = $true; full = $false }
        @{ script = 'module-5-monitoring-maintenance/5.2-business-continuity/scripts/Test-Lab.ps1'; parameter = 'SkipSiteRecovery'; student = $true; full = $false }
    ) {
        $ast = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $script:RepoRoot $script), [ref]$null, [ref]$null)
        $default = [scriptblock]::Create(($ast.ParamBlock.Parameters | Where-Object { $_.Name.VariablePath.UserPath -eq $parameter }).DefaultValue.Extent.Text)
        $env:SKYCRAFT_PROFILE = 'Student'
        & $default | Should -Be $student
        $env:SKYCRAFT_PROFILE = $null
        & $default | Should -Be $full
    }

    It 'Lab 3.1 <file> gives the public IP <count> zones with the profile "<name>"' -ForEach @(
        @{ file = 'dev'; name = 'student'; count = 0 }
        @{ file = 'dev'; name = $null; count = 3 }
        @{ file = 'prod'; name = 'Student'; count = 0 }
        @{ file = 'prod'; name = $null; count = 3 }
    ) {
        $env:SKYCRAFT_PROFILE = $name
        $json = bicep build-params (Join-Path $script:RepoRoot "module-3-compute/3.1-infrastructure-as-code/bicep/parameters/$file.bicepparam") --stdout | ConvertFrom-Json
        $LASTEXITCODE | Should -Be 0
        $zones = ($json.parametersJson | ConvertFrom-Json -AsHashtable).parameters.parPublicIpZones.value
        $null -eq $zones | Should -BeFalse
        $zones.Count | Should -Be $count
    }
}
