<#
.SYNOPSIS
    Deploys Lab 2.1 networking resources using native PowerShell cmdlets.

.DESCRIPTION
    This script manually deploys and configures the SkyCraft Lab 2.1 networking resources without using Bicep.
    It serves as an alternative deployment method and demonstrates direct Azure interaction.
    
    Tasks performed:
    1. Create Hub Virtual Network (platform-skycraft-swc-vnet).
    2. Create Dev Virtual Network (dev-skycraft-swc-vnet).
    3. Create Prod Virtual Network (prod-skycraft-swc-vnet).
    4. Configure bi-directional VNet Peering (Hub-Dev, Hub-Prod).
    5. Create Public IP Addresses (Bastion, Dev LB, Prod LB).
    
    It enforces project tagging standards.

.PARAMETER Location
    The Azure region deployment target. Default: the SKYCRAFT_LOCATION environment variable, else swedencentral.

.PARAMETER ProdResourceGroup
    The production resource group name. Default: 'prod-skycraft-swc-rg'

.PARAMETER DevResourceGroup
    The development resource group name. Default: 'dev-skycraft-swc-rg'

.PARAMETER PlatformResourceGroup
    The platform resource group name. Default: 'platform-skycraft-swc-rg'

.PARAMETER Owner
    Value of the canonical Owner tag. Default: 'mbiszczanik'. Mirrors parOwner in the Bicep path.

.EXAMPLE
    .\Deploy-Networking.ps1
    Deploys all networking resources using default settings.

.NOTES
    Project: SkyCraft
    Lab: 2.1 - Virtual Networks
    Author: Marcin Biszczanik
    Date: 2026-01-04
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts, Az.Network

[CmdletBinding()]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSUseShouldProcessForStateChangingFunctions', '', Justification = 'Deploy script; idempotent guard (Get-before-New) and az --what-if provide the dry-run safety net.')]
param(
    [Parameter(Mandatory = $false)]
    [ValidateNotNullOrEmpty()]
    [string]$Owner = 'mbiszczanik',

    [Parameter(Mandatory = $false)]
    [ValidatePattern('^[a-z0-9]+$')]
    [string]$Location = ($env:SKYCRAFT_LOCATION ?? 'swedencentral'),

    [Parameter(Mandatory = $false)]
    [ValidateNotNullOrEmpty()]
    [string]$ProdResourceGroup = 'prod-skycraft-swc-rg',

    [Parameter(Mandatory = $false)]
    [ValidateNotNullOrEmpty()]
    [string]$DevResourceGroup = 'dev-skycraft-swc-rg',

    [Parameter(Mandatory = $false)]
    [ValidateNotNullOrEmpty()]
    [string]$PlatformResourceGroup = 'platform-skycraft-swc-rg'
)

$ErrorActionPreference = 'Stop'
# Exit-Lab ends the script with exit code 0 or 1 and leaves an interactive session open (#257).
Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false

# A terminating error under Stop ends the script through Exit-Lab, so a re-run at the prompt sees exit 1 (#398).
trap { Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red; Exit-Lab -FailureCount 1 }

Write-Host "=== Lab 2.1 - Deploy Networking Configuration (PowerShell) ===" -ForegroundColor Cyan -BackgroundColor Black

# Verify Azure Connection
$context = Get-AzContext
if (-not $context) {
    Write-Host "Not logged in. Please run Connect-AzAccount" -ForegroundColor Red
    Exit-Lab -FailureCount 1
}
Write-Host "Connected to: $($context.Subscription.Name)" -ForegroundColor Green

# Define Mandatory Tags
$TagsPlatform = @{ Project = 'SkyCraft'; Environment = 'Platform'; CostCenter = 'MSDN'; Owner = $Owner }
$TagsDev = @{ Project = 'SkyCraft'; Environment = 'Development'; CostCenter = 'MSDN'; Owner = $Owner }
$TagsProd = @{ Project = 'SkyCraft'; Environment = 'Production'; CostCenter = 'MSDN'; Owner = $Owner }

# AppServiceSubnet is delegated to App Service (Lab 3.4's VNet integration), as main.bicep and the
# guide's portal steps create it. The delegation is named after its service, as the AVM subnet
# module names it, so this path and the Bicep path describe the same subnet.
$appServiceDelegation = New-AzDelegation -Name 'Microsoft.Web/serverFarms' -ServiceName 'Microsoft.Web/serverFarms'

# Every subnet is private (-DefaultOutboundAccess $false), as the portal's Add a subnet pane and
# main.bicep create it: no default outbound access. The Module 3 VMs reach the internet through
# Lab 2.3's load balancer outbound rules.

