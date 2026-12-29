/*=====================================================
SUMMARY: Capstone Part 2 (optional) - AzerothCore server on the dev VMs
DESCRIPTION: Limits the two game ports of Lab 2.2's dev security groups to one address, then runs a setup script on each Lab 3.2 dev VM through a managed Run Command: database and world server on the world VM, login server on the auth VM. A script that fails, fails the deployment.
EXAMPLE: .\scripts\Deploy-Bicep.ps1 -AllowedIpAddress <your public IPv4 address>
AUTHOR/S: Marcin Biszczanik
VERSION: 1.0.0
DEPLOYMENT: .\scripts\Deploy-Bicep.ps1
======================================================*/

targetScope = 'resourceGroup'

/*******************
*    Parameters    *
*******************/

@description('Azure region of the dev VMs')
param parLocation string = 'swedencentral'

@description('The only public IPv4 address that may reach the game ports from the internet')
@minLength(7)
@maxLength(15)
param parAllowedIpAddress string

@description('Password of the database user of the login server. Deploy-Bicep.ps1 makes a new one for each deployment.')
@minLength(32)
@secure()
param parLoginDbPassword string

@description('Resource owner tag value')
@minLength(1)
param parOwner string = 'mbiszczanik'

/*******************
*    Variables     *
*******************/

var varNamePrefix = 'dev-skycraft-swc'
var varCommonTags = {
  Project: 'SkyCraft'
  Environment: 'Development'
  CostCenter: 'MSDN'
  Owner: parOwner
}

// The rules of Lab 2.2 with another source address. Everything else must stay as Lab 2.2 declares it.
var varGameRules = [
  {
    nsg: '${varNamePrefix}-auth-nsg'
    name: 'Allow-Auth-GamePort'
    description: 'Allow game authentication traffic (port 3724)'
    port: '3724'
  }
  {
    nsg: '${varNamePrefix}-world-nsg'
    name: 'Allow-World-GamePort'
    description: 'Allow world server connections (port 8085)'
    port: '8085'
  }
]

/*******************
*     Existing     *
*******************/

resource resAuthVm 'Microsoft.Compute/virtualMachines@2024-07-01' existing = {
  name: '${varNamePrefix}-auth-vm'
}

resource resWorldVm 'Microsoft.Compute/virtualMachines@2024-07-01' existing = {
  name: '${varNamePrefix}-world-vm'
}

resource resAuthNic 'Microsoft.Network/networkInterfaces@2023-11-01' existing = {
  name: '${varNamePrefix}-auth-nic'
}

resource resWorldNic 'Microsoft.Network/networkInterfaces@2023-11-01' existing = {
  name: '${varNamePrefix}-world-nic'
}

resource resLbPip 'Microsoft.Network/publicIPAddresses@2023-11-01' existing = {
  name: '${varNamePrefix}-lb-pip'
}

/*******************
*    Resources     *
*******************/

resource resGameRules 'Microsoft.Network/networkSecurityGroups/securityRules@2023-11-01' = [for rule in varGameRules: {
  name: '${rule.nsg}/${rule.name}'
  properties: {
    description: rule.description
    protocol: 'Tcp'
    sourcePortRange: '*'
    destinationPortRange: rule.port
    sourceAddressPrefix: '${parAllowedIpAddress}/32'
    destinationAddressPrefix: '*'
    access: 'Allow'
    priority: 110
    direction: 'Inbound'
  }
}]

resource resWorldSetup 'Microsoft.Compute/virtualMachines/runCommands@2024-07-01' = {
  parent: resWorldVm
  name: 'azerothcore-world'
  location: parLocation
  tags: varCommonTags
  properties: {
    source: {
      script: loadTextContent('../scripts/setup-world.sh')
    }
    parameters: [
      { name: 'COMPOSE_B64', value: loadFileAsBase64('../scripts/compose.world.yml') }
      { name: 'WORLD_IP', value: resWorldNic.properties.ipConfigurations[0].properties.privateIPAddress }
      { name: 'AUTH_IP', value: resAuthNic.properties.ipConfigurations[0].properties.privateIPAddress }
      { name: 'PUBLIC_IP', value: resLbPip.properties.ipAddress }
    ]
    protectedParameters: [
      { name: 'LOGIN_PASSWORD', value: parLoginDbPassword }
    ]
    timeoutInSeconds: 5400
    treatFailureAsDeploymentFailure: true
  }
  // The ports are limited before anything listens on them.
  dependsOn: [resGameRules]
}

resource resAuthSetup 'Microsoft.Compute/virtualMachines/runCommands@2024-07-01' = {
  parent: resAuthVm
  name: 'azerothcore-auth'
  location: parLocation
  tags: varCommonTags
  properties: {
    source: {
      script: loadTextContent('../scripts/setup-auth.sh')
    }
    parameters: [
      { name: 'COMPOSE_B64', value: loadFileAsBase64('../scripts/compose.auth.yml') }
      { name: 'WORLD_IP', value: resWorldNic.properties.ipConfigurations[0].properties.privateIPAddress }
    ]
    protectedParameters: [
      { name: 'LOGIN_PASSWORD', value: parLoginDbPassword }
    ]
    timeoutInSeconds: 1800
    treatFailureAsDeploymentFailure: true
  }
  // The login server needs the database user that the world setup makes.
  dependsOn: [resWorldSetup]
}

/******************
*     Outputs     *
******************/

output outServerAddress string = resLbPip.properties.ipAddress
