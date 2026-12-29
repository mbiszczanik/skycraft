# Lab 3.1: Automate Deployment Using ARM/Bicep (3 hours)

## 🎯 Learning Objectives

By completing this lab, you will:

- Understand Infrastructure as Code (IaC) concepts and benefits
- Interpret and analyze Azure Resource Manager (ARM) templates
- Read and understand Bicep syntax and structure
- Modify existing ARM templates to customize for specific requirements
- Parameterize Bicep files for reusability (VM sizes, regions, environments)
- Deploy Azure resources using ARM templates and Bicep files
- Export existing deployments as ARM templates
- Convert ARM templates to Bicep files using bicep decompile
- Create a complete Bicep template for AzerothCore infrastructure
- Implement Bicep modules for modular, maintainable infrastructure code

---

## 🏗️ Architecture Overview

You'll create Infrastructure as Code templates to automate SkyCraft deployment:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/lab-3.1-architecture.dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/lab-3.1-architecture.svg">
  <img src="images/lab-3.1-architecture.svg" width="100%" alt="Lab 3.1 architecture: Bicep deployment pipeline">
</picture>

---

## 📋 Real-World Scenario

**Situation**: Your SkyCraft infrastructure has grown complex with 3 VNets, multiple subnets, NSGs, load balancers, and will soon have dozens of VMs. Deploying everything manually through Azure Portal is:

- **Time-consuming**: Takes 2-3 hours per environment
- **Error-prone**: Easy to misconfigure subnet addresses or NSG rules
- **Not repeatable**: Can't easily recreate dev/prod environments
- **Difficult to version**: No way to track infrastructure changes over time
- **Hard to audit**: Can't review changes before deployment

**Your Task**: Implement Infrastructure as Code using Bicep to:

- Codify your entire infrastructure in version-controlled templates
- Deploy complete environments in 15 minutes instead of 3 hours
- Ensure consistency between dev and prod environments
- Enable infrastructure code reviews (like application code)
- Support disaster recovery with one-command redeployment
- Parameterize templates for multiple regions and environments

**Business Impact**:

- 90% reduction in deployment time
- Zero configuration drift between environments
- Infrastructure changes tracked in Git history
- Ability to preview changes before deployment (what-if)

---

## ⏱️ Estimated Time: 3 hours

- **Section 1**: Understanding Infrastructure as Code (15 min)
- **Section 2**: Export and analyze existing ARM templates (25 min)
- **Section 3**: Introduction to Bicep syntax (20 min)
- **Section 4**: Convert ARM templates to Bicep (20 min)
- **Section 5**: Create parameterized Bicep modules (30 min)
- **Section 6**: Build complete infrastructure Bicep template (40 min)
- **Section 7**: Deploy and validate Bicep templates (30 min)

---

## ✅ Prerequisites

Before starting this lab:

- [ ] Lab 1.2 (RBAC): `tools/lab-cycle-manifest.psd1` builds it before this lab. `Deploy-Bicep.ps1` creates the three resource groups itself, so a missing Lab 1.2 does not stop the deployment
- [ ] Completed Module 2 (Virtual Networking) - Section 2 exports the ARM templates of the VNets, NSGs and load balancers Module 2 created, so they should exist for that exercise
- [ ] Nothing has to pre-exist for the **deployment** itself: `scripts/Deploy-Bicep.ps1` deploys `bicep/main.bicep` at subscription scope, and the template creates the three resource groups, the NSGs, the hub and dev VNets and the dev load balancer (`tools/lab-cycle-manifest.psd1` lists this lab as depending on 1.2 only). Re-running it after Module 2 does not redeploy the hub or dev VNet: the script looks both up first, and a VNet that already exists is only referenced, because redeploying it would remove the peerings Lab 2.1 created (and, on the dev VNet, the NSGs and service endpoints Lab 2.2 attached). The dev load balancer and its public IP are looked up the same way and left alone when they exist: a public IP's zones cannot change, and the load balancer is the one Lab 2.3 built. The what-if then shows none of them as a change.
- [ ] PowerShell 7+ and the `Az` module (Az.Accounts, Az.Resources, Az.Network, Az.Monitor) - `scripts/Deploy-Bicep.ps1` deploys with Az PowerShell; cleanup uses Az.Monitor to remove diagnostic settings
- [ ] Bicep CLI on `PATH` (standalone install, e.g. `winget install -e --id Microsoft.Bicep`; verify with `bicep --version`) - the copy `az bicep install` adds is not visible to Az PowerShell
- [ ] Azure CLI 2.50.0 or later - optional, only for the `az bicep build` / `decompile` exercises
- [ ] Visual Studio Code installed (recommended)
- [ ] VS Code extensions: Bicep, Azure Account
- [ ] Git installed (for version control best practices)
- [ ] Contributor or Owner role at subscription level

---

## 📖 Section 1: Understanding Infrastructure as Code (15 minutes)

### What is Infrastructure as Code (IaC)?

**Infrastructure as Code (IaC)** is the practice of managing infrastructure through code instead of manual processes.

**Traditional Approach** (ClickOps):

```
1. Login to Azure Portal
2. Click "Create resource"
3. Fill out 20+ form fields
4. Click "Create" and wait
5. Repeat 50 times for complete infrastructure
6. Document steps in Word document
7. Hope you remember everything next time
```

**IaC Approach**:

```bicep
// network.bicep
resource vnet 'Microsoft.Network/virtualNetworks@2023-05-01' = {
  name: 'dev-skycraft-swc-vnet'
  location: 'swedencentral'
  properties: {
    addressSpace: { addressPrefixes: ['10.1.0.0/16'] }
  }
}

// Deploy: New-AzResourceGroupDeployment -ResourceGroupName <name> -TemplateFile network.bicep
```

### IaC Benefits

| Benefit               | Description                     | SkyCraft Example                    |
| --------------------- | ------------------------------- | ----------------------------------- |
| **Repeatability**     | Deploy identical environments   | Dev and prod match exactly          |
| **Version Control**   | Track changes with Git          | See who changed what and when       |
| **Documentation**     | Code documents itself           | Template shows actual configuration |
| **Collaboration**     | Code reviews for infrastructure | Team reviews before deployment      |
| **Speed**             | Deploy in minutes, not hours    | 3-hour manual → 15-min automated    |
| **Testing**           | Validate before deployment      | what-if shows changes before apply  |
| **Disaster Recovery** | Redeploy entire infrastructure  | One command restores everything     |

### ARM Templates vs Bicep

**ARM Templates** (JSON):

```json
{
  "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#",
  "contentVersion": "1.0.0.0",
  "parameters": {
    "vnetName": {
      "type": "string",
      "defaultValue": "dev-skycraft-swc-vnet"
    }
  },
  "resources": [
    {
      "type": "Microsoft.Network/virtualNetworks",
      "apiVersion": "2023-05-01",
      "name": "[parameters('vnetName')]",
      "location": "[resourceGroup().location]",
      "properties": {
        "addressSpace": {
          "addressPrefixes": ["10.1.0.0/16"]
        }
      }
    }
  ]
}
```

**Bicep** (Domain-Specific Language):

```bicep
param vnetName string = 'dev-skycraft-swc-vnet'

resource vnet 'Microsoft.Network/virtualNetworks@2023-05-01' = {
  name: vnetName
  location: resourceGroup().location
  properties: {
    addressSpace: { addressPrefixes: ['10.1.0.0/16'] }
  }
}
```

**Comparison**:

| Feature                      | ARM Template (JSON)        | Bicep                                |
| ---------------------------- | -------------------------- | ------------------------------------ |
| **Syntax**                   | Verbose JSON               | Concise, readable                    |
| **Lines of code**            | ~30 for VNet               | ~8 for VNet                          |
| **Learning curve**           | Steep (JSON functions)     | Gentle (declarative)                 |
| **Type safety**              | Limited                    | Strong typing                        |
| **Modules**                  | Nested templates (complex) | Native module support                |
| **Tooling**                  | Basic                      | Excellent (IntelliSense, validation) |
| **Microsoft recommendation** | Legacy                     | **Preferred**                        |

**Bottom Line**: Bicep is the modern way to write Azure IaC. ARM JSON is still used internally but rarely written by hand.

### Bicep Workflow

```
1. Write Bicep code (.bicep files)
   ↓
2. Bicep CLI transpiles to ARM JSON
   ↓
3. ARM template sent to Azure Resource Manager
   ↓
4. Azure deploys resources
```

Bicep is a **transparent abstraction** over ARM - everything possible in ARM is possible in Bicep.

---

## 📖 Section 2: Export and Analyze Existing ARM Templates (25 minutes)

### Step 3.1.1: Export Resource Group as ARM Template

Let's export your existing dev environment to see what ARM looks like:

1. In the **Azure Portal**, search for **Resource groups** and open `dev-skycraft-swc-rg`
2. In the left menu, expand **Automation** (it is collapsed when the page opens) and click **Export template**
3. Wait for Azure to generate the template: about 30-40 seconds for the Module 2 resources in this group

![Export ARM Template](images/step-3.1.1.png)

**What You See**:

- Three tabs: **ARM template**, **Bicep** and **Terraform**. The Portal exports Bicep directly as well; this section works with the **ARM template** tab, and Step 3.1.8 converts it to Bicep with the Bicep CLI.
- A toolbar with **Download**, **Copy** and **Deploy**
- On the **ARM template** tab, an **Include parameters** check box and two sub-tabs: **Template**, the complete ARM JSON (often 500-2000+ lines), and **Parameters**, the parameter values

> [!WARNING]
> Do not click **Deploy**. It opens a custom deployment of the exported template; completing it
> redeploys the group's resources as exported and can overwrite what Module 2 set on them since.
> This lab deploys only with `.\scripts\Deploy-Bicep.ps1` (Section 7).

4. Stay on the ARM template tab and leave **Include parameters** ticked (tick it if it is not)
5. On the **Template** sub-tab, click **Download**. The browser saves `template.json` (the ARM
   template), not a ZIP file. On the **Parameters** sub-tab, **Download** saves `parameters.json`
   (the parameter values); this lab does not need it.

**Az PowerShell alternative**: `.\scripts\Export-ARM.ps1 -OutputFile template.json` exports the
same group with `Export-AzResourceGroup`. It writes a single template file and no
`parameters.json`. Bicep has no counterpart: a Bicep file declares resources, it does not read
them back.

**Expected Result**: The export page shows the ARM template of `dev-skycraft-swc-rg`, and `template.json` is on your computer.

### Step 3.1.2: Analyze Exported ARM Template Structure

