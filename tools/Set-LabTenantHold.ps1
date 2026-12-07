<#
.SYNOPSIS
    Takes or releases the hold on the shared test subscription, a tag every builder checks first (#527).

.DESCRIPTION
    The test subscription is shared by the lab-cycle workflow, the course session and agent sessions;
    only one of them may build or tear down at a time. The hold is the subscription tag SkyCraftHold
    with the value '<holder> until <UTC time>'.

      -Action Acquire  takes the hold when the tag is absent, expired or already this holder's, and
                       writes it with the new end time. Exit 0. When another holder's hold has not
                       expired: exit 3 and its value is printed, nothing is changed.
      -Action Release  removes the tag when it is this holder's. Exit 0, also when there is no tag.
                       Another holder's tag is left alone (exit 3).
      -Action Show     prints the tag, or that there is none. Exit 0.

    An expired hold counts as free, so a run that died without releasing blocks nobody for longer
    than its -Hours.

.PARAMETER SubscriptionId
    The shared test subscription.

.PARAMETER Holder
    Who holds it: letters, digits, dot, dash and underscore (for example lab-cycle-12345).

.PARAMETER Hours
    How long an acquired hold lasts before it counts as expired.

.PARAMETER TagReader
    Returns the subscription's tags as a hashtable. Injected by the tests; the default reads Azure.

.PARAMETER TagWriter
    Merges ($Tags hashtable) or deletes ($Delete name) a subscription tag. Injected by the tests.

.EXAMPLE
    .\tools\Set-LabTenantHold.ps1 -SubscriptionId <id> -Holder lab-cycle-42 -Action Acquire

.NOTES
    Project: SkyCraft
#>

#Requires -Version 7.0

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateScript({ $parsed = [guid]::Empty; [guid]::TryParse($_, [ref]$parsed) })]
    [string]$SubscriptionId,

    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[A-Za-z0-9._-]{1,64}$')]
    [string]$Holder,

    [Parameter(Mandatory = $true)]
    [ValidateSet('Acquire', 'Release', 'Show')]
    [string]$Action,

    [Parameter()]
    [ValidateRange(1, 24)]
    [int]$Hours = 4,

    [Parameter()]
    [scriptblock]$TagReader = { param($Scope) $tags = (Get-AzTag -ResourceId $Scope -ErrorAction Stop).Properties.TagsProperty; if ($tags) { $tags } else { @{} } },

    [Parameter()]
    [scriptblock]$TagWriter = {
        param($Scope, [hashtable]$Tags, [string]$Delete)
        if ($Delete) { $null = Update-AzTag -ResourceId $Scope -Tag @{ $Delete = '' } -Operation Delete -ErrorAction Stop }
        else { $null = Update-AzTag -ResourceId $Scope -Tag $Tags -Operation Merge -ErrorAction Stop }
    }
)

$ErrorActionPreference = 'Stop'
$tagName = 'SkyCraftHold'
$scope = "/subscriptions/$SubscriptionId"
$now = [datetime]::UtcNow

$current = [string](& $TagReader $scope)[$tagName]
$currentHolder = $null
$expired = $true
if ($current -match '^(?<holder>\S+) until (?<until>\S+)$') {
    $currentHolder = $Matches.holder
    $until = [datetime]::MinValue
    # An end time that does not parse counts as not expired: someone wrote it by hand, so ask, do not take it.
    $expired = [datetime]::TryParse($Matches.until, [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::AdjustToUniversal -bor [Globalization.DateTimeStyles]::AssumeUniversal, [ref]$until) -and $until -lt $now
}
elseif ($current) {
    $currentHolder = $current
    $expired = $false
}

$heldByOther = $current -and -not $expired -and $currentHolder -ne $Holder

switch ($Action) {
    'Show' {
        if ($current) { Write-Host "$tagName = $current$(if ($expired) { ' (expired)' })" } else { Write-Host "No $tagName tag: the subscription is free." }
        exit 0
    }
    'Acquire' {
        if ($heldByOther) {
            Write-Host "[HELD] $tagName = $current. Not taken; nothing changed." -ForegroundColor Yellow
            $Host.SetShouldExit(3)
            exit 3
        }
        $value = "$Holder until $($now.AddHours($Hours).ToString('yyyy-MM-ddTHH:mm:ssZ'))"
        & $TagWriter $scope @{ $tagName = $value } $null
        Write-Host "[HOLD] $tagName = $value" -ForegroundColor Green
        exit 0
    }
    'Release' {
        if (-not $current) { Write-Host "No $tagName tag; nothing to release."; exit 0 }
        if ($currentHolder -ne $Holder) {
            Write-Host "[HELD] $tagName = $current belongs to another holder; left alone." -ForegroundColor Yellow
            $Host.SetShouldExit(3)
            exit 3
        }
        & $TagWriter $scope $null $tagName
        Write-Host "[FREE] removed $tagName ($current)" -ForegroundColor Green
        exit 0
    }
}
