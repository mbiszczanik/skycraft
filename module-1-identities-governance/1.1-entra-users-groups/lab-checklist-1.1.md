# Lab 1.1 Completion Checklist

## ✅ User Creation Verification

### Internal Users

- [ ] **Malfurion Stormrage** user created
  - UPN: malfurion.stormrage@[yourtenant].onmicrosoft.com
  - Display Name: Malfurion Stormrage
  - Status: Active
- [ ] **Khadgar Archmage** user created
  - UPN: khadgar.archmage@[yourtenant].onmicrosoft.com
  - Display Name: Khadgar Archmage
  - Status: Active
- [ ] **Chromie Timewalker** user created
  - UPN: chromie.timewalker@[yourtenant].onmicrosoft.com
  - Display Name: Chromie Timewalker
  - Status: Active

### External User

- [ ] **Illidan Stormrage** invited
  - Email: istormrage@illidari.com
  - Type: Guest
  - Status: Invitation Pending (or Accepted)

---

## ✅ Security Group Verification

- [ ] **SkyCraft-Admins** group created
  - Members: 1 (Malfurion Stormrage)
  - Type: Security
- [ ] **SkyCraft-Developers** group created
  - Members: 1 (Khadgar Archmage)
  - Type: Security
- [ ] **SkyCraft-Testers** group created
  - Members: 1 (Chromie Timewalker)
  - Type: Security

---

## ✅ User Properties Verification

For **Malfurion Stormrage**, verify:

- [ ] Job title: Cloud Infrastructure Manager
- [ ] Department: IT Operations
- [ ] Company name: SkyCraft
- [ ] Office location: Remote

---

## ✅ License & Feature Verification

- [ ] The license status of a user was reviewed (no assignment in this lab)
- [ ] Optional (needs Microsoft Entra ID P1): SSPR (Self-Service Password Reset) enabled
- [ ] All users appear in "All users" list
- [ ] All groups appear in "All groups" list

---

## ✅ Portal Navigation

- [ ] Can access Entra ID from Azure Portal
- [ ] Can navigate Users → All users
- [ ] Can navigate Groups → All groups
- [ ] Can access user properties
- [ ] Can manage group memberships

---

## 🔍 Validation Steps

Execute these validation steps to confirm success:

### Step 1: List all users with Microsoft Graph PowerShell

```powershell
# Sign in with the scopes New-LabUser.ps1 requests: each ReadWrite scope includes
# its Read counterpart, the Read.All scopes may never have been consented, and
# the lab's scripts reuse this sign-in only when it holds every scope they ask for.
# -TenantId: Microsoft Entra ID > Overview > Tenant ID. Without it, a personal
# Microsoft account signs in to its own directory, not the lab tenant.
Connect-MgGraph -TenantId '<your tenant id>' -Scopes 'User.ReadWrite.All', 'Group.ReadWrite.All', 'Directory.ReadWrite.All', 'Domain.Read.All', 'User.Invite.All'

Get-MgUser -All |
    Select-Object UserPrincipalName, DisplayName |
    Format-Table -AutoSize
```

**Expected Output**: Shows 4 users (3 internal + 1 guest)

### Step 2: List all groups

```powershell
Get-MgGroup -All |
    Select-Object DisplayName, Id |
    Format-Table -AutoSize
```

**Expected Output**: Shows 3 groups

### Step 3: Get group members

```powershell
$group = Get-MgGroup -Filter "displayName eq 'SkyCraft-Admins'"
Get-MgGroupMember -GroupId $group.Id |
    Select-Object @{N='DisplayName';E={$_.AdditionalProperties.displayName}} |
    Format-Table -AutoSize
```

**Expected Output**: Shows Malfurion Stormrage

---

## 📊 Entity Summary

| Entity Name         | Type  | Key Attribute       | Purpose               |
| ------------------- | ----- | ------------------- | --------------------- |
| Malfurion Stormrage | User  | Cloud Infra Manager | Main Admin            |
| Khadgar Archmage    | User  | Developer           | Application Dev       |
| Chromie Timewalker  | User  | Tester              | QA & Testing          |
| Illidan Stormrage   | Guest | External Invitee    | External Consultant   |
| SkyCraft-Admins     | Group | Assigned: Malfurion | Administrative access |
| SkyCraft-Developers | Group | Assigned: Khadgar   | Dev resource access   |
| SkyCraft-Testers    | Group | Assigned: Chromie   | Test resource access  |

---

## ⏱️ Completion Time

- **Estimated Time**: 3 hours
- **Actual Time Spent**: ****\_****
- **Date Started**: ****\_****
- **Date Completed**: ****\_****

---

## 📝 Reflection Questions

Answer these to deepen understanding:

1.  **Why do we create a separate "SkyCraft-Admins" group instead of just using the Global Admin role?**

    Answer: ************************\_\_\_************************

2.  **What is the difference between an internal Member user and an invited Guest user in Entra ID?**

    Answer: ************************\_\_\_************************

3.  **Why is the "Usage location" property important for user creation?**

    Answer: ************************\_\_\_************************

---

## ✅ Final Sign-off

- [ ] All checklist items completed
- [ ] All validation steps passed
- [ ] Users and Groups verified in portal or CLI
- [ ] Ready to proceed to Lab 1.2

**Student Name**: ********\_********  
**Completion Date**: ********\_********  
**Instructor Signature**: ********\_********
