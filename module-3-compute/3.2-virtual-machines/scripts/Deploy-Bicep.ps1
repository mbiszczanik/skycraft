<#
.SYNOPSIS
    Deploys Lab 3.2 Virtual Machines infrastructure using Bicep.

.DESCRIPTION
    This script deploys the Lab 3.2 Bicep templates to Azure, including:
    - Network Interfaces for Auth and World VMs, in dev also in the Lab 2.2 ASGs
    - Virtual Machines with SSH key authentication
    - Managed Data Disk for Worldserver (<prefix>-world-vm-data, the guide's name)
    - Key Vault (AzureDiskEncryption strategy, the default)

    With the AzureDiskEncryption strategy it then runs Enable-Encryption.ps1, which encrypts the
    Auth VM only, so this path ends where the guide ends (#362, #368): the Auth VM encrypted with
    Azure Disk Encryption, the World VM not, because Lab 5.2 runs file-level recovery and Site
    Recovery on it. The encryption takes about 2 hours; -SkipEncryption leaves it for later.

    While $env:SKYCRAFT_PROFILE is 'Student' (#387), the script deploys dev only, takes
    Standard_B2als_v2 unless -VmSize names another size, and puts the VMs in no availability zone.

    On a rerun, a VM or World data disk that exists stays in its zone (Azure cannot change it), and
    the vCPUs of the VMs that exist count as available for the size check.

.PARAMETER Environment
    Target environment (dev or prod). Default: dev

.PARAMETER VmSize
    Azure VM size (B-series v2 or D-series v6; B v1 and D v3 are not offered in Sweden Central on this subscription, #615). Default: Standard_B2ls_v2
    Standard_D2als_v6 (2 vCPU, 4 GB) is the 4 GB size to use when the B v2 families have no quota (#726).
    The D v6 sizes do not support Azure Disk Encryption: with -EncryptionStrategy AzureDiskEncryption they need -SkipEncryption.
    Standard_B2ats_v2 (2 vCPU, 1 GB) is the smallest size, for a subscription that offers no larger one.
    Standard_E2bs_v5 (2 vCPU, 16 GB) is the size for Azure Disk Encryption when the B v2 families have no quota (#539).

.PARAMETER EncryptionStrategy
    Encryption approach: None, EncryptionAtHost, or AzureDiskEncryption. Default: AzureDiskEncryption,
    the guide's end state. EncryptionAtHost is the alternative (Step 3.2.21): it covers both VMs, needs
    no key vault and no extra time, and needs the subscription feature EncryptionAtHost registered;
    validate it with Test-Lab.ps1 -EncryptionStrategy EncryptionAtHost. EncryptionAtHost and None give
    Lab 5.2 no key vault to teach the Azure Backup role on. The script stops when a VM exists with the
    other encryption at host setting, because Azure changes it only on a deallocated VM.

.PARAMETER SkipEncryption
    With AzureDiskEncryption, deploy the Key Vault but do not run Enable-Encryption.ps1. Run it
    yourself later; until then Test-Lab.ps1 reports the Auth VM as not encrypted.

.PARAMETER KeyVaultName
    Key vault name for the AzureDiskEncryption strategy, when the default is taken (key vault
    names are globally unique). Pass the same name to Enable-Encryption.ps1, Test-Lab.ps1 and
    Remove-LabResource.ps1. Default: <env>-skycraft-swc-kv

.PARAMETER SshKeyPath
    Path to SSH public key file. Default: $HOME\.ssh\skycraft-dev.pub

.PARAMETER WhatIf
    Previews the deployment with the ARM what-if API and exits. Nothing is created or changed.

.PARAMETER Force
    Skip the confirmation prompt so the script can run non-interactively
    (lab-cycle orchestration, CI). Without it, a session that cannot prompt
    aborts with exit code 1 instead of silently deploying nothing.

.EXAMPLE
    .\Deploy-Bicep.ps1 -Environment dev

.EXAMPLE
    .\Deploy-Bicep.ps1 -Environment dev -EncryptionStrategy EncryptionAtHost

.EXAMPLE
    .\Deploy-Bicep.ps1 -Environment dev -EncryptionStrategy AzureDiskEncryption -WhatIf

.EXAMPLE
    .\Deploy-Bicep.ps1 -Environment dev -Force
    Deploys without prompting - the form to use from an automated caller.

.NOTES
    Project: SkyCraft
    Lab: 3.2 - Virtual Machines
    Author: Marcin Biszczanik
    Date: 2026-01-11
    Exit codes: 0 = success (or -WhatIf preview), 1 = prerequisite or deployment
                failure, 2 = deployment declined or no console to confirm on
                (nothing was deployed).
#>

#Requires -Version 7.0
#Requires -Modules Az.Accounts, Az.Resources, Az.Network, Az.Compute

[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingConvertToSecureStringWithPlainText', '',
    Justification = 'SSH public keys are not secrets. SecureString is required because New-AzSubscriptionDeployment passes this value to a @secure() Bicep parameter, which prevents it from appearing in deployment logs.')]
[CmdletBinding()]
param(
    [Parameter()]
    [ValidateSet('dev', 'prod')]
    [string]$Environment = 'dev',

    [Parameter()]
    [ValidateSet('Standard_B2ls_v2', 'Standard_B2als_v2', 'Standard_B2s_v2', 'Standard_B2as_v2', 'Standard_D2als_v6', 'Standard_D2s_v6', 'Standard_D4s_v6', 'Standard_B2ats_v2', 'Standard_E2bs_v5')]
    [string]$VmSize = (($env:SKYCRAFT_PROFILE -eq 'Student') ? 'Standard_B2als_v2' : 'Standard_B2ls_v2'),

    [Parameter()]
    [ValidateSet('None', 'EncryptionAtHost', 'AzureDiskEncryption')]
    [string]$EncryptionStrategy = 'AzureDiskEncryption',

    [Parameter()]
    [switch]$SkipEncryption,

    [Parameter()]
    [ValidatePattern('^[a-zA-Z][a-zA-Z0-9-]{1,22}[a-zA-Z0-9]$')]
    [string]$KeyVaultName,

    [Parameter()]
    [string]$SshKeyPath = "$HOME\.ssh\skycraft-dev.pub",

    [Parameter()]
    [switch]$WhatIf,

    [Parameter()]
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
# Exit-Lab ends the script with exit code 0 or 1 and leaves an interactive session open (#257).
Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false

# A terminating error under Stop ends the script through Exit-Lab, so a re-run at the prompt sees exit 1 (#398).
trap { Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red; Exit-Lab -FailureCount 1 }

# Script configuration
$scriptPath = Split-Path -Parent $MyInvocation.MyCommand.Path
$templatePath = Join-Path $scriptPath "..\bicep\main.bicep"
$location = ($env:SKYCRAFT_LOCATION ?? 'swedencentral')
$deploymentName = "lab32-$Environment-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
if (-not $KeyVaultName) { $KeyVaultName = "$Environment-skycraft-swc-kv" }
$isStudent = $env:SKYCRAFT_PROFILE -eq 'Student'

Write-Host "`n========================================" -ForegroundColor Cyan
Write-Host "  Lab 3.2 - Virtual Machines Deployment" -ForegroundColor Cyan
Write-Host "========================================`n" -ForegroundColor Cyan

# Two dev VMs already use the 4 vCPUs a student subscription can count on.
if ($isStudent -and $Environment -ne 'dev') {
    Write-Host "[ERROR] The student profile deploys the dev VMs only. For prod, clear `$env:SKYCRAFT_PROFILE." -ForegroundColor Red
    Exit-Lab -FailureCount 1
}
if ($isStudent -and $VmSize -eq 'Standard_D4s_v6') {
    Write-Host "[ERROR] Two VMs of $VmSize need 8 vCPUs; the student profile stays within 4. Choose a size with 2 vCPUs." -ForegroundColor Red
    Exit-Lab -FailureCount 1
}

# Validate prerequisites
Write-Host "[1/5] Validating prerequisites..." -ForegroundColor Yellow

$context = Get-AzContext
if (-not $context) {
    Write-Host "[ERROR] Not logged into Azure. Run Connect-AzAccount first." -ForegroundColor Red
    Exit-Lab -FailureCount 1
}
Write-Host "  ✓ Logged in as: $($context.Account.Id)" -ForegroundColor Green

# Check SSH key exists
if (-not (Test-Path $SshKeyPath)) {
    Write-Host "[ERROR] SSH public key not found at: $SshKeyPath" -ForegroundColor Red
    Write-Host "  Generate one with: ssh-keygen -t rsa -b 4096 -f `"$HOME\.ssh\skycraft-dev`" -N `"`""
    Exit-Lab -FailureCount 1
}
$sshPublicKey = (Get-Content $SshKeyPath -Raw).Trim()
$sshPublicKeySecure = ConvertTo-SecureString -String $sshPublicKey -AsPlainText -Force
Write-Host "  ✓ SSH public key found" -ForegroundColor Green

# Check if Lab 3.1 resources exist
Write-Host "`n[2/5] Checking prerequisites (Lab 2.1 network, Lab 2.3 or 3.1 load balancer)..." -ForegroundColor Yellow
$rgName = "$Environment-skycraft-swc-rg"
$vnetName = "$Environment-skycraft-swc-vnet"
$lbName = "$Environment-skycraft-swc-lb"

$rgExists = Get-AzResourceGroup -Name $rgName -ErrorAction SilentlyContinue
if (-not $rgExists) {
    Write-Host "[ERROR] Resource group '$rgName' not found. Deploy Lab 2.1 (or 3.1) first." -ForegroundColor Red
    Exit-Lab -FailureCount 1
}
Write-Host "  ✓ Resource group exists: $rgName" -ForegroundColor Green

$vnetExists = Get-AzVirtualNetwork -Name $vnetName -ResourceGroupName $rgName -ErrorAction SilentlyContinue
if (-not $vnetExists) {
    Write-Host "[ERROR] VNet '$vnetName' not found. Deploy Lab 2.1 (or 3.1) first." -ForegroundColor Red
    Exit-Lab -FailureCount 1
}
Write-Host "  ✓ VNet exists: $vnetName" -ForegroundColor Green

$lbExists = Get-AzLoadBalancer -Name $lbName -ResourceGroupName $rgName -ErrorAction SilentlyContinue
if (-not $lbExists) {
    Write-Host "[ERROR] Load Balancer '$lbName' not found. Deploy Lab 2.3 (or 3.1) first." -ForegroundColor Red
    Exit-Lab -FailureCount 1
}
Write-Host "  ✓ Load Balancer exists: $lbName" -ForegroundColor Green

# Lab 2.2 creates the ASGs the NICs join, in dev only.
if ($Environment -eq 'dev') {
    foreach ($asgName in "$Environment-skycraft-swc-asg-auth", "$Environment-skycraft-swc-asg-world") {
        $asgExists = Get-AzApplicationSecurityGroup -Name $asgName -ResourceGroupName $rgName -ErrorAction SilentlyContinue
        if (-not $asgExists) {
            Write-Host "[ERROR] Application security group '$asgName' not found. Deploy Lab 2.2 first." -ForegroundColor Red
            Exit-Lab -FailureCount 1
        }
        Write-Host "  ✓ ASG exists: $asgName" -ForegroundColor Green
    }
}

# A taken vault name otherwise fails the deployment minutes in, as VaultAlreadyExists (#438).
if ($EncryptionStrategy -eq 'AzureDiskEncryption') {
    $vaultOwned = [bool](Get-AzResource -ResourceGroupName $rgName -ResourceType 'Microsoft.KeyVault/vaults' -Name $KeyVaultName -ApiVersion '2023-07-01' -ErrorAction SilentlyContinue)
    if (-not (Test-LabGlobalName -Kind KeyVault -Name $KeyVaultName -ParameterName 'KeyVaultName' -Owned $vaultOwned)) {
        Exit-Lab -FailureCount 1
    }
    # Microsoft Learn lists ADE as not supported on v6 sizes; stop before creating VMs Enable-Encryption.ps1 cannot encrypt (#615).
    if ($VmSize -like '*_v6' -and -not $SkipEncryption) {
        Write-Host "[ERROR] $VmSize does not support Azure Disk Encryption. Add -SkipEncryption, choose a B-series v2 size or Standard_E2bs_v5, or use -EncryptionStrategy EncryptionAtHost." -ForegroundColor Red
        Exit-Lab -FailureCount 1
    }
}

# An unregistered feature otherwise fails inside the deployment (#538).
if ($EncryptionStrategy -eq 'EncryptionAtHost') {
    $featureState = try { "$((Get-AzProviderFeature -FeatureName EncryptionAtHost -ProviderNamespace Microsoft.Compute -ErrorAction Stop).RegistrationState)" } catch { "unknown: $($_.Exception.Message)" }
    if ($featureState -ne 'Registered') {
        Write-Host "[ERROR] The subscription feature Microsoft.Compute/EncryptionAtHost is not ready (state: $featureState). Register it once per subscription, wait until the state is Registered, then run this script again:" -ForegroundColor Red
        Write-Host "  Register-AzProviderFeature -FeatureName EncryptionAtHost -ProviderNamespace Microsoft.Compute"
        Write-Host "  Get-AzProviderFeature -FeatureName EncryptionAtHost -ProviderNamespace Microsoft.Compute"
        Write-Host "  Register-AzResourceProvider -ProviderNamespace Microsoft.Compute"
        Exit-Lab -FailureCount 1
    }
    Write-Host "  ✓ Subscription feature registered: EncryptionAtHost" -ForegroundColor Green
}

# A family with no cores otherwise fails the template preflight as QuotaExceeded and the deployment shows only
# "See inner errors for details" (#726). Each environment deploys two VMs of the chosen size.
$sizeQuota = [ordered]@{
    Standard_B2ls_v2  = @{ Family = 'standardBsv2Family';  Cores = 2 }
    Standard_B2s_v2   = @{ Family = 'standardBsv2Family';  Cores = 2 }
    Standard_B2als_v2 = @{ Family = 'standardBasv2Family'; Cores = 2 }
    Standard_B2as_v2  = @{ Family = 'standardBasv2Family'; Cores = 2 }
    Standard_D2als_v6 = @{ Family = 'standardDalv6Family'; Cores = 2 }
    Standard_D2s_v6   = @{ Family = 'StandardDsv6Family';  Cores = 2 }
    Standard_D4s_v6   = @{ Family = 'StandardDsv6Family';  Cores = 4 }
    Standard_B2ats_v2 = @{ Family = 'standardBasv2Family'; Cores = 2 }
    Standard_E2bs_v5  = @{ Family = 'standardEBSv5Family'; Cores = 2 }
}
$usage = @(Get-AzVMUsage -Location $location -ErrorAction Stop)
$freeCores = { param($size) $u = $usage | Where-Object { $_.Name.Value -eq $sizeQuota[$size].Family }; if ($u) { [int]$u.Limit - [int]$u.CurrentValue } else { $null } }
$free = & $freeCores $VmSize
# A VM that exists already holds its cores, so a rerun needs quota only for what is missing (#387).
$existingVms = @(Get-AzVM -ResourceGroupName $rgName -ErrorAction Stop | Where-Object { $_.Name -in "$Environment-skycraft-swc-auth-vm", "$Environment-skycraft-swc-world-vm" })
# Azure changes encryption at host only on a deallocated VM, and refuses it on a VM that ever had ADE (#538).
$wantAtHost = $EncryptionStrategy -eq 'EncryptionAtHost'
$otherSetting = @($existingVms | Where-Object { [bool]$_.SecurityProfile.EncryptionAtHost -ne $wantAtHost })
if ($otherSetting) {
    Write-Host "[ERROR] $($otherSetting.Name -join ', ') exists with encryption at host $($wantAtHost ? 'off' : 'on'), and -EncryptionStrategy $EncryptionStrategy needs it $($wantAtHost ? 'on' : 'off')." -ForegroundColor Red
    Write-Host "  Switch it on the deallocated VM (Step 3.2.21 of the guide), or remove the lab with Remove-LabResource.ps1 and deploy again."
    if ($wantAtHost) { Write-Host "  A VM that has, or ever had, Azure Disk Encryption cannot be switched: remove it and deploy again." }
    Exit-Lab -FailureCount 1
}
$needed = 2 * $sizeQuota[$VmSize].Cores
foreach ($vm in $existingVms) {
    $held = $sizeQuota[[string]$vm.HardwareProfile.VmSize]
    if ($held.Family -eq $sizeQuota[$VmSize].Family) { $needed -= $held.Cores }
}
if ($null -ne $free -and $free -lt $needed) {
    $fits = @($sizeQuota.Keys | Where-Object { $free2 = & $freeCores $_; $null -ne $free2 -and $free2 -ge 2 * $sizeQuota[$_].Cores })
    Write-Host "[ERROR] $VmSize needs $needed more cores of '$($sizeQuota[$VmSize].Family)' in $location for the two VMs, and the subscription has $free free. Choose a size whose family has room ($(if ($fits) { $fits -join ', ' } else { 'none of the allowed sizes has' })), or ask for a quota increase." -ForegroundColor Red
    Exit-Lab -FailureCount 1
}
if ($null -eq $free) {
    Write-Host "  [WARN] No vCPU quota is listed for '$($sizeQuota[$VmSize].Family)' in $location; the deployment decides." -ForegroundColor Yellow
}

# Display deployment configuration
Write-Host "`n[3/5] Deployment Configuration:" -ForegroundColor Yellow
Write-Host "  Environment:          $Environment"
Write-Host "  VM Size:              $VmSize"
if ($isStudent) { Write-Host "  Student profile:      no availability zones for new VMs" }
Write-Host "  Encryption Strategy:  $EncryptionStrategy"
if ($EncryptionStrategy -eq 'AzureDiskEncryption') {
    Write-Host "  Key vault:            $KeyVaultName"
    if ($SkipEncryption) {
        Write-Host "  Disk encryption:      skipped (-SkipEncryption); run .\Enable-Encryption.ps1 later"
    } else {
        Write-Host "  Disk encryption:      $Environment-skycraft-swc-auth-vm only, after the deployment (about 2 hours)"
    }
}
Write-Host "  Location:             $location"
Write-Host "  Template:             $templatePath"
Write-Host "  Deployment Name:      $deploymentName"

# Confirm deployment
# The prompt must never be answered by a stream: a confirmation read from stdin
# returns an empty answer at EOF, which used to cancel the deployment and still
# exit 0 - an automated caller then treated the skipped deployment as a success.
# Automation passes -Force; every other outcome (declined, or no console to ask
# on) exits 1 and deploys nothing.
if (-not $WhatIf -and -not $Force) {
    $choices = [System.Management.Automation.Host.ChoiceDescription[]]@(
        [System.Management.Automation.Host.ChoiceDescription]::new('&Yes', 'Deploy the resources listed above.')
        [System.Management.Automation.Host.ChoiceDescription]::new('&No', 'Cancel. Nothing is deployed.')
    )

    try {
        $answer = $Host.UI.PromptForChoice('Lab 3.2 - Virtual Machines', "`nProceed with deployment?", $choices, 1)
    }
    catch {
        Write-Host "`n[ABORTED] Cannot ask for confirmation: this session has no interactive console." -ForegroundColor Red
        Write-Host "  Re-run with -Force to deploy non-interactively. Deployment cancelled." -ForegroundColor Gray
        Write-Verbose "PromptForChoice failed: $($_.Exception.Message)"
        Exit-Lab -FailureCount 1
    }

    if ($answer -ne 0) {
        Write-Host "Deployment cancelled." -ForegroundColor Yellow
        Exit-Lab -FailureCount 1
    }
}

# Run deployment
Write-Host "`n[4/5] Running deployment..." -ForegroundColor Yellow

try {
    $deployParams = @{
        Name                = $deploymentName
        Location            = $location
        TemplateFile        = $templatePath
        parLocation         = $location
        parEnvironment      = $Environment
        parVmSize           = $VmSize
        parEncryptionStrategy = $EncryptionStrategy
        parKeyVaultName     = $KeyVaultName
        parSshPublicKey     = $sshPublicKeySecure
        ErrorAction         = 'Stop'
    }
    if ($isStudent) { $deployParams.parAvailabilityZoneAuth = $deployParams.parAvailabilityZoneWorld = -1 }
    # Azure refuses to change the zone of a VM, also when the profile was switched in between.
    # The World data disk is created before its VM, so it can exist alone; the VM must share its zone.
    $worldDisk = @(Get-AzDisk -ResourceGroupName $rgName -ErrorAction Stop | Where-Object { $_.Name -eq "$Environment-skycraft-swc-world-vm-data" })
    foreach ($disk in $worldDisk) { $deployParams.parAvailabilityZoneWorld = $disk.Zones ? [int]$disk.Zones[0] : -1 }
    foreach ($vm in $existingVms) {
        $zoneParameter = $vm.Name -like '*-auth-vm' ? 'parAvailabilityZoneAuth' : 'parAvailabilityZoneWorld'
        $deployParams[$zoneParameter] = $vm.Zones ? [int]$vm.Zones[0] : -1
    }

    if ($WhatIf) {
        Write-Host "  Running in what-if mode (dry run)..." -ForegroundColor Cyan
        Get-AzSubscriptionDeploymentWhatIfResult @deployParams | Write-LabWhatIfResult
        Write-Host "`n  What-if completed. Review the changes above - nothing was deployed." -ForegroundColor Cyan
        Exit-Lab -FailureCount 0
    } else {
        $deployment = New-AzSubscriptionDeployment @deployParams

        if ($deployment.ProvisioningState -ne 'Succeeded') {
            Write-Host "`n[FAILED] Deployment failed with state: $($deployment.ProvisioningState)" -ForegroundColor Red
            Exit-Lab -FailureCount 1
        }

        Write-Host "`n[5/5] Deployment Results:" -ForegroundColor Yellow
        Write-Host "  ✓ Deployment succeeded!" -ForegroundColor Green
        Write-Host "`n  Outputs:"
        Write-Host "    Auth VM:          $($deployment.Outputs['outAuthVmName'].Value)"
        Write-Host "    World VM:         $($deployment.Outputs['outWorldVmName'].Value)"
        Write-Host "    Auth Private IP:  $($deployment.Outputs['outAuthNicPrivateIp'].Value)"
        Write-Host "    World Private IP: $($deployment.Outputs['outWorldNicPrivateIp'].Value)"
        Write-Host "    Encryption:       $($deployment.Outputs['outEncryptionStrategy'].Value)"

        if ($EncryptionStrategy -eq 'AzureDiskEncryption') {
            if ($SkipEncryption) {
                Write-Host "`n  Azure Disk Encryption skipped. Encrypt the Auth VM later:" -ForegroundColor Yellow
                Write-Host "     Run: .\Enable-Encryption.ps1 -Environment $Environment -KeyVaultName $KeyVaultName"
            } else {
                # The deployment was confirmed above, so the encryption needs no second prompt.
                Write-Host "`n  Encrypting the Auth VM (Enable-Encryption.ps1)..." -ForegroundColor Yellow
                $global:LASTEXITCODE = 0
                & (Join-Path $scriptPath 'Enable-Encryption.ps1') -Environment $Environment -KeyVaultName $KeyVaultName -Force
                if ($LASTEXITCODE -ne 0) {
                    Write-Host "`n[FAILED] The VMs are deployed, but the Auth VM is not encrypted. See the [ERROR] lines above." -ForegroundColor Red
                    Exit-Lab -FailureCount 1
                }
            }
        }
    }
}
catch {
    Write-Host "[ERROR] Deployment failed: $($_.Exception.Message)" -ForegroundColor Red
    Exit-Lab -FailureCount 1
}

Write-Host "`n========================================" -ForegroundColor Cyan
Write-Host "  Deployment Complete" -ForegroundColor Cyan
Write-Host "========================================`n" -ForegroundColor Cyan
Exit-Lab -FailureCount 0
