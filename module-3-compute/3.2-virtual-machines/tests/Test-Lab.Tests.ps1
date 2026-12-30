<#
.SYNOPSIS
    Pester 5 tests for the Lab 3.2 validator: it passes on a Portal-built lab, a Bicep-built lab,
    and fails, without crashing, on a broken one.

.DESCRIPTION
    Regression cover for issues #353, #355, #368 and #371. Test-Lab.ps1 looked the NICs up by the
    names only main.bicep gives them (<prefix>-auth-nic, <prefix>-world-nic) and the data disk by
    <prefix>-world-datadisk. The Portal names a NIC <vm-name><digits> and the guide names the disk
    <prefix>-world-vm-data, so on a Portal-built lab the script stopped with "Cannot index into a
    null array" after four checks. These tests run the real Test-Lab.ps1 in a child pwsh process
    against a generated stub of the Az commands it calls, fed by an estate file per scenario, and
    assert the contract:

      1. A lab built the Portal way (Portal NIC and disk names) passes: exit 0.
      2. A lab built the Bicep way (Bicep NIC names) passes: exit 0.
      3. Each broken state fails with its own [FAIL] line and exit 1: a NIC outside its
         application security group or the egress pool, a missing data disk, the auth VM not
         encrypted with Azure Disk Encryption, the world VM encrypted (Lab 5.2 needs it plain,
         #368), no key vault.
      4. With -EncryptionStrategy EncryptionAtHost each VM must have encryption at host, and neither
         Azure Disk Encryption nor a key vault is needed (#538).
      5. A missing VM is a failure, not a crash: the summary is still printed and the run exits 1.

    No subscription is needed, and none is used: tests/Support/LabScriptStub.psm1 aborts the child
    with exit 99 unless every stubbed command resolves to the stub.

.EXAMPLE
    Invoke-Pester -Path .\Test-Lab.Tests.ps1

.NOTES
    Project: SkyCraft
    Lab: 3.2 - Virtual Machines
#>

#Requires -Version 7.0
#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

BeforeAll {
    Import-Module (Join-Path $PSScriptRoot '..' '..' '..' 'tests' 'Support' 'LabScriptStub.psm1') -Force

    $script:ScriptPath = (Resolve-Path (Join-Path $PSScriptRoot '..' 'scripts' 'Test-Lab.ps1')).Path
    # Exactly the script's '#Requires -Modules' line: these are imported for real before the stub.
    $script:RequiredModules = @('Az.Accounts', 'Az.Compute', 'Az.Network', 'Az.KeyVault')
    $script:StubCommands = @(
        'Get-AzContext'
        'Get-AzVM'
        'Get-AzNetworkInterface'
        'Get-AzLoadBalancer'
        'Get-AzKeyVault'
        'Get-AzVMDiskEncryptionStatus'
        'Get-AzVmss'
    )

    # The stub answers from the estate file named by SKYCRAFT_STUB_ESTATE (JSON). A VM or scale
    # set that is not in it is reported as ResourceNotFound, as the real getters do.
    $script:StubBody = @'
$script:Estate = Get-Content -Raw -LiteralPath $env:SKYCRAFT_STUB_ESTATE | ConvertFrom-Json

function Write-StubNotFound {
    param([string]$Type, [string]$Name, [string]$ResourceGroup)
    Write-Error -ErrorId 'ResourceNotFound' -Message "The Resource '$Type/$Name' under resource group '$ResourceGroup' was not found."
}

function Get-AzContext {
    [CmdletBinding()]
    param()
    [pscustomobject]@{ Subscription = [pscustomobject]@{ Id = '00000000-0000-0000-0000-000000000000' } }
}

function Get-AzVM {
    [CmdletBinding()]
    param([string]$ResourceGroupName, [string]$Name, [switch]$Status)
    $vm = $script:Estate.vms.$Name
    if (-not $vm) { Write-StubNotFound -Type 'Microsoft.Compute/virtualMachines' -Name $Name -ResourceGroup $ResourceGroupName; return }
    if ($Status) {
        return [pscustomobject]@{
            Name     = $Name
            Statuses = @(
                [pscustomobject]@{ Code = 'ProvisioningState/succeeded'; DisplayStatus = 'Provisioning succeeded' }
                [pscustomobject]@{ Code = "PowerState/$($vm.power)"; DisplayStatus = "VM $($vm.power)" }
            )
        }
    }
    [pscustomobject]@{
        Name           = $Name
        ProvisioningState = if ($vm.state) { $vm.state } else { 'Succeeded' }
        Zones          = @($vm.zones)
        SecurityProfile = $(if ($vm.atHost) { [pscustomobject]@{ EncryptionAtHost = $true } })
        NetworkProfile = [pscustomobject]@{ NetworkInterfaces = @($vm.nicIds | ForEach-Object { [pscustomobject]@{ Id = $_ } }) }
        StorageProfile = [pscustomobject]@{
            DataDisks = @($vm.dataDisks | ForEach-Object {
                [pscustomobject]@{ Lun = $_.lun; Name = $_.name; DiskSizeGB = $_.sizeGB; ManagedDisk = [pscustomobject]@{ Id = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Compute/disks/$($_.name)" } }
            })
        }
    }
}

function Get-AzNetworkInterface {
    [CmdletBinding()]
    param([string]$ResourceId, [string]$Name, [string]$ResourceGroupName)
    $nic = $script:Estate.nics.$ResourceId
    if (-not $nic) { Write-StubNotFound -Type 'Microsoft.Network/networkInterfaces' -Name $ResourceId -ResourceGroup 'rg'; return }
    [pscustomobject]@{
        Id               = $ResourceId
        IpConfigurations = @([pscustomobject]@{
            Id                        = "$ResourceId/ipConfigurations/ipconfig1"
            Subnet                    = [pscustomobject]@{ Id = $nic.subnetId }
            ApplicationSecurityGroups = @($nic.asgIds | ForEach-Object { [pscustomobject]@{ Id = $_ } })
        })
    }
}

function Get-AzLoadBalancer {
    [CmdletBinding()]
    param([string]$ResourceGroupName, [string]$Name)
    [pscustomobject]@{
        Name                = $Name
        BackendAddressPools = @($script:Estate.lb.pools.PSObject.Properties | ForEach-Object {
            [pscustomobject]@{ Name = $_.Name; BackendIpConfigurations = @($_.Value | ForEach-Object { [pscustomobject]@{ Id = $_ } }) }
        })
    }
}

function Get-AzKeyVault {
    [CmdletBinding()]
    param([string]$VaultName, [string]$ResourceGroupName)
    $kv = $script:Estate.keyVault
    if (-not $kv -or $kv.name -ne $VaultName) { return }
    [pscustomobject]@{ VaultName = $kv.name; EnabledForDiskEncryption = [bool]$kv.enabledForDiskEncryption }
}

function Get-AzVMDiskEncryptionStatus {
    [CmdletBinding()]
    param([string]$ResourceGroupName, [string]$VMName)
    $vm = $script:Estate.vms.$VMName
    if (-not $vm) { Write-StubNotFound -Type 'Microsoft.Compute/virtualMachines' -Name $VMName -ResourceGroup $ResourceGroupName; return }
    [pscustomobject]@{ OsVolumeEncrypted = $vm.ade.os; DataVolumesEncrypted = $vm.ade.data }
}

function Get-AzVmss {
    [CmdletBinding()]
    param([string]$ResourceGroupName, [string]$VMScaleSetName)
    if (@($script:Estate.vmss) -notcontains $VMScaleSetName) {
        Write-StubNotFound -Type 'Microsoft.Compute/virtualMachineScaleSets' -Name $VMScaleSetName -ResourceGroup $ResourceGroupName
        return
    }
    [pscustomobject]@{ Name = $VMScaleSetName }
}
'@

    # A dev estate as the guide leaves it. -Bicep switches to the names main.bicep gives the NICs;
    # every other switch breaks one thing.
    function Get-StubEstate {
        param(
            [switch]$Bicep,
            [switch]$NoAuthAsg,
            [switch]$WorldNotInEgress,
            [switch]$NoDataDisk,
            [switch]$AuthUnencrypted,
            [switch]$AuthAdeInProgress,
            [switch]$WorldEncrypted,
            [switch]$WorldAdeEmpty,
            [switch]$NoKeyVault,
            [switch]$NoWorldVm,
            [switch]$WorldVmFailed,
            [switch]$LeftoverVmss,
            [string[]]$AtHost = @(),
            [string[]]$AuthZone = @('1'),
            [string[]]$WorldZone = @('2'),
            [string]$KeyVaultName = 'dev-skycraft-swc-kv'
        )
        $rg      = '/subscriptions/s/resourceGroups/dev-skycraft-swc-rg/providers'
        $subnets = "$rg/Microsoft.Network/virtualNetworks/dev-skycraft-swc-vnet/subnets"
        $asgs    = "$rg/Microsoft.Network/applicationSecurityGroups"
        $authNic  = if ($Bicep) { "$rg/Microsoft.Network/networkInterfaces/dev-skycraft-swc-auth-nic" } else { "$rg/Microsoft.Network/networkInterfaces/dev-skycraft-swc-auth-vm628" }
        $worldNic = if ($Bicep) { "$rg/Microsoft.Network/networkInterfaces/dev-skycraft-swc-world-nic" } else { "$rg/Microsoft.Network/networkInterfaces/dev-skycraft-swc-world-vm113" }
        # The guide's name; main.bicep uses it too since #355.
        $diskName = 'dev-skycraft-swc-world-vm-data'

        $vms = [ordered]@{
            'dev-skycraft-swc-auth-vm' = @{
                power = 'running'; zones = @($AuthZone); nicIds = @($authNic); dataDisks = @()
                ade = @{ os = $(if ($AuthUnencrypted) { 'NotEncrypted' } elseif ($AuthAdeInProgress) { 'EncryptionInProgress' } else { 'Encrypted' }); data = 'NotMounted' }
            }
        }
        if (-not $NoWorldVm) {
            $vms['dev-skycraft-swc-world-vm'] = @{
                power = 'running'; zones = @($WorldZone); nicIds = @($worldNic)
                state = $(if ($WorldVmFailed) { 'Failed' } else { 'Succeeded' })
                dataDisks = @(if (-not $NoDataDisk) { @{ lun = 0; name = $diskName; sizeGB = 64 } })
                ade = $(if ($WorldAdeEmpty) { @{ os = $null; data = $null } } elseif ($WorldEncrypted) { @{ os = 'Encrypted'; data = 'Encrypted' } } else { @{ os = 'NotEncrypted'; data = 'NotEncrypted' } })
            }
        }
        foreach ($name in @($vms.Keys)) { $vms[$name].atHost = $name -in $AtHost }
        $egress = @("$authNic/ipConfigurations/ipconfig1")
        if (-not $WorldNotInEgress) { $egress += "$worldNic/ipConfigurations/ipconfig1" }

        @{
            vms  = $vms
            nics = @{
                $authNic  = @{ subnetId = "$subnets/AuthSubnet"; asgIds = @(if (-not $NoAuthAsg) { "$asgs/dev-skycraft-swc-asg-auth" }) }
                $worldNic = @{ subnetId = "$subnets/WorldSubnet"; asgIds = @("$asgs/dev-skycraft-swc-asg-world") }
            }
            lb   = @{ pools = [ordered]@{
                'dev-skycraft-swc-lb-be-auth'     = @("$authNic/ipConfigurations/ipconfig1")
                'dev-skycraft-swc-lb-be-world'    = @("$worldNic/ipConfigurations/ipconfig1")
                'dev-skycraft-swc-lb-be-outbound' = $egress
            } }
            keyVault = $(if ($NoKeyVault) { $null } else { @{ name = $KeyVaultName; enabledForDiskEncryption = $true } })
            vmss     = @(if ($LeftoverVmss) { 'dev-skycraft-swc-world-vmss' })
        }
    }

    function Invoke-Validator {
        param([hashtable]$Estate, [string[]]$ArgumentList = @(), [string]$ProfileName = '')
        $path = Join-Path $script:Stub.Directory ('estate-' + [guid]::NewGuid().ToString('N') + '.json')
        $Estate | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $path -Encoding utf8
        Invoke-LabScriptWithStub -Stub $script:Stub -ScriptPath $script:ScriptPath -ArgumentList $ArgumentList -Environment @{ SKYCRAFT_STUB_ESTATE = $path; SKYCRAFT_PROFILE = $ProfileName }
    }

    $script:Stub = Initialize-LabScriptStub -Name 'SkyCraftLab32TestLabStub' -Command $script:StubCommands `
        -Body $script:StubBody -RequiredModule $script:RequiredModules

    # One child process per scenario, reused by the assertions below.
    $script:Portal          = Invoke-Validator (Get-StubEstate)
    $script:BicepBuilt      = Invoke-Validator (Get-StubEstate -Bicep)
    $script:NoAuthAsg       = Invoke-Validator (Get-StubEstate -NoAuthAsg)
    $script:NoEgress        = Invoke-Validator (Get-StubEstate -WorldNotInEgress)
    $script:NoDataDisk      = Invoke-Validator (Get-StubEstate -NoDataDisk)
    $script:AuthUnencrypted = Invoke-Validator (Get-StubEstate -AuthUnencrypted)
    $script:AuthNoVault     = Invoke-Validator (Get-StubEstate -AuthUnencrypted -NoKeyVault)
    $script:AuthAdeProgress = Invoke-Validator (Get-StubEstate -AuthAdeInProgress)
    $script:WorldEncrypted  = Invoke-Validator (Get-StubEstate -WorldEncrypted)
    $script:WorldAdeEmpty   = Invoke-Validator (Get-StubEstate -WorldAdeEmpty)
    $script:NoKeyVault      = Invoke-Validator (Get-StubEstate -NoKeyVault)
    $script:NoWorldVm       = Invoke-Validator (Get-StubEstate -NoWorldVm)
    $script:LeftoverVmss    = Invoke-Validator (Get-StubEstate -LeftoverVmss)
    $script:WorldVmFailed   = Invoke-Validator (Get-StubEstate -WorldVmFailed)
    # Key vault names are globally unique: a learner may have had to pick another one.
    $script:OwnVault        = Invoke-Validator (Get-StubEstate -KeyVaultName 'dev-skycraft-swc-kv-mb') -ArgumentList '-KeyVaultName', 'dev-skycraft-swc-kv-mb'

    # The student profile accepts VMs in no zone, but not in a wrong one (#387).
    $script:NoZoneFull      = Invoke-Validator (Get-StubEstate -AuthZone @() -WorldZone @())
    $script:NoZoneStudent   = Invoke-Validator (Get-StubEstate -AuthZone @() -WorldZone @()) -ProfileName 'Student'
    $script:BadZoneStudent  = Invoke-Validator (Get-StubEstate -WorldZone '3') -ProfileName 'Student'

    # Encryption at host, the alternative to Azure Disk Encryption (#538): no key vault, no ADE.
    $atHostRun = '-EncryptionStrategy', 'EncryptionAtHost'
    $vmNames = 'dev-skycraft-swc-auth-vm', 'dev-skycraft-swc-world-vm'
    $script:AtHost         = Invoke-Validator (Get-StubEstate -Bicep -AuthUnencrypted -WorldAdeEmpty -NoKeyVault -AtHost $vmNames) -ArgumentList $atHostRun
    $script:AtHostWorldOff = Invoke-Validator (Get-StubEstate -Bicep -AuthUnencrypted -NoKeyVault -AtHost $vmNames[0]) -ArgumentList $atHostRun
    $script:AtHostNoWorld  = Invoke-Validator (Get-StubEstate -AuthUnencrypted -NoKeyVault -NoWorldVm -AtHost $vmNames) -ArgumentList $atHostRun

    $script:AllRuns = @(
        $script:AtHost, $script:AtHostWorldOff, $script:AtHostNoWorld, $script:WorldAdeEmpty,
        $script:NoZoneFull, $script:NoZoneStudent, $script:BadZoneStudent,
        $script:Portal, $script:BicepBuilt, $script:NoAuthAsg, $script:NoEgress, $script:NoDataDisk,
        $script:AuthUnencrypted, $script:AuthNoVault, $script:AuthAdeProgress, $script:WorldEncrypted, $script:NoKeyVault, $script:NoWorldVm, $script:LeftoverVmss,
        $script:WorldVmFailed, $script:OwnVault
    )
}

AfterAll {
    if ($script:Stub.Directory) { Remove-Item -LiteralPath $script:Stub.Directory -Recurse -Force -ErrorAction SilentlyContinue }
}

Describe 'Lab 3.2 Test-Lab.ps1 - test harness' {
    It 'shadows the real Az commands instead of touching a subscription' {
        foreach ($run in $script:AllRuns) {
            $run.Refused | Should -BeFalse -Because "the harness must never fall through to the real Az commands (exit $($run.ExitCode)): $($run.Output)"
        }
    }
}

Describe 'Lab 3.2 Test-Lab.ps1 - zones in the student profile (#387)' {
    It 'passes VMs in no zone' {
        $script:NoZoneStudent.ExitCode | Should -Be 0 -Because "output was:`n$($script:NoZoneStudent.Output)"
    }

    It 'fails a VM in a wrong zone' {
        $script:BadZoneStudent.ExitCode | Should -Be 1 -Because "output was:`n$($script:BadZoneStudent.Output)"
        $script:BadZoneStudent.Output | Should -Match 'Failed: 1'
    }

    It 'fails VMs in no zone when the profile is unset' {
        $script:NoZoneFull.ExitCode | Should -Be 1 -Because "output was:`n$($script:NoZoneFull.Output)"
        $script:NoZoneFull.Output | Should -Match 'Failed: 2'
    }
}

Describe 'Lab 3.2 Test-Lab.ps1 - passes whichever path built the lab (#355, #362)' {
    It 'passes a lab built in the Portal, whose NICs are named after the VM plus digits' {
        $script:Portal.ExitCode | Should -Be 0 -Because "output was:`n$($script:Portal.Output)"
        $script:Portal.Output   | Should -Match 'Failed: 0'
        $script:Portal.Output   | Should -Not -MatchExactly '\bFAIL\b'
    }

    It 'passes a lab built with the Bicep, whose NICs carry the template names' {
        $script:BicepBuilt.ExitCode | Should -Be 0 -Because "output was:`n$($script:BicepBuilt.Output)"
        $script:BicepBuilt.Output   | Should -Match 'Failed: 0'
    }

    It 'passes with the vault -KeyVaultName names, when the default name was taken' {
        $script:OwnVault.ExitCode | Should -Be 0 -Because "output was:`n$($script:OwnVault.Output)"
        $script:OwnVault.Output   | Should -Match 'Key vault dev-skycraft-swc-kv-mb enabled for disk encryption[^\r\n]*PASS'
    }

    It 'warns about a scale set left behind without failing the run' {
        $script:LeftoverVmss.ExitCode | Should -Be 0 -Because "output was:`n$($script:LeftoverVmss.Output)"
        $script:LeftoverVmss.Output   | Should -Match '\[WARN\][^\r\n]*dev-skycraft-swc-world-vmss'
    }
}

Describe 'Lab 3.2 Test-Lab.ps1 - Azure Disk Encryption is optional (#534)' {
    It 'reports, not fails, an auth VM that is plainly not encrypted, with the key vault present or not' {
        foreach ($run in $script:AuthUnencrypted, $script:AuthNoVault) {
            $run.ExitCode | Should -Be 0 -Because "output was:`n$($run.Output)"
            $run.Output   | Should -Match '\[INFO\] Azure Disk Encryption: not applied to the Auth VM'
            $run.Output   | Should -Not -Match 'Auth VM OS disk encrypted'
            $run.Output   | Should -Not -Match 'enabled for disk encryption'
        }
        $script:AuthUnencrypted.Output | Should -Match 'key vault dev-skycraft-swc-kv present'
        $script:AuthNoVault.Output     | Should -Match 'key vault dev-skycraft-swc-kv not present'
    }

    It 'still checks the world VM when the auth VM is not encrypted' {
        $script:AuthUnencrypted.Output | Should -Match 'World VM not encrypted with Azure Disk Encryption[^
]*PASS'
    }
}

Describe 'Lab 3.2 Test-Lab.ps1 - encryption at host, the alternative (#538)' {
    It 'passes VMs with encryption at host and asks for neither a key vault nor Azure Disk Encryption' {
        $run = $script:AtHost
        $run.ExitCode | Should -Be 0 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match 'Auth VM has encryption at host[^\r\n]*PASS'
        $run.Output | Should -Match 'World VM has encryption at host[^\r\n]*PASS'
        $run.Output | Should -Not -Match 'enabled for disk encryption|Auth VM OS disk encrypted|\[INFO\]'
    }

    It 'fails when one VM does not have it' {
        $run = $script:AtHostWorldOff
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match 'World VM has encryption at host[^\r\n]*FAIL'
        $run.Output | Should -Match 'Failed: 1'
    }

    It 'fails when a VM is missing' {
        $script:AtHostNoWorld.ExitCode | Should -Be 1 -Because "output was:`n$($script:AtHostNoWorld.Output)"
        $script:AtHostNoWorld.Output | Should -Match 'World VM has encryption at host[^\r\n]*FAIL'
    }

    It 'does not check it without the parameter' {
        $script:Portal.Output | Should -Not -Match 'has encryption at host'
    }
}

Describe 'Lab 3.2 Test-Lab.ps1 - fails on a broken lab' {
    It 'fails <name> with a [FAIL] line that names it' -ForEach @(
        @{ name = 'an auth NIC outside its application security group'; run = 'NoAuthAsg'; pattern = 'Auth NIC in application security group dev-skycraft-swc-asg-auth[^\r\n]*FAIL' }
        @{ name = 'a world NIC outside the egress pool'; run = 'NoEgress'; pattern = 'World VM NIC in egress pool[^\r\n]*FAIL' }
        @{ name = 'a world VM without its data disk'; run = 'NoDataDisk'; pattern = 'data disk at LUN 0[^\r\n]*FAIL' }
        @{ name = 'an auth VM whose encryption is only in progress (#534)'; run = 'AuthAdeProgress'; pattern = 'Auth VM OS disk encrypted[^\r\n]*FAIL' }
        @{ name = 'a world VM that is encrypted (#368)'; run = 'WorldEncrypted'; pattern = 'World VM not encrypted[^\r\n]*FAIL' }
        @{ name = 'a world VM whose encryption status is empty (#538)'; run = 'WorldAdeEmpty'; pattern = 'World VM not encrypted[^\r\n]*FAIL' }
        @{ name = 'a VM left in provisioning state Failed (#371)'; run = 'WorldVmFailed'; pattern = 'World VM provisioning state is Succeeded[^\r\n]*FAIL' }
        @{ name = 'a missing key vault'; run = 'NoKeyVault'; pattern = 'Key vault dev-skycraft-swc-kv[^\r\n]*FAIL' }
    ) {
        $result = (Get-Variable -Scope Script -Name $run).Value
        $result.ExitCode | Should -Be 1 -Because "output was:`n$($result.Output)"
        $result.Output   | Should -Match $pattern
    }

    It 'reports a missing VM as failures and still prints the summary, instead of crashing' {
        $run = $script:NoWorldVm
        $run.ExitCode | Should -Be 1 -Because "output was:`n$($run.Output)"
        $run.Output   | Should -Match 'Test Results Summary'
        $run.Output   | Should -Not -Match 'Cannot index into a null array'
        $run.Output   | Should -Match 'World VM exists and running[^\r\n]*FAIL'
    }
}