6. Open `template.json` in VS Code

**ARM Template Structure**:

```json
{
  "$schema": "...",                    // Schema version
  "contentVersion": "1.0.0.0",        // Your version
  "parameters": {                      // Input parameters
    "vnetName": { "type": "string" }
  },
  "variables": {                       // Computed values
    "subnetName": "[concat(parameters('vnetName'), '-subnet')]"
  },
  "resources": [                       // Resources to deploy
    {
      "type": "Microsoft.Network/virtualNetworks",
      "apiVersion": "2023-05-01",
      "name": "[parameters('vnetName')]",
      "location": "[resourceGroup().location]",
      "properties": { ... }
    }
  ],
  "outputs": {                         // Return values
    "vnetId": {
      "type": "string",
      "value": "[resourceId('Microsoft.Network/virtualNetworks', parameters('vnetName'))]"
    }
  }
}
```

### Step 3.1.3: Identify Key ARM Template Components

**Example from your exported template**:

```json
{
  "type": "Microsoft.Network/virtualNetworks",
  "apiVersion": "2023-05-01",
  "name": "dev-skycraft-swc-vnet",
  "location": "swedencentral",
  "tags": {
    "Project": "SkyCraft",
    "Environment": "Development"
  },
  "properties": {
    "addressSpace": {
      "addressPrefixes": ["10.1.0.0/16"]
    },
    "subnets": [
      {
        "name": "AuthSubnet",
        "properties": {
          "addressPrefix": "10.1.1.0/24"
        }
      }
    ]
  },
  "dependsOn": []
}
```

**Component Breakdown**:

| Field        | Purpose                  | Example Value                     |
| ------------ | ------------------------ | --------------------------------- |
| `type`       | Azure resource type      | Microsoft.Network/virtualNetworks |
| `apiVersion` | API version to use       | 2023-05-01                        |
| `name`       | Resource name            | dev-skycraft-swc-vnet             |
| `location`   | Azure region             | swedencentral                     |
| `tags`       | Metadata tags            | Project, Environment              |
| `properties` | Resource-specific config | addressSpace, subnets             |
| `dependsOn`  | Deployment dependencies  | Other resource IDs                |

### Step 3.1.4: Understand ARM Template Functions

ARM templates use **functions** for dynamic values:

| Function             | Purpose                 | Example                                                   |
| -------------------- | ----------------------- | --------------------------------------------------------- |
| `parameters('name')` | Get parameter value     | `parameters('vmSize')`                                    |
| `variables('name')`  | Get variable value      | `variables('subnetId')`                                   |
| `resourceId(...)`    | Generate resource ID    | `resourceId('Microsoft.Network/virtualNetworks', 'vnet')` |
| `reference(...)`     | Get resource properties | `reference('vnet').addressSpace`                          |
| `concat(...)`        | Concatenate strings     | `concat('dev-', parameters('vmName'))`                    |
| `resourceGroup()`    | Get resource group info | `resourceGroup().location`                                |
| `subscription()`     | Get subscription info   | `subscription().subscriptionId`                           |

**Example Usage**:

```json
"name": "[concat(parameters('environment'), '-skycraft-swc-vnet')]",
"location": "[resourceGroup().location]",
"dependsOn": [
  "[resourceId('Microsoft.Network/networkSecurityGroups', variables('nsgName'))]"
]
```

---

## 📖 Section 3: Introduction to Bicep Syntax (20 minutes)

### Step 3.1.5: Install Bicep Tools (If you don't have one yet)

1. **Install Bicep CLI**:

```bash
# Install Bicep via Azure CLI
az bicep install

# Verify installation
az bicep version
# Expected output: Bicep CLI version 0.39 (or later)
```

2. **Install VS Code Extension**:
   - Open VS Code
   - Go to Extensions (Ctrl+Shift+X)
   - Search for "Bicep"
   - Install **Bicep** extension by Microsoft
   - Reload VS Code

**Benefits of VS Code Bicep extension**:

- IntelliSense (autocomplete for resource types)
- Syntax highlighting
- Real-time validation (red squiggly lines for errors)
- Inline documentation
- Resource snippets (type `resource` and press Tab)

> **Another region**: the templates in this guide name `swedencentral` and `northeurope`. If your subscription does not allow them, put your own regions into every `@allowed` list and every `location` default you copy.

### Step 3.1.6: Create Your First Bicep File

3. Create new file: `first-resource.bicep`

```bicep
// Basic Bicep syntax demonstration

// Parameters - inputs to the template
param location string = 'swedencentral'
param storageAccountName string

// Variables - computed values
var storageAccountSku = 'Standard_LRS'
var tags = {
  Project: 'SkyCraft'
  Environment: 'Development'
  CostCenter: 'MSDN'
  Owner: 'mbiszczanik'
}

// Resource declaration
resource storageAccount 'Microsoft.Storage/storageAccounts@2023-01-01' = {
  name: storageAccountName
  location: location
  tags: tags
  sku: {
    name: storageAccountSku
  }
  kind: 'StorageV2'
  properties: {
    accessTier: 'Hot'
    supportsHttpsTrafficOnly: true
    minimumTlsVersion: 'TLS1_2'
  }
}

// Output - return values
output storageAccountId string = storageAccount.id
output primaryEndpoint string = storageAccount.properties.primaryEndpoints.blob
```

### Bicep Syntax Fundamentals

**1. Parameters** (Inputs):

```bicep
// String parameter with default
param vmSize string = 'Standard_B2ls_v2'

// String parameter without default (required)
param adminUsername string

// Integer parameter with validation
@minValue(1)
@maxValue(100)
param instanceCount int = 2

// Allowed values (enum-like)
@allowed([
  'swedencentral'
  'northeurope'
])
param location string = 'swedencentral'

// Secure parameters (for passwords)
@secure()
param adminPassword string
```

**2. Variables** (Computed Values):

```bicep
// Simple variable
var resourceGroupName = 'dev-skycraft-swc-rg'

// Interpolated string
var vnetName = '${environment}-skycraft-swc-vnet'

// Object variable
var tags = {
  Project: 'SkyCraft'
  Environment: environment
  CostCenter: 'MSDN'
}

// Array variable
var subnets = [
  { name: 'AuthSubnet', addressPrefix: '10.1.1.0/24' }
  { name: 'WorldSubnet', addressPrefix: '10.1.2.0/24' }
]
```

**3. Resources** (Infrastructure):

```bicep
// Resource with symbolic name 'vnet'
resource vnet 'Microsoft.Network/virtualNetworks@2023-05-01' = {
  name: 'dev-skycraft-swc-vnet'
  location: location
  properties: {
    addressSpace: {
      addressPrefixes: ['10.1.0.0/16']
    }
  }
}

// Reference another resource
resource subnet 'Microsoft.Network/virtualNetworks/subnets@2023-05-01' = {
  parent: vnet                    // Parent relationship
  name: 'AuthSubnet'
  properties: {
    addressPrefix: '10.1.1.0/24'
    defaultOutboundAccess: false  // Private subnet, as the portal creates it
  }
}
```

**4. Outputs** (Return Values):

```bicep
output vnetId string = vnet.id
output vnetName string = vnet.name
output authSubnetId string = subnet.id
```

### Step 3.1.7: Bicep vs ARM Side-by-Side Comparison

**ARM Template (JSON)**:

```json
{
  "resources": [
    {
      "type": "Microsoft.Network/networkSecurityGroups",
      "apiVersion": "2023-05-01",
      "name": "[parameters('nsgName')]",
      "location": "[resourceGroup().location]",
      "properties": {
        "securityRules": [
          {
            "name": "AllowSSH",
            "properties": {
              "protocol": "Tcp",
              "sourcePortRange": "*",
              "destinationPortRange": "22",
              "sourceAddressPrefix": "*",
              "destinationAddressPrefix": "*",
              "access": "Allow",
              "priority": 100,
              "direction": "Inbound"
            }
          }
        ]
      }
    }
  ]
}
```

**Bicep Equivalent**:

```bicep
param nsgName string

resource nsg 'Microsoft.Network/networkSecurityGroups@2023-05-01' = {
  name: nsgName
  location: resourceGroup().location
  properties: {
    securityRules: [
      {
        name: 'AllowSSH'
        properties: {
          protocol: 'Tcp'
          sourcePortRange: '*'
          destinationPortRange: '22'
          sourceAddressPrefix: '*'
          destinationAddressPrefix: '*'
          access: 'Allow'
          priority: 100
          direction: 'Inbound'
        }
      }
    ]
  }
}
```

**Key Differences**:

- ✅ No `"type"` field name wrapping in Bicep
- ✅ No `[parameters()]` function - just `nsgName`
- ✅ No commas after properties (newlines sufficient)
- ✅ Cleaner, more readable syntax

---

## 📖 Section 4: Convert ARM Templates to Bicep (20 minutes)

### Step 3.1.8: Decompile ARM Template to Bicep

Bicep CLI can automatically convert ARM JSON to Bicep. The Portal's **Bicep** tab (Step 3.1.1)
gives a similar file without the CLI; decompiling also works for templates that do not come from
the Portal, such as one saved from a deployment's history. Compare the two results if you like.

1. Open a terminal in the folder where the browser saved `template.json`, usually your Downloads
   folder:

```bash
cd ~/Downloads
```

2. **Decompile ARM to Bicep**:

```bash
az bicep decompile --file template.json
```

**Expected Output**: the command writes `template.bicep` and exits with code 1. After the
best-effort warning it lists errors and warnings in the generated file. On `dev-skycraft-swc-rg`
after Labs 1.2 to 2.3 and 4.1 to 4.4 (29 resources) a run printed 52 errors and 30 warnings; your
counts depend on what is deployed. The errors look like this:

```text
WARNING: Decompilation is a best-effort process, as there is no guaranteed mapping from ARM JSON to Bicep Template or Bicep Parameters.
template.bicep(56,13) : Error BCP080: The expression is involved in a cycle ("networkSecurityGroups_dev_skycraft_swc_auth_nsg_name_Allow_SSH_From_Bastion" -> "networkSecurityGroups_dev_skycraft_swc_auth_nsg_name_resource").
template.bicep(323,16) : Error BCP079: This expression is referencing its own declaration, which is not allowed.
template.bicep(460,5) : Error BCP062: The referenced declaration with name "loadBalancers_dev_skycraft_swc_lb_name_resource" is not valid.
```

