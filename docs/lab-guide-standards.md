# SkyCraft Lab Guide Standards

> **Source of Truth** for Lab Guide Creation

This document defines the structure, formatting rules, and content requirements for lab guide files (`lab-guide-X.Y.md`). Lab guides are **instructional materials** that teach concepts and walk students through Azure configuration. They complement checklists but must NOT duplicate verification content.

---

## 1. Purpose and Scope

### What Lab Guides ARE

- **Instructional materials**: Step-by-step guidance through Azure configuration
- **Concept explainers**: Deep dives into technology with comparison tables
- **Decision documentation**: SkyCraft Choice callouts explaining architectural decisions
- **Knowledge tests**: Conceptual questions with provided answers in `<details>` blocks
- **Multi-modal training**: Portal, CLI, and PowerShell methods for every step (AZ-104 alignment)

### What Lab Guides ARE NOT

- **Verification tools**: Resource validation belongs in checklists
- **Open-ended assessments**: Reflection questions belong in checklists
- **CLI-only scripts**: Validation commands belong in checklists
- **Duplicate content**: Never copy-paste verification items from checklists

---

## 2. Required Sections (In Order)

Every lab guide must include these sections with their emojis:

| Section               | Emoji | Purpose                                          |
| --------------------- | ----- | ------------------------------------------------ |
| Title                 | n/a   | `# Lab X.Y: [Title] ([Duration] hours)`          |
| Learning Objectives   | 🎯    | 5-7 measurable outcomes with AZ-104 action verbs |
| Architecture Overview | 🏗️    | **MANDATORY** Excalidraw SVG (see §3)            |
| Real-World Scenario   | 📋    | Business context with SkyCraft deployment        |
| Estimated Time        | ⏱️    | Section-by-section breakdown (must sum to total) |
| Prerequisites         | ✅    | Dependencies, roles, verification CLI block      |
| Deep Dive (Concept)   | 📖    | Theory + comparison tables before configuration  |
| Configuration         | ⚙️    | Multi-modal step-by-step instructions            |
| Lab Checklist         | ✅    | Quick verification (link to detailed checklist)  |
| Troubleshooting       | 🔧    | 5-10 common issues with Root Cause analysis      |
| Knowledge Check       | 🎓    | 5-7 Q&A with `<details>` answers                 |
| Additional Resources  | 📚    | Microsoft Learn links only                       |
| Module Navigation     | 📌    | ← Back + ← Previous + Next →                     |
| Lab Summary           | 📝    | Accomplishments + Infrastructure Deployed table  |

---

## 3. Architecture Diagram Requirements

The Architecture Overview diagram is authored in **Excalidraw** and committed as
**SVG**, one light and one dark render. Rationale and the alternatives we rejected
are in [ADR-0004](adr/0004-excalidraw-svg-for-lab-diagrams.md).

### 3.1 The two hard rules

Both were established by measuring real renders on github.com. Breaking either
produces a diagram that technically displays but fails the reader.

**Rule 1 — author at 860 units wide or less.**

GitHub's README column is ~861 css px on a 1280 px laptop. A diagram wider than
that is scaled down, and the scale factor lands directly on the text:

| Authored width | Rendered scale @1280 px | 11 px body text becomes |
| -------------- | ----------------------- | ----------------------- |
| 1900 units     | 0.45x                   | 5.4 px — unreadable     |
| 860 units      | 1.00x                   | 11.0 px — as authored   |

Consequence for layout: stack sections **vertically**. A three-column landscape
composition cannot hold detail at this width.

**Rule 2 — nothing in the source may be deliberately dark.**

The dark variant is produced by Excalidraw's export, which is a colour
**inversion**, not a second palette. Any element authored dark inverts to light.
Code and evidence panels therefore use a light fill (`#e2e8f0`, border `#cbd5e1`)
with dark text (`#166534` for code), never a dark terminal-style panel.

### 3.2 Content requirements

- Resource group boundaries as labelled regions
- Resource names following `project-standards.md`
- CIDR ranges for every network
- Relationship arrows with labels
- At least one **evidence artifact**: a real `az` command, a real API response, or
  a real error message from the lab — not a placeholder

### 3.3 Files and rendering

Committed per diagram, in the lab's `images/` folder:

```text
lab-X.Y-architecture.excalidraw     # source of truth, hand-editable
lab-X.Y-architecture.svg            # light
lab-X.Y-architecture.dark.svg       # dark
```

Render with an Excalidraw-to-SVG renderer, for example `render_excalidraw.py`:

```bash
uv run python render_excalidraw.py --format svg            <file>.excalidraw
uv run python render_excalidraw.py --format svg --theme dark <file>.excalidraw
```

### 3.4 Embedding

Always use `<picture>` so the diagram follows the reader's theme. A bare
`![](…svg)` shows a white slab to everyone on GitHub's dark theme.

