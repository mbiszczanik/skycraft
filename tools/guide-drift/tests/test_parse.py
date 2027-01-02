"""Unit tests for parse.py's reading of one list item: which searches are the Portal's global
search and which are a blade's own search box (issue #189), which '- Label: value' items with
a plain label are fields (issue #198), which field values are not text to type (issue #202),
which lists and tables are checks for the Expected Result rather than steps (issues #224 and
#246), which code spans in a navigation chain are resources to open (issues #199 and #250),
which chains pick a field's value and where a chain ends (issue #250), which option of a
step is read (issue #201), and which captions describe rather than instruct, in which lab a
caption is no label, and that items outside every option are read (issue #203), and which
labels a verb gives a check box state (issue #296). The full guides and the other parser rules are covered
by tests/Guide-Drift-Parser.Tests.ps1. Run from the repository root:

    python -B -m unittest discover -s tools/guide-drift/tests -v
"""
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import parse  # noqa: E402
import recording  # noqa: E402


def without_place(item: dict | None) -> dict | None:
    """`item` with the 'within' key left out: most tests of 'Under **X**, ...' are about the labels."""
    return item if item is None else {key: value for key, value in item.items() if key != "within"}


class SearchScopeTests(unittest.TestCase):
    def item(self, text: str) -> dict | None:
        return parse.list_item(text, 7)

    def test_a_search_that_names_the_portal_is_global(self) -> None:
        for text, label in (('Search for **"Microsoft Entra ID"** in the search bar', "Microsoft Entra ID"),
                            ("Search for **Microsoft Entra ID** in the top search bar", "Microsoft Entra ID"),
                            ("Search for **Policy** in the global search", "Policy"),
                            ('In **Azure Portal**, search for **"Resource groups"**', "Resource groups"),
                            ("In Azure Portal, search for **Advisor**", "Advisor"),
                            ("In the Azure Portal, search for **Bastions**.", "Bastions"),          # #646
                            ("In the **Azure Portal**, search for **Container registries**", "Container registries"),
                            ('Search for **"Network Watcher"** in Azure Portal', "Network Watcher")):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), {"kind": "search", "labels": [label], "scope": "global", "line": 7})

    def test_any_other_search_is_the_open_blades(self) -> None:
        for text, label in (('Search for **"Owner"**', "Owner"),
                            ("Search for **“Malfurion Stormrage”**", "Malfurion Stormrage"),
                            ("Search for **Backup vaults**.", "Backup vaults")):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), {"kind": "search", "labels": [label], "scope": "blade", "line": 7})

    def test_search_for_and_select_and_searches_with_more_after_them_stay_clicks(self) -> None:
        for text, labels in (("Search for and select **Malfurion Stormrage**", ["Malfurion Stormrage"]),
                             ('Search for **"Khadgar Archmage"** (individual user)', ["Khadgar Archmage"]),
                             ("In Azure Portal, search for **SSH keys** and click **+ Create**", ["SSH keys", "+ Create"]),
                             ("Open **Settings** and search for **Advanced**", ["Settings", "Advanced"])):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), {"kind": "action", "labels": labels, "line": 7})


class PlainLabelFieldTests(unittest.TestCase):
    """'- Label: value' with a plain label is a field when the value starts with a bold or code
    span (#198). Most texts here are list items from the guides."""

    def item(self, text: str) -> dict | None:
        return parse.list_item(text, 7)

    def field(self, label: str, value: str) -> dict:
        return {"kind": "field", "label": label, "value": value, "line": 7}

    def test_a_bold_or_code_value_makes_a_field(self) -> None:
        for text, label, value in (("Lock type: **Delete**", "Lock type", "Delete"),
                                   ("Name: `rg-test-no-tag`", "Name", "rg-test-no-tag"),
                                   ("Retention (days): **7**", "Retention (days)", "7"),
                                   ("Check every: **1 minute**", "Check every", "1 minute"),
                                   ("Type: **Virtual Machine**", "Type", "Virtual Machine"),
                                   ("Resource: `dev-skycraft-swc-auth-vm`", "Resource", "dev-skycraft-swc-auth-vm")):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), self.field(label, value))

    def test_the_value_is_the_span_and_a_remark_after_it_is_dropped(self) -> None:
        for text, label, value in (("Name: `staging`.", "Name", "staging"),
                                   ("Public IP: `prod-skycraft-swc-lb-pip` (use existing)", "Public IP", "prod-skycraft-swc-lb-pip"),
                                   ("Remote IP: **8.8.8.8** (Example external IP)", "Remote IP", "8.8.8.8"),
                                   ("Policy sub-type: **Enhanced**. Azure defaults VM deployments to Trusted Launch, and a", "Policy sub-type", "Enhanced"),
                                   ("Anonymous access level: **Private (no anonymous access)** - the dropdown still offers Blob and Container, but leave it at Private",
                                    "Anonymous access level", "Private (no anonymous access)"),
                                   ("Region: **Sweden Central** (the wizard defaults to East US; `Test-Lab.ps1` looks under `NetworkWatcher_swedencentral`)",
                                    "Region", "Sweden Central"),
                                   ("Resource: `prod-skycraft-swc-auth-vm` *(if Lab 3.2 prod environment was deployed)*", "Resource", "prod-skycraft-swc-auth-vm")):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), self.field(label, value))

    def test_a_bold_value_loses_code_marks_as_with_a_bold_label(self) -> None:
        self.assertEqual(self.item("Name: **`dev-skycraft-swc-rg`**"), self.field("Name", "dev-skycraft-swc-rg"))
        self.assertEqual(self.item("**Name**: **`dev-skycraft-swc-rg`**"), self.field("Name", "dev-skycraft-swc-rg"))

    def test_a_menu_group_the_guide_says_to_expand_is_no_step(self) -> None:
        # #651, 2.2.21: as a step it matched the top bar's 'Settings' button.
        chain = ("Navigate to `dev-skycraft-swc-vnet` → **Settings** (expand it if it is collapsed) "
                 "→ **Subnets** → **DatabaseSubnet**")
        self.assertEqual(parse.list_item(chain, 1)["labels"], ["dev-skycraft-swc-vnet", "Subnets", "DatabaseSubnet"])
        self.assertEqual(parse.list_item("Click **Monitoring** (expand it if it is collapsed), click **Metrics**",
                                         1)["labels"], ["Metrics"])
        self.assertEqual(parse.list_item("Click **Monitoring**, then click **Metrics**", 1)["labels"],
                         ["Monitoring", "Metrics"])

    def test_a_label_with_an_underscore_is_not_a_plain_label(self) -> None:
        # An underscore marks italics ('_Note_:') or an identifier, never a Portal label.
        for text in ("_Note_: `this` is a caption", "resource_group: `dev-skycraft-swc-rg`"):
            with self.subTest(text=text):
                self.assertIsNone(self.item(text))

    def test_a_plain_text_value_is_not_a_field(self) -> None:
        # Nearly every plain value in the guides is a line of a list to check, not a form.
        for text in ("Name: Malfurion Stormrage",
                     "Address space: 10.0.0.0/16",
                     "Compliance state: Compliant, Non-compliant, Not started",
                     "Priority 100: Allow SSH (22) from Bastion (10.0.0.0/26)",
                     "Subscription: yours",
                     "Source ASG: Select `dev-skycraft-swc-asg-auth` and `dev-skycraft-swc-asg-world`"):
            with self.subTest(text=text):
                self.assertIsNone(self.item(text))

    def test_an_instruction_before_the_colon_is_not_a_label(self) -> None:
        for text, expected in (("Enter: `10.0.0.0/16`", None),
                               ("Add tag: `Environment` = `Test`", None),
                               ("Select your VM: `dev-skycraft-swc-auth-vm`.", None),
                               ("Choose resource group: `prod-skycraft-swc-rg`", None),
                               ("Create new private DNS zone: `privatelink.blob.core.windows.net`", None),
                               ("Link to VNet: `prod-skycraft-swc-vnet`", None),
                               ("Type the VMSS name to confirm: `prod-skycraft-swc-world-vmss`", None),
                               ("Navigate to the newly created NSG: **dev-skycraft-swc-auth-nsg**",
                                {"kind": "action", "labels": ["dev-skycraft-swc-auth-nsg"], "line": 7}),
                               ('Search for: **"Require a tag on resource groups"**',
                                {"kind": "action", "labels": ["Require a tag on resource groups"], "line": 7})):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), expected)

    def test_captions_and_prose_are_not_fields(self) -> None:
        for text in ("Example: `skycraft-auth-123.swedencentral.azurecontainer.io`",
                     "Note: `this` is a caption",
                     "_Note: This subnet was created in Lab 2.1 specifically for this purpose._",
                     "Download from [https://azure.microsoft.com/features/storage-explorer/](https://azure.microsoft.com/features/storage-explorer/)",
                     "See https://`example`",
                     "Once the deployment finishes the Portal shows its name: `skycraft-vm`"):
            with self.subTest(text=text):
                self.assertIsNone(self.item(text))

    def test_several_bold_spans_after_the_label_stay_clicks(self) -> None:
        # A chain after the label is the way to pick its value (#250): PickerChainTests.
        for text, labels in (("Logs: **StorageRead** and **StorageWrite**.", ["StorageRead", "StorageWrite"]),
                             ("Frequency: **Daily** at **02:00 AM**.", ["Daily", "02:00 AM"])):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), {"kind": "action", "labels": labels, "line": 7})

    def test_a_bold_label_still_takes_the_whole_value(self) -> None:
        self.assertEqual(self.item("**Policy enforcement**: Enabled"), self.field("Policy enforcement", "Enabled"))
        self.assertEqual(self.item("**Region**: **Sweden Central** (recommended)"), self.field("Region", "Sweden Central (recommended)"))


class ChainResourceTests(unittest.TestCase):
    """A chain step that is one code span names a resource to open (#199): a label in its place,
    its index in '"resources"'. The texts are list items from the guides, from the lab named."""

    def item(self, text: str) -> dict | None:
        return parse.list_item(text, 7)

    def navigation(self, labels: list[str], resources: list[int], anywhere: bool = False) -> dict:
        return {"kind": "navigation", **({"fromAnywhere": True} if anywhere else {}), "labels": labels,
                "resources": resources, "line": 7}

    def test_a_code_span_step_is_a_resource_in_its_place_in_the_chain(self) -> None:
        for text, labels, resources, anywhere in (
                ("Navigate to **Load balancers** → `dev-skycraft-swc-lb` → **Backend pools**",            # 3.2.13
                 ["Load balancers", "dev-skycraft-swc-lb", "Backend pools"], [1], True),
                ("Navigate to `prodskycraftswcsa` → **Security + networking** → **Encryption**",          # 4.1.8
                 ["prodskycraftswcsa", "Security + networking", "Encryption"], [0], False),
                ("Navigate to `prodskycraftswcsa` → **Containers** → `game-assets`",                      # 4.2.11
                 ["prodskycraftswcsa", "Containers", "game-assets"], [0, 2], False),
                ("Navigate to **Virtual Networks** > `prod-skycraft-swc-vnet` > **Subnets**.",            # 4.4.1
                 ["Virtual Networks", "prod-skycraft-swc-vnet", "Subnets"], [1], True),
                ("Go to **Data storage** > **Containers** > `scripts` (or any container).",              # 4.4.3
                 ["Data storage", "Containers", "scripts"], [2], True),
                ("Open `platform-skycraft-swc-rsv` → **Monitoring** → **Diagnostic settings**",           # 5.2.8
                 ["platform-skycraft-swc-rsv", "Monitoring", "Diagnostic settings"], [0], False),
                ("**+ Add sources** → **Azure endpoints** → select `prod-skycraft-swc-auth-vm` → **Add endpoints**.",  # 5.3.6
                 ["+ Add sources", "Azure endpoints", "prod-skycraft-swc-auth-vm", "Add endpoints"], [2], False)):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), self.navigation(labels, resources, anywhere))

    def test_only_a_chain_that_starts_navigate_to_or_go_to_a_bold_label_is_from_anywhere(self) -> None:
        # #689: 2.3.19's first label is opened by the Portal's search when it is not on screen.
        self.assertTrue(self.item("Navigate to **Private DNS zones** → **skycraft.internal**").get("fromAnywhere"))
        self.assertTrue(self.item("Navigate to **Virtual networks**.").get("fromAnywhere"))         # 2.1.9, an action
        self.assertNotIn("fromAnywhere", self.item("Navigate to **Overview** and click **Refresh**"))
        for text in ("In the left menu, click **Settings** → **Locks**",
                     "Navigate to `prodskycraftswcsa` → **Containers**",          # a resource: open_resource searches
                     "Click **Overview** → **+ Backup**"):
            with self.subTest(text=text):
                self.assertNotIn("fromAnywhere", self.item(text))

    def test_one_bold_label_and_a_resource_make_a_navigation(self) -> None:
        self.assertEqual(self.item("Navigate to **Virtual machines** → `dev-skycraft-swc-world-vm`"),     # 3.2.14
                         self.navigation(["Virtual machines", "dev-skycraft-swc-world-vm"], [1], anywhere=True))
        self.assertEqual(self.item("Open `skycraft-config` → `common` → select `config.txt`"),           # 4.3.6
                         self.navigation(["skycraft-config", "common", "config.txt"], [0, 1, 2]))

    def test_a_resource_name_alone_or_outside_a_chain_is_no_item(self) -> None:
        for text in ("Navigate to `prodskycraftswcsa`",
                     "Try to delete `dev-skycraft-swc-rg` → Should fail (Contributor can't delete RGs)",   # 1.2.13
                     "`dev-skycraft-swc-rg` → Should succeed"):
            with self.subTest(text=text):
                self.assertIsNone(self.item(text))

    def test_a_code_span_with_more_in_its_step_is_a_value_or_prose(self) -> None:
        # 'select the modified `config.txt`' is a file on the learner's disk in an upload pane, not
        # a Portal element (#250): the words between the verb and the span keep it unread.
        for text, kind, labels, extra in (
                ("Click **+ Add directory** → Name: `common` → **OK**", "navigation", ["+ Add directory", "OK"], {}),   # 4.3.4
                ("Back in the Portal, click **Upload** → select the modified `config.txt` → check **Overwrite if "
                 "files already exist** → **Upload**", "navigation", ["Upload", "Overwrite if files already exist", "Upload"],
                 {"checked": [1]}),                                                         # the check box: StateVerbTests
                ("**Test groups** → **+ Add test group** → Test group name: `hub-spoke-ssh`",                     # 5.3.6
                 "navigation", ["Test groups", "+ Add test group"], {})):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), {"kind": kind, "labels": labels, **extra, "line": 7})

    def test_a_separator_inside_a_code_or_bold_span_does_not_split_a_step(self) -> None:
        # A split at the arrow inside the second code span would cut the step in the middle of that
        # span, and the step would name no resource.
        self.assertEqual(self.item("**Load balancers** → `dev-skycraft-swc-lb` (traffic flows `lb → vm`)"),
                         self.navigation(["Load balancers", "dev-skycraft-swc-lb"], [1]))
        self.assertEqual(self.item("Check that **Monitoring** shows `10.0.0.0/8 → None`"),
                         {"kind": "action", "labels": ["Monitoring"], "line": 7})
        self.assertEqual(self.item("**Settings > Advanced** → `dev-vm`"),
                         self.navigation(["Settings > Advanced", "dev-vm"], [1]))

    def test_a_name_of_nothing_but_spaces_is_no_resource(self) -> None:
        for text in ("Open **A** → ` `", "Open **A** → `\t`"):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), {"kind": "action", "labels": ["A"], "line": 7})

    def test_a_sentence_before_a_colon_is_no_field_label(self) -> None:
        # 5.2.3: '02:00:' has no space after its first colon, so the text before it is no plain
        # label. Written '2 AM:', it is one of more than six words, which is no field label either
        # (#250): the chain is a navigation and the VM stays its resource.
        for time_of_day in ("02:00", "2 AM"):
            with self.subTest(time_of_day=time_of_day):
                self.assertEqual(self.item(f"Run the first backup now instead of waiting for {time_of_day}: "
                                           "**Protected items** → **Backup items** → **Azure Virtual Machine** → "
                                           "`dev-skycraft-swc-auth-vm` → **Backup now** → **OK**."),
                                 self.navigation(["Protected items", "Backup items", "Azure Virtual Machine",
                                                  "dev-skycraft-swc-auth-vm", "Backup now", "OK"], [3]))

    def test_a_long_step_is_read_in_linear_time(self) -> None:
        # Two '\s*' around an optional group took about 300 s on the first of these (#199).
        for space in (" ", "\t"):
            for text in ("**A** → `x`" + space * 100_000 + "`y`",
                         "**A** → `" + space * 100_000 + "x` junk",
                         "**A** → `" + "x" * 100_000 + "` junk",
                         "**A** → `x` (" + "y" * 100_000 + ")" + space * 100_000 + "junk",
                         "**A** → Navigate" + space * 100_000 + "to" + space * 100_000 + "x"):
                with self.subTest(space=repr(space), text=text[:12]):
                    started = time.perf_counter()
                    self.assertEqual(self.item(text), {"kind": "action", "labels": ["A"], "line": 7})
                    self.assertLess(time.perf_counter() - started, 2)