# ===================================
# Task 2: Create Hub Virtual Network
# ===================================
Write-Host "`n=== Task 2: Creating Hub Virtual Network ===" -ForegroundColor Cyan
$hubVnetName = 'platform-skycraft-swc-vnet'
$hubSubnets = @(
    (New-AzVirtualNetworkSubnetConfig -Name 'AzureBastionSubnet' -AddressPrefix '10.0.0.0/26' -DefaultOutboundAccess $false),
    (New-AzVirtualNetworkSubnetConfig -Name 'GatewaySubnet' -AddressPrefix '10.0.1.0/27' -DefaultOutboundAccess $false)
)

Write-Host "Creating VNet: $hubVnetName..." -ForegroundColor Yellow
try {
    $hubVnet = Get-AzVirtualNetwork -ResourceGroupName $PlatformResourceGroup -Name $hubVnetName -ErrorAction SilentlyContinue
    if (-not $hubVnet) {
        $hubVnet = New-AzVirtualNetwork -ResourceGroupName $PlatformResourceGroup -Name $hubVnetName -Location $Location -AddressPrefix '10.0.0.0/16' -Subnet $hubSubnets -Tag $TagsPlatform -ErrorAction Stop
        Write-Host "  -> Created Hub VNet: $hubVnetName" -ForegroundColor Green
    } else { Write-Host "  -> exists" -ForegroundColor Gray }
} catch { Write-Host "  -> [ERROR] Failed to create Hub VNet: $_" -ForegroundColor Red; Exit-Lab -FailureCount 1 }

# ===================================
# Task 3: Create Dev Virtual Network
# ===================================
Write-Host "`n=== Task 3: Creating Dev Virtual Network ===" -ForegroundColor Cyan
$devVnetName = 'dev-skycraft-swc-vnet'
$devSubnets = @(
    (New-AzVirtualNetworkSubnetConfig -Name 'AuthSubnet' -AddressPrefix '10.1.1.0/24' -DefaultOutboundAccess $false),
    (New-AzVirtualNetworkSubnetConfig -Name 'WorldSubnet' -AddressPrefix '10.1.2.0/24' -DefaultOutboundAccess $false),
    (New-AzVirtualNetworkSubnetConfig -Name 'DatabaseSubnet' -AddressPrefix '10.1.3.0/24' -DefaultOutboundAccess $false),
    (New-AzVirtualNetworkSubnetConfig -Name 'AppServiceSubnet' -AddressPrefix '10.1.4.0/24' -Delegation $appServiceDelegation -DefaultOutboundAccess $false)
)

Write-Host "Creating VNet: $devVnetName..." -ForegroundColor Yellow
try {
    $devVnet = Get-AzVirtualNetwork -ResourceGroupName $DevResourceGroup -Name $devVnetName -ErrorAction SilentlyContinue
    if (-not $devVnet) {
        $devVnet = New-AzVirtualNetwork -ResourceGroupName $DevResourceGroup -Name $devVnetName -Location $Location -AddressPrefix '10.1.0.0/16' -Subnet $devSubnets -Tag $TagsDev -ErrorAction Stop
        Write-Host "  -> Created Dev VNet: $devVnetName" -ForegroundColor Green
    } else { Write-Host "  -> exists" -ForegroundColor Gray }
} catch { Write-Host "  -> [ERROR] Failed to create Dev VNet: $_" -ForegroundColor Red; Exit-Lab -FailureCount 1 }

# ===================================
# Task 4: Create Prod Virtual Network
# ===================================
Write-Host "`n=== Task 4: Creating Prod Virtual Network ===" -ForegroundColor Cyan
$prodVnetName = 'prod-skycraft-swc-vnet'
$prodSubnets = @(
    (New-AzVirtualNetworkSubnetConfig -Name 'AuthSubnet' -AddressPrefix '10.2.1.0/24' -DefaultOutboundAccess $false),
    (New-AzVirtualNetworkSubnetConfig -Name 'WorldSubnet' -AddressPrefix '10.2.2.0/24' -DefaultOutboundAccess $false),
    (New-AzVirtualNetworkSubnetConfig -Name 'DatabaseSubnet' -AddressPrefix '10.2.3.0/24' -DefaultOutboundAccess $false),
    (New-AzVirtualNetworkSubnetConfig -Name 'AppServiceSubnet' -AddressPrefix '10.2.4.0/24' -Delegation $appServiceDelegation -DefaultOutboundAccess $false)
)

