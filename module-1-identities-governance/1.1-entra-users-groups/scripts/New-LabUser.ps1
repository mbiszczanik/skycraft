<#
.SYNOPSIS
    Automates the creation of Warcraft-themed users and security groups for the SkyCraft Lab 1.1.

.DESCRIPTION
    This script creates three internal users (Malfurion, Khadgar, Chromie), invites one guest user (Illidan),
    and sets up security groups (Admins, Developers, Testers) with the corresponding memberships.
    It adheres to the SkyCraft PowerShell standards.

    When a Microsoft Graph module it calls is not installed (Azure Cloud Shell does not ship
    Microsoft.Graph.Users), it names the module and the command that installs it, and exits 1 before
    signing in (issue #375).

.PARAMETER TenantId
    The Microsoft Entra tenant ID to sign in to Microsoft Graph with. If omitted, the script uses
    SKYCRAFT_GRAPH_TENANT_ID, else the tenant of a Microsoft Graph sign-in already in this session
    (one that lacks a scope the script requests is replaced in its own tenant), else the tenant of
    an Az context in this session, including one Az PowerShell restored from an earlier session. If
    that Graph sign-in and that Az context are in different tenants, it stops with [ERROR] and
    names both. With none of them, Microsoft Graph picks the account's home tenant, which for a
    personal Microsoft account (most free Azure accounts) is not the lab tenant.

.PARAMETER DemoMode
    If specified, the script will simulate the creation process and output what would happen
    without making any actual changes to the tenant.

.PARAMETER InitialPassword
    Initial password applied to every seeded lab user (SecureString). If omitted, a random
    20-character password meeting Entra complexity is generated and printed once at the end
    of a run that created users, naming those users. Existing users keep their passwords.
    Never commit a real password to source control.

.EXAMPLE
    .\New-LabUser.ps1 -DemoMode
    Simulates the creation of all users and groups.

.PARAMETER GuestEmail
    The address of the guest Lab 1.1 invites in step 1.1.5. When omitted, the script reads
    SKYCRAFT_GUEST_EMAIL, and without that it uses the guide's address (istormrage@illidari.com).
    Pass an address you control to run the lab with a guest who can accept the invitation.

.EXAMPLE
    .\New-LabUser.ps1
    Creates the users and groups with an auto-generated password, in the tenant that
    SKYCRAFT_GRAPH_TENANT_ID, the Microsoft Graph sign-in in this session or the current Az
    context names (see -TenantId).

.EXAMPLE
    .\New-LabUser.ps1 -TenantId '<your tenant id>'
    Creates them in the named tenant (Microsoft Entra ID > Overview > Tenant ID), for example for
    a personal Microsoft account with no Az context in the lab tenant.

.EXAMPLE
    $pwd = Read-Host -AsSecureString 'Lab password'
    .\New-LabUser.ps1 -InitialPassword $pwd

.NOTES
    Project: SkyCraft
    Lab: 1.1 - Entra Users & Groups
    Author: Marcin Biszczanik
    Date: 2026-01-10
#>

#Requires -Version 7.0

[CmdletBinding()]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSUseShouldProcessForStateChangingFunctions', '', Justification = 'Lab script; -DemoMode dry-run switch fulfils the ShouldProcess intent.')]
param (
    [Parameter(Mandatory = $false, HelpMessage = "The Microsoft Entra Tenant ID.")]
    [string]$TenantId,

    [Parameter(Mandatory = $false, HelpMessage = "Enable demo mode (skips actual creation).")]
    [switch]$DemoMode,

    [Parameter(Mandatory = $false, HelpMessage = "Initial password for all lab users (SecureString). Auto-generated if omitted.")]
    [SecureString]$InitialPassword,

    [Parameter(Mandatory = $false, HelpMessage = "Address of the guest Lab 1.1 invites (default: SKYCRAFT_GUEST_EMAIL, else the guide's address).")]
    [ValidatePattern('^[^@\s'']+@[^@\s'']+\.[^@\s'']+$')]
    [string]$GuestEmail
)

# The guest of step 1.1.5: -GuestEmail, else SKYCRAFT_GUEST_EMAIL, else the guide's address (#343).
# The assignment keeps the parameter's pattern, so a bad environment value stops here.
if (-not $PSBoundParameters.ContainsKey('GuestEmail')) {
    $GuestEmail = if ($env:SKYCRAFT_GUEST_EMAIL) { $env:SKYCRAFT_GUEST_EMAIL } else { 'istormrage@illidari.com' }
}

# --- Microsoft Graph sign-in (issue #76) ---------------------------------------------------
# Lab 1.1 is the only lab that talks to Entra ID rather than ARM, and the only one that hung.
# Connect-MgGraph with -Scopes binds the DELEGATED parameter set, so a run whose cached token
# needed a refresh the broker could not complete silently sat on a prompt nobody could answer -
# and the lab-cycle mitigation was a step timeout, which turns a hang into a killed phase rather
# than into a run that works.
#
# The sign-in is therefore a decision, and Get-LabGraphAuthPlan is that decision on its own,
# taking no Graph call with it so it can be tested without a tenant. It reads four environment
# variables and returns the APP-ONLY parameter set - client credentials, which never prompt -
# when a service principal is configured:
#
#   SKYCRAFT_GRAPH_TENANT_ID        the azureflame tenant the principal lives in
#   SKYCRAFT_GRAPH_CLIENT_ID        the app registration's application (client) ID
#   SKYCRAFT_GRAPH_CLIENT_SECRET    client secret, or
#   SKYCRAFT_GRAPH_CERT_THUMBPRINT  thumbprint of a certificate in CurrentUser\My (preferred)
#
# With none of them set it returns the interactive plan the lab has always used. Set by halves it
# returns neither: falling back to a prompt there would reintroduce exactly the hang this exists
# to remove, so a half-configured principal is reported rather than degraded into.
#
# The interactive sign-in names a tenant: -TenantId (New-LabUser.ps1 only), else
# SKYCRAFT_GRAPH_TENANT_ID, else the tenant of a Graph sign-in in the session, so one that lacks
# scopes is replaced in its own tenant (#408), else the tenant of an Az context in the session,
# including one Az PowerShell restored from an earlier session. A Graph sign-in in another tenant
# than that Az context stops the script instead of either winning silently. With none, Microsoft
# Graph picks the account's home tenant, which for a personal Microsoft account is not the lab
# tenant (#300).
#
# In Azure Cloud Shell, with no service principal, the plan is Cloud Shell's own sign-in: its Graph
# token comes from Get-AzAccessToken and never prompts. An interactive sign-in there waits for a
# browser Cloud Shell does not have, and security defaults refuse a device code (#418). That token
# holds the scopes Cloud Shell was granted, so each script names, with -CoveredBy, the scopes that
# also allow its calls; when the token still falls short, the script stops before any change.
#
# The variables are deliberately NOT the Azure SDK's AZURE_CLIENT_ID / AZURE_TENANT_ID trio. Those
# are commonly already exported for the ARM subscription identity, which in this project is a
# different account from the one that administers Entra ID - consuming them would sign Graph in as
# the wrong principal, silently. See TROUBLESHOOTING.md for how to set these from a secret store.
#
# Duplicated verbatim in New-LabUser.ps1, Test-Lab.ps1 and Remove-LabResource.ps1, and in Lab
# 1.2's New-LabRoleAssignment.ps1, which reads Lab 1.1's users, rather than factored into a shared
# helper: docs/powershell-standards.md 7.3 requires every lab folder to be readable on its own,
# and tests/Lab11-Graph-Auth.Tests.ps1 asserts that the four copies do not drift apart.
function Get-LabGraphAuthPlan {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $false)]
        [string[]]$Scope = @(),

        [Parameter(Mandatory = $false)]
        [string]$TenantId,

        # The tenant of a signed-in Graph context in the session, passed in for the same reason.
        [Parameter(Mandatory = $false)]
        [string]$GraphContextTenantId,

        # The current Az context's tenant, passed in so the decision makes no Az call itself.
        [Parameter(Mandatory = $false)]
        [string]$AzContextTenantId,

        [Parameter(Mandatory = $false)]
        [hashtable]$EnvironmentValue,

        [Parameter(Mandatory = $false)]
        [bool]$Unattended,

        # Running in Azure Cloud Shell; read from the host when omitted.
        [Parameter(Mandatory = $false)]
        [bool]$CloudShell,

        # Take the Graph token from the Az sign-in (SKYCRAFT_GRAPH_FROM_AZ); read from the environment when omitted.
        [Parameter(Mandatory = $false)]
        [bool]$FromAz
    )

    if (-not $PSBoundParameters.ContainsKey('CloudShell')) {
        $CloudShell = ($env:POWERSHELL_DISTRIBUTION_CHANNEL -eq 'CloudShell') -or ("$env:AZUREPS_HOST_ENVIRONMENT" -like 'cloud-shell*')
    }

    if (-not $PSBoundParameters.ContainsKey('FromAz')) {
        $FromAz = -not [string]::IsNullOrWhiteSpace($env:SKYCRAFT_GRAPH_FROM_AZ)
    }

    if (-not $PSBoundParameters.ContainsKey('EnvironmentValue')) {
        $EnvironmentValue = @{
            TenantId       = $env:SKYCRAFT_GRAPH_TENANT_ID
            ClientId       = $env:SKYCRAFT_GRAPH_CLIENT_ID
            ClientSecret   = $env:SKYCRAFT_GRAPH_CLIENT_SECRET
            CertThumbprint = $env:SKYCRAFT_GRAPH_CERT_THUMBPRINT
        }
    }

    if (-not $PSBoundParameters.ContainsKey('Unattended')) {
        # SKYCRAFT_UNATTENDED, and nothing else. Sniffing the console instead - [Console]::
        # IsInputRedirected was tried here - refuses to prompt a human who is sitting right there
        # the moment anything redirects a stream, and this lab is run BY HAND. Refusing a learner
        # a sign-in they could have completed is a worse failure than the hang it would catch,
        # because it is the case that actually happens. An automated caller says so explicitly.
        $Unattended = -not [string]::IsNullOrWhiteSpace($env:SKYCRAFT_UNATTENDED)
    }

    # Whitespace is absence. An exported-but-empty variable is a half-configured principal, not a
    # configured one, and a value pasted out of the portal often arrives with a trailing space.
    $setting = @{}
    foreach ($key in 'TenantId', 'ClientId', 'ClientSecret', 'CertThumbprint') {
        $value = [string]$EnvironmentValue[$key]
        $setting[$key] = if ([string]::IsNullOrWhiteSpace($value)) { $null } else { $value.Trim() }
    }

    # An explicit -TenantId beats the environment: the caller knows which tenant it means.
    $tenantSource = if ($setting['TenantId']) { 'SKYCRAFT_GRAPH_TENANT_ID' } else { $null }
    if (-not [string]::IsNullOrWhiteSpace($TenantId)) {
        $setting['TenantId'] = $TenantId.Trim()
        $tenantSource = '-TenantId'
    }

    $credentialSet = @('ClientId', 'ClientSecret', 'CertThumbprint') |
        Where-Object { $setting[$_] }

    if (@($credentialSet).Count -eq 0) {
        # Then the tenant of a Graph sign-in in this session, so a sign-in again for missing scopes
        # stays in it (#408), then the Az context's. Without any tenant, a personal Microsoft
        # account's sign-in lands outside the lab tenant (live pass of 2026-10-20, #300).
        # Interactive only: an app-only principal names its tenant in its own configuration.
        if (-not $setting['TenantId'] -and -not [string]::IsNullOrWhiteSpace($GraphContextTenantId)) {
            $setting['TenantId'] = $GraphContextTenantId.Trim()
            $tenantSource = 'the Microsoft Graph context'
        }
        if (-not $setting['TenantId'] -and -not [string]::IsNullOrWhiteSpace($AzContextTenantId)) {
            $setting['TenantId'] = $AzContextTenantId.Trim()
            $tenantSource = 'the Az context'
        }

        # Cloud Shell has no browser for an interactive sign-in, and security defaults refuse a
        # device code (AADSTS530035; on by default in tenants created from 2026-07-01). Its own
        # sign-in already holds a delegated Graph token, which never prompts, so it serves an
        # unattended run too (#418). TokenParameter is for Get-AzAccessToken.
        if ($CloudShell) {
            $tokenParameter = @{ ResourceTypeName = 'MSGraph'; AsSecureString = $true; ErrorAction = 'Stop' }
            $reason = "No service principal configured - in Azure Cloud Shell, signing in with Cloud Shell's own sign-in."
            if ($setting['TenantId']) {
                $tokenParameter['TenantId'] = $setting['TenantId']
                $reason = "No service principal configured - in Azure Cloud Shell, signing in with Cloud Shell's own sign-in to tenant $($setting['TenantId']) (from $tenantSource)."
            }

            return [pscustomobject]@{
                Mode             = 'CloudShell'
                Reason           = $reason
                TenantId         = $setting['TenantId']
                TenantSource     = $tenantSource
                ClientId         = $null
                ConnectParameter = $null
                TokenParameter   = $tokenParameter
            }
        }

        # An automated run signed in to Az as a workload identity (GitHub Actions with OIDC, #527)
        # has no secret or certificate to give Graph; the Az sign-in's own Graph token, app-only with
        # the identity's application permissions, never prompts. Asked for, never guessed.
        if ($FromAz) {
            $tokenParameter = @{ ResourceTypeName = 'MSGraph'; AsSecureString = $true; ErrorAction = 'Stop' }
            $reason = 'SKYCRAFT_GRAPH_FROM_AZ is set - signing in with the Microsoft Graph token of the Az sign-in.'
            if ($setting['TenantId']) {
                $tokenParameter['TenantId'] = $setting['TenantId']
                $reason = "SKYCRAFT_GRAPH_FROM_AZ is set - signing in with the Microsoft Graph token of the Az sign-in to tenant $($setting['TenantId']) (from $tenantSource)."
            }

            return [pscustomobject]@{
                Mode             = 'AzToken'
                Reason           = $reason
                TenantId         = $setting['TenantId']
                TenantSource     = $tenantSource
                ClientId         = $null
                ConnectParameter = $null
                TokenParameter   = $tokenParameter
            }
        }

        if ($Unattended) {
            return [pscustomobject]@{
                Mode             = 'Blocked'
                Reason           = 'No service principal is configured and this session cannot answer a sign-in prompt. Set SKYCRAFT_GRAPH_TENANT_ID, SKYCRAFT_GRAPH_CLIENT_ID and SKYCRAFT_GRAPH_CLIENT_SECRET (or SKYCRAFT_GRAPH_CERT_THUMBPRINT), or run the script from an interactive console. See TROUBLESHOOTING.md.'
                TenantId         = $setting['TenantId']
                ClientId         = $null
                ConnectParameter = $null
            }
        }

        # No ContextScope here on purpose: the interactive sign-in writes to the user token cache,
        # so a learner running three scripts in a row authenticates once, as before.
        $interactiveParameter = @{ Scopes = $Scope; ErrorAction = 'Stop' }
        $reason = 'No service principal configured - signing in interactively.'
        if ($setting['TenantId']) {
            $interactiveParameter['TenantId'] = $setting['TenantId']
            $reason = "No service principal configured - signing in interactively to tenant $($setting['TenantId']) (from $tenantSource)."
        }

        return [pscustomobject]@{
            Mode             = 'Interactive'
            Reason           = $reason
            TenantId         = $setting['TenantId']
            TenantSource     = $tenantSource
            ClientId         = $null
            ConnectParameter = $interactiveParameter
        }
    }

    $missing = @()
    if (-not $setting['ClientId']) { $missing += 'SKYCRAFT_GRAPH_CLIENT_ID' }
    if (-not $setting['TenantId']) { $missing += 'SKYCRAFT_GRAPH_TENANT_ID' }
    if (-not $setting['ClientSecret'] -and -not $setting['CertThumbprint']) {
        $missing += 'SKYCRAFT_GRAPH_CLIENT_SECRET or SKYCRAFT_GRAPH_CERT_THUMBPRINT'
    }

    if ($missing.Count -gt 0) {
        return [pscustomobject]@{
            Mode             = 'Blocked'
            Reason           = "The SkyCraft Graph service principal is only half configured - missing $($missing -join ', '). Set the rest, or unset every SKYCRAFT_GRAPH_* variable to sign in interactively."
            TenantId         = $setting['TenantId']
            ClientId         = $setting['ClientId']
            ConnectParameter = $null
        }
    }

    # Certificate before secret when both are set: it is the credential that does not sit in an
    # environment variable, and the one TROUBLESHOOTING.md documents first.
    if ($setting['CertThumbprint']) {
        return [pscustomobject]@{
            Mode             = 'Certificate'
            Reason           = "Signing in app-only as $($setting['ClientId']) with certificate $($setting['CertThumbprint'])."
            TenantId         = $setting['TenantId']
            ClientId         = $setting['ClientId']
            ConnectParameter = @{
                TenantId              = $setting['TenantId']
                ClientId              = $setting['ClientId']
                CertificateThumbprint = $setting['CertThumbprint']
                ContextScope          = 'Process'
                NoWelcome             = $true
                ErrorAction           = 'Stop'
            }
        }
    }

    # AppendChar rather than ConvertTo-SecureString -AsPlainText: the secret never becomes a
    # [string] this script owns, and the analyzer rule that forbids the shortcut needs no
    # suppression. The plan carries the credential and never the plaintext, so printing or logging
    # the plan cannot spill it.
    $secureSecret = [System.Security.SecureString]::new()
    foreach ($character in $setting['ClientSecret'].ToCharArray()) { $secureSecret.AppendChar($character) }
    $secureSecret.MakeReadOnly()

    return [pscustomobject]@{
        Mode             = 'ClientSecret'
        Reason           = "Signing in app-only as $($setting['ClientId']) with a client secret."
        TenantId         = $setting['TenantId']
        ClientId         = $setting['ClientId']
        ConnectParameter = @{
            TenantId               = $setting['TenantId']
            ClientSecretCredential = [System.Management.Automation.PSCredential]::new($setting['ClientId'], $secureSecret)
            ContextScope           = 'Process'
            NoWelcome              = $true
            ErrorAction            = 'Stop'
        }
    }
}