class PickerChainTests(unittest.TestCase):
    """'Label: **A** → `x`' with a plain label is the field Label whose value is picked through
    the chain (#250): a navigation item with '"field": "Label"', its labels and resource names
    the chain's elements. The texts are list items from the guides, from the lab named."""

    def item(self, text: str) -> dict | None:
        return parse.list_item(text, 7)

    @staticmethod
    def picker(field: str, labels: list[str], resources: list[int] | None = None) -> dict:
        item = {"kind": "navigation", "field": field, "labels": labels}
        if resources:
            item["resources"] = resources
        item["line"] = 7
        return item

    @staticmethod
    def navigation(labels: list[str], resources: list[int] | None = None) -> dict:
        item = {"kind": "navigation", "labels": labels}
        if resources:
            item["resources"] = resources
        item["line"] = 7
        return item

    def test_a_chain_after_a_plain_label_picks_the_fields_value(self) -> None:
        for text, field, labels, resources in (
                ("Destination: **Send to Log Analytics workspace** → `platform-skycraft-swc-law`.",
                 "Destination", ["Send to Log Analytics workspace", "platform-skycraft-swc-law"], [1]),
                ("Flow log type: **Virtual network** → **+ Select target resource** → **Virtual network** → "
                 "`prod-skycraft-swc-vnet` → **Confirm selection**",                                             # 5.3.5
                 "Flow log type", ["Virtual network", "+ Select target resource", "Virtual network",
                                   "prod-skycraft-swc-vnet", "Confirm selection"], [3]),
                ("Backup policy: `SkyCraft-Blob-Policy` → **Select**",
                 "Backup policy", ["SkyCraft-Blob-Policy", "Select"], [0]),
                ("Flow log type: **Virtual network** → **+ Select target resource** → **Confirm selection**",
                 "Flow log type", ["Virtual network", "+ Select target resource", "Confirm selection"], None)):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), self.picker(field, labels, resources))

    def test_a_label_that_is_no_field_leaves_a_navigation(self) -> None:
        # An instruction, a lead-in ('In the portal:', 'Check permissions:', 'Verify ...:'), a
        # caption or a sentence before the colon names no field: the chain is a navigation, and
        # its resource names are read as in any other (#199).
        for text, labels, resources in (
                ("Select your VM: **Virtual machines** → `dev-skycraft-swc-auth-vm`",
                 ["Virtual machines", "dev-skycraft-swc-auth-vm"], [1]),
                ("In the portal: **Backup policies** → `SkyCraft-Daily-Prod` → **Modify**",                    # 5.2
                 ["Backup policies", "SkyCraft-Daily-Prod", "Modify"], [1]),
                ("Check permissions: **Subscription** → **Access control (IAM)** → **Check access**",          # 1.3
                 ["Subscription", "Access control (IAM)", "Check access"], None),
                ("Verify your own role: **Subscriptions** → **Access control (IAM)** → **Check access**",      # 1.2
                 ["Subscriptions", "Access control (IAM)", "Check access"], None),
                ("Note: **Subnets** → `WorldSubnet`", ["Subnets", "WorldSubnet"], [1]),
                ("Once the vault and the account both exist and the roles have propagated: **Backup** → `x`",
                 ["Backup", "x"], [1])):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), self.navigation(labels, resources))

    def test_a_verb_phrase_before_the_colon_is_no_field_label(self) -> None:
        # An instruction that INSTRUCTION does not list ('Increase the quota:', 4.3) or a sentence
        # whose verb reports what happens ('Azure creates:', 2.3; 'Progress shows:', 2.2).
        for text, expected in (
                ("Increase the quota: **File shares** → select share → **Edit quota**",
                 self.navigation(["File shares", "Edit quota"])),
                ("Request quota increase: **Subscriptions** → **Usage + quotas**",
                 self.navigation(["Subscriptions", "Usage + quotas"])),
                ("Progress shows: **Validating** → **Deploying** → **Complete**",
                 self.navigation(["Validating", "Deploying", "Complete"])),
                ("Azure creates: `dev-world-01.skycraft.internal` → 10.1.2.10", None)):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), expected)

    def test_a_portal_label_that_starts_with_a_verb_is_still_a_field(self) -> None:
        # 'Assign access to' (the IAM Members tab) and 'Use existing' are the Portal's own labels.
        for text, field, labels in (
                ("Assign access to: **Managed identity** → **+ Select members**",
                 "Assign access to", ["Managed identity", "+ Select members"]),
                ("Use existing: **Yes** → **Select**", "Use existing", ["Yes", "Select"])):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), self.picker(field, labels))

    def test_a_value_that_is_not_one_span_leaves_a_navigation(self) -> None:
        # The first step after the label must be the value, a bold or code span alone.
        self.assertEqual(self.item("For each role above: select the role → **Assign access to: Managed identity** → "   # 5.2.5 before #203
                                   "pick the `platform-skycraft-swc-bv` Backup Vault → **Review + assign**."),
                         self.navigation(["Assign access to: Managed identity", "platform-skycraft-swc-bv",
                                          "Review + assign"], [1]))
        self.assertEqual(self.item("Destination: send to **Log Analytics** → `platform-skycraft-swc-law`"),
                         self.navigation(["Log Analytics", "platform-skycraft-swc-law"], [1]))

    def test_a_single_value_after_a_plain_label_is_still_a_field(self) -> None:
        self.assertEqual(self.item("Destination table: **Resource specific**."),
                         {"kind": "field", "label": "Destination table", "value": "Resource specific", "line": 7})

    def test_a_value_after_a_verb_is_a_click(self) -> None:
        # 5.2.8: the destination table is a radio group the runner cannot set as a field (#294),
        # so the guide words it as a click on the radio button.
        self.assertEqual(self.item("Destination table: select **Resource specific**."),
                         {"kind": "action", "labels": ["Resource specific"], "line": 7})


class WordedResourceTests(unittest.TestCase):
    """A chain step with words around its code span still names a resource (#250): 'Browse to
    `x`', 'Open `x` share', 'pick the `x` Backup Vault'. A path after 'Browse to' opens each
    segment in turn."""

    def item(self, text: str) -> dict | None:
        return parse.list_item(text, 7)

    @staticmethod
    def navigation(labels: list[str], resources: list[int]) -> dict:
        return {"kind": "navigation", "labels": labels, "resources": resources, "line": 7}

    def test_a_verb_and_a_kind_around_the_span_are_dropped(self) -> None:
        for text, labels, resources in (
                ("Open `skycraft-config` share → **Connect**", ["skycraft-config", "Connect"], [0]),             # 4.3.8 before #203
                ("**Access control (IAM)** → pick the `platform-skycraft-swc-bv` Backup Vault → **Select**",
                 ["Access control (IAM)", "platform-skycraft-swc-bv", "Select"], [1]),
                ("Navigate to the `prodskycraftswcsa` storage account → **Containers**",
                 ["prodskycraftswcsa", "Containers"], [0]),
                ("**Containers** → Browse to `game-assets` → **Upload**", ["Containers", "game-assets", "Upload"], [1])):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), self.navigation(labels, resources))

    def test_a_path_opens_each_segment_in_turn(self) -> None:
        self.assertEqual(self.item("Browse to `common/config.txt` → click **⋯** → **Restore**"),     # 4.3.6 before #203
                         self.navigation(["common", "config.txt", "⋯", "Restore"], [0, 1]))
        self.assertEqual(self.item("**File shares** → Browse to `skycraft-config/common` → **Upload**"),
                         self.navigation(["File shares", "skycraft-config", "common", "Upload"], [1, 2]))

    def test_a_name_with_a_slash_is_one_name_without_browse_to(self) -> None:
        # An address range, a resource type, a file named in a chain: no path to open in turn.
        for name in ("10.0.0.0/16", "Microsoft.Storage/storageAccounts", "common/config.txt"):
            with self.subTest(name=name):
                self.assertEqual(self.item(f"**A** → `{name}`"), self.navigation(["A", name], [1]))
                self.assertEqual(self.item(f"Open `{name}` → **A**"), self.navigation([name, "A"], [0]))

    def test_an_address_or_a_drive_is_no_path(self) -> None:
        self.assertEqual(self.item("**Browse** → Browse to `https://devskycraftswcsa.blob.core.windows.net/public-demo`"),
                         self.navigation(["Browse", "https://devskycraftswcsa.blob.core.windows.net/public-demo"], [1]))
        self.assertEqual(self.item("Browse to `C:/temp/x` → **A**"), self.navigation(["C:/temp/x", "A"], [0]))

    def test_a_span_with_other_words_is_still_no_resource(self) -> None:
        for text in ("`skycraft-config` share → **Connect**",              # a kind needs a verb before the span
                     "Open `template.json` in Portal → **Connect**",         # a place, not a kind
                     "Open `template.json` in VS Code → **Connect**",
                     "select the modified `config.txt` → **Connect**",       # 4.3.6: a file on the learner's disk
                     "Open `a` and `b` → **Connect**",
                     "Open `x` as admin → **Connect**",
                     "Open `x` by name → **Connect**",
                     "Open `x` under Settings → **Connect**",
                     "Open `x` over there → **Connect**",
                     "Open `x` below → **Connect**",
                     "Open `x` next → **Connect**"):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), {"kind": "action", "labels": ["Connect"], "line": 7})

    def test_a_long_step_is_read_in_linear_time(self) -> None:
        n = 100_000
        for space in (" ", "\t"):
            for text in ("**A** → Open `x`" + space * n + "!",
                         "**A** → Open `x` " + "y" * n + "!",
                         "**A** → Open `x` y" + space * n + "z" + space * n + "!",
                         "**A** → Pick the" + space * n + "!",
                         "**A** → Open the" + space * n + "the `x` !",
                         "**A** → `" + "x/" * n + "` junk",
                         "**A** → `x`" + (space + "y") * n + "!"):
                with self.subTest(space=repr(space), text=text[:14]):
                    started = time.perf_counter()
                    self.assertEqual(self.item(text), {"kind": "action", "labels": ["A"], "line": 7})
                    self.assertLess(time.perf_counter() - started, 2)


class ChainSentenceTests(unittest.TestCase):
    """A chain ends at the first full stop that ends a sentence after its first separator (#250):
    what follows describes the blade, it is not part of the way there."""

    def item(self, text: str) -> dict | None:
        return parse.list_item(text, 7)

    def test_the_sentence_after_the_chain_is_not_read(self) -> None:
        self.assertEqual(self.item("`public-demo` → **Change access level**. The **Anonymous access level** dropdown "    # 4.2.12
                                   "lists **Private (no anonymous access)**, **Blob (anonymous read access for blobs "
                                   "only)** and **Container (anonymous read access for containers and blobs)** - the "
                                   "portal offers all three even with the account switch off."),
                         {"kind": "navigation", "labels": ["public-demo", "Change access level"], "resources": [0],
                          "line": 7})

    def test_an_instruction_or_another_chain_after_the_full_stop_is_read(self) -> None:
        for text, labels in (("**A** → **B**. Click **Save**.", ["A", "B", "Save"]),
                             ("**A** → **B**. Then **C** → **D**.", ["A", "B", "C", "D"]),
                             ("**A** → **B**. Select **C**. The **D** blade opens.", ["A", "B", "C"]),
                             ("**A** → **B**. The **C** list shows. Click **Save**.", ["A", "B"])):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), {"kind": "navigation", "labels": labels, "line": 7})

    def test_a_sentence_before_the_chain_is_read_as_before(self) -> None:
        self.assertEqual(self.item("Wait for the deployment. Then go to **A** → **B**. The **C** blade opens."),
                         {"kind": "navigation", "labels": ["A", "B"], "line": 7})

    def test_a_full_stop_inside_a_span_an_abbreviation_or_a_number_ends_nothing(self) -> None:
        for text, labels in (("**Step 1. Basics** → **Next**. Done.", ["Step 1. Basics", "Next"]),
                             ("**A** → `v1. Final` → **B**", ["A", "v1. Final", "B"]),
                             ("**A** → the first one, e.g. **B**", ["A", "B"]),
                             ("**A** → **B** (i.e. **C**)", ["A", "B", "C"]),
                             ("**A** → **B** etc. **C**", ["A", "B", "C"]),
                             ("**A** → **B** vs. **C**", ["A", "B", "C"]),
                             ("**A** → **B**... **C**", ["A", "B", "C"]),
                             ("**A** → **Version 1.2** → **D**", ["A", "Version 1.2", "D"])):
            with self.subTest(text=text):
                self.assertEqual(self.item(text)["labels"], labels)

    def test_a_span_with_a_full_stop_can_end_the_chain(self) -> None:
        # A full stop inside the last span is masked: the span is read whole, not cut at its stop.
        self.assertEqual(self.item("**A** → **Step 1. Basics**"),
                         {"kind": "navigation", "labels": ["A", "Step 1. Basics"], "line": 7})
        self.assertEqual(self.item("**A** → `v1. Final`"),
                         {"kind": "navigation", "labels": ["A", "v1. Final"], "resources": [1], "line": 7})

    def test_a_long_item_is_read_in_linear_time(self) -> None:
        # Each full stop once looked at the whole rest of the item: 35 s and 10 s (#250 review).
        n = 100_000
        for text, labels in (("**A** → **B**" + ". Click" * n, ["A", "B"]),
                             ("**A** → " + "x. → " * n, ["A"])):
            with self.subTest(text=text[:16]):
                started = time.perf_counter()
                self.assertEqual(self.item(text)["labels"], labels)
                self.assertLess(time.perf_counter() - started, 2)

    def test_an_item_without_a_chain_is_read_whole(self) -> None:
        self.assertEqual(self.item("Click **Save**. The **Overview** opens."),
                         {"kind": "action", "labels": ["Save", "Overview"], "line": 7})


