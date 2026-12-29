<#
.SYNOPSIS
    Deploys Lab 4.1 - Storage Accounts infrastructure using Bicep.

.DESCRIPTION
    Deploys storage accounts for SkyCraft environments with environment-specific
    redundancy (LRS/GRS). Supports single or all environment deployment.
    Auto-detects existing storage accounts so infrastructure encryption - a creation-only
    property - is never forced onto an account that already exists.

.PARAMETER Environment
    Target environment: dev, prod, or platform. Ignored if -All is specified.

.PARAMETER All
    Deploy to all environments (platform, dev, prod) simultaneously.

.PARAMETER Location
    Azure region for deployment. Default: the SKYCRAFT_LOCATION environment variable, else swedencentral.

.PARAMETER InfraEncryption
    Enable infrastructure (double) encryption. Only applies to new deployments.
    Cannot be changed after storage account creation.

.PARAMETER PlatformSaName
    Platform storage account name. Default: platformskycraftswcsa. Storage account names are
    unique across Azure, so override this on a collision, and pass the same name to Test-Lab.ps1,
    Remove-LabResource.ps1 and Labs 4.2-5.3.

.PARAMETER DevSaName
    Development storage account name. Default: devskycraftswcsa. See -PlatformSaName.

.PARAMETER ProdSaName
    Production storage account name. Default: prodskycraftswcsa. See -PlatformSaName.

.PARAMETER WhatIf
    Previews the deployment with the ARM what-if API and exits. Nothing is created or changed.

.EXAMPLE
    .\Deploy-Bicep.ps1 -Environment dev
    Deploys storage account to development environment.

.EXAMPLE
    .\Deploy-Bicep.ps1 -All -PlatformSaName platformskycraftswcsaab -DevSaName devskycraftswcsaab -ProdSaName prodskycraftswcsaab
    Deploys all three accounts under names of your own, when the defaults are taken.

.EXAMPLE
    .\Deploy-Bicep.ps1 -All
    Deploys storage accounts to all environments.

.EXAMPLE
    .\Deploy-Bicep.ps1 -Environment prod -WhatIf
    Previews the production deployment with an ARM diff, without making changes.

.EXAMPLE
    .\Deploy-Bicep.ps1 -Environment prod -InfraEncryption
    Creates new production storage with infrastructure (double) encryption.

.NOTES
    Project: SkyCraft
    Lab: 4.1 - Storage Accounts
    Version: 2.1.0
    Date: 2026-08-28
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts, Az.Resources, Az.Storage

[CmdletBinding()]
param(
    [Parameter(Mandatory = $false)]
    [ValidateSet('dev', 'prod', 'platform')]
    [string]$Environment = 'dev',

    [Parameter(Mandatory = $false)]
    [switch]$All,

    [Parameter(Mandatory = $false)]
    [ValidatePattern('^[a-z0-9]+$')]
    [string]$Location = ($env:SKYCRAFT_LOCATION ?? 'swedencentral'),

    [Parameter(Mandatory = $false)]
    [switch]$InfraEncryption,

    [Parameter(Mandatory = $false)]
    [ValidatePattern('^[a-z0-9]{3,24}$')]
    [string]$PlatformSaName = 'platformskycraftswcsa',

    [Parameter(Mandatory = $false)]
    [ValidatePattern('^[a-z0-9]{3,24}$')]
    [string]$DevSaName = 'devskycraftswcsa',

    [Parameter(Mandatory = $false)]
    [ValidatePattern('^[a-z0-9]{3,24}$')]
    [string]$ProdSaName = 'prodskycraftswcsa',

    [Parameter(Mandatory = $false)]
    [switch]$WhatIf
)

$ErrorActionPreference = 'Stop'
# Exit-Lab ends the script with exit code 0 or 1 and leaves an interactive session open (#257).
Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false

# A terminating error under Stop ends the script through Exit-Lab, so a re-run at the prompt sees exit 1 (#398).
trap { Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red; Exit-Lab -FailureCount 1 }

Write-Host "=== Lab 4.1: Deploy Storage Accounts ===" -ForegroundColor Cyan
Write-Host ""

