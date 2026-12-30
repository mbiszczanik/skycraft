<#
.SYNOPSIS
    Pester 5 tests: the AzerothCore part of the capstone refuses bad input before it changes anything,
    keeps its password secret, and its check fails when the server does not really answer (#773).

.DESCRIPTION
    Runs the real scripts in a child process against stubbed Az commands
    (tests/Support/LabScriptStub.psm1). Two local listeners on a loopback address stand in for the game
    servers. Nothing reaches Azure and no container is started.

.EXAMPLE
    Invoke-Pester -Path .\tests\Capstone-AzerothCore.Tests.ps1

.NOTES
    Project: SkyCraft
    Issue: #773
#>

#Requires -Version 7.0
#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

BeforeAll {
    $script:RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
    $script:Capstone = Join-Path $script:RepoRoot 'capstone' 'azerothcore'
    Import-Module (Join-Path $PSScriptRoot 'Support' 'LabScriptStub.psm1') -Force

    $script:DeployStub = Initialize-LabScriptStub -Name 'SkyCraftCapstoneStub' -RequiredModule 'Az.Accounts', 'Az.Resources', 'Az.Compute' `
        -Command 'Get-AzContext', 'Get-AzVM', 'Get-AzVMSize', 'Get-AzVMRunCommand', 'New-AzResourceGroupDeployment', 'Get-AzResourceGroupDeploymentWhatIfResult' -Body @'
function Get-AzContext { [pscustomobject]@{ Account = 'stub' } }
function Get-AzVM {
    [CmdletBinding()] param($ResourceGroupName, $Name, [switch]$Status)
    [pscustomobject]@{ Name = $Name; Location = 'swedencentral'; HardwareProfile = [pscustomobject]@{ VmSize = $env:SKYCRAFT_STUB_SIZE }
        Statuses = @('ProvisioningState/succeeded', $env:SKYCRAFT_STUB_POWER -ne '' | ForEach-Object { [pscustomobject]@{ Code = $_ } }) }
}
function Get-AzVMSize {
    [CmdletBinding()] param($ResourceGroupName, $VMName)
    [pscustomobject]@{ Name = 'Standard_B2ats_v2'; MemoryInMB = 1024 }
    [pscustomobject]@{ Name = 'Standard_D2als_v6'; MemoryInMB = 4096 }
}
function Get-AzVMRunCommand {
    [CmdletBinding()] param($ResourceGroupName, $VMName, $RunCommandName, $Expand)
    if ($RunCommandName -eq 'azerothcore-auth') { Write-Error 'was not found'; return }
    [pscustomobject]@{ InstanceView = [pscustomobject]@{ ExecutionState = 'Failed'; ExitCode = 1; Output = ''; Error = 'the reason from the VM' } }
}
function Write-Sent {
    param($Bound)
    @{ address = $Bound.parAllowedIpAddress; location = $Bound.parLocation; password = ConvertFrom-SecureString $Bound.parLoginDbPassword -AsPlainText } |
        ConvertTo-Json | Set-Content -LiteralPath $env:SKYCRAFT_STUB_LOG
}
function New-AzResourceGroupDeployment {
    [CmdletBinding()] param($Name, $ResourceGroupName, $TemplateFile, $parLocation, $parAllowedIpAddress, $parLoginDbPassword)
    Write-Sent $PSBoundParameters
    if ($env:SKYCRAFT_STUB_FAIL) { throw 'the deployment failed' }
    [pscustomobject]@{ ProvisioningState = 'Succeeded'; Outputs = @{ outServerAddress = [pscustomobject]@{ Value = '203.0.113.99' } } }
}
function Get-AzResourceGroupDeploymentWhatIfResult {
    [CmdletBinding()] param($Name, $ResourceGroupName, $TemplateFile, $parLocation, $parAllowedIpAddress, $parLoginDbPassword)
    'the preview'
}
'@

    # A loopback address of its own, so that a real server on the computer is never in the way.
    $script:TestStub = Initialize-LabScriptStub -Name 'SkyCraftCapstoneTestStub' -RequiredModule 'Az.Accounts', 'Az.Network' `
        -Command 'Get-AzContext', 'Get-AzPublicIpAddress', 'Get-AzNetworkSecurityGroup' -Body @'
function Get-AzContext { [pscustomobject]@{ Account = 'stub' } }
function Get-AzPublicIpAddress { [CmdletBinding()] param($ResourceGroupName, $Name) [pscustomobject]@{ IpAddress = '127.77.3.1' } }
function Get-AzNetworkSecurityGroup {
    [CmdletBinding()] param($ResourceGroupName, $Name)
    $source = [System.Collections.Generic.List[string]]($env:SKYCRAFT_STUB_SOURCE -split ',')
    [pscustomobject]@{ SecurityRules = 'Allow-Auth-GamePort', 'Allow-World-GamePort' | ForEach-Object { [pscustomobject]@{ Name = $_; SourceAddressPrefix = $source } } }
}
'@

    function Invoke-Deploy {
        param([string[]]$Argument, [string]$Size = 'Standard_D2als_v6', [string]$Power = 'PowerState/running', [string]$Fail = '')
        $log = Join-Path $script:DeployStub.Directory ([guid]::NewGuid().ToString('N') + '.json')
        $run = Invoke-LabScriptWithStub -Stub $script:DeployStub -ScriptPath (Join-Path $script:Capstone 'scripts' 'Deploy-Bicep.ps1') -ArgumentList $Argument -Environment @{
            SKYCRAFT_STUB_LOG = $log; SKYCRAFT_STUB_SIZE = $Size; SKYCRAFT_STUB_POWER = $Power; SKYCRAFT_STUB_FAIL = $Fail }
        $run.Refused | Should -BeFalse -Because $run.Output
        $sent = if (Test-Path -LiteralPath $log) { Get-Content -Raw -LiteralPath $log | ConvertFrom-Json }
        [pscustomobject]@{ ExitCode = $run.ExitCode; Output = "$($run.Output)"; Sent = $sent }
    }

    # Answers each connection to a port with fixed bytes; the login server first reads the 37 bytes of the logon.
    function Invoke-Check {
        param([string]$Login = '000004', [string]$World = '002AEC01', [string]$Source = '203.0.113.10/32')
        $jobs = foreach ($server in @{ port = 3724; answer = $Login; read = 37 }, @{ port = 8085; answer = $World; read = 0 }) {
            $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Parse('127.77.3.1'), $server.port)
            $listener.Start()
            $job = Start-ThreadJob -ArgumentList $listener, $server -ScriptBlock {
                param($listener, $server)
                $client = $listener.AcceptTcpClient()
                $stream = $client.GetStream()
                $in = [byte[]]::new($server.read)
                if ($server.read) { $stream.ReadExactly($in, 0, $server.read) }
                $out = [Convert]::FromHexString($server.answer)
                $stream.Write($out, 0, $out.Length)
                $client.Dispose()
                [Convert]::ToHexString($in)
            }
            @{ listener = $listener; job = $job }
        }
        try {
            $run = Invoke-LabScriptWithStub -Stub $script:TestStub -ScriptPath (Join-Path $script:Capstone 'scripts' 'Test-Lab.ps1') -Environment @{ SKYCRAFT_STUB_SOURCE = $Source }
            $run.Refused | Should -BeFalse -Because $run.Output
            [pscustomobject]@{ ExitCode = $run.ExitCode; Output = "$($run.Output)"; Logon = Receive-Job $jobs[0].job -Wait }
        }
        finally {
            $jobs | ForEach-Object { $_.listener.Stop(); Remove-Job $_.job -Force }
        }
    }
}