class LiteralValueTests(unittest.TestCase):
    """A field value that is an instruction or a placeholder is marked '"literal": false' (#202).
    The values are the guides' own, from the lab named."""

    INSTRUCTIONS = (
        'Click the "..." button',                                        # 1.3.5
        'Search for "Allowed locations"',                                # 1.3.8
        "Select:",                                                       # 1.3.8, a list follows
        "(leave blank for now)",                                         # 1.3.15
        "Enter your email address",                                      # 1.3.15
        "[IP of dev-skycraft-swc-lb-pip]",                               # 2.3.2
        "[Your subscription]",                                           # 1.2-3.2
        "Your subscription",                                             # 1.3, 3.2-4.1
        "malfurion.stormrage@[yourtenant].onmicrosoft.com",              # 1.1, placeholder
        "skycraft-auth-[uniqueID] (must be globally unique in the region)",  # 3.3.4
        "Leave default",                                                 # 3.2.5
        "Browse to your private key file (skycraft-dev for option A)",   # 3.2.15
        "Paste your skycraft-dev.pub key",                               # 3.2.29
        "Create a container named app-backups",                          # 3.4.13
        "Select DevRevokePolicy",                                        # 4.4.4
        "uncheck Use workspace created by connection monitor and select platform-skycraft-swc-law",  # 5.3.6
        "leave unchecked. Click Review + create → Create",               # 5.3.6
        "Leave checked and select platform-skycraft-swc-law",            # more after the state
        "Check Enable auto-shutdown",                                     # a word after the verb
    )
    LITERALS = (
        "SkyCraft-Admins", "Sweden Central (or your preferred region)", "",
        # check box states, applied to a check box (fill_field), never typed
        "Uncheck", "checked", "Check", "✅ Checked", "☐ Unchecked", "❌ Disabled (for dev, you may enable)",
        "Leave checked", "leave unchecked", "Leave Unchecked ",             # a bare 'leave' state
        "Uncheck (default)", "Check (recommended)",                       # a remark, not a word, after the verb
        # the Portal's own options, which start with a verb
        "Create new", "Disable", "Allow", "Enable public access from all networks", "Use existing public key",
        "Apply rule to all blobs in your storage account", "Do not clone settings", "Limit blobs with filters",
        "Scale based on a metric", "Increase count by", "Selected networks",
    )

    def test_instructions_and_placeholders_are_not_literal(self) -> None:
        for value in self.INSTRUCTIONS:
            with self.subTest(value=value):
                self.assertFalse(parse.value_is_literal(value))

    def test_values_to_type_or_pick_and_check_box_states_are_literal(self) -> None:
        for value in self.LITERALS:
            with self.subTest(value=value):
                self.assertTrue(parse.value_is_literal(value))

    def test_a_list_item_field_carries_the_mark_only_when_it_is_not_literal(self) -> None:
        for text, label, value, literal in (('**Scope**: Click the "..." button', "Scope", 'Click the "..." button', False),
                                            ("**Allowed locations**: Select:", "Allowed locations", "Select:", False),
                                            ("**Stored access policy**: Select `DevRevokePolicy`.", "Stored access policy",
                                             "Select DevRevokePolicy", False),
                                            ("**Insecure connections** : `Uncheck`", "Insecure connections", "Uncheck", True),
                                            ("**Enable traffic analytics**: checked", "Enable traffic analytics", "checked", True),
                                            ("Lock type: **Delete**", "Lock type", "Delete", True)):
            with self.subTest(text=text):
                expected = {"kind": "field", "label": label, "value": value, "line": 7}
                if not literal:
                    expected["literal"] = False
                self.assertEqual(parse.list_item(text, 7), expected)

    def test_a_form_table_row_carries_the_mark_and_a_tag_row_never_does(self) -> None:
        lines = list(enumerate(["| Field | Value |", "| --- | --- |", "| Name | `dev` |",
                                "| IP address | [IP of dev-skycraft-swc-lb-pip] |", "",
                                "| Tag | Value |", "| --- | --- |", "| Owner | [your name] |"], start=1))
        items, _ = parse.parse_items(lines)
        self.assertEqual(items, [
            {"kind": "field", "label": "Name", "value": "dev", "line": 3},
            {"kind": "field", "label": "IP address", "value": "[IP of dev-skycraft-swc-lb-pip]", "line": 4,
             "literal": False},
            {"kind": "tag", "name": "Owner", "value": "[your name]", "line": 8}])


