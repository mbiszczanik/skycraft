<#
.SYNOPSIS
    Deploys Lab 2.2 security resources using Bicep templates.

.DESCRIPTION
    This script acts as the orchestrator for deploying the SkyCraft Lab 2.2 security resources.
    It calls the `main.bicep` template to deploy:
    - Application Security Groups (ASGs)
    - Network Security Groups (NSGs) with secure rules
    - Azure Bastion (Optional, with interactive prompt)
    
    It enforces project standards including proper tagging.

    While $env:SKYCRAFT_PROFILE is 'Student' (#387), it does not ask about Bastion and leaves it out.

.PARAMETER Location
    The Azure region deployment target. Default: the SKYCRAFT_LOCATION environment variable, else swedencentral.

.PARAMETER DevResourceGroup
    The development resource group name. Default: 'dev-skycraft-swc-rg'

.PARAMETER ProdResourceGroup
    The production resource group name. Default: 'prod-skycraft-swc-rg'

.PARAMETER PlatformResourceGroup
    The platform resource group name. Default: 'platform-skycraft-swc-rg'

.PARAMETER WhatIf
    Previews the deployment with the ARM what-if API and exits. Nothing is created or changed.
    The Bastion prompt is skipped in this mode and the preview is built with Bastion off -
    the same answer an unattended cycle gives, and the one that costs nothing.

.EXAMPLE
    .\Deploy-Bicep.ps1
    Deploys to default resource groups in Sweden Central.

.EXAMPLE
    .\Deploy-Bicep.ps1 -WhatIf
    Previews the ASG/NSG deployment (Bastion off) without changing anything.

.NOTES
    Project: SkyCraft
    Lab: 2.2 - Secure Access
    Author: Ops Team
    Date: 2026-01-03
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts, Az.Resources

[CmdletBinding()]
param(
    [Parameter(Mandatory = $false)]
    [ValidatePattern('^[a-z0-9]+$')]
    [string]$Location = ($env:SKYCRAFT_LOCATION ?? 'swedencentral'),

    [Parameter(Mandatory = $false)]
    [ValidateNotNullOrEmpty()]
    [string]$DevResourceGroup = 'dev-skycraft-swc-rg',

    [Parameter(Mandatory = $false)]
    [ValidateNotNullOrEmpty()]
    [string]$ProdResourceGroup = 'prod-skycraft-swc-rg',

    [Parameter(Mandatory = $false)]
    [ValidateNotNullOrEmpty()]
    [string]$PlatformResourceGroup = 'platform-skycraft-swc-rg',

    [Parameter(Mandatory = $false)]
    [switch]$WhatIf
)

$ErrorActionPreference = 'Stop'
# Exit-Lab ends the script with exit code 0 or 1 and leaves an interactive session open (#257).
Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false

# A terminating error under Stop ends the script through Exit-Lab, so a re-run at the prompt sees exit 1 (#398).
trap { Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red; Exit-Lab -FailureCount 1 }

Write-Host "=== Lab 2.2 - Deploy Security Configuration ===" -ForegroundColor Cyan -BackgroundColor Black

# Verify Azure Connection
$context = Get-AzContext
if (-not $context) {
    Write-Host "Not logged in. Please run Connect-AzAccount" -ForegroundColor Red
    Exit-Lab -FailureCount 1
}
Write-Host "Connected to: $($context.Subscription.Name)" -ForegroundColor Green

# Define paths
$bicepPath = Join-Path $PSScriptRoot "..\bicep"
$mainBicep = Join-Path $bicepPath "main.bicep"

# Verify Bicep file exists
if (-not (Test-Path $mainBicep)) {
    Write-Host "[ERROR] Bicep file not found: $mainBicep" -ForegroundColor Red
    Exit-Lab -FailureCount 1
}

# Runs an Az lookup and returns its result, or $null when the resource (or its resource group)
# does not exist. Any other failure is rethrown: "could not read it" must not read as "absent".
function Find-ExistingResource {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)]
        [scriptblock]$Lookup
    )

    try {
        & $Lookup
    }
    catch {
        $text = "$($_.Exception.Message) $($_.FullyQualifiedErrorId)"
        if ($text -match '\bResourceNotFound\b|\bResourceGroupNotFound\b|StatusCode:\s*404|was not found|could not be found') { return $null }
        throw
    }
}

