<#
.SYNOPSIS
    Installs an AzerothCore game server on the two dev VMs (optional part 2 of the capstone).

.DESCRIPTION
    Deploys ../bicep/main.bicep into dev-skycraft-swc-rg:
    - limits the game ports 3724 and 8085 of the dev security groups to one public address
    - runs setup-world.sh on the world VM: database, map data and world server on the data disk
    - runs setup-auth.sh on the auth VM: login server

    Each run makes a new password for the database user of the login server. A second run repairs an
    unfinished first one and keeps the game data.

    Prerequisites: the dev part of Labs 2.2, 2.3 and 3.2 (capstone Stage 3), both VMs running.

.PARAMETER AllowedIpAddress
    The only public IPv4 address that may reach the game ports: the one your game client uses.

.PARAMETER WhatIf
    Run deployment in what-if mode (dry run).

.PARAMETER Force
    Skip confirmation prompt for non-interactive execution.

.EXAMPLE
    .\Deploy-Bicep.ps1 -AllowedIpAddress 203.0.113.10

.EXAMPLE
    .\Deploy-Bicep.ps1 -AllowedIpAddress 203.0.113.10 -WhatIf

.NOTES
    Project: SkyCraft
    Author: Marcin Biszczanik
    Date: 2026-12-28
    Issue: #773
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts, Az.Resources, Az.Compute

[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingConvertToSecureStringWithPlainText', '',
    Justification = 'The password is made here at random; SecureString keeps it out of the deployment record.')]
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$AllowedIpAddress,

    [Parameter()]
    [switch]$WhatIf,

    [Parameter()]
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false

trap { Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red; Exit-Lab -FailureCount 1 }

$rgName       = 'dev-skycraft-swc-rg'
$worldVmName  = 'dev-skycraft-swc-world-vm'
$authVmName   = 'dev-skycraft-swc-auth-vm'
$templatePath = Join-Path $PSScriptRoot '../bicep/main.bicep'

Write-Host "`n=== Capstone Part 2 - AzerothCore on dev ===" -ForegroundColor Cyan

# Check everything that can be wrong before anything changes.
Write-Host "`n[1/3] Checking the address and the VMs..." -ForegroundColor Yellow

# Private, shared, loopback, link-local, multicast and reserved ranges never reach a public address in Azure.
$octet = '(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)'
$notPublic = '^(0|10|127|22[4-9]|2[3-5]\d)\.|^100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.|^169\.254\.|^172\.(1[6-9]|2\d|3[01])\.|^192\.168\.'
if ($AllowedIpAddress -notmatch "^$octet(\.$octet){3}$" -or $AllowedIpAddress -match $notPublic) {
    throw "'$AllowedIpAddress' is not one public IPv4 address. Open https://api.ipify.org on the computer with the game client and pass the address it shows."
}

if (-not (Get-AzContext)) { throw "Not logged into Azure. Run 'Connect-AzAccount' first." }

$vms = foreach ($name in $worldVmName, $authVmName) {
    $vm = Get-AzVM -ResourceGroupName $rgName -Name $name
    $power = "$((Get-AzVM -ResourceGroupName $rgName -Name $name -Status).Statuses.Code -like 'PowerState/*')"
    if ($power -ne 'PowerState/running') { throw "$name is not running ($power). Start it first: Start-AzVM -ResourceGroupName $rgName -Name $name" }
    $vm
}

$worldSize = $vms[0].HardwareProfile.VmSize
$memory = (Get-AzVMSize -ResourceGroupName $rgName -VMName $worldVmName | Where-Object Name -eq $worldSize).MemoryInMB
if ($memory -lt 4096) {
    throw "$worldVmName has the size $worldSize with $memory MB of memory; the database and the world server need 4096 MB. Deploy Lab 3.2 with a larger -VmSize."
}
if ($worldSize -like 'Standard_B*') {
    Write-Host "  [WARN] $worldSize is a burstable size. The world server uses about one core all the time, more than the size may use for long, so Azure slows it down later. Standard_D2als_v6 has no such limit." -ForegroundColor Yellow
}
Write-Host "  Both VMs run; world VM: $worldSize, $memory MB" -ForegroundColor Green