class CheckListTests(unittest.TestCase):
    """A list introduced by 'verify:' or by an Expected Result whose text ends with a colon is a
    list of checks (#224): its items are never step items and their text extends the step's
    Expected Result. The fixtures copy the shapes of 2.2.11, 2.3.19, 4.1.2 and 4.1.11."""

    def step(self, markdown: str) -> tuple[list[dict], str | None]:
        """Items without the check items and the Expected Result with the check texts joined to
        it (the view of #224) of the one step in markdown (its heading is line 1). The check
        items themselves are asserted in CheckItemTests."""
        body = parse.split_steps(parse.strip_hidden(markdown.splitlines()))[0]["body"]
        items, expected, _, _ = parse.read_step(body)
        checks = [i["text"] for i in items if i["kind"] == "check"]
        return [i for i in items if i["kind"] != "check"], parse.join_checks(expected, checks)

    def test_the_nested_items_of_a_numbered_verify_item_are_checks_not_fields(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: Verify\n"
            "\n"
            "1. Click **platform-skycraft-swc-bas**\n"
            "2. Verify:\n"
            "   - Status: **Succeeded**\n"
            "   - Virtual network: `platform-skycraft-swc-vnet`\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["platform-skycraft-swc-bas"], "line": 3}])
        self.assertEqual(expected, "Status: Succeeded; Virtual network: platform-skycraft-swc-vnet")

    def test_in_x_verify_keeps_the_click_on_x(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: Verify\n"
            "\n"
            "1. In **Configuration**, verify:\n"
            "   - Allow Blob anonymous access: **Disabled**\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["Configuration"], "line": 3}])
        self.assertEqual(expected, "Allow Blob anonymous access: Disabled")

    def test_the_list_after_an_expected_result_ending_in_verify_follows_its_text(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: Create\n"
            "\n"
            "1. Click **Create**\n"
            "\n"
            "**Expected Result**: Deployment succeeds. Navigate to the resource to verify:\n"
            "\n"
            "- Name: `platformskycraftswcsa`\n"
            "- Location: Sweden Central\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["Create"], "line": 3}])
        self.assertEqual(expected, "Deployment succeeds. Navigate to the resource to verify: "
                                   "Name: platformskycraftswcsa; Location: Sweden Central")

    def test_an_expected_result_ending_in_a_colon_with_no_list_keeps_its_text(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: Create\n"
            "\n"
            "**Expected Result**: Rows appear in the workspace:\n"
            "\n"
            "Then continue:\n"
            "\n"
            "1. Click **Next**\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["Next"], "line": 7}])
        self.assertEqual(expected, "Rows appear in the workspace:")

    def test_the_checks_follow_an_expected_result_ending_in_a_full_stop_after_a_space(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: Verify\n"
            "\n"
            "1. Click **Overview**\n"
            "2. Verify:\n"
            "   - Status: **Succeeded**\n"
            "\n"
            "**Expected Result**: Bastion is operational.\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["Overview"], "line": 3}])
        self.assertEqual(expected, "Bastion is operational. Status: Succeeded")

    def test_checks_join_a_text_after_a_space_or_without_closing_punctuation_after_a_semicolon(self) -> None:
        for text, joined in (("Bastion is operational.", "Bastion is operational. A; B"),
                             ("Shows!", "Shows! A; B"), ("Is it running?", "Is it running? A; B"),
                             ("Two files created:", "Two files created: A; B"),
                             ("Bastion is operational", "Bastion is operational; A; B"),
                             ("`skycraft-vm` is listed", "`skycraft-vm` is listed; A; B"),
                             ("", "A; B"), (None, "A; B")):
            with self.subTest(text=text):
                self.assertEqual(parse.join_checks(text, ["A", "B"]), joined)
        self.assertEqual(parse.join_checks("Bastion is operational.", []), "Bastion is operational.")
        self.assertIsNone(parse.join_checks(None, []))

    def test_a_verify_list_ends_at_the_next_numbered_item_even_after_a_blank_line(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: Verify\n"
            "\n"
            "3. Verify:\n"
            "\n"
            "   - Virtual network links: 3\n"
            "\n"
            "   - Record sets: **2**\n"
            "\n"
            "4. Click **Record sets**\n"
            "5. Name: **dev-db**\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["Record sets"], "line": 9},
                                 {"kind": "field", "label": "Name", "value": "dev-db", "line": 10}])
        self.assertEqual(expected, "Virtual network links: 3; Record sets: 2")

    def test_a_verify_line_that_is_not_a_list_item_takes_the_list_right_after_it(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: Verify\n"
            "\n"
            "Verify:\n"
            "\n"
            "- Status: **Succeeded**\n"
            "\n"
            "1. Click **Next**\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["Next"], "line": 7}])
        self.assertEqual(expected, "Status: Succeeded")

    def test_verify_with_more_after_the_colon_or_inside_a_word_is_no_check_list(self) -> None:
        for intro in ("Verify: **Public IP** → **SKU** shows Standard", "Reverify:", "Step2verify:",
                      "pre_verify:"):
            with self.subTest(intro=intro):
                items, expected = self.step(
                    "### Step 9.9.1: Verify\n\n"
                    f"1. {intro}\n"
                    "   - Status: **Succeeded**\n")
                self.assertIn({"kind": "field", "label": "Status", "value": "Succeeded", "line": 4}, items)
                self.assertIsNone(expected)

    def test_a_list_after_a_nested_verify_line_ends_at_the_next_numbered_step(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: X\n"
            "\n"
            "1. Open **A**\n"
            "\n"
            "   Then verify:\n"
            "   - a: **x**\n"
            "   - b\n"
            "2. Click **Next**\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["A"], "line": 3},
                                 {"kind": "action", "labels": ["Next"], "line": 8}])
        self.assertEqual(expected, "a: x; b")

    def test_a_list_after_a_nested_expected_result_ends_at_the_next_numbered_step(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: X\n"
            "\n"
            "1. Click **Go**\n"
            "   - **Expected Result**: You see:\n"
            "     - a\n"
            "2. Click **Next**\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["Go"], "line": 3},
                                 {"kind": "action", "labels": ["Next"], "line": 6}])
        self.assertEqual(expected, "You see: a")

    def test_a_list_ends_where_the_other_marker_kind_starts_at_its_indent(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: X\n"
            "\n"
            "**Expected Result**:\n"
            "\n"
            "- a\n"
            "  1. nested, still part of the result\n"
            "1. Click **Next**\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["Next"], "line": 7}])
        self.assertEqual(expected, "a; nested, still part of the result")

    def test_an_expected_result_ends_a_check_list_and_is_read_as_usual(self) -> None:
        for intro in ("1. Verify:", "Verify:"):
            with self.subTest(intro=intro):
                items, expected = self.step(
                    "### Step 9.9.1: X\n"
                    "\n"
                    f"{intro}\n"
                    "   - Status: **Succeeded**\n"
                    "   - **Expected Result**: Bastion is up.\n"
                    "2. Click **Next**\n")
                self.assertEqual(items, [{"kind": "action", "labels": ["Next"], "line": 6}])
                self.assertEqual(expected, "Bastion is up. Status: Succeeded")

    def test_tab_indented_check_items_are_deeper_than_their_verify_item(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: X\n"
            "\n"
            "1. Verify:\n"
            "\t- Status: **Succeeded**\n"
            "\t- Subnet: `AzureBastionSubnet`\n"
            "2. Click **Next**\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["Next"], "line": 6}])
        self.assertEqual(expected, "Status: Succeeded; Subnet: AzureBastionSubnet")

    def test_a_commented_out_line_inside_a_check_list_neither_ends_nor_joins_it(self) -> None:
        for intro, prefix in (("1. Verify:", ""), ("**Expected Result**: You see:", "You see: ")):
            with self.subTest(intro=intro):
                items, expected = self.step(
                    "### Step 9.9.1: X\n"
                    "\n"
                    f"{intro}\n"
                    "   - Status: **Succeeded**\n"
                    "   <!-- - Old field: **value** -->\n"
                    "   <!--\n"
                    "   - Another: **value**\n"
                    "   -->\n"
                    "   - Subnet: `AzureBastionSubnet`\n"
                    "2. Click **Next**\n")
                self.assertEqual(items, [{"kind": "action", "labels": ["Next"], "line": 10}])
                self.assertEqual(expected, prefix + "Status: Succeeded; Subnet: AzureBastionSubnet")

    def test_a_verify_list_in_another_option_is_dropped_with_it(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: Verify\n"
            "\n"
            "#### Option 1: Portal\n"
            "\n"
            "1. Click **Overview**\n"
            "\n"
            "#### Option 2: CLI\n"
            "\n"
            "1. Verify:\n"
            "   - Status: **Succeeded**\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["Overview"], "line": 5}])
        self.assertIsNone(expected)


class VerifyIntroductionTests(unittest.TestCase):
    """A line that starts with 'Verify' or 'Confirm' and ends with a colon introduces checks as
    'verify:' does (#246), and a form table after any such line is checks too. The fixtures copy
    the shapes of 2.1.11, 2.2.21, 3.2.13 and 4.1.2."""

    step = CheckListTests.step

    def test_a_form_table_after_verify_x_settings_is_checks_and_the_tab_is_still_clicked(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: Create\n"
            "\n"
            "10. Click **Next: Encryption**\n"
            "\n"
            "11. Verify **Encryption** settings:\n"
            "\n"
            "| Field                            | Value                            |\n"
            "| -------------------------------- | -------------------------------- |\n"
            "| Encryption type                  | **Microsoft-managed keys (MMK)** |\n"
            "| Enable infrastructure encryption | ❌ Disabled                      |\n"
            "\n"
            "12. Click **Next: Tags**\n"
            "\n"
            "**Expected Result**: Deployment succeeds.\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["Next: Encryption"], "line": 3},
                                 {"kind": "action", "labels": ["Encryption"], "line": 5},
                                 {"kind": "action", "labels": ["Next: Tags"], "line": 12}])
        self.assertEqual(expected, "Deployment succeeds. Encryption type: Microsoft-managed keys (MMK); "
                                   "Enable infrastructure encryption: ❌ Disabled")

    def test_confirm_x_shows_gives_no_click_on_x_and_its_list_is_checks(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: Verify\n"
            "\n"
            "1. Navigate to **Subnets** → **DatabaseSubnet**\n"
            "2. Confirm **Service endpoints** shows:\n"
            "\n"
            "   - Microsoft.Sql\n"
            "   - Microsoft.Storage\n"
            "\n"
            "3. Navigate to **Subnets** → **WorldSubnet**\n")
        self.assertEqual(items, [{"kind": "navigation", "fromAnywhere": True, "labels": ["Subnets", "DatabaseSubnet"],
                                  "line": 3},
                                 {"kind": "navigation", "fromAnywhere": True, "labels": ["Subnets", "WorldSubnet"],
                                  "line": 9}])
        self.assertEqual(expected, "Microsoft.Sql; Microsoft.Storage")

    def test_confirm_x_shows_with_nothing_to_check_is_read_as_before(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: Verify\n"
            "\n"
            "1. Confirm **Service endpoints** shows:\n"
            "2. Click **Next**\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["Service endpoints"], "line": 3},
                                 {"kind": "action", "labels": ["Next"], "line": 4}])
        self.assertIsNone(expected)

    def test_verify_or_confirm_with_more_words_before_the_colon_introduces_checks(self) -> None:
        for intro in ("4. Verify both backend pools have VMs:", "4. Confirm these exist:",
                      "4. verify the pools:", "Confirm these exist:"):
            with self.subTest(intro=intro):
                items, expected = self.step(
                    "### Step 9.9.1: Verify\n"
                    "\n"
                    f"{intro}\n"
                    "   - `dev-skycraft-swc-lb-be-auth`: **1 VM**\n"
                    "   - Status: **Succeeded**\n"
                    "5. Click **Next**\n")
                self.assertEqual(items, [{"kind": "action", "labels": ["Next"], "line": 6}])
                self.assertEqual(expected, "dev-skycraft-swc-lb-be-auth: 1 VM; Status: Succeeded")

    def test_verify_or_confirm_without_a_closing_colon_or_as_part_of_a_word_is_no_check_list(self) -> None:
        for intro in ("Verify the status", "Confirm: **Status** is **Succeeded**", "Confirmed:",
                      "Verification:", "Then verify the pools:"):
            with self.subTest(intro=intro):
                items, expected = self.step(
                    "### Step 9.9.1: Verify\n\n"
                    f"1. {intro}\n"
                    "   - Status: **Succeeded**\n")
                self.assertIn({"kind": "field", "label": "Status", "value": "Succeeded", "line": 4}, items)
                self.assertIsNone(expected)

    def test_an_informational_table_after_an_introduction_is_not_read(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: Verify\n"
            "\n"
            "1. Navigate to **Peerings**\n"
            "2. Verify peering exists:\n"
            "\n"
            "| Peering Name | Status    |\n"
            "| ------------ | --------- |\n"
            "| dev-to-hub   | Connected |\n"
            "\n"
            "3. Click **Overview**\n"
            "\n"
            "**Expected Result**: All peerings show Connected.\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["Peerings"], "fromAnywhere": True, "line": 3},
                                 {"kind": "action", "labels": ["Overview"], "line": 10}])
        self.assertEqual(expected, "All peerings show Connected.")

    def test_a_form_or_tag_table_after_verify_is_checks(self) -> None:
        for header, rows, joined in (
                ("| Setting | Value |", ("| Status | **OK** |",), "Status: OK"),
                ("| Name | Value |", ("| Project | `SkyCraft` |", "| Owner | |"), "Project: SkyCraft; Owner")):
            with self.subTest(header=header):
                items, expected = self.step(
                    "### Step 9.9.1: Verify\n"
                    "\n"
                    "2. Verify:\n"
                    f"{header}\n"
                    "| --- | --- |\n"
                    + "".join(row + "\n" for row in rows) +
                    "\n"
                    "3. Click **Next**\n")
                self.assertEqual(items, [{"kind": "action", "labels": ["Next"], "line": 8 + len(rows) - 1}])
                self.assertEqual(expected, joined)

    def test_a_commented_out_row_neither_ends_nor_joins_a_table_of_checks(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: Verify\n"
            "\n"
            "1. Verify **Encryption** settings:\n"
            "\n"
            "| Field | Value |\n"
            "| ----- | ----- |\n"
            "| Encryption type | MMK |\n"
            "<!-- | Old field | x | -->\n"
            "| Infrastructure encryption | Disabled |\n"
            "2. Click **Next**\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["Encryption"], "line": 3},
                                 {"kind": "action", "labels": ["Next"], "line": 10}])
        self.assertEqual(expected, "Encryption type: MMK; Infrastructure encryption: Disabled")

    def test_a_bullet_list_at_the_indent_of_a_numbered_verify_item_is_checks(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: Verify\n"
            "\n"
            "2. Verify:\n"
            "\n"
            "- Status: **OK**\n"
            "- Subnet: `AzureBastionSubnet`\n"
            "3. Click **Next**\n"
            "- Name: **x**\n")
        self.assertEqual(items, [{"kind": "action", "labels": ["Next"], "line": 7},
                                 {"kind": "field", "label": "Name", "value": "x", "line": 8}])
        self.assertEqual(expected, "Status: OK; Subnet: AzureBastionSubnet")

    def test_a_list_that_is_not_under_the_verify_item_and_could_be_the_next_step_stays_items(self) -> None:
        for lines, first in ((("2. Verify:", "3. Click **Next**"), 4),
                             (("- Verify:", "1. Click **Next**"), 4),
                             (("1. Open **A**", "   - Verify:", "2. Click **Next**"), 5),
                             (("   1. Verify:", "- Click **Next**"), 4)):
            with self.subTest(lines=lines):
                items, expected = self.step("### Step 9.9.1: Verify\n\n" + "".join(f"{line}\n" for line in lines))
                self.assertEqual(items[-1], {"kind": "action", "labels": ["Next"], "line": first})
                self.assertIsNone(expected)

    def test_a_long_introduction_is_read_in_linear_time(self) -> None:
        for intro in ("Confirm **x**" + " " * 100_000 + "shown:", "Confirm **" + "x" * 100_000 + ":",
                      "Verify" + ": " * 50_000 + "x", "Confirm **x** shows" + " " * 100_000 + "x:"):
            with self.subTest(length=len(intro)):
                started = time.perf_counter()
                self.step(f"### Step 9.9.1: X\n\n1. {intro}\n   - a\n")
                self.assertLess(time.perf_counter() - started, 2)


class OptionChoiceTests(unittest.TestCase):
    """Of a step's '#### Option' headings, the first option whose body yields an item is read,
    or the first option when none does (#201). The fixtures copy the shape of 3.2.1: a CLI-only
    Option A and a Portal Option B, each with its own Expected Result."""

    CLI = ("#### Option {name}: Generate the key pair locally\n"
           "\n"
           "```powershell\n"
           "ssh-keygen -t rsa -b 4096 -f \"$HOME\\.ssh\\skycraft-dev\" -N \"\"\n"
           "```\n"
           "\n"
           "**Expected Result**: Two files created.\n"
           "\n")
    PORTAL = ("#### Option {name}: Store the key in Azure\n"
              "\n"
              "1. In Azure Portal, search for **SSH keys** and click **+ Create**\n"
              "\n"
              "**Expected Result**: The key appears under **SSH keys**.\n"
              "\n")

    def step(self, markdown: str) -> tuple[list[dict], str | None, str | None]:
        """Items, Expected Result and option read of the one step in markdown."""
        body = parse.split_steps(parse.strip_hidden(markdown.splitlines()))[0]["body"]
        items, expected, _, option = parse.read_step(body)
        return items, expected, option

    def labels(self, items: list[dict]) -> list[str]:
        return [label for item in items for label in item["labels"]]

    def test_an_option_with_no_item_gives_way_to_the_next_one_that_has_some(self) -> None:
        items, expected, option = self.step(
            "### Step 9.9.1: Generate SSH Key Pair\n\n" + self.CLI.format(name="A")
            + self.PORTAL.format(name="B"))
        self.assertEqual(self.labels(items), ["SSH keys", "+ Create"])
        self.assertEqual(expected, "The key appears under **SSH keys**.")
        self.assertEqual(option, "B")

    def test_a_first_option_with_items_is_read_and_the_later_ones_are_not(self) -> None:
        items, expected, option = self.step(
            "### Step 9.9.1: Generate SSH Key Pair\n\n" + self.PORTAL.format(name="1")
            + "#### Option 2: Also in the Portal\n\n1. Click **OnlyInOption2**\n")
        self.assertEqual(self.labels(items), ["SSH keys", "+ Create"])
        self.assertEqual(expected, "The key appears under **SSH keys**.")
        self.assertEqual(option, "1")

    def test_when_no_option_has_an_item_the_first_is_read_with_its_expected_result(self) -> None:
        items, expected, option = self.step(
            "### Step 9.9.1: Generate SSH Key Pair\n\n" + self.CLI.format(name="A")
            + "#### Option B: Bash\n\n**Expected Result**: Option B result.\n")
        self.assertEqual(items, [])
        self.assertEqual(expected, "Two files created.")
        self.assertEqual(option, "A")

    def test_an_earlier_options_expected_result_is_never_the_read_options(self) -> None:
        items, expected, option = self.step(
            "### Step 9.9.1: Generate SSH Key Pair\n\n" + self.CLI.format(name="A")
            + "#### Option B: Store the key in Azure\n\n"
              "1. In Azure Portal, search for **SSH keys** and click **+ Create**\n")
        self.assertEqual(self.labels(items), ["SSH keys", "+ Create"])
        self.assertIsNone(expected)
        self.assertEqual(option, "B")

    def test_a_later_options_expected_result_is_the_fallback(self) -> None:
        _, expected, option = self.step(
            "### Step 9.9.1: X\n\n#### Option 1: Portal\n\n1. Click **Next**\n\n"
            "#### Option 2: CLI\n\n**Expected Result**: The single result after the options.\n")
        self.assertEqual(expected, "The single result after the options.")
        self.assertEqual(option, "1")

    def test_a_step_without_option_headings_names_no_option(self) -> None:
        items, _, option = self.step("### Step 9.9.1: X\n\n1. Click **Next**\n")
        self.assertEqual(self.labels(items), ["Next"])
        self.assertIsNone(option)

    def test_items_before_the_first_option_heading_are_read_with_the_option(self) -> None:
        items, _, option = self.step(
            "### Step 9.9.1: X\n\n1. Navigate to **Storage accounts**\n\n"
            + self.CLI.format(name="1") + self.PORTAL.format(name="2"))
        self.assertEqual(self.labels(items), ["Storage accounts", "SSH keys", "+ Create"])
        self.assertEqual(option, "2")       # chosen by its own items, not the shared one (#203)

    def test_items_under_another_heading_after_the_options_are_read(self) -> None:
        items, _, option = self.step(
            "### Step 9.9.1: X\n\n" + self.PORTAL.format(name="1")
            + "#### Option 2: CLI\n\n1. Run **OnlyInOption2**\n\n"
              "#### Verify\n\n1. **Overview** → **Properties**\n")
        self.assertEqual(self.labels(items), ["SSH keys", "+ Create", "Overview", "Properties"])
        self.assertEqual(option, "1")

    def test_an_option_without_items_gives_way_even_when_the_step_has_shared_items(self) -> None:
        items, expected, option = self.step(
            "### Step 9.9.1: X\n\n" + self.CLI.format(name="A") + self.PORTAL.format(name="B")
            + "#### Check\n\n1. Click **Refresh**\n")
        self.assertEqual(self.labels(items), ["SSH keys", "+ Create", "Refresh"])
        self.assertEqual(expected, "The key appears under **SSH keys**.")
        self.assertEqual(option, "B")

    def test_the_parsed_step_carries_option_only_when_the_step_has_option_headings(self) -> None:
        markdown = ("### Step 9.9.1: Keys\n\n" + self.CLI.format(name="A") + self.PORTAL.format(name="B")
                    + "### Step 9.9.2: Next\n\n1. Click **Next**\n")
        with tempfile.TemporaryDirectory() as folder:
            guide = Path(folder) / "lab-guide-9.9.md"
            guide.write_text(markdown, encoding="utf-8")
            steps = parse.parse_guide(guide)["steps"]
        self.assertEqual(steps[0]["option"], "B")
        self.assertTrue(steps[0]["portal"])
        self.assertNotIn("option", steps[1])


class CaptionTests(unittest.TestCase):
    """A list item '**Caption**: text' whose caption is no UI label describes unless its text is
    an instruction (#203): the bold spans of a description are values, not clicks."""

    def item(self, text: str, captions: frozenset[str] = parse.NO_CAPTIONS) -> dict | None:
        return parse.list_item(text, 7, captions)

    def test_a_caption_before_a_description_gives_no_item(self) -> None:
        for text in ("**Result**: `PublicAccessNotPermitted` (HTTP 409, *Public access is not permitted on this "
                     "storage account.*) - the account switch overrides every container. You would see "
                     "`ResourceNotFound` (404) instead only if the account switch were **on** and the container "
                     "still **Private**.",
                     "**Note**: the **Save** button stays grey until a field changes",
                     "**Example**: **Standard** tier, **Hot** access"):
            with self.subTest(text=text):
                self.assertIsNone(self.item(text))

    def test_a_caption_before_an_instruction_keeps_its_clicks(self) -> None:
        captions = parse.LAB_CAPTIONS["3.4"]
        for text, labels in (("**Bind**: Once validated, click **Validate** and **Add**.", ["Validate", "Add"]),
                             ("**Note**: Click **Save** before you leave", ["Save"]),
                             ("**Tip**: select **Refresh** if the list is empty", ["Refresh"])):
            with self.subTest(text=text):
                self.assertEqual(self.item(text, captions), {"kind": "action", "labels": labels, "line": 7})

    def test_a_ui_label_before_a_colon_is_still_a_field(self) -> None:
        self.assertEqual(self.item("**Create alert**: leave unchecked."),
                         {"kind": "field", "label": "Create alert", "value": "leave unchecked", "line": 7})
        self.assertEqual(self.item("**Bind**: `x`"), {"kind": "field", "label": "Bind", "value": "x", "line": 7})

    def test_a_long_caption_text_is_read_in_linear_time(self) -> None:
        for text in ("**Note**: " + "a" * 100_000 + " **on**", "**Note**: " + "a," * 50_000 + " **on**"):
            started = time.perf_counter()
            self.assertIsNone(self.item(text))
            self.assertLess(time.perf_counter() - started, 1.0)


class CheckItemTests(unittest.TestCase):
    """Each check list is a 'check' item at its place in the step, after the navigation before it
    (#292), and the step's Expected Result keeps only its own text."""

    TWO_BLADES = (
        "### Step 9.9.1: Two blades\n"
        "\n"
        "1. Navigate to **dev-vnet** → **Subnets** → **DatabaseSubnet**\n"
        "2. Confirm **Service endpoints** shows:\n"
        "\n"
        "   - Microsoft.Sql\n"
        "   - Microsoft.Storage\n"
        "\n"
        "3. Navigate to **Subnets** → **WorldSubnet**\n"
        "4. Verify:\n"
        "   - Service endpoints: `Microsoft.Storage`\n"
        "\n"
        "**Expected Result**: Both subnets are configured.\n")

    def read(self, markdown: str) -> tuple[list[dict], str | None]:
        body = parse.split_steps(parse.strip_hidden(markdown.splitlines()))[0]["body"]
        items, expected, _, _ = parse.read_step(body)
        return items, expected

    def test_two_check_lists_on_different_blades_are_items_after_their_navigation(self) -> None:
        items, expected = self.read(self.TWO_BLADES)
        self.assertEqual([(i["kind"], i.get("text") or i["labels"]) for i in items], [
            ("navigation", ["dev-vnet", "Subnets", "DatabaseSubnet"]),
            ("check", "Microsoft.Sql; Microsoft.Storage"),
            ("navigation", ["Subnets", "WorldSubnet"]),
            ("check", "Service endpoints: Microsoft.Storage")])
        self.assertEqual(expected, "Both subnets are configured.")

    def test_a_check_item_carries_the_line_of_the_line_that_introduces_it(self) -> None:
        items, _ = self.read(self.TWO_BLADES)
        self.assertEqual([i["line"] for i in items if i["kind"] == "check"], [4, 10])

    def test_a_step_with_only_a_check_list_has_no_portal_part(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            guide = Path(folder) / "lab-guide-9.9.md"
            guide.write_text("### Step 9.9.1: Look\n\n1. Verify:\n   - Status: **OK**\n", encoding="utf-8")
            step = parse.parse_guide(guide)["steps"][0]
        self.assertEqual([i["kind"] for i in step["items"]], ["check"])
        self.assertFalse(step["portal"])
        self.assertIsNone(step["expected"])

    def test_an_expected_result_ending_in_a_colon_still_takes_its_list(self) -> None:
        items, expected = self.read("### Step 9.9.1: X\n\n1. Click **Create**\n\n"
                                    "**Expected Result**: Verify:\n\n- Name: `a`\n")
        self.assertEqual([i["kind"] for i in items], ["action"])
        self.assertEqual(expected, "Verify: Name: a")


class SectionImageTests(unittest.TestCase):
    """An image outside every step is attached to the step after it, or listed apart (#214)."""

    GUIDE = ("# Lab\n\n![Overview](./images/overview.png)\n\n"
             "## Section 1\n\n![Banner](./images/Step-9.9.1a.png)\n\n"
             "### Step 9.9.1: One\n\n1. Click **A**\n\n![One](./images/Step-9.9.1.png)\n\n"
             "## Section 2\n\n### Step 9.9.2: Two\n\n1. Click **B**\n\n"
             "## Checklist\n\n![End](./images/end.png)\n")

    def parsed(self) -> dict:
        with tempfile.TemporaryDirectory() as folder:
            guide = Path(folder) / "lab-guide-9.9.md"
            guide.write_text(self.GUIDE, encoding="utf-8")
            return parse.parse_guide(guide)

    def test_images_above_a_step_are_its_section_images_and_never_its_own(self) -> None:
        first, second = self.parsed()["steps"]
        self.assertEqual(first["sectionImages"], ["images/overview.png", "images/Step-9.9.1a.png"])
        self.assertEqual(first["images"], ["images/Step-9.9.1.png"])
        self.assertNotIn("sectionImages", second)

    def test_images_after_the_last_step_are_listed_apart(self) -> None:
        self.assertEqual(self.parsed()["trailingImages"], ["images/end.png"])


class LabCaptionTests(unittest.TestCase):
    """A caption of one lab (LAB_CAPTIONS) is no UI label in that lab only (#203)."""

    MARKDOWN = ("### Step 9.9.1: X\n\n1. Click **Validation**\n2. Select the **group**\n"
                "3. **Bind**: `x`\n4. Click **Result**\n")

    def steps(self, lab: str, markdown: str) -> list[dict]:
        with tempfile.TemporaryDirectory() as folder:
            guide = Path(folder) / f"lab-guide-{lab}.md"
            guide.write_text(markdown, encoding="utf-8")
            return parse.parse_guide(guide)["steps"]

    def test_a_lab_caption_is_dropped_in_its_own_lab(self) -> None:
        items = self.steps("3.4", self.MARKDOWN)[0]["items"]
        self.assertEqual(items, [{"kind": "action", "labels": ["group"], "line": 4}])

    def test_a_lab_caption_is_a_label_in_any_other_lab(self) -> None:
        items = self.steps("1.2", self.MARKDOWN)[0]["items"]
        self.assertEqual(items, [{"kind": "action", "labels": ["Validation"], "line": 3},
                                 {"kind": "action", "labels": ["group"], "line": 4},
                                 {"kind": "field", "label": "Bind", "value": "x", "line": 5}])

    def test_a_shared_caption_is_dropped_in_every_lab(self) -> None:
        for lab in ("1.1", "4.2", "9.9"):
            with self.subTest(lab=lab):
                labels = [label for item in self.steps(lab, self.MARKDOWN)[0]["items"]
                          for label in item.get("labels", [])]
                self.assertNotIn("Result", labels)

    def test_every_lab_caption_is_bold_in_its_own_guide_and_in_no_shared_list(self) -> None:
        root = Path(__file__).resolve().parents[3]
        for lab, captions in parse.LAB_CAPTIONS.items():
            guides = list(root.glob(f"module-*/*/lab-guide-{lab}.md"))
            self.assertEqual(len(guides), 1, lab)
            text = guides[0].read_text(encoding="utf-8")
            bold = {parse.clean_label(parse.unescape(m.group("text"))) for m in parse.BOLD.finditer(text)}
            for caption in captions:
                with self.subTest(lab=lab, caption=caption):
                    self.assertIn(caption, bold)
                    self.assertNotIn(caption, parse.NON_UI_BOLD)


class StateVerbTests(unittest.TestCase):
    """A label right after a verb that states a check box's state is marked with that state
    (#296): its index in '"checked"' or '"unchecked"', so the runner sets the box instead of
    toggling it. The texts are list items from the guides where a lab is named."""

    def item(self, text: str) -> dict | None:
        return parse.list_item(text, 7)

    def action(self, labels: list[str], **states: list[int]) -> dict:
        return {"kind": "action", "labels": labels, **states, "line": 7}

    def test_each_verb_marks_the_label_after_it_with_its_state(self) -> None:
        for verb, key in (("Check", "checked"), ("check", "checked"), ("Tick", "checked"), ("Enable", "checked"),
                          ("enable", "checked"), ("Uncheck", "unchecked"), ("Untick", "unchecked"),
                          ("Clear", "unchecked"), ("Deselect", "unchecked"), ("Disable", "unchecked"),
                          ("disable", "unchecked")):
            with self.subTest(verb=verb):
                self.assertEqual(self.item(f"{verb} **Use quickstart image**."),
                                 self.action(["Use quickstart image"], **{key: [0]}))

    def test_the_guides_shapes(self) -> None:
        for text, labels, states in (
                ("Check **Add your client IP address**.", ["Add your client IP address"], {"checked": [0]}),     # 4.4.2
                ("Check **Send to Log Analytics workspace**.", ["Send to Log Analytics workspace"],              # 5.1.7
                 {"checked": [0]}),
                ("Uncheck **Use quickstart image**.", ["Use quickstart image"], {"unchecked": [0]}),              # 3.3.7
                ("Under **Recovery**, enable **Enable soft delete for blobs**",                                  # 4.2.5
                 ["Enable soft delete for blobs"], {"checked": [0]}),
                ("Enable **Enable soft delete for containers**", ["Enable soft delete for containers"],          # 4.2.6
                 {"checked": [0]}),
                ("Enable **auto-registration** checkbox", ["auto-registration"], {"checked": [0]}),              # 2.3
                ("Check the **Send to Log Analytics workspace** check box", ["Send to Log Analytics workspace"],
                 {"checked": [0]}),
                ("Clear **Use quickstart image** (default)", ["Use quickstart image"], {"unchecked": [0]}),
                ("Click **Add** and check **Primary**", ["Add", "Primary"], {"checked": [1]}),
                ("Untick **A**; tick **B**", ["A", "B"], {"unchecked": [0], "checked": [1]}),
                ("Check **A** and **B**", ["A", "B"], {"checked": [0, 1]}),          # a list after the verb
                ("Uncheck **A**, **B** and **C**", ["A", "B", "C"], {"unchecked": [0, 1, 2]}),
                ("Check **A**, then click **Save**", ["A", "Save"], {"checked": [0]})):
            with self.subTest(text=text):
                self.assertEqual(without_place(self.item(text)), self.action(labels, **states))

    def test_a_stated_label_in_a_chain_is_marked_in_its_place(self) -> None:
        # 4.3.6: the chain's second label is the check box.
        self.assertEqual(self.item("Back in the Portal, click **Upload** → select the modified `config.txt` → check "
                                   "**Overwrite if files already exist** → **Upload**"),
                         {"kind": "navigation", "labels": ["Upload", "Overwrite if files already exist", "Upload"],
                          "checked": [1], "line": 7})
        self.assertEqual(self.item("**Settings** → uncheck **Use defaults** → `dev-vm` → **Save**"),
                         {"kind": "navigation", "labels": ["Settings", "Use defaults", "dev-vm", "Save"],
                          "resources": [2], "unchecked": [1], "line": 7})
        self.assertEqual(self.item("Disable **A** > **B**"),
                         {"kind": "navigation", "labels": ["A", "B"], "unchecked": [0], "line": 7})

    def test_select_is_a_click(self) -> None:
        # 'Select' opens a blade, a tab, a row or an option far more often than it ticks a box, so it
        # states no state; a check box the run finds for it is clicked as before.
        for text in ("Select **Enable soft delete for blobs**", "select **Use quickstart image**.",
                     "Click **Save**"):
            with self.subTest(text=text):
                item = self.item(text)
                self.assertNotIn("checked", item)
                self.assertNotIn("unchecked", item)

    def test_a_verb_that_is_no_instruction_to_set_a_box_states_nothing(self) -> None:
        for text in ('Check **Policy enforcement** is set to "Enabled"',                  # 1.3: a check, not a box
                     "Check the **Encryption** column shows encryption type",              # 3.2
                     "Check if the **Data Collection Rule** is correctly associated with the VM.",   # 5.1
                     "Check session persistence setting (should be **None** for even distribution)",  # 2.3
                     "Check permissions: **Subscription** → **Access control (IAM)** → **Check access**",
                     "Click **Check access**", "Click **Enable**.", "Enable **VM Insights** for SkyCraft virtual machines",
                     "Recheck **A**", "Precheck **A**", "Enabled **A**", "Check the box next to **A**"):
            with self.subTest(text=text):
                item = self.item(text)
                self.assertNotIn("checked", item or {})
                self.assertNotIn("unchecked", item or {})

    def test_a_switch_set_to_a_value_is_a_state_and_the_value_no_click(self) -> None:
        for text, labels, states in (
                ("Toggle **Admin user** to **Enabled**.", ["Admin user"], {"checked": [0]}),             # 3.3.2
                ("Toggle **Admin user** to **Disabled**.", ["Admin user"], {"unchecked": [0]}),
                ("Turn **HTTPS Only** to **On**", ["HTTPS Only"], {"checked": [0]}),
                ("Switch **HTTPS Only** to **Off**", ["HTTPS Only"], {"unchecked": [0]}),
                ("Toggle **Admin user** **Enabled**", ["Admin user"], {"checked": [0]}),
                ("toggle the **Admin user** to **enabled** (default)", ["Admin user"], {"checked": [0]}),
                ("Turn **HTTPS Only** on", ["HTTPS Only"], {"checked": [0]}),
                ("Switch **HTTPS Only** off.", ["HTTPS Only"], {"unchecked": [0]}),
                ("Turn on **HTTPS Only**", ["HTTPS Only"], {"checked": [0]}),
                ("Turn off **Security defaults**, then click **Save**", ["Security defaults", "Save"],
                 {"unchecked": [0]}),
                ("Switch on **A** and **B**", ["A", "B"], {"checked": [0, 1]})):
            with self.subTest(text=text):
                only = sorted(sum(states.values(), []))          # set, never clicked
                self.assertEqual(without_place(self.item(text)), self.action(labels, **states, stateOnly=only))
        self.assertEqual(self.item("**Settings** → toggle **Use defaults** to **Off** → **Save**"),
                         {"kind": "navigation", "labels": ["Settings", "Use defaults", "Save"], "unchecked": [1],
                          "stateOnly": [1], "line": 7})

    def test_a_switch_without_a_state_value_stays_clicks(self) -> None:
        for text, labels in (("Switch Cloud Shell to **PowerShell**", ["PowerShell"]),               # 3.4.4
                             ("Toggle **Admin user** to **Premium**", ["Admin user", "Premium"]),
                             ("Toggle **Admin user**", ["Admin user"]),
                             ("Turn **A** to **On** in the portal", ["A", "On"]),
                             ("Click **Enabled**", ["Enabled"]),
                             ("Set to **On**.", ["On"])):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), self.action(labels))

    def test_leave_and_make_sure_state_the_state_after_the_label(self) -> None:
        for text, labels, states in (
                ("Leave **Health** unchecked", ["Health"], {"unchecked": [0]}),
                ("Leave the **Health** metric (under **Metrics**) unchecked - Backup reports does not use it.",
                 ["Health"], {"unchecked": [0]}),                                                     # 5.2.8
                ("Leave **Azure Backup Reporting Data** (`AzureBackupReport`) unchecked: it is the legacy event.",
                 ["Azure Backup Reporting Data"], {"unchecked": [0]}),                               # 5.2.8 prose
                ("Leave **A** checked.", ["A"], {"checked": [0]}),
                ("Leave **A** ticked", ["A"], {"checked": [0]}),
                ("leave **A** enabled", ["A"], {"checked": [0]}),
                ("Leave **A** on", ["A"], {"checked": [0]}),
                ("Leave **A** disabled (default)", ["A"], {"unchecked": [0]}),
                ("Leave **A** off, then click **Save**", ["A", "Save"], {"unchecked": [0]}),
                ("Make sure **A** is checked", ["A"], {"checked": [0]}),
                ("Make sure that the **A** box is selected.", ["A"], {"checked": [0]}),
                ("Ensure **A** is unchecked", ["A"], {"unchecked": [0]}),
                ("Ensure **A** is enabled", ["A"], {"checked": [0]}),
                ("Ensure the **A** option is disabled; click **Save**", ["A", "Save"], {"unchecked": [0]}),
                ("Click **Save**. Leave **A** unchecked.", ["Save", "A"], {"unchecked": [1]})):
            with self.subTest(text=text):
                only = sorted(sum(states.values(), []))          # set, never clicked
                self.assertEqual(without_place(self.item(text)), self.action(labels, **states, stateOnly=only))

    def test_leave_and_make_sure_without_a_state_word_state_nothing(self) -> None:
        for text, labels in (("Leave **A** as it is", ["A"]),
                             ("Leave **A** unchecked if you want to keep costs low", ["A"]),
                             ("Leave it **Disabled** and do not click **Save**", ["Disabled", "Save"]),   # 4.2.12 prose
                             ("Ensure storage account is **StorageV2** (General Purpose v2)", ["StorageV2"]),
                             ("Ensure the VM is **Running**.", ["Running"]),
                             ("Make sure **A** is visible", ["A"]),
                             ("Ensure **Sweden Central** is set to **Enabled**.", ["Sweden Central", "Enabled"]),
                             ("Please leave **A** unchecked", ["A"])):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), self.action(labels))

    def test_a_field_with_a_state_is_still_a_field(self) -> None:
        # #307's shape: the state is the field's value, which checkbox_state reads.
        self.assertEqual(self.item("**Enable traffic analytics**: checked"),
                         {"kind": "field", "label": "Enable traffic analytics", "value": "checked", "line": 7})

    def test_a_long_item_is_read_in_linear_time(self) -> None:
        for space in (" ", "\t"):
            for text in ("Check" + space * 100_000 + "x **A**",
                         "," * 50_000 + "check" + space * 100_000 + "**A**",
                         "Check **A**" + space * 100_000 + "x",
                         "Check **A**" + space * 100_000 + "." + space * 100_000 + "x",
                         "Check **A** (" + "y" * 100_000 + ")" + space * 100_000 + "x",
                         "Toggle **A**" + space * 100_000 + "to" + space * 100_000 + "x",
                         "Turn" + space * 100_000 + "on" + space * 100_000 + "x **A**",
                         "Under" + space * 100_000 + "x **A**",
                         "Leave **A**" + space * 100_000 + "x" + space * 100_000 + "y",
                         "Leave **A** (" + "y" * 100_000 + ")" + space * 100_000 + "x",
                         "Make sure **A**" + space * 100_000 + "is" + space * 100_000 + "x"):
                with self.subTest(space=repr(space), text=text[:12]):
                    started = time.perf_counter()
                    self.item(text)
                    self.assertLess(time.perf_counter() - started, 2)

    def test_an_item_of_many_labels_is_read_in_linear_time(self) -> None:
        # Each label's verb is looked for after the label before it only: from the item's start,
        # 2000 labels took 6-9 s.
        for text in ("Check " + ", ".join(f"**A{n}**" for n in range(5000)),
                     " ".join(f"Leave **A{n}** x" for n in range(5000)),
                     " ".join(f"under **A{n}**" for n in range(5000)),
                     " ".join(f"Toggle **A{n}** to **On**." for n in range(5000))):
            with self.subTest(text=text[:20]):
                started = time.perf_counter()
                self.item(text)
                self.assertLess(time.perf_counter() - started, 2)


