<#
.SYNOPSIS
    Pester 5 tests for New-LabUser.ps1 password handling and Microsoft Graph sign-in.

.DESCRIPTION
    Verifies five things:
      1. Regression: the historical hard-coded password is no longer in the file.
      2. Parameter shape: the script exposes -InitialPassword as [SecureString].
      3. Password generator: New-LabRandomPassword yields a 20-character string
         containing at least one upper, lower, digit, and symbol.
      4. Sign-in (issue #242): a Connect-MgGraph that returns without an error but leaves no
         Graph context ends the run with [ERROR] and exit 1 before anything is looked up, instead
         of printing "Connected to Tenant:  as" and carrying on. The real script runs in a child
         pwsh with -DemoMode against a generated stub of every Graph command it calls, through
         tests/Support/LabScriptStub.psm1 (issue #112), which refuses to run (exit 99) unless
         every stubbed command resolves to the stub. No tenant is needed, and none is used.
      5. Context reuse (issue #273): a Graph context already in the session is reused only when
         its scopes cover the five the script requests; one left by `Connect-MgGraph -Scopes
         User.Read.All` makes the script sign in again, asking for all five, in that context's
         tenant and with no missing-tenant hint (issue #408).

.EXAMPLE
    Invoke-Pester -Path .\New-LabUser.Tests.ps1

.NOTES
    Project: SkyCraft
    Lab: 1.1 - Entra Users & Groups
#>

#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.0.0' }

# PSAvoidUsingInvokeExpression: intentional — injects the generator function
# extracted via AST so it can be tested in isolation without sourcing the full script.
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingInvokeExpression', '')]
param()

BeforeAll {
    $script:ScriptPath = Join-Path $PSScriptRoot '..\scripts\New-LabUser.ps1' | Resolve-Path
    $script:ScriptText = Get-Content -Raw -LiteralPath $script:ScriptPath

    $errs   = $null
    $tokens = $null
    $script:Ast = [System.Management.Automation.Language.Parser]::ParseFile(
        $script:ScriptPath, [ref]$tokens, [ref]$errs
    )
    if ($errs.Count -gt 0) {
        throw "Parse errors in New-LabUser.ps1: $($errs.Message -join '; ')"
    }
}

Describe 'New-LabUser.ps1 — hard-coded password regression' {
    It 'does not contain the legacy shared password literal' {
        $script:ScriptText | Should -Not -Match 'LoveAzeroth!2004'
    }

    It 'does not contain any `Password = "..."` literal assignment' {
        $script:ScriptText | Should -Not -Match 'Password\s*=\s*"[^"$]+"'
    }
}

Describe 'New-LabUser.ps1 — an unattended run does not print the password (#527)' {
    It 'prints the generated password only in the branch that runs without SKYCRAFT_UNATTENDED' {
        $printAst = $script:Ast.FindAll({
                $args[0] -is [System.Management.Automation.Language.CommandAst] -and
                $args[0].GetCommandName() -eq 'Write-Host' -and $args[0].Extent.Text -match '\$plainPassword'
            }, $true) | Select-Object -First 1
        $printAst | Should -Not -BeNullOrEmpty

        # The if/elseif that holds the print: its first clause is the unattended one and prints no password.
        $ifAst = $printAst.Parent
        while ($ifAst -and $ifAst -isnot [System.Management.Automation.Language.IfStatementAst]) { $ifAst = $ifAst.Parent }
        $ifAst.Clauses[0].Item1.Extent.Text | Should -Match 'SKYCRAFT_UNATTENDED'
        $ifAst.Clauses[0].Item2.Extent.Text | Should -Not -Match '\$plainPassword'
    }
}

Describe 'New-LabUser.ps1 — parameter contract' {
    BeforeAll {
        $paramAst = $script:Ast.Find({
            param($node)
            $node -is [System.Management.Automation.Language.ParameterAst] -and
            $node.Name.VariablePath.UserPath -eq 'InitialPassword'
        }, $true)
        $script:InitialPasswordParam = $paramAst
    }

    It 'exposes an -InitialPassword parameter' {
        $script:InitialPasswordParam | Should -Not -BeNullOrEmpty
    }

    It 'types -InitialPassword as [SecureString]' {
        $script:InitialPasswordParam.StaticType.FullName | Should -Be 'System.Security.SecureString'
    }
}

Describe 'New-LabUser.ps1 — random password generator' {
    BeforeAll {
        $funcAst = $script:Ast.Find({
            param($node)
            $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
            $node.Name -eq 'New-LabRandomPassword'
        }, $true)
        if (-not $funcAst) { throw 'New-LabRandomPassword not found.' }
        Invoke-Expression $funcAst.Extent.Text
    }

    It 'produces a 20-character password' {
        $password = New-LabRandomPassword
        $password.Length | Should -Be 20
    }

    It 'produces passwords with all four character classes' {
        1..20 | ForEach-Object {
            $password = New-LabRandomPassword
            $password | Should -Match '[A-Z]'
            $password | Should -Match '[a-z]'
            $password | Should -Match '[0-9]'
            $password | Should -Match '[!@#\$%\^&\*\(\)\-_=\+\[\]\{\}]'
        }
    }

    It 'produces distinct passwords across 10 invocations' {
        $results = 1..10 | ForEach-Object { New-LabRandomPassword }
        ($results | Sort-Object -Unique).Count | Should -Be 10
    }
}

Describe 'New-LabUser.ps1 — a sign-in that leaves no Graph context is a failed sign-in (#242)' {
    BeforeAll {
        Import-Module (Join-Path $PSScriptRoot '..' '..' '..' 'tests' 'Support' 'LabScriptStub.psm1') -Force

        # Exactly the script's $labModule list (issue #375): imported for real before the stub.
        $requiredModules = @(
            'Microsoft.Graph.Authentication'
            'Microsoft.Graph.Users'
            'Microsoft.Graph.Groups'
            'Microsoft.Graph.Identity.DirectoryManagement'
            'Microsoft.Graph.Identity.SignIns'
        )

        # Every Graph command the script calls, the writes included: -DemoMode keeps the run from
        # reaching them, and the stub makes sure a regression that does reach them touches nothing.
        $stubCommands = @(
            'Get-MgContext'
            'Connect-MgGraph'
            'Disconnect-MgGraph'
            'Get-MgDomain'
            'Get-MgUser'
            'Get-MgGroup'
            'Get-MgGroupMember'
            'New-MgUser'
            'New-MgGroup'
            'New-MgGroupMember'
            'New-MgInvitation'
        )

        # SKYCRAFT_STUB_NOCONTEXT '1' leaves no Graph context, before or after Connect-MgGraph,
        # which returns without an error either way - the shape issue #242 describes.
        # SKYCRAFT_STUB_SCOPES is the comma-separated scope list of the context found in the
        # session before the sign-in; after Connect-MgGraph the context holds the scopes it was
        # asked for. Connect-MgGraph logs them, as 'Connect-MgGraph:Scopes=a,b,c', and the tenant
        # it was asked for, as 'Connect-MgGraph:TenantId=<id>'.
        $stubBody = @'
$script:LogPath = $env:SKYCRAFT_STUB_LOG
$script:Scopes  = @($env:SKYCRAFT_STUB_SCOPES -split ',' | Where-Object { $_ })

function Write-StubCall {
    param([string]$Name)
    if ($script:LogPath) { Add-Content -LiteralPath $script:LogPath -Value $Name }
}

function Get-MgContext {
    [CmdletBinding()]
    param()
    if ($env:SKYCRAFT_STUB_NOCONTEXT -eq '1') { return }
    [pscustomobject]@{
        TenantId = '00000000-0000-0000-0000-000000000000'
        Account  = 'stub-admin@contoso.example'
        AppName  = 'Microsoft Graph Command Line Tools'
        AuthType = 'Delegated'
        Scopes   = $script:Scopes
    }
}

function Connect-MgGraph {
    [CmdletBinding()]
    param([string[]]$Scopes, [string]$TenantId, [Parameter(ValueFromRemainingArguments)]$Rest)
    Write-StubCall -Name 'Connect-MgGraph'
    Write-StubCall -Name "Connect-MgGraph:Scopes=$($Scopes -join ',')"
    Write-StubCall -Name "Connect-MgGraph:TenantId=$TenantId"
    $script:Scopes = $Scopes
}

function Disconnect-MgGraph { [CmdletBinding()] param() }

function Get-MgDomain {
    [CmdletBinding()]
    param([Parameter(ValueFromRemainingArguments)]$Rest)
    Write-StubCall -Name 'Get-MgDomain'
    [pscustomobject]@{ Id = 'contoso.example'; IsDefault = $true; IsInitial = $true }
}

function Get-MgUser         { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) Write-StubCall -Name 'Get-MgUser' }
function Get-MgGroup        { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) Write-StubCall -Name 'Get-MgGroup' }
function Get-MgGroupMember  { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) Write-StubCall -Name 'Get-MgGroupMember' }
function New-MgUser         { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) Write-StubCall -Name 'New-MgUser' }
function New-MgGroup        { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) Write-StubCall -Name 'New-MgGroup' }
function New-MgGroupMember  { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) Write-StubCall -Name 'New-MgGroupMember' }
function New-MgInvitation   { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) Write-StubCall -Name 'New-MgInvitation' }
'@

        # The scopes New-LabUser.ps1 requests: a context holding them is reused.
        $script:SetupScopes = 'User.ReadWrite.All,Group.ReadWrite.All,Directory.ReadWrite.All,Domain.Read.All,User.Invite.All'

        function Invoke-SetupScript {
            param([pscustomobject]$Stub, [switch]$NoContext, [string]$Scopes = $script:SetupScopes)

            $logPath = Join-Path $Stub.Directory 'calls.log'
            Remove-Item -LiteralPath $logPath -Force -ErrorAction SilentlyContinue

            $run = Invoke-LabScriptWithStub -Stub $Stub -ScriptPath $script:ScriptPath -ArgumentList '-DemoMode' -Environment @{
                SKYCRAFT_STUB_NOCONTEXT        = if ($NoContext) { '1' } else { '0' }
                SKYCRAFT_STUB_SCOPES           = $Scopes
                SKYCRAFT_STUB_LOG              = $logPath
                # Interactive plan, so the script reuses the stub's context or calls the stub's
                # Connect-MgGraph instead of signing in.
                SKYCRAFT_GRAPH_TENANT_ID       = ''
                SKYCRAFT_GRAPH_CLIENT_ID       = ''
                SKYCRAFT_GRAPH_CLIENT_SECRET   = ''
                SKYCRAFT_GRAPH_CERT_THUMBPRINT = ''
                SKYCRAFT_UNATTENDED            = ''
            }

            $calls = if (Test-Path -LiteralPath $logPath) { @(Get-Content -LiteralPath $logPath) } else { @() }
            return [pscustomobject]@{
                ExitCode = $run.ExitCode
                Refused  = $run.Refused
                Output   = $run.Output
                Calls    = $calls
            }
        }

        $script:SetupStub = Initialize-LabScriptStub -Name 'SkyCraftGraphSetupStub' -Command $stubCommands `
            -Body $stubBody -RequiredModule $requiredModules

        # The signed-in run is the control: it shows the harness gets the script past its sign-in,
        # so the no-context run's failure is the empty context and nothing else.
        $script:SignedIn  = Invoke-SetupScript -Stub $script:SetupStub
        $script:NoContext = Invoke-SetupScript -Stub $script:SetupStub -NoContext
        # The #273 repro: `Connect-MgGraph -Scopes User.Read.All` earlier in the session.
        $script:ReadOnly  = Invoke-SetupScript -Stub $script:SetupStub -Scopes 'User.Read.All'
    }

    AfterAll {
        if ($script:SetupStub) { Remove-Item -LiteralPath $script:SetupStub.Directory -Recurse -Force -ErrorAction SilentlyContinue }
    }

    It 'shadows the real Microsoft Graph commands instead of touching a tenant' {
        foreach ($run in @($script:SignedIn, $script:NoContext, $script:ReadOnly)) {
            $run.Refused | Should -BeFalse -Because "the harness must never fall through to the real Graph commands (exit $($run.ExitCode)): $($run.Output)"
        }
    }

    It 'gets past the sign-in when a Graph context is there, reusing it when its scopes cover the request' {
        $run = $script:SignedIn
        $run.ExitCode | Should -Be 0 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match 'Connected to Tenant: 00000000-0000-0000-0000-000000000000 as stub-admin@contoso\.example'
        $run.Calls | Should -Contain 'Get-MgDomain'
        $run.Calls | Should -Not -Contain 'Connect-MgGraph' -Because 'a context holding every requested scope is reused'
    }

    It 'signs in again with its own scopes when the context in the session cannot write (#273)' {
        $run = $script:ReadOnly
        $run.ExitCode | Should -Be 0 -Because "output was:`n$($run.Output)"
        $run.Output | Should -Match 'lacks User\.ReadWrite\.All'
        @($run.Calls | Where-Object { $_ -like 'Connect-MgGraph:Scopes=*' }) |
            Should -Be @("Connect-MgGraph:Scopes=$($script:SetupScopes)") -Because 'the new sign-in must ask for every scope the script needs'
        $run.Calls | Should -Contain 'Get-MgDomain'
    }

    It 'signs in again in the tenant of the context it replaces, with no missing-tenant hint (#408)' {
        # No -TenantId, no SKYCRAFT_GRAPH_TENANT_ID and no Az.Accounts: the live repro's shape.
        $run = $script:ReadOnly
        @($run.Calls | Where-Object { $_ -like 'Connect-MgGraph:TenantId=*' }) |
            Should -Be @('Connect-MgGraph:TenantId=00000000-0000-0000-0000-000000000000') -Because "a personal account signed in without a tenant lands in its own directory; output was:`n$($run.Output)"
        $run.Output | Should -Not -Match 'No tenant named'
    }

    It 'exits 1 with an [ERROR] when the sign-in leaves no Graph context, and looks nothing up' {
        $run = $script:NoContext
        $run.ExitCode | Should -Be 1 -Because "a sign-in that did not complete must not look like a connection; output was:`n$($run.Output)"
        $run.Output | Should -Match '\[ERROR\] Failed to connect to Microsoft Graph: [^\r\n]*sign-in did not complete'
        $run.Output | Should -Not -Match 'Connected to Tenant'
        $run.Calls | Should -Contain 'Connect-MgGraph' -Because 'the empty context must be the one the sign-in left'
        $run.Calls | Should -Not -Contain 'Get-MgDomain'
    }
}