The errors are expected, and the file is still written. The decompiler declares every subnet,
security rule, peering and backend pool twice: as a resource of its own, and inside its parent
with an `id:` line that points at that resource, so each refers to the other (`BCP080`, then
`BCP062` for everything that references them). It does the same with an interpolated id,
`id: '${<resource>.id}/...'`, for the delegated subnet's delegation and for the load balancer's
frontend, rules, probes and outbound rule (`BCP079`, and one more cycle on the virtual network).
Deleting only the `id: <resource>.id` lines is not enough: `az bicep build` still reports errors.

3. **Make the file compile** (optional, to see how a clean build looks): delete every line that
   is only an `id:` pointing at a resource declared in the same file, in both forms, and compile
   the result. The file is for reading, not for deploying:

```powershell
Get-Content template.bicep |
  Where-Object { $_ -notmatch '^\s+id: (\w+\.id|''\$\{\w+\.id\}/.*'')\s*$' } |
  Set-Content template.clean.bicep -Encoding utf8
az bicep build --file template.clean.bicep --outfile template.clean.json
```

**Expected Output**: the first command removes 39 lines (26 of the first form, 13 of the second)
and the build exits with code 0: 0 errors, 44 warnings (`BCP081`: the Bicep CLI has no type
information for some resource types). Do not try to make this file deployable: read it in
Step 3.1.9, and Section 5 writes clean modules instead.

4. **Review generated Bicep file**:

```bash
code template.bicep
```

### Step 3.1.9: Analyze Decompiled Bicep

**What you'll see** (example excerpt):

```bicep
// WARNING: Decompiled Bicep may have issues
// Review carefully and test before using

param virtualNetworks_dev_skycraft_swc_vnet_name string = 'dev-skycraft-swc-vnet'
param networkSecurityGroups_auth_nsg_name string = 'auth-nsg'

resource virtualNetworks_dev_skycraft_swc_vnet 'Microsoft.Network/virtualNetworks@2023-05-01' = {
  name: virtualNetworks_dev_skycraft_swc_vnet_name
  location: 'swedencentral'
  tags: {
    Project: 'SkyCraft'
    Environment: 'Development'
    CostCenter: 'MSDN'
  }
  properties: {
    addressSpace: {
      addressPrefixes: [
        '10.1.0.0/16'
      ]
    }
    subnets: [
      {
        name: 'AuthSubnet'
        properties: {
          addressPrefix: '10.1.1.0/24'
          networkSecurityGroup: {
            id: networkSecurityGroups_auth_nsg.id
          }
          defaultOutboundAccess: false
        }
      }
    ]
  }
}

resource networkSecurityGroups_auth_nsg 'Microsoft.Network/networkSecurityGroups@2023-05-01' = {
  name: networkSecurityGroups_auth_nsg_name
  location: 'swedencentral'
  properties: {
    securityRules: [
      // ... rules
    ]
  }
}
```

**Common Decompilation Issues**:

| Issue                     | Why It Happens                     | Fix                             |
| ------------------------- | ---------------------------------- | ------------------------------- |
| Long parameter names      | Auto-generated from resource names | Rename to shorter names         |
| No parameter descriptions | Not in ARM template                | Add `@description()` decorators |
| Hardcoded values          | Values were hardcoded in ARM       | Extract to parameters           |
| No modules                | ARM uses nested templates          | Refactor to Bicep modules       |
| Repetitive code           | Copy-paste in original             | Create loops with `for`         |

### Step 3.1.10: Clean Up and Improve Decompiled Bicep

**Before** (Decompiled):

```bicep
param virtualNetworks_dev_skycraft_swc_vnet_name string = 'dev-skycraft-swc-vnet'
param location string = 'swedencentral'

resource virtualNetworks_dev_skycraft_swc_vnet 'Microsoft.Network/virtualNetworks@2023-05-01' = {
  name: virtualNetworks_dev_skycraft_swc_vnet_name
  location: location
  properties: {
    addressSpace: {
      addressPrefixes: ['10.1.0.0/16']
    }
  }
}
```

**After** (Cleaned):

```bicep
@description('Name of the virtual network')
param vnetName string = 'dev-skycraft-swc-vnet'

@description('Azure region for deployment')
@allowed(['swedencentral', 'northeurope'])
param location string = 'swedencentral'

@description('Virtual network address space')
param vnetAddressPrefix string = '10.1.0.0/16'

resource vnet 'Microsoft.Network/virtualNetworks@2023-05-01' = {
  name: vnetName
  location: location
  properties: {
    addressSpace: {
      addressPrefixes: [vnetAddressPrefix]
    }
  }
}

output vnetId string = vnet.id
```

**Improvements**:

- ✅ Descriptive parameter names
- ✅ `@description()` decorators for documentation
- ✅ `@allowed()` for validation
- ✅ Parameterized address prefix
- ✅ Added output for reusability

---

## 📖 Section 5: Create Parameterized Bicep Modules (30 minutes)

### Step 3.1.11: Create Network Module

Modules enable code reuse and organization. Create `modules/network.bicep`:

```bicep
// modules/network.bicep
// Reusable network module for SkyCraft infrastructure

@description('Name prefix for network resources')
param namePrefix string

@description('Azure region for deployment')
param location string = resourceGroup().location

@description('Environment name (dev, prod)')
@allowed(['dev', 'prod', 'platform'])
param environment string

@description('VNet address space')
param vnetAddressPrefix string

@description('Subnet configurations')
param subnets array

@description('Resource tags')
param tags object = {
  Project: 'SkyCraft'
  Environment: environment
  CostCenter: 'MSDN'
  Owner: 'mbiszczanik'
}

// Virtual Network
resource vnet 'Microsoft.Network/virtualNetworks@2023-05-01' = {
  name: '${namePrefix}-vnet'
  location: location
  tags: tags
  properties: {
    addressSpace: {
      addressPrefixes: [vnetAddressPrefix]
    }
    subnets: [for subnet in subnets: {
      name: subnet.name
      properties: {
        addressPrefix: subnet.addressPrefix
        networkSecurityGroup: contains(subnet, 'nsgId') ? {
          id: subnet.nsgId
        } : null
        // Private subnet, as the portal and Lab 2.1 create it: no default outbound access.
        // The VMs reach the internet through the load balancer's outbound rule.
        defaultOutboundAccess: false
        // Optional delegation, e.g. Microsoft.Web/serverFarms for App Service VNet integration
        delegations: contains(subnet, 'delegation') ? [
          {
            name: subnet.delegation
            properties: {
              serviceName: subnet.delegation
            }
          }
        ] : []
      }
    }]
  }
}

// Outputs
output vnetId string = vnet.id
output vnetName string = vnet.name
output subnets array = [for (subnet, i) in subnets: {
  name: subnet.name
  id: vnet.properties.subnets[i].id
}]
```

### Step 3.1.12: Create Network Security Group Module

Create `modules/nsg.bicep`:

```bicep
// modules/nsg.bicep
// Network Security Group module with configurable rules

@description('Name of the Network Security Group')
param nsgName string

@description('Azure region for deployment')
param location string = resourceGroup().location

@description('Security rules configuration')
param securityRules array = []

@description('Resource tags')
param tags object

// Network Security Group
resource nsg 'Microsoft.Network/networkSecurityGroups@2023-05-01' = {
  name: nsgName
  location: location
  tags: tags
  properties: {
    securityRules: [for rule in securityRules: {
      name: rule.name
      properties: {
        protocol: rule.protocol
        sourcePortRange: rule.sourcePortRange
        destinationPortRange: rule.destinationPortRange
        sourceAddressPrefix: contains(rule, 'sourceAddressPrefix') ? rule.sourceAddressPrefix : '*'
        destinationAddressPrefix: contains(rule, 'destinationAddressPrefix') ? rule.destinationAddressPrefix : '*'
        access: rule.access
        priority: rule.priority
        direction: rule.direction
      }
    }]
  }
}

// Outputs
output nsgId string = nsg.id
output nsgName string = nsg.name
```

### Step 3.1.13: Create Load Balancer Module

Create `modules/loadbalancer.bicep`:

```bicep
// modules/loadbalancer.bicep
// Azure Load Balancer module for high availability

@description('Name prefix for load balancer resources')
param namePrefix string

@description('Azure region for deployment')
param location string = resourceGroup().location

@description('Public IP address resource ID')
param publicIpId string

@description('Backend pool configurations')
param backendPools array

@description('Health probe configurations')
param healthProbes array

@description('Load balancing rule configurations')
param lbRules array

@description('Name of the backend pool the outbound rule gives internet access (must exist in backendPools)')
param outboundPoolName string

@description('SNAT ports per instance for the outbound rule (a multiple of 8)')
@minValue(8)
@maxValue(63992)
param outboundPortsPerInstance int = 8000

@description('Resource tags')
param tags object

// Load Balancer
resource loadBalancer 'Microsoft.Network/loadBalancers@2023-05-01' = {
  name: '${namePrefix}-lb'
  location: location
  tags: tags
  sku: {
    name: 'Standard'
    tier: 'Regional'
  }
  properties: {
    frontendIPConfigurations: [
      {
        name: '${namePrefix}-lb-frontend'
        properties: {
          publicIPAddress: {
            id: publicIpId
          }
        }
      }
    ]
    backendAddressPools: [for pool in backendPools: {
      name: pool.name
    }]
    probes: [for probe in healthProbes: {
      name: probe.name
      properties: {
        protocol: probe.protocol
        port: probe.port
        intervalInSeconds: probe.intervalInSeconds
        numberOfProbes: probe.numberOfProbes
        probeThreshold: probe.probeThreshold
      }
    }]
    loadBalancingRules: [for (rule, i) in lbRules: {
      name: rule.name
      properties: {
        frontendIPConfiguration: {
          id: resourceId('Microsoft.Network/loadBalancers/frontendIPConfigurations', '${namePrefix}-lb', '${namePrefix}-lb-frontend')
        }
        backendAddressPool: {
          id: resourceId('Microsoft.Network/loadBalancers/backendAddressPools', '${namePrefix}-lb', rule.backendPoolName)
        }
        probe: {
          id: resourceId('Microsoft.Network/loadBalancers/probes', '${namePrefix}-lb', rule.probeName)
        }
        protocol: rule.protocol
        frontendPort: rule.frontendPort
        backendPort: rule.backendPort
        enableFloatingIP: false
        idleTimeoutInMinutes: 4
        enableTcpReset: true  // As Lab 2.3 sets it on both rules
        loadDistribution: 'Default'
        // Required once an outbound rule uses this frontend IP: egress comes from that rule
        disableOutboundSnat: true
      }
    }]
    // One outbound rule per frontend IP (a second one with an overlapping protocol is refused),
    // so every VM that needs the internet joins the one egress pool it serves
    outboundRules: [
      {
        name: '${namePrefix}-lb-outbound'
        properties: {
          frontendIPConfigurations: [
            {
              id: resourceId('Microsoft.Network/loadBalancers/frontendIPConfigurations', '${namePrefix}-lb', '${namePrefix}-lb-frontend')
            }
          ]
          backendAddressPool: {
            id: resourceId('Microsoft.Network/loadBalancers/backendAddressPools', '${namePrefix}-lb', outboundPoolName)
          }
          protocol: 'All'
          allocatedOutboundPorts: outboundPortsPerInstance
          enableTcpReset: true
          idleTimeoutInMinutes: 4
        }
      }
    ]
  }
}

// Outputs
output loadBalancerId string = loadBalancer.id
output loadBalancerName string = loadBalancer.name
output backendPoolIds array = [for (pool, i) in backendPools: {
  name: pool.name
  id: loadBalancer.properties.backendAddressPools[i].id
}]
```