class ConditionalItemTests(unittest.TestCase):
    """An item that starts with 'If' holds only under its condition (#342): the runner performs it
    when its first label is on screen and not greyed out. Texts from the guides."""

    def test_an_item_starting_with_if_is_conditional(self) -> None:
        for text, labels in (
                ("If the review page opens without an error, click **Create**, then click the notification "
                 "**Failed to create the resource group** to open the error details",
                 ["Create", "Failed to create the resource group"]),                                   # 1.3.6
                ("If prompted, click **Use Bastion**", ["Use Bastion"])):                              # 3.2.15
            with self.subTest(text=text):
                item = parse.list_item(text, 5)
                self.assertEqual((item["labels"], item.get("conditional")), (labels, True))

    def test_a_when_item_or_an_if_inside_the_sentence_is_no_condition(self) -> None:
        for text in ("When the Portal returns to All users, click **Refresh** (the list may not show the new "
                     "user yet)",                                                                       # 1.1
                     "Click **Create**, if it is enabled", "Iffy wording, click **Save**"):
            with self.subTest(text=text):
                self.assertNotIn("conditional", parse.list_item(text, 5))


class YourSubscriptionTests(unittest.TestCase):
    """'Click your subscription' names no element, so the item names the run's subscription by the
    token the redactor restores to its name (#713). Texts from the guides (1.3.18, 1.2.4)."""

    def test_the_item_names_the_subscription_token(self) -> None:
        for text in ("Click your subscription", "Click your subscription's name", "Select your subscription."):
            with self.subTest(text=text):
                self.assertEqual(parse.list_item(text, 7),
                                 {"kind": "action", "labels": ["[yoursubscription]"], "line": 7})

    def test_other_your_items_and_longer_sentences_are_left_alone(self) -> None:
        for text in ("Click your task, the newest in the list", "Click your account",
                     "Click your subscription, then click **Cost analysis**"):
            with self.subTest(text=text):
                item = parse.list_item(text, 7)
                self.assertNotIn("[yoursubscription]", (item or {}).get("labels", []))