Write-Host "`n[2/3] This deployment:" -ForegroundColor Yellow
Write-Host "  - lets only $AllowedIpAddress reach the ports 3724 and 8085 of dev"
Write-Host "  - uses the data disk of $worldVmName (it is formatted only if it is empty)"
Write-Host "  - installs Docker and the AzerothCore images on both VMs"

if (-not $WhatIf -and -not $Force) {
    $choices = [System.Management.Automation.Host.ChoiceDescription[]]@(
        [System.Management.Automation.Host.ChoiceDescription]::new('&Yes', 'Deploy the changes listed above.')
        [System.Management.Automation.Host.ChoiceDescription]::new('&No', 'Cancel. Nothing is deployed.')
    )
    try { $answer = $Host.UI.PromptForChoice('Capstone Part 2 - AzerothCore', "`nProceed with deployment?", $choices, 1) }
    catch { throw 'Cannot ask for confirmation: this session has no interactive console. Run again with -Force. Nothing was deployed.' }
    if ($answer -ne 0) {
        Write-Host 'Deployment cancelled.' -ForegroundColor Yellow
        Exit-Lab -FailureCount 1
    }
}

Write-Host "`n[3/3] Deploying (about 15 minutes the first time)..." -ForegroundColor Yellow

$random = [byte[]]::new(16)
[Security.Cryptography.RandomNumberGenerator]::Fill($random)
$password = [BitConverter]::ToString($random) -replace '-'
$deployParams = @{
    Name                = "azerothcore-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
    ResourceGroupName   = $rgName
    TemplateFile        = $templatePath
    parLocation         = $vms[0].Location
    parAllowedIpAddress = $AllowedIpAddress
    parLoginDbPassword  = ConvertTo-SecureString $password -AsPlainText -Force
}

if ($WhatIf) {
    Get-AzResourceGroupDeploymentWhatIfResult @deployParams | Write-LabWhatIfResult
    Write-Host "`n  What-if completed. Nothing was deployed." -ForegroundColor Cyan
    Exit-Lab -FailureCount 0
}

$reason = ''
try {
    $deployment = New-AzResourceGroupDeployment @deployParams
    if ($deployment.ProvisioningState -ne 'Succeeded') { $reason = "state $($deployment.ProvisioningState)" }
}
catch { $reason = $_.Exception.Message }

if ($reason) {
    Write-Host "`n[FAILED] The deployment failed: $reason" -ForegroundColor Red
    foreach ($run in @{ vm = $worldVmName; name = 'azerothcore-world' }, @{ vm = $authVmName; name = 'azerothcore-auth' }) {
        $view = (Get-AzVMRunCommand -ResourceGroupName $rgName -VMName $run.vm -RunCommandName $run.name -Expand InstanceView -ErrorAction SilentlyContinue).InstanceView
        if ($view -and $view.ExecutionState -ne 'Succeeded') {
            Write-Host "`n  $($run.name) on $($run.vm): $($view.ExecutionState), exit code $($view.ExitCode)" -ForegroundColor Red
            Write-Host "$($view.Output)`n$($view.Error)"
        }
    }
    Write-Host "`n  Fix the cause and run this script again: it continues where it can and keeps finished data." -ForegroundColor Yellow
    Exit-Lab -FailureCount 1
}

$address = $deployment.Outputs['outServerAddress'].Value
Write-Host "`n[SUCCESS] The server runs. Check it from here: ./capstone/azerothcore/scripts/Test-Lab.ps1" -ForegroundColor Green
Write-Host "  Game client, file realmlist.wtf:  set realmlist $address"
Exit-Lab -FailureCount 0
