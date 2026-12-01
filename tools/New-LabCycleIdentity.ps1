<#
.SYNOPSIS
    Creates, once, the identity the lab-cycle workflow signs in to Azure and Microsoft Graph with (#527).

.DESCRIPTION
    The maintainer runs this once, interactively, signed in as an administrator of the test tenant.
    It creates or reuses, and never duplicates:

      1. the app registration and its service principal (default name skycraft-lab-cycle);
      2. a federated identity credential, so the GitHub Actions environment of the repository signs
         in with OIDC and no secret or certificate exists anywhere;
      3. the Microsoft Graph application permissions the Module 1 scripts need, granted with admin
         consent (an app role assignment on the Microsoft Graph service principal is the consent);
      4. Owner on the test subscription (Lab 1.2 assigns Owner, Lab 1.3 gives a policy identity a
         role, so Contributor alone is not enough).

    It ends by printing the three values the workflow reads (client id, tenant id, subscription id).
    None of them is a credential, but they go into the GitHub environment as secrets: only a secret
    is masked from a public run log's first line.

    Run it with -WhatIf first: every create and grant goes through ShouldProcess.

.PARAMETER TenantId
    The test tenant's ID (Microsoft Entra ID > Overview > Tenant ID).

.PARAMETER SubscriptionId
    The test subscription the workflow builds in. The Az context must be on it.

.PARAMETER Repository
    owner/name of the GitHub repository whose workflow signs in.

.PARAMETER Environment
    The GitHub Actions environment the federated credential trusts. Only jobs that run in it can sign in.

.PARAMETER AppName
    Display name of the app registration.

.EXAMPLE
    Connect-AzAccount -Tenant <tenant id> -Subscription <subscription id>
    .\tools\New-LabCycleIdentity.ps1 -TenantId <tenant id> -SubscriptionId <subscription id> -WhatIf
    .\tools\New-LabCycleIdentity.ps1 -TenantId <tenant id> -SubscriptionId <subscription id>

.NOTES
    Project: SkyCraft
    Needs: Az.Accounts (signed in, for the Owner assignment through ARM) and
    Microsoft.Graph.Authentication (this script signs in to Graph with the two scopes it needs).
#>

#Requires -Version 7.0

[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory = $true)]
    [ValidateScript({ $parsed = [guid]::Empty; [guid]::TryParse($_, [ref]$parsed) })]
    [string]$TenantId,

    [Parameter(Mandatory = $true)]
    [ValidateScript({ $parsed = [guid]::Empty; [guid]::TryParse($_, [ref]$parsed) })]
    [string]$SubscriptionId,

    [Parameter()]
    [ValidatePattern('^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$')]
    [string]$Repository = 'mbiszczanik/skycraft',

    [Parameter()]
    [ValidatePattern('^[A-Za-z0-9._-]+$')]
    [string]$Environment = 'lab-cycle',

    [Parameter()]
    [ValidateNotNullOrEmpty()]
    [string]$AppName = 'skycraft-lab-cycle'
)

# What New-LabUser.ps1, Remove-LabResource.ps1, Test-Lab.ps1 (Lab 1.1) and Lab 1.2's scripts request.
$script:GraphRole = @('User.ReadWrite.All', 'Group.ReadWrite.All', 'Directory.ReadWrite.All', 'Domain.Read.All', 'User.Invite.All')
$script:GraphAppId = '00000003-0000-0000-c000-000000000000'
$script:OwnerRoleId = '8e3af657-a8ff-443c-a75c-2fe8c4bcb635'
$script:CredentialName = 'github-lab-cycle'

function Get-LabGraphItem {
    # One GET; a filter reply's value array, or the object.
    param([string]$Uri)
    $reply = Invoke-MgGraphRequest -Method GET -Uri $Uri -OutputType PSObject -ErrorAction Stop
    if ($null -ne $reply.PSObject.Properties['value']) { return @($reply.value) }
    return $reply
}