class SecondControlSentenceTests(unittest.TestCase):
    """'The page has a second **X**' describes the page: its bold is no step (4.4.2, 4.4.3)."""

    MANAGE = ("Next to *Public network access*, click **Manage**. The *Public network access* page opens. "
              "The page has a second **Manage**, under *Resource settings*; use the one next to "
              "*Public network access*.")

    def test_the_second_control_the_page_has_is_not_a_second_label(self) -> None:
        self.assertEqual(parse.list_item(self.MANAGE, 3), {"kind": "action", "labels": ["Manage"], "nextTo": "Public network access", "line": 3})
        item = parse.list_item("Under **Stored access policies**, click **+ Add policy**. The *Add policy* pane "
                               "opens. The page has a second **+ Add policy**, under **Immutable blob "
                               "storage**: it creates a retention policy. Do not use it.", 7)
        self.assertEqual(item["labels"], ["+ Add policy"])

    def test_the_same_words_without_a_full_stop_before_them_or_another_subject_are_left_alone(self) -> None:
        for text in ("Click **Save**, the page has a second **Save**", "Click **Next**. Then click **Review + create**"):
            with self.subTest(text=text):
                self.assertEqual(len(parse.list_item(text, 7)["labels"]), 2)

    def test_the_guide_items_of_4_4_name_each_control_once(self) -> None:
        guide = parse.parse_guide(Path(__file__).resolve().parents[3] / "module-4-storage" / "4.4-storage-security"
                                  / "lab-guide-4.4.md")
        labels = {item["line"]: item["labels"] for step in guide["steps"] for item in step["items"]
                  if "labels" in item}
        self.assertEqual(labels[203], ["Manage"])
        self.assertEqual(labels[283], ["+ Add policy"])


class RowItemTests(unittest.TestCase):
    """'On the `dev-assets` row, click **...** (More)' names the list row whose control is clicked (4.4, #745)."""

    def test_the_row_before_the_first_label_is_the_items_row(self) -> None:
        for text, row in (("In the containers list, on the `dev-assets` row, click **...** (More), then **Access policy**."
                           " You do not need to open the container first.", "dev-assets"),
                          ("On the `DevRevokePolicy` row, click **...** (More), then **Delete**", "DevRevokePolicy"),
                          ("Back in the Portal, on the `dev-assets` row of the containers list, click **...** (More), "
                           "then **Access policy**", "dev-assets")):
            with self.subTest(text=text):
                self.assertEqual(parse.list_item(text, 7)["row"], row)

    def test_an_item_with_no_row_before_its_label_has_none(self) -> None:
        for text in ("Click **...** (More), then **Delete**", "Click **Save**, then check the `dev-assets` row",
                     "Click **Save**. On the `dev-assets` row you see the policy."):
            with self.subTest(text=text):
                self.assertNotIn("row", parse.list_item(text, 7))

    def test_the_guide_items_of_4_4_with_dots_name_their_row(self) -> None:
        guide = parse.parse_guide(Path(__file__).resolve().parents[3] / "module-4-storage" / "4.4-storage-security"
                                  / "lab-guide-4.4.md")
        rows = {item["line"]: item.get("row") for step in guide["steps"] for item in step["items"]
                if "..." in item.get("labels", [])}
        self.assertEqual(rows, {282: "dev-assets", 328: "dev-assets", 349: "dev-assets", 350: "DevRevokePolicy"})


class RoleWordTests(unittest.TestCase):
    """'Click the **Check access** tab' and 'Click the **Check access** button' (1.2.10) name the role of the label (#745)."""

    def test_the_word_after_a_label_is_its_role(self) -> None:
        for text, roles in (("Click the **Check access** tab", ["tab"]), ("Click the **Check access** button", ["button"]),
                            ("Click the **Edit** link", ["link"]), ("Click the **Share** menu item", ["menuitem"]),
                            ("Click **Basics** tab, then **Next**", ["tab", None])):
            with self.subTest(text=text):
                self.assertEqual(parse.list_item(text, 7)["roles"], roles)

    def test_a_label_with_no_role_word_has_no_roles(self) -> None:
        for text in ("Click **Check access**", "Click **Save** button of the toolbar", "Click the **Basics** tabs"):
            with self.subTest(text=text):
                self.assertNotIn("roles", parse.list_item(text, 7))

    def test_the_two_check_access_items_of_step_1_2_10_name_a_tab_and_a_button(self) -> None:
        guide = parse.parse_guide(Path(__file__).resolve().parents[3] / "module-1-identities-governance" / "1.2-rbac"
                                  / "lab-guide-1.2.md")
        roles = {item["line"]: item["roles"] for step in guide["steps"] if step["id"] == "1.2.10" for item in step["items"]
                 if "roles" in item}
        self.assertEqual(roles, {464: ["tab"], 465: ["button"]})


class NextToItemTests(unittest.TestCase):
    """'Next to `key1`, click **Rotate key**' names the text the control is next to (4.4.5, #745)."""

    def test_the_text_before_the_first_label_is_what_the_control_is_next_to(self) -> None:
        for text, near in (("Next to `key1`, click **Rotate key**", "key1"),
                           ("On the *Access keys* page of `acct`, next to `key2`, click **Rotate key**", "key2"),
                           ("Next to *Public network access* (it shows *Enabled*), click **Manage**.", "Public network access"),
                           ("Next to key1, click **Rotate key**", "key1")):
            with self.subTest(text=text):
                self.assertEqual(parse.list_item(text, 7)["nextTo"], near)

    def test_other_phrasing_names_no_neighbour(self) -> None:
        for text in ("Click **Save** next to `key1`", "Under **key1**, click **Show** next to _Key_",
                     "Click **Rotate key**. Next to `key1` you see the date."):
            with self.subTest(text=text):
                self.assertNotIn("nextTo", parse.list_item(text, 7))

    def test_the_4_4_guide_items_with_next_to_name_their_neighbour(self) -> None:
        guide = parse.parse_guide(Path(__file__).resolve().parents[3] / "module-4-storage" / "4.4-storage-security"
                                  / "lab-guide-4.4.md")
        near = {item["line"]: item["nextTo"] for step in guide["steps"] for item in step["items"] if "nextTo" in item}
        self.assertEqual(near, {203: "Public network access", 402: "key1", 420: "key2", 510: "Authentication method"})


class DateRangeButtonTests(unittest.TestCase):
    """A control the guide names only by its role and what it shows is opened by the runner (#716)."""

    def test_the_date_range_button_of_1_3_18_is_marked(self) -> None:
        item = parse.list_item("Click the date range button (it shows the current period) and, under "
                               "**Relative dates**, click **Last 30 days**", 9)
        self.assertEqual(item, {"kind": "action", "labels": ["Last 30 days"], "within": "Relative dates",
                                "opens": "date range", "line": 9})

    def test_other_items_are_not(self) -> None:
        for text in ("Click **Add filter** again, choose **Resource group name**", "Click **Last 30 days**"):
            with self.subTest(text=text):
                self.assertNotIn("opens", parse.list_item(text, 9))


class FilterItemTests(unittest.TestCase):
    """'Add filter' items that end with the green check mark carry what the filter picks (#718):
    1.3.18's items 6 and 7."""

    def test_a_tag_name_and_its_value(self) -> None:
        item = parse.list_item("Click **Add filter**, choose **Tag**, then pick the tag `project` with the value "
                               "`skycraft` (Cost analysis shows tag names and values in lower case), and click "
                               "the green check mark next to the filter to apply it", 11)
        self.assertEqual(item, {"kind": "action", "labels": ["Add filter", "Tag"],
                                "filter": {"name": "project", "value": "skycraft"}, "line": 11})

    def test_a_value_alone(self) -> None:
        item = parse.list_item("Click **Add filter** again, choose **Resource group name**, pick "
                               "`prod-skycraft-swc-rg` and click the green check mark", 12)
        self.assertEqual(item["filter"], {"value": "prod-skycraft-swc-rg"})
        self.assertEqual(item["labels"], ["Add filter", "Resource group name"])

    def test_other_items_carry_none(self) -> None:
        for text in ("Click **Add filter**, choose **Tag**", "Click **Save** and wait for the green check mark"):
            with self.subTest(text=text):
                self.assertNotIn("filter", parse.list_item(text, 9) or {})


class InPlaceTests(unittest.TestCase):
    """A bold span between 'in the' and a container's kind (dialog, blade, pane, panel, window) is
    where the next label is, no label (#342): run 20261017-123546 looked for 'Delete confirmation'
    to click, a dialog. Texts from the guides."""

    def test_the_dialog_or_blade_is_no_label(self) -> None:
        for text, labels in (
                ("In the **Delete confirmation** dialog, click **Delete**", ["Delete"]),          # 1.3.6, 1.3.13
                ("In the **Overview** blade, locate the **FQDN** (Fully Qualified Domain Name).", ["FQDN"])):  # 3.3
            with self.subTest(text=text):
                self.assertEqual(parse.list_item(text, 7)["labels"], labels)

    def test_a_tab_or_a_span_without_in_the_stays_a_label(self) -> None:
        for text, labels in (("Click **Tags** in the **Overview** tab", ["Tags", "Overview"]),
                             ("Click **Delete confirmation** dialog's **Delete**", ["Delete confirmation", "Delete"])):
            with self.subTest(text=text):
                self.assertEqual(parse.list_item(text, 7)["labels"], labels)


class UnderPlaceTests(unittest.TestCase):
    """A bold span right after 'under' names where the next label is, a menu group or a section
    heading, not a control to click: clicking a Portal menu group collapses it. The texts are
    list items from the guides, from the lab named."""

    def item(self, text: str) -> dict | None:
        return parse.list_item(text, 7)

    def test_the_place_is_no_label(self) -> None:
        for text, labels in (
                ("Under **Cost Management**, click **Budgets**", ["Budgets"]),                                # 1.3.14
                ("Under **Cost Management** click **Cost analysis**", ["Cost analysis"]),                      # 1.3.17
                ("Under **Service endpoints**, click **+ Add** and select **Microsoft.Storage**",             # 2.2.14
                 ["+ Add", "Microsoft.Storage"]),
                ("Under **Container resource allocation**, select **0.25 CPU** and **0.5 Gi** Memory (sufficient "
                 "for this demo).", ["0.25 CPU", "0.5 Gi"]),                                                   # 3.3.7
                ("Under **Settings**, select **Scale out (App Service plan)**.", ["Scale out (App Service plan)"]),  # 3.4.8
                ("Under **Settings**, select **Configuration** (or **Environment variables** in newer UI, check "
                 "**General settings** tab).", ["Configuration", "Environment variables", "General settings"]),     # 3.4.11
                ("Under **Instant restore**, fill in **Azure Backup Resource Group**: name `platform-skycraft-swc-rpc`, "
                 "suffix `-rg`.", ["Azure Backup Resource Group"]),                                             # 5.2.2
                ("In the left menu, under **Settings**, select **Access keys**.", ["Access keys"]),           # 3.3.2
                ("Click **Containers** under **Data storage**", ["Containers"]),                               # 4.2.2
                ("Click **Containers** under the **Data storage** group.", ["Containers"])):
            with self.subTest(text=text):
                self.assertEqual(without_place(self.item(text)), {"kind": "action", "labels": labels, "line": 7,
                                                                   **({"roles": [None, None, "tab"]} if "General settings" in labels else {})})

    def test_an_item_that_names_only_a_place_is_no_item(self) -> None:
        self.assertIsNone(self.item("Under **Blob access tier (default)**, select the desired tier"))   # 4.2.4

    def test_a_place_in_a_chain_is_no_step(self) -> None:
        self.assertEqual(self.item("Under **Security + networking** → **Networking** → **Firewall**"),
                         {"kind": "navigation", "labels": ["Networking", "Firewall"], "line": 7})

    def test_a_tab_after_under_is_a_label(self) -> None:
        # A tab is clicked to show what is under it.
        for text, item in (
                ("Under the **Advanced** tab, check **Enable hierarchical namespace**",
                 {"kind": "action", "labels": ["Advanced", "Enable hierarchical namespace"], "checked": [1],
                  "roles": ["tab", None]}),
                ("Under **Networking** tab, select **Public endpoint**",
                 {"kind": "action", "labels": ["Networking", "Public endpoint"], "roles": ["tab", None]}),
                ("Under the **Basics** tabs, click **Next**", {"kind": "action", "labels": ["Basics", "Next"]}),
                ("Under **Settings** tabular data, click **Next**",
                 {"kind": "action", "labels": ["Next"], "within": "Settings"})):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), {**item, "line": 7})

    def test_a_label_that_repeats_and_is_named_a_tab_once_carries_the_tab_s_index(self) -> None:
        # 1.2.4, 1.2.6 to 1.2.9: the tab and the wizard's button are named the same.
        self.assertEqual(self.item("Click the **Review + assign** tab, then click **Review + assign**"),
                         {"kind": "action", "labels": ["Review + assign", "Review + assign"], "roles": ["tab", None],
                          "tabs": [0], "line": 7})

    def test_no_tab_index_without_a_repeated_label(self) -> None:
        for text in ("Click the **Review + assign** tab", "Click the **Members** tab, then click **Next**",
                     "Three tabs: **ARM** and **Bicep**; this section works with the **ARM** tab",   # 3.1.1
                     "Click **Delete**, then **Delete** in the dialog",                       # 1.3.14: two buttons
                     "Click **Upload**, then **Upload** (the Overwrite box is ticked)"):
            with self.subTest(text=text):
                self.assertNotIn("tabs", self.item(text))

    def test_your_own_account_is_the_signed_in_accounts_token(self) -> None:
        # 4.4.7: no bold label; the runner finds the account by its display name (#745).
        self.assertEqual(self.item("Search for your own account (the one you are signed in with)"),
                         {"kind": "search", "labels": ["[youraccount]"], "scope": "blade", "line": 7})
        for text in ("Click your account", "Select your account.", "click your account"):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), {"kind": "action", "labels": ["[youraccount]"], "line": 7})

    def test_other_account_sentences_are_read_as_before(self) -> None:
        for text in ("Click your account name in the top bar", "Search for your subscription", "Click your accounts"):
            with self.subTest(text=text):
                self.assertNotIn("[youraccount]", str(self.item(text)))

    def test_only_step_4_4_7_has_the_account_token(self) -> None:
        root = Path(__file__).resolve().parents[3]
        found = [(step["id"], item["kind"]) for guide in sorted(root.glob("module-*/*/lab-guide-*.md"))
                 for step in parse.parse_guide(guide)["steps"] for item in step["items"]
                 if item.get("labels") == ["[youraccount]"]]
        self.assertEqual(found, [("4.4.7", "search"), ("4.4.7", "action")])

    def test_an_action_under_a_place_names_the_place_it_is_below(self) -> None:
        # Step 2.2.10 item 4: two 'Create new' links are on the form, the one below the public IP wanted (#703).
        self.assertEqual(self.item("Under **Public IP address (IPv4)**, click **Create new**."),
                         {"kind": "action", "labels": ["Create new"], "within": "Public IP address (IPv4)",
                          "line": 7})
        self.assertNotIn("within", self.item("Click **Create new**."))

    def test_other_words_before_a_label_keep_it(self) -> None:
        for text, labels in (("Click **Understand**", ["Understand"]),
                             ("Thunder **A**", ["A"]),
                             ("Undergo **A**", ["A"])):
            with self.subTest(text=text):
                self.assertEqual(self.item(text), {"kind": "action", "labels": labels, "line": 7})


