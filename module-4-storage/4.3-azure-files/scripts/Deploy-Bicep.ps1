<#
.SYNOPSIS
    Deploys Lab 4.3 Environment
.DESCRIPTION
    Deploys the Storage Account and File Services required for Azure Files lab.
    Targets the Production environment by default to demonstrate GRS and protection features.
.PARAMETER Location
    Azure region for deployment. Default: the SKYCRAFT_LOCATION environment variable, else swedencentral.
.PARAMETER Environment
    Target environment (prod, dev, platform). Default: prod.
.PARAMETER StorageAccountName
    The storage account. Default: '<Environment>skycraftswcsa'. Storage account names are unique
    across Azure, so use the name Lab 4.1 deployed, and pass it to Test-Lab.ps1 and
    Remove-LabResource.ps1.
.PARAMETER WhatIf
    Previews the deployment with the ARM what-if API and exits. Nothing is created or changed.
.EXAMPLE
    .\Deploy-Bicep.ps1 -Environment prod
.EXAMPLE
    .\Deploy-Bicep.ps1 -Environment prod -WhatIf
    Previews the Azure Files deployment without changing anything.
.NOTES
    Project: SkyCraft
    Author: SkyCraft
    Date: 2026-02-07
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts, Az.Resources

[CmdletBinding()]
param(
    [Parameter(Mandatory = $false)]
    [ValidatePattern('^[a-z0-9]+$')]
    [string]$Location = ($env:SKYCRAFT_LOCATION ?? 'swedencentral'),

    [Parameter(Mandatory = $false)]
    [ValidateSet('prod', 'dev', 'platform')]
    [string]$Environment = 'prod',

    # The default reads $Environment, so it must be declared first.
    [Parameter(Mandatory = $false)]
    [ValidatePattern('^[a-z0-9]{3,24}$')]
    [string]$StorageAccountName = "${Environment}skycraftswcsa",

    [Parameter(Mandatory = $false)]
    [switch]$WhatIf
)

$ErrorActionPreference = 'Stop'
# Exit-Lab ends the script with exit code 0 or 1 and leaves an interactive session open (#257).
Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false

# A terminating error under Stop ends the script through Exit-Lab, so a re-run at the prompt sees exit 1 (#398).
trap { Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red; Exit-Lab -FailureCount 1 }

Write-Host "=== Lab 4.3: Deploying Azure Files Infrastructure ===" -ForegroundColor Cyan

# 1. Verify Connection
$context = Get-AzContext
if (-not $context) {
    Write-Host " [ERROR] Not logged in. Please run Connect-AzAccount." -ForegroundColor Red; Exit-Lab -FailureCount 1
}

# 2. A taken name otherwise fails the deployment with StorageAccountAlreadyTaken (#438).
$accountOwned = [bool](Get-AzResource -ResourceGroupName "$Environment-skycraft-swc-rg" -ResourceType 'Microsoft.Storage/storageAccounts' -Name $StorageAccountName -ApiVersion '2023-05-01' -ErrorAction SilentlyContinue)
if (-not (Test-LabGlobalName -Kind StorageAccount -Name $StorageAccountName -ParameterName 'StorageAccountName' -Owned $accountOwned)) {
    Exit-Lab -FailureCount 1
}

# 3. Deploy Bicep
try {
    Write-Host "Deploying main.bicep to subscription level..." -ForegroundColor Yellow
    
    $deployParams = @{
        Name           = "lab-4.3-deploy-$(Get-Date -Format 'yyyyMMdd-HHmm')"
        Location       = $Location
        TemplateFile   = (Join-Path $PSScriptRoot "..\bicep\main.bicep")
        parLocation    = $Location
        parEnvironment = $Environment
        parStorageAccountName = $StorageAccountName
        ErrorAction    = 'Stop'
    }

    if ($WhatIf) {
        Write-Host "  Running in what-if mode (dry run)..." -ForegroundColor Cyan
        Get-AzSubscriptionDeploymentWhatIfResult @deployParams | Write-LabWhatIfResult
        Write-Host "`n  What-if completed. Review the changes above - nothing was deployed." -ForegroundColor Cyan
        exit 0
    }

    $deployment = New-AzSubscriptionDeployment @deployParams

    if ($deployment.ProvisioningState -ne 'Succeeded') {
        Write-Host "`n [FAILED] Deployment failed with state: $($deployment.ProvisioningState)" -ForegroundColor Red
        Exit-Lab -FailureCount 1
    }

    Write-Host "`nSuccessfully deployed Lab 4.3 resources!" -ForegroundColor Green
    if ($deployment.Outputs) {
        Write-Host "  -> Storage Account: $($deployment.Outputs.outStorageAccountName.Value)" -ForegroundColor Green
        Write-Host "  -> Resource ID:     $($deployment.Outputs.outStorageAccountId.Value)" -ForegroundColor Green
    }
}
catch {
    Write-Host "`n [ERROR] Deployment failed!" -ForegroundColor Red
    Write-Host "  -> Cause: $($_.Exception.Message)" -ForegroundColor Red
    Exit-Lab -FailureCount 1
}

Exit-Lab -FailureCount 0