function Get-LabSingle {
    # Exactly one match, or none; two or more is a tenant this script must not guess in.
    param([object[]]$Item, [string]$What)
    $found = @($Item | Where-Object { $_ })
    if ($found.Count -gt 1) { throw "Found $($found.Count) $What; expected at most one. Remove the extra ones, then run again." }
    if ($found.Count -eq 1) { return $found[0] }
    return $null
}

function Set-LabCycleApplication {
    [CmdletBinding(SupportsShouldProcess)]
    param([string]$Name)
    $app = Get-LabSingle -Item (Get-LabGraphItem -Uri "/v1.0/applications?`$filter=displayName eq '$Name'") -What "app registrations named '$Name'"
    if ($app) { Write-Host "  [KEEP] app registration $Name ($($app.appId))"; return $app }
    if (-not $PSCmdlet.ShouldProcess($Name, 'Create app registration')) { return $null }
    $app = Invoke-MgGraphRequest -Method POST -Uri '/v1.0/applications' -Body @{ displayName = $Name; signInAudience = 'AzureADMyOrg' } -OutputType PSObject -ErrorAction Stop
    Write-Host "  [NEW] app registration $Name ($($app.appId))" -ForegroundColor Green
    return $app
}

function Set-LabCycleServicePrincipal {
    [CmdletBinding(SupportsShouldProcess)]
    param([string]$AppId)
    $sp = Get-LabSingle -Item (Get-LabGraphItem -Uri "/v1.0/servicePrincipals?`$filter=appId eq '$AppId'") -What "service principals for app $AppId"
    if ($sp) { Write-Host "  [KEEP] service principal $($sp.id)"; return $sp }
    if (-not $PSCmdlet.ShouldProcess($AppId, 'Create service principal')) { return $null }
    $sp = Invoke-MgGraphRequest -Method POST -Uri '/v1.0/servicePrincipals' -Body @{ appId = $AppId } -OutputType PSObject -ErrorAction Stop
    Write-Host "  [NEW] service principal $($sp.id)" -ForegroundColor Green
    return $sp
}

function Set-LabCycleFederatedCredential {
    [CmdletBinding(SupportsShouldProcess)]
    param([string]$ApplicationObjectId, [string]$Subject)
    $existing = @(Get-LabGraphItem -Uri "/v1.0/applications/$ApplicationObjectId/federatedIdentityCredentials") |
        Where-Object { $_.name -eq $script:CredentialName }
    $credential = Get-LabSingle -Item $existing -What "federated credentials named $($script:CredentialName)"
    if ($credential) {
        # A credential under this name that trusts another subject is someone's decision: report it, do not overwrite.
        if ($credential.subject -ne $Subject) { throw "Federated credential $($script:CredentialName) trusts '$($credential.subject)', not '$Subject'. Fix or delete it in Entra ID > App registrations > Certificates & secrets, then run again." }
        Write-Host "  [KEEP] federated credential $Subject"
        return
    }
    if (-not $PSCmdlet.ShouldProcess($Subject, 'Create federated identity credential')) { return }
    $body = @{ name = $script:CredentialName; issuer = 'https://token.actions.githubusercontent.com'; subject = $Subject; audiences = @('api://AzureADTokenExchange') }
    $null = Invoke-MgGraphRequest -Method POST -Uri "/v1.0/applications/$ApplicationObjectId/federatedIdentityCredentials" -Body $body -OutputType PSObject -ErrorAction Stop
    Write-Host "  [NEW] federated credential $Subject" -ForegroundColor Green
}