# Applies the plan above and returns the resulting Graph context. Throws on a plan that cannot
# sign in, so the caller reports one clear failure instead of waiting out a prompt.
function Connect-LabGraph {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory = $true)]
        [ValidateNotNullOrEmpty()]
        [string[]]$Scope,

        [Parameter(Mandatory = $false)]
        [string]$TenantId,

        # Per requested scope, other scopes that allow every call this script makes with it, as the
        # Microsoft Graph permissions reference lists them (#418). Per script, not one table:
        # Directory.ReadWrite.All covers creating and reading users, not deleting them.
        [Parameter(Mandatory = $false)]
        [hashtable]$CoveredBy = @{}
    )

    # A context is signed in only when it names a tenant and an identity - an account, or an app
    # name (app-only, or a delegated sign-in that reports no account, #300). Connect-MgGraph can
    # leave one that names neither and still return without an error: a delegated sign-in for
    # scopes the account has never consented to does exactly that, with no consent prompt (issue
    # #242). Accepting it printed "Connected to Tenant:  as", and every Graph call after it failed
    # with "Authentication needed". One test, used for both the context reused below and the one
    # a sign-in leaves.
    $isSignedIn = { param($context) [bool]($context -and $context.TenantId -and ($context.Account -or $context.AppName)) }

    # The requested scopes a delegated context does not hold (issue #273). A context left in the
    # session by an earlier `Connect-MgGraph -Scopes User.Read.All`, or by another tool, is signed
    # in but cannot write: reused as is, the script failed later with a 403 on its first write. A
    # ReadWrite scope covers its Read counterpart (User.ReadWrite.All covers User.Read.All), as it
    # does in Microsoft Graph, and so does a scope -CoveredBy names for it; the comparison ignores
    # case, as scope names do.
    $missingScope = {
        param($context, [string[]]$requested)
        $granted = @($context.Scopes | ForEach-Object { [string]$_ })
        @($requested | Where-Object {
            $readWrite = $_ -replace '^([^.]+)\.Read(?=\.|$)', '$1.ReadWrite'
            $covering = @($_, $readWrite) + @($CoveredBy[$_])
            -not ($covering | Where-Object { $_ -and ($granted -contains $_) })
        })
    }

    # The Az context's tenant, for a plan given no other. Read only when Az.Accounts is already
    # imported: Lab 1.1 does not require Az, and this must not import it. Get-Command -Name would:
    # it auto-loads the module, even with -ListImported. Imported is not signed in here: Az
    # PowerShell restores the context it saved in an earlier session (context autosave).
    $azContextTenantId = $null
    if (Get-Module -Name Az.Accounts) {
        try { $azContextTenantId = [string](Get-AzContext -ErrorAction Stop).Tenant.Id } catch { $azContextTenantId = $null }
    }

    # The tenant of a Graph sign-in already in this session, ranked above the Az context (#408).
    $existingContext = Get-MgContext
    $graphContextTenantId = if (& $isSignedIn $existingContext) { [string]$existingContext.TenantId } else { $null }
    # The personal Microsoft account directory, which a failed sign-in can leave, is never a lab tenant (#408).
    if ($graphContextTenantId -eq '9188040d-6c67-4c5b-b112-36a304b66dad') { $graphContextTenantId = $null }

    $plan = Get-LabGraphAuthPlan -Scope $Scope -TenantId $TenantId -GraphContextTenantId $graphContextTenantId -AzContextTenantId $azContextTenantId

    if ($plan.Mode -eq 'Blocked') { throw $plan.Reason }

    if ($plan.Mode -in 'Interactive', 'CloudShell', 'AzToken') {
        # The two implicit sources disagree: the Graph sign-in and an Az context, which may be a
        # restored one. Neither silently wins: the learner chooses, before anything is created,
        # checked or deleted in either tenant (#300). -TenantId or SKYCRAFT_GRAPH_TENANT_ID decides.
        if ($plan.TenantSource -eq 'the Microsoft Graph context' -and -not [string]::IsNullOrWhiteSpace($azContextTenantId) -and $azContextTenantId.Trim() -ne $plan.TenantId) {
            $azTenant = $azContextTenantId.Trim()
            throw "Microsoft Graph is signed in to tenant $($plan.TenantId) in this session, but the Az context names tenant $azTenant (Az PowerShell may have restored it from an earlier session). To use tenant $($plan.TenantId), set SKYCRAFT_GRAPH_TENANT_ID to it or run Connect-AzAccount -TenantId $($plan.TenantId). To use tenant $azTenant, run Disconnect-MgGraph. Then run the script again."
        }

        # Reuse a signed-in context, which is what a learner running the lab expects. Note this is
        # only reached when no service principal is configured: an unattended run never gets here.
        # A partial one is not reused: the sign-in below replaces it, as it does one in a tenant
        # other than the one -TenantId or SKYCRAFT_GRAPH_TENANT_ID names. A delegated one is reused
        # only when its scopes cover every scope this script requests, also when it reports no
        # account, as a personal Microsoft account's sign-in can (#300). An app-only one, told by
        # AuthType alone, holds the app's application permissions, which a new sign-in with -Scopes
        # cannot add to, so it is reused as before.
        if ((& $isSignedIn $existingContext) -and (-not $plan.TenantId -or $existingContext.TenantId -eq $plan.TenantId)) {
            $isAppOnly = "$($existingContext.AuthType)" -eq 'AppOnly'
            $missing = @(if (-not $isAppOnly) { & $missingScope $existingContext $Scope })
            if ($missing.Count -eq 0) {
                return $existingContext
            }
            Write-Host "  -> The Microsoft Graph context in this session lacks $($missing -join ', ') - signing in again with the scopes this script requests." -ForegroundColor Yellow
        }
    }
    elseif (Get-MgContext) {
        # A cached DELEGATED context is exactly what hangs on refresh, so app-only never reuses
        # one - it replaces it.
        Disconnect-MgGraph -ErrorAction SilentlyContinue | Out-Null
    }

    Write-Host "  -> $($plan.Reason)" -ForegroundColor Yellow
    if ($plan.Mode -eq 'Interactive' -and -not $plan.TenantId) {
        Write-Host "  -> [INFO] No tenant named (-TenantId, SKYCRAFT_GRAPH_TENANT_ID, a Microsoft Graph sign-in or an Az context), so Microsoft Graph picks the account's home tenant. With a personal Microsoft account, sign in first with Connect-MgGraph -TenantId <tenant id> and the scopes in TROUBLESHOOTING.md, or set SKYCRAFT_GRAPH_TENANT_ID to the lab tenant's ID, then run the script again." -ForegroundColor Gray
    }

    $connectParameter = $plan.ConnectParameter
    if ($plan.Mode -in 'CloudShell', 'AzToken') {
        # Get-AzAccessToken loads Az.Accounts, which Cloud Shell ships and an AzToken run signed in with.
        $tokenParameter = $plan.TokenParameter
        $connectParameter = @{ AccessToken = (Get-AzAccessToken @tokenParameter).Token; NoWelcome = $true; ErrorAction = 'Stop' }
    }
    Connect-MgGraph @connectParameter

    $context = Get-MgContext
    if (-not (& $isSignedIn $context)) {
        throw "Microsoft Graph sign-in did not complete: Connect-MgGraph returned without an error but left no signed-in account or tenant. A likely cause is missing consent for the permissions this script requests ($($Scope -join ', ')), or for the app registration's application permissions when signing in app-only. See TROUBLESHOOTING.md."
    }

    # A borrowed token holds what its sign-in was granted, not the requested scopes: stop before any
    # Graph change when they fall short (#418). An app-only token's context lists its application
    # roles as Scopes, so the same comparison serves the AzToken plan (#527).
    if ($plan.Mode -in 'CloudShell', 'AzToken') {
        $missing = @(& $missingScope $context $Scope)
        if ($missing.Count -gt 0) {
            Disconnect-MgGraph -ErrorAction SilentlyContinue | Out-Null
            if ($plan.Mode -eq 'AzToken') {
                throw "The Microsoft Graph token of the Az sign-in lacks $($missing -join ', '), which this script needs. Grant the signed-in identity these Microsoft Graph application permissions with admin consent (tools/New-LabCycleIdentity.ps1 does), or unset SKYCRAFT_GRAPH_FROM_AZ. See TROUBLESHOOTING.md."
            }
            throw "In Azure Cloud Shell this script signs in with Cloud Shell's own sign-in, and its Microsoft Graph token lacks $($missing -join ', '), which this script needs. Cloud Shell has no browser for a sign-in with other permissions, and a tenant with security defaults refuses a device code sign-in (error 530035). Run this script in PowerShell 7 on your own machine, or do its steps in the Portal. See TROUBLESHOOTING.md."
        }
    }

    return $context
}

