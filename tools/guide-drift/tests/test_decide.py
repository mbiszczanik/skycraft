"""Unit tests for decide.py, the decision boundary of the guide drift tool (issue #189).

Standard library unittest only; tests/Guide-Drift-Python.Tests.ps1 runs this suite in CI.
Run by hand from the repository root:

    python -B -m unittest discover -s tools/guide-drift/tests -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from decide import (DECORATIONS, READ_ONLY_THRESHOLD, Candidate, ConfidenceGate, Decision,  # noqa: E402
                    HumanDecider, ReplayDecider, decide, decoration_of, label_key)

STEP = {"id": "1.1.6", "title": "Create First Group"}
ITEM = {"kind": "action", "line": 155, "labels": ["+ New group"]}
FIELD = {"kind": "field", "label": "Group name", "value": "SkyCraft-Admins", "line": 161}
AT = "2026-10-07T10:00:00Z"
LABEL = "+ New group"
CANDIDATES = [
    Candidate("link", "Groups"),
    Candidate("button", "New group"),
    Candidate("button", LABEL),
]


def human(*answers, say=None):
    """A HumanDecider fed from a fixed list of answers; prompts and output are collected."""
    remaining = iter(answers)
    prompts: list[str] = []
    said: list[str] = [] if say is None else say

    def ask(prompt):
        prompts.append(prompt)
        try:
            return next(remaining)
        except StopIteration:
            raise EOFError from None

    decider = HumanDecider(ask=ask, say=said.append)
    decider.prompts, decider.said = prompts, said
    return decider


def recording_for(decision, label=LABEL):
    entry = decision.to_recording([], AT)
    return {"steps": {STEP["id"]: {"labels": {label: entry}}}}


class RoundTrip(unittest.TestCase):
    """An answer, recorded and replayed on the same screen, decides the same thing."""

    def roundtrip(self, answer, label=LABEL, candidates=CANDIDATES):
        given = human(answer)(STEP, ITEM, label, candidates)
        replayed = ReplayDecider(recording_for(given, label))(STEP, ITEM, label, candidates)
        return given, replayed

    def assertSame(self, given, replayed):
        self.assertIsNotNone(replayed)
        self.assertEqual((given.kind, given.severity, given.role, given.name),
                         (replayed.kind, replayed.severity, replayed.role, replayed.name))
        self.assertEqual(replayed.decided_by, "replay")

    def test_number_renamed_is_misleading_drift(self):
        given, replayed = self.roundtrip("2")
        self.assertEqual((given.kind, given.severity, given.name), ("drift", "misleading", "New group"))
        self.assertSame(given, replayed)

    def test_number_same_name_is_use(self):
        given, replayed = self.roundtrip("3")
        self.assertEqual((given.kind, given.severity, given.name), ("use", None, LABEL))
        self.assertSame(given, replayed)

    def test_c_number_renamed_is_cosmetic_drift(self):
        given, replayed = self.roundtrip("c 2")
        self.assertEqual((given.kind, given.severity), ("drift", "cosmetic"))
        self.assertSame(given, replayed)

    def test_c_number_same_name_is_plain_use(self):
        given, replayed = self.roundtrip("c 3")
        self.assertEqual((given.kind, given.severity), ("use", None))
        self.assertSame(given, replayed)

    def test_w_number_is_misleading_drift_used_as_a_workaround_and_never_recorded(self):
        # Recorded, it would replay as the guide's element renamed (#211): the person is asked again.
        given = human("w 2")(STEP, ITEM, LABEL, CANDIDATES)
        self.assertEqual((given.kind, given.severity, given.role, given.name, given.workaround),
                         ("drift", "misleading", "button", "New group", True))
        self.assertIsNone(given.to_recording([], AT))
        self.assertFalse(human("2")(STEP, ITEM, LABEL, CANDIDATES).workaround)

    def test_a_pick_made_a_workaround_keeps_its_element_and_its_severity_and_is_never_recorded(self):
        # run.py makes a pick one when the recording cannot keep its name (#315): asked again next run.
        for answer, kind, severity in (("2", "drift", "misleading"), ("c 2", "drift", "cosmetic"),
                                       ("3", "use", "misleading")):
            with self.subTest(answer=answer):
                picked = human(answer)(STEP, ITEM, LABEL, CANDIDATES)
                self.assertEqual(picked.kind, kind)
                given = picked.as_workaround()
                self.assertEqual((given.kind, given.severity, given.role, given.name, given.workaround),
                                 ("drift", severity, picked.role, picked.name, True))
                self.assertIsNone(given.to_recording([], AT))
                self.assertFalse(picked.workaround)            # a copy: the pick itself is unchanged

    def test_w_number_same_name_is_plain_use(self):
        given, replayed = self.roundtrip("w 3")
        self.assertEqual((given.kind, given.severity, given.workaround), ("use", None, False))
        self.assertSame(given, replayed)

    def test_the_prompt_names_every_answer(self):
        for answer in ("[number]", "c [number]", "w [number]", "g ", "i ", "u <why>"):
            with self.subTest(answer=answer):
                self.assertIn(f"  {answer}", HumanDecider.PROMPT)

    def test_gone_is_blocking_and_replays_without_candidates(self):
        given, replayed = self.roundtrip("g")
        self.assertEqual((given.kind, given.severity), ("drift", "blocking"))
        self.assertSame(given, replayed)
        self.assertEqual(recording_for(given)["steps"][STEP["id"]]["labels"][LABEL]["decision"], "gone")
        self.assertIsNotNone(ReplayDecider(recording_for(given))(STEP, ITEM, LABEL, []))

    def test_ignore_replays(self):
        given, replayed = self.roundtrip("i")
        self.assertEqual(given.kind, "ignore")
        self.assertSame(given, replayed)

    def test_unknown_is_never_recorded(self):
        given = human("u not sure")(STEP, ITEM, LABEL, CANDIDATES)
        self.assertEqual((given.kind, given.reason), ("unknown", "not sure"))
        self.assertIsNone(given.to_recording([], AT))
        self.assertIsNone(ReplayDecider({"steps": {}})(STEP, ITEM, LABEL, CANDIDATES))

    def test_recording_carries_rejected_decider_and_time(self):
        entry = Decision("use", name="Groups", role="link").to_recording(["Groups (preview)"], AT)
        self.assertEqual(entry, {"decision": "use", "role": "link", "name": "Groups", "severity": None,
                                 "rejected": ["Groups (preview)"], "decidedBy": "human", "at": AT})


class Replay(unittest.TestCase):
    def replay(self, entry, candidates=CANDIDATES, step=STEP, label=LABEL):
        recording = {"steps": {"1.1.6": {"labels": {LABEL: entry}}}}
        return ReplayDecider(recording)(step, ITEM, label, candidates)

    USE = {"decision": "use", "role": "button", "name": "New group", "severity": "misleading"}

    def test_recorded_element_absent_asks(self):
        self.assertIsNone(self.replay(self.USE, [Candidate("link", "Groups")]))

    def test_role_differs_asks(self):
        self.assertIsNone(self.replay(self.USE, [Candidate("link", "New group")]))

    def test_step_missing_asks(self):
        self.assertIsNone(self.replay(self.USE, step={"id": "9.9.9", "title": "x"}))

    def test_label_missing_asks(self):
        self.assertIsNone(self.replay(self.USE, label="Something else"))

    def test_a_candidate_shown_more_than_once_is_left_to_the_runner(self):
        # #637: the runner picks the instance in the row the guide names, or refuses the click.
        replayed = self.replay(self.USE, [Candidate("button", "New group", count=2)])
        self.assertEqual((replayed.kind, replayed.role, replayed.name), ("drift", "button", "New group"))

    def test_same_name_twice_in_the_list_asks(self):
        twice = [Candidate("button", "New group"), Candidate("button", "New group")]
        self.assertIsNone(self.replay(self.USE, twice))

    def test_recorded_severity_is_kept_and_defaults_to_misleading(self):
        cosmetic = dict(self.USE, severity="cosmetic")
        self.assertEqual(self.replay(cosmetic).severity, "cosmetic")
        self.assertEqual(self.replay(dict(self.USE, severity=None)).severity, "misleading")

    def test_empty_recording_asks(self):
        self.assertIsNone(ReplayDecider({})(STEP, ITEM, LABEL, CANDIDATES))


class RepeatedLabel(unittest.TestCase):
    """A label a step names in two items keeps one decision per occurrence (#634)."""
    ROW = {"kind": "action", "line": 489, "labels": ["Allowed locations", "Select"]}
    LIST = {"kind": "action", "line": 497, "labels": ["Allowed locations"]}
    STEP = {"id": "1.3.9", "items": [ROW, {"kind": "check", "text": "x"}, LIST]}
    RADIO = {"decision": "use", "role": "radio", "name": "Select", "severity": "misleading"}
    COMBO = {"decision": "use", "role": "combobox", "name": "Location", "severity": "misleading"}
    SCREEN = [Candidate("radio", "Select"), Candidate("combobox", "Location")]

    def test_keys_count_earlier_items(self):
        self.assertEqual(label_key(self.STEP, self.ROW, "Allowed locations"), "Allowed locations")
        self.assertEqual(label_key(self.STEP, self.LIST, "Allowed locations"), "Allowed locations #2")
        self.assertEqual(label_key(self.STEP, self.LIST, "Other"), "Other")
        self.assertEqual(label_key({"id": "x"}, self.LIST, "Allowed locations"), "Allowed locations")

    def test_resource_names_and_fields_count_as_run_py_asks(self):
        chain = {"kind": "navigation", "field": "Scope", "labels": ["Scope", "rg-x"], "resources": [1]}
        field = {"kind": "field", "label": "rg-x"}
        step = {"id": "x", "items": [chain, field]}
        self.assertEqual(label_key(step, field, "rg-x"), "rg-x")

    def test_an_item_naming_the_label_twice_counts_once(self):
        picker = {"kind": "navigation", "field": "Region", "labels": ["Region", "x"]}
        twice = {"kind": "action", "labels": ["Save", "Save"]}
        later = {"kind": "action", "labels": ["Region", "Save"]}
        step = {"id": "x", "items": [picker, twice, later]}
        self.assertEqual(label_key(step, later, "Region"), "Region #2")
        self.assertEqual(label_key(step, later, "Save"), "Save #2")

    def test_each_occurrence_replays_its_own_decision(self):
        recording = {"steps": {"1.3.9": {"labels": {"Allowed locations": self.RADIO,
                                                    "Allowed locations #2": self.COMBO}}}}
        replay = ReplayDecider(recording)
        self.assertEqual(replay(self.STEP, self.ROW, "Allowed locations", self.SCREEN).role, "radio")
        self.assertEqual(replay(self.STEP, self.LIST, "Allowed locations", self.SCREEN).role, "combobox")

    def test_second_occurrence_never_replays_the_first(self):
        recording = {"steps": {"1.3.9": {"labels": {"Allowed locations": self.RADIO}}}}
        self.assertIsNone(ReplayDecider(recording)(self.STEP, self.LIST, "Allowed locations", self.SCREEN))


class Asking(unittest.TestCase):
    def test_invalid_answers_reprompt_then_accept_a_valid_one(self):
        for bad in ("0", "999", "c", "c 0", "x", "use 3", "²", "c 999", "cc 1", "ignore", "go", "",
                    "w", "w 0", "w 999", "ww 1", "w x"):
            with self.subTest(bad=bad):
                decider = human(bad, "2")
                decision = decider(STEP, ITEM, LABEL, CANDIDATES)
                self.assertEqual(decision.name, "New group")
                self.assertEqual(len(decider.prompts), 2)
                self.assertTrue(any(line.startswith("Answer with") for line in decider.said))

    def test_unknown_without_a_reason_gets_a_default(self):
        self.assertEqual(human("u")(STEP, ITEM, LABEL, CANDIDATES).reason, "operator could not tell")

    def test_answers_are_trimmed(self):
        self.assertEqual(human("  g  ")(STEP, ITEM, LABEL, CANDIDATES).severity, "blocking")

    def test_no_candidates_rejects_numbers_and_accepts_gone(self):
        decider = human("1", "c 1", "g")
        decision = decider(STEP, ITEM, LABEL, [])
        self.assertEqual((decision.kind, decision.severity), ("drift", "blocking"))
        self.assertEqual(len(decider.prompts), 3)
        self.assertIn("  (none)", decider.said)

    def test_end_of_input_is_unknown(self):
        decision = human()(STEP, ITEM, LABEL, CANDIDATES)
        self.assertEqual(decision.kind, "unknown")
        self.assertEqual(decision.reason, "no answer (input closed)")

    def test_end_of_input_after_a_bad_answer_is_unknown(self):
        self.assertEqual(human("x")(STEP, ITEM, LABEL, CANDIDATES).kind, "unknown")

    def test_keyboard_interrupt_is_not_swallowed(self):
        def ask(_):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            HumanDecider(ask=ask, say=lambda _: None)(STEP, ITEM, LABEL, CANDIDATES)


class Listing(unittest.TestCase):
    def test_prompt_names_step_line_kind_label_and_field_value(self):
        decider = human("g")
        decider(STEP, FIELD, "Group name", CANDIDATES)
        text = "\n".join(decider.said)
        self.assertIn("Step 1.1.6: Create First Group", text)
        self.assertIn("Guide line 161 (field): **Group name**", text)
        self.assertIn("SkyCraft-Admins", text)

    def test_value_is_not_shown_for_an_action(self):
        decider = human("g")
        decider(STEP, ITEM, LABEL, CANDIDATES)
        self.assertNotIn("value to type", "\n".join(decider.said))

    def test_a_field_shows_the_value_to_type_it_is_given_not_the_guides(self):
        # #210: run.py gives the value the runner types (recording.prompt_value).
        asked, said = [], []
        decider = HumanDecider(ask=lambda _: "g", say=said.append,
                               value_to_type=lambda step, item: asked.append((step, item)) or "Contoso-Admins (x)")
        decider(STEP, FIELD, "Group name", CANDIDATES)
        self.assertIn("  value to type: Contoso-Admins (x)", said)
        self.assertNotIn("SkyCraft-Admins", "\n".join(said))
        self.assertEqual(asked, [(STEP, FIELD)])

    def test_value_to_type_is_not_asked_for_an_action(self):
        said = []
        decider = HumanDecider(ask=lambda _: "g", say=said.append,
                               value_to_type=lambda step, item: self.fail("asked for an action"))
        decider(STEP, ITEM, LABEL, CANDIDATES)
        self.assertNotIn("value to type", "\n".join(said))

    def test_ambiguous_candidate_shows_its_count(self):
        self.assertEqual(str(Candidate("button", "New group", count=2)), 'button "New group" (x2)')
        self.assertEqual(str(Candidate("button", "New group")), 'button "New group"')

    def test_nearest_ten_come_first_and_numbers_stay_global(self):
        # 25 elements; the one that matches the label is last in screen order.
        names = [f"Zzz{i:02d}" for i in range(24)] + ["new group"]
        candidates = [Candidate("button", n) for n in names]
        decider = human("25")
        decision = decider(STEP, ITEM, "New group", candidates)
        listed = [line for line in decider.said if line.startswith("  ") and ". " in line]
        self.assertEqual(len(listed), 25)
        self.assertTrue(listed[0].strip().startswith("25. "), listed[0])   # nearest first, still number 25
        self.assertEqual(decision.name, "new group")                  # 25 means that element
        numbers = [int(line.split(".")[0]) for line in listed]
        self.assertEqual(sorted(numbers), list(range(1, 26)))
        self.assertEqual(numbers[10:], sorted(numbers[10:]))          # the rest in screen order
        for line in listed:
            number = int(line.split(".")[0])
            self.assertIn(f'"{names[number - 1]}"', line)             # number matches the element

    def test_nearest_is_case_insensitive(self):
        candidates = [Candidate("link", "Other"), Candidate("button", "NEW GROUP")]
        decider = human("2")
        decider(STEP, ITEM, "new group", candidates)
        listed = [line for line in decider.said if line.startswith("  ") and ". " in line]
        self.assertTrue(listed[0].strip().startswith("2. "), listed[0])


class Chain(unittest.TestCase):
    def test_returns_first_answer_and_does_not_call_later_deciders(self):
        calls = []

        def make(name, result):
            def decider(step, item, label, candidates):
                calls.append(name)
                return result
            return decider

        answer = Decision("ignore", decided_by="replay")
        got = decide(STEP, ITEM, LABEL, CANDIDATES,
                     [make("a", None), make("b", answer), make("c", Decision("use"))])
        self.assertIs(got, answer)
        self.assertEqual(calls, ["a", "b"])

    def test_replay_miss_falls_through_to_the_person(self):
        got = decide(STEP, ITEM, LABEL, CANDIDATES, [ReplayDecider({}), human("i")])
        self.assertEqual((got.kind, got.decided_by), ("ignore", "human"))

    def test_nobody_answering_is_unknown_decided_by_none(self):
        got = decide(STEP, ITEM, LABEL, CANDIDATES, [])
        self.assertEqual((got.kind, got.decided_by), ("unknown", "none"))


class Decorations(unittest.TestCase):
    """An accessible name that is the guide's label plus words the Portal adds to it, and that
    the screen does not show beside the label, is the guide's element: no drift (#244)."""

    MEMBER = "Khadgar Archmage"
    PICKER = [Candidate("checkbox", "Select row Chromie Timewalker"),
              Candidate("checkbox", "Select row Khadgar Archmage"),
              Candidate("button", "Group name information")]

    def test_the_list_holds_each_decoration_once(self):
        # Only decorations a run has seen: the info icon's suffix alone, 'Email information', is not one.
        self.assertEqual([(d.prefix, d.suffix, d.fields) for d in DECORATIONS],
                         [("Select row ", "", False), ("", " *", True), ("", " information *", True),
                          ("", " Resource Manager", False), ("", " Network foundation", False), ("", " (€)", True)])

    def test_each_decoration_of_the_label_is_recognised_on_its_roles_only(self):
        cases = {"Select row ": ("Select row Khadgar Archmage", ("checkbox",)),    # a list row's check box
                 " *": ("Email *", ("textbox", "combobox", "checkbox", "radio")),   # a required field's marker
                 " information *": ("Email information *",                          # lab 1.1's Email field
                                    ("textbox", "combobox", "checkbox", "radio")),
                 " Resource Manager": ("Resource groups Resource Manager", ("option",)),   # a search result's group
                 " Network foundation": ("Network security group Network foundation", ("option",)),
                 " (€)": ("Email (€)", ("textbox", "combobox", "checkbox", "radio"))}  # Create budget's 'Amount (€)'
        for decoration in DECORATIONS:
            with self.subTest(decoration=decoration.what):
                label = (self.MEMBER if decoration.prefix
                         else {" Resource Manager": "Resource groups",
                                                       " Network foundation": "Network security group"}[decoration.suffix]
                         if decoration.search else "Email")
                name, roles = cases[decoration.prefix or decoration.suffix]
                self.assertEqual((decoration.of(label), decoration.roles), (name, roles))
                self.assertIs(decoration_of(name, label), decoration)                 # no role: the text alone
                for role in roles:
                    self.assertIs(decoration_of(name, label, role), decoration)
                for role in ("button", "link", "menuitem", "heading", "cell"):
                    self.assertIsNone(decoration_of(name, label, role))

    def test_anything_else_is_no_decoration(self):
        for name, label in (("Khadgar Archmage", "Khadgar Archmage"),          # the label itself
                            ("select row Khadgar Archmage", "Khadgar Archmage"),  # another case
                            ("Select rowKhadgar Archmage", "Khadgar Archmage"),
                            ("Select row Khadgar Archmage *", "Khadgar Archmage"),  # two at once
                            ("Select row Chromie Timewalker", "Khadgar Archmage"),  # another row
                            ("Email *information", "Email"),
                            ("Email  *", "Email"),
                            ("Emails *", "Email"),
                            ("Email address information", "Email"),
                            ("Email information", "Email"),                   # the info icon alone: not seen
                            ("Email * information", "Email"),
                            ("Select row ", ""),                              # no label left
                            (" *", "")):
            with self.subTest(name=name, label=label):
                self.assertIsNone(decoration_of(name, label))

    def test_a_decorated_name_picked_by_number_or_as_cosmetic_is_plain_use(self):
        for answer in ("2", "c 2"):
            with self.subTest(answer=answer):
                given = human(answer)(STEP, ITEM, self.MEMBER, self.PICKER)
                self.assertEqual((given.kind, given.severity, given.role, given.name),
                                 ("use", None, "checkbox", "Select row Khadgar Archmage"))
                replayed = ReplayDecider(recording_for(given, self.MEMBER))(STEP, ITEM, self.MEMBER, self.PICKER)
                self.assertEqual((replayed.kind, replayed.severity, replayed.name, replayed.decided_by),
                                 ("use", None, "Select row Khadgar Archmage", "replay"))

    def test_a_decorated_name_used_as_a_workaround_stays_a_workaround(self):
        given = human("w 2")(STEP, ITEM, self.MEMBER, self.PICKER)
        self.assertEqual((given.kind, given.severity, given.workaround), ("drift", "misleading", True))

    def test_a_cosmetic_entry_recorded_before_244_replays_as_plain_use(self):
        # Lab 1.1's recording held four of these: every replay reported them as cosmetic drift.
        entry = {"decision": "use", "role": "checkbox", "name": "Select row Khadgar Archmage",
                 "severity": "cosmetic", "rejected": [], "decidedBy": "human", "at": AT}
        recording = {"steps": {STEP["id"]: {"labels": {self.MEMBER: entry}}}}
        replayed = ReplayDecider(recording)(STEP, ITEM, self.MEMBER, self.PICKER)
        self.assertEqual((replayed.kind, replayed.severity, replayed.name), ("use", None, "Select row Khadgar Archmage"))

    CATEGORY = [Candidate("option", "Resource groups Resource Manager"),
                Candidate("option", "Subscriptions Keywords: resource groups")]

    def test_replay_of_a_recorded_category_result_is_use(self):
        entry = {"decision": "use", "role": "option", "name": "Resource groups Resource Manager",
                 "severity": "misleading", "rejected": [], "decidedBy": "human", "at": AT}
        recording = {"steps": {STEP["id"]: {"labels": {"Resource groups": entry}}}}
        replayed = ReplayDecider(recording)(STEP, ITEM, "Resource groups", self.CATEGORY)
        self.assertEqual((replayed.kind, replayed.severity, replayed.name, replayed.decided_by),
                         ("use", None, "Resource groups Resource Manager", "replay"))

    def test_a_human_pick_of_it_is_use(self):
        for answer in ("1", "c 1"):
            with self.subTest(answer=answer):
                given = human(answer)(STEP, ITEM, "Resource groups", self.CATEGORY)
                self.assertEqual((given.kind, given.severity, given.role, given.name),
                                 ("use", None, "option", "Resource groups Resource Manager"))
        other = human("2")(STEP, ITEM, "Resource groups", self.CATEGORY)       # another result: drift
        self.assertEqual((other.kind, other.severity), ("drift", "misleading"))

    def test_another_row_is_still_drift(self):
        given = human("c 1")(STEP, ITEM, self.MEMBER, self.PICKER)
        self.assertEqual((given.kind, given.severity), ("drift", "cosmetic"))

    def test_the_same_words_on_a_role_they_do_not_decorate_stay_drift(self):
        candidates = [Candidate("button", "Group name information"), Candidate("button", "Group name information *"),
                      Candidate("link", "Select row Group name"), Candidate("textbox", "Group name *")]
        for number, name in ((1, "Group name information"),       # the info icon's button
                             (2, "Group name information *"),     # decorated words, but a button
                             (3, "Select row Group name")):       # a link, not a row's check box
            with self.subTest(name=name):
                given = human(str(number))(STEP, FIELD, "Group name", candidates)
                self.assertEqual((given.kind, given.severity, given.name), ("drift", "misleading", name))
        self.assertEqual(human("4")(STEP, FIELD, "Group name", candidates).kind, "use")   # the field itself

    def test_a_recorded_drift_to_a_button_of_decorated_words_replays_as_drift(self):
        entry = {"decision": "use", "role": "button", "name": "Group name information *",
                 "severity": "misleading", "rejected": [], "decidedBy": "human", "at": AT}
        recording = {"steps": {STEP["id"]: {"labels": {"Group name": entry}}}}
        candidates = [Candidate("button", "Group name information *")]
        replayed = ReplayDecider(recording)(STEP, FIELD, "Group name", candidates)
        self.assertEqual((replayed.kind, replayed.severity, replayed.name),
                         ("drift", "misleading", "Group name information *"))


class ConfidenceGateTests(unittest.TestCase):
    """ConfidenceGate (issue #190) with stub models: no model library, no network."""

    CANDS = [Candidate("link", "Groups"), Candidate("link", "Users")]
    READ = {"id": "1.1.5", "title": "Open Groups"}

    @staticmethod
    def model(confidence, name="Groups", calls=None):
        def stub(step, item, label, candidates):
            if calls is not None:
                calls.append(step["id"])
            return Candidate("link", name), confidence
        return stub

    def run_gate(self, step, model, label="Groups"):
        return ConfidenceGate(model)(step, {"kind": "action", "line": 1}, label, self.CANDS)

    def test_is_in_no_default_decider_list(self):
        import run
        self.assertNotIn("ConfidenceGate", Path(run.__file__).read_text(encoding="utf-8"))

    def test_below_the_read_only_threshold_asks_the_next_decider(self):
        self.assertIsNone(self.run_gate(self.READ, self.model(READ_ONLY_THRESHOLD - 0.01)))
        person = Decision(kind="use", name="Groups", decided_by="human")
        decision = decide(self.READ, {}, "Groups", self.CANDS,
                          [ConfidenceGate(self.model(0.5)), lambda *args: person])
        self.assertEqual("human", decision.decided_by)

    def test_at_the_read_only_threshold_it_decides_as_model_with_confidence(self):
        decision = self.run_gate(self.READ, self.model(READ_ONLY_THRESHOLD))
        self.assertEqual(("use", "Groups", "model", READ_ONLY_THRESHOLD),
                         (decision.kind, decision.name, decision.decided_by, decision.confidence))

    def test_a_step_that_changes_something_needs_the_higher_threshold(self):
        for title in ("Create First Group", "Add a member", "Save the form", "Assign the role",
                      "Invite the user", "Update the tag", "Apply the policy", "Register the app"):
            step = {"id": "1", "title": title}
            self.assertIsNone(self.run_gate(step, self.model(0.95)), title)
            self.assertEqual(0.97, self.run_gate(step, self.model(0.97)).confidence, title)

    def test_a_step_that_deletes_is_never_decided_whatever_the_confidence(self):
        for title in ("Delete the test group", "Remove the lock", "Detach the disk"):
            calls = []
            step = {"id": "1", "title": title}
            self.assertIsNone(self.run_gate(step, self.model(1.0, calls=calls)), title)
            self.assertEqual([], calls, "the model is not even asked")

    def test_a_delete_in_the_item_text_counts_too(self):
        calls = []
        gate = ConfidenceGate(self.model(1.0, calls=calls))
        self.assertIsNone(gate(self.READ, {"kind": "action", "text": "Remove the lock"}, "Groups", self.CANDS))
        self.assertEqual([], calls)

    def test_a_failing_or_unavailable_model_asks_and_does_not_raise(self):
        def boom(*args):
            raise ConnectionError("unavailable")
        self.assertIsNone(self.run_gate(self.READ, boom))
        self.assertIsNone(self.run_gate(self.READ, lambda *args: None))

    def test_a_bad_answer_asks(self):
        for answer in ((Candidate("link", "Nowhere"), 1.0), (Candidate("link", "Groups"), "high"),
                       (Candidate("link", "Groups"), 1.5), (Candidate("link", "Groups"), float("nan")),
                       "not a pair", (None, 1.0)):
            self.assertIsNone(self.run_gate(self.READ, lambda *args, answer=answer: answer), answer)

    def test_a_renamed_pick_is_misleading_drift_like_a_human_pick(self):
        decision = self.run_gate(self.READ, self.model(0.99, name="Users"), label="Groups")
        self.assertEqual(("drift", "misleading", "model"), (decision.kind, decision.severity, decision.decided_by))

    def test_the_recording_carries_the_confidence(self):
        entry = self.run_gate(self.READ, self.model(0.93)).to_recording(["button \"Help\""], AT)
        self.assertEqual((0.93, "model"), (entry["confidence"], entry["decidedBy"]))

    def test_a_human_decision_records_no_confidence(self):
        self.assertNotIn("confidence", Decision(kind="use", name="Groups").to_recording([], AT))


if __name__ == "__main__":
    unittest.main()