class NoClickListTests(unittest.TestCase):
    """A step without numbered items gives no click (#342); an Expected View list is read as
    before. The fixtures copy the shapes of 2.2.16 and 2.1.x."""

    def step(self, markdown: str) -> tuple[list[dict], str | None]:
        body = parse.split_steps(parse.strip_hidden(markdown.splitlines()))[0]["body"]
        items, expected, _, _ = parse.read_step(body)
        return items, expected

    def test_an_expected_view_with_text_is_read_as_before(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: View\n"
            "\n"
            "1. Click **Diagram**\n"
            "\n"
            "**Expected View**: A diagram of the hub.\n"
            "- **Spoke** is shown\n")
        self.assertEqual([i["labels"] for i in items], [["Diagram"], ["Spoke"]])
        self.assertIsNone(expected)

    def test_a_step_without_numbered_items_gives_no_clicks(self) -> None:
        items, expected = self.step(
            "### Step 9.9.1: Understand\n"
            "\n"
            "**Important Concepts**:\n"
            "\n"
            "- Locks at **subscription** level protect all\n"
            "- Use **CanNotDelete** on production\n")
        self.assertEqual(items, [])

    def test_its_form_table_still_gives_fields(self) -> None:
        items, _ = self.step(
            "### Step 9.9.1: Understand\n"
            "\n"
            "- Use **CanNotDelete** on production\n"
            "\n"
            "| Field | Value |\n"
            "|---|---|\n"
            "| Name | `lock-a` |\n")
        self.assertEqual([(i["kind"], i["label"]) for i in items], [("field", "Name")])


def step_items(markdown: str) -> list[dict]:
    body = parse.split_steps(parse.strip_hidden(markdown.splitlines()))[0]["body"]
    return parse.read_step(body)[0]


class BoxTableTests(unittest.TestCase):
    """A '| Box | Value |' table states check boxes as 'Leave **X** checked' and 'Check **X**'
    do (#680). The fixture copies the shape of Lab 2.1 Step 2.1.9."""

    PEERING = (
        "### Step 9.9.1: Peer\n"
        "\n"
        "1. Click **+ Add**.\n"
        "\n"
        "**Remote virtual network peering settings**:\n"
        "\n"
        "| Box | Value |\n"
        "| --- | ----- |\n"
        "| **Allow 'dev' to access 'hub'** | Ticked (default) |\n"
        "| **Allow 'dev' to receive forwarded traffic from 'hub'** | **Tick it** (not ticked by default) |\n"
        "| The gateway and route server boxes | Leave clear |\n"
        "| **Use remote gateway** | Unticked |\n"
        "| **Use route server** | Clear |\n"
        "\n"
        "2. Click **Add**.\n")

    def test_each_bold_row_is_a_stated_check_box(self) -> None:
        items = step_items(self.PEERING)
        self.assertEqual(items[1:5], [
            {"kind": "action", "labels": ["Allow 'dev' to access 'hub'"], "checked": [0], "stateOnly": [0], "line": 9},
            {"kind": "action", "labels": ["Allow 'dev' to receive forwarded traffic from 'hub'"], "checked": [0],
             "line": 10},
            {"kind": "action", "labels": ["Use remote gateway"], "unchecked": [0], "stateOnly": [0], "line": 12},
            {"kind": "action", "labels": ["Use route server"], "unchecked": [0], "line": 13}])

    def test_a_row_without_a_bold_label_is_no_item(self) -> None:
        labels = [i["labels"] for i in step_items(self.PEERING)]
        self.assertNotIn(["The gateway and route server boxes"], labels)
        self.assertEqual(len(labels), 6)

    def test_the_rows_match_the_list_items_that_state_the_same(self) -> None:
        self.assertEqual(parse.table_row_item(["**X**", "Ticked"], "box", 7), parse.list_item("Leave **X** checked", 7))
        self.assertEqual(parse.table_row_item(["**X**", "Tick it"], "box", 7), parse.list_item("Check **X**", 7))
        self.assertEqual(parse.table_row_item(["**X**", "Leave clear"], "box", 7),
                         parse.list_item("Leave **X** unchecked", 7))
        self.assertEqual(parse.table_row_item(["**X**", "Clear"], "box", 7), parse.list_item("Uncheck **X**", 7))

    def test_the_header_is_read_in_any_case(self) -> None:
        self.assertEqual(parse.table_form(["BOX", "value"]), "box")


class UnreadTableTests(unittest.TestCase):
    """A table that a numbered item asks to fill in, which the parser cannot read, is one 'unread'
    item (#680); an informational table stays unread silently. The fixture copies the shape of
    Lab 1.3 Step 1.3.16."""

    BUDGET = (
        "### Step 9.9.1: Alerts\n"
        "\n"
        "1. Fill in three rows under **Alert conditions** (leave the Action group column at None):\n"
        "\n"
        "| Level       | Share       |\n"
        "| ----------- | ----------- |\n"
        "| Actual cost | 50          |\n"
        "| Actual cost | 80          |\n"
        "\n"
        "2. Click **Create**\n")

    ALERTS = BUDGET.replace("Level       | Share      ", "Type        | % of budget")

    def test_a_table_a_numbered_item_introduces_is_one_unread_item(self) -> None:
        items = step_items(self.BUDGET)
        # 'under **Alert conditions**' names a place, no label (UNDER)
        self.assertEqual([i["kind"] for i in items], ["unread", "action"])
        self.assertEqual(items[0], {"kind": "unread", "header": "Level | Share", "line": 5})

    def test_the_alert_conditions_table_is_read_as_alert_rows(self) -> None:
        # 1.3.16 and 1.3.17: one 'alert' item per row; a row without a number is none
        items = step_items(self.ALERTS.replace("| Actual cost | 80          |", "| Actual cost | many        |"))
        self.assertEqual([i["kind"] for i in items], ["alert", "action"])
        self.assertEqual(items[0], {"kind": "alert", "type": "Actual cost", "percent": "50", "line": 7})

    def test_other_introductions_are_read_the_same_way(self) -> None:
        for intro in ("5. Add four subnets with **+ Add a subnet**:",
                      "Fill in the same four sections as in Step 2.1.9, with these values:",
                      "6. Click **+ Add a rule** and add the scale-out rule; then add the scale-in rule the same way:"):
            with self.subTest(intro=intro):
                items = step_items(f"### Step 9.9.1: X\n\n1. Click **A**\n{intro}\n\n| Name | Size | Zone |\n|---|---|---|\n"
                                   "| a | 1 | 2 |\n")
                self.assertEqual([i["kind"] for i in items][-1], "unread")

    def test_an_informational_table_stays_unread_silently(self) -> None:
        for intro in ("**Remote virtual network summary**:", "The script creates these resources:",
                      "1. Verify peering exists:", "1. Click **Peerings**."):
            with self.subTest(intro=intro):
                items = step_items(f"### Step 9.9.1: X\n\n1. Click **A**\n{intro}\n\n| Peering Name | Status |\n"
                                   "|---|---|\n| hub-to-dev | Connected |\n")
                self.assertNotIn("unread", [i["kind"] for i in items])

    LEADING = ("### Step 9.9.1: X\n\nCreate the remaining containers with **Private** access:\n\n"
               "| Container Name | Purpose |\n|---|---|\n| `box-a` | b |\n| `box-c` | d |\n\n"
               "1. Click **+ Add container**.\n")

    def test_a_leading_table_whose_rows_the_numbered_items_name_stays_unread_silently(self) -> None:
        # Lab 4.2 Step 4.2.3: the numbered items after the table enter each row themselves.
        items = step_items(self.LEADING + "2. Name: `box-a`\n3. Name: `box-c`\n")
        self.assertNotIn("unread", [i["kind"] for i in items])

    def test_a_leading_table_with_a_row_no_numbered_item_names_is_one_unread_item(self) -> None:
        # The old Step 2.2.12: 'for each of the three rows' enters none of them (#680).
        # A longer name that only contains a row's (`box-c-old`) does not name it.
        for rest in ("", "2. Name: `box-a`\n", "2. Name: `box-a`\n3. Name: `box-c-old`\n",
                     "For each row:\n\n2. Name it from the table.\n"):
            with self.subTest(rest=rest):
                items = step_items(self.LEADING + rest)
                self.assertEqual([i for i in items if i["kind"] == "unread"],
                                 [{"kind": "unread", "header": "Container Name | Purpose", "line": 5}])

    def test_a_leading_table_in_a_step_with_no_numbered_item_is_unread(self) -> None:
        items = step_items(self.LEADING.replace("1. Click **+ Add container**.\n", "- Each is private.\n"))
        self.assertEqual([i["kind"] for i in items], ["unread"])

    def test_a_form_table_after_such_an_item_is_read_as_before(self) -> None:
        items = step_items("### Step 9.9.1: X\n\n1. Fill in:\n\n| Field | Value |\n|---|---|\n| Name | `a` |\n")
        self.assertEqual([i["kind"] for i in items], ["field"])

    def test_no_lab_guide_holds_a_table_the_parser_cannot_read(self) -> None:
        # 2.1.8, 2.1.10 and 3.2.30 had grid tables (#680); they are form tables per subnet, section and rule now.
        root = Path(__file__).resolve().parents[3]
        for guide in sorted(root.glob("module-*/*/lab-guide-*.md")):
            with self.subTest(guide=guide.name):
                unread = [(s["id"], i["header"]) for s in parse.parse_guide(guide, root)["steps"]
                          for i in s["items"] if i["kind"] == "unread" and "byHand" not in i]
                self.assertEqual(unread, [])


class TableSectionTests(unittest.TestCase):
    """A field that comes under two table captions gets the caption as its 'section' (#730);
    the shape is Lab 2.1 Step 2.1.9."""

    PEERING = (
        "### Step 9.9.1: Peer\n\n1. Click **+ Add**.\n\n"
        "**Remote virtual network summary** (the spoke):\n\n"
        "| Field | Value |\n|---|---|\n| **Peering link name** | `a-to-b` |\n| **Virtual network** | `b` |\n\n"
        "**Local virtual network summary** (the hub):\n\n"
        "| Field | Value |\n|---|---|\n| **Peering link name** | `b-to-a` |\n")

    def test_a_label_under_two_captions_gets_each_caption_as_its_section(self) -> None:
        items = [i for i in step_items(self.PEERING) if i["kind"] == "field"]
        self.assertEqual([(i["label"], i.get("section")) for i in items],
                         [("Peering link name", "Remote virtual network summary"),
                          ("Virtual network", None),
                          ("Peering link name", "Local virtual network summary")])
        self.assertNotIn("caption", items[0])

    def test_a_label_under_one_caption_only_keeps_no_section(self) -> None:
        items = step_items("### Step 9.9.1: X\n\n1. Fill in:\n\n**Basics**:\n\n"
                           "| Field | Value |\n|---|---|\n| **Name** | `a` |\n")
        self.assertEqual([i.get("section") for i in items], [None])

    def test_a_table_without_a_caption_line_gives_no_section(self) -> None:
        items = step_items("### Step 9.9.1: X\n\n1. Fill in the first:\n\n| Field | Value |\n|---|---|\n| Name | `a` |\n\n"
                           "2. Fill in the second:\n\n| Field | Value |\n|---|---|\n| Name | `b` |\n")
        self.assertEqual([i.get("section") for i in items], [None, None])


class SearchBoxTests(unittest.TestCase):
    """'In the search box at the top ..., type **X**' is one global search (#730, Lab 2.1 Step 2.1.1)."""

    def test_the_sentence_is_one_global_search_for_the_typed_name(self) -> None:
        for text in ("In the search box at the top of the Azure Portal, type **Virtual network**. If it is not listed, "
                     "click **See more** in **Services**. Click **Virtual network** (service **Network foundation**).",
                     "In the search box at the top, type **Virtual network** and click the result."):
            with self.subTest(text=text[:40]):
                self.assertEqual(parse.list_item(text, 7), {"kind": "search", "labels": ["Virtual network"],
                                                            "scope": "global", "line": 7})

    def test_a_search_box_named_later_in_an_item_is_read_as_before(self) -> None:
        item = parse.list_item("Add the tags. In the search box at the top, type **Resource groups**.", 7)
        self.assertNotEqual(item and item["kind"], "search")


class LeaveListTests(unittest.TestCase):
    """'Leave **A**, **B** and **C** unticked' states every box of the list (#730, Lab 2.1 Step 2.1.1)."""

    def test_the_state_word_after_the_list_reaches_every_label(self) -> None:
        item = parse.list_item("Click **Next**. Leave **Alpha**, **Beta** and **Gamma** unticked (see Lab 2.2).", 7)
        self.assertEqual(item["labels"], ["Next", "Alpha", "Beta", "Gamma"])
        self.assertEqual((item["unchecked"], item["stateOnly"]), ([1, 2, 3], [1, 2, 3]))

    def test_a_list_without_a_state_word_is_clicked_as_before(self) -> None:
        item = parse.list_item("Leave **Alpha** and **Beta** as they are.", 7)
        self.assertNotIn("unchecked", item)


class AbsentControlTests(unittest.TestCase):
    def test_a_control_the_item_says_is_absent_is_no_click(self):
        item = parse.list_item("Click **Add IPv4 address space**; there is no text box and no **Add** button.", 1)
        self.assertEqual(item["labels"], ["Add IPv4 address space"])
        item = parse.list_item("Leave **Protection type** at **Network**. Do not pick **IP**: it is billed.", 1)
        self.assertEqual(item["labels"], ["Protection type", "Network"])


class TickedValueTests(unittest.TestCase):
    def test_ticked_is_a_check_box_state(self):
        from recording import checkbox_state

        self.assertIs(checkbox_state("Ticked (leave as it is)"), True)
        self.assertIs(checkbox_state("Unticked"), False)


class RemarkedValueTests(unittest.TestCase):
    def test_a_remark_after_a_bold_value_is_no_part_of_it(self):
        self.assertEqual(parse.field_value("**Zone-redundant** (default)"), "Zone-redundant")
        self.assertEqual(parse.field_value("`/27` (32 addresses)"), "/27 (32 addresses)")


