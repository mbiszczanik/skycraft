@{
    # Allowlist of tools/Test-LabCost.ps1 (#528). An entry that matches nothing fails the gate, so
    # pricing a type or fixing an expansion means deleting its entry. MonthlyPerResource (EUR, per
    # resource) counts a fixed fee in the lab total; NoFixedFee = $true counts the type as zero. An
    # entry with neither stays unknown: the lab still passes, and the check says it is not a clean pass.
    # Fees read from the Azure retail prices API in EUR on 2026-12-06.
    Unpriced = @(
        @{ Type = 'Microsoft.Network/loadBalancers'; MonthlyPerResource = 16.64; Reason = 'The retail prices API has no Sweden Central meter for a Standard load balancer, so the price file has none. Fee: the Global meter "Included LB Rules and Outbound Rules", 0.0228 EUR an hour times 730; rules beyond the included five are not counted.' }
        @{ Type = 'Microsoft.Network/dnsZones'; MonthlyPerResource = 0.46; Reason = 'Billed per zone and month in the DNS billing region Zone 1 with the unit 1, which LabCostEstimate.psm1 does not convert to a month. Fee: first 25 zones, per zone and month; queries are not counted.' }
        @{ Type = 'Microsoft.Network/privateDnsZones'; MonthlyPerResource = 0.46; Reason = 'Same as dnsZones: per zone and month, unit 1, billing region Zone 1; queries are not counted.' }
        @{ Type = 'Microsoft.KeyVault/vaults'; NoFixedFee = $true; Reason = 'A Standard vault is billed per 10,000 operations, with no fixed fee.' }
        @{ Type = 'Microsoft.ContainerInstance/containerGroups'; Reason = 'Billed per vCPU and per GB of memory while it runs, two meters for one resource; the estimate prices one meter per resource.' }
        @{ Type = 'Microsoft.App/managedEnvironments'; NoFixedFee = $true; Reason = 'A Consumption environment has no fixed fee; its apps bill by usage.' }
        @{ Type = 'Microsoft.App/containerApps'; NoFixedFee = $true; Reason = 'Billed per vCPU, memory and request with a monthly free grant, no fixed fee.' }
        @{ Type = 'Microsoft.Storage/storageAccounts'; NoFixedFee = $true; Reason = 'No fixed fee: billed per GB stored and per operation (Lab 4.1 says the same).' }
        @{ Type = 'Microsoft.OperationalInsights/workspaces'; NoFixedFee = $true; Reason = 'Pay-as-you-go (PerGB2018): billed per GB ingested and retained, no fixed fee.' }
        @{ Type = 'Microsoft.Insights/actionGroups'; NoFixedFee = $true; Reason = 'Billed per notification sent, no fixed fee.' }
        @{ Type = 'Microsoft.Insights/metricAlerts'; Reason = 'Billed per monitored time series and month; the price file holds no alert meter yet.' }
        @{ Type = 'Microsoft.Insights/scheduledQueryRules'; Reason = 'Billed per rule and month by evaluation frequency; the price file holds no alert meter yet.' }
        @{ Type = 'Microsoft.RecoveryServices/vaults'; NoFixedFee = $true; Reason = 'No fixed vault fee: billed per protected instance and backup storage, which the template does not create.' }
        @{ Type = 'Microsoft.DataProtection/backupVaults'; NoFixedFee = $true; Reason = 'No fixed vault fee: billed per protected instance and backup storage.' }
        @{ Type = 'Microsoft.AlertsManagement/actionRules'; Reason = 'Alert processing rule: not in the price file, and not checked whether it carries a charge.' }
    )
    Unexpanded = @(
        @{ Lab = '2.2'; Reason = 'PSRule cannot evaluate the reference() of the production spoke deployment when that network does not exist (parProdSpokeExists); tools/bicep-security-baseline.psd1 lists the same file as Unanalysable.' }
    )
}