```html
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/lab-X.Y-architecture.dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/lab-X.Y-architecture.svg">
  <img src="images/lab-X.Y-architecture.svg" width="100%" alt="Lab X.Y architecture">
</picture>
```

GitHub serves these SVGs byte-for-byte, keeps the `<style>` block, and loads the
embedded `@font-face`, so the render matches local output exactly.

### 3.5 Mermaid (retired)

No lab guide carries a Mermaid block: ADR-0004 replaced all of them with Excalidraw SVGs, and `tests/Module-Readme-L004.Tests.ps1` fails a module README that has one. Do not add new ones.

---

## 4. Deep Dive & Decision Standards

Every lab **must** explain the _why_ before the _how_.

### 4.1 Deep Dive Concepts

- **Placement**: Before any configuration steps
- **Content**: Explain the core technology (e.g., "What is a Storage Account?")
- **Comparison**: Use tables to compare options (SKUs, Tiers, Redundancy)
- **Length**: 2-3 paragraphs max, then move to action

### 4.2 SkyCraft Choice Callouts

At least **one per lab**. Explicitly state **why** a specific configuration was chosen for SkyCraft.

**Format**:

```markdown
> **SkyCraft Choice**: We chose **[Option]** because [justification relating to cost, performance, or business requirement].
```

---

## 5. Multi-Modal Step Formatting

Labs must teach **Portal (GUI)**, **CLI**, and **PowerShell** methods for every step where applicable. This is critical for AZ-104 which tests all three methods.

### Structure

```markdown
### Step X.Y.Z: [Action Name]

#### Option 1: Azure Portal (GUI)

1. Navigate to **[Section]** → **[Sub-section]**
2. Fill in the details:

| Field | Value         |
| ----- | ------------- |
| Name  | `exact-value` |

#### Option 2: Azure CLI

​`bash
az [command] --name [value] --resource-group [rg] --output table
​`

#### Option 3: PowerShell

​`powershell
[Cmdlet] -ResourceGroupName [rg] -Name [value]
​`

**Expected Result**: [Specific success description]
```

### Rules

- **Bold** for Azure Portal UI elements
- `Code formatting` for values to enter/variables
- Tables for multi-field forms
- Always include **Expected Result** after step groups
- **Screenshots**: Place **after** Expected Result (Instructions → Result → Screenshot)
- **PowerShell or Portal only**: a step that changes Azure (it clicks **Create**, **Save**, **Apply**, **Add**, **Delete** ...) holds a `powershell` block, or says `Portal only` with the reason (a demo, a test of a deny, a setting no cmdlet sets). `tools/Test-LabConsistency.ps1` (check `ChangeStepCommand`) fails on a step with neither

### Steps That Need Microsoft Entra ID P1 or P2

Learners do not have a paid Microsoft Entra ID license, so anything that needs one is an optional extra. P2 includes P1, so one rule covers both.

