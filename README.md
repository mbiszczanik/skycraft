# SkyCraft: Azure Learning Project

[![Lint](https://github.com/mbiszczanik/skycraft/actions/workflows/lint.yml/badge.svg)](https://github.com/mbiszczanik/skycraft/actions/workflows/lint.yml)

SkyCraft is an **Azure project** that combines real-world infrastructure deployment with comprehensive exam preparation. Instead of passive learning, students build production-grade cloud infrastructure while mastering Microsoft Azure.

## 🎯 Project Overview

Transform abstract cloud concepts into **tangible hands-on experience** by building production-ready infrastructure for a multi-tier game server platform. Over **42 hours**, you'll master every Azure 104 exam domain while managing real infrastructure.

### What You'll Build

- ✅ Complete **identity and governance** framework with RBAC and policies
- ✅ Secure **multi-tier virtual network** architecture
- ✅ **High-availability virtual machines** across availability zones
- ✅ **Persistent data layer** with managed storage
- ✅ **Production monitoring** and disaster recovery capabilities

### Who This Course Is For

- Azure beginners preparing for **AZ-104 certification**
- Cloud administrators wanting **hands-on infrastructure experience**
- Students looking for **project-based learning** over theory-only training
- DevOps engineers extending their **Azure platform knowledge**

---

## 📚 Course Structure (42 Hours)

| Module       | Topic                                     | Hours | Exam Weight |
| ------------ | ----------------------------------------- | ----- | ----------- |
| **1**        | Manage Azure Identities and Governance    | 9     | 20-25%      |
| **2**        | Implement and Manage Virtual Networking   | 8     | 15-20%      |
| **3**        | Deploy and Manage Azure Compute Resources | 11    | 20-25%      |
| **4**        | Implement and Manage Storage              | 8     | 15-20%      |
| **5**        | Monitor and Maintain Azure Resources      | 6     | 10-15%      |

After Module 5, the [Capstone](./capstone/capstone-guide.md) (4 hours, on top of the 42) rebuilds the platform from an empty subscription with the code of the labs; an [optional part 2](./capstone/azerothcore/azerothcore-guide.md) runs a real game server on it. Exam preparation is integrated throughout the modules. All hours are estimates, not measured times.

---

## 🚀 Quick Start

### Prerequisites

- Azure subscription, see [Which subscription](#which-subscription)
- Azure CLI & Azure PowerShell installed
- Bicep CLI (for Infrastructure as Code)
- Basic Linux and cloud computing knowledge
- Git for cloning this repository

### Which subscription

| Type | Were the labs checked on it? |
| --- | --- |
| **Pay-As-You-Go** | Yes, over several versions of the course. |
| **Free Trial** | Yes. Lab 3.4 needed `-PlanSku P0v3`, and at times Azure refused every App Service plan ([details](module-3-compute/3.4-app-service/lab-guide-3.4.md)). |
| **Azure for Students** | No. Azure can limit its regions and VM sizes, so some labs may fail. Read [Azure for Students](docs/azure-for-students.md) first: who may use it, what to change and what it costs. |

Any subscription can lack quota for a default size. The deployment scripts of Lab 3.2 (`-VmSize`) and Lab 3.4 (`-PlanSku`) then take another one.

### Getting Started

1. Clone the repository <p>
   `git clone https://github.com/mbiszczanik/skycraft.git`<p>
   `cd skycraft`

2. Check that your subscription can run the labs (it only reads) <p>
   `Connect-AzAccount`<p>
   `./scripts/Test-StudentSubscription.ps1`<p>
   It prints the allowed regions, the free vCPUs and the VM size to use. Azure for Students needs this most, but it works on any subscription.<p>
   The labs use Sweden Central. For another region set it in each new PowerShell session, before you run a lab script: `$env:SKYCRAFT_LOCATION = 'polandcentral'`. Lab 5.2 also uses a second region, `$env:SKYCRAFT_SECONDARY_LOCATION` (North Europe if unset). Keep both the same for the whole course. The names keep `swc`, and in the Portal steps you choose your region where the guide says Sweden Central. The labs were checked only in Sweden Central.

3. On Azure for Students, turn on the student profile in each new PowerShell session <p>
   `$env:SKYCRAFT_PROFILE = 'Student'`<p>
   The deployment scripts then create only what a student subscription can usually run: two dev VMs of `Standard_B2als_v2` without availability zones (Lab 3.2), App Service plan S1 (Lab 3.4), no Azure Bastion Basic (Lab 2.2) and no Site Recovery replication (Lab 5.2, which still needs a second region that your subscription allows). It changes only the scripts, not the Portal steps, and it was not checked on a student subscription yet.

4. Follow Lab instructions

### Supplementary Resources

- [AZ-104 Study Guide](docs/AZ-104-Study-Guide.md) — Comprehensive study guide courtesy of [azurekt.com/az-104](https://www.azurekt.com/az-104)

---

## 🏛️ Architecture Layer

Alongside the step-by-step labs, the repository carries an **architecture
commentary layer** that explains *why* each lab is built the way it is, what
the lab deliberately simplifies for clarity, and how a real production
deployment would differ.

- See [DESIGN-DECISIONS.md](DESIGN-DECISIONS.md) for the cross-cutting view
  and the index linking to every per-module `ARCHITECTURE.md`.
- Each lab's `ARCHITECTURE.md` (e.g. `module-2-networking/2.1-virtual-networks/ARCHITECTURE.md`)
  covers design decisions & trade-offs, lab-vs-production gaps, a light
  Well-Architected lens, and a cost / FinOps note.

This layer is **additive learning context**, not a production reference
architecture. SkyCraft remains a hands-on AZ-104 learning project; the
architecture notes are there to make the trade-offs explicit so the same code
can also be read as an architect-level case study.

---

## 🛠️ Technology Stack

| Category               | Tool                       | Purpose                   |
| ---------------------- | -------------------------- | ------------------------- |
| Infrastructure as Code | Bicep                      | Azure resource deployment |
| Scripting              | PowerShell + Bash          | Automation and validation |
| Containerization       | Docker                     | Optional container labs   |
| Version Control        | Git/GitHub                 | Course materials          |
| Querying               | KQL (Kusto Query Language) | Azure Monitor analysis    |
| Documentation          | Markdown                   | All guides and references |

---

## 📖 Project Documentation

Reference material and contributor guides that support the labs:

- [CONTRIBUTING.md](CONTRIBUTING.md) — How to propose changes and the pull-request workflow.
- [SECURITY.md](SECURITY.md) — How to report a security vulnerability responsibly.
- [TROUBLESHOOTING.md](TROUBLESHOOTING.md) — Fixes for common Azure deployment issues.
- [DESIGN-DECISIONS.md](DESIGN-DECISIONS.md) — Cross-cutting architecture commentary and the index of per-module `ARCHITECTURE.md` files.
- [docs/project-standards.md](docs/project-standards.md) — Directory structure and documentation rules.
- [docs/bicep-standards.md](docs/bicep-standards.md) — Bicep / IaC conventions with examples.
- [docs/powershell-standards.md](docs/powershell-standards.md) — PowerShell automation conventions with examples.

---

## Course Navigation

- [Module 1: Manage Azure Identities and Governance →](module-1-identities-governance/README.md)
- [Module 2: Implement and Manage Virtual Networking →](module-2-networking/README.md)
- [Module 3: Deploy and Manage Azure Compute Resources →](module-3-compute/README.md)
- [Module 4: Implement and Manage Storage →](module-4-storage/README.md)
- [Module 5: Monitor and Maintain Azure Resources →](module-5-monitoring-maintenance/README.md)