AfterAll {
    foreach ($stub in $script:DeployStub, $script:TestStub) {
        if ($stub.Directory) { Remove-Item -LiteralPath $stub.Directory -Recurse -Force -ErrorAction SilentlyContinue }
    }
}

Describe 'Deploy-Bicep.ps1 of the AzerothCore part' {
    It 'refuses the address <address> and deploys nothing' -ForEach @(
        '*', '0.0.0.0', '10.1.2.3', '172.20.0.1', '192.168.1.5', '100.64.0.1', '127.0.0.1', '169.254.1.1', '224.0.0.1', '203.0.113.0/24', '203.0.113.256', '2001:db8::1' | ForEach-Object { @{ address = $_ } }
    ) {
        $run = Invoke-Deploy -Argument '-Force', '-AllowedIpAddress', "'$address'"
        $run.ExitCode | Should -Be 1 -Because $run.Output
        $run.Output | Should -Match 'is not one public IPv4 address'
        $run.Sent | Should -BeNullOrEmpty
    }

    It 'stops before the deployment: <case>' -ForEach @(
        @{ case = 'a VM is stopped'; size = 'Standard_D2als_v6'; power = 'PowerState/deallocated'; text = 'is not running' }
        @{ case = 'the power state is missing'; size = 'Standard_D2als_v6'; power = ''; text = 'is not running' }
        @{ case = 'the world VM has too little memory'; size = 'Standard_B2ats_v2'; power = 'PowerState/running'; text = 'need 4096 MB' }
        @{ case = 'the memory of the size is unknown'; size = 'Standard_Unknown'; power = 'PowerState/running'; text = 'need 4096 MB' }
    ) {
        $run = Invoke-Deploy -Argument '-Force', '-AllowedIpAddress', '203.0.113.10' -Size $size -Power $power
        $run.ExitCode | Should -Be 1 -Because $run.Output
        $run.Output | Should -Match $text
        $run.Sent | Should -BeNullOrEmpty
    }

    It 'sends the address and a new password each time, and never prints the password' {
        $runs = 1..2 | ForEach-Object { Invoke-Deploy -Argument '-Force', '-AllowedIpAddress', '203.0.113.10' }
        foreach ($run in $runs) {
            $run.ExitCode | Should -Be 0 -Because $run.Output
            $run.Sent.address | Should -Be '203.0.113.10'
            $run.Sent.password | Should -Match '^[0-9A-F]{32}$'
            $run.Output | Should -Not -Match $run.Sent.password
        }
        $runs[0].Sent.password | Should -Not -Be $runs[1].Sent.password
    }

    It 'only previews with -WhatIf' {
        $run = Invoke-Deploy -Argument '-WhatIf', '-AllowedIpAddress', '203.0.113.10'
        $run.ExitCode | Should -Be 0 -Because $run.Output
        $run.Sent | Should -BeNullOrEmpty
    }

    It 'fails and shows the reason from the VM when the deployment fails' {
        $run = Invoke-Deploy -Argument '-Force', '-AllowedIpAddress', '203.0.113.10' -Fail 'yes'
        $run.ExitCode | Should -Be 1 -Because $run.Output
        $run.Output | Should -Match 'the reason from the VM'
        $run.Output | Should -Not -Match $run.Sent.password
    }
}

