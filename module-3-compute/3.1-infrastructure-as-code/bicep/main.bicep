/*=====================================================
SUMMARY: Lab 3.1 - Infrastructure as Code Orchestrator
DESCRIPTION: Orchestrates SkyCraft Lab 3.1 (resource groups, hub and dev VNets, NSGs, public IP, load balancer) with hand-written local modules - writing them is this lab's learning objective (docs/bicep-standards.md section 8.2). A VNet, the dev load balancer or its public IP that already exists is referenced, not redeployed (see parHubVnetExists, parDevLbPipExists).
EXAMPLE: .\scripts\Deploy-Bicep.ps1 -Environment dev (selects parameters/dev.bicepparam; the template builds dev only, so the script stops on -Environment prod, #275)
AUTHOR/S: Marcin Biszczanik
VERSION: 1.4.0
DEPLOYMENT: .\scripts\Deploy-Bicep.ps1
======================================================*/

targetScope = 'subscription'

/*******************
*    Parameters    *
*******************/

@description('Azure region for resource deployment')
param parLocation string = 'swedencentral'

@description('Environment selected by the parameter file (the lab builds the dev spoke; prod receives only its resource group)')
@allowed(['dev', 'prod'])
param parEnvironment string

@description('Project name used in resource names (lowercase)')
@minLength(2)
@maxLength(12)
param parProject string = 'skycraft'

@description('Resource owner tag value')
@minLength(1)
param parOwner string = 'mbiszczanik'

@description('Hub VNet address space')
param parHubVnetAddressPrefix string = '10.0.0.0/16'

@description('Dev VNet address space')
param parDevVnetAddressPrefix string = '10.1.0.0/16'

@description('Prod VNet address space (reserved here; the prod spoke is built in Lab 2.1)')
param parProdVnetAddressPrefix string = '10.2.0.0/16'

// A VNet deployment removes the peerings it does not list, and replaces each subnet it does list
// with exactly what it declares (issue #188: redeploying the hub after Lab 2.1 removed hub-to-prod).
// The network module lists every subnet and no peerings, so redeploying the hub or dev VNet after
// Module 2 would remove hub-to-prod, hub-to-dev and dev-to-hub, and on the dev VNet would also swap
// the subnet NSGs and drop the service endpoints Lab 2.2 attached. scripts/Deploy-Bicep.ps1 looks
// each VNet up and sets these flags through the parameter files; a VNet that exists is then only
// referenced.
@description('True when the hub VNet already exists (set by scripts/Deploy-Bicep.ps1 from a lookup). The hub is then referenced, not redeployed, so its peerings survive.')
param parHubVnetExists bool = false

@description('True when the dev VNet already exists (set by scripts/Deploy-Bicep.ps1 from a lookup). The dev VNet is then referenced, not redeployed, so its peering and the Lab 2.2 subnet settings survive.')
param parDevVnetExists bool = false

// Zones and SKU are fixed when a public IP is created, so redeploying the zone-redundant
// declaration over a public IP made without zones (Deploy-Networking.ps1, the portal) fails. The
// load balancer is the one Lab 2.3 builds, and a load balancer deployment replaces the whole
// resource with what it declares, so redeploying this lab's declaration over it would overwrite
// what Lab 2.3 set (issue #263). scripts/Deploy-Bicep.ps1 looks both
// up and sets these flags through the parameter files; one that exists is then left untouched.
@description('True when the dev load balancer public IP already exists (set by scripts/Deploy-Bicep.ps1 from a lookup). It is then left untouched.')
param parDevLbPipExists bool = false

@description('True when the dev load balancer already exists (set by scripts/Deploy-Bicep.ps1 from a lookup). It is then left untouched, so what Lab 2.3 set on it survives.')
param parDevLbExists bool = false

@description('Availability zones of the load balancer public IP. The parameter files leave it empty in the student profile.')
param parPublicIpZones string[] = ['1', '2', '3']

/*******************
*    Variables     *
*******************/

var varLocationShortCode = 'swc' // part of every resource name; stays the same in another region

// Canonical tag set (docs/bicep-standards.md section 5); Environment is added per resource group.
var varCommonTags = {
  Project: 'SkyCraft'
  CostCenter: 'MSDN'
  Owner: parOwner
}
var varTagsPlatform = union(varCommonTags, { Environment: 'Platform' })
var varTagsDev = union(varCommonTags, { Environment: 'Development' })
var varTagsProd = union(varCommonTags, { Environment: 'Production' })

// Resource group and name prefixes
var varPlatformRgName = 'platform-${parProject}-${varLocationShortCode}-rg'
var varDevRgName = 'dev-${parProject}-${varLocationShortCode}-rg'
var varProdRgName = 'prod-${parProject}-${varLocationShortCode}-rg'
var varPlatformPrefix = 'platform-${parProject}-${varLocationShortCode}'
var varDevPrefix = 'dev-${parProject}-${varLocationShortCode}'

// The network module names its VNet '<prefix>-vnet'; the existing references below use the same names.
var varHubVnetName = '${varPlatformPrefix}-vnet'
var varDevVnetName = '${varDevPrefix}-vnet'

