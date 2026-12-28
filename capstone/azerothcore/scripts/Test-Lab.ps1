<#
.SYNOPSIS
    Checks the AzerothCore server on dev from outside, as a game client reaches it.

.DESCRIPTION
    Read-only. Run it on the computer whose address you gave to Deploy-Bicep.ps1. It checks that:
    - the two rules let one internet address reach the game ports (machines inside the SkyCraft
      networks can always reach them, by Azure's default rule for virtual networks)
    - the login server answers a logon for an unknown account with "unknown account", which it can
      only say after it asked the database on the world VM
    - the world server greets a client

    A port that merely accepts a connection is not a pass.

.EXAMPLE
    .\Test-Lab.ps1

.NOTES
    Project: SkyCraft
    Author: Marcin Biszczanik
    Date: 2026-12-28
    Issue: #773
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts, Az.Network

[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false

trap { Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red; Exit-Lab -FailureCount 1 }

$rgName = 'dev-skycraft-swc-rg'

function Get-ServerAnswer {
    <#
    .SYNOPSIS
        Connects, sends bytes if given, and returns the first bytes of the answer as hex text.
    .NOTES
        Project: SkyCraft
    #>
    param([string]$Address, [int]$Port, [byte[]]$Send = @(), [int]$Count)

    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        if (-not $client.ConnectAsync($Address, $Port).Wait(10000)) {
            throw "no connection to port $Port in 10 seconds. Does this computer have the address you allowed?"
        }
        $stream = $client.GetStream()
        $stream.ReadTimeout = 10000
        if ($Send.Count) { $stream.Write($Send, 0, $Send.Count) }
        $buffer = [byte[]]::new($Count)
        for ($have = 0; $have -lt $Count; $have += $read) {
            $read = $stream.Read($buffer, $have, $Count - $have)
            if ($read -eq 0) { throw 'the server closed the connection without an answer' }
        }
        [BitConverter]::ToString($buffer) -replace '-'
    }
    finally { $client.Dispose() }
}

Write-Host "`n=== Capstone Part 2 - AzerothCore checks ===" -ForegroundColor Cyan
if (-not (Get-AzContext)) { throw "Not logged into Azure. Run 'Connect-AzAccount' first." }

$address = (Get-AzPublicIpAddress -ResourceGroupName $rgName -Name 'dev-skycraft-swc-lb-pip').IpAddress
Write-Host "  Server address: $address`n"
Reset-LabCheckCount

$null = foreach ($rule in @{ nsg = 'dev-skycraft-swc-auth-nsg'; name = 'Allow-Auth-GamePort' }, @{ nsg = 'dev-skycraft-swc-world-nsg'; name = 'Allow-World-GamePort' }) {
    Invoke-LabCheck -Name "$($rule.name) lets one internet address in" -Test {
        $found = (Get-AzNetworkSecurityGroup -ResourceGroupName $rgName -Name $rule.nsg).SecurityRules | Where-Object Name -eq $rule.name
        if (-not $found) { throw 'the rule does not exist' }
        $source = @($found.SourceAddressPrefix)
        if ($source.Count -ne 1 -or $source[0] -notmatch '^[\d.]+/32$') {
            throw "the source is '$($source -join ', ')'. Run Deploy-Bicep.ps1 again: a deployment of Lab 2.2 opens the ports to everyone."
        }
        $true
    }
}

$null = Invoke-LabCheck -Name 'The login server (3724) answers from its database' -Test {
    # Logon of the unknown account "A-B" by a 3.3.5a client (build 12340); 00 00 04 = unknown account.
    $text = { param($Value) [Text.Encoding]::ASCII.GetBytes($Value) }
    $logon = [byte[]](0, 8, 33, 0) + (& $text "WoW`0") + [byte[]](3, 3, 5, 0x34, 0x30) + (& $text "68x`0niW`0SUne") +
        [byte[]](0, 0, 0, 0, 127, 0, 0, 1, 3) + (& $text 'A-B')
    $answer = Get-ServerAnswer -Address $address -Port 3724 -Send $logon -Count 3
    if ($answer -ne '000004') { throw "unexpected answer $answer" }
    $true
}

$null = Invoke-LabCheck -Name 'The world server (8085) greets a client' -Test {
    # Two bytes of length, then the message number of the greeting, 0x01EC.
    $answer = Get-ServerAnswer -Address $address -Port 8085 -Count 4
    if (-not $answer.EndsWith('EC01')) { throw "unexpected answer $answer" }
    $true
}

$count = Get-LabCheckCount
Exit-Lab -FailureCount $count.Failed -PassCount $count.Passed -SkipCount $count.Skipped