Describe 'New-LabUser.ps1 - profile properties passed to New-MgUser (#362)' {
    BeforeAll {
        Import-Module (Join-Path $PSScriptRoot '..' '..' '..' 'tests' 'Support' 'LabScriptStub.psm1') -Force

        $requiredModules = @(
            'Microsoft.Graph.Authentication'
            'Microsoft.Graph.Users'
            'Microsoft.Graph.Groups'
            'Microsoft.Graph.Identity.DirectoryManagement'
            'Microsoft.Graph.Identity.SignIns'
        )
        $stubCommands = @(
            'Get-MgContext', 'Connect-MgGraph', 'Disconnect-MgGraph', 'Get-MgDomain', 'Get-MgUser'
            'Get-MgGroup', 'Get-MgGroupMember', 'New-MgUser', 'New-MgGroup', 'New-MgGroupMember', 'New-MgInvitation'
        )

        # New-MgUser logs one 'UPN|keys|CompanyName|OfficeLocation' line of its bound parameters,
        # password left out. Get-MgUser finds nothing, so the script takes the create path.
        $stubBody = @'
function Get-MgContext {
    [CmdletBinding()] param()
    [pscustomobject]@{
        TenantId = '00000000-0000-0000-0000-000000000000'
        Account  = 'stub-admin@contoso.example'
        AppName  = 'Microsoft Graph Command Line Tools'
        AuthType = 'Delegated'
        Scopes   = @('User.ReadWrite.All', 'Group.ReadWrite.All', 'Directory.ReadWrite.All', 'Domain.Read.All', 'User.Invite.All')
    }
}
function Connect-MgGraph    { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function Disconnect-MgGraph { [CmdletBinding()] param() }
function Get-MgDomain {
    [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest)
    [pscustomobject]@{ Id = 'contoso.example'; IsDefault = $true; IsInitial = $true }
}
function Get-MgUser         { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function Get-MgGroup        { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function Get-MgGroupMember  { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function New-MgGroup        { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) [pscustomobject]@{ DisplayName = 'stub'; Id = 'g' } }
function New-MgGroupMember  { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function New-MgInvitation   { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function New-MgUser {
    [CmdletBinding()]
    param(
        $UserPrincipalName, $DisplayName, $PasswordProfile, $AccountEnabled, $MailNickname,
        $UsageLocation, $Department, $JobTitle, $CompanyName, $OfficeLocation
    )
    $keys = @($PSBoundParameters.Keys | Where-Object { $_ -notin 'PasswordProfile', 'ErrorAction' } | Sort-Object)
    Add-Content -LiteralPath $env:SKYCRAFT_STUB_LOG -Value "$UserPrincipalName|$($keys -join ',')|$CompanyName|$OfficeLocation"
    [pscustomobject]@{ DisplayName = $DisplayName; Id = 'u' }
}
'@

        $stub = Initialize-LabScriptStub -Name 'SkyCraftGraphProfileStub' -Command $stubCommands `
            -Body $stubBody -RequiredModule $requiredModules
        $script:ProfileStubDir = $stub.Directory

        function Invoke-ProfileRun {
            param([string[]]$ArgumentList, [string]$LogPath)
            Invoke-LabScriptWithStub -Stub $stub -ScriptPath $script:ScriptPath -ArgumentList $ArgumentList -Environment @{
                SKYCRAFT_STUB_LOG              = $LogPath
                SKYCRAFT_GRAPH_TENANT_ID       = ''
                SKYCRAFT_GRAPH_CLIENT_ID       = ''
                SKYCRAFT_GRAPH_CLIENT_SECRET   = ''
                SKYCRAFT_GRAPH_CERT_THUMBPRINT = ''
                SKYCRAFT_UNATTENDED            = ''
            }
        }

        $logPath = Join-Path $stub.Directory 'create.log'
        $script:ProfileRun = Invoke-ProfileRun -ArgumentList @() -LogPath $logPath
        $script:ProfileCalls = @{}
        if (Test-Path -LiteralPath $logPath) {
            foreach ($line in Get-Content -LiteralPath $logPath) {
                $parts = $line -split '\|'
                $script:ProfileCalls[($parts[0] -split '@')[0]] = [pscustomobject]@{ Keys = $parts[1]; Company = $parts[2]; Office = $parts[3] }
            }
        }

        $demoLog = Join-Path $stub.Directory 'demo.log'
        $script:DemoRun = Invoke-ProfileRun -ArgumentList '-DemoMode' -LogPath $demoLog
        $script:DemoCalled = Test-Path -LiteralPath $demoLog
    }

    AfterAll {
        if ($script:ProfileStubDir) { Remove-Item -LiteralPath $script:ProfileStubDir -Recurse -Force -ErrorAction SilentlyContinue }
    }

    It 'runs the real script against the stub and creates the three users' {
        $script:ProfileRun.Refused | Should -BeFalse
        # The stub finds no users or groups, so the membership step reports errors; only the user step matters here.
        $script:ProfileRun.Output | Should -Match 'Created user: Malfurion Stormrage' -Because "output was:`n$($script:ProfileRun.Output)"
        $script:ProfileCalls.Keys.Count | Should -Be 3
    }

    It 'passes Malfurion four profile properties: Department, JobTitle, CompanyName and OfficeLocation' {
        $call = $script:ProfileCalls['malfurion.stormrage']
        $call.Keys | Should -Match 'CompanyName'
        $call.Keys | Should -Match 'Department'
        $call.Keys | Should -Match 'JobTitle'
        $call.Keys | Should -Match 'OfficeLocation'
        $call.Company | Should -Be 'SkyCraft'
        $call.Office | Should -Be 'Remote'
    }

    It 'passes Khadgar and Chromie Department and JobTitle only, with no CompanyName or OfficeLocation' {
        foreach ($name in 'khadgar.archmage', 'chromie.timewalker') {
            $call = $script:ProfileCalls[$name]
            $call.Keys | Should -Match 'Department'
            $call.Keys | Should -Match 'JobTitle'
            $call.Keys | Should -Not -Match 'CompanyName'
            $call.Keys | Should -Not -Match 'OfficeLocation'
        }
    }

    It 'leaves a profile key out instead of passing it empty when the user entry has none' {
        # Khadgar and Chromie hold neither key in the script's table; an empty bound value would show in Keys.
        foreach ($name in 'khadgar.archmage', 'chromie.timewalker') {
            $script:ProfileCalls[$name].Company | Should -BeNullOrEmpty
            $script:ProfileCalls[$name].Office | Should -BeNullOrEmpty
        }
    }

    It 'does not call New-MgUser in -DemoMode' {
        $script:DemoRun.Refused | Should -BeFalse
        $script:DemoRun.ExitCode | Should -Be 0 -Because "output was:`n$($script:DemoRun.Output)"
        $script:DemoCalled | Should -BeFalse
    }
}

Describe 'New-LabUser.ps1 - memberships use the created ids and outlast the directory delay (#527)' {
    BeforeAll {
        Import-Module (Join-Path $PSScriptRoot '..' '..' '..' 'tests' 'Support' 'LabScriptStub.psm1') -Force

        $requiredModules = @('Microsoft.Graph.Authentication', 'Microsoft.Graph.Users', 'Microsoft.Graph.Groups', 'Microsoft.Graph.Identity.DirectoryManagement', 'Microsoft.Graph.Identity.SignIns')
        $stubCommands = @('Get-MgContext', 'Connect-MgGraph', 'Disconnect-MgGraph', 'Get-MgDomain', 'Get-MgUser', 'Get-MgGroup', 'Get-MgGroupMember', 'New-MgUser', 'New-MgGroup', 'New-MgGroupMember', 'New-MgInvitation')

        # Lookups by filter find nothing (the delay after a create); creates return ids; New-MgGroupMember
        # refuses as SKYCRAFT_STUB_MEMBER says: 'once' (first try of each pair), 'exists', or never.
        $stubBody = @'
function Get-MgContext {
    [CmdletBinding()] param()
    [pscustomobject]@{ TenantId = '00000000-0000-0000-0000-000000000000'; Account = 'stub-admin@contoso.example'; AppName = 'x'; AuthType = 'Delegated'
        Scopes = @('User.ReadWrite.All', 'Group.ReadWrite.All', 'Directory.ReadWrite.All', 'Domain.Read.All', 'User.Invite.All') }
}
function Connect-MgGraph    { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function Disconnect-MgGraph { [CmdletBinding()] param() }
function Get-MgDomain       { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) [pscustomobject]@{ Id = 'contoso.example'; IsDefault = $true; IsInitial = $true } }
function Get-MgUser         { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function Get-MgGroup        { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function Get-MgGroupMember  { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function New-MgInvitation   { [CmdletBinding()] param([Parameter(ValueFromRemainingArguments)]$Rest) }
function New-MgUser         { [CmdletBinding()] param($UserPrincipalName, $DisplayName, [Parameter(ValueFromRemainingArguments)]$Rest) [pscustomobject]@{ DisplayName = $DisplayName; Id = "u-$($UserPrincipalName.Split('@')[0])" } }
function New-MgGroup        { [CmdletBinding()] param($DisplayName, [Parameter(ValueFromRemainingArguments)]$Rest) [pscustomobject]@{ DisplayName = $DisplayName; Id = "g-$DisplayName" } }
function New-MgGroupMember {
    [CmdletBinding()] param($GroupId, $DirectoryObjectId)
    $seen = "$env:SKYCRAFT_STUB_LOG.$GroupId"
    if ($env:SKYCRAFT_STUB_MEMBER -eq 'exists') { throw 'One or more added object references already exist for the following modified properties: members.' }
    if ($env:SKYCRAFT_STUB_MEMBER -eq 'once' -and -not (Test-Path -LiteralPath $seen)) { Set-Content -LiteralPath $seen -Value 1; throw "Resource '$DirectoryObjectId' does not exist or one of its queried reference-property objects are not present." }
    Add-Content -LiteralPath $env:SKYCRAFT_STUB_LOG -Value "$GroupId|$DirectoryObjectId"
}
'@
        $stub = Initialize-LabScriptStub -Name 'SkyCraftGraphMemberStub' -Command $stubCommands -Body $stubBody -RequiredModule $requiredModules
        $script:MemberStubDir = $stub.Directory

        function Invoke-MemberRun {
            param([string]$Mode)
            $log = Join-Path $stub.Directory ("member-$Mode-" + [guid]::NewGuid().ToString('N') + '.log')
            $run = Invoke-LabScriptWithStub -Stub $stub -ScriptPath $script:ScriptPath -ArgumentList @() -Environment @{
                SKYCRAFT_STUB_LOG = $log; SKYCRAFT_STUB_MEMBER = $Mode; SKYCRAFT_GRAPH_RETRY_SECONDS = '0'
                SKYCRAFT_GRAPH_TENANT_ID = ''; SKYCRAFT_GRAPH_CLIENT_ID = ''; SKYCRAFT_GRAPH_CLIENT_SECRET = ''; SKYCRAFT_GRAPH_CERT_THUMBPRINT = ''; SKYCRAFT_UNATTENDED = ''
            }
            $adds = if (Test-Path -LiteralPath $log) { @(Get-Content -LiteralPath $log) } else { @() }
            [pscustomobject]@{ ExitCode = $run.ExitCode; Output = $run.Output; Refused = $run.Refused; Adds = $adds }
        }

        $script:Direct = Invoke-MemberRun -Mode 'never'
        $script:Retried = Invoke-MemberRun -Mode 'once'
        $script:Existing = Invoke-MemberRun -Mode 'exists'
    }

    AfterAll {
        if ($script:MemberStubDir) { Remove-Item -LiteralPath $script:MemberStubDir -Recurse -Force -ErrorAction SilentlyContinue }
    }

    It 'adds the three members by the ids the creates returned, though a filter lookup finds nothing yet' {
        $script:Direct.Refused | Should -BeFalse
        @($script:Direct.Adds) | Should -Be @('g-SkyCraft-Admins|u-malfurion.stormrage', 'g-SkyCraft-Developers|u-khadgar.archmage', 'g-SkyCraft-Testers|u-chromie.timewalker')
        $script:Direct.ExitCode | Should -Be 0 -Because $script:Direct.Output
    }

    It 'retries a membership the directory refuses while a new object replicates, and succeeds' {
        $script:Retried.Output | Should -Match '\[WAIT\] attempt 1 refused'
        @($script:Retried.Adds).Count | Should -Be 3
        $script:Retried.ExitCode | Should -Be 0 -Because $script:Retried.Output
    }

    It 'reads "already exist" as a membership that is there, not a failure' {
        $script:Existing.Output | Should -Match 'Already a member'
        $script:Existing.ExitCode | Should -Be 0 -Because $script:Existing.Output
    }
}
