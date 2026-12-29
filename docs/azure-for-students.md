# Azure for Students

How to do the SkyCraft labs on an **Azure for Students** subscription: who may use it, what to set up first, what to change in the Portal steps and what the resources cost.

> **Not checked yet**: nobody has run the labs on a student subscription. This page comes from Microsoft's documentation, public price lists and the lab scripts. If a step fails for you, please report it in [#387](https://github.com/mbiszczanik/skycraft/issues/387).

## Who may use the offer

Microsoft sets the rules in the [offer terms](https://azure.microsoft.com/offers/ms-azr-0170p/) and the [FAQ](https://learn.microsoft.com/en-us/azure/education-hub/faq). In short:

- You are a full-time student of an accredited, degree-granting school or university, at least 18 years old, with a school e-mail address.
- The offer is **not** available for a massive open online course (MOOC) or for professional training from a for-profit organization. If you take the labs as part of such a training, use another subscription.
- You get 100 USD of credit for 12 months, and you can renew it each year while you are a student.
- When the credit runs out, Azure disables the subscription. You then have 90 days to upgrade it to Pay-As-You-Go.
- The credit does not pay for Marketplace offers or Microsoft Entra ID Premium.

**Azure for Students Starter** is a different offer without credit for virtual machines. The labs do not support it.

## Set up

1. Sign in and check the subscription. The script only reads:

   ```powershell
   Connect-AzAccount
   ./scripts/Test-StudentSubscription.ps1
   ```

   It lists the regions you may use, the free vCPUs (processor cores of virtual machines), the VM size to take and whether you can create users.

2. In **each new PowerShell session**, before you run a lab script, set your regions and turn on the student profile:

   ```powershell
   $env:SKYCRAFT_LOCATION = 'polandcentral'             # a region the check allowed
   $env:SKYCRAFT_SECONDARY_LOCATION = 'germanywestcentral'  # another one, for Labs 1.3 and 5.2
   $env:SKYCRAFT_PROFILE = 'Student'
   ```

   Keep the same regions for the whole course. The resource names keep `swc` in every region.

3. Create the budget of Lab 1.3 (Step 1.3.15) early, with a small amount. In the Portal, search for **Education** to see the credit you have left.

The student profile changes what the deployment scripts create:

| Lab | With the student profile |
| --- | --- |
| 2.1, 3.1 | New public IP addresses without availability zones |
| 2.2 | No Azure Bastion Basic |
| 3.2 | The two dev VMs only, size `Standard_B2als_v2`, no availability zones |
| 3.4 | App Service plan S1 instead of P0V4. The price is the same; S1 is an older size that more subscriptions can get |
| 5.2 | No Site Recovery replication. The recovery vault still needs your second region |

## What to change in the Portal steps

The profile does not change the Portal steps. Where the guide says **Sweden Central**, choose your region; where it says **North Europe**, choose your second one. Also change these:

| Step | Change |
| --- | --- |
| Lab 1.3, Step 1.3.9 | Tick your own two regions in **Allowed locations**. Otherwise the policy blocks every later lab |
| Lab 1.3, Steps 1.3.15 and 1.3.17 | Use smaller amounts, for example 20 and 10 |
| Lab 2.1, public IP addresses | If your region has no availability zones, the zone field is missing or offers no zone. Go on without it |
| Lab 2.2, Step 2.2.10 | Read the Azure Bastion step, or delete the Bastion within the hour |
| Lab 3.1, templates | Put your region into the `@allowed` lists and the `location` default |
| Lab 3.2, VMs | Size **Standard_B2als_v2**, and **No infrastructure redundancy required** if a zone is refused |
| Lab 3.2, scale set | Read these steps: the scale set needs 4 to 6 more vCPUs |
| Lab 3.4, Step 3.4.1 | Pricing plan **Standard S1** if P0V4 is refused |
| Lab 5.2, Steps 5.2.6 and 5.2.7 | Read the Site Recovery steps: a test failover needs 2 more vCPUs in the second region |

## Module 1 without administrator rights

If you sign in with a university account, you work in the university's tenant (its Microsoft Entra ID directory). There you are normally a plain user who cannot create users.

You can still do the course:

| Lab | Without administrator rights |
| --- | --- |
| 1.1 | Read the guide and look at its screenshots. No lab in Modules 2 to 5 uses these users and groups |
| 1.2 | Do Section 2 (the three resource groups), which every later lab needs. Read Sections 3 to 5, which give roles to the users of Lab 1.1. With scripts: run `Deploy-Bicep.ps1` without `-IncludeRoleAssignments`, and `Test-Lab.ps1 -SkipRoleAssignments` |
| 1.3 | Do all of it. It needs the Owner role on the subscription, not a role in the tenant |

To do Lab 1.1 yourself, you need a tenant where you are an administrator. Signing up for a [free Azure account](https://azure.microsoft.com/free/) with a personal e-mail address gives you one. You cannot create a new tenant from a free tenant or a trial subscription.

Microsoft Entra ID P1, which you do not get with this offer, is needed only for the optional Step 1.1.12.

## What the labs cost

List prices in USD for Sweden Central, read in December 2026. Your region can differ.

| Lab | What bills while it exists | About per day |
| --- | --- | --- |
| 1.1, 1.2, 1.3 | Nothing | 0 |
| 2.1 | Two public IP addresses | 0.24 |
| 2.2 | Nothing without Bastion. Azure Bastion Basic: 4.56 | 0 |
| 2.3 | Two load balancers and two DNS zones | 1.23 |
| 3.1 | Nothing new when Module 2 is still there | 0 |
| 3.2 | Two `Standard_B2als_v2` VMs 1.87, their disks 0.32 | 2.19 |
| 3.3 | Container registry 0.67, container instance 1.24, Container App up to 0.20 | 2.11 |
| 3.4 | App Service plan S1 | 2.28 |
| 4.1 to 4.4 | Storage with a few small files | under 0.05 |
| 5.1, 5.3 | Logs, by the amount of data | not known |
| 5.2 | Backup of the VMs, about 10 per VM and month | 0.66 |

Together that is **about 9 USD per day**, so 100 USD lasts about **11 days** if you leave everything on. The Module 2 network alone costs about 44 USD per month.

To make the credit last:

- **Stop the VMs** (**Stop** in the Portal, state **Stopped (deallocated)**) when you do not use them. The disks still bill.
- **Delete what you finished.** Run the lab's `scripts/Remove-LabResource.ps1`. Labs 3.3 and 3.4 are the most useful ones to delete the same day.
- **In a break of a week or more**, delete Modules 5 to 2, the last lab first, and build them again later with each lab's `scripts/Deploy-Bicep.ps1`. Keep Module 1: the resource groups cost nothing, and removing them deletes everything inside.
- **After Lab 5.3**, run its clean-up the same day. The flow log and Traffic Analytics keep writing logs that you pay for.

## Known errors

| Message | What it means |
| --- | --- |
| `RequestDisallowedByAzure` | The region is not on your list. See [TROUBLESHOOTING.md](../TROUBLESHOOTING.md#requestdisallowedbyazure) |
| `Total Regional Core quota exceeded` | Too many vCPUs at the same time, and the quota cannot be raised. See [TROUBLESHOOTING.md](../TROUBLESHOOTING.md#quotaexceeded) |
| `SKU unavailable in selected zone` | The size is not offered in that availability zone. See [TROUBLESHOOTING.md](../TROUBLESHOOTING.md#sku-unavailable-in-selected-zone) |

An allowed region can still be out of capacity for a while. Then try again later, or take another size.