# --- The users' domain (issues #193, #237) --------------------------------------------------
# Lab 1.1 creates its users on the tenant's INITIAL *.onmicrosoft.com domain, the one the guide's
# '<name>@[yourtenant].onmicrosoft.com' means. Not the default domain: in a tenant whose default
# is a custom domain, that names users the guide never creates. And no guess when the tenant
# lists no initial domain: a guessed domain creates, checks, assigns or deletes users nobody
# meant. Every Module 1 script that builds a Lab 1.1 user's address picks the domain with this
# function, given the tenant's domains as Get-MgDomain (or GET /v1.0/domains) returns them:
# New-LabUser.ps1, Test-Lab.ps1 and Remove-LabResource.ps1 here, New-LabRoleAssignment.ps1 and
# Deploy-Bicep.ps1 in Lab 1.2. The copies are byte-identical, for the reason given above
# Get-LabGraphAuthPlan, and tests/Module1-Initial-Domain.Tests.ps1 holds them together.
function Select-LabInitialDomain {
    [CmdletBinding()]
    [OutputType([string])]
    param(
        [Parameter(Mandatory = $true)]
        [AllowEmptyCollection()]
        [AllowNull()]
        [object[]]$Domain
    )

    $initial = @($Domain | Where-Object { $_ -and $_.IsInitial -eq $true } | ForEach-Object { [string]$_.Id } | Where-Object { $_ })
    if ($initial.Count -eq 0) { throw 'the tenant lists no domain marked IsInitial' }
    return $initial[0]
}

