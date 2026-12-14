#Requires -Version 7.0
# The Subscription field's value comes from Azure, not from the cached Az context (#655).

BeforeAll {
    $path = Join-Path $PSScriptRoot '..' 'tools' 'Invoke-GuideDrift.ps1'
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($path, [ref]$null, [ref]$null)
    $assignment = $ast.Find({
            param($node)
            $node -is [System.Management.Automation.Language.AssignmentStatementAst] -and
            $node.Left.Extent.Text -eq '$env:SKYCRAFT_GUIDE_DRIFT_SUBSCRIPTION' -and
            $node.Right.Extent.Text -match '^if'
        }, $true)
    # The value expression, run as the script runs it: $tenantMode and $SubscriptionId from the caller.
    $script:Value = [scriptblock]::Create($assignment.Right.Extent.Text)
}

Describe 'Invoke-GuideDrift - the Subscription field''s value' {
    BeforeEach {
        function Get-AzContext { [pscustomobject]@{ Subscription = [pscustomobject]@{ Id = 'sub-1'; Name = 'Old name' } } }
    }

    It 'is the current name Azure returns, not the cached context''s' {
        function Get-AzSubscription { param($SubscriptionId, $ErrorAction) [pscustomobject]@{ Id = $SubscriptionId; Name = "Current name of $SubscriptionId" } }
        $tenantMode = $false; $SubscriptionId = 'sub-1'
        & $script:Value | Should -Be 'Current name of sub-1'
    }

    It 'stops with a reason when Azure cannot be read' {
        function Get-AzSubscription { param($SubscriptionId, $ErrorAction) throw 'Forbidden' }
        $tenantMode = $false; $SubscriptionId = 'sub-1'
        { & $script:Value } | Should -Throw '*Cannot read the name of subscription sub-1*Forbidden*'
    }

    It 'is empty in tenant mode' {
        function Get-AzSubscription { throw 'not called' }
        $tenantMode = $true; $SubscriptionId = $null
        & $script:Value | Should -BeNullOrEmpty
    }
}