# Which spokes Lab 2.1 deployed. The template declares subnets under each spoke's existing VNet,
# so a missing spoke is skipped (and named) instead of failing its subnet PUTs (#275).
Write-Host "`nLooking up the spoke networks from Lab 2.1..." -ForegroundColor Cyan
$spokeTargets = [ordered]@{
    dev  = @{ ResourceGroup = $DevResourceGroup; Name = 'dev-skycraft-swc-vnet' }
    prod = @{ ResourceGroup = $ProdResourceGroup; Name = 'prod-skycraft-swc-vnet' }
}
$spokeExists = @{}
foreach ($target in $spokeTargets.GetEnumerator()) {
    $vnet = Find-ExistingResource -Lookup {
        Get-AzVirtualNetwork -ResourceGroupName $target.Value.ResourceGroup -Name $target.Value.Name -ErrorAction Stop
    }
    $spokeExists[$target.Key] = $null -ne $vnet
    if ($spokeExists[$target.Key]) {
        Write-Host "  - $($target.Value.Name) found." -ForegroundColor Gray
    }
    else {
        Write-Host "  - $($target.Value.Name) not found: this spoke is skipped. Run Lab 2.1 (Deploy-Bicep.ps1) first to add it, then run this script again." -ForegroundColor Yellow
    }
}
if (-not $spokeExists['dev'] -and -not $spokeExists['prod']) {
    Write-Host "[ERROR] Neither spoke network exists. Run Lab 2.1 first." -ForegroundColor Red
    Exit-Lab -FailureCount 1
}

Write-Host "`nDeploying Lab 2.2 resources..." -ForegroundColor Cyan

# Ask user about Bastion deployment. A what-if run answers the prompt for the caller:
# it changes nothing, so blocking a preview on stdin would only break non-interactive
# callers, and 'no' is the answer that keeps the ~EUR 125/month meter off.
if ($WhatIf) {
    Write-Host "`n[OPTIONAL] Azure Bastion prompt skipped in what-if mode - previewing with Bastion off." -ForegroundColor Gray
    $shouldDeployBastion = $false
}
elseif ($env:SKYCRAFT_PROFILE -eq 'Student') {
    Write-Host "`n[OPTIONAL] The student profile leaves out Azure Bastion Basic (about 122 EUR per month). Lab 3.2's guide shows the free Developer tier. To deploy Basic anyway, clear `$env:SKYCRAFT_PROFILE for this run or use Deploy-Security.ps1 -DeployBastion." -ForegroundColor Yellow
    $shouldDeployBastion = $false
}
else {
    Write-Host "`n[OPTIONAL] Azure Bastion provides secure RDP/SSH access without public IPs." -ForegroundColor Yellow
    Write-Host "Cost: ~EUR 125/month | Deployment time: ~15 minutes" -ForegroundColor Gray
    $deployBastion = Read-Host "Do you want to deploy Azure Bastion? (y/N)"

    $shouldDeployBastion = ($deployBastion -eq 'y' -or $deployBastion -eq 'Y')
}

if ($shouldDeployBastion) {
    Write-Host "  -> Bastion will be deployed" -ForegroundColor Green
}
else {
    Write-Host "  -> Bastion deployment skipped" -ForegroundColor Gray
}

try {
    $deploymentName = "Lab-2.2-Secure-access"
    
    $params = @{
        parLocation                  = $Location
        parResourceGroupNameDev      = $DevResourceGroup
        parResourceGroupNameProd     = $ProdResourceGroup
        parResourceGroupNamePlatform = $PlatformResourceGroup
        parDevSpokeExists            = $spokeExists['dev']
        parProdSpokeExists           = $spokeExists['prod']
        parDeployBastion             = $shouldDeployBastion
    }

    $deployParams = @{
        Name                    = $deploymentName
        Location                = $Location
        TemplateFile            = $mainBicep
        TemplateParameterObject = $params
        ErrorAction             = 'Stop'
    }

    if ($WhatIf) {
        Write-Host "  Running in what-if mode (dry run)..." -ForegroundColor Cyan
        Get-AzSubscriptionDeploymentWhatIfResult @deployParams | Write-LabWhatIfResult
        Write-Host "`n  What-if completed. Review the changes above - nothing was deployed." -ForegroundColor Cyan
        exit 0
    }

    $deployment = New-AzSubscriptionDeployment @deployParams -Verbose

    if ($deployment.ProvisioningState -eq 'Succeeded') {
        Write-Host "`n[SUCCESS] Deployment completed successfully!" -ForegroundColor Green
        Write-Host "`nDeployment Outputs:" -ForegroundColor Cyan
        Write-LabDeploymentOutput -Outputs $deployment.Outputs
    }
    else {
        Write-Host "`n[FAILED] Deployment failed with state: $($deployment.ProvisioningState)" -ForegroundColor Red
        Exit-Lab -FailureCount 1
    }
}
catch {
    Write-Host "`n[ERROR] Deployment failed with exception:" -ForegroundColor Red
    Write-Host $_.Exception.Message -ForegroundColor Red
    Exit-Lab -FailureCount 1
}

Exit-Lab -FailureCount 0