- A step, checklist item or completion criterion that needs Microsoft Entra ID P1 or P2 is marked optional and names the license. In a guide, put the mark directly under the step heading: `> **Optional extra: needs Microsoft Entra ID P1.** Without that license, skip this step. No later step depends on it.` In a checklist item or a Lab Summary line, start the line with `Optional (needs Microsoft Entra ID P1):` (or `P2`).
- No later step, checklist item or `Test-Lab.ps1` check depends on an optional step. A required step that has an optional field (the Assignment type tab) says the field is only for tenants with that license and names it. A check for the optional setting skips with a message when the setting is absent; it never fails because the step was skipped.
- A feature counts even when the guide does not name its license. Look it up on [Microsoft Entra licensing](https://learn.microsoft.com/entra/fundamentals/licensing) or the feature's own Microsoft Learn page before you write a required step. Examples that need a paid license: self-service password reset for users who forgot a password (P1), dynamic membership groups (P1), Conditional Access (P1), custom Microsoft Entra roles (P1), Privileged Identity Management (P2) and the Assignment type tab of the Azure role assignment wizard (P2 or Microsoft Entra ID Governance). Access reviews and entitlement management split by capability between P2 and Microsoft Entra ID Governance: name the license of the capability the step uses.
- Theory about paid features stays: Deep Dive text, Knowledge Check questions and `ARCHITECTURE.md` alternatives are exam material, not steps.

### Check Boxes, Switches and Places

Say the state a control must end in, not the click that gets it there: a box may already be ticked (a Portal default, or a setting a deployment script created). The guide drift tool (`tools/guide-drift/parse.py`, which holds the full rules) reads these shapes and sets the control instead of toggling it:

- **Check boxes**: `Check **X**`, `Uncheck **X**`, `Leave **X** unchecked`; a list takes the verb once (`Under **Logs**, check **A** and **B**`), a bulleted list needs it on every item
- **Switches**: `Toggle **X** to **On**` (or **Off**, **Enabled**, **Disabled**)
- **Fields in a list or form table**: `**X**: checked` / `**X**: unchecked`
- **Places**: `Under **X**, ...` names a section or menu group that is not clicked; write `Under the **X** tab, ...` when the tab must be opened

`Select **X**` is a click: never use it for a check box.

---

## 6. Knowledge Check Format

```markdown
1. **[Question about concept]?**

   <details>
     <summary>**Click to see the answer**</summary>

   **Answer**: [Detailed explanation with reasoning]
   </details>
```

> **CRITICAL**: Knowledge Checks have **PROVIDED ANSWERS** in `<details>` blocks. This distinguishes them from Checklist Reflection Questions (which are open-ended).

---

## 7. Troubleshooting Format

Every issue must follow the **Symptom → Root Cause → Solution** pattern:

```markdown
### Issue 1: [Problem]

**Symptom**: [Error message or observable behavior]

**Root Cause**: [Why this happened]

**Solution**:

- [Step to resolve]
```

Minimum **5 issues** per lab guide.

---

## 8. Writing Style

| Aspect         | ✅ Correct                 | ❌ Incorrect                        |
| -------------- | -------------------------- | ----------------------------------- |
| Voice          | Active: "Create a VNet"    | Passive: "A VNet should be created" |
| Address        | "You will configure..."    | "The student configures..."         |
| Instructions   | Imperative: "Click Create" | "You should click Create"           |
| Portal Name    | Azure Portal               | "portal", "azure portal"            |
| Region         | Sweden Central             | east us, myRegion                   |
| Resource Names | `prod-skycraft-swc-rg`     | "myResourceGroup"                   |

---

## 9. Time Guidelines

| Module  | Typical Duration   |
| ------- | ------------------ |
| Lab 1.x | 2-3 hours each     |
| Lab 2.x | 1.5-3 hours each   |
| Lab 3.x | 3-4 hours each     |
| Lab 4.x | 1.5-2.5 hours each |
| Lab 5.x | 2-3 hours each     |

Break into 15-30 minute sections. Include reading/understanding time.

---

## 10. Anti-Patterns to AVOID

| ❌ Don't                              | ✅ Do                                            |
| ------------------------------------- | ------------------------------------------------ |
| Long theory blocks (5+ paragraphs)    | Brief context (2-3 paragraphs), then action      |
| Vague results: "VNet will be created" | Specific: "VNet appears with status 'Available'" |
| Bare instructions without context     | Explain WHY: "Must be `/26` (64 IPs minimum)"    |
| Generic names: `myResourceGroup`      | Standard names: `platform-skycraft-swc-rg`       |
| No troubleshooting section            | 5-10 issues with symptoms and solutions          |
| Portal-only instructions              | Multi-modal: Portal + CLI + PowerShell           |
| Validation commands in lab guide      | Move validation to checklist                     |
| Open-ended reflection questions       | Move reflections to checklist                    |

---

## 11. Quality Checklist

Before finalizing any lab guide, verify:

- [ ] Title includes lab number and duration
- [ ] 5-7 clear learning objectives (AZ-104 action verbs)
- [ ] **Architecture diagram included** — Excalidraw source + light/dark SVG, authored ≤860 units wide, embedded via `<picture>`
- [ ] Real-world scenario provides business context
- [ ] **SkyCraft Choice** callout included (≥1, explains architectural decision)
- [ ] **Multi-modal instructions** (Portal + CLI + PowerShell) for all steps
- [ ] Time breakdown adds up to total
- [ ] Prerequisites list all dependencies + **verification CLI block**
- [ ] Every concept section has 📖 emoji
- [ ] Steps numbered sequentially
- [ ] Each step group has "Expected Result"
- [ ] All resource names follow `project-standards.md`
- [ ] All tags match `bicep-standards.md`
- [ ] 5-7 Knowledge Check questions with `<details>` answers
- [ ] Troubleshooting covers 5+ issues with **Root Cause** analysis
- [ ] **Infrastructure Deployed** table in Lab Summary
- [ ] **Closing note** linking lab to broader project
- [ ] Module navigation links work (← Back + ← Previous + Next →)
- [ ] Every step, checklist item or completion criterion that needs Microsoft Entra ID P1 or P2 is marked optional with the license named, and no later step depends on it
- [ ] **No validation commands** (belong in checklist)
- [ ] **No open-ended reflection questions** (belong in checklist)

---

## 12. Related Standards

This document complements:

- **checklist-standards.md**: Defines verification checklists (the counterpart to lab guides)
- **project-standards.md**: Defines resource naming conventions
- **bicep-standards.md**: Specifies required tags and IaC patterns
- **powershell-standards.md**: PowerShell script conventions

**Rule of Thumb**: If it **teaches or explains**, it belongs in the lab guide. If it **verifies or assesses**, it belongs in the checklist.
