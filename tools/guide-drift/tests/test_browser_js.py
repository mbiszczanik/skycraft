"""Headless Chromium tests of the runner's in-page JavaScript and of the Playwright behaviours its
lookups rely on (#342).

test_runner.py's fakes answer BLADE_OF_JS, NEXT_CONTROL_JS, LIST_SCROLL_JS and FIELD_KIND_JS as
their author assumed the browser would. Here each script runs in a real page, built with
page.set_content in the shapes the Lab 1.3 runs saw: two blades side by side and a region nested
in one, a text label before an unnamed combo box, a list that scrolls, a policy picker's grid with
a header row and a 'Select' radio per row. The Playwright behaviours the lookups depend on are
pinned too: get_by_text(exact) returns the innermost element, a row's get_by_role("gridcell",
name=..., exact=True) matches the whole name only, and an attribute set on a Locator stays on it.
Every name is a neutral one: no tenant, subscription or account.

The whole module is skipped when Playwright cannot be imported or Chromium does not launch. The CI
runner installs neither, so a CI run is no evidence for these tests: run them locally and quote
the count and the exit code. From tools/guide-drift:

    python -B -m unittest tests.test_browser_js -v
"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    from playwright.sync_api import sync_playwright
    import run  # noqa: E402 - imports Playwright itself
except ImportError as error:        # CI: no Playwright
    IMPORT_ERROR: ImportError | None = error
else:
    IMPORT_ERROR = None

PLAYWRIGHT = None
BROWSER = None
VIEWPORT = {"width": 1440, "height": 900}      # the runner's window


def setUpModule() -> None:
    global PLAYWRIGHT, BROWSER
    if IMPORT_ERROR is not None:
        raise unittest.SkipTest(f"Playwright cannot be imported: {IMPORT_ERROR}")
    if not callable(sync_playwright):       # test_runner.py's stub, loaded first where Playwright is missing
        raise unittest.SkipTest("Playwright is not installed (only test_runner.py's stub is loaded)")
    try:
        PLAYWRIGHT = sync_playwright().start()
        BROWSER = PLAYWRIGHT.chromium.launch()
    except Exception as error:      # noqa: BLE001 - no Chromium, or it cannot start here
        if PLAYWRIGHT is not None:
            PLAYWRIGHT.stop()
        raise unittest.SkipTest(f"Chromium does not launch: {error}")


def tearDownModule() -> None:
    if BROWSER is not None:
        BROWSER.close()
    if PLAYWRIGHT is not None:
        PLAYWRIGHT.stop()


class BrowserTestCase(unittest.TestCase):
    """One page at the runner's window size per class, its content replaced by every test's own
    (show): a new page costs seconds on Windows."""

    @classmethod
    def setUpClass(cls) -> None:
        context = BROWSER.new_context(viewport=VIEWPORT)
        cls.addClassCleanup(context.close)
        cls.page = context.new_page()

    def show(self, body: str) -> None:
        self.page.set_content(f"<!doctype html><html><head><style>{self.STYLE}</style></head>"
                              f"<body>{body}</body></html>")

    # Blades are side by side, as the Portal parks earlier ones to the left of the newest.
    STYLE = ("[role=region].blade { position: absolute; top: 0; width: 600px; height: 800px; } "
             "[role=combobox], input { display: block; height: 24px; width: 200px; }")

    @staticmethod
    def id_of(element) -> str:
        return element.evaluate("e => e.id")


class HoldsValueTests(BrowserTestCase):
    """holds_value on the greyed-out controls of 'Add inbound security rule' (2.2.12, #680): Service
    'SSH' fills the port box and picks the protocol, then disables both."""

    def test_a_disabled_control_holds_only_the_value_it_shows(self) -> None:
        self.show('<input id=port value=22 disabled>'
                  '<div id=protocol role=radiogroup aria-label=Protocol aria-disabled=true>'
                  '<div role=radio aria-checked=false aria-disabled=true>Any</div>'
                  '<div role=radio aria-checked=true aria-disabled=true>TCP</div></div>')
        for where, value, expected in (("#port", "22", True), ("#port", "8080", False),
                                       ("#protocol", "TCP", True), ("#protocol", "Any", False)):
            with self.subTest(where=where, value=value):
                self.assertEqual(run.holds_value(self.page.locator(where), value), expected)


class UploadAndTabTests(BrowserTestCase):
    """The file dialog of 'Browse for files' and the tab an Expected Result names (#759)."""

    def runner(self, guide: str = ""):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        (Path(folder.name) / "guide.md").write_text(guide, encoding="utf-8")
        r = run.Runner.__new__(run.Runner)
        r.page, r.steps = self.page, {"guide": "guide.md"}
        r.args = SimpleNamespace(repo_root=folder.name, run_id="r1")
        return r

    def test_the_one_text_file_a_line_names_is_handed_to_the_dialog(self) -> None:
        r = self.runner("Click **Browse for files**, choose your `hello-skycraft.txt`\n"
                        "Click **Browse for files**\n`a.txt` and `b.txt`\n")
        self.show("<input id=file type=file hidden><button onclick='file.click()'>Browse for files</button>")
        r.choose_file(self.page.get_by_role("button", name=run.BROWSE_FILES), r.file_to_upload(1))
        self.assertEqual(self.page.evaluate("async () => [file.files[0].name, await file.files[0].text()]"),
                         ["hello-skycraft.txt", "Hello from SkyCraft, run r1\n"])
        for line in (2, 3, 9):
            self.assertIsNone(r.file_to_upload(line), line)

    def test_a_tab_that_is_not_selected_is_opened(self) -> None:
        self.show("<div role=tablist><button role=tab aria-selected=true>Check access</button>"
                  "<button role=tab aria-selected=false onclick='seen.textContent=\"opened\"'>Role assignments</button>"
                  "</div><p id=seen></p>")
        r = self.runner()
        self.assertFalse(r.open_tab("Check access"))
        self.assertFalse(r.open_tab("Deny assignments"))
        self.assertTrue(r.open_tab("Role assignments"))
        self.assertEqual(self.page.locator("#seen").text_content(), "opened")


class SectionTests(BrowserTestCase):
    """'Under **Stored access policies**, click **+ Add policy**' (4.4.3 item 7, #745): the container's
    Access policy pane has a second '+ Add policy' under 'Immutable blob storage', which creates a
    legal hold. The stored access policy button is named 'Add stored access policy'; the immutable one
    'Add policy'; both show '+ Add policy'."""

    STORED = '<button id=stored aria-label="Add stored access policy"><i>+</i><span>Add policy</span></button>'
    IMMUTABLE = '<button id=immutable aria-label="Add policy"><i>+</i><span>Add policy</span></button>'

    def pane(self, stored: str = STORED) -> None:
        self.show(f"<h3>Stored access policies</h3>{stored}<h3>Immutable blob storage</h3>{self.IMMUTABLE}")

    def test_the_control_under_the_named_heading_is_taken_whatever_its_name(self) -> None:
        self.pane()
        self.assertEqual(self.id_of(run.find_exact(self.page, "+ Add policy", within="Stored access policies")), "stored")
        self.assertEqual(self.id_of(run.find_exact(self.page, "+ Add policy", within="Immutable blob storage")),
                         "immutable")

    def test_a_section_without_the_control_is_not_found_and_never_gives_the_next_sections(self) -> None:
        self.pane(stored="")
        self.assertIsNone(run.find_exact(self.page, "+ Add policy", within="Stored access policies"))

    def test_without_a_section_two_buttons_that_show_the_same_text_are_ambiguous(self) -> None:
        self.pane()
        with self.assertRaises(run.Ambiguous):
            run.find_exact(self.page, "+ Add policy")

    def test_a_deeper_heading_stays_in_the_section_and_a_same_level_one_ends_it(self) -> None:
        self.show("<h2>Policies</h2><h3>Stored</h3><button id=inner>Add</button><h2>Other</h2><button id=outer>Add</button>")
        self.assertEqual(self.id_of(run.find_exact(self.page, "Add", within="Policies")), "inner")
        self.assertEqual(self.id_of(run.find_exact(self.page, "Add", within="Other")), "outer")

    def test_a_menu_group_named_like_a_heading_with_no_such_control_keeps_the_old_lookup(self) -> None:
        # 'Under **Networking**' names a menu group; the page has a 'Networking' card heading too.
        self.show("<nav><a href=# id=menu>Network settings</a></nav><h2>Networking</h2><p>Card</p>")
        self.assertEqual(self.id_of(run.find_exact(self.page, "Network settings", within="Networking")), "menu")


class NextToTests(BrowserTestCase):
    """'Next to `key1`, click **Rotate key**' (4.4.5, #745): the Access keys page has one Rotate key button per key."""

    KEYS = ('<table><tr><td>key1</td><td>Last rotated</td><td><button id=r1>Rotate key</button></td></tr>'
            '<tr><td>key2</td><td>Last rotated</td><td><button id=r2>Rotate key</button></td></tr></table>')

    def test_each_key_has_its_own_rotate_button(self) -> None:
        self.show(self.KEYS)
        self.assertEqual(self.id_of(run.find_exact(self.page, "Rotate key", near="key1")), "r1")
        self.assertEqual(self.id_of(run.find_exact(self.page, "Rotate key", near="key2")), "r2")

    def test_without_the_neighbour_the_two_buttons_are_ambiguous(self) -> None:
        self.show(self.KEYS)
        with self.assertRaises(run.Ambiguous):
            run.find_exact(self.page, "Rotate key")

    def test_a_container_of_both_keys_tells_nothing_and_finds_no_control(self) -> None:
        self.show('<div>key1 key2<button>Rotate key</button><button>Rotate key</button></div>')
        self.assertIsNone(run.find_exact(self.page, "Rotate key", near="key1"))

    def test_a_shared_ancestor_of_two_sections_never_hands_over_the_other_keys_button(self) -> None:
        # Review of c0bdf3d: key1's own button is absent; main holds key1's text and key2's lone button.
        self.show('<main><section>key1</section><section>key2<button id=r2>Rotate key</button></section></main>')
        self.assertIsNone(run.find_exact(self.page, "Rotate key", near="key1"))
        self.assertEqual(self.id_of(run.find_exact(self.page, "Rotate key", near="key2")), "r2")

    def test_the_same_sections_with_key1s_own_button_give_each_its_own(self) -> None:
        self.show('<main><section>key1<button id=r1>Rotate key</button></section>'
                  '<section>key2<button id=r2>Rotate key</button></section></main>')
        self.assertEqual(self.id_of(run.find_exact(self.page, "Rotate key", near="key1")), "r1")
        self.assertEqual(self.id_of(run.find_exact(self.page, "Rotate key", near="key2")), "r2")

    def test_a_value_text_beside_the_control_is_no_sibling_of_the_neighbour(self) -> None:
        # 4.4.2 item 3: 'Public network access  Enabled from all networks  Manage'.
        self.show('<div><span>Public network access</span><div>Enabled from all networks <a id=m href=#>Manage</a></div></div>'
                  '<div><span>Resource settings</span><a href=#>Manage</a></div>')
        self.assertEqual(self.id_of(run.find_exact(self.page, "Manage", near="Public network access")), "m")

    def test_a_cards_layout_with_the_text_in_a_heading_works_too(self) -> None:
        self.show('<section><h4>key1</h4><div><div><button id=r1>Rotate key</button></div></div></section>'
                  '<section><h4>key2</h4><div><div><button id=r2>Rotate key</button></div></div></section>')
        self.assertEqual(self.id_of(run.find_exact(self.page, "Rotate key", near="key2")), "r2")


    def test_the_confirmation_shows_whose_control_was_found(self) -> None:
        # The layouts the structure check cannot tell apart (key1's button absent): a person reads 'key2'.
        for other in ("<span>key</span><span>2</span>", "<a href=#>key2</a>"):
            for label in ("Rotate key", "Delete"):
                with self.subTest(other=other, label=label):
                    self.show(f"<main><section>key1</section><section>{other}"
                              f"<div><button id=b><i>\ue72c</i> {label}</button></div></section></main>")
                    shown = self.page.locator("#b").evaluate(run.AROUND_JS)
                    self.assertIn("key2", shown)
                    self.assertNotIn("key1", shown)

    def test_the_confirmation_never_shows_a_revealed_key(self) -> None:
        self.show("<div>key1 <button id=b>Rotate key</button><input value=revealed></div>")
        self.assertEqual(self.page.locator("#b").evaluate(run.AROUND_JS), "key1 Rotate key")

    def test_a_yes_is_only_for_the_control_that_was_shown(self) -> None:
        # Review of 8b7bda2: key1's button goes away while the person is asked; the locator then finds key2's.
        one = "<section id=s1><b>key1</b> <button id=r1>Rotate key</button></section>"
        two = "<section id=s2><b>key2</b> <button id=r2>Rotate key</button></section>"
        for change, expected in (("", "r1"),
                                 ("document.querySelector('#s1').remove()", None),
                                 ("document.querySelector('#s1').outerHTML = document.querySelector('#s2').outerHTML", None),
                                 ("document.querySelector('#s1 b').textContent = 'key2'", None)):
            with self.subTest(change=change):
                self.show(one + two)

                def answer(text: str) -> str:
                    self.page.evaluate(change or "0")
                    return "y"

                r = mock.Mock(page=self.page, prompt=answer, secrets=set(), redactor=run.Redactor("contoso.com", "00000000-0000-0000-0000-000000000000"))
                picked = self.page.get_by_role("button", name="Rotate key", exact=True).nth(0)
                with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(run, "FIND_TIMEOUT_MS", 300):
                    found = run.Runner.confirmed_next_to(r, picked, "Rotate key", "key1")
                self.assertEqual(found and self.id_of(found), expected)

    def test_a_text_that_does_not_name_the_neighbour_is_refused_unasked(self) -> None:
        # Review of 48aa57b: 'Actions Rotate key' stayed the same while the heading above went from key1 to key2.
        self.show("<section><h3>key1</h3><div>Actions <button id=b>Rotate key</button></div></section>")
        r = mock.Mock(page=self.page, secrets=set(), redactor=run.Redactor("contoso.com", "00000000-0000-0000-0000-000000000000"))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(run.Runner.confirmed_next_to(r, self.page.locator("#b"), "Rotate key", "key1"))
        r.prompt.assert_not_called()

    def test_a_yes_does_not_pass_to_a_control_with_the_same_surroundings(self) -> None:
        # Both boxes read the same, so only the element itself tells that the first one went away.
        self.show("<p id=p1>key1 <button id=r1>Rotate key</button></p>"
                  "<p id=p2>key1 <button id=r2>Rotate key</button></p>")

        def answer(text: str) -> str:
            self.page.evaluate("document.querySelector('#p1').remove()")
            return "y"

        r = mock.Mock(page=self.page, prompt=answer, secrets=set(), redactor=run.Redactor("contoso.com", "00000000-0000-0000-0000-000000000000"))
        picked = self.page.get_by_role("button", name="Rotate key", exact=True).nth(0)
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(run, "FIND_TIMEOUT_MS", 300):
            self.assertIsNone(run.Runner.confirmed_next_to(r, picked, "Rotate key", "key1"))


class RoleWordTests(BrowserTestCase):
    """The IAM blade's 'Check access' tab and 'Check access' button (1.2.10, #745)."""

    PAGE = '<div role=tablist><button role=tab id=tab>Check access</button></div><button id=btn>Check access</button>'

    def test_the_role_word_picks_the_tab_or_the_button(self) -> None:
        self.show(self.PAGE)
        self.assertEqual(self.id_of(run.find_exact(self.page, "Check access", role="tab")), "tab")
        self.assertEqual(self.id_of(run.find_exact(self.page, "Check access", role="button")), "btn")

    def test_a_role_nobody_has_leaves_the_old_lookup(self) -> None:
        self.show('<button id=btn>Save</button>')
        self.assertEqual(self.id_of(run.find_exact(self.page, "Save", role="link")), "btn")


class BladeTests(BrowserTestCase):
    """BLADE_OF_JS and newest_blade: a resource group's pane open beside the list it came from
    (run B, 1.3.11), both menus showing 'Tags'."""

    LIST = "Resource Manager | Resource groups [tenantname]"
    PANE = "prod-skycraft-swc-rg Resource group"

    def two_blades(self, pane_extra: str = "", list_extra: str = "") -> None:
        self.show(f'<div role=region class=blade aria-label="{self.LIST}" style="left: 0">'
                  f'<a href="#" id=list-tags>Tags</a>{list_extra}</div>'
                  f'<div role=region class=blade aria-label="{self.PANE}" style="left: 700px">'
                  f'<a href="#" id=pane-tags>Tags</a>{pane_extra}</div>'
                  '<a href="#" id=outside>Outside</a>')

    def test_blade_of_reads_the_closest_region_s_label_and_left_edge(self) -> None:
        self.two_blades()
        self.assertEqual(self.page.locator("#pane-tags").evaluate(run.BLADE_OF_JS), [self.PANE, 700])
        self.assertEqual(self.page.locator("#list-tags").evaluate(run.BLADE_OF_JS), [self.LIST, 0])
        self.assertIsNone(self.page.locator("#outside").evaluate(run.BLADE_OF_JS))

    def test_tags_in_both_blades_is_the_pane_s(self) -> None:
        self.two_blades()
        self.assertEqual(self.id_of(run.find_in_roles(self.page, "Tags", run.ACTION_ROLES)), "pane-tags")

    def test_a_region_nested_in_a_blade_is_the_closest_one(self) -> None:
        self.two_blades(pane_extra='<div role=region aria-label="Menu" style="margin-left: 200px">'
                                   '<a href="#" id=menu-locks>Locks</a></div>',
                        list_extra='<a href="#" id=list-locks>Locks</a>')
        blade = self.page.locator("#menu-locks").evaluate(run.BLADE_OF_JS)
        self.assertEqual(blade[0], "Menu")
        self.assertGreaterEqual(blade[1], 900)
        self.assertEqual(self.id_of(run.find_in_roles(self.page, "Locks", run.ACTION_ROLES)), "menu-locks")

    def test_two_matches_in_the_newest_blade_are_ambiguous(self) -> None:
        self.two_blades(pane_extra='<a href="#" id=pane-tags-2>Tags</a>')
        found = run.visible_across_frames(self.page, lambda f: f.get_by_role("link", name="Tags", exact=True))
        self.assertEqual(len(found), 3)
        with self.assertRaises(run.Ambiguous):
            run.newest_blade(found)

    def test_the_newest_blade_s_refresh_menu_item_wins_over_an_older_blade_s_button(self) -> None:
        # Runner.refresh_view on the real page: a button in the list, a menu item in the pane.
        self.two_blades(list_extra="<button onclick=\"document.body.dataset.refreshed = 'list'\">Refresh</button>",
                        pane_extra="<div role=menuitem tabindex=0 "
                                   "onclick=\"document.body.dataset.refreshed = 'pane'\">Refresh</div>")
        run.Runner.refresh_view(SimpleNamespace(page=self.page))
        self.assertEqual(self.page.evaluate("document.body.dataset.refreshed"), "pane")

    def portal_blades(self) -> None:
        # The Portal's own shape (run 20261017-003656): a blade is a <section class=fxs-blade>
        # labelled by its title and subtitle, with no role attribute.
        self.show('<section class=fxs-blade aria-labelledby="l1 l2" style="position: absolute; left: 0; width: 600px">'
                  '<h2 id=l1>Resource groups</h2><div id=l2>Resource Manager</div>'
                  '<a href="#" id=list-tags>Tags</a></section>'
                  '<section class=fxs-blade aria-labelledby="p1 p2" style="position: absolute; left: 700px; width: 600px">'
                  '<h2 id=p1>prod-skycraft-swc-rg</h2><div id=p2>Resource group</div>'
                  '<a href="#" id=pane-tags>Tags</a></section>')

    def test_a_portal_blade_is_a_section_named_by_its_labelling_elements(self) -> None:
        self.portal_blades()
        self.assertEqual(self.page.locator("#pane-tags").evaluate(run.BLADE_OF_JS),
                         ["prod-skycraft-swc-rg Resource group", 700])
        self.assertEqual(self.id_of(run.find_in_roles(self.page, "Tags", run.ACTION_ROLES)), "pane-tags")

    def test_an_element_in_a_frame_outside_any_region_is_in_the_blade_of_its_iframe(self) -> None:
        # Cost analysis renders in an iframe of the subscription's blade, beside the Subscriptions
        # list, and both show 'Add filter' (run 20261017-095926).
        self.show('<section aria-label="Subscriptions" style="position: absolute; left: 0; width: 600px">'
                  '<button id=list-filter>Add filter</button></section>'
                  '<section aria-label="Cost analysis" style="position: absolute; left: 700px; width: 700px">'
                  '<iframe style="width: 650px; height: 300px" '
                  'srcdoc="<main><button id=cost-filter>Add filter</button></main>"></iframe></section>')
        frame = self.page.frames[1]
        frame.wait_for_selector("#cost-filter")
        self.assertEqual(run.blade_of(frame.locator("#cost-filter")), ["Cost analysis", 700])
        found = run.visible_across_frames(self.page, lambda f: f.get_by_role("button", name="Add filter", exact=True))
        self.assertEqual(len(found), 2)
        self.assertEqual(self.id_of(run.newest_blade(found)), "cost-filter")

    def test_a_region_inside_an_iframe_is_placed_by_its_left_edge_on_the_page(self) -> None:
        # The iframe's own region starts at its x=0, which is page x=700: the newer pane on the right.
        self.show('<section aria-label="Resource groups" style="position: absolute; left: 200px; width: 400px">'
                  '<a href="#" id=list-tags>Tags</a></section>'
                  '<iframe style="position: absolute; left: 700px; width: 600px; height: 300px; border: 0" '
                  'srcdoc="<body style=margin:0><section aria-label=Pane style=position:absolute;left:0>'
                  '<a href=# id=pane-tags>Tags</a></section></body>"></iframe>')
        frame = self.page.frames[1]
        frame.wait_for_selector("#pane-tags")
        self.assertEqual(run.blade_of(frame.locator("#pane-tags")), ["Pane", 700])
        found = run.visible_across_frames(self.page, lambda f: f.get_by_role("link", name="Tags", exact=True))
        self.assertEqual(len(found), 2)
        self.assertEqual(self.id_of(run.newest_blade(found)), "pane-tags")

    def test_a_react_blade_is_an_iframe_in_no_region_and_stands_by_its_left_edge(self) -> None:
        # The Resource groups list and a group's pane, each a React iframe beside the other, each
        # with a 'More commands' (run 20261017-123546, 1.3.6).
        self.show('<main><iframe style="position: absolute; left: 0; width: 580px; height: 300px" '
                  'srcdoc="<button id=list-more>More commands</button>"></iframe>'
                  '<iframe style="position: absolute; left: 600px; width: 800px; height: 300px" '
                  'srcdoc="<button id=pane-more>More commands</button>"></iframe></main>')
        list_frame, pane_frame = self.page.frames[1], self.page.frames[2]
        list_frame.wait_for_selector("#list-more")
        pane_frame.wait_for_selector("#pane-more")
        self.assertEqual(run.blade_of(pane_frame.locator("#pane-more")), [run.IFRAME_BLADE, 600])
        found = run.visible_across_frames(self.page, lambda f: f.get_by_role("button", name="More commands",
                                                                              exact=True))
        self.assertEqual(len(found), 2)
        self.assertEqual(self.id_of(run.newest_blade(found)), "pane-more")

    def iam_blades(self, rendered: bool = True) -> None:
        # The Subscriptions list and, beside it, a subscription's Access control (IAM): the list's
        # command bar has 'Add'; so does the IAM's (a menu), next to an 'Add' button in its
        # 'Grant access' card (run 20261222-131141, 1.2.4). Before it has rendered, the blade is empty.
        iam = ('<div class=fxs-commandBar><button id=iam-add aria-haspopup=true>Add</button></div>'
               '<div class=fxs-part><button id=card-add>Add</button></div>') if rendered else ""
        self.show('<section class=fxs-blade aria-label="Subscriptions" style="position: absolute; left: 0; width: 600px">'
                  '<div class=fxs-commandBar><button id=list-add>Add</button></div></section>'
                  '<section class=fxs-blade aria-label="Access control (IAM)" '
                  f'style="position: absolute; left: 700px; width: 600px">{iam}</section>')

    def test_the_newest_blade_s_command_bar_wins_over_its_content_and_the_older_blade(self) -> None:
        self.iam_blades()
        self.assertEqual(self.id_of(run.find_exact(self.page, "+ Add")), "iam-add")

    def test_in_older_blade_tells_the_list_from_the_newest_blade(self) -> None:
        self.iam_blades()
        self.assertTrue(run.in_older_blade(self.page, self.page.locator("#list-add")))
        self.assertFalse(run.in_older_blade(self.page, self.page.locator("#iam-add")))
        self.show('<section class=fxs-blade aria-label="Subscriptions"><button id=only>Add</button></section>')
        self.assertFalse(run.in_older_blade(self.page, self.page.locator("#only")))

    def test_looking_for_holds_the_older_blade_s_add_until_the_newest_blade_renders_its_own(self) -> None:
        runner = SimpleNamespace(page=self.page, redactor=run.Redactor("x.onmicrosoft.com", "t"), field_frame=None)
        self.iam_blades(rendered=False)
        look = run.Runner.looking_for(runner, "+ Add", "navigation")
        self.assertIsNone(look())
        self.iam_blades()
        self.assertEqual(self.id_of(look()), "iam-add")

    ROLE_LIST = ('<div class=fxs-part><div role=grid><div role=row><div role=gridcell>Reader</div></div></div>'
                 '<div class=fxc-gc-pager><nav aria-label=Pagination class=fxc-pager-navigation><ol><li>'
                 '<button id=page-prev>Previous</button></li><li><button id=page-next>Next</button></li></ol></nav>'
                 '</div><div class=msportalfx-docking-footer>'
                 '<div role=button tabindex=0 id=foot-review>Review + assign</div>'
                 '<div role=button tabindex=0 id=foot-prev>Previous</div>'
                 '<div role=button tabindex=0 id=foot-next>Next</div></div></div>')

    def test_the_wizard_footers_next_wins_over_the_role_lists_pagination(self) -> None:
        # Step 1.2.7: the Job function roles list has more than one page.
        self.show(self.ROLE_LIST)
        for label, wanted in (("Next", "foot-next"), ("Previous", "foot-prev"), ("Review + assign", "foot-review")):
            with self.subTest(label=label):
                self.assertEqual(self.id_of(run.find_exact(self.page, label)), wanted)

    def test_pagination_alone_or_two_footers_stay_ambiguous(self) -> None:
        self.show(self.ROLE_LIST.replace('<div role=button tabindex=0 id=foot-next>Next</div>', ""))
        self.assertEqual(self.id_of(run.find_exact(self.page, "Next")), "page-next")      # the only match
        self.show(self.ROLE_LIST + self.ROLE_LIST.replace("page-", "p2-").replace("foot-", "f2-"))
        with self.assertRaises(run.Ambiguous):
            run.find_exact(self.page, "Review + assign")

    WIZARD_TABS = ('<div role=tablist><div role=tab id=tab-review aria-selected=true>Review + assign</div>'
                   '<div role=tab id=tab-members aria-selected=false>Members</div></div>')

    def test_the_review_assign_tab_is_not_taken_for_the_footer_button_of_the_same_name(self) -> None:
        # 1.2.4: 'Click the **Review + assign** tab, then click **Review + assign**'.
        self.show(self.WIZARD_TABS + self.ROLE_LIST)
        tab = run.find_exact(self.page, "Review + assign", tab=True)
        self.assertEqual(self.id_of(tab), "tab-review")
        self.assertTrue(run.option_selected(tab))        # selected already: the runner does not click it
        self.assertEqual(self.id_of(run.find_exact(self.page, "Review + assign")), "foot-review")
        self.assertEqual(self.id_of(run.find_exact(self.page, "Members", tab=True)), "tab-members")
        self.assertFalse(run.option_selected(run.find_exact(self.page, "Members", tab=True)))
        self.assertIsNone(run.find_exact(self.page, "Next", tab=True))    # no tab of that name: no button taken

    MEMBERS = ('<input id=q role=searchbox aria-controls=members>'
               '<div id=members role=grid><div role=row><div role=gridcell><div class=ext-identity-title>'
               'Illidan Stormrage(Guest)</div><div>illidan@example.invalid</div></div></div></div>')

    def test_a_guest_row_of_the_members_pane_is_listed_by_its_name_and_the_click_resolves_to_its_cell(self) -> None:
        # 1.2.9, 4.4.7: the name and the guest mark share one text node; the address is another.
        self.show(self.MEMBERS)
        box = self.page.locator("#q")
        self.assertTrue(run.listed(self.page, box, "Illidan Stormrage"))
        self.assertFalse(run.listed(self.page, box, "Illidan"))
        self.assertFalse(run.listed(self.page, box, "Illidan Stormrage(Guest) x"))
        cell = run.find_entry_cell(self.page, "Illidan Stormrage")
        self.assertIsNotNone(cell)
        self.assertIn("Illidan Stormrage(Guest)", cell.inner_text())

    def test_the_account_token_resolves_to_the_signed_in_guest_s_row_in_the_members_pane(self) -> None:
        # 4.4.7 'Click your account': a guest row reads 'Name(Guest)' and the address; made-up name.
        name = "Zara Testname"
        self.show(self.MEMBERS.replace("Illidan Stormrage", name).replace("illidan", "zara") + self.MEMBERS.replace(
            "Illidan Stormrage", "Other Person").replace('id=q', 'id=q2').replace('id=members', 'id=members2')
            .replace('aria-controls=members', 'aria-controls=members2'))
        runner = SimpleNamespace(page=self.page, redactor=run.Redactor("x.onmicrosoft.com", "t", None, "", "", name),
                                 field_frame=None)
        cell = run.in_time(self.page, run.Runner.looking_for(runner, "[youraccount]", "action"))
        self.assertIsNotNone(cell)
        self.assertIn(f"{name}(Guest)", cell.inner_text())

    def test_a_container_of_the_containers_list_is_listed_by_its_name_button(self) -> None:
        # 4.4.3: the name is a button in the row header; the account's page has no other 'dev-assets'.
        self.show('<div role=grid><div role=row><div role=rowheader><button>$logs</button></div>'
                  '<div role=gridcell>3 days ago</div></div><div role=row><div role=rowheader>'
                  '<button>dev-assets-2</button></div></div></div>')
        self.assertTrue(run.resource_listed(self.page, "$logs"))
        self.assertFalse(run.resource_listed(self.page, "dev-assets"))
        self.show(self.page.content().replace("dev-assets-2", "dev-assets"))
        self.assertTrue(run.resource_listed(self.page, "dev-assets"))

    def test_a_row_s_context_menu_is_found_by_the_row_the_guide_names(self) -> None:
        # The containers list of 4.4.3: one 'Context menu' button per row (the guide's '...').
        self.show('<div role=grid>' + "".join(
            f'<div role=row><span role=gridcell><input type=checkbox aria-label="Select row {name}"></span>'
            f'<span role=rowheader>{name}</span><span role=gridcell><button aria-label="Context menu" id="m-{i}">'
            f'...</button></span></div>' for i, name in enumerate(("$logs", "dev-assets")))
            + '</div>')
        self.assertEqual(self.id_of(run.find_exact(self.page, "...", row="dev-assets")), "m-1")
        self.assertEqual(self.id_of(run.find_exact(self.page, "More", row="$logs")), "m-0")
        self.assertIsNone(run.find_exact(self.page, "...", row="dev-assets-2"))

    def test_a_section_named_by_aria_label_is_a_blade_and_an_unnamed_one_is_none(self) -> None:
        self.show('<section aria-label="Menu" style="margin-left: 50px"><a href="#" id=named>Tags</a></section>'
                  '<section><a href="#" id=unnamed>Tags</a></section>')
        self.assertEqual(self.page.locator("#named").evaluate(run.BLADE_OF_JS), ["Menu", 58])
        self.assertIsNone(self.page.locator("#unnamed").evaluate(run.BLADE_OF_JS))

class TextLabelTests(BrowserTestCase):
    """NEXT_CONTROL_JS through find_by_text_label: the Advisor alert's unnamed combo boxes under the
    texts 'Category', 'Sub-category' and 'Impact level' (1.3.7)."""

    ADVISOR = ('<div>Category</div><div role=combobox tabindex=0 id=category></div>'
               '<div>Sub-category</div><div role=combobox tabindex=0 id=sub-category></div>'
               '<div>Impact level</div><div role=combobox tabindex=0 id=impact></div>')

    def test_each_text_gives_the_unnamed_combo_box_after_it(self) -> None:
        self.show(self.ADVISOR)
        for label, control in (("Category", "category"), ("Sub-category", "sub-category"),
                               ("Impact level", "impact")):
            with self.subTest(label=label):
                self.assertEqual(self.id_of(run.find_by_text_label(self.page, label)), control)
                self.assertEqual(self.id_of(run.find_by_text_label(self.page, label, opens_list=True)), control)

    def test_text_with_other_text_before_the_control_is_no_label(self) -> None:
        self.show("<div>Category</div><div>Pick one of these</div><input id=category>")
        self.assertIsNone(run.find_by_text_label(self.page, "Category"))

    def test_a_hidden_control_is_passed_over(self) -> None:
        self.show('<div>Name</div><input type=hidden><input id=gone style="display: none"><input id=name>')
        self.assertEqual(self.id_of(run.find_by_text_label(self.page, "Name")), "name")

    def test_an_interactive_text_is_no_label(self) -> None:
        self.show('<a href="#">Category</a><input id=category>')
        self.assertIsNone(run.find_by_text_label(self.page, "Category"))

    def test_a_css_only_required_marker_leaves_the_text_whole(self) -> None:
        self.show('<style>.required::after { content: " *"; }</style>'
                  '<div class=required>Impact level</div><div role=combobox tabindex=0 id=impact></div>')
        self.assertEqual(self.id_of(run.find_by_text_label(self.page, "Impact level")), "impact")

    def test_a_label_wrapping_its_control_is_found_as_a_field_by_its_name(self) -> None:
        self.show("<label>Name <input id=name></label>")
        self.assertEqual(self.id_of(run.find_exact(self.page, "Name", field=True)), "name")

    def test_a_bare_label_named_by_aria_label_gives_the_unnamed_text_box_beside_it(self) -> None:
        # The Bastion create form (2.2.10, #692): <label aria-label="Name"> with no 'for', and an unnamed input.
        self.show('<div><label aria-label="Name" class=required>Name</label></div><div><input id=name></div>'
                  '<style>.required::after { content: " *"; }</style>')
        self.assertIsNone(run.find_field(self.page, "Name"))
        self.assertEqual(self.id_of(run.find_exact(self.page, "Name", field=True)), "name")

    def test_an_info_icon_glyph_between_label_and_control_is_no_text(self) -> None:
        # The Bastion form's 'SKU' (#692): an <i> of an icon font, U+E946, sits between the label and the radio group.
        self.show('<label aria-label="SKU">SKU</label><div><i></i></div>'
                  '<div role=radiogroup id=sku><input type=radio aria-label="Basic"></div>')
        self.assertEqual(self.id_of(run.find_exact(self.page, "SKU", field=True)), "sku")

    def test_a_label_that_holds_its_control_is_still_the_field(self) -> None:
        self.show('<label aria-label="Domain">Domain <span role=combobox tabindex=0 id=domain></span></label>')
        self.assertIsNotNone(run.find_field(self.page, "Domain"))

    def test_the_same_text_in_two_blades_gives_the_newest_blade_s_control(self) -> None:
        self.show('<div role=region class=blade aria-label="Older" style="left: 0">'
                  '<div>Category</div><div role=combobox tabindex=0 id=older></div></div>'
                  '<div role=region class=blade aria-label="Newest" style="left: 700px">'
                  '<div>Category</div><div role=combobox tabindex=0 id=newest></div></div>')
        self.assertEqual(self.id_of(run.find_by_text_label(self.page, "Category")), "newest")


class ListScrollTests(BrowserTestCase):
    """LIST_SCROLL_JS and scroll_list: a Region list that scrolls (1.3.6), sixty options of 20 px
    in a list 100 px high."""

    def region_list(self, overflow: str = "auto") -> None:
        options = "".join(f'<div role=option style="height: 20px">(Europe) Region {n}</div>' for n in range(60))
        self.show('<div role=combobox tabindex=0 aria-controls=regions aria-expanded=true id=region>Region</div>'
                  f'<div role=listbox id=regions style="height: 100px; overflow-y: {overflow}">{options}</div>')

    def scroll_top(self) -> int:
        return self.page.locator("#regions").evaluate("e => e.scrollTop")

    def test_the_list_scrolls_a_page_at_a_time_and_says_when_it_has_ended(self) -> None:
        self.region_list()
        moves = 0
        while self.page.locator("#regions").evaluate(run.LIST_SCROLL_JS):
            moves += 1
            self.assertEqual(self.scroll_top(), min(100 * moves, 60 * 20 - 100))
            self.assertLess(moves, 20)
        self.assertEqual((moves, self.scroll_top()), (11, 60 * 20 - 100))

    def test_from_an_option_its_nearest_scrolling_ancestor_scrolls(self) -> None:
        self.region_list()
        self.assertTrue(self.page.get_by_role("option").first.evaluate(run.LIST_SCROLL_JS))
        self.assertEqual(self.scroll_top(), 100)

    def test_a_list_that_does_not_scroll_answers_false(self) -> None:
        self.region_list(overflow="visible")
        self.assertFalse(self.page.locator("#regions").evaluate(run.LIST_SCROLL_JS))

    def test_scroll_list_scrolls_the_list_the_combo_box_names(self) -> None:
        self.region_list()
        self.assertTrue(run.scroll_list(self.page, self.page.locator("#region")))
        self.assertEqual(self.scroll_top(), 100)


class PickerRowTests(BrowserTestCase):
    """find_row_control on a policy picker's grid (1.3.5, 1.3.9): a header row, then rows of a
    'Select' radio and the policy's name, version, category and type."""

    ROWS = ("Allowed locations", "Azure Cosmos DB allowed locations", "Allowed locations for resource groups")

    def picker(self, rows=ROWS) -> None:
        header = ('<div role=row><div role=columnheader>Select</div><div role=columnheader>Name</div>'
                  '<div role=columnheader>Version</div></div>')
        body = "".join(f'<div role=row id=row-{n}><div role=gridcell><input type=radio name=pick aria-label=Select>'
                       f'</div><div role=gridcell>{name}</div><div role=gridcell>1.1.0</div>'
                       '<div role=gridcell>General</div><div role=gridcell>BuiltIn</div></div>'
                       for n, name in enumerate(rows))
        self.show(f"<div role=grid>{header}{body}</div>")

    def test_the_row_named_exactly_gives_its_select_radio_marked_for_act_on_label(self) -> None:
        self.picker()
        control = run.find_row_control(self.page, "Allowed locations")
        self.assertEqual(control.evaluate("e => e.closest('[role=row]').id"), "row-0")
        self.assertEqual(control.evaluate("e => e.type"), "radio")
        self.assertTrue(getattr(control, run.ROW_CONTROL_MARK, False))

    def test_the_header_row_is_no_row(self) -> None:
        self.picker()
        self.assertIsNone(run.find_row_control(self.page, "Name"))

    def test_two_rows_of_that_exact_name_are_ambiguous(self) -> None:
        self.picker(self.ROWS + ("Allowed locations",))
        with self.assertRaises(run.Ambiguous):
            run.find_row_control(self.page, "Allowed locations")

    def test_a_row_s_gridcell_matches_the_whole_name_only(self) -> None:
        self.picker()
        for n, count in ((0, 1), (1, 0), (2, 0)):
            with self.subTest(row=self.ROWS[n]):
                row = self.page.locator(f"#row-{n}")
                self.assertEqual(row.get_by_role("gridcell", name="Allowed locations", exact=True).count(), count)


class EntryCellTests(BrowserTestCase):
    """find_entry_cell on the Add role assignment blade's role grid and the Select members pane's
    user grid (1.2.4, #745): rows with no control in them, as the Portal draws them."""

    ROLES = ('<div role=grid><div role=row><div role=columnheader>Name</div><div role=columnheader>Type</div></div>'
             '<div role=row id=owner aria-selected=false onclick="this.setAttribute(\'aria-selected\', \'true\')">'
             '<div role=gridcell id=owner-name>Owner</div><div role=gridcell>Grants full access</div>'
             '<div role=gridcell><button>View</button></div></div>'
             '<div role=row><div role=gridcell>Contributor</div><div role=gridcell>Grants</div></div></div>')
    MEMBERS = ('<div role=grid aria-label=members><div role=row><div role=columnheader>Name</div></div>'
               + "".join(f'<div role=row><div role=gridcell>X</div><div role=gridcell id={n}>'
                         f'<div class=title>{title}</div><div class=subtitle>{sub}</div></div></div>'
                         for n, title, sub in (("user", "Malfurion Stormrage", "malfurion@example.test"),
                                               ("group", "SkyCraft-Developers", "Development team"),
                                               ("guest", "Illidan Stormrage(Guest)", "illidan_example.test#EXT#@t.test"),
                                               ("longer", "Malfurion Stormrage the Elder", "elder@example.test")))
               + '</div>')

    def test_the_name_cell_of_a_role_row_is_found_and_its_click_selects_the_row(self) -> None:
        self.show(self.ROLES)
        cell = run.find_entry_cell(self.page, "Owner")
        self.assertEqual(self.id_of(cell), "owner-name")
        self.assertFalse(run.entry_selected(cell))
        cell.click()
        self.assertTrue(run.entry_selected(cell))

    def test_the_whole_find_exact_chain_reaches_it(self) -> None:
        self.show(self.ROLES)
        self.assertEqual(self.id_of(run.find_exact(self.page, "Owner")), "owner-name")

    def test_a_user_group_or_guest_cell_is_found_by_the_name_on_its_first_line(self) -> None:
        self.show(self.MEMBERS)
        for label, found in (("Malfurion Stormrage", "user"), ("SkyCraft-Developers", "group"),
                             ("Illidan Stormrage", "guest")):
            with self.subTest(label=label):
                self.assertEqual(self.id_of(run.find_exact(self.page, label)), found)
        self.assertIsNone(run.find_exact(self.page, "Malfurion"))
        self.assertIsNone(run.find_exact(self.page, "SkyCraft"))

    def test_the_header_row_and_a_second_row_of_the_name_are_no_one_entry(self) -> None:
        self.show(self.ROLES)
        self.assertIsNone(run.find_entry_cell(self.page, "Name"))
        self.show(self.ROLES.replace("Contributor", "Owner"))
        with self.assertRaises(run.Ambiguous):
            run.find_entry_cell(self.page, "Owner")


class PlaywrightBehaviourTests(BrowserTestCase):
    """What the lookups take for granted about Playwright (1.63)."""

    def test_get_by_text_exact_returns_the_innermost_element(self) -> None:
        self.show('<div id=outer><div id=middle><span id=inner>Category</span></div></div>'
                  '<a href="#" id=users>Users<span> (preview)</span></a>')
        found = self.page.get_by_text("Category", exact=True)
        self.assertEqual((found.count(), self.id_of(found)), (1, "inner"))
        # Child elements count: 'Users (preview)' is no 'Users' (interactive_text).
        self.assertEqual(self.page.get_by_text("Users", exact=True).count(), 0)

    def test_an_attribute_set_on_a_locator_stays_on_that_locator(self) -> None:
        self.show("<input type=radio id=select aria-label=Select>")
        control = self.page.get_by_role("radio", name="Select")
        setattr(control, run.ROW_CONTROL_MARK, True)
        self.assertTrue(getattr(control, run.ROW_CONTROL_MARK, False))
        self.assertFalse(getattr(self.page.get_by_role("radio", name="Select"), run.ROW_CONTROL_MARK, False))

    def test_opens_a_list_reads_a_combo_box_and_a_listbox_popup(self) -> None:
        self.show('<div role=combobox tabindex=0 id=combo></div>'
                  '<button aria-haspopup=listbox id=dropdown>Pick</button>'
                  '<button id=plain>Save</button><input id=text>')
        for element, opens in (("combo", True), ("dropdown", True), ("plain", False), ("text", False)):
            with self.subTest(element=element):
                self.assertEqual(run.opens_a_list(self.page.locator(f"#{element}")), opens)

class ZeroSizeComboBoxTests(BrowserTestCase):
    """ZERO_SIZE_COMBOBOX_JS, visible_in and click_target on Cost analysis' VIEW list (1.3.18, run
    20261017-003656): an ng-select whose input, the combo box, has no width inside a visible
    container that opens the list on mousedown."""

    def view_list(self, extra: str = "", container_style: str = "", proxy_style: str = "") -> None:
        self.show(f'<div class="ng-select-container" id=container style="width: 150px; height: 44px; {container_style}" '
                  "onmousedown=\"document.getElementById('view').setAttribute('aria-expanded', 'true')\">"
                  '<div class="ng-value-container"><span>VIEW</span><div>AccumulatedCosts</div></div>'
                  f'<div class="ng-input" id=proxy style="width: 150px; height: 16px; {proxy_style}">'
                  '<input role=combobox aria-label=VIEW aria-expanded=false readonly id=view '
                  f'style="width: 0; height: 16px; padding: 0; border: 0">{extra}</div></div>')

    def test_the_combo_box_counts_as_visible_and_is_clicked_at_its_container(self) -> None:
        self.view_list()
        view = self.page.get_by_role("combobox", name="VIEW", exact=True)
        self.assertFalse(view.is_visible())         # what Playwright says of a zero-width element
        self.assertEqual(len(run.visible_in(view, VIEWPORT)), 1)
        self.assertEqual(self.id_of(run.find_exact(self.page, "VIEW")), "view")
        target = run.click_target(view)
        self.assertEqual(self.id_of(target), "proxy")
        target.click(timeout=2000)
        self.assertEqual(view.get_attribute("aria-expanded"), "true")

    def test_a_transparent_stand_in_counts_as_the_portal_s_does(self) -> None:
        # ng-select's '.ng-input' has opacity 0 in the Portal (run 20261017-095926); a click
        # still reaches it and opens the list.
        self.view_list(proxy_style="opacity: 0")
        view = self.page.get_by_role("combobox", name="VIEW", exact=True)
        self.assertEqual(len(run.visible_in(view, VIEWPORT)), 1)
        run.click_target(view).click(timeout=2000)
        self.assertEqual(view.get_attribute("aria-expanded"), "true")

    def test_an_ancestor_holding_another_control_gives_no_stand_in(self) -> None:
        self.view_list("<button>Clear</button>")
        view = self.page.get_by_role("combobox", name="VIEW", exact=True)
        self.assertEqual(run.visible_in(view, VIEWPORT), [])
        self.assertIsNone(view.evaluate(run.ZERO_SIZE_COMBOBOX_JS, None))

    def test_a_combo_box_with_a_box_of_its_own_is_clicked_itself(self) -> None:
        self.show("<div role=combobox tabindex=0 aria-label=Region id=region>East US</div>")
        region = self.page.get_by_role("combobox", name="Region")
        self.assertIsNone(region.evaluate(run.ZERO_SIZE_COMBOBOX_JS, "1"))
        self.assertEqual(self.id_of(run.click_target(region)), "region")



class ClippedToolbarTests(BrowserTestCase):
    """receives_click and find_exact on a toolbar too narrow for its commands (1.3.6, run
    20261017-123546): the last command is clipped, still visible to Playwright, and the '...'
    holds it."""

    def toolbar(self, menu: bool = False) -> None:
        items = "".join(f'<div role=menuitem tabindex=0 style="display: inline-block; width: 150px" id={i}>{name}</div>'
                        for i, name in (("create", "Create"), ("view", "Manage view"),
                                        ("delete", "Delete resource group")))
        dropdown = ('<div role=menu style="position: absolute; top: 60px; left: 300px">'
                    '<div role=menuitem tabindex=0 id=menu-delete>Delete resource group</div></div>') if menu else ""
        self.show(f'<div role=menubar style="width: 320px; overflow: hidden; white-space: nowrap">{items}</div>'
                  f'<div role=menuitem tabindex=0 id=more style="position: absolute; top: 8px; left: 330px">'
                  f'More commands</div>{dropdown}')

    def test_a_command_the_toolbar_clips_is_visible_but_not_reached(self) -> None:
        self.toolbar()
        clipped = self.page.locator("#delete")
        self.assertTrue(clipped.is_visible())                    # what Playwright says
        self.assertFalse(run.receives_click(clipped))
        self.assertTrue(run.receives_click(self.page.locator("#create")))
        self.assertIsNone(run.find_exact(self.page, "Delete resource group"))

    def test_a_tab_under_the_blades_sticky_title_is_scrolled_to_and_reached(self) -> None:
        # Create budget after Next (1.3.17): the content scrolled, and the sticky title covers the tab row.
        self.show('<div style="height: 300px; overflow-y: auto; position: relative">'
                  '<div style="position: sticky; top: 0; height: 40px; background: white">Create budget</div>'
                  '<div style="height: 400px">form</div>'
                  '<div role=tab id=alerts aria-selected=true style="height: 30px">Set alerts</div>'
                  '<div style="height: 800px">form</div></div>')
        self.page.evaluate("document.querySelector('div').scrollTop = 430")     # the tab at 10 px, under the title
        tab = self.page.locator("#alerts")
        self.assertFalse(self.page.evaluate(run.HIT_TEST_JS, tab.element_handle()))
        self.assertTrue(run.receives_click(tab))
        self.assertEqual(run.find_exact(self.page, "Set alerts").evaluate("e => e.id"), "alerts")

    def test_a_command_scrolled_above_its_pane_is_scrolled_to_and_reached(self) -> None:
        # Create virtual network's Address space tab (2.1.2, #730): '+ Add a subnet' above the scrolled pane.
        self.show('<div style="height: 100px">tabs</div><div id=pane style="height: 300px; overflow-y: auto">'
                  '<button id=add>Add a subnet</button><div style="height: 800px">form</div></div>')
        self.page.evaluate("pane.scrollTop = 60")
        add = self.page.locator("#add")
        self.assertFalse(self.page.evaluate(run.HIT_TEST_JS, add.element_handle()))
        self.assertEqual(self.id_of(run.find_exact(self.page, "+ Add a subnet")), "add")

    def test_a_field_the_portal_draws_as_text_is_read_from_its_row(self) -> None:
        # Add a subnet with purpose Azure Bastion (2.1.2, #730): 'Name' has no control.
        self.show('<div><div><label>Name <span>*</span></label><div><span>AzureBastionSubnet</span></div></div>'
                  '<div><label>Size</label><div><input value=/26><span>/26</span></div></div></div>')
        self.assertTrue(run.shown_as_text(self.page, "Name", "AzureBastionSubnet"))
        self.assertFalse(run.shown_as_text(self.page, "Name", "GatewaySubnet"))
        self.assertFalse(run.shown_as_text(self.page, "Size", "/26"))     # a control takes the value

    def test_a_form_field_wins_over_a_grid_rows_control_of_the_name(self) -> None:
        # The autoscale 'Scale rule' pane (3.2.30, #680): the Dimensions grid has its own 'Operator'.
        self.show('<div role=grid><div role=row><select aria-label=Operator id=row><option>=</option></select></div></div>'
                  '<label for=op>Operator</label><select id=op><option>Greater than</option></select>')
        self.assertEqual(self.id_of(run.find_field(self.page, "Operator")), "op")

    def test_an_alert_condition_goes_in_the_first_empty_row_of_the_grid(self) -> None:
        # Create budget's Set alerts tab (1.3.16): the first row is the headers, filled rows keep their values.
        self.show('<div role=grid aria-label="Alert conditions">'
                  '<div role=row><span role=columnheader>Type</span><span role=columnheader>% of budget</span></div>'
                  '<div role=row><input role=combobox aria-label=Type value="Actual cost" id=t1>'
                  '<input aria-label="Please match the numeric format" value=50 id=p1></div>'
                  '<div role=row><input role=combobox aria-haspopup=listbox aria-label=Type id=t2 readonly '
                  'onclick="lb.hidden = false">'
                  '<div role=listbox id=lb hidden><div role=option onclick="t2.value = this.textContent; lb.hidden = true">'
                  'Actual cost</div><div role=option>Forecasted</div></div>'
                  '<input aria-label="Please match the numeric format" id=p2></div></div>')
        self.assertEqual(run.fill_alert_row(self.page, "Actual cost", "80"), "Actual cost 80")
        self.assertEqual([self.page.locator(i).input_value() for i in ("#t1", "#p1", "#t2", "#p2")],
                         ["Actual cost", "50", "Actual cost", "80"])
        with self.assertRaises(LookupError):
            run.fill_alert_row(self.page, "Actual cost", "100")      # no empty row left
        self.show("<p>no grid</p>")
        with self.assertRaises(LookupError):
            run.fill_alert_row(self.page, "Actual cost", "100")

    def test_a_transparent_check_box_under_its_label_is_reached(self) -> None:
        # Assign policy's Remediation tab (#675): Fluent UI draws the box in the label, over the input.
        self.show('<div style="position: relative"><input type=checkbox id=fix aria-label="Create a remediation task" '
                  'style="position: absolute; opacity: 0; width: 13px; height: 13px; margin: 0">'
                  '<label for=fix style="position: relative; display: inline-block; padding-left: 0">'
                  '<span style="display: inline-block; width: 20px; height: 20px"></span>Create a remediation task'
                  '</label></div>')
        self.assertTrue(run.receives_click(self.page.locator("#fix")))
        self.assertEqual(run.find_exact(self.page, "Create a remediation task").evaluate("e => e.id"), "fix")

    def test_a_row_command_past_a_scrolling_grid_edge_is_found(self) -> None:
        # The Locks list's Delete (1.3.14, #674): the grid scrolls sideways and the command is right of the window.
        def grid(overflow: str) -> None:
            self.show(f'<div style="position: absolute; left: 1000px; width: 400px; overflow-x: {overflow}">'
                      '<div role=row style="width: 1200px; white-space: nowrap">'
                      '<span style="display: inline-block; width: 1100px">lock-a</span>'
                      '<button id=row-delete>Delete</button></div></div>')
        grid("auto")
        self.assertGreater(self.page.locator("#row-delete").bounding_box()["x"], VIEWPORT["width"])
        self.assertEqual(self.id_of(run.find_exact(self.page, "Delete")), "row-delete")
        grid("hidden")                          # no scroll can bring it into the window
        self.assertIsNone(run.find_exact(self.page, "Delete"))

    def test_the_command_in_the_open_overflow_is_found(self) -> None:
        self.toolbar(menu=True)
        self.assertEqual(self.id_of(run.find_exact(self.page, "Delete resource group")), "menu-delete")


class SubmitErrorTests(BrowserTestCase):
    """blade_errors and submit_error (#680): after a click on Create, a validation error the same
    blade shows is found, also one it showed before and still shows; a blade that closed is none."""

    def form(self, on_click: str, hint: str = "") -> None:
        self.show("<div role=region class=blade aria-label=Create style='left:0'>"
                  f"<label>Name <input id=name></label>{hint}"
                  f"<button id=create onclick=\"{on_click}\">Create</button></div>"
                  "<div role=region class=blade aria-label=Other style='left:620px'>"
                  "<div role=alert>Other blade: Subscription is required</div></div>")

    def after_click(self) -> str | None:
        button = self.page.locator("#create")
        blade = run.blade_errors(button)
        self.assertIsNotNone(blade)
        button.click()
        return run.submit_error(self.page, blade)

    def test_an_alert_the_click_adds_is_the_error(self) -> None:
        self.form("const d = document.createElement('div'); d.setAttribute('role', 'alert');"
                  " d.textContent = 'The value must not be empty.'; this.parentElement.append(d)")
        self.assertEqual(self.after_click(), "The value must not be empty.")

    def test_a_line_saying_required_is_the_error(self) -> None:
        self.form("const d = document.createElement('span'); d.textContent = 'Name is required.';"
                  " this.parentElement.append(d)")
        self.assertEqual(self.after_click(), "Name is required.")

    def test_an_error_still_shown_after_the_click_is_the_error(self) -> None:
        # The budget form's Set alerts tab (1.3.16): the error is there once a recipient is typed.
        self.form("void 0", hint="<span>At least one Alert threshold percentage is required.</span>")
        self.assertEqual(self.after_click(), "At least one Alert threshold percentage is required.")

    def test_an_icon_glyph_before_the_alert_text_is_dropped(self) -> None:
        # 1.3.6 (#698): the Portal's alert starts with an icon font glyph on its own line.
        self.form("const d = document.createElement('div'); d.setAttribute('role', 'alert');"
                  " d.innerHTML = '<div>\\uE783</div><div>Failed to create the resource group.</div>';"
                  " this.parentElement.append(d)")
        self.assertEqual(self.after_click(), "Failed to create the resource group.")

    def test_an_alert_that_reports_success_is_no_error(self) -> None:
        # Review + create shows 'Validation passed' in an alert; the Copilot review of #680 asked for this.
        self.form("const d = document.createElement('div'); d.setAttribute('role', 'alert');"
                  " d.textContent = 'Validation passed'; this.parentElement.append(d)")
        self.assertIsNone(self.after_click())

    def test_a_bare_required_mark_is_no_error(self) -> None:
        self.form("void 0", hint="<span>Required</span>")
        self.assertIsNone(self.after_click())

    def test_only_visible_errors_of_the_buttons_own_blade_are_read(self) -> None:
        self.form("void 0", hint="<span>Name is required.</span><span style='display:none'>Name is not valid.</span>"
                                 "<span style='visibility:hidden'>Validation failed</span>")
        self.assertEqual(run.blade_errors(self.page.locator("#create"))[1], ["Name is required."])

    def test_a_blade_that_closed_is_no_error(self) -> None:
        self.form("this.parentElement.remove()")
        self.assertIsNone(self.after_click())

    def test_a_button_in_no_blade_of_the_main_frame_is_not_looked_at(self) -> None:
        self.show("<button id=create>Create</button><div role=alert>Name is required</div>")
        self.assertIsNone(run.blade_errors(self.page.locator("#create")))


class SearchResultTests(BrowserTestCase):
    """search_result on the global search's dropdown (#684): a Services result prints its resource
    type and category after its name, in the shape a probe of the 'Virtual networks' search saw."""

    def dropdown(self, named: bool) -> None:
        cls = ' class="fxs-menu-result-name"' if named else ""
        self.show('<div role=listbox id=drop>'
                  '<h2>Services</h2>'
                  f'<a role=option id=service href="#"><span{cls}>Virtual network</span>'
                  '<span>Resource type: Microsoft.Network/virtualNetworks</span><span>Network foundation</span></a>'
                  f'<a role=option id=tap href="#"><span{cls}><strong>Virtual network</strong> terminal access points</span></a>'
                  '<h2>Documentation</h2>'
                  f'<a role=option id=docs href="#"><span{cls}>Virtual network</span></a></div>')

    def find(self):
        drop = self.page.locator("#drop")
        found = run.find_in_roles(self.page, "Virtual network", run.RESULT_ROLES, root=drop,
                                  choose=run.search_result("Virtual network", drop.element_handle()))
        return found and found.evaluate("e => e.closest('[role=option]').id")   # the text pass gives the name inside it

    def test_a_service_named_with_its_type_and_category_is_found(self) -> None:
        self.dropdown(named=True)
        self.assertEqual(self.find(), "service")

    def test_without_a_result_name_element_the_whole_text_still_counts(self) -> None:
        self.dropdown(named=False)                  # the text 'Virtual networkResource type: ...' is no exact name
        self.assertNotEqual(self.find(), "service")

    def test_a_result_outside_services_counts_only_when_services_are_not_required(self) -> None:
        # #689: a menu label ('Containers') looked up from anywhere never opens a same-named resource.
        self.show('<div role=listbox id=drop><h2>Resources</h2>'
                  '<a role=option id=resource href="#">Containers</a></div>')
        drop = self.page.locator("#drop")
        for services_only, expected in ((False, "resource"), (True, None)):
            with self.subTest(services_only=services_only):
                found = run.find_in_roles(self.page, "Containers", run.RESULT_ROLES, root=drop,
                                          choose=run.search_result("Containers", drop.element_handle(),
                                                                   services_only=services_only))
                self.assertEqual(found and found.get_attribute("id"), expected)


class TagGridTests(BrowserTestCase):
    """fill_tag on the Portal's Tags grid (1.3.1, run 20261017-123546): the tags a group has as rows
    of plain cells, name, ':' and value, then an empty row with combo boxes named 'Name' and
    'Value'; Lab 1.2's Bicep path made the group with Lab 1.3's tags."""

    def grid(self, rows) -> None:
        listed = "".join(f'<div role=row><div role=gridcell>{name}</div><div role=gridcell>:</div>'
                         f'<div role=gridcell>{value}</div><div role=gridcell><button>Delete</button></div></div>'
                         for name, value in rows)
        self.show(f'<div role=grid aria-label="Add or edit tags grid">{listed}'
                  '<div role=row><div role=gridcell><input role=combobox aria-label=Name id=new-name></div>'
                  '<div role=gridcell>:</div>'
                  '<div role=gridcell><input role=combobox aria-label=Value id=new-value></div></div></div>')

    def typed(self) -> tuple:
        return (self.page.locator("#new-name").input_value(), self.page.locator("#new-value").input_value())

    def test_a_listed_tag_with_its_value_is_already_set_and_nothing_is_typed(self) -> None:
        self.grid([("CostCenter", "MSDN"), ("Owner", "SkyCraft-Admins")])
        self.assertEqual(run.fill_tag(self.page, "owner", "SkyCraft-Admins"), run.ALREADY_SET)
        self.assertEqual(self.typed(), ("", ""))

    def test_a_listed_tag_with_another_value_is_reported_not_typed_again(self) -> None:
        self.grid([("Environment", "Production")])
        with self.assertRaisesRegex(LookupError, "listed with the value 'Production', not 'Development'"):
            run.fill_tag(self.page, "Environment", "Development")
        self.assertEqual(self.typed(), ("", ""))

    def test_the_value_goes_into_the_row_of_the_name_when_typing_adds_a_row(self) -> None:
        # Create a resource group's Tags tab adds the next empty row as soon as a name is typed
        # (run 20261017-123546, 1.3.6).
        self.show('<div role=grid id=grid><div role=row><div role=gridcell>'
                  '<input role=combobox aria-label=Name class=name></div><div role=gridcell>:</div>'
                  '<div role=gridcell><input role=combobox aria-label=Value class=value></div></div></div>'
                  "<script>document.getElementById('grid').addEventListener('input', e => {"
                  " if (!e.target.classList.contains('name')) return;"
                  " const row = e.target.closest('[role=row]');"
                  " if (row.nextElementSibling) return;"
                  " row.after(row.cloneNode(true)); row.nextElementSibling.querySelectorAll('input')"
                  ".forEach(i => i.value = ''); });</script>")
        self.assertIsNone(run.fill_tag(self.page, "Environment", "Test"))
        rows = self.page.evaluate("[...document.querySelectorAll('[role=row]')].map(r => "
                                  "[...r.querySelectorAll('input')].map(i => i.value))")
        self.assertEqual(rows, [["Environment", "Test"], ["", ""]])

    def test_each_value_goes_into_its_row_when_typing_turns_the_row_before_into_cells(self) -> None:
        # Create action group's Tags tab keeps a row editable until another row takes the focus,
        # then shows it as plain cells (run 20261208-124832, 1.3.7: Project and Owner lost values).
        empty = ('<div role=row><div role=gridcell><input role=combobox aria-label=Name class=name></div>'
                 '<div role=gridcell>:</div><div role=gridcell><input role=combobox aria-label=Value></div></div>')
        self.show(f'<div role=grid id=grid>{empty}</div>'
                  "<script>const grid = document.getElementById('grid');"
                  "grid.addEventListener('focusin', e => { const mine = e.target.closest('[role=row]');"
                  " grid.querySelectorAll('[role=row]').forEach(r => { const n = r.querySelector('.name');"
                  "  if (r === mine || !n || !n.value) return;"
                  "  r.innerHTML = [n.value, ':', r.querySelectorAll('input')[1].value]"
                  "   .map(t => '<div role=gridcell>' + t + '</div>').join(''); }); });"
                  "grid.addEventListener('input', e => { const row = e.target.closest('[role=row]');"
                  f" if (e.target.classList.contains('name') && !row.nextElementSibling) row.insertAdjacentHTML('afterend', '{empty}'); }});"
                  "</script>")
        for name, value in [("Environment", "Production"), ("Project", "SkyCraft"), ("CostCenter", "MSDN")]:
            self.assertIsNone(run.fill_tag(self.page, name, value))
        rows = self.page.evaluate("[...document.querySelectorAll('[role=row]')].map(r => "
                                  "[...r.querySelectorAll('[role=gridcell]')].map(c => "
                                  "c.querySelector('input') ? c.querySelector('input').value : c.textContent))")
        self.assertEqual(rows, [["Environment", ":", "Production"], ["Project", ":", "SkyCraft"],
                                ["CostCenter", ":", "MSDN"], ["", ":", ""]])

    def test_a_grid_of_unnamed_text_boxes_is_filled_row_by_row(self) -> None:
        # Create a Bastion's Tags tab (2.2.10, #703): 'Name', 'Value' and 'Resource' are plain text
        # over rows of two unnamed text boxes and a combo box; typing a name adds the next row and
        # the rows before stay editable.
        row = '<div class=row><input class=name><input class=value><select><option>4 selected</option></select></div>'
        self.show(f'<div id=grid><span>Name</span><span>Value</span><span>Resource</span>{row}</div>'
                  "<script>(() => { const box = document.getElementById('grid');"
                  "box.addEventListener('input', e => { const last = box.querySelector('.row:last-child');"
                  f" if (e.target.classList.contains('name') && e.target.closest('.row') === last) box.insertAdjacentHTML('beforeend', '{row}'); }}); }})();"
                  "</script>")
        for name, value in [("Project", "SkyCraft"), ("Environment", "Platform"), ("Owner", "Someone")]:
            self.assertIsNone(run.fill_tag(self.page, name, value))
        self.assertEqual(run.fill_tag(self.page, "project", "SkyCraft"), run.ALREADY_SET)
        with self.assertRaisesRegex(LookupError, "listed with the value 'SkyCraft', not 'Other'"):
            run.fill_tag(self.page, "Project", "Other")
        rows = self.page.evaluate("[...document.querySelectorAll('.row')].map(r => "
                                  "[...r.querySelectorAll('input')].map(i => i.value))")
        self.assertEqual(rows, [["Project", "SkyCraft"], ["Environment", "Platform"], ["Owner", "Someone"], ["", ""]])

    def test_a_new_tag_goes_into_the_empty_row(self) -> None:
        self.grid([("Environment", "Development")])
        self.assertIsNone(run.fill_tag(self.page, "Project", "SkyCraft"))
        self.assertEqual(self.typed(), ("Project", "SkyCraft"))


if __name__ == "__main__":
    unittest.main()