### Step 3.1.14: Create Parameter Files

**Bicep Parameter File** (`.bicepparam`) is the modern way to provide parameters:

Create `dev.bicepparam`:

```bicep
using './main.bicep'

// Global parameters
param location = 'swedencentral'
param environment = 'dev'
param project = 'skycraft'
param owner = 'mbiszczanik'

// Network parameters
param hubVnetAddressPrefix = '10.0.0.0/16'
param devVnetAddressPrefix = '10.1.0.0/16'

// VM parameters (for future use)
param vmAdminUsername = 'azureuser'
param vmSize = 'Standard_B2ls_v2'
```

Create `prod.bicepparam`:

```bicep
using './main.bicep'

param location = 'swedencentral'
param environment = 'prod'
param project = 'skycraft'
param owner = 'mbiszczanik'

param hubVnetAddressPrefix = '10.0.0.0/16'
param prodVnetAddressPrefix = '10.2.0.0/16'

// Production uses larger VMs
param vmSize = 'Standard_D2s_v6'
```

---

## 📖 Section 6: Build Complete Infrastructure Bicep Template (40 minutes)

### Step 3.1.15: Create Main Bicep Template

Create `main.bicep` as the orchestrator that references modules:

```bicep
// main.bicep
// Main template for SkyCraft Azure infrastructure deployment
// Deploys VNets, NSGs, Load Balancers, and supporting resources

targetScope = 'subscription'

// ============================================================================
// PARAMETERS
// ============================================================================

@description('Azure region for resource deployment')
@allowed(['swedencentral', 'northeurope'])
param location string = 'swedencentral'

@description('Environment name')
@allowed(['dev', 'prod'])
param environment string

@description('Project name for resource naming')
param project string = 'skycraft'

@description('Resource owner tag value')
param owner string = 'mbiszczanik'

@description('Hub VNet address space')
param hubVnetAddressPrefix string = '10.0.0.0/16'

@description('Dev VNet address space')
param devVnetAddressPrefix string = '10.1.0.0/16'

@description('Prod VNet address space')
param prodVnetAddressPrefix string = '10.2.0.0/16'

@description('Admin username for VMs')
param vmAdminUsername string = 'azureuser'

@description('VM size for compute resources')
param vmSize string = 'Standard_B2ls_v2'

@description('SSH public key for VM authentication')
@secure()
param sshPublicKey string

// ============================================================================
// VARIABLES
// ============================================================================

var locationShortCode = 'swc'  // Sweden Central
var tags = {
  Project: 'SkyCraft'
  CostCenter: 'MSDN'
  Owner: owner
}

// Resource group names
var platformRgName = 'platform-${project}-${locationShortCode}-rg'
var devRgName = 'dev-${project}-${locationShortCode}-rg'
var prodRgName = 'prod-${project}-${locationShortCode}-rg'

// ============================================================================
// RESOURCE GROUPS
// ============================================================================

resource platformRg 'Microsoft.Resources/resourceGroups@2023-07-01' = {
  name: platformRgName
  location: location
  tags: union(tags, {
    Environment: 'Platform'
  })
}

resource devRg 'Microsoft.Resources/resourceGroups@2023-07-01' = {
  name: devRgName
  location: location
  tags: union(tags, {
    Environment: 'Development'
  })
}

resource prodRg 'Microsoft.Resources/resourceGroups@2023-07-01' = {
  name: prodRgName
  location: location
  tags: union(tags, {
    Environment: 'Production'
  })
}

// ============================================================================
// NETWORK SECURITY GROUPS (Dev Environment)
// ============================================================================

module devAuthNsg 'modules/nsg.bicep' = {
  name: 'devAuthNsgDeployment'
  scope: devRg
  params: {
    nsgName: 'auth-nsg'
    location: location
    tags: union(tags, { Environment: 'Development', Purpose: 'AuthServers' })
    securityRules: [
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

module devWorldNsg 'modules/nsg.bicep' = {
  name: 'devWorldNsgDeployment'
  scope: devRg
  params: {
    nsgName: 'world-nsg'
    location: location
    tags: union(tags, { Environment: 'Development', Purpose: 'WorldServers' })
    securityRules: [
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

// ============================================================================
// VIRTUAL NETWORKS
// ============================================================================

module hubVnet 'modules/network.bicep' = {
  name: 'hubVnetDeployment'
  scope: platformRg
  params: {
    namePrefix: 'platform-${project}-${locationShortCode}'
    location: location
    environment: 'platform'
    vnetAddressPrefix: hubVnetAddressPrefix
    subnets: [
      {
        name: 'AzureBastionSubnet'
        addressPrefix: '10.0.0.0/26'
      }
      {
        name: 'GatewaySubnet'
        addressPrefix: '10.0.1.0/27'
      }
    ]
    tags: union(tags, { Environment: 'Platform', Purpose: 'HubNetwork' })
  }
}

module devVnet 'modules/network.bicep' = {
  name: 'devVnetDeployment'
  scope: devRg
  dependsOn: [
    devAuthNsg
    devWorldNsg
  ]
  params: {
    namePrefix: 'dev-${project}-${locationShortCode}'
    location: location
    environment: 'dev'
    vnetAddressPrefix: devVnetAddressPrefix
    subnets: [
      {
        name: 'AuthSubnet'
        addressPrefix: '10.1.1.0/24'
        nsgId: devAuthNsg.outputs.nsgId
      }
      {
        name: 'WorldSubnet'
        addressPrefix: '10.1.2.0/24'
        nsgId: devWorldNsg.outputs.nsgId
      }
      {
        name: 'DatabaseSubnet'
        addressPrefix: '10.1.3.0/24'
      }
      {
        name: 'AppServiceSubnet'
        addressPrefix: '10.1.4.0/24'
        delegation: 'Microsoft.Web/serverFarms' // Lab 3.4's VNet integration needs it
      }
    ]
    tags: union(tags, { Environment: 'Development' })
  }
}

// ============================================================================
// PUBLIC IP ADDRESSES
// ============================================================================

module devLbPublicIp 'modules/publicip.bicep' = {
  name: 'devLbPublicIpDeployment'
  scope: devRg
  params: {
    publicIpName: 'dev-${project}-${locationShortCode}-lb-pip'
    location: location
    sku: 'Standard'
    allocationMethod: 'Static'
    tags: union(tags, { Environment: 'Development', Purpose: 'LoadBalancer' })
  }
}

// ============================================================================
// LOAD BALANCERS
// ============================================================================

module devLoadBalancer 'modules/loadbalancer.bicep' = {
  name: 'devLoadBalancerDeployment'
  scope: devRg
  dependsOn: [
    devLbPublicIp
  ]
  params: {
    namePrefix: 'dev-${project}-${locationShortCode}'
    location: location
    publicIpId: devLbPublicIp.outputs.publicIpId
    backendPools: [
      { name: 'dev-${project}-${locationShortCode}-lb-be-world' }
      { name: 'dev-${project}-${locationShortCode}-lb-be-auth' }
      { name: 'dev-${project}-${locationShortCode}-lb-be-outbound' } // egress pool; Lab 3.2 adds every VM
    ]
    healthProbes: [
      {
        name: 'dev-${project}-${locationShortCode}-lb-probe-world'
        protocol: 'Tcp'
        port: 8085
        intervalInSeconds: 15
        numberOfProbes: 2
        probeThreshold: 1
      }
      {
        name: 'dev-${project}-${locationShortCode}-lb-probe-auth'
        protocol: 'Tcp'
        port: 3724
        intervalInSeconds: 15
        numberOfProbes: 2
        probeThreshold: 1
      }
    ]
    lbRules: [
      {
        name: 'dev-${project}-${locationShortCode}-lb-rule-world'
        protocol: 'Tcp'
        frontendPort: 8085
        backendPort: 8085
        backendPoolName: 'dev-${project}-${locationShortCode}-lb-be-world'
        probeName: 'dev-${project}-${locationShortCode}-lb-probe-world'
      }
      {
        name: 'dev-${project}-${locationShortCode}-lb-rule-auth'
        protocol: 'Tcp'
        frontendPort: 3724
        backendPort: 3724
        backendPoolName: 'dev-${project}-${locationShortCode}-lb-be-auth'
        probeName: 'dev-${project}-${locationShortCode}-lb-probe-auth'
      }
    ]
    outboundPoolName: 'dev-${project}-${locationShortCode}-lb-be-outbound'
    tags: union(tags, { Environment: 'Development' })
  }
}

// ============================================================================
// OUTPUTS
// ============================================================================

output platformResourceGroupName string = platformRg.name
output devResourceGroupName string = devRg.name
output prodResourceGroupName string = prodRg.name

output hubVnetId string = hubVnet.outputs.vnetId
output devVnetId string = devVnet.outputs.vnetId

output devLoadBalancerId string = devLoadBalancer.outputs.loadBalancerId
output devLoadBalancerPublicIp string = devLbPublicIp.outputs.ipAddress
```

> [!NOTE]
> **What the two NSGs allow, and what they do not block.** Both rule arrays above contain only
> **Allow** rules. Every NSG also keeps Azure's default inbound rules, among them
> `AllowVnetInBound` (priority 65000: any port from the virtual network, including peered VNets).
> So `auth-nsg` and `world-nsg` admit their service port from any source and SSH from the Bastion
> subnet, and they still admit any traffic from the other subnets of the VNet: they do **not**
> isolate AuthSubnet and WorldSubnet from each other or from DatabaseSubnet, which (like
> AppServiceSubnet) gets no NSG from this lab. Isolating them needs explicit **Deny** rules, which
> this lab does not add. This is an evaluation of the rules; the lab deploys no VMs to test a
> connection.