Write-Host "Creating VNet: $prodVnetName..." -ForegroundColor Yellow
try {
    $prodVnet = Get-AzVirtualNetwork -ResourceGroupName $ProdResourceGroup -Name $prodVnetName -ErrorAction SilentlyContinue
    if (-not $prodVnet) {
        $prodVnet = New-AzVirtualNetwork -ResourceGroupName $ProdResourceGroup -Name $prodVnetName -Location $Location -AddressPrefix '10.2.0.0/16' -Subnet $prodSubnets -Tag $TagsProd -ErrorAction Stop
        Write-Host "  -> Created Prod VNet: $prodVnetName" -ForegroundColor Green
    } else { Write-Host "  -> exists" -ForegroundColor Gray }
} catch { Write-Host "  -> [ERROR] Failed to create Prod VNet: $_" -ForegroundColor Red; Exit-Lab -FailureCount 1 }

# ===================================
# Task 5: Configure VNet Peering
# ===================================
Write-Host "`n=== Task 5: Configuring VNet Peering ===" -ForegroundColor Cyan

# Counts every failed create so the script ends with exit 1 instead of 0 (#340).
$script:deployFailures = 0

function New-SkyCraftPeering {
    [Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSUseShouldProcessForStateChangingFunctions', '', Justification = 'Internal helper; parent script guards idempotency via Get-before-New.')]
    param($Name, $SrcVnet, $DstVnetId, $RgName)
    Write-Host "Creating Peering: $Name..." -ForegroundColor Yellow
    try {
        $peer = Get-AzVirtualNetworkPeering -VirtualNetworkName $SrcVnet.Name -ResourceGroupName $RgName -Name $Name -ErrorAction SilentlyContinue
        if (-not $peer) {
            Add-AzVirtualNetworkPeering -Name $Name -VirtualNetwork $SrcVnet -RemoteVirtualNetworkId $DstVnetId -AllowForwardedTraffic -ErrorAction Stop | Out-Null
            Write-Host "  -> Created $Name" -ForegroundColor Green
        } else { Write-Host "  -> exists" -ForegroundColor Gray }
    } catch { Write-Host "  -> [ERROR] Failed to create $Name : $_" -ForegroundColor Red; $script:deployFailures++ }
}

# Hub <-> Dev
New-SkyCraftPeering -Name "hub-to-dev" -SrcVnet $hubVnet -DstVnetId $devVnet.Id -RgName $PlatformResourceGroup
New-SkyCraftPeering -Name "dev-to-hub" -SrcVnet $devVnet -DstVnetId $hubVnet.Id -RgName $DevResourceGroup

# Hub <-> Prod
New-SkyCraftPeering -Name "hub-to-prod" -SrcVnet $hubVnet -DstVnetId $prodVnet.Id -RgName $PlatformResourceGroup
New-SkyCraftPeering -Name "prod-to-hub" -SrcVnet $prodVnet -DstVnetId $hubVnet.Id -RgName $ProdResourceGroup

# ===================================
# Task 6: Create Public IP Addresses
# ===================================
Write-Host "`n=== Task 6: Creating Public IP Addresses ===" -ForegroundColor Cyan

function New-SkyCraftPip {
    [Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSUseShouldProcessForStateChangingFunctions', '', Justification = 'Internal helper; parent script guards idempotency via Get-before-New.')]
    param($Name, $RgName, $Tags)
    Write-Host "Creating PIP: $Name..." -ForegroundColor Yellow
    try {
        $pip = Get-AzPublicIpAddress -Name $Name -ResourceGroupName $RgName -ErrorAction SilentlyContinue
        if (-not $pip) {
            # Student profile: no zones (#387).
            $zone = ($env:SKYCRAFT_PROFILE -eq 'Student') ? @{} : @{ Zone = 1, 2, 3 }
            New-AzPublicIpAddress -Name $Name -ResourceGroupName $RgName -Location $Location -Sku Standard -AllocationMethod Static @zone -Tag $Tags -ErrorAction Stop | Out-Null
            Write-Host "  -> Created PIP: $Name" -ForegroundColor Green
        } else { Write-Host "  -> exists" -ForegroundColor Gray }
    } catch { Write-Host "  -> [ERROR] Failed to create PIP $Name : $_" -ForegroundColor Red; $script:deployFailures++ }
}

New-SkyCraftPip -Name 'dev-skycraft-swc-lb-pip' -RgName $DevResourceGroup -Tags $TagsDev
New-SkyCraftPip -Name 'prod-skycraft-swc-lb-pip' -RgName $ProdResourceGroup -Tags $TagsProd

if ($script:deployFailures -gt 0) {
    Write-Host "`n=== Deployment finished with $($script:deployFailures) failure(s) ===" -ForegroundColor Red -BackgroundColor Black
    Exit-Lab -FailureCount $script:deployFailures
}

Write-Host "`n=== Deployment Complete ===" -ForegroundColor Cyan -BackgroundColor Black
Write-Host "Run Test-Lab.ps1 to verify the networking configuration" -ForegroundColor Green
Exit-Lab -FailureCount 0