# 1. Verify Azure Connection
Write-Host "--- Verifying Azure Connection ---" -ForegroundColor Yellow
$context = Get-AzContext
if (-not $context) {
    Write-Host "[ERROR] Not logged in to Azure. Please run Connect-AzAccount." -ForegroundColor Red
    Exit-Lab -FailureCount 1
}
Write-Host "  -> Connected as: $($context.Account.Id)" -ForegroundColor Green
Write-Host "  -> Subscription: $($context.Subscription.Name)" -ForegroundColor Green

# 2. Verify Resource Groups Exist
Write-Host ""
Write-Host "--- Verifying Resource Groups ---" -ForegroundColor Yellow

$requiredRGs = if ($All) {
    @('platform-skycraft-swc-rg', 'dev-skycraft-swc-rg', 'prod-skycraft-swc-rg')
}
else {
    @("$Environment-skycraft-swc-rg")
}

foreach ($rg in $requiredRGs) {
    $rgExists = Get-AzResourceGroup -Name $rg -ErrorAction SilentlyContinue
    if (-not $rgExists) {
        Write-Host "[ERROR] Resource group '$rg' does not exist." -ForegroundColor Red
        Write-Host "  Create it first or complete Module 1 prerequisites." -ForegroundColor Yellow
        Exit-Lab -FailureCount 1
    }
    Write-Host "  [OK] Resource group exists: $rg" -ForegroundColor Green
}

# 3. Auto-detect if storage accounts exist (to determine new vs update)
Write-Host ""
Write-Host "--- Checking Existing Resources ---" -ForegroundColor Yellow

$allAccounts = [ordered]@{
    platform = @{ Name = $PlatformSaName; Parameter = 'PlatformSaName'; RG = 'platform-skycraft-swc-rg' }
    dev      = @{ Name = $DevSaName; Parameter = 'DevSaName'; RG = 'dev-skycraft-swc-rg' }
    prod     = @{ Name = $ProdSaName; Parameter = 'ProdSaName'; RG = 'prod-skycraft-swc-rg' }
}
$storageAccounts = if ($All) { @($allAccounts.Values) } else { @($allAccounts[$Environment]) }

$existingAccounts = @()
$enableInfraEncryption = $InfraEncryption.IsPresent

foreach ($sa in $storageAccounts) {
    $existing = Get-AzStorageAccount -ResourceGroupName $sa.RG -Name $sa.Name -ErrorAction SilentlyContinue
    if ($existing) {
        $existingAccounts += $sa.Name
        Write-Host "  [EXISTS] $($sa.Name)" -ForegroundColor Gray
    }
    else {
        Write-Host "  [NEW] $($sa.Name) will be created" -ForegroundColor Yellow
    }
}

# A taken name otherwise fails the deployment with StorageAccountAlreadyTaken (#438).
$takenNames = 0
foreach ($sa in $storageAccounts) {
    if (-not (Test-LabGlobalName -Kind StorageAccount -Name $sa.Name -ParameterName $sa.Parameter -Owned ($sa.Name -in $existingAccounts))) { $takenNames++ }
}
if ($takenNames -gt 0) {
    Exit-Lab -FailureCount $takenNames
}

# Infrastructure encryption is a creation-only property; forcing it on an existing account fails the deployment.
if ($existingAccounts.Count -gt 0 -and $InfraEncryption.IsPresent) {
    Write-Host ""
    Write-Host "[WARNING] -InfraEncryption specified but accounts already exist. Ignoring it (creation-only property)." -ForegroundColor Yellow
    $enableInfraEncryption = $false
}

# Blob soft delete days: the one value the guard compares and the template receives (#364).
$blobSoftDeleteDays = 7
if (($All -or $Environment -eq 'prod') -and (Test-LabBlobRestoreConflict -ResourceGroupName 'prod-skycraft-swc-rg' -StorageAccountName $ProdSaName -SoftDeleteDays $blobSoftDeleteDays -AccountExists ($ProdSaName -in $existingAccounts) -WhatIfMode:$WhatIf)) {
    Exit-Lab -FailureCount 1
}

# 4. Set Deployment Parameters
Write-Host ""
Write-Host "--- Deployment Configuration ---" -ForegroundColor Yellow

$templateFile = Join-Path $PSScriptRoot "..\bicep\main.bicep"
$deploymentName = "lab41-storage-$(Get-Date -Format 'yyyyMMddHHmmss')"