function Grant-LabCycleGraphRole {
    [CmdletBinding(SupportsShouldProcess)]
    param([string]$ServicePrincipalId, [string[]]$Role)
    $graph = Get-LabSingle -Item (Get-LabGraphItem -Uri "/v1.0/servicePrincipals?`$filter=appId eq '$($script:GraphAppId)'") -What 'Microsoft Graph service principals'
    if (-not $graph) { throw 'The tenant has no Microsoft Graph service principal; cannot grant application permissions.' }
    $granted = @(Get-LabGraphItem -Uri "/v1.0/servicePrincipals/$ServicePrincipalId/appRoleAssignments" | Where-Object { $_.resourceId -eq $graph.id } | ForEach-Object { [string]$_.appRoleId })
    foreach ($name in $Role) {
        $appRole = @($graph.appRoles | Where-Object { $_.value -eq $name -and $_.allowedMemberTypes -contains 'Application' }) | Select-Object -First 1
        if (-not $appRole) { throw "Microsoft Graph has no application permission named $name." }
        if ($granted -contains [string]$appRole.id) { Write-Host "  [KEEP] Graph permission $name"; continue }
        if (-not $PSCmdlet.ShouldProcess($name, 'Grant Microsoft Graph application permission with admin consent')) { continue }
        $body = @{ principalId = $ServicePrincipalId; resourceId = $graph.id; appRoleId = $appRole.id }
        $null = Invoke-MgGraphRequest -Method POST -Uri "/v1.0/servicePrincipals/$ServicePrincipalId/appRoleAssignments" -Body $body -OutputType PSObject -ErrorAction Stop
        Write-Host "  [NEW] Graph permission $name (admin consent)" -ForegroundColor Green
    }
}

function Grant-LabCycleOwner {
    [CmdletBinding(SupportsShouldProcess)]
    param([string]$ServicePrincipalId, [string]$Subscription)
    $scope = "/subscriptions/$Subscription"
    $current = @(Get-LabArmRoleAssignment -Scope $scope -PrincipalId $ServicePrincipalId | Where-Object { $_.RoleDefinitionId -eq $script:OwnerRoleId -and $_.Scope -eq $scope })
    if ($current.Count -gt 0) { Write-Host '  [KEEP] Owner on the subscription'; return }
    if (-not $PSCmdlet.ShouldProcess($scope, 'Assign Owner to the lab-cycle identity')) { return }
    $null = New-LabArmRoleAssignment -Scope $scope -RoleDefinitionId $script:OwnerRoleId -PrincipalId $ServicePrincipalId -PrincipalType ServicePrincipal
    Write-Host '  [NEW] Owner on the subscription' -ForegroundColor Green
}

# Dot-sourced by the tests: functions only.
if ($MyInvocation.InvocationName -eq '.') { return }

$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'LabCommon.psm1') -Force -Verbose:$false

$context = Get-AzContext
if (-not $context -or $context.Subscription.Id -ne $SubscriptionId -or $context.Tenant.Id -ne $TenantId) {
    throw "Sign in first: Connect-AzAccount -Tenant $TenantId -Subscription $SubscriptionId. The Az context is on another tenant or subscription, or there is none."
}

Write-Host '=== Lab cycle identity (#527) ===' -ForegroundColor Cyan
Connect-MgGraph -TenantId $TenantId -Scopes 'Application.ReadWrite.All', 'AppRoleAssignment.ReadWrite.All' -NoWelcome -ErrorAction Stop
if ((Get-MgContext).TenantId -ne $TenantId) { throw "Microsoft Graph signed in to tenant $((Get-MgContext).TenantId), not $TenantId." }

$subject = "repo:${Repository}:environment:$Environment"
$app = Set-LabCycleApplication -Name $AppName
if (-not $app) { Write-Host 'WhatIf: the steps after the app registration need it to exist; nothing else is listed.'; return }
$sp = Set-LabCycleServicePrincipal -AppId $app.appId
Set-LabCycleFederatedCredential -ApplicationObjectId $app.id -Subject $subject
if (-not $sp) { Write-Host 'WhatIf: the permissions and the Owner assignment need the service principal; not listed.'; return }
Grant-LabCycleGraphRole -ServicePrincipalId $sp.id -Role $script:GraphRole
Grant-LabCycleOwner -ServicePrincipalId $sp.id -Subscription $SubscriptionId

Write-Host ''
Write-Host "Set these as secrets of the GitHub environment '$Environment' (ids, masked in public logs only as secrets):" -ForegroundColor Cyan
Write-Host "  gh secret set AZURE_CLIENT_ID --env $Environment --repo $Repository --body $($app.appId)"
Write-Host "  gh secret set AZURE_TENANT_ID --env $Environment --repo $Repository --body $TenantId"
Write-Host "  gh secret set AZURE_SUBSCRIPTION_ID --env $Environment --repo $Repository --body $SubscriptionId"