### Step 3.1.16: Create Public IP Module

Create `modules/publicip.bicep`:

```bicep
// modules/publicip.bicep
// Public IP address module

@description('Name of the public IP address')
param publicIpName string

@description('Azure region for deployment')
param location string = resourceGroup().location

@description('Public IP SKU')
@allowed(['Basic', 'Standard'])
param sku string = 'Standard'

@description('IP allocation method')
@allowed(['Static', 'Dynamic'])
param allocationMethod string = 'Static'

@description('DNS label (optional)')
param dnsLabel string = ''

@description('Resource tags')
param tags object

// Public IP Address
resource publicIp 'Microsoft.Network/publicIPAddresses@2023-05-01' = {
  name: publicIpName
  location: location
  tags: tags
  sku: {
    name: sku
    tier: 'Regional'
  }
  properties: {
    publicIPAllocationMethod: allocationMethod
    publicIPAddressVersion: 'IPv4'
    dnsSettings: !empty(dnsLabel) ? {
      domainNameLabel: dnsLabel
    } : null
  }
}

// Outputs
output publicIpId string = publicIp.id
output publicIpName string = publicIp.name
output ipAddress string = publicIp.properties.ipAddress
```

---

## 📖 Section 7: Deploy and Validate Bicep Templates (30 minutes)

> [!IMPORTANT]
> The steps in this section are **operational**, not multi-modal teaching: they
> deploy and tear down the lab's own infrastructure. They use Az PowerShell and
> the lab's scripts under `scripts/`, because the az CLI and Az PowerShell can be
> signed in to **different subscriptions** — a raw `az deployment` pasted here can
> silently create resources in the wrong one. See
> [powershell-standards.md](../../docs/powershell-standards.md) §5.
>
> Run everything below from the lab folder
> (`module-3-compute/3.1-infrastructure-as-code`), and confirm your context first:
>
> ```powershell
> (Get-AzContext).Subscription.Name
> ```

### Step 3.1.17: Validate Bicep Template

Before deploying, always validate:

```powershell
# Build Bicep to ARM (checks for syntax errors)
az bicep build --file .\bicep\main.bicep --outfile .\bicep\main.json

# Expected output: "Build succeeded"
# Creates bicep/main.json (ARM template)

# Validate deployment (doesn't actually deploy)
Test-AzSubscriptionDeployment `
  -Location swedencentral `
  -TemplateFile .\bicep\main.bicep `
  -TemplateParameterFile .\bicep\parameters\dev.bicepparam

# Expected output: nothing. Validation errors come back as objects; an empty
# result means the template validated cleanly.
```

> [!WARNING]
> Validate with the parameter file, but deploy only with `.\scripts\Deploy-Bicep.ps1`. Deployed
> directly with `dev.bicepparam` (for example `New-AzSubscriptionDeployment`), the template does
> not know what already exists, so it redeploys the hub and dev VNets and removes the peerings
> Lab 2.1 created, and it redeploys the dev load balancer over the one Lab 2.3 built.

> [!NOTE]
> `az bicep build` is the one az CLI command kept in this section. It is a
> **local compile** — it never contacts your subscription, so it cannot hit the
> wrong one, and `powershell-standards.md` §5 names `az bicep` as an accepted
> exception. `--outfile` is deliberate: `az bicep build --stdout` crashes with a
> `UnicodeEncodeError` on a Windows console that is not UTF-8 as soon as a
> template pulls in an AVM module (see
> [dry-run-harness.md](../../docs/dry-run-harness.md)).

### Step 3.1.18: Preview Changes with What-If

**What-If** shows what will change before deployment:

```powershell
.\scripts\Deploy-Bicep.ps1 -Environment dev -WhatIf
```

The script builds one parameter set and previews it with
`Get-AzSubscriptionDeploymentWhatIfResult` — the same arguments the real
deployment would use, so the preview cannot drift from the deploy.

**Expected Output** on a subscription where nothing from this lab exists yet (both VNets are
created, each with its subnets):

```
Resource changes: 9 to create, 0 to modify, 0 to delete.

+ Microsoft.Resources/resourceGroups
  ~ platform-skycraft-swc-rg [Create]
  ~ dev-skycraft-swc-rg [Create]
  ~ prod-skycraft-swc-rg [Create]

+ Microsoft.Network/virtualNetworks
  ~ platform-skycraft-swc-vnet [Create]
  ~ dev-skycraft-swc-vnet [Create]

+ Microsoft.Network/networkSecurityGroups
  ~ auth-nsg [Create]
  ~ world-nsg [Create]

+ Microsoft.Network/loadBalancers
  ~ dev-skycraft-swc-lb [Create]

+ Microsoft.Network/publicIPAddresses
  ~ dev-skycraft-swc-lb-pip [Create]
```

If you completed Module 2, the output looks different: the script reports that
`platform-skycraft-swc-vnet`, `dev-skycraft-swc-vnet`, `dev-skycraft-swc-lb-pip` and
`dev-skycraft-swc-lb` already exist, so none of them appears in the what-if at all. Only
`auth-nsg` and `world-nsg` are created; the resource groups already exist and show as unchanged
or modified. The summary line then reads, for example (the counts depend on what else stands in
the groups):

```
Resource changes: 2 to create, 3 no change, 25 to ignore.
```

The resources "to ignore" stand in the groups but are not declared by this deployment, such as the
VNets and the load balancer the script left out because they exist; the deployment leaves them alone.

**Color Legend**:

- 🟢 Green (+): Resource will be created
- 🟡 Yellow (~): Resource will be modified
- 🔴 Red (-): Resource will be deleted
- ⚪ White (=): No change

### Step 3.1.19: Deploy Bicep Template

Deploy to Azure:

```powershell
# Deploy to subscription scope
.\scripts\Deploy-Bicep.ps1 -Environment dev
```

Review the `-WhatIf` output from the previous step first — that is your
confirmation gate. The script names the deployment `SkyCraft-dev-<yyyyMMdd-HHmm>`
for you.

**Deployment Process**:

1. The script verifies you have an Az context (`Get-AzContext`)
2. Bicep transpiles to ARM JSON
3. ARM validates template
4. `New-AzSubscriptionDeployment` submits the deployment
5. Creates resource groups
6. Deploys resources in parallel (where possible)
7. Prints each deployment output with its value on success, and exits non-zero on failure

**Expected Duration**: 3-5 minutes for network infrastructure

**Expected Output** at the end, on a subscription where Module 2 built the VNets and the load
balancer (your IP address and subscription ID differ; the `...Deployed` values are `True` for what
this run created):

```
[SUCCESS] Deployment complete: SkyCraft-dev-20260112-2050

Outputs:
  outConfigEnvironment           dev
  outConfigProdVnetPrefix        10.2.0.0/16
  outDevLbPublicIpDeployed       False
  outDevLoadBalancerDeployed     False
  outDevLoadBalancerId           /subscriptions/.../resourceGroups/dev-skycraft-swc-rg/providers/Microsoft.Network/loadBalancers/dev-skycraft-swc-lb
  outDevLoadBalancerPublicIp     20.240.50.10
  outDevResourceGroupName        dev-skycraft-swc-rg
  outDevVnetDeployed             False
  outDevVnetId                   /subscriptions/.../resourceGroups/dev-skycraft-swc-rg/providers/Microsoft.Network/virtualNetworks/dev-skycraft-swc-vnet
  outHubVnetDeployed             False
  outHubVnetId                   /subscriptions/.../resourceGroups/platform-skycraft-swc-rg/providers/Microsoft.Network/virtualNetworks/platform-skycraft-swc-vnet
  outPlatformResourceGroupName   platform-skycraft-swc-rg
  outProdResourceGroupName       prod-skycraft-swc-rg
```

### Step 3.1.20: Monitor Deployment Progress

```powershell
# Watch deployment status
Get-AzSubscriptionDeployment -Name 'SkyCraft-dev-20260112-2050' |
  Select-Object DeploymentName, ProvisioningState, Timestamp

# List all deployments (most recent first)
Get-AzSubscriptionDeployment |
  Sort-Object Timestamp -Descending |
  Select-Object DeploymentName, ProvisioningState, Timestamp -First 10 |
  Format-Table -AutoSize
```

### Step 3.1.21: Verify Deployed Resources

The lab ships a validation script that checks the resource groups, VNets and
subnets (including `AppServiceSubnet` and its delegation to `Microsoft.Web/serverFarms`, which
Lab 3.4 needs), NSGs and their rules, and the load balancers and public IPs in one pass:

```powershell
.\scripts\Test-Lab.ps1 -Environment dev
```

**Expected Result**: the script ends with `Validation Complete. Failures: 0` and exits 0. The
subnet part reads:

```
  - [OK] Subnet 'AuthSubnet' found.
  - [OK] Subnet 'WorldSubnet' found.
  - [OK] Subnet 'DatabaseSubnet' found.
  - [OK] Subnet 'AppServiceSubnet' found, delegated to Microsoft.Web/serverFarms.
```

If `AppServiceSubnet` is reported as not delegated (a dev VNet built in the Portal without
Lab 2.1's **Delegate subnet to a service** setting), open `dev-skycraft-swc-vnet` in the Portal,
under **Settings** (expand it if it is collapsed), click **Subnets**, open `AppServiceSubnet`, set **Delegate subnet to a
service** to `Microsoft.Web/serverFarms` and click **Save**, then run the script again. With Az
PowerShell:

```powershell
$vnet = Get-AzVirtualNetwork -Name dev-skycraft-swc-vnet -ResourceGroupName dev-skycraft-swc-rg
$subnet = Get-AzVirtualNetworkSubnetConfig -Name AppServiceSubnet -VirtualNetwork $vnet
Add-AzDelegation -Name 'Microsoft.Web/serverFarms' -ServiceName 'Microsoft.Web/serverFarms' -Subnet $subnet | Out-Null
$vnet | Set-AzVirtualNetwork | Out-Null
```

Running `.\scripts\Deploy-Bicep.ps1` again does not fix it: the script leaves an existing dev
VNet alone (see Prerequisites), so the template's delegation never reaches it. If `AppServiceSubnet` is
reported as `MISSING`, add it as Lab 2.1 does, with its delegation, then run the script again.

To inspect the same resources by hand:

```powershell
# List resource groups created
Get-AzResourceGroup |
  Where-Object ResourceGroupName -like '*skycraft*' |
  Select-Object ResourceGroupName, Location, ProvisioningState |
  Format-Table -AutoSize