// The load balancer module names its load balancer '<prefix>-lb'; the existing reference uses the same name.
var varDevLbPipName = '${varDevPrefix}-lb-pip'
var varDevLbName = '${varDevPrefix}-lb'

/*******************
*    Resources     *
*******************/

// Resource groups are raw resources here on purpose: Lab 3.1 teaches what a module contains.
resource resPlatformRg 'Microsoft.Resources/resourceGroups@2023-07-01' = {
  name: varPlatformRgName
  location: parLocation
  tags: varTagsPlatform
}

resource resDevRg 'Microsoft.Resources/resourceGroups@2023-07-01' = {
  name: varDevRgName
  location: parLocation
  tags: varTagsDev
}

resource resProdRg 'Microsoft.Resources/resourceGroups@2023-07-01' = {
  name: varProdRgName
  location: parLocation
  tags: varTagsProd
}

// The VNets by name, whether this deployment creates them or they already stand. Only their IDs
// are read (for the outputs), and an ID needs no lookup, so this works on a first deployment too.
resource resHubVnet 'Microsoft.Network/virtualNetworks@2023-11-01' existing = {
  name: varHubVnetName
  scope: resPlatformRg
}

resource resDevVnet 'Microsoft.Network/virtualNetworks@2023-11-01' existing = {
  name: varDevVnetName
  scope: resDevRg
}

// The dev load balancer and its public IP by name, on the same terms: created below only when
// missing (see parDevLbPipExists), read here for the load balancer's frontend and the outputs.
resource resDevLbPip 'Microsoft.Network/publicIPAddresses@2023-11-01' existing = {
  name: varDevLbPipName
  scope: resDevRg
}

resource resDevLb 'Microsoft.Network/loadBalancers@2023-11-01' existing = {
  name: varDevLbName
  scope: resDevRg
}

/*******************
*     Modules      *
*******************/

// Network security groups (dev environment)
module modDevAuthNsg 'modules/nsg.bicep' = {
  name: 'devAuthNsgDeployment'
  scope: resDevRg
  params: {
    parNsgName: 'auth-nsg'
    parLocation: parLocation
    parTags: varTagsDev
    parSecurityRules: [
      {
        name: 'AllowBastionSSH'
        protocol: 'Tcp'
        sourcePortRange: '*'
        destinationPortRange: '22'
        sourceAddressPrefix: '10.0.0.0/26'
        destinationAddressPrefix: '*'
        access: 'Allow'
        priority: 100
        direction: 'Inbound'
      }
      {
        name: 'AllowAuthPort'
        protocol: 'Tcp'
        sourcePortRange: '*'
        destinationPortRange: '3724'
        sourceAddressPrefix: '*'
        destinationAddressPrefix: '*'
        access: 'Allow'
        priority: 110
        direction: 'Inbound'
      }
    ]
  }
}

module modDevWorldNsg 'modules/nsg.bicep' = {
  name: 'devWorldNsgDeployment'
  scope: resDevRg
  params: {
    parNsgName: 'world-nsg'
    parLocation: parLocation
    parTags: varTagsDev
    parSecurityRules: [
      {
        name: 'AllowBastionSSH'
        protocol: 'Tcp'
        sourcePortRange: '*'
        destinationPortRange: '22'
        sourceAddressPrefix: '10.0.0.0/26'
        destinationAddressPrefix: '*'
        access: 'Allow'
        priority: 100
        direction: 'Inbound'
      }
      {
        name: 'AllowWorldPort'
        protocol: 'Tcp'
        sourcePortRange: '*'
        destinationPortRange: '8085'
        sourceAddressPrefix: '*'
        destinationAddressPrefix: '*'
        access: 'Allow'
        priority: 110
        direction: 'Inbound'
      }
    ]
  }
}

// Virtual networks - deployed only when they do not exist yet (see parHubVnetExists)
module modHubVnet 'modules/network.bicep' = if (!parHubVnetExists) {
  name: 'hubVnetDeployment'
  scope: resPlatformRg
  params: {
    parNamePrefix: varPlatformPrefix
    parLocation: parLocation
    parVnetAddressPrefix: parHubVnetAddressPrefix
    // Same subnet layout as the Lab 2.1 hub. Only used when this lab creates the hub: after
    // Module 2 the hub exists and is referenced instead, because redeploying it would remove
    // the peerings Lab 2.1 created.
    parSubnets: [
      {
        name: 'AzureBastionSubnet'
        addressPrefix: '10.0.0.0/26'
      }
      {
        name: 'GatewaySubnet'
        addressPrefix: '10.0.1.0/27'
      }
    ]
    parTags: varTagsPlatform
  }
}

