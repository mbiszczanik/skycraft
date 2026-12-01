<#
.SYNOPSIS
    Pester 5 tests for tools/New-LabCycleIdentity.ps1 (#527): creates what is missing, reuses what exists, never duplicates.

.DESCRIPTION
    The script is dot-sourced, which defines its functions and returns before the sign-in. Microsoft
    Graph is a stub of Invoke-MgGraphRequest over an in-memory tenant; the ARM role assignment
    helpers are stubs too. No Azure or Graph call is made.

.NOTES
    Project: SkyCraft
#>

#Requires -Version 7.0
#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

BeforeAll {
    $script:TenantId = '11111111-1111-1111-1111-111111111111'
    $script:SubId = '22222222-2222-2222-2222-222222222222'
    . (Join-Path $PSScriptRoot '..' 'tools' 'New-LabCycleIdentity.ps1') -TenantId $script:TenantId -SubscriptionId $script:SubId

    $script:RoleIds = @{
        'User.ReadWrite.All' = 'a1'; 'Group.ReadWrite.All' = 'a2'; 'Directory.ReadWrite.All' = 'a3'; 'Domain.Read.All' = 'a4'; 'User.Invite.All' = 'a5'
    }

    function Get-EmptyTenant {
        @{
            Apps        = [System.Collections.Generic.List[object]]::new()
            Sps         = [System.Collections.Generic.List[object]]::new()
            Credentials = [System.Collections.Generic.List[object]]::new()
            Grants      = [System.Collections.Generic.List[object]]::new()
            Owners      = [System.Collections.Generic.List[object]]::new()
            Posts       = [System.Collections.Generic.List[string]]::new()
        }
    }

    function Invoke-MgGraphRequest {
        param([string]$Method, [string]$Uri, $Body, [string]$OutputType, $ErrorAction)
        $null = $OutputType, $ErrorAction
        $t = $script:Tenant
        if ($Method -eq 'POST') { $t.Posts.Add($Uri) }
        switch -Regex ($Uri) {
            "^/v1.0/applications\?\`$filter=displayName eq '(.+)'$" { return [pscustomobject]@{ value = @($t.Apps | Where-Object { $_.displayName -eq $Matches[1] }) } }
            '^/v1.0/applications$' { $app = [pscustomobject]@{ id = 'app-obj'; appId = 'app-id'; displayName = $Body.displayName }; $t.Apps.Add($app); return $app }
            "^/v1.0/servicePrincipals\?\`$filter=appId eq '00000003-0000-0000-c000-000000000000'$" {
                $roles = @($script:RoleIds.GetEnumerator() | ForEach-Object { [pscustomobject]@{ id = $_.Value; value = $_.Key; allowedMemberTypes = @('Application') } })
                return [pscustomobject]@{ value = @([pscustomobject]@{ id = 'graph-sp'; appRoles = $roles }) }
            }
            "^/v1.0/servicePrincipals\?\`$filter=appId eq '(.+)'$" { return [pscustomobject]@{ value = @($t.Sps | Where-Object { $_.appId -eq $Matches[1] }) } }
            '^/v1.0/servicePrincipals$' { $sp = [pscustomobject]@{ id = '33333333-3333-3333-3333-333333333333'; appId = $Body.appId }; $t.Sps.Add($sp); return $sp }
            '^/v1.0/applications/[^/]+/federatedIdentityCredentials$' {
                if ($Method -eq 'POST') { $c = [pscustomobject]$Body; $t.Credentials.Add($c); return $c }
                return [pscustomobject]@{ value = @($t.Credentials) }
            }
            '^/v1.0/servicePrincipals/[^/]+/appRoleAssignments$' {
                if ($Method -eq 'POST') { $g = [pscustomobject]$Body; $t.Grants.Add($g); return $g }
                return [pscustomobject]@{ value = @($t.Grants) }
            }
            default { throw "unexpected Graph call $Method $Uri" }
        }
    }
    function Get-LabArmRoleAssignment { param($Scope, $PrincipalId) $null = $PrincipalId; @($script:Tenant.Owners | Where-Object { $_.Scope -eq $Scope }) }
    function New-LabArmRoleAssignment {
        [Diagnostics.CodeAnalysis.SuppressMessageAttribute("PSUseShouldProcessForStateChangingFunctions", "", Justification = "Stub over an in-memory fake.")]
        param($Scope, $RoleDefinitionId, $PrincipalId, $PrincipalType)
        $script:Tenant.Owners.Add([pscustomobject]@{ Scope = $Scope; RoleDefinitionId = $RoleDefinitionId; PrincipalId = $PrincipalId; PrincipalType = $PrincipalType })
    }

    function Invoke-Setup {
        param([bool]$Preview)
        $WhatIf = $Preview
        $app = Set-LabCycleApplication -Name 'skycraft-lab-cycle' -WhatIf:$WhatIf
        if (-not $app) { return }
        $sp = Set-LabCycleServicePrincipal -AppId $app.appId -WhatIf:$WhatIf
        Set-LabCycleFederatedCredential -ApplicationObjectId $app.id -Subject 'repo:mbiszczanik/skycraft:environment:lab-cycle' -WhatIf:$WhatIf
        if (-not $sp) { return }
        Grant-LabCycleGraphRole -ServicePrincipalId $sp.id -Role $script:GraphRole -WhatIf:$WhatIf
        Grant-LabCycleOwner -ServicePrincipalId $sp.id -Subscription $script:SubId -WhatIf:$WhatIf
    }
}

Describe 'New-LabCycleIdentity.ps1 (#527)' {

    BeforeEach { $script:Tenant = Get-EmptyTenant }

    It 'creates the app, its service principal, the federated credential, the five Graph permissions and Owner in an empty tenant' {
        Invoke-Setup 6>$null

        $script:Tenant.Apps.Count | Should -Be 1
        $script:Tenant.Sps.Count | Should -Be 1
        $script:Tenant.Credentials[0].subject | Should -Be 'repo:mbiszczanik/skycraft:environment:lab-cycle'
        $script:Tenant.Credentials[0].issuer | Should -Be 'https://token.actions.githubusercontent.com'
        @($script:Tenant.Grants.appRoleId | Sort-Object) | Should -Be @('a1', 'a2', 'a3', 'a4', 'a5')
        $script:Tenant.Owners[0].RoleDefinitionId | Should -Be '8e3af657-a8ff-443c-a75c-2fe8c4bcb635'
        $script:Tenant.Owners[0].PrincipalType | Should -Be 'ServicePrincipal'
        $script:Tenant.Owners[0].Scope | Should -Be "/subscriptions/$($script:SubId)"
    }

    It 'creates nothing on a second run' {
        Invoke-Setup 6>$null
        $script:Tenant.Posts.Clear()
        $ownersBefore = $script:Tenant.Owners.Count

        Invoke-Setup 6>$null

        $script:Tenant.Posts.Count | Should -Be 0
        $script:Tenant.Owners.Count | Should -Be $ownersBefore
    }

    It 'grants only the Graph permissions that are missing' {
        Invoke-Setup 6>$null
        $script:Tenant.Grants.RemoveAll({ param($g) $g.appRoleId -eq 'a4' }) | Out-Null
        $script:Tenant.Posts.Clear()

        Invoke-Setup 6>$null

        @($script:Tenant.Posts) | Should -Be @('/v1.0/servicePrincipals/33333333-3333-3333-3333-333333333333/appRoleAssignments')
        @($script:Tenant.Grants | Where-Object appRoleId -eq 'a4').Count | Should -Be 1
    }

    It 'stops, without creating anything, when two app registrations carry the name' {
        $script:Tenant.Apps.Add([pscustomobject]@{ id = 'x'; appId = 'x'; displayName = 'skycraft-lab-cycle' })
        $script:Tenant.Apps.Add([pscustomobject]@{ id = 'y'; appId = 'y'; displayName = 'skycraft-lab-cycle' })

        { Invoke-Setup 6>$null } | Should -Throw -ExpectedMessage '*Found 2 app registrations*'
        $script:Tenant.Posts.Count | Should -Be 0
    }

    It 'stops when the credential name already trusts another subject, and does not overwrite it' {
        $script:Tenant.Apps.Add([pscustomobject]@{ id = 'app-obj'; appId = 'app-id'; displayName = 'skycraft-lab-cycle' })
        $script:Tenant.Credentials.Add([pscustomobject]@{ name = 'github-lab-cycle'; subject = 'repo:someone/else:ref:refs/heads/main' })

        { Invoke-Setup 6>$null } | Should -Throw -ExpectedMessage "*trusts 'repo:someone/else*"
        @($script:Tenant.Posts | Where-Object { $_ -like '*federatedIdentityCredentials' }).Count | Should -Be 0
    }

    It 'changes nothing with -WhatIf' {
        Invoke-Setup -Preview $true 6>$null

        $script:Tenant.Posts.Count | Should -Be 0
        $script:Tenant.Owners.Count | Should -Be 0
    }
}
