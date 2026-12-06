<#
.SYNOPSIS
    Pester 5 tests for Lab 3.2's Deploy-Bicep.ps1: a D v6 size never meets Azure Disk Encryption.

.DESCRIPTION
    Regression cover for issue #615. The D v6 sizes replaced D v3 in the allowed list, and
    Microsoft Learn lists Azure Disk Encryption as not supported on v6 sizes. The script runs in a
    child pwsh against a generated stub of the Az commands it calls and must:

      1. stop with exit 1 before any deployment call when a v6 size meets the default
         AzureDiskEncryption strategy without -SkipEncryption;
      2. deploy a v6 size with -SkipEncryption, or with -EncryptionStrategy EncryptionAtHost.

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
    param([string]$Name, [string]$Location, [string]$TemplateFile, [string]$parEnvironment, [string]$parVmSize,
        [string]$parEncryptionStrategy, [string]$parKeyVaultName, [securestring]$parSshPublicKey)
    Add-Content -LiteralPath $env:SKYCRAFT_STUB_LOG -Value "New-AzSubscriptionDeployment:${parVmSize}:$parEncryptionStrategy"
    [pscustomobject]@{ ProvisioningState = 'Succeeded'; Outputs = @{} }
}
function Get-AzSubscriptionDeploymentWhatIfResult { [CmdletBinding()] param() }
'@

    $script:Stub = Initialize-LabScriptStub -Name 'SkyCraftLab32DeployStub' -Command $script:StubCommands `
        -Body $script:StubBody -RequiredModule $script:RequiredModules
    $script:SshKey = Join-Path $script:Stub.Directory 'stub-key.pub'
    Set-Content -LiteralPath $script:SshKey -Value 'ssh-rsa AAAAstub stub@example'

    function Invoke-DeployScript {
        param([string[]]$ArgumentList)
        $log = Join-Path $script:Stub.Directory ('calls-' + [guid]::NewGuid().ToString('N') + '.log')
        $run = Invoke-LabScriptWithStub -Stub $script:Stub -ScriptPath $script:ScriptPath `
            -ArgumentList (@('-Force', '-SshKeyPath', "'$($script:SshKey)'") + $ArgumentList) -Environment @{ SKYCRAFT_STUB_LOG = $log }
        $calls = if (Test-Path -LiteralPath $log) { @(Get-Content -LiteralPath $log) } else { @() }
        [pscustomobject]@{ ExitCode = $run.ExitCode; Refused = $run.Refused; Output = $run.Output; Calls = $calls }
    }

    $script:V6Ade      = Invoke-DeployScript -ArgumentList '-VmSize', 'Standard_D2s_v6'
    $script:V6Skip     = Invoke-DeployScript -ArgumentList '-VmSize', 'Standard_D4s_v6', '-SkipEncryption'
    $script:V6AtHost   = Invoke-DeployScript -ArgumentList '-VmSize', 'Standard_D2s_v6', '-EncryptionStrategy', 'EncryptionAtHost'
    $script:AllRuns    = @($script:V6Ade, $script:V6Skip, $script:V6AtHost)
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
