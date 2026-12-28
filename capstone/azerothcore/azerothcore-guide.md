# Capstone Part 2 (Optional): Run a Real Game Server on SkyCraft (1.5 hours)

SkyCraft was built for a game server, but until now nothing listened on the game ports. In this part you install [AzerothCore](https://www.azerothcore.org/), an open-source game server, on the two dev virtual machines (VMs), with one deployment and no manual work on the machines.

This part is optional. No lab and no check of the [capstone](../capstone-guide.md) needs it, and it covers nothing that the exam asks for by name. It shows how the parts of the platform work together under a real workload.

> **Before you start**: this is a study project with no connection to Blizzard Entertainment. World of Warcraft is their trademark. Keep the server private: it is for you alone, for learning, and the deployment lets only your own address in. This repository contains no game files. The server downloads its images and map data from the AzerothCore project; who holds which rights to the map data is not clear, so read the project's terms and decide for yourself. You need no game client for any check in this guide.

---

## 🎯 Learning Objectives

By completing this part, you will:

- Configure software on VMs from Bicep with managed Run Command, without SSH
- Put a stateful workload on a data disk that survives the containers
- Limit an internet-facing port to one address on the internet
- Prove that a service works by its answer, not by its open port

---

## 🏗️ What You Will Build

```mermaid
graph LR
    Client[Your computer] -->|3724, 8085<br/>your address only| LB[Load balancer<br/>dev-skycraft-swc-lb]
    LB -->|3724| Auth[Auth VM<br/>login server]
    LB -->|8085| World[World VM<br/>world server]
    Auth -->|3306, private| DB[(Database<br/>on the data disk)]
    World --> DB
```

| Part | Where | What it does |
| --- | --- | --- |
| Login server | Auth VM, port 3724 | Checks the account and tells the client where the world is |
| World server | World VM, port 8085 | Runs the game world |
| Database | World VM, port 3306, private network only | Accounts, characters and world data on the Lab 3.2 data disk (`/data`) |

The load balancer already sends each port to the right VM since Lab 2.3. That is why the login server and the world server stay on separate VMs.

---

## ⏱️ Estimated Time: 1.5 hours

- **Step 1**: Prepare the VMs (20 min)
- **Step 2**: Read the code and deploy (40 min)
- **Step 3**: Prove that it works (15 min)
- **Step 4**: Clean-up (15 min)

**Cost**: the deployment adds no billed resource. The VMs cost about twice as much as in the capstone when you choose the recommended size. Do this part on the same day as the capstone and finish with its Stage 6.

---

## ✅ Prerequisites

- [ ] Capstone Stages 1 to 3 done, or Labs 1.2, 2.1, 2.2, 2.3 and 3.2 deployed for `dev`
- [ ] **Contributor** or **Owner** on `dev-skycraft-swc-rg`
- [ ] The data disk of the world VM is empty, or it holds the ext4 file system you made in Lab 3.2

---

## Step 1: Prepare the VMs (20 minutes)

The world server keeps about one processor core busy all the time, and together with the database it needs about 3 GB of memory. A burstable `B` size (the default of Lab 3.2) saves up credits while it is idle and spends them under load. This server is never idle, so the credits run out and Azure slows the VM down.

When you build Lab 3.2 for this part, choose a size with full cores:

```powershell
./module-3-compute/3.2-virtual-machines/scripts/Deploy-Bicep.ps1 -SkipEncryption -KeyVaultName $kvName -VmSize Standard_D2als_v6
```

With the default size this part also works, only slower after some time. `Standard_B2ats_v2` has 1 GB of memory, and the script refuses it.

Find the public address of the computer you will test from:

```powershell
$myIp = Invoke-RestMethod https://api.ipify.org
$myIp
```

**Expected Result**: one IPv4 address, for example `203.0.113.10`. If you use a VPN, turn it off or on now and leave it so until the end.

---

## Step 2: Read the Code and Deploy (40 minutes)

Open these files first and answer the questions:

- [bicep/main.bicep](./bicep/main.bicep)
- [scripts/setup-world.sh](./scripts/setup-world.sh)
- [scripts/compose.world.yml](./scripts/compose.world.yml)

1. In what order do the security rules, the world VM and the auth VM change, and why?
2. How does the password reach the VMs without showing up in the deployment history?
3. What happens to the characters when the world VM's containers are deleted?
4. When does the setup script format the data disk, and when does it refuse?

<details>
  <summary>Click to see the answers</summary>

1. The rules first, so that no port is open to everyone when the servers start. Then the world VM, because the login server needs its database. The auth VM is last.
2. As a `@secure()` parameter that goes into `protectedParameters` of the Run Command. Azure stores it encrypted and never returns it.
3. Nothing. They are in `/data/azerothcore/db` on the data disk, outside the containers.
4. It formats only a disk that has no partition, no file system and only zeros in 256 places it reads. It uses an ext4 file system that is already there, and stops at anything else, because it cannot know whether you still need the data.
</details>

The security rules limit the internet, not your own platform: other machines in the SkyCraft networks can still reach the game ports through Azure's default rule for virtual networks. A second default rule lets the health checks of the load balancer in.

Preview the deployment, then run it:

```powershell
./capstone/azerothcore/scripts/Deploy-Bicep.ps1 -AllowedIpAddress $myIp -WhatIf
./capstone/azerothcore/scripts/Deploy-Bicep.ps1 -AllowedIpAddress $myIp
$LASTEXITCODE
```

**Expected Result**: `[SUCCESS] The server runs.` and exit code `0`. The first deployment downloads several gigabytes and fills the database, so it takes about 15 minutes or longer.

If it fails, the script prints the last lines from the VM. Fix the cause and run the same command again: it keeps what is finished.

---

## Step 3: Prove That It Works (15 minutes)

```powershell
./capstone/azerothcore/scripts/Test-Lab.ps1
$LASTEXITCODE
```

**Expected Result**: four `[PASS]` lines and exit code `0`. The script speaks the first words of the game protocol. The login server says "unknown account" only after it asked the database on the other VM, so this one answer proves the load balancer, both VMs, the private network and the database.

Now break it and watch the check:

```powershell
Stop-AzVM -ResourceGroupName dev-skycraft-swc-rg -Name dev-skycraft-swc-world-vm -Force
./capstone/azerothcore/scripts/Test-Lab.ps1
Start-AzVM -ResourceGroupName dev-skycraft-swc-rg -Name dev-skycraft-swc-world-vm
```

**Expected Result**: the login server and the world server fail while the VM is stopped. A few minutes after the start all four checks pass again, without a new deployment.

### Optional: sign in with a client

If you own a client of version 3.3.5a, create an account. Use a password that you use nowhere else, because it stays readable in the Run Command history of the VM:

```powershell
Invoke-AzVMRunCommand -ResourceGroupName dev-skycraft-swc-rg -VMName dev-skycraft-swc-world-vm -CommandId RunShellScript `
    -ScriptString "(sleep 2; echo 'account create student <password>'; sleep 2; printf '\020\021'; sleep 1) | script -qec 'docker attach azerothcore-world-1' /dev/null"
```

**Expected Result**: the message contains `Account created: student`. The command types into the server's console; `\020\021` is Ctrl+P, Ctrl+Q, which leaves the console without stopping the server.

Then write `set realmlist <server address>` into the client's `realmlist.wtf`. `Deploy-Bicep.ps1` prints the address at the end.

---

## Step 4: Clean-up (15 minutes)

Stage 6 of the [capstone](../capstone-guide.md) removes everything of this part too: the containers and the database are on the VMs and their disks. Nothing else was created.

To pause for a day, stop both VMs in the Portal or with `Stop-AzVM`. You then pay only for the disks, the load balancer and the public address. The server starts again with the VMs.

---

## 🔧 Troubleshooting

| Symptom | Cause | Solution |
| --- | --- | --- |
| `is not one public IPv4 address` | You passed a private address, a range or an IPv6 address | Use the address from Step 1 |
| `Allow-Auth-GamePort` fails with source `*` | A new deployment of Lab 2.2 opened the ports to everyone again | Run `Deploy-Bicep.ps1` of this part again |
| `The /data entry in /etc/fstab names another disk` | `/data` was set up by hand for another disk | Correct or delete that line in `/etc/fstab` on the world VM, then deploy again |
| All answers time out, the two rules pass | Your public address changed, or you use a VPN | Find the address again and deploy with it |
| `The data disk ... is not empty and has no ext4 file system` | The disk has partitions or another file system | Look at the disk. If you need nothing on it, delete it with Lab 3.2 and deploy that lab again |
| `The world server was not ready after 20 minutes` | A small or slowed-down VM | Run the script again, or use `Standard_D2als_v6` |

---

## 📌 Navigation

- [← Back to the Capstone](../capstone-guide.md)
- [← Back to Course Home](../../README.md)