function New-LabRandomPassword {
    $upper   = [char[]]'ABCDEFGHJKLMNPQRSTUVWXYZ'
    $lower   = [char[]]'abcdefghijkmnpqrstuvwxyz'
    $digits  = [char[]]'23456789'
    $symbols = [char[]]'!@#$%^&*()-_=+[]{}'
    $pool    = $upper + $lower + $digits + $symbols
    $chars = @(
        (Get-Random -InputObject $upper   -Count 3)
        (Get-Random -InputObject $lower   -Count 3)
        (Get-Random -InputObject $digits  -Count 3)
        (Get-Random -InputObject $symbols -Count 3)
        (Get-Random -InputObject $pool    -Count 8)
    ) | ForEach-Object { $_ }
    -join ($chars | Sort-Object { Get-Random })
}

$passwordAutoGenerated = $false
if (-not $InitialPassword) {
    $plainPassword = New-LabRandomPassword
    $passwordAutoGenerated = $true
}
else {
    $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($InitialPassword)
    try { $plainPassword = [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
    finally { [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
}

Write-Host "=== Lab 1.1: Create Users & Groups ===" -ForegroundColor Cyan -BackgroundColor Black

$ErrorActionPreference = 'Stop'
# Exit-Lab ends the script with exit code 0 or 1 and leaves an interactive session open (#257).
Import-Module (Join-Path $PSScriptRoot '../../../tools/LabCommon.psm1') -Force -Verbose:$false

# A terminating error under Stop ends the script through Exit-Lab, so a re-run at the prompt sees exit 1 (#398).
trap { Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red; Exit-Lab -FailureCount 1 }

# The Microsoft Graph modules this script calls, imported here rather than with '#Requires -Modules'
# (issue #375): Azure Cloud Shell does not ship Microsoft.Graph.Users, and #Requires would stop the
# script with PowerShell's own error, which names no install command. Import-LabModule imports them
# in this order and at one version (a session loads only one Microsoft.Graph.Authentication), or
# names the command that installs what is missing and returns $false.
$labModule = @(
    'Microsoft.Graph.Authentication'
    'Microsoft.Graph.Users'
    'Microsoft.Graph.Groups'
    'Microsoft.Graph.Identity.DirectoryManagement'
    'Microsoft.Graph.Identity.SignIns'
)
if (-not (Import-LabModule -Name $labModule)) { Exit-Lab -FailureCount 1 }

# Connect to Graph
try {
    Write-Host "Checking Microsoft Graph connection..." -ForegroundColor Yellow
    $mgContext = Connect-LabGraph -TenantId $TenantId -Scope @(
        'User.ReadWrite.All'
        'Group.ReadWrite.All'
        'Directory.ReadWrite.All'
        'Domain.Read.All'
        'User.Invite.All'
    ) -CoveredBy @{
        # Directory.ReadWrite.All creates and reads users and lists domains, which Cloud Shell's
        # token allows (#418). It cannot delete users; this script deletes none.
        'User.ReadWrite.All' = 'Directory.ReadWrite.All'
        'Domain.Read.All'    = 'Directory.ReadWrite.All'
    }
    # A delegated sign-in can report no account (#300); its AppName is the client tool, not the user.
    $identity = if ($mgContext.Account) { $mgContext.Account } elseif ("$($mgContext.AuthType)" -eq 'AppOnly') { $mgContext.AppName } else { 'a delegated sign-in (no account reported)' }
    Write-Host "Connected to Tenant: $($mgContext.TenantId) as $identity" -ForegroundColor Green
}
catch {
    Write-Host "  -> [ERROR] Failed to connect to Microsoft Graph: $_" -ForegroundColor Red
    Exit-Lab -FailureCount 1
}

# Resolve the users' domain: the tenant's initial *.onmicrosoft.com domain (Select-LabInitialDomain
# above), never the default domain and never a guess.
Write-Host "Resolving the initial domain..." -ForegroundColor Yellow
try {
    $domain = Select-LabInitialDomain -Domain @(Get-MgDomain -ErrorAction Stop)
    Write-Host "  -> Initial domain: $domain" -ForegroundColor Green
}
catch {
    Write-Host "  -> [ERROR] Could not determine the tenant's initial *.onmicrosoft.com domain: $_" -ForegroundColor Red
    Exit-Lab -FailureCount 1
}

# Define Users (Warcraft Theme)
$users = @(
    @{
        UserPrincipalName = "malfurion.stormrage"
        DisplayName       = "Malfurion Stormrage"
        Department        = "IT Operations"
        JobTitle          = "Cloud Infrastructure Manager"
        CompanyName       = "SkyCraft"
        OfficeLocation    = "Remote"
    },
    @{
        UserPrincipalName = "khadgar.archmage"
        DisplayName       = "Khadgar Archmage"
        Department        = "Development"
        JobTitle          = "Cloud Developer"
    },
    @{
        UserPrincipalName = "chromie.timewalker"
        DisplayName       = "Chromie Timewalker"
        Department        = "QA"
        JobTitle          = "Quality Assurance Lead"
    }
)

Write-Host "`n=== Creating Internal Users ===" -ForegroundColor Cyan
$createdUserUpns = [System.Collections.Generic.List[string]]::new()
# Object ids as creation or the existence check returned them, so the membership step never has to
# find a just-created object by filter, which Microsoft Graph indexes only after a delay (#527).
$objectId = @{}

# Counts every failed step so the script ends with exit 1 instead of 0 (#340).
$script:setupFailures = 0

foreach ($user in $users) {
    $upn = "$($user.UserPrincipalName)@$domain"
    
    try {
        Write-Host "Processing User: $($user.DisplayName)..." -ForegroundColor Yellow
        if ($DemoMode) {
            Write-Host "  -> [DEMO] Should create user: $upn" -ForegroundColor Gray
        }
        else {
            # Check if user exists
            $existing = Get-MgUser -Filter "UserPrincipalName eq '$upn'" -ErrorAction SilentlyContinue
            if ($existing) {
                $objectId[$upn] = @($existing)[0].Id
                Write-Host "  -> [INFO] User $upn already exists. Skipping; the existing password is unchanged." -ForegroundColor Gray
            }
            else {
                $userParams = @{
                    UserPrincipalName = $upn
                    DisplayName       = $user.DisplayName
                    PasswordProfile   = @{ Password = $plainPassword; ForceChangePasswordNextSignIn = $false }
                    AccountEnabled    = $true
                    MailNickname      = $user.UserPrincipalName
                    UsageLocation     = "US"
                    Department        = $user.Department
                    JobTitle          = $user.JobTitle
                }
                # Optional profile keys (guide step 1.1.10): left out when the entry has none.
                foreach ($key in 'CompanyName', 'OfficeLocation') {
                    if ($user[$key]) { $userParams[$key] = $user[$key] }
                }
                $newUser = New-MgUser @userParams -ErrorAction Stop
                $objectId[$upn] = $newUser.Id
                $createdUserUpns.Add($upn)
                Write-Host "  -> [SUCCESS] Created user: $($newUser.DisplayName)" -ForegroundColor Green
            }
        }
    }
    catch {
        Write-Host "  -> [ERROR] Failed to create user $upn. $_" -ForegroundColor Red
        $script:setupFailures++
    }
}

Write-Host "`n=== Inviting Guest User ===" -ForegroundColor Cyan

$guestUsers = @(
    @{
        DisplayName = "Illidan Stormrage"
        Email       = $GuestEmail # The guide invites istormrage@illidari.com in step 1.1.5
        Message     = "You are not prepared... to miss this collaboration."
    }
)

foreach ($guest in $guestUsers) {
    try {
        Write-Host "Inviting Guest: $($guest.DisplayName)..." -ForegroundColor Yellow
        if ($DemoMode) {
            Write-Host "  -> [DEMO] Should invite guest: $($guest.Email)" -ForegroundColor Gray
        }
        else {
            # Check if user invite exists (by mail) - Approximate check
            $existing = Get-MgUser -Filter "Mail eq '$($guest.Email)'" -ErrorAction SilentlyContinue
            if ($existing) {
                Write-Host "  -> [INFO] User with email $($guest.Email) already exists. Skipping invite." -ForegroundColor Gray
            }
            else {
                $invitationParams = @{
                    InvitedUserEmailAddress = $guest.Email
                    InvitedUserDisplayName  = $guest.DisplayName
                    InviteRedirectUrl       = "https://myapplications.microsoft.com"
                    SendInvitationMessage   = $false # Don't send actual email for lab
                    InvitedUserMessageInfo  = @{ CustomizedMessageBody = $guest.Message }
                }
                New-MgInvitation @invitationParams -ErrorAction Stop
                Write-Host "  -> [SUCCESS] Invitation created for: $($guest.Email)" -ForegroundColor Green
            }
        }
    }
    catch {
        Write-Host "  -> [ERROR] Failed to invite guest $($guest.Email). $_" -ForegroundColor Red
        $script:setupFailures++
    }
}

Write-Host "`n=== Creating Security Groups ===" -ForegroundColor Cyan

$groups = @(
    @{
        DisplayName = "SkyCraft-Admins"
        Description = "Administrative team for SkyCraft infrastructure"
    },
    @{
        DisplayName = "SkyCraft-Developers"
        Description = "Development team for SkyCraft deployment"
    },
    @{
        DisplayName = "SkyCraft-Testers"
        Description = "Testing and monitoring team"
    }
)

foreach ($group in $groups) {
    try {
        Write-Host "Processing Group: $($group.DisplayName)..." -ForegroundColor Yellow
        if ($DemoMode) {
             Write-Host "  -> [DEMO] Should create group: $($group.DisplayName)" -ForegroundColor Gray
        }
        else {
            $existing = Get-MgGroup -Filter "DisplayName eq '$($group.DisplayName)'" -ErrorAction SilentlyContinue
            if ($existing) {
                $objectId[$group.DisplayName] = @($existing)[0].Id
                Write-Host "  -> [INFO] Group exists. Skipping." -ForegroundColor Gray
            }
            else {
                $groupParams = @{
                    DisplayName     = $group.DisplayName
                    Description     = $group.Description
                    MailEnabled     = $false
                    SecurityEnabled = $true
                    MailNickname    = ($group.DisplayName -replace "[^a-zA-Z0-9]", "")
                }
                $newGroup = New-MgGroup @groupParams -ErrorAction Stop
                $objectId[$group.DisplayName] = $newGroup.Id
                Write-Host "  -> [SUCCESS] Created group: $($newGroup.DisplayName)" -ForegroundColor Green
            }
        }
    }
    catch {
         Write-Host "  -> [ERROR] Failed to create group $($group.DisplayName). $_" -ForegroundColor Red
        $script:setupFailures++
    }
}

Write-Host "`n=== Assigning Memberships ===" -ForegroundColor Cyan

$assignments = @(
    @{ GroupName = "SkyCraft-Admins";     UserUPN = "malfurion.stormrage@$domain" },
    @{ GroupName = "SkyCraft-Developers"; UserUPN = "khadgar.archmage@$domain" },
    @{ GroupName = "SkyCraft-Testers";    UserUPN = "chromie.timewalker@$domain" }
)

foreach ($assign in $assignments) {
    try {
        Write-Host "Assigning $($assign.UserUPN) to $($assign.GroupName)..." -ForegroundColor Yellow
        if ($DemoMode) {
            Write-Host "  -> [DEMO] Should assign membership." -ForegroundColor Gray
        }
        else {
            $userId = $objectId[$assign.UserUPN]
            $groupId = $objectId[$assign.GroupName]
            if (-not $userId -or -not $groupId) {
                Write-Host "  -> [ERROR] $(if (-not $userId) { $assign.UserUPN } else { $assign.GroupName }) was neither created nor found above, membership not added." -ForegroundColor Red
                $script:setupFailures++
            }
            else {
                # A just-created object can be missing for a while on the replica that serves the
                # next write (seconds to a minute), so a refusal is retried, a bounded number of times.
                $waitSeconds = if ($env:SKYCRAFT_GRAPH_RETRY_SECONDS -match '^\d+$') { [int]$env:SKYCRAFT_GRAPH_RETRY_SECONDS } else { 10 }
                for ($attempt = 1; ; $attempt++) {
                    try {
                        New-MgGroupMember -GroupId $groupId -DirectoryObjectId $userId -ErrorAction Stop
                        Write-Host "  -> [SUCCESS] member added." -ForegroundColor Green
                        break
                    }
                    catch {
                        # Graph answers a membership that exists with "added object references already exist".
                        if ($_.Exception.Message -match 'already exist') { Write-Host "  -> [INFO] Already a member." -ForegroundColor Gray; break }
                        if ($attempt -ge 6) { throw }
                        # The object id is left out: this line can land in a public CI log (#527).
                        $reason = $_.Exception.Message.Split([Environment]::NewLine)[0] -replace '[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', '<id>'
                        Write-Host "  -> [WAIT] attempt $attempt refused ($reason); trying again in $waitSeconds s." -ForegroundColor Gray
                        Start-Sleep -Seconds $waitSeconds
                    }
                }
            }
        }
    }
    catch {
        Write-Host "  -> [ERROR] Failed to assign membership. $_" -ForegroundColor Red
        $script:setupFailures++
    }
}

Write-Host "`n=== Automation Complete ===" -ForegroundColor Cyan
if ($script:setupFailures -gt 0) {
    Write-Host "Lab 1.1 setup finished with $($script:setupFailures) failure(s)." -ForegroundColor Red
}
else {
    Write-Host "Lab 1.1 setup finished." -ForegroundColor Green
}

# An unattended run's output can land in a public CI log (#527): the password is not printed there,
# and nobody signs in as these users in an automated cycle.
if ($passwordAutoGenerated -and -not $DemoMode -and $createdUserUpns.Count -gt 0 -and -not [string]::IsNullOrWhiteSpace($env:SKYCRAFT_UNATTENDED)) {
    Write-Host "`nUnattended run (SKYCRAFT_UNATTENDED): the generated password is not shown. Reset it in Microsoft Entra ID to sign in as a lab user." -ForegroundColor Gray
}
elseif ($passwordAutoGenerated -and -not $DemoMode -and $createdUserUpns.Count -gt 0) {
    Write-Host "`n=== Auto-Generated Initial Password ===" -ForegroundColor Yellow
    Write-Host "Created users: $($createdUserUpns -join ', ')" -ForegroundColor Yellow
    Write-Host "Record this now. It will not be shown again:" -ForegroundColor Yellow
    Write-Host "  $plainPassword" -ForegroundColor Cyan
    Write-Host "(Rotate via Microsoft-Entra-ID > Users > Reset password once the lab is complete.)" -ForegroundColor Gray
}

Remove-Variable -Name plainPassword -ErrorAction SilentlyContinue
Exit-Lab -FailureCount $script:setupFailures