$deploymentParams = @{
    parLocation                       = $Location
    parDeployAllEnvironments          = $All.IsPresent
    parEnvironment                    = $Environment
    parEnableBlobSoftDelete           = $true
    parBlobSoftDeleteDays             = $blobSoftDeleteDays
    parEnableContainerSoftDelete      = $true
    parEnableFileSoftDelete           = $true
    parEnableInfrastructureEncryption = $enableInfraEncryption
    parPlatformSaName                 = $PlatformSaName
    parDevSaName                      = $DevSaName
    parProdSaName                     = $ProdSaName
}

Write-Host "  Template: $templateFile"
Write-Host "  Location: $Location"
Write-Host "  Environment(s): $(if ($All) { 'ALL (platform, dev, prod)' } else { $Environment })"
Write-Host "  Infrastructure Encryption: $(if ($enableInfraEncryption) { 'Enabled' } else { 'Disabled' })"
Write-Host "  Soft Delete: Enabled ($blobSoftDeleteDays days)"

# 4. Deploy
Write-Host ""
Write-Host "--- Deploying Bicep Template ---" -ForegroundColor Yellow

$deployParams = @{
    Name                    = $deploymentName
    Location                = $Location
    TemplateFile            = $templateFile
    TemplateParameterObject = $deploymentParams
    ErrorAction             = 'Stop'
}

try {
    if ($WhatIf) {
        Write-Host "Running in what-if mode (dry run)..." -ForegroundColor Cyan
        Get-AzSubscriptionDeploymentWhatIfResult @deployParams | Write-LabWhatIfResult
        Write-Host ""
        Write-Host "What-if completed. Review the changes above - nothing was deployed." -ForegroundColor Cyan
        exit 0
    }

    $deployment = New-AzSubscriptionDeployment @deployParams

    if ($deployment.ProvisioningState -ne 'Succeeded') {
        Write-Host ""
        Write-Host "[FAILED] Deployment finished with state: $($deployment.ProvisioningState)" -ForegroundColor Red
        Exit-Lab -FailureCount 1
    }

    Write-Host ""
    Write-Host "=== Deployment Complete ===" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "--- Deployment Outputs ---" -ForegroundColor Yellow
    
    if ($deployment.Outputs.outDeployedEnvironments) {
        $envs = $deployment.Outputs.outDeployedEnvironments.Value
        Write-Host "  Deployed Environments: $($envs -join ', ')" -ForegroundColor Green
    }

    if ($All -or $Environment -eq 'platform') {
        if ($deployment.Outputs.outPlatformStorageAccountName.Value -ne 'not-deployed') {
            Write-Host "  Platform Storage: $($deployment.Outputs.outPlatformStorageAccountName.Value)" -ForegroundColor Green
        }
    }
    
    if ($All -or $Environment -eq 'dev') {
        if ($deployment.Outputs.outDevStorageAccountName.Value -ne 'not-deployed') {
            Write-Host "  Dev Storage: $($deployment.Outputs.outDevStorageAccountName.Value)" -ForegroundColor Green
        }
    }
    
    if ($All -or $Environment -eq 'prod') {
        if ($deployment.Outputs.outProdStorageAccountName.Value -ne 'not-deployed') {
            Write-Host "  Prod Storage: $($deployment.Outputs.outProdStorageAccountName.Value)" -ForegroundColor Green
        }
    }

    Write-Host ""
    Write-Host "Deployment Name: $deploymentName" -ForegroundColor Gray
    Write-Host "Provisioning State: $($deployment.ProvisioningState)" -ForegroundColor Green
}
catch {
    Write-Host ""
    Write-Host "[ERROR] Deployment failed!" -ForegroundColor Red
    Write-Host $_.Exception.Message -ForegroundColor Red
    
    # Show detailed error if available
    if ($_.Exception.InnerException) {
        Write-Host ""
        Write-Host "Details: $($_.Exception.InnerException.Message)" -ForegroundColor Red
    }
    
    Exit-Lab -FailureCount 1
}

Write-Host ""
Write-Host "=== Next Steps ===" -ForegroundColor Cyan
Write-Host "1. Run .\scripts\Test-Lab.ps1 to validate deployment" -ForegroundColor White
Write-Host "2. Proceed to Lab 4.2: Blob Storage" -ForegroundColor White

Exit-Lab -FailureCount 0
