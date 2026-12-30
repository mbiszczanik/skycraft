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
    Import-Module (Join-Path $PSScriptRoot '..' 'tools' 'BicepCli.psm1') -Force
    $script:SavedProfile = $env:SKYCRAFT_PROFILE

    $script:Commands = 'Get-AzContext', 'Get-AzVirtualNetwork', 'Get-AzPublicIpAddress', 'Get-AzResourceGroup', 'Get-AzLoadBalancer',
    'Get-AzApplicationSecurityGroup', 'Get-AzVMUsage', 'Get-AzVM', 'Get-AzDisk', 'New-AzSubscriptionDeployment'
    # The deployment records its template parameters, whether they come as an object (2.1, 2.2) or by name (3.2).
    $script:Stub = Initialize-LabScriptStub -Name 'SkyCraftProfileStub' -Command $script:Commands -RequiredModule 'Az.Accounts', 'Az.Resources', 'Az.Network', 'Az.Compute' -Body @'
function Get-AzContext { [pscustomobject]@{ Account = [pscustomobject]@{ Id = 'stub' }; Subscription = [pscustomobject]@{ Name = 'stub' } } }
function Get-AzVirtualNetwork { [CmdletBinding()] param($Name, $ResourceGroupName) [pscustomobject]@{ Name = $Name; Subnets = @() } }
function Get-AzPublicIpAddress { [CmdletBinding()] param($Name, $ResourceGroupName) throw "The Resource '$Name' was not found." }
function Get-AzResourceGroup { [CmdletBinding()] param($Name) [pscustomobject]@{ ResourceGroupName = $Name } }
function Get-AzLoadBalancer { [CmdletBinding()] param($Name, $ResourceGroupName) [pscustomobject]@{ Name = $Name } }
function Get-AzApplicationSecurityGroup { [CmdletBinding()] param($Name, $ResourceGroupName) [pscustomobject]@{ Name = $Name } }
# SKYCRAFT_STUB_VMS lists the VMs that exist as name:size:zone; each holds 2 of the 4 cores of the family.
function Get-AzVM {
    [CmdletBinding()] param($ResourceGroupName)
    foreach ($entry in "$env:SKYCRAFT_STUB_VMS" -split ',' -ne '') {
        $name, $size, $zone = $entry -split ':'
        [pscustomobject]@{ Name = $name; HardwareProfile = [pscustomobject]@{ VmSize = $size }; Zones = @($zone | Where-Object { $_ }) }
    }
}
# SKYCRAFT_STUB_DISK is the World data disk that exists without its VM, as name:zone.
function Get-AzDisk {
    [CmdletBinding()] param($ResourceGroupName)
    if (-not $env:SKYCRAFT_STUB_DISK) { return }
    $name, $zone = $env:SKYCRAFT_STUB_DISK -split ':'
    [pscustomobject]@{ Name = $name; Zones = @($zone | Where-Object { $_ }) }
}
function Get-AzVMUsage {
    [CmdletBinding()] param($Location)
    foreach ($family in 'standardBasv2Family', 'standardBsv2Family') { [pscustomobject]@{ Name = [pscustomobject]@{ Value = $family }; Limit = 4; CurrentValue = 2 * @(Get-AzVM | Where-Object { ($_.HardwareProfile.VmSize -match 'a') -eq ($family -match 'Bas') }).Count } }
}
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
        param([string]$Lab, [AllowEmptyString()][string]$ProfileName, [string[]]$Argument = @(), [string]$Existing = '', [string]$Disk = '')
        $log = Join-Path $script:Stub.Directory ([guid]::NewGuid().ToString('N') + '.json')
        $path = (Resolve-Path (Join-Path $script:RepoRoot $Lab 'scripts/Deploy-Bicep.ps1')).Path
        $run = Invoke-LabScriptWithStub -Stub $script:Stub -ScriptPath $path -ArgumentList $Argument -Environment @{ SKYCRAFT_STUB_LOG = $log; SKYCRAFT_PROFILE = $ProfileName; SKYCRAFT_STUB_VMS = $Existing; SKYCRAFT_STUB_DISK = $Disk }
        $run.Refused | Should -BeFalse -Because $run.Output
        $sent = if (Test-Path -LiteralPath $log) { Get-Content -Raw -LiteralPath $log | ConvertFrom-Json -AsHashtable }
        [pscustomobject]@{ ExitCode = $run.ExitCode; Output = $run.Output; Sent = $sent }
    }
    function Invoke-VmDeploy {
        param([string]$ProfileName, [string[]]$Argument = @(), [string]$Existing = '', [string]$Disk = '')
        Invoke-Deploy -Lab 'module-3-compute/3.2-virtual-machines' -ProfileName $ProfileName -Existing $Existing -Disk $Disk -Argument (@('-Force', '-EncryptionStrategy', 'None', '-SshKeyPath', "'$($script:SshKey)'") + $Argument)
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

    It 'Lab 3.2 can be rerun with a quota of 4 cores: <case>' -ForEach @(
        @{ case = 'both VMs exist'; existing = 'dev-skycraft-swc-auth-vm:Standard_B2als_v2:,dev-skycraft-swc-world-vm:Standard_B2als_v2:'; auth = -1; world = -1 }
        @{ case = 'one VM exists'; existing = 'dev-skycraft-swc-auth-vm:Standard_B2als_v2:'; auth = -1; world = -1 }
        @{ case = 'a VM of the full lab keeps its zone'; existing = 'dev-skycraft-swc-auth-vm:Standard_B2als_v2:1'; auth = 1; world = -1 }
    ) {
        $run = Invoke-VmDeploy -ProfileName 'Student' -Existing $existing
        $run.ExitCode | Should -Be 0 -Because $run.Output
        $run.Sent.auth | Should -Be $auth
        $run.Sent.world | Should -Be $world
    }

    It 'Lab 3.2 puts a missing World VM in the zone of its data disk: <case>' -ForEach @(
        @{ case = 'disk of the full lab, profile on'; profileName = 'Student'; disk = 'dev-skycraft-swc-world-vm-data:2'; world = 2 }
        @{ case = 'disk without a zone, profile off'; profileName = ''; disk = 'dev-skycraft-swc-world-vm-data:'; world = -1 }
        @{ case = 'another disk changes nothing'; profileName = 'Student'; disk = 'someone-elses-disk:2'; world = -1 }
    ) {
        $run = Invoke-VmDeploy -ProfileName $profileName -Disk $disk
        $run.ExitCode | Should -Be 0 -Because $run.Output
        $run.Sent.world | Should -Be $world
    }

    It 'Lab 3.2 counts the cores another VM holds' {
        $run = Invoke-VmDeploy -ProfileName 'Student' -Existing 'someone-elses-vm:Standard_B2als_v2:'
        $run.ExitCode | Should -Be 1
        $run.Output | Should -Match 'needs 4 more cores'
        $run.Sent | Should -BeNullOrEmpty
    }

    It 'Lab 3.2 keeps VMs without a zone when the profile is switched off' {
        $run = Invoke-VmDeploy -ProfileName '' -Existing 'dev-skycraft-swc-auth-vm:Standard_B2ls_v2:,dev-skycraft-swc-world-vm:Standard_B2ls_v2:2'
        $run.ExitCode | Should -Be 0 -Because $run.Output
        $run.Sent.auth | Should -Be -1
        $run.Sent.world | Should -Be 2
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
        $run.Output | Should -Match 'free Developer tier.*-DeployBastion'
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
        $json = & (Get-BicepCliPath) build-params (Join-Path $script:RepoRoot "module-3-compute/3.1-infrastructure-as-code/bicep/parameters/$file.bicepparam") --stdout | ConvertFrom-Json
        $LASTEXITCODE | Should -Be 0
        $zones = ($json.parametersJson | ConvertFrom-Json -AsHashtable).parameters.parPublicIpZones.value
        $null -eq $zones | Should -BeFalse
        $zones.Count | Should -Be $count
    }
}
