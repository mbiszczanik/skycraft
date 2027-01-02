<#
.SYNOPSIS
    Pester 5 tests for Lab 3.2's Deploy-Bicep.ps1: a D v6 size never meets Azure Disk Encryption.

.DESCRIPTION
    Regression cover for issue #615. The D v6 sizes replaced D v3 in the allowed list, and
    Microsoft Learn lists Azure Disk Encryption as not supported on v6 sizes. The script runs in a
    child pwsh against a generated stub of the Az commands it calls and must:

      1. stop with exit 1 before any deployment call when a v6 size meets the default
         AzureDiskEncryption strategy without -SkipEncryption;
      2. deploy a v6 size with -SkipEncryption, or with -EncryptionStrategy EncryptionAtHost;
      3. stop with exit 1 before any deployment, also with -WhatIf, when encryption at host is chosen
         and the subscription feature is not registered or cannot be read (#538);
      4. stop with exit 1 when a VM exists with the other encryption at host setting (#538).

    No subscription is needed, and none is used: tests/Support/LabScriptStub.psm1 aborts the child
    with exit 99 unless every stubbed command resolves to the stub.

.EXAMPLE
    Invoke-Pester -Path .\Deploy-Bicep.Tests.ps1

.NOTES
    Project: SkyCraft
    Lab: 3.2 - Virtual Machines
#>

#Requires -Version 7.0
#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

BeforeAll {
    Import-Module (Join-Path $PSScriptRoot '..' '..' '..' 'tests' 'Support' 'LabScriptStub.psm1') -Force

    $script:ScriptPath = (Resolve-Path (Join-Path $PSScriptRoot '..' 'scripts' 'Deploy-Bicep.ps1')).Path
    # Exactly the script's '#Requires -Modules' line: these are imported for real before the stub.
    $script:RequiredModules = @('Az.Accounts', 'Az.Resources', 'Az.Network', 'Az.Compute')
    $script:StubCommands = @(
        'Get-AzContext'
        'Get-AzResourceGroup'
        'Get-AzVirtualNetwork'
        'Get-AzLoadBalancer'
        'Get-AzApplicationSecurityGroup'
        'Get-AzResource'
        'New-AzSubscriptionDeployment'
        'Get-AzSubscriptionDeploymentWhatIfResult'
        'Get-AzVMUsage'
        'Get-AzVM'
        'Get-AzDisk'
        'Get-AzProviderFeature'
    )

    # Every prerequisite exists and the key vault is already the lab's, so no name check runs; deployments are logged to SKYCRAFT_STUB_LOG.
    $script:StubBody = @'
function Get-AzContext { [CmdletBinding()] param() [pscustomobject]@{ Account = [pscustomobject]@{ Id = 'stub-account' } } }
function Get-AzResourceGroup { [CmdletBinding()] param([string]$Name) [pscustomobject]@{ ResourceGroupName = $Name } }
function Get-AzVirtualNetwork { [CmdletBinding()] param([string]$Name, [string]$ResourceGroupName) [pscustomobject]@{ Name = $Name } }
function Get-AzLoadBalancer { [CmdletBinding()] param([string]$Name, [string]$ResourceGroupName) [pscustomobject]@{ Name = $Name } }
function Get-AzApplicationSecurityGroup { [CmdletBinding()] param([string]$Name, [string]$ResourceGroupName) [pscustomobject]@{ Name = $Name } }
function Get-AzResource { [CmdletBinding()] param([string]$ResourceGroupName, [string]$ResourceType, [string]$Name, [string]$ApiVersion) [pscustomobject]@{ Name = $Name } }
function New-AzSubscriptionDeployment {
    [CmdletBinding()]
    param([string]$Name, [string]$Location, [string]$TemplateFile, [string]$parLocation, [string]$parEnvironment, [string]$parVmSize,
        [string]$parEncryptionStrategy, [string]$parKeyVaultName, [securestring]$parSshPublicKey,
        [int]$parAvailabilityZoneAuth, [int]$parAvailabilityZoneWorld)
    Add-Content -LiteralPath $env:SKYCRAFT_STUB_LOG -Value "New-AzSubscriptionDeployment:${parVmSize}:$parEncryptionStrategy"
    [pscustomobject]@{ ProvisioningState = 'Succeeded'; Outputs = @{} }
}
# SKYCRAFT_STUB_VMS: comma-separated <vm name>=<on|off>, the VMs that exist and their encryption at host.
function Get-AzVM {
    [CmdletBinding()]
    param([string]$ResourceGroupName)
    foreach ($entry in @("$env:SKYCRAFT_STUB_VMS" -split ',' | Where-Object { $_ })) {
        $name, $atHost = $entry -split '='
        # Azure leaves SecurityProfile empty on a VM that never had the setting.
        [pscustomobject]@{ Name = $name; Zones = @('1'); HardwareProfile = [pscustomobject]@{ VmSize = 'Standard_B2ls_v2' }
            SecurityProfile = $(if ($atHost -eq 'on') { [pscustomobject]@{ EncryptionAtHost = $true } }) }
    }
}
function Get-AzProviderFeature {
    [CmdletBinding()]
    param([string]$FeatureName, [string]$ProviderNamespace)
    if ($env:SKYCRAFT_STUB_FEATURE -eq 'unreadable') { throw 'stub: no permission to read the feature' }
    [pscustomobject]@{ FeatureName = $FeatureName; ProviderName = $ProviderNamespace; RegistrationState = $env:SKYCRAFT_STUB_FEATURE }
}
function Get-AzDisk { [CmdletBinding()] param([string]$ResourceGroupName) }
function Get-AzSubscriptionDeploymentWhatIfResult { Add-Content -LiteralPath $env:SKYCRAFT_STUB_LOG -Value 'WhatIf' }
# SKYCRAFT_STUB_QUOTA: 'room' (10 cores in every family), 'bs0' (the Bsv2 family has limit 0) or 'unlisted' (no family listed).
function Get-AzVMUsage {
    [CmdletBinding()]
    param([string]$Location)
    if ($env:SKYCRAFT_STUB_QUOTA -eq 'unlisted') { return }
    foreach ($family in 'standardBsv2Family', 'standardBasv2Family', 'standardDalv6Family', 'StandardDsv6Family', 'standardEBSv5Family') {
        $limit = if ($env:SKYCRAFT_STUB_QUOTA -eq 'bs0' -and $family -eq 'standardBsv2Family') { 0 } else { 10 }
        [pscustomobject]@{ Name = [pscustomobject]@{ Value = $family }; CurrentValue = 0; Limit = $limit }
    }
}
'@

    $script:Stub = Initialize-LabScriptStub -Name 'SkyCraftLab32DeployStub' -Command $script:StubCommands `
        -Body $script:StubBody -RequiredModule $script:RequiredModules
    $script:SshKey = Join-Path $script:Stub.Directory 'stub-key.pub'
    Set-Content -LiteralPath $script:SshKey -Value 'ssh-rsa AAAAstub stub@example'

    function Invoke-DeployScript {
        param([string[]]$ArgumentList, [string]$Quota = 'room', [string]$Feature = 'Registered', [string]$ExistingVms = '')
        $log = Join-Path $script:Stub.Directory ('calls-' + [guid]::NewGuid().ToString('N') + '.log')
        $run = Invoke-LabScriptWithStub -Stub $script:Stub -ScriptPath $script:ScriptPath `
            -ArgumentList (@('-Force', '-SshKeyPath', "'$($script:SshKey)'") + $ArgumentList) -Environment @{ SKYCRAFT_STUB_LOG = $log; SKYCRAFT_STUB_QUOTA = $Quota; SKYCRAFT_STUB_FEATURE = $Feature; SKYCRAFT_STUB_VMS = $ExistingVms }
        $calls = if (Test-Path -LiteralPath $log) { @(Get-Content -LiteralPath $log) } else { @() }
        [pscustomobject]@{ ExitCode = $run.ExitCode; Refused = $run.Refused; Output = $run.Output; Calls = $calls }
    }

    $script:V6Ade      = Invoke-DeployScript -ArgumentList '-VmSize', 'Standard_D2s_v6'
    $script:V6Skip     = Invoke-DeployScript -ArgumentList '-VmSize', 'Standard_D4s_v6', '-SkipEncryption'
    $script:V6AtHost   = Invoke-DeployScript -ArgumentList '-VmSize', 'Standard_D2s_v6', '-EncryptionStrategy', 'EncryptionAtHost'
    $script:NoBsv2     = Invoke-DeployScript -ArgumentList '-SkipEncryption' -Quota 'bs0'
    $script:NoBsv2D    = Invoke-DeployScript -ArgumentList '-SkipEncryption', '-VmSize', 'Standard_D2als_v6' -Quota 'bs0'
    $script:NoBsv2E    = Invoke-DeployScript -ArgumentList '-WhatIf', '-VmSize', 'Standard_E2bs_v5' -Quota 'bs0'
    $script:Unlisted   = Invoke-DeployScript -ArgumentList '-SkipEncryption' -Quota 'unlisted'

    $atHost = '-EncryptionStrategy', 'EncryptionAtHost'
    $bothVms = 'dev-skycraft-swc-auth-vm={0},dev-skycraft-swc-world-vm={0}'
    $script:NoFeature     = Invoke-DeployScript -ArgumentList $atHost -Feature 'NotRegistered'
    $script:NoFeatureWhat = Invoke-DeployScript -ArgumentList ($atHost + '-WhatIf') -Feature 'NotRegistered'
    $script:FeatureUnread = Invoke-DeployScript -ArgumentList $atHost -Feature 'unreadable'
    $script:AdeNoFeature  = Invoke-DeployScript -ArgumentList '-SkipEncryption' -Feature 'NotRegistered'
    $script:AtHostRerun   = Invoke-DeployScript -ArgumentList $atHost -ExistingVms ($bothVms -f 'on')
    $script:AtHostOnPlain = Invoke-DeployScript -ArgumentList $atHost -ExistingVms ($bothVms -f 'off')
    $script:AdeRerun      = Invoke-DeployScript -ArgumentList '-SkipEncryption' -ExistingVms ($bothVms -f 'off')
    $script:AdeWorldOn    = Invoke-DeployScript -ArgumentList '-SkipEncryption' -ExistingVms 'dev-skycraft-swc-auth-vm=off,dev-skycraft-swc-world-vm=on'

    $script:AllRuns = @($script:V6Ade, $script:V6Skip, $script:V6AtHost, $script:NoBsv2, $script:NoBsv2D, $script:Unlisted,
        $script:NoFeature, $script:NoFeatureWhat, $script:FeatureUnread, $script:AdeNoFeature, $script:AtHostRerun, $script:AtHostOnPlain, $script:AdeRerun, $script:AdeWorldOn)
}

AfterAll {
    if ($script:Stub.Directory) { Remove-Item -LiteralPath $script:Stub.Directory -Recurse -Force -ErrorAction SilentlyContinue }
}

Describe 'Lab 3.2 Deploy-Bicep.ps1 - test harness' {
    It 'shadows the real Az commands instead of touching a subscription' {
        foreach ($run in $script:AllRuns) {
            $run.Refused | Should -BeFalse -Because "the harness must never fall through to the real Az commands (exit $($run.ExitCode)): $($run.Output)"
        }
    }
}

Describe 'Lab 3.2 Deploy-Bicep.ps1 - D v6 sizes and Azure Disk Encryption (#615)' {
    It 'stops with exit 1 before any deployment when a v6 size meets Azure Disk Encryption' {
        $run = $script:V6Ade
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match 'does not support Azure Disk Encryption'
        $run.Calls | Should -BeNullOrEmpty
    }

    It 'deploys a v6 size with -SkipEncryption' {
        $run = $script:V6Skip
        $run.ExitCode | Should -Be 0 -Because "output was:`n$($run.Output)"
        $run.Calls | Should -Be @('New-AzSubscriptionDeployment:Standard_D4s_v6:AzureDiskEncryption')
    }

    It 'deploys a v6 size with encryption at host' {
        $run = $script:V6AtHost
        $run.ExitCode | Should -Be 0 -Because "output was:`n$($run.Output)"
        $run.Calls | Should -Be @('New-AzSubscriptionDeployment:Standard_D2s_v6:EncryptionAtHost')
    }
}

Describe 'Lab 3.2 Deploy-Bicep.ps1 - encryption at host, the alternative (#538)' {
    It 'stops before any deployment or preview when the feature is <state>, and says how to register it' -ForEach @(
        @{ state = 'not registered'; run = 'NoFeature'; pattern = 'state: NotRegistered' }
        @{ state = 'not registered (-WhatIf)'; run = 'NoFeatureWhat'; pattern = 'state: NotRegistered' }
        @{ state = 'unreadable'; run = 'FeatureUnread'; pattern = 'state: unknown: stub: no permission' }
    ) {
        $result = (Get-Variable -Scope Script -Name $run).Value
        $result.ExitCode | Should -Be 1 -Because "output was:`n$($result.Output)"
        $result.Output | Should -Match $pattern
        $result.Output | Should -Match 'Register-AzProviderFeature -FeatureName EncryptionAtHost'
        $result.Calls | Should -BeNullOrEmpty
    }

    It 'does not need the feature for the default strategy' {
        $run = $script:AdeNoFeature
        $run.ExitCode | Should -Be 0 -Because "output was:`n$($run.Output)"
        $run.Calls | Should -Be @('New-AzSubscriptionDeployment:Standard_B2ls_v2:AzureDiskEncryption')
    }

    It 'deploys again over VMs that have the setting the strategy needs' {
        $script:AtHostRerun.ExitCode | Should -Be 0 -Because "output was:`n$($script:AtHostRerun.Output)"
        $script:AtHostRerun.Calls | Should -Be @('New-AzSubscriptionDeployment:Standard_B2ls_v2:EncryptionAtHost')
        $script:AdeRerun.ExitCode | Should -Be 0 -Because "output was:`n$($script:AdeRerun.Output)"
        $script:AdeRerun.Calls | Should -Be @('New-AzSubscriptionDeployment:Standard_B2ls_v2:AzureDiskEncryption')
    }

    It 'stops when the VMs exist without encryption at host, and names the VMs and the ADE limit' {
        $run = $script:AtHostOnPlain
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match 'dev-skycraft-swc-auth-vm, dev-skycraft-swc-world-vm exists with encryption at host off'
        $run.Output | Should -Match 'ever had, Azure Disk Encryption'
        $run.Calls | Should -BeNullOrEmpty
    }

    It 'stops the default strategy when Step 3.2.21 switched the World VM on, and names only that VM' {
        $run = $script:AdeWorldOn
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match '\[ERROR\] dev-skycraft-swc-world-vm exists with encryption at host on'
        $run.Calls | Should -BeNullOrEmpty
    }
}

Describe 'Lab 3.2 Deploy-Bicep.ps1 - the vCPU quota of the size family (#726)' {
    It 'stops with exit 1 before any deployment when the default size has no cores, and names the family and the sizes that fit' {
        $run = $script:NoBsv2
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match "needs 4 more cores of 'standardBsv2Family'.*0 free"
        $run.Output | Should -Match 'Standard_D2als_v6, Standard_D2s_v6, Standard_D4s_v6, Standard_B2ats_v2, Standard_E2bs_v5'
        $run.Output | Should -Not -Match 'Standard_B2ls_v2,|Standard_B2s_v2,'
        $run.Calls | Should -BeNullOrEmpty
    }

    It 'deploys a size of a family that has room, although another family has none' {
        $run = $script:NoBsv2D
        $run.ExitCode | Should -Be 0 -Because "output was:`n$($run.Output)"
        $run.Calls | Should -Be @('New-AzSubscriptionDeployment:Standard_D2als_v6:AzureDiskEncryption')
    }

    It 'accepts Standard_E2bs_v5 with Azure Disk Encryption when the B v2 family has no cores (#539)' {
        $run = $script:NoBsv2E
        $run.ExitCode | Should -Be 0 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match 'VM Size:\s+Standard_E2bs_v5'
        $run.Calls | Should -Be @('WhatIf')
    }

    It 'warns and leaves the decision to the deployment when the region lists no quota for the family' {
        $run = $script:Unlisted
        $run.ExitCode | Should -Be 0 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match "No vCPU quota is listed for 'standardBsv2Family'"
        $run.Calls | Should -Be @('New-AzSubscriptionDeployment:Standard_B2ls_v2:AzureDiskEncryption')
    }
}