# Expected output:
# ResourceGroupName         Location       ProvisioningState
# ------------------------  -------------  -----------------
# platform-skycraft-swc-rg  swedencentral  Succeeded
# dev-skycraft-swc-rg       swedencentral  Succeeded
# prod-skycraft-swc-rg      swedencentral  Succeeded

# List VNets in dev resource group
Get-AzVirtualNetwork -ResourceGroupName dev-skycraft-swc-rg |
  Select-Object Name,
    @{N = 'AddressSpace'; E = { $_.AddressSpace.AddressPrefixes[0] } },
    @{N = 'Subnets'; E = { $_.Subnets.Count } } |
  Format-Table -AutoSize

# Expected output (AuthSubnet, WorldSubnet, DatabaseSubnet and AppServiceSubnet):
# Name                   AddressSpace  Subnets
# ---------------------  ------------  -------
# dev-skycraft-swc-vnet  10.1.0.0/16   4

# Check the App Service subnet's delegation (Lab 3.4 needs it)
(Get-AzVirtualNetwork -ResourceGroupName dev-skycraft-swc-rg -Name dev-skycraft-swc-vnet).Subnets |
  Where-Object Name -eq 'AppServiceSubnet' |
  Select-Object Name, @{N = 'Delegation'; E = { $_.Delegations.ServiceName } } |
  Format-Table -AutoSize

# Expected output:
# Name              Delegation
# ----------------  -------------------------
# AppServiceSubnet  Microsoft.Web/serverFarms

# Verify load balancer
Get-AzLoadBalancer -ResourceGroupName dev-skycraft-swc-rg |
  Select-Object Name,
    @{N = 'SKU'; E = { $_.Sku.Name } },
    @{N = 'BackendPools'; E = { $_.BackendAddressPools.Count } },
    @{N = 'OutboundRules'; E = { $_.OutboundRules.Count } } |
  Format-Table -AutoSize

# Expected output (pools: -be-world, -be-auth and the egress pool -be-outbound):
# Name                 SKU       BackendPools  OutboundRules
# -------------------  --------  ------------  -------------
# dev-skycraft-swc-lb  Standard  3             1
```

### Step 3.1.22: View Deployment Outputs

The outputs are the `output` lines at the end of `bicep/main.bicep`; their names start with
`out`. `Deploy-Bicep.ps1` printed them with their values at the end of Step 3.1.19; this step
reads the same values back from the deployment record, as another script would.

```powershell
# Get deployment outputs (use the deployment name Deploy-Bicep.ps1 printed)
$outputs = (Get-AzSubscriptionDeployment -Name 'SkyCraft-dev-20260112-2050').Outputs

# List the output names
$outputs.Keys | Sort-Object

# Expected output:
# outConfigEnvironment
# outConfigProdVnetPrefix
# outDevLbPublicIpDeployed
# outDevLoadBalancerDeployed
# outDevLoadBalancerId
# outDevLoadBalancerPublicIp
# outDevResourceGroupName
# outDevVnetDeployed
# outDevVnetId
# outHubVnetDeployed
# outHubVnetId
# outPlatformResourceGroupName
# outProdResourceGroupName

# Read single values
$outputs['outDevLoadBalancerPublicIp'].Value
$outputs['outDevVnetId'].Value

# Expected output (your IP address and subscription ID differ):
# 20.240.50.10
# /subscriptions/.../resourceGroups/dev-skycraft-swc-rg/providers/Microsoft.Network/virtualNetworks/dev-skycraft-swc-vnet
```

The four `...Deployed` outputs say whether this run created the hub VNet, the dev VNet, the dev
load balancer and its public IP (`True`), or found them already in place and left them alone
(`False`).

### Step 3.1.23: Export Updated ARM Template

After deployment, export to compare:

```powershell
# Export resource group as ARM template (wraps Export-AzResourceGroup)
.\scripts\Export-ARM.ps1 -ResourceGroup dev-skycraft-swc-rg -OutputFile deployed-template.json

# Convert to Bicep (local file operation - no subscription touched); it exits 1 with the errors of Step 3.1.8
az bicep decompile --file deployed-template.json

# Compare with your original bicep/main.bicep
```

### Step 3.1.24: Clean Up (Optional)

If you want to test redeployment:

```powershell
# Preview what would be deleted - nothing is removed
.\scripts\Remove-LabResource.ps1 -Environment all -WhatIf

# Delete the Platform, Dev and Prod resource groups (careful!)
.\scripts\Remove-LabResource.ps1 -Environment all