module modDevVnet 'modules/network.bicep' = if (!parDevVnetExists) {
  name: 'devVnetDeployment'
  scope: resDevRg
  params: {
    parNamePrefix: varDevPrefix
    parLocation: parLocation
    parVnetAddressPrefix: parDevVnetAddressPrefix
    parSubnets: [
      {
        name: 'AuthSubnet'
        addressPrefix: '10.1.1.0/24'
        nsgId: modDevAuthNsg.outputs.outNsgId
      }
      {
        name: 'WorldSubnet'
        addressPrefix: '10.1.2.0/24'
        nsgId: modDevWorldNsg.outputs.outNsgId
      }
      {
        name: 'DatabaseSubnet'
        addressPrefix: '10.1.3.0/24'
      }
      {
        // Same layout as Lab 2.1's dev VNet, so a dev VNet this lab creates still has the
        // App Service delegated subnet that Lab 3.4 integrates with.
        name: 'AppServiceSubnet'
        addressPrefix: '10.1.4.0/24'
        delegation: 'Microsoft.Web/serverFarms'
      }
    ]
    parTags: varTagsDev
  }
}

// Public IP address - deployed only when it does not exist yet (see parDevLbPipExists)
module modDevLbPublicIp 'modules/publicip.bicep' = if (!parDevLbPipExists) {
  name: 'devLbPublicIpDeployment'
  scope: resDevRg
  params: {
    parPublicIpName: varDevLbPipName
    parLocation: parLocation
    parSku: 'Standard'
    parAllocationMethod: 'Static'
    parAvailabilityZones: parPublicIpZones
    parTags: varTagsDev
  }
}

// Load balancer - deployed only when it does not exist yet (see parDevLbExists). The frontend
// takes the public IP by name, whether this deployment creates it or it already stands.
module modDevLoadBalancer 'modules/loadbalancer.bicep' = if (!parDevLbExists) {
  name: 'devLoadBalancerDeployment'
  scope: resDevRg
  params: {
    parNamePrefix: varDevPrefix
    parLocation: parLocation
    parPublicIpId: resDevLbPip.id
    parBackendPools: [
      { name: '${varDevPrefix}-lb-be-world' }
      { name: '${varDevPrefix}-lb-be-auth' }
      { name: '${varDevPrefix}-lb-be-outbound' }
    ]
    parHealthProbes: [
      {
        name: '${varDevPrefix}-lb-probe-world'
        protocol: 'Tcp'
        port: 8085
        intervalInSeconds: 15
        numberOfProbes: 2
        probeThreshold: 1
      }
      {
        name: '${varDevPrefix}-lb-probe-auth'
        protocol: 'Tcp'
        port: 3724
        intervalInSeconds: 15
        numberOfProbes: 2
        probeThreshold: 1
      }
    ]
    parLbRules: [
      {
        name: '${varDevPrefix}-lb-rule-world'
        protocol: 'Tcp'
        frontendPort: 8085
        backendPort: 8085
        backendPoolName: '${varDevPrefix}-lb-be-world'
        probeName: '${varDevPrefix}-lb-probe-world'
      }
      {
        name: '${varDevPrefix}-lb-rule-auth'
        protocol: 'Tcp'
        frontendPort: 3724
        backendPort: 3724
        backendPoolName: '${varDevPrefix}-lb-be-auth'
        probeName: '${varDevPrefix}-lb-probe-auth'
      }
    ]
    // One outbound rule for the egress pool, as in Lab 2.3: the VMs' only path to the internet
    // from private subnets. A frontend IP takes one outbound rule (protocol All), so Lab 3.2 puts
    // every VM NIC into '-be-outbound' besides its role pool. 8,000 of the frontend's 63,992 ports
    // per instance admit 7 instances; Module 3 puts 2 VMs there.
    parOutboundRules: [
      {
        name: '${varDevPrefix}-lb-outbound'
        backendPoolName: '${varDevPrefix}-lb-be-outbound'
        protocol: 'All'
        allocatedOutboundPorts: 8000
        idleTimeoutInMinutes: 4
        enableTcpReset: true
      }
    ]
    parTags: varTagsDev
  }
  // Genuine sequencing no symbolic reference expresses (docs/bicep-standards.md section 6.5): the
  // public IP ID is built by name, so ARM would not otherwise wait for a public IP this
  // deployment creates.
  dependsOn: [
    modDevLbPublicIp
  ]
}

/******************
*     Outputs     *
******************/

output outPlatformResourceGroupName string = resPlatformRg.name
output outDevResourceGroupName string = resDevRg.name
output outProdResourceGroupName string = resProdRg.name

output outHubVnetId string = resHubVnet.id
output outDevVnetId string = resDevVnet.id
output outHubVnetDeployed bool = !parHubVnetExists
output outDevVnetDeployed bool = !parDevVnetExists

output outDevLoadBalancerId string = resDevLb.id
output outDevLoadBalancerPublicIp string = resDevLbPip.properties.ipAddress
output outDevLbPublicIpDeployed bool = !parDevLbPipExists
output outDevLoadBalancerDeployed bool = !parDevLbExists

// Configuration echo (also keeps the parameter-file-only inputs referenced; no-unused-params is an error)
output outConfigProdVnetPrefix string = parProdVnetAddressPrefix
output outConfigEnvironment string = parEnvironment
