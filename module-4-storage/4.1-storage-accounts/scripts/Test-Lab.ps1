<#
.SYNOPSIS
    Validates Lab 4.1 - Storage Accounts deployment.

.DESCRIPTION
    Verifies storage accounts exist with correct configuration:
    - Naming conventions, and a provisioning state of Succeeded (a Failed account fails, #371)
    - Redundancy settings (LRS for dev, GRS for platform and prod; RA-GRS fails with a hint)
    - Security settings (TLS 1.2, HTTPS only, no public access)
    - Required tags (Project, Environment, CostCenter)
    - Encryption settings
    - Soft delete for blobs, containers and file shares

    Every path in the guide (Portal, Az PowerShell, Azure CLI, Bicep) sets all of these. A lookup
    of the blob or file service properties that fails is a counted [FAIL] with its error.

.PARAMETER Environment
    Validate specific environment only. If not specified, validates all.

.PARAMETER PlatformSaName
    Platform storage account name. Default: platformskycraftswcsa. Pass the name given to
    Deploy-Bicep.ps1.

.PARAMETER DevSaName
    Development storage account name. Default: devskycraftswcsa.

.PARAMETER ProdSaName
    Production storage account name. Default: prodskycraftswcsa.

.EXAMPLE
    .\Test-Lab.ps1
    Validates all SkyCraft storage accounts.

.EXAMPLE
    .\Test-Lab.ps1 -Environment prod
    Validates only production storage account.

.NOTES
    Project: SkyCraft
    Lab: 4.1 - Storage Accounts
    Version: 1.1.0
    Date: 2026-10-18
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts, Az.Storage

[CmdletBinding()]
param(
    [Parameter(Mandatory = $false)]
    [ValidateSet('dev', 'prod', 'platform', 'all')]
    [string]$Environment = 'all',

    [Parameter(Mandatory = $false)]
    [ValidatePattern('^[a-z0-9]{3,24}$')]
    [string]$PlatformSaName = 'platformskycraftswcsa',

    [Parameter(Mandatory = $false)]
    [ValidatePattern('^[a-z0-9]{3,24}$')]
    [string]$DevSaName = 'devskycraftswcsa',

    [Parameter(Mandatory = $false)]
    [ValidatePattern('^[a-z0-9]{3,24}$')]
    [string]$ProdSaName = 'prodskycraftswcsa'
)

$ErrorActionPreference = 'Stop'
# Exit-Lab ends the script with exit code 0 or 1 and leaves an interactive session open (#257).
Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false

# A terminating error under Stop ends the script through Exit-Lab, so a re-run at the prompt sees exit 1 (#398).
trap { Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red; Exit-Lab -FailureCount 1 }

$location = ($env:SKYCRAFT_LOCATION ?? 'swedencentral')

Write-Host "=== Lab 4.1: Validate Storage Accounts ===" -ForegroundColor Cyan
Write-Host ""

# Test counters
$script:testsPassed = 0
$script:testsFailed = 0
$script:testsWarning = 0

function Test-Condition {
    param(
        [string]$Description,
        [bool]$Condition,
        [string]$FailMessage = ""
    )
    
    if ($Condition) {
        Write-Host "  [PASS] $Description" -ForegroundColor Green
        $script:testsPassed++
        return $true
    }
    else {
        Write-Host "  [FAIL] $Description" -ForegroundColor Red
        if ($FailMessage) {
            Write-Host "         $FailMessage" -ForegroundColor Red
        }
        $script:testsFailed++
        return $false
    }
}

function Test-Warning {
    param(
        [string]$Description,
        [string]$Message
    )
    Write-Host "  [WARN] $Description" -ForegroundColor Yellow
    Write-Host "         $Message" -ForegroundColor Yellow
    $script:testsWarning++
}

# Storage account configurations to validate
$storageConfigs = @{
    platform = @{
        Name                   = $PlatformSaName
        ResourceGroup          = 'platform-skycraft-swc-rg'
        ExpectedSku            = 'Standard_GRS'
        ExpectedEnvironmentTag = 'Platform'
    }
    dev      = @{
        Name                   = $DevSaName
        ResourceGroup          = 'dev-skycraft-swc-rg'
        ExpectedSku            = 'Standard_LRS'
        ExpectedEnvironmentTag = 'Development'
    }
    prod     = @{
        Name                   = $ProdSaName
        ResourceGroup          = 'prod-skycraft-swc-rg'
        ExpectedSku            = 'Standard_GRS'
        ExpectedEnvironmentTag = 'Production'
    }
}

# Filter environments to test
$envsToTest = if ($Environment -eq 'all') {
    @('platform', 'dev', 'prod')
}
else {
    @($Environment)
}

foreach ($env in $envsToTest) {
    $config = $storageConfigs[$env]
    
    Write-Host ""
    Write-Host "--- Testing $($config.ExpectedEnvironmentTag) Storage Account ---" -ForegroundColor Yellow
    Write-Host "    Name: $($config.Name)"
    Write-Host "    Resource Group: $($config.ResourceGroup)"
    Write-Host ""
    
    # Check if storage account exists
    try {
        $sa = Get-AzStorageAccount -ResourceGroupName $config.ResourceGroup -Name $config.Name -ErrorAction Stop
        Test-Condition -Description "Storage account exists" -Condition $true | Out-Null
    }
    catch {
        Test-Condition -Description "Storage account exists" -Condition $false -FailMessage "Not found: $($config.Name)" | Out-Null
        continue
    }

    # An account that Azure left in a Failed state exists but does not work (#371, #329).
    Test-Condition `
        -Description "Provisioning state is Succeeded" `
        -Condition ("$($sa.ProvisioningState)" -eq 'Succeeded') `
        -FailMessage "Actual: $($sa.ProvisioningState)" | Out-Null

    # Test redundancy/SKU. RA-GRS is what the Portal's Basics tab makes of GRS when "Make read access
    # to data available in the event of regional unavailability" is left checked (#358).
    $skuHint = if ($sa.Sku.Name -like '*RAGRS') {
        " - 'Make read access to data available in the event of regional unavailability' was checked on the Basics tab (guide, Troubleshooting Issue 8)"
    }
    else { '' }
    Test-Condition `
        -Description "Redundancy is $($config.ExpectedSku)" `
        -Condition ($sa.Sku.Name -eq $config.ExpectedSku) `
        -FailMessage "Actual: $($sa.Sku.Name)$skuHint" | Out-Null
    
    # Test location
    Test-Condition `
        -Description "Location is $location" `
        -Condition ($sa.PrimaryLocation -eq $location) `
        -FailMessage "Actual: $($sa.PrimaryLocation)" | Out-Null
    
    # Test security settings
    Test-Condition `
        -Description "TLS version is TLS1_2" `
        -Condition ($sa.MinimumTlsVersion -eq 'TLS1_2') `
        -FailMessage "Actual: $($sa.MinimumTlsVersion)" | Out-Null
    
    Test-Condition `
        -Description "HTTPS only enabled" `
        -Condition ($sa.EnableHttpsTrafficOnly -eq $true) `
        -FailMessage "HTTPS only is disabled" | Out-Null
    
    Test-Condition `
        -Description "Public blob access disabled" `
        -Condition ($sa.AllowBlobPublicAccess -eq $false) `
        -FailMessage "Public access is enabled" | Out-Null
    
    # Test encryption
    Test-Condition `
        -Description "Blob encryption enabled" `
        -Condition ($sa.Encryption.Services.Blob.Enabled -eq $true) | Out-Null
    
    Test-Condition `
        -Description "File encryption enabled" `
        -Condition ($sa.Encryption.Services.File.Enabled -eq $true) | Out-Null
    
    # Test tags. An account without tags returns $null, and indexing $null throws "Cannot index
    # into a null array", which would end the script without a summary (#355): read it as empty.
    $tags = if ($sa.Tags) { $sa.Tags } else { @{} }
    
    Test-Condition `
        -Description "Tag 'Project' = 'SkyCraft'" `
        -Condition ($tags['Project'] -eq 'SkyCraft') `
        -FailMessage "Actual: $($tags['Project'])" | Out-Null
    
    Test-Condition `
        -Description "Tag 'Environment' = '$($config.ExpectedEnvironmentTag)'" `
        -Condition ($tags['Environment'] -eq $config.ExpectedEnvironmentTag) `
        -FailMessage "Actual: $($tags['Environment'])" | Out-Null
    
    Test-Condition `
        -Description "Tag 'CostCenter' = 'MSDN'" `
        -Condition ($tags['CostCenter'] -eq 'MSDN') `
        -FailMessage "Actual: $($tags['CostCenter'])" | Out-Null
    
    # Test blob service properties (soft delete). A lookup that fails is a counted [FAIL] with its
    # error, not a warning: it cannot tell whether soft delete is on (docs/powershell-standards.md
    # section 4, rule 7).
    try {
        $blobProps = Get-AzStorageBlobServiceProperty -StorageAccountName $config.Name -ResourceGroupName $config.ResourceGroup -ErrorAction Stop

        Test-Condition `
            -Description "Blob soft delete enabled" `
            -Condition ($blobProps.DeleteRetentionPolicy.Enabled -eq $true) | Out-Null

        if ($blobProps.ContainerDeleteRetentionPolicy) {
            Test-Condition `
                -Description "Container soft delete enabled" `
                -Condition ($blobProps.ContainerDeleteRetentionPolicy.Enabled -eq $true) | Out-Null
        }
    }
    catch {
        Test-Condition -Description "Blob service properties readable" -Condition $false `
            -FailMessage $_.Exception.Message | Out-Null
    }

    # Test file service properties (file share soft delete). The Portal's Data protection tab, the
    # guide's PowerShell and CLI blocks and the Bicep all turn it on for 7 days (#358); Lab 4.3
    # changes the retention, never the switch, so only the switch is checked.
    try {
        $fileProps = Get-AzStorageFileServiceProperty -StorageAccountName $config.Name -ResourceGroupName $config.ResourceGroup -ErrorAction Stop

        Test-Condition `
            -Description "File share soft delete enabled" `
            -Condition ($fileProps.ShareDeleteRetentionPolicy.Enabled -eq $true) `
            -FailMessage "Enable soft delete for classic file shares (Data protection) is off" | Out-Null
    }
    catch {
        Test-Condition -Description "File service properties readable" -Condition $false `
            -FailMessage $_.Exception.Message | Out-Null
    }
}

# Summary
Write-Host ""
Write-Host "=== Validation Summary ===" -ForegroundColor Cyan
Write-Host ""
Write-Host "  Tests Passed:  $script:testsPassed" -ForegroundColor Green
Write-Host "  Tests Failed:  $script:testsFailed" -ForegroundColor $(if ($script:testsFailed -gt 0) { 'Red' } else { 'Green' })
Write-Host "  Warnings:      $script:testsWarning" -ForegroundColor $(if ($script:testsWarning -gt 0) { 'Yellow' } else { 'Green' })
Write-Host ""

if ($script:testsFailed -eq 0) {
    Write-Host "All tests passed! Lab 4.1 completed successfully." -ForegroundColor Green
}
else {
    Write-Host "Some tests failed. Review the errors above." -ForegroundColor Red
}
Exit-Lab -FailureCount $script:testsFailed -PassCount $script:testsPassed