# Redeploy from scratch using Bicep
.\scripts\Deploy-Bicep.ps1 -Environment dev
```

> [!WARNING]
> `Remove-LabResource.ps1` is destructive. It supports `-WhatIf` and `-Confirm`
> ([powershell-standards.md](../../docs/powershell-standards.md) §5) — preview
> first, and pass `-Force` only when you are sure.
>
> Skip this step after Module 2. The three groups hold everything Module 2 built in them: the
> deletion removes the VNet peerings, Lab 2.2's NSGs and Bastion, and Lab 2.3's DNS zones and
> prod load balancer, and the redeploy recreates only this lab's resources.
>
> Lab 1.3's `CanNotDelete` locks are optional (`-ApplyLocks`; Step 1.3.14 removes them). If they
> are on `platform-skycraft-swc-rg` and `prod-skycraft-swc-rg`, the script lifts them for the
> delete and restores them afterwards (issue #372).

---

## 📦 What This Lab Leaves Behind

Lab 3.1 creates a resource only where it is missing. On a subscription where Module 2 is
complete, it adds just `auth-nsg` and `world-nsg` to `dev-skycraft-swc-rg` (free, and not attached
to any subnet: the subnets keep Lab 2.2's NSGs). On a subscription without Module 2 it leaves the
resources below. Leave them in place if you go on to Module 3.

| Left behind | Where | Approximate cost | What it does in later labs |
| --- | --- | --- | --- |
| The three resource groups | Subscription | 0 | Every later lab deploys into them |
| `platform-skycraft-swc-vnet` with `AzureBastionSubnet` and `GatewaySubnet`, **not peered** to the dev VNet | `platform-skycraft-swc-rg` | 0 | Lab 2.1 adds the peerings |
| `dev-skycraft-swc-vnet` with `AuthSubnet`, `WorldSubnet` and `DatabaseSubnet` (private: no default outbound access) | `dev-skycraft-swc-rg` | 0 | Lab 3.2 places its VMs in `AuthSubnet` and `WorldSubnet` |
| `AppServiceSubnet`, delegated to `Microsoft.Web/serverFarms` | `dev-skycraft-swc-vnet` | 0 | Lab 3.4 connects the web app to it |
| `auth-nsg` (TCP 3724 from any source) and `world-nsg` (TCP 8085 from any source), attached to `AuthSubnet` and `WorldSubnet` | `dev-skycraft-swc-rg` | 0 | Filter the traffic to Lab 3.2's VMs |
| `dev-skycraft-swc-lb-pip` (Standard, static) | `dev-skycraft-swc-rg` | about 0.11 EUR a day (3.21 EUR a month, 0.0044 EUR per hour), whether in use or not | The load balancer's frontend address |
| `dev-skycraft-swc-lb` (Standard) with the pools `-be-world`, `-be-auth`, `-be-outbound` and one outbound rule | `dev-skycraft-swc-rg` | Sweden Central rate unknown; Global reference about 0.53 EUR a day (16.06 EUR a month), plus 0.0044 EUR per GB processed | Lab 3.2 adds each VM to its role pool and to the egress pool `-be-outbound`, its only path to the internet |

The prices are the retail prices Labs 2.1 and 2.3 looked up (public IP: 2026-10-22, Sweden
Central; load balancer: 2026-10-23, where the price list showed only a Global meter). Check the
[Azure pricing calculator](https://azure.microsoft.com/pricing/calculator/) for your own. The load
balancer and its public IP cost money while they exist, with or without VMs behind them.

**Access it opens.** On a dev VNet this lab created, `auth-nsg` and `world-nsg` allow the game
ports from any source, so once Lab 3.2's VMs are in the backend pools, ports 3724 and 8085 are
reachable from the internet through the load balancer. Between subnets nothing is blocked: the
NSGs hold only Allow rules and keep the default `AllowVnetInBound` rule (see the note after
Step 3.1.15). On Module 2's VNet the same ports are opened by Lab 2.2's NSGs, and this lab's two
NSGs, attached to no subnet, filter nothing.

**Re-running.** `.\scripts\Deploy-Bicep.ps1` leaves an existing hub VNet, dev VNet, public IP and
load balancer alone. A direct `New-AzSubscriptionDeployment` with `dev.bicepparam` does not: it
redeploys them and removes Module 2's peerings and settings (Step 3.1.17).

---

## ✅ Lab Checklist

Quick verification before proceeding:

### Understanding Infrastructure as Code

- [ ] Understand benefits of IaC (repeatability, version control, speed)
- [ ] Know difference between ARM templates and Bicep
- [ ] Can explain Bicep workflow (Bicep → ARM → Azure)

### ARM Template Analysis

- [ ] Exported existing resource group as ARM template
- [ ] Analyzed ARM template structure (parameters, variables, resources, outputs)
- [ ] Identified ARM template functions (concat, resourceId, reference)

### Bicep Fundamentals

- [ ] Installed Bicep CLI and VS Code extension
- [ ] Created first Bicep file with parameters, variables, resources, outputs
- [ ] Understand Bicep syntax (no brackets, no commas, cleaner than JSON)

### ARM to Bicep Conversion

- [ ] Decompiled ARM template to Bicep using `az bicep decompile`
- [ ] Reviewed and cleaned up decompiled Bicep code
- [ ] Added parameter descriptions and validation decorators

### Bicep Modules

- [ ] Created reusable network module (network.bicep)
- [ ] Created NSG module with configurable rules (nsg.bicep)
- [ ] Created load balancer module (loadbalancer.bicep)
- [ ] Created public IP module (publicip.bicep)
- [ ] Created parameter files (.bicepparam) for dev and prod

### Complete Infrastructure Template

- [ ] Created main.bicep orchestrator template
- [ ] Used targetScope = 'subscription' for multi-resource group deployment
- [ ] Referenced modules with proper parameters
- [ ] Configured resource dependencies with dependsOn
- [ ] Added outputs for important values

### Deployment and Validation

- [ ] Built Bicep to ARM (`az bicep build`)
- [ ] Validated template (`Test-AzSubscriptionDeployment`)
- [ ] Previewed changes with what-if analysis
- [ ] Deployed Bicep template successfully
- [ ] Verified deployed resources in Azure Portal
- [ ] `Test-Lab.ps1` exited 0, including `AppServiceSubnet` delegated to `Microsoft.Web/serverFarms`
- [ ] Retrieved deployment outputs

**For detailed verification**, see [lab-checklist-3.1.md](lab-checklist-3.1.md)

---

## 🎓 Knowledge Check

Test your understanding with these questions:

1. **What are the key benefits of Infrastructure as Code compared to manual deployment?**

   <details>
     <summary>**Click to see the answer**</summary>

   **Answer**: Infrastructure as Code provides multiple critical benefits:

   **1. Repeatability**: Deploy identical environments every time
   - Manual: "What did I click last time?"
   - IaC: `.\scripts\Deploy-Bicep.ps1` always produces the same result

   **2. Version Control**: Track infrastructure changes in Git
   - See who changed what and when
   - Rollback to previous versions
   - Code review infrastructure changes

   **3. Speed**: Deploy in minutes instead of hours
   - Manual: 2-3 hours for complete environment
   - IaC: 10-15 minutes automated

   **4. Documentation**: Code documents itself
   - Templates show exactly what's deployed
   - No separate documentation to maintain

   **5. Testing**: Validate before deployment
   - `what-if` preview shows changes
   - Catch errors before they affect production

   **6. Collaboration**: Team can contribute
   - Multiple people can work on infrastructure
   - Pull requests for infrastructure changes

   **7. Disaster Recovery**: Redeploy entire infrastructure
   - One command restores everything
   - No manual rebuild needed

   **For SkyCraft**: IaC enables rapid environment creation for dev, test, staging, and production.
   </details>

2. **Why is Bicep preferred over ARM templates for new projects?**

   <details>
     <summary>**Click to see the answer**</summary>

   **Answer**: Bicep offers significant advantages over ARM JSON templates:

   | Feature             | ARM Template (JSON)        | Bicep                           |
   | ------------------- | -------------------------- | ------------------------------- |
   | **Readability**     | Verbose, nested JSON       | Clean, declarative syntax       |
   | **Lines of code**   | ~500 for VNet with subnets | ~100 for same VNet              |
   | **Learning curve**  | Steep (complex functions)  | Gentle (simple syntax)          |
   | **Type safety**     | Limited runtime checks     | Strong compile-time validation  |
   | **IntelliSense**    | Basic                      | Excellent (resource properties) |
   | **Error messages**  | Cryptic deployment errors  | Clear compile-time errors       |
   | **Modules**         | Nested templates (complex) | Native module support           |
   | **Parameter files** | JSON only                  | `.bicepparam` (type-safe)       |
   | **Refactoring**     | Manual, error-prone        | Safe with IntelliSense          |

   **Example Comparison**:

   ARM: `"name": "[concat(parameters('environment'), '-', variables('projectName'), '-vnet')]"`

   Bicep: `name: '${environment}-${projectName}-vnet'`

   **Microsoft's Stance**: Bicep is the recommended way to write Azure IaC. ARM JSON is still used internally (Bicep transpiles to ARM) but rarely written by hand.

   **Migration**: Existing ARM templates can be converted to Bicep with `az bicep decompile`.
   </details>

3. **Explain the purpose of each Bicep file component: parameters, variables, resources, outputs.**

   <details>
     <summary>**Click to see the answer**</summary>

   **Answer**:

   **1. Parameters** - Inputs to the template

   ```bicep
   @description('Azure region for deployment')
   param location string = 'swedencentral'

   @secure()
   param adminPassword string
   ```

   - **Purpose**: Customize deployment without changing code
   - **Use cases**: Region, environment name, VM size, admin credentials
   - **Benefits**: Same template for dev/prod with different parameter files

   **2. Variables** - Computed values

   ```bicep
   var vnetName = '${environment}-skycraft-swc-vnet'
   var tags = {
     Project: 'SkyCraft'
     Environment: environment
   }
   ```

   - **Purpose**: Calculate values from parameters or constants
   - **Use cases**: Resource names following naming conventions, complex configurations
   - **Benefits**: DRY principle (Don't Repeat Yourself)

   **3. Resources** - Azure resources to deploy

   ```bicep
   resource vnet 'Microsoft.Network/virtualNetworks@2023-05-01' = {
     name: vnetName
     location: location
     properties: { ... }
   }
   ```

   - **Purpose**: Declare infrastructure to create
   - **Use cases**: VNets, VMs, storage accounts, load balancers
   - **Benefits**: Declarative (describe desired state, not steps)

   **4. Outputs** - Return values from deployment

   ```bicep
   output vnetId string = vnet.id
   output subnetIds array = vnet.properties.subnets
   ```

   - **Purpose**: Extract information for use elsewhere
   - **Use cases**: Resource IDs for other templates, IP addresses, connection strings
   - **Benefits**: Chain deployments, provide info to applications

   **Workflow**: Parameters (input) → Variables (compute) → Resources (deploy) → Outputs (return)
   </details>

4. **What is the difference between `targetScope = 'resourceGroup'` and `targetScope = 'subscription'`?**

   <details>
     <summary>**Click to see the answer**</summary>

   **Answer**:

   **targetScope** determines the deployment level and what resources you can create.

   **1. Resource Group Scope** (default)

   ```bicep
   targetScope = 'resourceGroup'  // or omit (default)

   resource vnet 'Microsoft.Network/virtualNetworks@2023-05-01' = {
     name: 'my-vnet'
     // ...
   }
   ```

   - Deploys to a **single existing resource group**
   - Can create: VNets, VMs, Storage, Load Balancers, etc.
   - Cannot create: Resource groups, subscriptions
   - Deployment cmdlet: `New-AzResourceGroupDeployment -ResourceGroupName <name>`

   **2. Subscription Scope**

   ```bicep
   targetScope = 'subscription'

   resource rg 'Microsoft.Resources/resourceGroups@2023-07-01' = {
     name: 'dev-skycraft-swc-rg'
     location: 'swedencentral'
   }

   module vnet 'vnet.bicep' = {
     name: 'vnetDeployment'
     scope: rg  // Deploy into the resource group
     params: { ... }
   }
   ```

   - Deploys to **subscription level**
   - Can create: Resource groups, policy assignments, role assignments
   - Can deploy modules to specific resource groups
   - Deployment cmdlet: `New-AzSubscriptionDeployment -Location <region>`

   **Other Scopes**:
   - `managementGroup`: Deploy across multiple subscriptions
   - `tenant`: Deploy at Azure AD tenant level (rare)

   **For SkyCraft**: We use `targetScope = 'subscription'` in main.bicep to create resource groups (platform, dev, prod) and deploy modules into each.

   **When to use which**:
   - Single resource group → `resourceGroup` scope (default)
   - Multiple resource groups → `subscription` scope
   - Multi-subscription governance → `managementGroup` scope
   </details>

5. **How do Bicep modules enable code reusability?**

   <details>
     <summary>**Click to see the answer**</summary>

   **Answer**: Bicep modules enable **DRY** (Don't Repeat Yourself) by allowing reusable components.

   **Without Modules** (Copy-Paste):

   ```bicep
   // Dev VNet
   resource devVnet 'Microsoft.Network/virtualNetworks@2023-05-01' = {
     name: 'dev-skycraft-swc-vnet'
     location: 'swedencentral'
     properties: { addressSpace: { addressPrefixes: ['10.1.0.0/16'] } }
   }

   // Prod VNet (copy-paste with different values)
   resource prodVnet 'Microsoft.Network/virtualNetworks@2023-05-01' = {
     name: 'prod-skycraft-swc-vnet'
     location: 'swedencentral'
     properties: { addressSpace: { addressPrefixes: ['10.2.0.0/16'] } }
   }
   // Problem: If you fix a bug or add a feature, must update both places
   ```

   **With Modules** (Reusable):

   ```bicep
   // modules/vnet.bicep
   param vnetName string
   param addressPrefix string

   resource vnet 'Microsoft.Network/virtualNetworks@2023-05-01' = {
     name: vnetName
     location: resourceGroup().location
     properties: { addressSpace: { addressPrefixes: [addressPrefix] } }
   }

   // main.bicep
   module devVnet 'modules/vnet.bicep' = {
     name: 'devVnetDeployment'
     params: {
       vnetName: 'dev-skycraft-swc-vnet'
       addressPrefix: '10.1.0.0/16'
     }
   }

   module prodVnet 'modules/vnet.bicep' = {
     name: 'prodVnetDeployment'
     params: {
       vnetName: 'prod-skycraft-swc-vnet'
       addressPrefix: '10.2.0.0/16'
     }
   }
   // Benefit: Update vnet.bicep once, both environments get the change
   ```

   **Module Benefits**:
   1. **Reusability**: Write once, use many times
   2. **Maintainability**: Fix bugs in one place
   3. **Testability**: Test module independently
   4. **Organization**: Logical separation (network, compute, storage)
   5. **Team collaboration**: Different people own different modules
   6. **Versioning**: Can version modules separately

   **For SkyCraft**: We created modules for network, NSG, load balancer, and public IP. These can be used for dev, prod, staging, DR environments.
   </details>

6. **What does the `what-if` operation show, and why is it important?**

   <details>
     <summary>**Click to see the answer**</summary>

   **Answer**: `what-if` provides a **preview of changes before deployment**, similar to `terraform plan` or `git diff`.

   **Command**:

   ```powershell
   .\scripts\Deploy-Bicep.ps1 -Environment dev -WhatIf
   ```

   The script wraps `Get-AzSubscriptionDeploymentWhatIfResult`.

   **Output Shows**:

   ```
   Resource changes: 5 to create, 2 to modify, 1 to delete.

   + Microsoft.Network/virtualNetworks (Create)
     ~ dev-skycraft-swc-vnet
       location: "swedencentral"
       addressSpace: ["10.1.0.0/16"]

   ~ Microsoft.Network/networkSecurityGroups (Modify)
     ~ auth-nsg
       properties.securityRules[0].properties.priority: 100 -> 110

   - Microsoft.Compute/virtualMachines (Delete)
     - old-test-vm
   ```

   **Color Code**:
   - 🟢 **+ (Green)**: Resource will be **created**
   - 🟡 **~ (Yellow)**: Resource will be **modified**
   - 🔴 **- (Red)**: Resource will be **deleted**
   - ⚪ **= (White)**: **No change**

   **Why Important**:
   1. **Prevent Accidents**: See if resources will be deleted
   2. **Understand Impact**: Know what will change before it happens
   3. **Code Review**: Team can review infrastructure changes
   4. **Compliance**: Required in many organizations for prod changes
   5. **Learning**: Understand what Bicep code actually does

   **Real-World Example**:

   ```
   Developer: "I'll just update the NSG rule priority..."
   What-If: "This will DELETE and RECREATE the NSG, breaking all VMs!"
   Developer: "Oh! I need to modify, not replace. Let me fix that."
   ```

   **Best Practice**: Always run `what-if` before deploying to production.

   **Integration**: Use `--confirm-with-what-if` flag to show what-if and prompt for confirmation before deployment.
   </details>

7. **How would you deploy the same infrastructure to multiple Azure regions?**

   <details>
     <summary>**Click to see the answer**</summary>

   **Answer**: Use **parameterization** to deploy to multiple regions.

   **Approach 1: Multiple Parameter Files**

   ```bicep
   // main.bicep (stays the same)
   param location string
   param environment string
   ```

   ```bicep
   // swedencentral.bicepparam
   using './main.bicep'
   param parLocation = 'swedencentral'
   param parEnvironment = 'prod-se'
   ```

   ```bicep
   // northeurope.bicepparam
   using './main.bicep'
   param parLocation = 'northeurope'
   param parEnvironment = 'prod-ne'
   ```

   Deploy:

   ```powershell
   # Deploy to Sweden Central
   New-AzSubscriptionDeployment -Location swedencentral `
     -TemplateFile .\bicep\main.bicep `
     -TemplateParameterFile .\bicep\parameters\swedencentral.bicepparam

   # Deploy to North Europe
   New-AzSubscriptionDeployment -Location northeurope `
     -TemplateFile .\bicep\main.bicep `
     -TemplateParameterFile .\bicep\parameters\northeurope.bicepparam
   ```

   > [!NOTE]
   > **Conceptual answer.** This lab ships `dev.bicepparam` and
   > `prod.bicepparam`, not per-region parameter files. The commands above
   > illustrate the pattern; they will not run against this repo as written.
   > Deploying `main.bicep` directly like this also redeploys the hub and dev VNets
   > and removes their peerings; `Deploy-Bicep.ps1` is what prevents that.
   > The lab's real deployment path is
   > `.\scripts\Deploy-Bicep.ps1 -Environment dev -Location swedencentral|northeurope`; it
   > deploys dev only and stops on `-Environment prod`, because `main.bicep` builds the dev
   > resources whatever `parEnvironment` says.

   **Approach 2: Loop Over Regions** (Advanced)

   ```bicep
   targetScope = 'subscription'

   param regions array = [
     'swedencentral'
     'northeurope'
   ]

   // Deploy to all regions
   module regionalDeployment 'regional.bicep' = [for region in regions: {
     name: '${region}Deployment'
     params: {
       location: region
       environment: 'prod-${substring(region, 0, 2)}'
     }
   }]
   ```

   **Approach 3: Separate Deployments with Script**

   ```powershell
   # Deploy-MultiRegion.ps1

   $regions = @('swedencentral', 'northeurope')

   foreach ($region in $regions) {
       Write-Host "Deploying to $region..."
       New-AzSubscriptionDeployment `
         -Name "SkyCraft-$region-$(Get-Date -Format 'yyyyMMdd')" `
         -Location $region `
         -TemplateFile .\bicep\main.bicep `
         -TemplateParameterObject @{
             parLocation    = $region
             parEnvironment = "prod-$($region.Substring(0, 2))"
         }
   }
   ```

   > [!NOTE]
   > **Conceptual answer** - this loop is not a script shipped with the lab.

   **For SkyCraft Multi-Region**:
   - Primary region: Sweden Central (main production)
   - DR region: West Europe (disaster recovery)
   - Use Traffic Manager for global load balancing
   - Share Azure Front Door or CDN for game assets

   **Considerations**:
   - Data sovereignty (GDPR compliance)
   - Cross-region replication costs
   - Latency for global players
   - Disaster recovery strategy
   </details>

---

## 🔧 Troubleshooting

### Issue 1: Bicep build fails with "Invalid template" error

**Symptom**: `az bicep build` returns error: "The template is not valid"

**Solution**:

- Check Bicep syntax (missing braces, incorrect resource type)
- Verify resource API version exists: `az provider show --namespace Microsoft.Network --query "resourceTypes[?resourceType=='virtualNetworks'].apiVersions[0]"`
- Use VS Code with Bicep extension for real-time validation (red squiggles)
- Check for typos in property names (e.g., `addressSpace` not `addressspace`)

### Issue 2: Deployment fails with "Template validation failed"

**Symptom**: Deployment starts but fails during validation phase

**Solution**:

- Review error message carefully (often indicates which resource/property)
- Verify parameter values are correct (e.g., valid Azure region name)
- Check resource dependencies (use `dependsOn` if needed)
- Ensure resource names follow Azure naming rules (length, characters)
- Verify SKU combinations are valid (e.g., Standard LB requires Standard Public IP)

### Issue 3: Module not found error

**Symptom**: Error: "Unable to find module 'modules/network.bicep'"

**Solution**:

- Verify file path is correct (relative to main.bicep)
- Check file exists: `ls modules/network.bicep`
- Use correct path separator ('/' not '\' even on Windows)
- Ensure no typos in filename
- Module path is case-sensitive on some systems

### Issue 4: Parameter file not recognized

**Symptom**: `--parameters dev.bicepparam` not working

**Solution**:

- Ensure `.bicepparam` file has `using './main.bicep'` at the top
- Verify Bicep CLI version supports .bicepparam (0.18.4+): `az bicep version`
- Update if needed: `az bicep upgrade`
- Alternative: Use JSON parameter file: `--parameters @params.json`

### Issue 5: Deployment succeeds but resources not created

**Symptom**: Deployment shows "Succeeded" but resources missing in portal

**Solution**:

- Check deployment scope matches expected (subscription vs resource group)
- Verify resource group was created if using subscription scope
- Review deployment details: `Get-AzSubscriptionDeployment -Name <deployment-name>`
- Check if deployment created resources in different subscription/resource group than expected
- Look for `condition` properties that may have skipped resource creation

### Issue 6: Resource already exists error

**Symptom**: Error: "Resource 'dev-skycraft-swc-vnet' already exists"

**Solution**:

- Bicep deployments are **idempotent** but resource names must be unique
- Use `what-if` to see if deployment will conflict
- Option 1: Delete existing resource: `az network vnet delete`. After Lab 2.3, delete the VNet's link in `skycraft.internal` (`dev-vnet-link`) as well, or Lab 2.3 cannot be deployed again; its `Deploy-Bicep.ps1` deletes a link left behind by a VNet created again
- Option 2: Change resource name in parameter file
- Option 3: Import existing resource (advanced): Use `existing` keyword

**Example - Reference existing resource**:

```bicep
// Reference existing VNet instead of creating new
resource existingVnet 'Microsoft.Network/virtualNetworks@2023-05-01' existing = {
  name: 'dev-skycraft-swc-vnet'
}

