@{
    # Allowlist of tools/Test-LabCost.ps1 (#528). An entry that matches nothing fails the gate, so
    # pricing a type or fixing an expansion means deleting its entry. A lab with an allowlisted unknown
    # row still passes, and the check says it is not a clean pass.
    Unpriced = @(
        @{ Type = 'Microsoft.Network/loadBalancers'; Reason = 'The retail prices API has no Sweden Central meter for a Standard load balancer (read 2026-11-30; Lab 2.3 recorded the same on 2026-10-23), so the price file has none. Labs 2.3 and 3.1 state the Global reference rate instead.' }
        @{ Type = 'Microsoft.Network/dnsZones'; Reason = 'Billed per zone and month in the DNS billing region Zone 1 with the unit 1, which LabCostEstimate.psm1 does not convert to a month; the template location is global. About 0.44 EUR a zone (Lab 2.3).' }
        @{ Type = 'Microsoft.Network/privateDnsZones'; Reason = 'Same as dnsZones: per zone and month, unit 1, billing region Zone 1.' }
        @{ Type = 'Microsoft.KeyVault/vaults'; Reason = 'A Standard vault is billed per 10,000 operations, with no fixed fee.' }
        @{ Type = 'Microsoft.ContainerInstance/containerGroups'; Reason = 'Billed per vCPU and per GB of memory while it runs, two meters for one resource; the estimate prices one meter per resource.' }
        @{ Type = 'Microsoft.App/managedEnvironments'; Reason = 'A Consumption environment has no fixed fee; its apps bill by usage.' }
        @{ Type = 'Microsoft.App/containerApps'; Reason = 'Billed per vCPU, memory and request with a monthly free grant, no fixed fee.' }
        @{ Type = 'Microsoft.Storage/storageAccounts'; Reason = 'No fixed fee: billed per GB stored and per operation (Lab 4.1 says the same).' }
        @{ Type = 'Microsoft.OperationalInsights/workspaces'; Reason = 'Pay-as-you-go (PerGB2018): billed per GB ingested and retained, no fixed fee.' }
        @{ Type = 'Microsoft.Insights/actionGroups'; Reason = 'Billed per notification sent, no fixed fee.' }
        @{ Type = 'Microsoft.Insights/metricAlerts'; Reason = 'Billed per monitored time series and month; the price file holds no alert meter yet.' }
        @{ Type = 'Microsoft.Insights/scheduledQueryRules'; Reason = 'Billed per rule and month by evaluation frequency; the price file holds no alert meter yet.' }
        @{ Type = 'Microsoft.RecoveryServices/vaults'; Reason = 'No fixed vault fee: billed per protected instance and backup storage, which the template does not create.' }
        @{ Type = 'Microsoft.DataProtection/backupVaults'; Reason = 'No fixed vault fee: billed per protected instance and backup storage.' }
        @{ Type = 'Microsoft.AlertsManagement/actionRules'; Reason = 'Alert processing rule: not in the price file, and not checked whether it carries a charge.' }
    )
    Unexpanded = @(
        @{ Lab = '2.2'; Reason = 'PSRule cannot evaluate the reference() of the production spoke deployment when that network does not exist (parProdSpokeExists); tools/bicep-security-baseline.psd1 lists the same file as Unanalysable.' }
    )
}