Describe 'Test-Lab.ps1 of the AzerothCore part' {
    It 'passes when both servers answer, and sends the logon that setup-auth.sh sends' {
        $run = Invoke-Check
        $run.ExitCode | Should -Be 0 -Because $run.Output
        $hello = [regex]::Match((Get-Content -Raw (Join-Path $script:Capstone 'scripts' 'setup-auth.sh')), "hello='([^']+)'").Groups[1].Value
        $bytes = [regex]::Matches($hello, '\\x([0-9a-f]{2})|(.)') | ForEach-Object { $_.Groups[1].Success ? $_.Groups[1].Value.ToUpper() : '{0:X2}' -f [int][char]$_.Groups[2].Value }
        $run.Logon | Should -Be (-join $bytes)
    }

    It 'fails: <case>' -ForEach @(
        @{ case = 'the login server reports a database error'; change = @{ Login = '000008' } }
        @{ case = 'the login server closes the connection'; change = @{ Login = '' } }
        @{ case = 'something else listens on the world port'; change = @{ World = '48545450' } }
        @{ case = 'the ports are open to everyone'; change = @{ Source = '*' } }
        @{ case = 'the ports are open to a second address'; change = @{ Source = '203.0.113.10/32,0.0.0.0/0' } }
    ) {
        $run = Invoke-Check @change
        $run.ExitCode | Should -Be 1 -Because $run.Output
    }
}

Describe 'The files of the AzerothCore part' {
    BeforeAll {
        Import-Module (Join-Path $PSScriptRoot '..' 'tools' 'BicepCli.psm1') -Force
        $script:Template = & (Get-BicepCliPath) build (Join-Path $script:Capstone 'bicep' 'main.bicep') --stdout | ConvertFrom-Json -Depth 50
        $script:RunCommands = $script:Template.resources | Where-Object type -eq 'Microsoft.Compute/virtualMachines/runCommands'
    }

    It 'pins every image by its digest' {
        $images = Select-String -Path (Join-Path $script:Capstone 'scripts' 'compose.*.yml') -Pattern '^\s*image:\s*(\S+)' | ForEach-Object { $_.Matches[0].Groups[1].Value }
        $images.Count | Should -Be 5
        $images | Should -Match '@sha256:[0-9a-f]{64}$'
    }

    It 'fails the deployment when a script fails, and passes the password only as a protected parameter' {
        $script:RunCommands.Count | Should -Be 2
        foreach ($command in $script:RunCommands) {
            $command.properties.treatFailureAsDeploymentFailure | Should -BeTrue
            $command.properties.protectedParameters.name | Should -Be 'LOGIN_PASSWORD'
            $command.properties.parameters.name | Should -Not -Contain 'LOGIN_PASSWORD'
            $command.properties.parameters.value | Should -Not -Match 'parLoginDbPassword'
        }
        $script:Template.parameters.parLoginDbPassword.type | Should -Be 'securestring'
    }

    It 'gives Linux line endings and no command trace to the VM' {
        foreach ($name in 'setup-world.sh', 'setup-auth.sh') {
            $text = [IO.File]::ReadAllText((Join-Path $script:Capstone 'scripts' $name))
            $text | Should -Not -Match "`r"
            $text | Should -Not -Match '(?m)^\s*set\s+-\w*x'
        }
    }

    It 'changes only the source address of the Lab 2.2 port rules' {
        $source = Get-Content -Raw (Join-Path $script:RepoRoot 'module-2-networking/2.2-secure-access/bicep/main.bicep')
        $rule = ($script:Template.resources | Where-Object type -like '*securityRules').properties
        foreach ($game in $script:Template.variables.varGameRules) {
            $block = [regex]::Match($source, "name: '$($game.name)'\s+properties: \{([^}]+)\}").Groups[1].Value
            $block | Should -Match "description: '$([regex]::Escape($game.description))'"
            $block | Should -Match "destinationPortRange: '$($game.port)'"
            foreach ($key in 'protocol', 'sourcePortRange', 'destinationAddressPrefix', 'access', 'direction') {
                $block | Should -Match "${key}: '$([regex]::Escape($rule.$key))'"
            }
            $block | Should -Match "priority: $($rule.priority)\s"
        }
        $rule.sourceAddressPrefix | Should -Match 'parAllowedIpAddress'
    }
}
