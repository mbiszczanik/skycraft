@{
    # Allowlist of tools/Test-LabCost.ps1 (#528). An entry that matches nothing fails the gate, so
    # pricing a type or fixing an expansion means deleting its entry. MonthlyPerResource (EUR, per
    # resource) counts a fixed fee in the lab total; NoFixedFee = $true counts the type as zero. An
    # entry with neither stays unknown: the lab still passes, and the check says it is not a clean pass.
    # Fees read from the Azure retail prices API in EUR on 2026-12-06, the alert fees on 2026-12-27.
    Unpriced = @(
        @{ Type = 'Microsoft.Network/loadBalancers'; MonthlyPerResource = 16.64; Reason = 'The retail prices API has no Sweden Central meter for a Standard load balancer, so the price file has none. Fee: the Global meter "Included LB Rules and Outbound Rules", 0.0228 EUR an hour times 730; rules beyond the included five are not counted.' }
        @{ Type = 'Microsoft.Network/dnsZones'; MonthlyPerResource = 0.46; Reason = 'Billed per zone and month in the DNS billing region Zone 1 with the unit 1, which LabCostEstimate.psm1 does not convert to a month. Fee: first 25 zones, per zone and month; queries are not counted.' }
        @{ Type = 'Microsoft.Network/privateDnsZones'; MonthlyPerResource = 0.46; Reason = 'Same as dnsZones: per zone and month, unit 1, billing region Zone 1; queries are not counted.' }
        @{ Type = 'Microsoft.KeyVault/vaults'; NoFixedFee = $true; Reason = 'A Standard vault is billed per 10,000 operations, with no fixed fee.' }
        @{ Type = 'Microsoft.App/managedEnvironments'; NoFixedFee = $true; Reason = 'A Consumption environment has no fixed fee; its apps bill by usage.' }
        @{ Type = 'Microsoft.App/containerApps'; NoFixedFee = $true; Reason = 'Billed per vCPU, memory and request with a monthly free grant, no fixed fee.' }
        @{ Type = 'Microsoft.Storage/storageAccounts'; NoFixedFee = $true; Reason = 'No fixed fee: billed per GB stored and per operation (Lab 4.1 says the same).' }
        @{ Type = 'Microsoft.OperationalInsights/workspaces'; NoFixedFee = $true; Reason = 'Pay-as-you-go (PerGB2018): billed per GB ingested and retained, no fixed fee.' }
        @{ Type = 'Microsoft.Insights/actionGroups'; NoFixedFee = $true; Reason = 'Billed per notification sent, no fixed fee.' }
        @{ Type = 'Microsoft.Insights/metricAlerts'; MonthlyPerResource = 0.09; Reason = 'Billed per monitored time series and month whatever the frequency; the price file has no alert meter because Sweden Central has none. Fee: the Global meter "Alerts Metric Monitored", 0.0912 EUR for one series, which is what Lab 5.1 monitors; the first ten series of a subscription are free, so this is the upper end.' }
        @{ Type = 'Microsoft.Insights/scheduledQueryRules'; MonthlyPerResource = 1.37; Reason = 'Billed per rule and month by evaluation frequency, first time series included. Fee: the Global meter "Alerts System Log Monitored at 5 Minute Frequency", 1.3673 EUR, the frequency of the Lab 5.1 rule; a rule with another frequency needs another fee (1 minute is 2.73 EUR).' }
        @{ Type = 'Microsoft.RecoveryServices/vaults'; NoFixedFee = $true; Reason = 'No fixed vault fee: billed per protected instance and backup storage, which the template does not create.' }
        @{ Type = 'Microsoft.DataProtection/backupVaults'; NoFixedFee = $true; Reason = 'No fixed vault fee: billed per protected instance and backup storage.' }
        @{ Type = 'Microsoft.AlertsManagement/actionRules'; NoFixedFee = $true; Reason = 'Alert processing rule: neither the retail prices API (Azure Monitor, Sweden Central and Global) nor the Azure Monitor pricing page lists a charge for it; the notifications of its action group are billed as sent.' }
    )
    Unexpanded = @()
}