output vnetId string = existingVnet.id
```

---

## 📚 Additional Resources

**Official Documentation**:

- [Bicep Documentation](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/)
- [Bicep Tutorial](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/learn-bicep)
- [ARM Template Reference](https://learn.microsoft.com/en-us/azure/templates/)
- [Bicep Best Practices](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/best-practices)

**Tools and Extensions**:

- [VS Code Bicep Extension](https://marketplace.visualstudio.com/items?itemName=ms-azuretools.vscode-bicep)
- [Bicep Playground](https://aka.ms/bicepdemo) - Try Bicep in browser
- [Azure Resource Manager Template Toolkit](https://github.com/Azure/arm-ttk)

**Learning Resources**:

- [Microsoft Learn: Deploy Azure Infrastructure with Bicep](https://learn.microsoft.com/en-us/training/paths/bicep-deploy/)
- [Bicep on GitHub](https://github.com/Azure/bicep)
- [Azure Quickstart Templates (Bicep)](https://github.com/Azure/azure-quickstart-templates)

**Community**:

- [Bicep GitHub Discussions](https://github.com/Azure/bicep/discussions)
- [Azure Tech Community](https://techcommunity.microsoft.com/t5/azure/ct-p/Azure)

---

## 📌 Module Navigation

- [← Back to Module 3 Index](../README.md)
- [← Previous Module: Module 2 Virtual Networking](../../module-2-networking/README.md)
- [Next Lab: 3.2 Deploy Virtual Machines →](../3.2-virtual-machines/lab-guide-3.2.md)

---

## 📝 Lab Summary

**What You Accomplished**:

- ✅ Understood Infrastructure as Code concepts and benefits
- ✅ Exported and analyzed existing ARM templates
- ✅ Learned Bicep syntax (parameters, variables, resources, outputs)
- ✅ Converted ARM templates to Bicep using decompile
- ✅ Created reusable Bicep modules (network, NSG, load balancer, public IP)
- ✅ Built complete infrastructure template with main.bicep orchestrator
- ✅ Created parameter files for dev and prod environments
- ✅ Validated templates with `az bicep build` and `Test-AzSubscriptionDeployment`
- ✅ Previewed changes with `what-if` analysis
- ✅ Deployed infrastructure using Bicep templates
- ✅ Verified deployed resources and outputs

**Infrastructure as Code Benefits Realized**:

- 🚀 **Speed**: 15-minute deployment vs 3-hour manual process
- 🔁 **Repeatability**: Identical dev and prod environments
- 📝 **Documentation**: Code documents actual configuration
- 🔍 **Version Control**: Infrastructure changes tracked in Git
- 🧪 **Testing**: What-if preview before deployment
- 🤝 **Collaboration**: Team can review infrastructure changes
- 🔄 **Disaster Recovery**: One-command infrastructure rebuild

**Skills Gained**:

- Infrastructure as Code principles
- ARM template interpretation
- Bicep language proficiency
- Module-based architecture design
- Multi-scope deployments (subscription and resource group)
- Deployment validation and preview techniques

**Time Spent**: ~3 hours

**Ready for Lab 3.2?** Next, you'll deploy Azure Virtual Machines using Bicep templates and configure them for AzerothCore game server deployment!

---

_Note: This lab introduces Infrastructure as Code, which will be used throughout the rest of Module 3 for deploying VMs, storage, and monitoring. All future labs will leverage Bicep for rapid, repeatable deployments._