class ProseValueTests(unittest.TestCase):
    """'Change **X** to `v`' is a value to enter, not only a click (#733)."""

    def items(self, text: str) -> list[tuple]:
        return [(i["kind"], i.get("labels") or i["label"], i.get("value"), i.get("literal", True))
                for i in parse.list_items(text, 7)]

    def test_a_code_value_is_a_field(self) -> None:
        self.assertEqual(self.items("Change **Instance count** to `3`"), [("field", "Instance count", "3", True)])

    def test_the_clicks_around_a_value_stay_clicks(self) -> None:
        self.assertEqual(
            self.items("Click **+ Associate**. Set **Virtual network** to `vnet` and **Subnet** to the subnet of "
                       "the table, then click **OK**."),
            [("action", ["+ Associate"], None, True), ("field", "Virtual network", "vnet", True),
             ("field", "Subnet", "the subnet of the table", False), ("action", ["OK"], None, True)])

    def test_a_bold_value_stays_a_click(self) -> None:
        for text in ("Change **Source** to **Application security group**.",
                     "Set **Source** to the **web** group"):
            with self.subTest(text=text):
                self.assertEqual([i[0] for i in self.items(text)], ["action"])

    def test_the_runner_never_types_words_about_a_value(self) -> None:
        from recording import field_action

        item = parse.list_items("Set **Subnet** to the subnet of the table.", 7)[0]
        step = {"id": "2.2.12"}
        self.assertEqual(field_action({"steps": {}}, step, item)[0], "instruction")
        overridden = {"steps": {"2.2.12": {"valueOverrides": {"Subnet": "AuthSubnet"}}}}
        self.assertEqual(field_action(overridden, step, item), ("type", "AuthSubnet"))

    def test_a_negated_or_captioned_item_gives_no_value(self) -> None:
        for text in ("Do not change **Region** to `East US`", "Don't set **Region** to `East US`",
                     "**Note**: you can set **Region** to `East US` later"):
            with self.subTest(text=text):
                self.assertNotIn("field", [i[0] for i in self.items(text)])

    def test_every_guide_gives_a_field_for_a_code_value(self) -> None:
        clause = re.compile(r"\*\*(?P<label>[^*]+)\*\*\s+(?:from\s+`[^`]*`\s+)?to\s+`(?P<value>[^`]+)`")
        found = 0
        for guide in Path(__file__).resolve().parents[3].glob("module-*/*/lab-guide-*.md"):
            fields = {(i["line"], i["label"], i["value"]) for step in parse.parse_guide(guide)["steps"]
                      for i in step["items"] if i["kind"] == "field"}
            lines = parse.strip_hidden(guide.read_text(encoding="utf-8-sig").splitlines())
            for step in parse.split_steps(lines):
                for number, line in step["body"]:
                    if parse.LIST_ITEM.match(line) and re.search(r"(?i)\b(?:change|set)\b", line):
                        for m in clause.finditer(line):
                            found += 1
                            with self.subTest(guide=guide.name, line=number):
                                # list_items' shortcut: a split item loses its 'If ...' condition.
                                self.assertIsNone(parse.CONDITIONAL.match(parse.LIST_ITEM.match(line)["text"]))
                                self.assertIn((number, m["label"], m["value"]), fields)
        self.assertGreaterEqual(found, 2)          # a sweep that reads nothing proves nothing


class SelectOptionsRowTests(unittest.TestCase):
    """A field row that says 'Select **A** and **B** only' picks options of a multi-select list
    (4.4.3's Permissions, #745): a navigation item that opens the field and sets each bold name."""

    def guide(self, value: str) -> str:
        return ("### Step 9.9.1: Policy\n\n8. Fill in:\n\n| Field | Value |\n| ----- | ----- |\n"
                f"| Permissions | {value} |\n| Start time | leave empty |\n")

    def test_the_bold_names_are_the_options_set_checked_and_never_clicked(self) -> None:
        items = step_items(self.guide("Select **Read** and **List** only"))
        self.assertEqual(items[0], {"kind": "navigation", "field": "Permissions", "labels": ["Read", "List"],
                                    "checked": [0, 1], "stateOnly": [0, 1], "line": 7, "only": True})
        self.assertEqual(items[1]["kind"], "field")

    def test_without_only_the_item_does_not_say_so_and_commas_list_the_names(self) -> None:
        item = step_items(self.guide("Select **Read**, **Write** and **List**"))[0]
        self.assertEqual((item["labels"], "only" in item), (["Read", "Write", "List"], False))

    def test_any_other_value_stays_a_field(self) -> None:
        for value in ("Select your permissions", "Select **Read** or **List**", "`Read`"):
            with self.subTest(value=value):
                self.assertEqual(step_items(self.guide(value))[0]["kind"], "field")


class OnlyIfTabTests(unittest.TestCase):
    """'Only if the wizard shows an Assignment type tab:' governs the items nested under it (#745)."""

    GUIDE = (
        "### Step 9.9.1: Assign\n"
        "\n"
        "1. On the **Members** tab:\n"
        "\n"
        "   - **Assign access to**: User, group, or service principal\n"
        "\n"
        "2. Only if the wizard shows an Assignment type tab (see above):\n"
        "\n"
        "   - **Assignment type**: Active\n"
        "   - **Assignment duration**: Permanent\n"
        "\n"
        "3. Click the **Review + assign** tab, then click **Review + assign**\n")

    def test_the_items_nested_under_the_lead_carry_its_tab_and_no_other_does(self) -> None:
        items = step_items(self.GUIDE)
        self.assertEqual([(i.get("label") or i["labels"][0], i.get("onlyIf")) for i in items],
                         [("Members", None), ("Assign access to", None),
                          ("Assignment type", {"tab": "Assignment type"}),
                          ("Assignment duration", {"tab": "Assignment type"}),
                          ("Review + assign", None)])

    def test_a_table_under_the_lead_is_governed_too(self) -> None:
        items = step_items("### Step 9.9.1: Assign\n\n1. Only if the wizard shows an Assignment type tab:\n\n"
                           "   | Field | Value |\n   |---|---|\n   | Assignment type | Active |\n\n2. Click **Next**\n")
        self.assertEqual([(i["kind"], i.get("onlyIf")) for i in items],
                         [("field", {"tab": "Assignment type"}), ("action", None)])

    def test_other_only_if_items_are_read_as_before(self) -> None:
        for lead in ("Only if `dev-assets` is not in the containers list: click **+ Add container**.",   # no target
                     "Only if you leave the course here: remove the endpoints",
                     "Only if the wizard shows an Assignment type tab, click **Next**"):
            with self.subTest(lead=lead):
                items = step_items(f"### Step 9.9.1: X\n\n1. {lead}\n2. Click **Next**\n")
                self.assertTrue(all("onlyIf" not in item for item in items))

    LISTED = (
        "### Step 9.9.1: Container\n\n"
        "1. Select `acct` → **Containers**\n"
        "2. Only if `dev-assets` is not in the containers list: click **+ Add container**. If it is there "
        "already - from an earlier run - go on to item 5.\n\n"
        "   A note about the name.\n\n"
        "3. In the *New container* pane, fill in:\n\n"
        "| Field | Value |\n| ----- | ----- |\n| Name  | `dev-assets` |\n\n"
        "4. Click **Create**\n"
        "5. On the `dev-assets` row, click **...** (More)\n")

    def test_the_items_up_to_the_target_carry_the_resource_and_the_lead_s_line(self) -> None:
        gate = {"absent": "dev-assets", "lead": 4}
        self.assertEqual([(i.get("label") or i["labels"][0], i.get("onlyIf")) for i in step_items(self.LISTED)],
                         [("acct", None), ("+ Add container", gate), ("Name", gate),
                          ("Create", gate), ("...", None)])

    def test_the_guides_gate_the_assignment_type_fields_and_the_missing_container_and_nothing_else(self) -> None:
        root = Path(__file__).resolve().parents[3]
        found = {}
        for guide in sorted(root.glob("module-*/*/lab-guide-*.md")):
            for step in parse.parse_guide(guide)["steps"]:
                for item in step["items"]:
                    if "onlyIf" in item:
                        found.setdefault(step["id"], []).append(item.get("label") or item["labels"][0])
        self.assertEqual(found, {**{step: ["Assignment type", "Assignment duration"]
                                    for step in ("1.2.4", "1.2.6", "1.2.7", "1.2.8", "1.2.9", "4.4.7")},
                                 "4.4.3": ["+ Add container", "Name", "Create"]})


class SearchThenMoreTests(unittest.TestCase):
    """A search with more steps after it in the same list item is a search item, then the rest."""

    def items(self, text: str) -> list[dict]:
        return [{key: value for key, value in item.items() if key != "line"} for item in parse.list_items(text, 7)]

    def search(self, label: str) -> dict:
        return {"kind": "search", "labels": [label], "scope": "global"}

    def test_the_rest_of_the_sentence_is_read_on_its_own(self) -> None:
        for text, label, rest in (
                ("Search for **Network security groups** and click **+ Create**.", "Network security groups",       # 2.2.4
                 {"kind": "action", "labels": ["+ Create"]}),
                ("In the Azure Portal, search for **Load balancer**, select it in the results, click **+ Create** and "
                 "choose **Standard Load balancer**.", "Load balancer",                                              # 2.3.13
                 {"kind": "action", "labels": ["+ Create", "Standard Load balancer"]}),
                ("In the **Azure Portal**, search for **Resource groups** and open `dev-rg`", "Resource groups",     # 3.1.1
                 {"kind": "action", "labels": ["dev-rg"], "resources": [0]}),
                ("Search for **Key vaults** → `a-kv` (resource group `a-rg`) → **+ Add**.", "Key vaults",            # 5.2.3
                 {"kind": "navigation", "labels": ["a-kv", "+ Add"], "resources": [0]}),
                ("Search for **Resiliency** and, under **Backup and recovery**, click **Reports**.", "Resiliency",   # 5.2.10
                 {"kind": "action", "labels": ["Reports"], "within": "Backup and recovery"}),
                ("Add the tags. In the search box at the top, type **Resource groups**, open `NetworkWatcherRG`, click "
                 "**Manage view** → **Show hidden types** (a menu item), then click `a-cm`. The page has no menu.",   # 5.3.6
                 "Resource groups",
                 {"kind": "navigation", "labels": ["NetworkWatcherRG", "Manage view", "Show hidden types", "a-cm"],
                  "resources": [0]})):
            with self.subTest(text=text):
                self.assertEqual(self.items(text), [self.search(label), rest])

    def test_the_result_the_guide_picks_is_the_one_searched_for(self) -> None:
        # 2.2.1, 2.2.6: the result has another name than the text typed.
        for text in ("In the **Azure Portal**, search for **Network security groups** and pick **Network security group** "
                     "from the results (it can be third, after two **Flow log** results). It opens **Foundation | Groups**.",
                     "Search for **Network security groups** and pick **Network security group** from the results."):
            with self.subTest(text=text):
                self.assertEqual(self.items(text), [self.search("Network security group")])

    def test_a_search_with_no_step_after_it_is_read_as_before(self) -> None:
        for text in ('Search for **"Khadgar Archmage"** (individual user)', "Search for and select **A**", "Search for **A**"):
            with self.subTest(text=text):
                self.assertEqual(parse.list_items(text, 7), [parse.list_item(text, 7)])

    def test_a_code_name_searched_in_a_chain_is_the_open_panes_search(self) -> None:
        self.assertEqual(self.items("**Next** → **+ Select members** → search `Backup Service` → select it → **Select**."), [
            {"kind": "navigation", "labels": ["Next", "+ Select members"]},
            {"kind": "search", "labels": ["Backup Service"], "scope": "blade"},
            {"kind": "navigation", "labels": ["Backup Service", "Select"]}])


class NamedChoiceTests(unittest.TestCase):
    """A code name right after 'check', 'select', 'choose' or 'open' is a step of its item."""

    def test_the_name_keeps_its_place(self) -> None:
        for text, expected in (
                ("**+ Select scope** → expand `a-rg` and check `a-vm` (or `b-vm` if only b exists) → **Apply**",
                 {"kind": "navigation", "labels": ["+ Select scope", "a-vm", "Apply"], "checked": [1]}),
                ("**+ Add** → the pane opens with `a-rg` already expanded: check `a-vm` → **Apply**.",
                 {"kind": "navigation", "labels": ["+ Add", "a-vm", "Apply"], "checked": [1]}),
                ("Under **Virtual machines**, click **Add**, check `a-vm` and `b-vm`, and click **OK**.",
                 {"kind": "action", "labels": ["Add", "a-vm", "b-vm", "OK"], "checked": [1, 2], "within": "Virtual machines"}),
                ("Click **Add groups**, tick `a-asg` and click **Add**",
                 {"kind": "action", "labels": ["Add groups", "a-asg", "Add"], "checked": [1]}),
                ("Click **Scope**, then select only `a-rg`. Click **Save**.",
                 {"kind": "action", "labels": ["Scope", "a-rg", "Save"], "checked": [1]}),
                ("Select the storage account: `a-sa`.", {"kind": "action", "labels": ["a-sa"]})):
            with self.subTest(text=text):
                self.assertEqual(parse.list_item(text, 7), {**expected, "line": 7})

    def test_a_resource_opened_before_a_place_is_an_item_of_its_own(self) -> None:
        # 5.2.6: "within" belongs to the item's first label, which is not what is opened.
        self.assertEqual(parse.list_items("Open `a-vm` and, under **Recovery** (expand it if it is collapsed), click **B**.", 7), [
            {"kind": "action", "labels": ["a-vm"], "resources": [0], "line": 7},
            {"kind": "action", "labels": ["B"], "within": "Recovery", "line": 7}])

    def test_other_code_is_no_step(self) -> None:
        for text in ("Open `template.json` in VS Code", "Choose `config.txt` on your computer",
                     "Run `Get-AzVM`, which lists `a-vm`", "Check that the table lists `a-vm`."):
            with self.subTest(text=text):
                self.assertIsNone(parse.list_item(text, 7))


class LeaveAloneTests(unittest.TestCase):
    """A value that says to leave the field as it is never stops the run."""

    def action(self, value: str) -> tuple[str, str]:
        return recording.field_action({"steps": {}}, {"id": "9.9.1"}, parse.field_item("A", value, 7))

    def test_leave_empty_leaves_the_field_as_it_is(self) -> None:
        for value in ("leave empty", "Leave blank", "leave empty (optional)"):
            with self.subTest(value=value):
                self.assertEqual(self.action(value)[0], "skip")

    def test_leave_unchecked_with_a_remark_is_the_state(self) -> None:
        for value in ("Leave unchecked (the default)", "leave unchecked (it is greyed out: preview needs slots)"):
            with self.subTest(value=value):
                action, typed = self.action(value)
                self.assertEqual((action, recording.checkbox_state(typed)), ("type", False))

    def test_other_leave_values_stay_instructions(self) -> None:
        self.assertEqual(self.action("Leave default")[0], "instruction")


class UnderFieldTests(unittest.TestCase):
    def test_choose_under_a_field_sets_that_field(self) -> None:
        # 4.2.5: 'Then' is a dropdown; clicking the option needs it open.
        self.assertEqual(parse.list_item("Under **Then**, choose **Move to cool storage**.", 7),
                         {"kind": "field", "label": "Then", "value": "Move to cool storage", "line": 7})


class ByHandTests(unittest.TestCase):
    """An instruction outside the Portal is an 'unread' item, so that no run passes it silently."""

    def unread(self, markdown: str) -> list[str]:
        return [i["header"] for i in step_items("### Step 9.9.1: X\n\n" + markdown) if i["kind"] == "unread"]

    def test_an_instruction_with_no_item_is_marked(self) -> None:
        self.assertEqual(self.unread("1. Click **A**\n   - Open the URL in a private window\n2. Copy the URL `x`\n"),
                         ["Open the URL in a private window", "Copy the URL x"])
        item = step_items("### Step 9.9.1: X\n\n1. Click **A**\n2. Reload the tab.\n")[1]
        self.assertEqual(item, {"kind": "unread", "header": "Reload the tab.", "byHand": True, "line": 4})

    def test_prose_read_items_and_steps_outside_the_portal_are_not(self) -> None:
        for markdown in ("1. Click **A**\n2. Wait two minutes\n3. Fill in:\n", "1. Open **Azure Portal**\n2. Click **A**\n",
                         "1. Open a terminal\n2. Run the script\n", "- Open VS Code\n- Use **A**\n"):
            with self.subTest(markdown=markdown):
                self.assertEqual(self.unread(markdown), [])


class ExpectedViewTests(unittest.TestCase):
    def test_an_expected_view_list_is_no_action(self) -> None:
        # 1.3.10: the list says what the blade shows.
        items = step_items("### Step 9.9.1: X\n\n1. Click **A**\n\n**Expected View**:\n\n- **Overall compliance**\n- **B**\n\n"
                           "2. Click **C**\n")
        self.assertEqual([i["labels"] for i in items], [["A"], ["C"]])


if __name__ == "__main__":
    unittest.main()
