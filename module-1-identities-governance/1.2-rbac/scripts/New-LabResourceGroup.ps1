<#
.SYNOPSIS
    Creates the three SkyCraft resource groups (dev / prod / platform) in Sweden Central.

.DESCRIPTION
    Idempotently creates the resource groups required by Lab 1.2 and stamps each one
    with the four governance tags resource-groups.bicep sets (Project, Environment,
    CostCenter, Owner). Skips
    groups that already exist. Use -WhatIf to print planned actions without making changes.

.PARAMETER SubscriptionId
    The target Azure Subscription ID. Mandatory — the script switches context to it before
    creating any resource groups.

.PARAMETER Location
    Azure region for all three resource groups. Default: the SKYCRAFT_LOCATION environment variable, else swedencentral.

.PARAMETER Owner
    Value of the Owner tag. Defaults to the same value as resource-groups.bicep's parOwner.

.PARAMETER WhatIf
    If specified, prints the resource groups that would be created without actually creating them.

.EXAMPLE
    .\New-LabResourceGroup.ps1 -SubscriptionId '00000000-0000-0000-0000-000000000000'
    Creates dev/prod/platform resource groups in Sweden Central.

.EXAMPLE
    .\New-LabResourceGroup.ps1 -SubscriptionId $subId -WhatIf
    Prints the planned resource groups without creating anything.

.NOTES
    Project: SkyCraft
    Lab: 1.2 - RBAC
    Author: Marcin Biszczanik
    Date: 2026-01-11
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts, Az.Resources

[CmdletBinding(SupportsShouldProcess = $false)]
param(
    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$SubscriptionId,

    [Parameter(Mandatory = $false)]
    [ValidateNotNullOrEmpty()]
    [string]$Location = ($env:SKYCRAFT_LOCATION ?? 'swedencentral'),

    [Parameter(Mandatory = $false)]
    [ValidateNotNullOrEmpty()]
    [string]$Owner = "mbiszczanik",

    [Parameter(Mandatory = $false)]
    [switch]$WhatIf
)

$ErrorActionPreference = "Stop"
# Exit-Lab ends the script with exit code 0 or 1 and leaves an interactive session open (#257).
Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false

# A terminating error under Stop ends the script through Exit-Lab, so a re-run at the prompt sees exit 1 (#398).
trap { Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red; Exit-Lab -FailureCount 1 }
$ProgressPreference = 'SilentlyContinue'

# Color functions
function Write-Success {
    param([string]$Message)
    Write-Host "$Message" -ForegroundColor Green
}

function Write-Info {
    param([string]$Message)
    Write-Host "$Message" -ForegroundColor Cyan
}

function Write-Error-Custom {
    param([string]$Message)
    Write-Host "$Message" -ForegroundColor Red
}

# Check if logged in to Azure
Write-Info "Checking Azure connection..."

try {
    $context = Get-AzContext
    if (-not $context) {
        Write-Info "Not logged in. Please log in to Azure."
        $context = Connect-AzAccount
    }

    Write-Success "Connected to Azure - Tenant: $($context.Tenant.Id)"
}
catch {
    Write-Error-Custom "Error: $($_.Exception.Message)"
    Exit-Lab -FailureCount 1
}

Write-Info "Setting subscription context..."
Set-AzContext -SubscriptionId $SubscriptionId | Out-Null
Write-Success "Using subscription: $SubscriptionId"

# Define resource groups
$resourceGroups = @(
    @{
        Name     = "dev-skycraft-swc-rg"
        Location = $Location
        Tags     = @{
            Environment = "Development"
            Project     = "SkyCraft"
            CostCenter  = "MSDN"
            Owner       = $Owner
        }
    }
    @{
        Name     = "prod-skycraft-swc-rg"
        Location = $Location
        Tags     = @{
            Environment = "Production"
            Project     = "SkyCraft"
            CostCenter  = "MSDN"
            Owner       = $Owner
        }
    }
    @{
        Name     = "platform-skycraft-swc-rg"
        Location = $Location
        Tags     = @{
            Environment = "Platform"
            Project     = "SkyCraft"
            CostCenter  = "MSDN"
            Owner       = $Owner
        }
    }
)

# Create Resource Groups
Write-Info "Creating resource groups..."
foreach ($rg in $resourceGroups) {
    if ($WhatIf) {
        Write-Host "WhatIf: Would create resource group: $($rg.Name)" -ForegroundColor Yellow
    }
    else {
        $exisitingRg = Get-AzResourceGroup -Name $rg.Name -ErrorAction SilentlyContinue
        if (-not $exisitingRg) {
            New-AzResourceGroup -Name $rg.Name -Location $rg.Location -Tag $rg.Tags | Out-Null
            Write-Success "Created resource group: $($rg.Name)"
        }
        else {
            Write-Info "Resource group $($rg.Name) already exists. Skipping creation."
        }
    }
}

Write-Success "Resource Group creation script complete!"
Exit-Lab -FailureCount 0
