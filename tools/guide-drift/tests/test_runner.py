"""Unit tests for run.py's bookkeeping: state, resume, failure handling, recording of decisions
(issue #189), steps the recording skips (#200), the view a resumed run starts from (#206), the
blade a step starts on and the form its fields are filled in on (#207), and how it finds what a
guide names (search, '+' labels, plain text, collapsed menu groups, a blade still loading, a
resource a chain names, #199, a Portal deployment still running, #328), what results.jsonl and
summary.md keep (#212), and what a step redone across resumes counts (#222). No browser: the page
is a small fake (Screen stands in for a frame), and run_step is scripted where only the order of
steps matters.

run.py imports Playwright at module level and the CI runner does not install it, so a minimal
stub of playwright.sync_api is put in sys.modules when the real one is missing. Nothing here
calls into Playwright. tests/Guide-Drift-Python.Tests.ps1 runs this suite in CI. Run from the
repository root:

    python -B -m unittest discover -s tools/guide-drift/tests -v
"""
import argparse
import io
import json
import os
import re
import sys
import tempfile
import types
import unittest
import contextlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    import playwright.sync_api  # noqa: F401
except ImportError:
    class _StubError(Exception):
        """Stands in for playwright.sync_api.Error (TimeoutError is a subclass of it)."""

    _stub = types.ModuleType("playwright.sync_api")
    _stub.Browser = _stub.ElementHandle = _stub.Frame = _stub.Locator = _stub.Page = object
    _stub.Error = _StubError
    _stub.sync_playwright = None
    sys.modules["playwright"] = types.ModuleType("playwright")
    sys.modules["playwright.sync_api"] = _stub

import decide  # noqa: E402
import recording  # noqa: E402
import run  # noqa: E402

LAB = "9.9"
TENANT_ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
STEPS = {
    "lab": LAB,
    "guide": "guide.md",
    "steps": [
        {"id": "9.9.1", "title": "One", "portal": True, "items": [], "expected": None, "images": []},
        {"id": "9.9.2", "title": "Two", "portal": True, "items": [], "expected": None, "images": []},
        {"id": "9.9.3", "title": "Check", "portal": False, "items": [], "expected": None, "images": []},
        {"id": "9.9.4", "title": "Four", "portal": True, "items": [], "expected": None, "images": []},
        {"id": "9.9.5", "title": "Five", "portal": True, "items": [], "expected": None, "images": []},
    ],
}


class Answers:
    """Plays the person at the keyboard: one scripted answer per prompt, EOF when they run out."""

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []

    def __call__(self, text: str) -> str:
        self.prompts.append(text)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)


class ScriptedRunner(run.Runner):
    """run_step succeeds unless the step id is in `failing` (fails quietly) or `unknown` (writes
    an unknown record and fails); a step in `interrupt` raises KeyboardInterrupt, as Ctrl+C
    would. Records the order of steps run."""

    def __init__(self, *args, failing=(), unknown=(), interrupt=(), **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.failing = set(failing)
        self.unknown = set(unknown)
        self.interrupt = set(interrupt)
        self.ran: list[str] = []

    def run_step(self, step: dict) -> bool:
        self.ran.append(step["id"])
        if step["id"] in self.interrupt:
            raise KeyboardInterrupt
        if step["id"] in self.unknown:
            record = self.new_record(step, "action", "Missing button")
            record.update(outcome="unknown", observed="not found")
            self.write(record)
            return False
        return step["id"] not in self.failing


class RunnerTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.recording = {"lab": LAB, "guide": "guide.md", "placeholders": {}, "steps": {
            "9.9.1": {"valueOverrides": {}, "viewUrl": "https://portal.azure.com/#view/One", "result": None, "labels": {}}}}
        (self.tmp / "rec.json").write_text(json.dumps(self.recording), encoding="utf-8")

    def args(self, **overrides) -> argparse.Namespace:
        values = dict(steps=self.tmp / "steps.json", recording=self.tmp / "rec.json", log_dir=self.tmp / "logs",
                      run_id="test", tenant_id=TENANT_ID,
                      tenant_domain="contoso.onmicrosoft.com", state=self.tmp / "state.json",
                      auth_state=self.tmp / "auth.json", from_step=None, resume=False, repo_root=self.tmp)
        values.update(overrides)
        return argparse.Namespace(**values)

    def runner(self, answers=(), failing=(), unknown=(), interrupt=(), state=None, page=None,
               **overrides) -> ScriptedRunner:
        return ScriptedRunner(page or FakePage(), STEPS, self.recording, self.args(**overrides),
                              ask=Answers(*answers), state=state, failing=failing, unknown=unknown,
                              interrupt=interrupt)

    def quietly(self, call):
        with redirect_stdout(io.StringIO()):
            return call()

    def state(self) -> dict:
        return json.loads((self.tmp / "state.json").read_text(encoding="utf-8"))


class NothingToSaveTests(RunnerTestCase):
    """#209: an option that is already selected is 'already set', and a greyed-out commit button
    after nothing but 'already set' items has nothing to save."""

    STEP = {"id": "9.9.1", "title": "One", "portal": True, "expected": None, "images": [],
            "items": [{"kind": "action", "labels": ["All"], "line": 3}, {"kind": "action", "labels": ["Save"], "line": 4}]}

    def act(self, label: str, element, before=(), index: int = 0):
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        for outcome, observed in before:
            earlier = r.new_record(self.STEP, "action", "All")
            earlier.update(outcome=outcome, observed=observed)
            r.write(earlier)
        clock = iter(range(0, 1_000_000, 1))
        with mock.patch.object(run, "find_exact", return_value=element),                 mock.patch.object(run, "candidates_on_screen", return_value=[]),                 mock.patch.object(run.time, "monotonic", lambda: next(clock)):
            return self.quietly(lambda: r.act_on_label(self.STEP, self.STEP["items"][index], label))

    def test_an_option_that_is_already_selected_is_not_clicked(self) -> None:
        for attribute in ("aria-pressed", "aria-checked", "aria-selected"):
            with self.subTest(attribute=attribute):
                element = FakeElement()
                element.attributes[attribute] = "true"
                record = self.act("All", element)
                self.assertEqual((record["outcome"], record["observed"], element.clicked), ("match", "already set", 0))

    def test_a_label_the_sentence_names_a_tab_is_looked_up_as_a_tab_and_a_selected_one_is_not_clicked(self) -> None:
        # 1.2.4: 'Click the **Review + assign** tab, then click **Review + assign**'.
        item = {"kind": "action", "labels": ["Review + assign", "Review + assign"], "tabs": [0], "line": 3}
        tab, button = FakeElement(), FakeElement()
        tab.attributes["aria-selected"] = "true"
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        seen = []

        def find(page, label, **where):
            seen.append(bool(where.get("tab")))
            return tab if where.get("tab") else button

        step = {**self.STEP, "items": [item]}
        with mock.patch.object(run, "find_exact", side_effect=find), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]):
            done = self.quietly(lambda: r.run_step(step))
        self.assertTrue(done)
        self.assertEqual((seen, tab.clicked, button.clicked), ([True, False], 0, 1))

    def test_an_option_that_is_not_selected_is_clicked(self) -> None:
        element = FakeElement()
        element.attributes["aria-pressed"] = "false"
        record = self.act("All", element)
        self.assertEqual((record["outcome"], element.clicked), ("match", 1))

    def test_a_disabled_commit_button_after_only_already_set_items_has_nothing_to_save(self) -> None:
        element = FakeElement(disabled=True)
        record = self.act("Save", element, before=[("match", "already set")], index=1)
        self.assertEqual((record["outcome"], record["observed"], element.clicked), ("match", run.NOTHING_TO_SAVE, 0))

    def test_a_disabled_commit_button_after_a_real_change_stays_unknown(self) -> None:
        element = FakeElement(disabled=True)
        record = self.act("Save", element, before=[("match", "already set"), ("match", "All")], index=1)
        self.assertEqual((record["outcome"], record["observed"]), ("unknown", "disabled: 'Save'"))

    def test_a_disabled_commit_button_with_no_earlier_item_stays_unknown(self) -> None:
        record = self.act("Save", FakeElement(disabled=True), index=1)
        self.assertEqual((record["outcome"], record["observed"]), ("unknown", "disabled: 'Save'"))

    def test_a_disabled_button_that_commits_nothing_stays_unknown(self) -> None:
        record = self.act("Next", FakeElement(disabled=True), before=[("match", "already set")], index=1)
        self.assertEqual((record["outcome"], record["observed"]), ("unknown", "disabled: 'Next'"))


class StaleScreenshotTests(RunnerTestCase):
    """#318: a drift the guide is not at fault for does not make the step's images stale."""

    STEP = {"id": "9.9.2", "title": "Two", "portal": True, "items": [], "expected": None,
            "images": ["images/Step-9.9.2.png"]}

    def screenshot_after(self, **drift) -> dict:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        if drift:
            record = r.new_record(self.STEP, "label", "Create")
            record.update(outcome="drift", severity="misleading", **drift)
            r.write(record)
        return r.screenshot(self.STEP)

    def test_a_step_without_drift_is_not_stale(self) -> None:
        self.assertEqual(self.screenshot_after()["outcome"], "match")

    def test_a_drift_that_proposes_an_edit_makes_the_images_stale(self) -> None:
        record = self.screenshot_after(notProposed=None, observed="Add")
        self.assertEqual((record["outcome"], record["category"]), ("drift", "stale"))
        self.assertEqual(record["observed"], "images/Step-9.9.2.png")

    def test_a_drift_held_back_for_its_token_reason_still_makes_the_images_stale(self) -> None:
        why = run.TOKEN_REASON.format(token="<tenant>")
        self.assertEqual(self.screenshot_after(notProposed=why)["category"], "stale")

    def test_a_drift_the_guide_is_not_at_fault_for_leaves_the_images_alone(self) -> None:
        for why in (run.WORKAROUND_REASON,
                    f"the Portal was not where the guide leads in this step ({run.WRONG_BLADE})",
                    "the step started where the run, not the guide, left the Portal (a resume)",
                    run.DECORATION_REASON.format(what="a suffix")):
            with self.subTest(why=why):
                record = self.screenshot_after(notProposed=why)
                self.assertEqual((record["outcome"], record["category"]), ("match", None))

    def test_one_ordinary_drift_among_excused_ones_makes_the_images_stale(self) -> None:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        for why in (run.WORKAROUND_REASON, None):
            record = r.new_record(self.STEP, "label", "Create")
            record.update(outcome="drift", severity="misleading", notProposed=why)
            r.write(record)
        self.assertEqual(r.screenshot(self.STEP)["category"], "stale")


class RunBookkeepingTests(RunnerTestCase):
    def test_a_clean_run_completes_every_portal_step_and_finishes_the_state(self) -> None:
        r = self.runner()
        self.assertEqual(self.quietly(r.run), 0)
        self.assertEqual(r.ran, ["9.9.1", "9.9.2", "9.9.4", "9.9.5"])
        self.assertEqual(self.state()["completed"], ["9.9.1", "9.9.2", "9.9.4", "9.9.5"])
        self.assertIsNone(self.state()["inFlight"])
        self.assertTrue(self.state()["finished"])

    def test_end_the_lab_keeps_the_failed_step_out_of_completed(self) -> None:
        r = self.runner(answers=["e"], failing={"9.9.2"})
        self.assertEqual(self.quietly(r.run), 0)
        self.assertEqual(r.ran, ["9.9.1", "9.9.2"])
        self.assertEqual(r.first_failure, "9.9.2")
        self.assertEqual(self.state(), {"runId": "test", "lab": LAB, "completed": ["9.9.1"],
                                        "inFlight": "9.9.2", "finished": True, "logDir": str((self.tmp / "logs").resolve())})
        skipped = [(x["step"], x["skippedBecause"]) for x in r.records if x["outcome"] == "skipped"]
        self.assertEqual(skipped, [("9.9.4", "9.9.2"), ("9.9.5", "9.9.2")])

    def test_closed_input_at_the_failure_prompt_skips_the_rest(self) -> None:
        r = self.runner(answers=[], failing={"9.9.1"})
        self.assertEqual(self.quietly(r.run), 0)
        self.assertEqual(r.ran, ["9.9.1"])
        self.assertEqual(self.state()["inFlight"], "9.9.1")
        self.assertTrue(self.state()["finished"])

    def test_skip_this_step_records_the_reason_and_continues_with_the_next(self) -> None:
        r = self.runner(answers=["s", "", "no spare licences"], unknown={"9.9.2"})
        self.assertEqual(self.quietly(r.run), 1)        # the failure that caused the skip still counts
        self.assertEqual(r.ran, ["9.9.1", "9.9.2", "9.9.4", "9.9.5"])
        self.assertIsNone(r.first_failure)
        self.assertEqual(self.state()["completed"], ["9.9.1", "9.9.2", "9.9.4", "9.9.5"])
        self.assertIsNone(self.state()["inFlight"])
        self.assertTrue(self.state()["finished"])       # a finished run: the entry point cleans up
        skipped = [(x["step"], x["skippedBecause"], x["observed"]) for x in r.records if x["outcome"] == "skipped"]
        self.assertEqual(skipped, [("9.9.2", "9.9.2", "no spare licences")])
        self.assertEqual(r.ask.prompts[1:], [run.Runner.REASON_PROMPT] * 2)     # an empty reason: asked again
        results = (r.run_dir / "results.jsonl").read_text(encoding="utf-8")
        self.assertIn('"outcome": "skipped"', results)
        summary = (r.run_dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn("## unknown (1)\n- step 9.9.2 action **Missing button**: not found", summary)
        self.assertIn("## skipped (1)\n- step 9.9.2 skipped after it failed: no spare licences\n", summary)

    def test_every_failed_step_after_a_skip_gets_the_same_prompt(self) -> None:
        r = self.runner(answers=["s", "optional in this tenant", "e"], failing={"9.9.2", "9.9.4"})
        self.assertEqual(self.quietly(r.run), 0)
        self.assertEqual(r.ran, ["9.9.1", "9.9.2", "9.9.4"])
        self.assertEqual([p for p in r.ask.prompts if p == run.Runner.FAILURE_PROMPT], [run.Runner.FAILURE_PROMPT] * 2)
        skipped = [(x["step"], x["skippedBecause"]) for x in r.records if x["outcome"] == "skipped"]
        self.assertEqual(skipped, [("9.9.2", "9.9.2"), ("9.9.5", "9.9.4")])
        self.assertEqual((self.state()["completed"], self.state()["inFlight"]), (["9.9.1", "9.9.2"], "9.9.4"))
        summary = (r.run_dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn("- step 9.9.2 skipped after it failed: optional in this tenant\n"
                      "- step 9.9.5 because step 9.9.4 failed", summary)

    def test_closed_input_at_the_reason_prompt_ends_the_lab(self) -> None:
        r = self.runner(answers=["s"], failing={"9.9.2"})
        self.assertEqual(self.quietly(r.run), 0)
        self.assertEqual(r.ran, ["9.9.1", "9.9.2"])
        self.assertEqual(r.first_failure, "9.9.2")
        self.assertEqual((self.state()["completed"], self.state()["inFlight"]), (["9.9.1"], "9.9.2"))
        self.assertTrue(self.state()["finished"])

    def test_the_reason_for_a_skip_is_redacted(self) -> None:
        r = self.runner(answers=["s", "contoso.onmicrosoft.com has no licences"], failing={"9.9.2"})
        self.quietly(r.run)
        self.assertEqual([x["observed"] for x in r.records if x["outcome"] == "skipped"],
                         ["[tenantdomain] has no licences"])

    def test_s_skips_one_step_in_both_prompts(self) -> None:
        def line(prompt: str, letter: str) -> str:
            return next(text for text in prompt.splitlines() if text.startswith(f"  {letter}  "))
        for prompt in (run.Runner.FAILURE_PROMPT, run.Runner.RESUME_PROMPT):
            with self.subTest(prompt=prompt):
                self.assertIn("continue with the next step", line(prompt, "s"))
        self.assertIn("skip the rest of the lab", line(run.Runner.FAILURE_PROMPT, "e"))
        r = self.runner(answers=["x", "q"])
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(r.ask_after_failure({"id": "9.9.2"}), "q")
        self.assertIn("Answer c, s, e or q.", out.getvalue())

    def test_done_by_hand_marks_the_step_done_and_continues(self) -> None:
        r = self.runner(answers=["x", "c"], failing={"9.9.2"})
        self.assertEqual(self.quietly(r.run), 0)
        self.assertEqual(r.ran, ["9.9.1", "9.9.2", "9.9.4", "9.9.5"])
        self.assertEqual(self.state()["completed"], ["9.9.1", "9.9.2", "9.9.4", "9.9.5"])
        self.assertEqual(len(r.ask.prompts), 2)     # 'x' is not an answer: asked again

    def test_the_failure_prompt_lists_why_the_step_did_not_go_through(self) -> None:
        r = self.runner(answers=["q"])
        for kind, label, outcome, severity, observed in (
                ("action", "Users", "match", None, "Users"),
                ("field", "User principal name", "unknown", None,
                 "Error: fill('a@contoso.onmicrosoft.com'): not an <input>\n  - waiting for get_by_label()"),
                ("action", "Gone", "drift", "blocking", None),
                ("screenshot", None, "drift", None, "images/Step-9.9.2.png")):
            record = r.new_record({"id": "9.9.2"}, kind, label)
            record.update(outcome=outcome, severity=severity, observed=observed)
            r.records.append(record)
        r.records.append(dict(r.new_record({"id": "9.9.1"}, "action", "Other step"), outcome="unknown"))
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(r.ask_after_failure({"id": "9.9.2"}), "q")
        lines = out.getvalue().splitlines()
        start = lines.index("Step 9.9.2 did not go through:")
        self.assertEqual(lines[start + 1:start + 5], [
            "  field 'User principal name': unknown: Error: fill('a@[tenantdomain]'): not an <input>",
            "  action 'Gone': drift (blocking): -",
            "  screenshot: drift: images/Step-9.9.2.png",                 # no label: the kind alone
            "What now?"])
        self.assertNotIn("contoso.onmicrosoft.com", out.getvalue())

    def test_quit_stops_with_the_failed_step_as_the_resume_point(self) -> None:
        r = self.runner(answers=["q"], failing={"9.9.2"})
        self.assertEqual(self.quietly(r.run), run.ABORTED)
        self.assertEqual(r.ran, ["9.9.1", "9.9.2"])
        self.assertEqual(self.state(), {"runId": "test", "lab": LAB, "completed": ["9.9.1"],
                                        "inFlight": "9.9.2", "finished": False, "logDir": str((self.tmp / "logs").resolve())})
        self.assertTrue((r.run_dir / "summary.md").is_file())

    def test_resume_asks_about_the_step_in_flight_and_brings_the_portal_to_the_next_view(self) -> None:
        # y: the view the step in flight ended on; n: the view before it, to redo it; s: the step
        # after it starts where the skipped step would have ended, as the guide has it.
        self.recording["steps"]["9.9.2"] = {"viewUrl": "https://portal.azure.com/#view/Two"}
        state = {"lab": LAB, "completed": ["9.9.1"], "inFlight": "9.9.2", "finished": False}
        for answer, ran, skipped, view in (("y", ["9.9.4", "9.9.5"], [], "Two"),
                                           ("n", ["9.9.2", "9.9.4", "9.9.5"], [], "One"),
                                           ("s", ["9.9.4", "9.9.5"], ["9.9.2"], "Two")):
            with self.subTest(answer=answer):
                r = self.runner(answers=[answer, ""], resume=True, run_id=f"resume-{answer}")
                out = io.StringIO()
                with redirect_stdout(out):
                    self.assertEqual(r.run(dict(state)), 0)
                self.assertIn(f"Opened the view step {'9.9.1' if view == 'One' else '9.9.2'} ended on:\n"
                              f"  https://portal.azure.com/#view/{view}\n", out.getvalue())
                self.assertEqual(r.page.visited, [f"https://portal.azure.com/#@{TENANT_ID}/view/{view}"])
                self.assertEqual(r.ask.prompts[-1], "> ")                  # waited for Enter
                self.assertEqual(r.ran, ran)
                self.assertEqual([x["step"] for x in r.records if x["outcome"] == "skipped"], skipped)
                self.assertEqual(self.state()["completed"], ["9.9.1", "9.9.2", "9.9.4", "9.9.5"])
                self.assertTrue(self.state()["finished"])

    def test_closed_input_at_the_resume_prompt_runs_nothing(self) -> None:
        state = {"lab": LAB, "completed": ["9.9.1"], "inFlight": "9.9.2", "finished": False}
        r = self.runner(answers=[], resume=True)
        self.assertEqual(self.quietly(lambda: r.run(state)), run.NOT_STARTED)
        self.assertEqual(r.ran, [])
        self.assertEqual(r.records, [])
        self.assertFalse((self.tmp / "state.json").exists())

    def test_resume_without_a_step_in_flight_starts_at_the_first_step_not_completed(self) -> None:
        state = {"lab": LAB, "completed": ["9.9.1", "9.9.2"], "inFlight": None, "finished": False}
        r = self.runner(answers=[""], resume=True)
        self.assertEqual(self.quietly(lambda: r.run(state)), 0)
        self.assertEqual(r.ran, ["9.9.4", "9.9.5"])
        r = self.runner(answers=[], resume=True, run_id="eof")
        self.assertEqual(self.quietly(lambda: r.run(state)), run.NOT_STARTED)
        self.assertEqual(r.ran, [])

    def test_from_step_starts_there_after_the_person_confirms_the_view(self) -> None:
        r = self.runner(answers=[""], from_step="9.9.4")
        self.assertEqual(self.quietly(r.run), 0)
        self.assertEqual(r.ran, ["9.9.4", "9.9.5"])
        self.assertEqual(r.ask.prompts, ["> "])

    def test_an_unknown_from_step_runs_nothing(self) -> None:
        r = self.runner(from_step="9.9.3")         # not a portal step
        self.assertEqual(self.quietly(r.run), run.NOT_STARTED)
        self.assertEqual(r.ran, [])


class StateTests(RunnerTestCase):
    def test_load_state_refuses_what_cannot_be_resumed(self) -> None:
        path = self.tmp / "state.json"
        with self.assertRaisesRegex(run.StateError, "no state"):
            run.load_state(path, LAB)
        for content, message in (("{not json", "cannot be read"), ("[]", "not a guide drift state"),
                                 (json.dumps({"lab": "1.1", "completed": []}), "belongs to lab 1.1"),
                                 (json.dumps({"lab": LAB, "completed": [], "finished": True}), "finished")):
            with self.subTest(message=message):
                path.write_text(content, encoding="utf-8")
                with self.assertRaisesRegex(run.StateError, message):
                    run.load_state(path, LAB)
        path.write_text(json.dumps({"lab": LAB, "completed": ["9.9.1"], "inFlight": "9.9.2"}), encoding="utf-8")
        self.assertEqual(run.load_state(path, LAB)["inFlight"], "9.9.2")

    def test_start_point(self) -> None:
        ids = ["9.9.1", "9.9.2", "9.9.4"]
        none = {"completed": [], "inFlight": None}
        self.assertEqual(run.start_point(ids, none, None, False), (0, False))
        self.assertEqual(run.start_point(ids, none, "9.9.2", False), (1, False))
        self.assertEqual(run.start_point(ids, {"completed": ["9.9.1"], "inFlight": "9.9.2"}, None, True), (1, True))
        self.assertEqual(run.start_point(ids, {"completed": ["9.9.1"], "inFlight": None}, None, True), (1, False))
        for state, from_step in ((none, "9.9.3"), ({"completed": ids, "inFlight": None}, None),
                                 ({"completed": [], "inFlight": "1.1.1"}, None)):
            with self.subTest(state=state, from_step=from_step), self.assertRaises(ValueError):
                run.start_point(ids, state, from_step, True)

    def test_state_and_recording_are_written_whole(self) -> None:
        r = self.runner()
        r.save_state(["9.9.1"], "9.9.2")
        r.save_recording()
        self.assertEqual(self.state()["inFlight"], "9.9.2")
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir() if p.suffix == ".tmp"), [])


class FakeElement:
    def __init__(self, fail: Exception | None = None, disabled: bool = False, disabled_for: int = 0) -> None:
        self.fail = fail
        self.disabled = disabled              # for good
        self.disabled_for = disabled_for      # for this many looks, as while a blade loads
        self.clicked = 0
        self.calls: list[str] = []
        self.attributes: dict[str, str] = {}  # aria-pressed and the like, as the Portal shows them

    def get_attribute(self, name, timeout=None):
        return self.attributes.get(name)

    def scroll_into_view_if_needed(self, timeout=None) -> None:
        self.calls.append("scroll")

    def evaluate(self, script, arg=None, timeout=None):
        raise run.PlaywrightError("a bare element cannot be inspected")     # opens_a_list: not a list

    def click(self, timeout=None) -> None:
        self.calls.append("click")
        if self.fail:
            raise self.fail
        self.clicked += 1

    def is_disabled(self, timeout=None) -> bool:
        self.calls.append("is_disabled")
        if self.disabled_for:
            self.disabled_for -= 1
            return True
        return self.disabled


class FakePage:
    url = "https://portal.azure.com/#@contoso.onmicrosoft.com/view/Two?x=1"
    viewport_size = None             # visible_in() then skips the window-column check

    def __init__(self, closed: bool = False, goto_fails: Exception | None = None) -> None:
        self.closed = closed
        self.goto_fails = goto_fails
        self.visited: list[str] = []     # every address goto() was given
        self.main_frame = Screen()       # an empty screen unless a test patches run.all_frames
        self.frames = [self.main_frame]
        self.now = 0.0                   # seconds; only waits move it (FindOnScreenTests' clock)
        self.reloads = 0
        self.on_reload = None            # what a reload changes on screen

    def is_closed(self) -> bool:
        return self.closed

    def reload(self, wait_until=None) -> None:
        self.reloads += 1
        if self.on_reload:
            self.on_reload()

    def goto(self, url, wait_until=None) -> None:
        self.visited.append(url)
        if self.goto_fails:
            raise self.goto_fails
        self.url = url

    def wait_for_timeout(self, ms) -> None:
        self.now += ms / 1000

    def screenshot(self, path, full_page=False) -> None:
        pass


class DecisionRecordingTests(RunnerTestCase):
    STEP = {"id": "9.9.1", "title": "One", "portal": True, "expected": "Group shows", "images": [],
            "items": [{"kind": "action", "labels": ["+ New group"], "line": 3}]}

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text("# Lab\n\n2. Click **+ New group**\n", encoding="utf-8")

    def test_an_upload_step_hands_over_the_file_its_line_names(self) -> None:
        for line, expected in (("5. Click **Browse for files** and choose your `test-asset.txt`.", ["test-asset.txt"]),
                               ("5. Click **Browse for files**.", [])):
            with self.subTest(line=line):
                (self.tmp / "guide.md").write_text(f"# Lab\n\n{line}\n", encoding="utf-8")
                screen = Screen(("button", "Browse for files", ScreenNode()))
                r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
                item = {"kind": "action", "labels": ["Browse for files"], "line": 3}
                with mock.patch.object(run, "all_frames", lambda page: [screen]), mock.patch("builtins.print"), \
                        mock.patch.object(r, "choose_file") as choose:
                    record = r.act_on_label({**self.STEP, "items": [item]}, item, "Browse for files")
                self.assertEqual(record["outcome"], "match")
                self.assertEqual([call.args[1]["name"] for call in choose.call_args_list], expected)

    def act(self, answers, element, label="+ New group", exact=None, extra=(), records=(), step=None):
        step = step or self.STEP
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers(*answers))
        r.records.extend(records)       # what the step's earlier items recorded
        candidates = [run.Candidate("button", "New group"), run.Candidate("link", "Groups"),
                      run.Candidate("button", "Delete group"), run.Candidate("link", "Contoso Ltd"),
                      run.Candidate("menuitem", "Bulk delete"), *extra]
        clock = iter(range(0, 1_000_000, 1))               # 1 s passes between every look at the clock
        with mock.patch.object(run, "find_exact", return_value=exact), \
                mock.patch.object(run, "candidates_on_screen", return_value=candidates), \
                mock.patch.object(run.time, "monotonic", lambda: next(clock)), \
                mock.patch.object(run, "find_by_name", return_value=element) as self.find_by_name:
            record = self.quietly(lambda: r.act_on_label(step, step["items"][-1], label))
        saved = json.loads((self.tmp / "rec.json").read_text(encoding="utf-8"))
        return record, saved["steps"].get("9.9.1", {}).get("labels", {})

    def test_the_element_is_scrolled_into_view_before_the_click(self) -> None:
        element = FakeElement()
        self.act(["1"], element)
        self.assertEqual(element.calls, ["scroll", "is_disabled", "click"])
        self.assertEqual(self.find_by_name.call_args.args[1:], ("button", "New group"))   # plain: exact

    def test_a_rejected_element_inside_or_named_after_a_list_entry_is_not_recorded(self) -> None:
        # #317: the redacted copy of the candidates keeps aria_lines' flags, so a row's link and a
        # button named after a row (example data: fictional users) stay out of the recording.
        _, labels = self.act(["1"], FakeElement(), extra=[
            run.Candidate("link", "Illidan Stormrage", in_entry=True),
            run.Candidate("button", "Remove Khadgar Archmage", names_entry=True)])
        rejected = labels["+ New group"]["rejected"]
        self.assertIn('link "Groups"', rejected)
        self.assertNotIn('link "Illidan Stormrage"', rejected)
        self.assertNotIn('button "Remove Khadgar Archmage"', rejected)

    def test_a_name_that_is_the_label_once_restored_needs_no_decision(self) -> None:
        element = FakeElement()
        record, labels = self.act([], element, label="Contoso Ltd")     # no answers: a prompt would fail
        self.assertEqual((record["outcome"], record["severity"]), ("match", None))
        self.assertEqual((element.clicked, labels), (1, {}))             # exact: nothing to record
        self.assertIsNotNone(self.find_by_name.call_args.args[2].search("Contoso Ltd"))

    def test_a_redacted_choice_is_looked_up_regardless_of_case(self) -> None:
        record, labels = self.act(["4"], FakeElement())
        self.assertEqual(labels["+ New group"]["name"], "[yourtenant] Ltd")    # what the recording keeps
        role, name = self.find_by_name.call_args.args[1:]
        self.assertEqual(role, "link")
        self.assertIsNotNone(name.search("Contoso Ltd"))                      # what the screen shows
        self.assertIsNone(name.search("Contoso Ltd 2"))

    def test_a_destructive_element_is_refused_unless_the_guide_names_one(self) -> None:
        element = FakeElement()
        record, labels = self.act(["3"], element)
        self.assertEqual(record["outcome"], "unknown")
        self.assertIn("refused: destructive element 'Delete group'", record["observed"])
        self.assertEqual((element.clicked, labels), (0, {}))
        record, _ = self.act([], None, label="Delete", exact=element)    # the guide says Delete
        self.assertEqual((record["outcome"], element.clicked), ("match", 1))

    def test_a_destructive_word_later_in_the_name_is_refused_too(self) -> None:
        element = FakeElement()
        record, labels = self.act(["5"], element)                         # 'Bulk delete'
        self.assertEqual(record["outcome"], "unknown")
        self.assertIn("refused: destructive element 'Bulk delete'", record["observed"])
        self.assertEqual((element.clicked, labels), (0, {}))

    def test_a_guide_label_with_the_word_later_in_it_is_allowed(self) -> None:
        element = FakeElement()
        record, _ = self.act([], None, label="Password reset", exact=element)
        self.assertEqual((record["outcome"], record["observed"], element.clicked), ("match", "Password reset", 1))

    def test_an_element_that_stays_disabled_is_unknown_without_a_click(self) -> None:
        element = FakeElement(disabled=True)
        record, labels = self.act(["1"], element)
        self.assertEqual((record["outcome"], record["observed"]), ("unknown", "disabled: 'New group'"))
        self.assertEqual((element.clicked, labels), (0, {}))
        self.assertGreater(element.calls.count("is_disabled"), 1)               # asked again until the deadline
        self.assertNotIn("click", element.calls)

    def test_only_a_greyed_out_first_label_passes_a_conditional_item(self) -> None:
        # Run 20261017-123546, 1.3.6: Review + create failed validation at once, and Create stayed
        # greyed out; the guide clicks it only 'If the review page opens without an error'.
        # A missing label is no evidence: it may be renamed, so the item's lookup reports it.
        item = {"kind": "action", "labels": ["Create", "Failed to create the resource group"],
                "conditional": True, "line": 5}
        for found, disabled, observed in ((None, False, None),
                                          (FakeElement(), True, "condition not met: 'Create' is greyed out"),
                                          (FakeElement(), False, None)):
            with self.subTest(observed=observed):
                r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
                with mock.patch.object(run, "in_time", return_value=found),                         mock.patch.object(run, "stays_disabled", return_value=disabled):
                    record = self.quietly(lambda: r.condition_unmet(self.STEP, item, "Create"))
                if observed is None:
                    self.assertIsNone(record)
                else:
                    self.assertEqual((record["outcome"], record["observed"], r.ask.prompts), ("match", observed, []))

    def test_a_browser_error_never_passes_a_conditional_item(self) -> None:
        item = {"kind": "action", "labels": ["Create"], "conditional": True, "line": 5}
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        with mock.patch.object(run, "in_time", side_effect=run.PlaywrightError("frame detached")):
            self.assertIsNone(self.quietly(lambda: r.condition_unmet(self.STEP, item, "Create")))

    def test_a_conditional_item_that_does_not_hold_acts_on_none_of_its_labels(self) -> None:
        item = {"kind": "action", "labels": ["Create", "Failed to create the resource group"],
                "conditional": True, "line": 5}
        step = {"id": "9.9.1", "title": "One", "expected": None, "images": [], "items": [item]}
        r = run.Runner(FakePage(), {**STEPS, "steps": [step]}, self.recording, self.args(), ask=Answers())
        unmet = {**r.new_record(step, "action", "Create"), "outcome": "match", "observed": "condition not met: x"}
        with mock.patch.object(run.Runner, "condition_unmet", return_value=unmet),                 mock.patch.object(run.Runner, "act_on_label") as act, mock.patch.object(run.Runner, "check_result"):
            self.assertTrue(self.quietly(lambda: r.run_step(step)))
        act.assert_not_called()
        self.assertIn(unmet["observed"], [record["observed"] for record in r.records])

    def test_a_disabled_submit_after_a_form_whose_values_were_all_set_is_a_match(self) -> None:
        # Run 20261017-123546, 1.3.1: Lab 1.2's Bicep path made the group with the four tags, so
        # 'Apply' stayed greyed out, as the guide's note says.
        def tag(observed, step="9.9.1"):
            return {"step": step, "kind": "tag", "label": "Owner", "outcome": "match", "observed": observed}
        search = {"step": "9.9.1", "kind": "search", "label": "Resource groups", "outcome": "match", "observed": "x"}
        for records, outcome in (([search, tag(run.ALREADY_SET), tag(run.ALREADY_SET)], "match"),
                                 ([search, tag(run.ALREADY_SET), tag("SkyCraft")], "unknown"),   # one was typed
                                 ([search], "unknown"),                                          # no form
                                 ([tag(run.ALREADY_SET, step="9.9.0")], "unknown")):             # another step's
            with self.subTest(records=[r["observed"] for r in records]):
                element = FakeElement(disabled=True)
                record, labels = self.act([], None, label="Apply", exact=element, records=records)
                self.assertEqual(record["outcome"], outcome)
                self.assertEqual(record["observed"], run.NOTHING_TO_SAVE if outcome == "match" else "disabled: 'Apply'")
                self.assertNotIn("click", element.calls)

    def test_an_element_greyed_out_while_the_blade_loads_is_clicked_once_enabled(self) -> None:
        element = FakeElement(disabled_for=3)
        record, _ = self.act(["1"], element)
        self.assertEqual((record["outcome"], element.clicked), ("drift", 1))     # 'New group' for '+ New group'
        self.assertEqual(element.calls, ["scroll"] + ["is_disabled"] * 4 + ["click"])

    def test_a_chosen_element_is_recorded_once_the_click_went_through(self) -> None:
        record, labels = self.act(["1"], FakeElement())
        self.assertEqual((record["outcome"], record["severity"], record["observed"]), ("drift", "misleading", "New group"))
        self.assertEqual(record["proposedEdit"]["new"], "2. Click **New group**")
        self.assertEqual(labels["+ New group"]["name"], "New group")

    def test_a_label_the_step_names_again_is_recorded_under_its_occurrence(self) -> None:
        # #634: the second item's answer must not overwrite the first item's decision.
        first = {"decision": "ignore"}
        self.recording["steps"]["9.9.1"] = {"labels": {"+ New group": first}}
        twice = dict(self.STEP, items=[{"kind": "action", "labels": ["+ New group"], "line": 3},
                                       {"kind": "action", "labels": ["+ New group"], "line": 5}])
        record, labels = self.act(["1"], FakeElement(), step=twice)
        self.assertEqual(record["outcome"], "drift")      # asked, not replayed from the first item
        self.assertEqual(labels["+ New group"], first)
        self.assertEqual(labels["+ New group #2"]["name"], "New group")

    def test_a_chosen_element_whose_click_failed_is_not_recorded(self) -> None:
        record, labels = self.act(["1"], FakeElement(fail=run.PlaywrightError("timed out")))
        self.assertEqual(record["outcome"], "unknown")
        self.assertNotIn("+ New group", labels)

    def test_a_chosen_element_no_longer_on_screen_is_not_recorded(self) -> None:
        record, labels = self.act(["1"], None)
        self.assertEqual(record["outcome"], "unknown")
        self.assertNotIn("+ New group", labels)

    def test_gone_and_ignore_are_recorded_at_once(self) -> None:
        record, labels = self.act(["g"], None)
        self.assertEqual((record["outcome"], record["severity"]), ("drift", "blocking"))
        self.assertEqual(labels["+ New group"]["decision"], "gone")
        self.recording["steps"]["9.9.1"]["labels"].clear()     # or replay answers 'gone'
        record, labels = self.act(["i"], None)
        self.assertEqual(record["outcome"], "match")
        self.assertEqual(labels["+ New group"]["decision"], "ignore")

    def test_a_failed_step_keeps_its_view_and_is_not_checked_for_its_result(self) -> None:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        unknown = r.new_record(self.STEP, "action", "+ New group")
        unknown.update(outcome="unknown", observed="not found")
        with mock.patch.object(run.Runner, "act_on_label", return_value=unknown), \
                mock.patch.object(run.Runner, "check_result") as check:
            self.assertFalse(self.quietly(lambda: r.run_step(self.STEP)))
        check.assert_not_called()
        self.assertEqual(self.recording["steps"]["9.9.1"]["viewUrl"], "https://portal.azure.com/#view/One")
        match = dict(unknown, outcome="match", observed="+ New group")
        with mock.patch.object(run.Runner, "act_on_label", return_value=match), \
                mock.patch.object(run.Runner, "check_result") as check:
            self.assertTrue(self.quietly(lambda: r.run_step(self.STEP)))
        check.assert_called_once()
        self.assertEqual(self.recording["steps"]["9.9.1"]["viewUrl"], "https://portal.azure.com/#view/Two")


class SubscriptionNameRedactionTests(RunnerTestCase):
    """The run's subscription name (#236) is identifying and the run logs are committed: filling
    the Subscription field from the built-in placeholder must leave it out of results.jsonl,
    summary.md and the prompt, which shows a mask."""

    NAME = "Fictional Hollow Subscription"
    ITEM = {"kind": "field", "label": "Subscription", "value": "[Your subscription]", "line": 7, "literal": False}
    STEP = {"id": "9.9.1", "title": "One", "portal": True, "items": [ITEM], "expected": None, "images": []}

    def test_the_name_reaches_no_log(self) -> None:
        (self.tmp / "guide.md").write_text("# Lab\n\n1. Fill in the form\n", encoding="utf-8")
        steps = {"lab": LAB, "guide": "guide.md", "steps": [self.STEP]}
        with mock.patch.dict(os.environ, {recording.SUBSCRIPTION_ENV: self.NAME}):
            r = ScriptedRunner(FakePage(), steps, self.recording, self.args(), ask=Answers())
            action, value = recording.field_action(self.recording, self.STEP, self.ITEM)
            self.assertEqual((action, value), ("type", self.NAME))
            prompt = run.scrub(run.prompt_value(self.recording, self.STEP, self.ITEM), r.redactor, r.secrets)
            self.assertIn("[secret]", prompt)
            self.assertNotIn(self.NAME, prompt)
            # What the runner records for a typed value, and for failures whose Playwright error
            # quotes it, as an error and a call log give it.
            for outcome, observed in (
                    ("match", value),
                    ("unknown", f'Locator.fill: Timeout. fill("{self.NAME}") failed\nCall log:\n  - fill("{self.NAME}")'),
                    ("drift", f"the field shows '{self.NAME}' and not the other one")):
                record = r.new_record(self.STEP, "field", "Subscription")
                record.update(outcome=outcome, severity="cosmetic" if outcome == "drift" else None, observed=observed)
                r.write(record)
            self.quietly(r.finish)
        files = [path for path in r.run_dir.rglob("*") if path.is_file()]
        self.assertIn("results.jsonl", {path.name for path in files})
        self.assertIn("summary.md", {path.name for path in files})
        for path in files:
            self.assertNotIn(self.NAME, path.read_text(encoding="utf-8"), path.name)
        results = (r.run_dir / "results.jsonl").read_text(encoding="utf-8")
        # The typed value and the shown one are masked as a secret; the call's quoted one as a typed value.
        self.assertEqual(len([line for line in results.splitlines() if "[secret]" in line]), 2)
        self.assertIn('fill(\\"[typed]\\")', results)

    def test_without_the_variable_nothing_is_masked_and_the_value_is_not_typed(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            r = self.runner()
            self.assertEqual(recording.field_action(self.recording, self.STEP, self.ITEM),
                             ("unresolved", "[Your subscription]"))
            self.assertEqual(r.secrets, set())


class SummaryTests(RunnerTestCase):
    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text("# Lab\n\n2. Click **+ New group**\n3. Open the blade\n", encoding="utf-8")
        self.r = self.runner()

    def add(self, kind, label, **fields) -> None:
        record = self.r.new_record({"id": "9.9.2"}, kind, label)
        record.update(fields)
        self.r.records.append(record)

    def test_proposed_edit_replaces_the_bold_label_or_proposes_nothing(self) -> None:
        self.assertEqual(self.r.proposed_edit(3, "+ New group", "New group"),
                         {"line": 3, "old": "2. Click **+ New group**", "new": "2. Click **New group**"})
        self.assertIsNone(self.r.proposed_edit(4, "Blade", "Blades"))      # not in bold on that line
        self.assertIsNone(self.r.proposed_edit(99, "+ New group", "New group"))

    def test_finish_lists_every_section_and_counts_blocking_and_unknown(self) -> None:
        self.add("action", "+ New group", outcome="drift", severity="misleading", observed="New group",
                 proposedEdit={"line": 3, "old": "2. Click **+ New group**", "new": "2. Click **New group**"})
        self.add("action", "Groups", outcome="drift", severity="cosmetic", observed="groups")
        self.add("action", "Gone", outcome="drift", severity="blocking")
        self.add("field", "Group type", outcome="unknown", observed="ambiguous: 2 visible elements match")
        self.add("screenshot", None, outcome="drift", category="stale", observed="images/Step-9.9.2.png")
        self.add("action", None, outcome="skipped", skippedBecause="9.9.1")
        self.add("action", "OK", outcome="match", observed="OK")
        self.assertEqual(self.quietly(self.r.finish), 2)
        summary = (self.r.run_dir / "summary.md").read_text(encoding="utf-8")
        for line in ("## blocking (1)", "**Gone**: gone from the Portal", "## misleading (1)", "## cosmetic (1)",
                     "## unknown (1)", "## skipped (1)", "- step 9.9.2 because step 9.9.1 failed",
                     "## stale screenshots (1)", "- step 9.9.2: images/Step-9.9.2.png", "## proposed edits (1)",
                     "guide.md:3", "## no portal part (1)\n- step 9.9.3: Check"):
            self.assertIn(line, summary)
        self.assertNotIn("unreadable", summary)                         # no width limit on screenshots
        self.assertIn("## unknown (1)\n- step 9.9.2 field **Group type**: ambiguous: 2 visible elements match\n\n"
                      "## unconfirmed searches (0)\n- none\n\n## skipped (1)", summary)

    def test_finish_tells_a_step_skipped_after_it_failed_from_one_skipped_on_resume(self) -> None:
        self.add("action", None, outcome="skipped", skippedBecause="9.9.2", observed="no spare licences")
        self.add("action", None, outcome="skipped", skippedBecause="9.9.2")
        self.assertEqual(self.quietly(self.r.finish), 0)        # a skip is no finding of its own
        summary = (self.r.run_dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn("## skipped (2)\n- step 9.9.2 skipped after it failed: no spare licences\n"
                      "- step 9.9.2 skipped on resume\n", summary)

    def test_finish_lists_a_conditional_item_that_was_not_exercised_with_its_reason(self) -> None:
        reason = "conditional, not present in this tenant: the wizard shows no 'Assignment type' tab"
        self.add("field", "Assignment type", outcome="skipped", skippedBecause="9.9.2", category=run.CONDITIONAL_SKIP,
                 observed=reason)
        self.assertEqual(self.quietly(self.r.finish), 0)        # not a finding: the case is not in this tenant
        summary = (self.r.run_dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn(f"## skipped (1)\n- step 9.9.2 **Assignment type** skipped, conditional: {reason}\n", summary)

    def test_finish_lists_unconfirmed_searches_after_unknown_without_counting_them(self) -> None:
        observed = run.search_outcome("Owner", before=True, after=True)[1]
        self.add("search", "Owner", outcome="match", observed=observed)
        self.add("search", "Reader", outcome="match", observed="Reader")          # confirmed: not listed
        self.assertEqual(self.quietly(self.r.finish), 0)
        summary = (self.r.run_dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn("## unknown (0)\n- none\n\n## unconfirmed searches (1)\n"
                      f"- step 9.9.2 **Owner**: {observed}\n\n## skipped (0)", summary)
        self.assertNotIn("**Reader**", summary)

    def test_finish_lists_a_drift_whose_edit_is_not_proposed_with_the_reason(self) -> None:
        self.add("action", "Microsoft Entra ID", outcome="drift", severity="misleading",
                 observed="[tenantname] | Overview", notProposed="the Portal's name holds tenant data ([tenantname])")
        # A record a run wrote before #211 has no 'notProposed': not listed, as before.
        old = self.r.new_record({"id": "9.9.2"}, "action", "Groups")
        old.pop("notProposed", None)
        old.update(outcome="drift", severity="cosmetic", observed="groups")
        self.r.records.append(old)
        self.assertEqual(self.quietly(self.r.finish), 0)
        summary = (self.r.run_dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn("## proposed edits (0)\n- none\n\n## not proposed (1)\n- step 9.9.2 action "
                      "**Microsoft Entra ID**: observed '[tenantname] | Overview': the Portal's name holds tenant "
                      "data ([tenantname])\n\nScreenshots", summary)

    def test_tenant_name_is_an_optional_argument_the_redactor_uses(self) -> None:
        base = ["--steps", "s", "--recording", "r", "--log-dir", "l", "--run-id", "i", "--tenant-id", "t",
                "--tenant-domain", "contoso.onmicrosoft.com", "--state", "st", "--auth-state", "a"]
        self.assertEqual(run.parse_args(base).tenant_name, "")
        args = self.args(tenant_name="Contoso Ltd")
        r = ScriptedRunner(None, STEPS, self.recording, args, ask=Answers())
        self.assertEqual(r.redactor.redact("Contoso Ltd"), "[tenantname]")

    def test_subscription_name_is_an_optional_argument_the_redactor_uses(self) -> None:
        base = ["--steps", "s", "--recording", "r", "--log-dir", "l", "--run-id", "i", "--tenant-id", "t",
                "--tenant-domain", "contoso.onmicrosoft.com", "--state", "st", "--auth-state", "a"]
        self.assertEqual(run.parse_args(base).subscription_name, "")
        self.assertEqual(run.parse_args(base + ["--subscription-name", "Example Subscription"]).subscription_name,
                         "Example Subscription")

    def test_yoursubscription_finds_the_runs_subscription_link(self) -> None:
        r = self.runner(subscription_name="Example Subscription")
        link = FakeElement()
        looked_up = []

        def find_exact(page, label, field=False, decorated=True, within=None, section=None, prefer_frame=None):
            looked_up.append(label)
            return link if label == "Example Subscription" else None
        with mock.patch.object(run, "find_exact", find_exact):
            self.assertIs(r.looking_for("[yoursubscription]", "navigation")(), link)
            self.assertIsNone(r.looking_for("Subscriptions", "navigation")())
        self.assertEqual(looked_up, ["Example Subscription", "Subscriptions"])

    def test_a_blade_outline_scrubs_the_subscription_name(self) -> None:
        r = self.runner(subscription_name="Example Subscription")
        outline = [("heading", "Example Subscription | Cost analysis"), ("link", "Example Subscription")]
        self.quietly(lambda: r.save_blade_outline({"id": "9.9.1"}, {"line": 7}, "Missing", outline))
        self.assertEqual((r.run_dir / "blade-9.9.1-7.aria.txt").read_text(encoding="utf-8"),
                         'heading "[yoursubscription] | Cost analysis"\nlink "[yoursubscription]"\n')

    def test_finish_says_none_for_empty_sections_and_caps_the_exit_code(self) -> None:
        self.assertEqual(self.quietly(self.r.finish), 0)
        summary = (self.r.run_dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn("## proposed edits (0)\n- none\n\n## not proposed (0)\n- none\n", summary)
        for _ in range(300):
            self.add("action", "x", outcome="unknown", observed="not found")
        self.assertEqual(self.quietly(self.r.finish), 250)


class OneRunAcrossResumeTests(RunnerTestCase):
    def stopped_run(self, **script) -> dict:
        r = self.runner(run_id="first", **script)
        try:
            self.quietly(r.run)
        except KeyboardInterrupt:
            pass                     # main() would return ABORTED here, with the state kept
        return run.load_state(self.tmp / "state.json", LAB)

    def summary(self) -> str:
        return (self.tmp / "logs" / "first" / "summary.md").read_text(encoding="utf-8")

    def test_a_resumed_run_counts_and_lists_what_the_stopped_part_found(self) -> None:
        state = self.stopped_run(answers=["q"], unknown={"9.9.4"})       # step 3 of the portal steps
        self.assertEqual((state["runId"], state["inFlight"]), ("first", "9.9.4"))
        r = self.runner(answers=["y", ""], resume=True, run_id="second", state=state)
        self.assertEqual(r.run_dir, self.tmp / "logs" / "first")
        self.assertEqual(self.quietly(lambda: r.run(state)), 1)
        self.assertIn("- step 9.9.4 action **Missing button**: not found", self.summary())
        self.assertFalse((self.tmp / "logs" / "second").exists())
        self.assertEqual(self.state()["runId"], "first")

    def test_a_step_done_by_hand_keeps_its_findings_across_a_stop(self) -> None:
        state = self.stopped_run(answers=["c"], unknown={"9.9.4"}, interrupt={"9.9.5"})
        self.assertEqual((state["completed"], state["inFlight"]), (["9.9.1", "9.9.2", "9.9.4"], "9.9.5"))
        r = self.runner(answers=["n", ""], resume=True, run_id="second", state=state)
        self.assertEqual(self.quietly(lambda: r.run(state)), 1)
        summary = self.summary()
        self.assertIn("- step 9.9.4 action **Missing button**: not found", summary)
        self.assertIn("## done by hand (1)\n- step 9.9.4", summary)

    def test_a_step_skipped_after_it_failed_is_passed_over_and_listed_after_a_stop(self) -> None:
        state = self.stopped_run(answers=["s", "no spare licences", "q"], unknown={"9.9.2", "9.9.4"})
        self.assertEqual((state["completed"], state["inFlight"]), (["9.9.1", "9.9.2"], "9.9.4"))
        r = self.runner(answers=["y", ""], resume=True, run_id="second", state=state)
        self.assertEqual(self.quietly(lambda: r.run(state)), 2)
        self.assertEqual(r.ran, ["9.9.5"])
        self.assertTrue(self.state()["finished"])
        summary = self.summary()
        self.assertIn("## unknown (2)", summary)
        self.assertIn("## skipped (1)\n- step 9.9.2 skipped after it failed: no spare licences\n", summary)

    def test_a_redone_step_replaces_its_stopped_attempt(self) -> None:
        state = self.stopped_run(answers=["q"], unknown={"9.9.4"})
        r = self.runner(answers=["n", ""], resume=True, run_id="second", state=state)
        self.assertEqual(self.quietly(lambda: r.run(state)), 0)
        self.assertEqual(r.ran, ["9.9.4", "9.9.5"])
        results = (self.tmp / "logs" / "first" / "results.jsonl").read_text(encoding="utf-8")
        self.assertIn('"outcome": "unknown"', results)      # the file keeps both attempts

    def test_a_cut_short_last_line_is_skipped(self) -> None:
        folder = self.tmp / "logs" / "first"
        folder.mkdir(parents=True)
        record = self.runner().new_record({"id": "9.9.1"}, "action", "OK")
        record.update(outcome="match")
        (folder / "results.jsonl").write_text(json.dumps(record) + '\n{"step": "9.9', encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            r = self.runner(resume=True, state={"runId": "first", "lab": LAB, "completed": [], "inFlight": None})
        self.assertEqual([x["step"] for x in r.records], ["9.9.1"])
        self.assertEqual(out.getvalue(), "")        # no warning: a crash leaves such a line


class RedoAcrossResumesTests(RunnerTestCase):
    """A step redone after -Resume counts only its last attempt, however often the run is resumed
    (#222): the redo appends a marker to results.jsonl before its new attempt, and a later resume
    drops the step's records that come before its last marker. The marker itself is never a
    finding."""

    FINDING = "- step 9.9.2 action **Missing button**: not found"

    def part(self, run_id: str, state: dict | None = None, **script) -> tuple[ScriptedRunner, int, dict]:
        """One part of the run: a new run when `state` is None, else a resume of it. Returns the
        runner, its exit code (ABORTED for Ctrl+C, as main() returns it) and the state it left."""
        r = self.runner(run_id=run_id, resume=state is not None, state=state, **script)
        try:
            code = self.quietly(lambda: r.run(state))
        except KeyboardInterrupt:
            code = run.ABORTED
        return r, code, self.state()

    def lines(self, run_id: str) -> list[dict]:
        text = (self.tmp / "logs" / run_id / "results.jsonl").read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines()]

    def summary(self, run_id: str) -> str:
        return (self.tmp / "logs" / run_id / "summary.md").read_text(encoding="utf-8")

    def test_a_redone_step_completed_then_a_second_resume_counts_each_finding_once(self) -> None:
        # 9.9.2 fails, q; -Resume, n: the redo goes through, or fails again and is done by hand (c)
        # or skipped (s); 9.9.4 fails, q; -Resume, y. Before #222 the last part counted 9.9.2's
        # first attempt again: 2 for 1 and 3 for 2.
        for how, answers, unknown, code, by_hand, skipped in (
                ("succeeds", ["n", "", "q"], {"9.9.4"}, 1, 0, []),
                ("c", ["n", "", "c", "q"], {"9.9.2", "9.9.4"}, 2, 1, []),
                ("s", ["n", "", "s", "no spare licences", "q"], {"9.9.2", "9.9.4"}, 2, 0,
                 ["- step 9.9.2 skipped after it failed: no spare licences"])):
            with self.subTest(redo=how):
                run_id = f"resumed-{how}"
                _, stopped, state = self.part(run_id, answers=["q"], unknown={"9.9.2"})
                self.assertEqual((stopped, state["inFlight"]), (run.ABORTED, "9.9.2"))
                second, stopped, state = self.part(run_id, state, answers=answers, unknown=unknown)
                self.assertEqual((stopped, state["inFlight"]), (run.ABORTED, "9.9.4"))
                self.assertEqual(second.ran, ["9.9.2", "9.9.4"])
                third, exit_code, state = self.part(run_id, state, answers=["y", ""])
                self.assertEqual(third.ran, ["9.9.5"])
                self.assertTrue(state["finished"])
                self.assertEqual(exit_code, code)
                summary = self.summary(run_id)
                self.assertIn(f"## unknown ({code})\n", summary)
                self.assertEqual(summary.count(self.FINDING), code - 1)
                self.assertIn("- step 9.9.4 action **Missing button**: not found", summary)
                self.assertIn(f"## done by hand ({by_hand})\n", summary)
                self.assertIn("\n".join([f"## skipped ({len(skipped)})", *(skipped or ["- none"])]) + "\n", summary)
                self.assertNotIn("redo", summary)
                # The file keeps both attempts, with the marker between them.
                kinds = [(x["kind"], x["outcome"]) for x in self.lines(run_id) if x["step"] == "9.9.2"]
                self.assertEqual(kinds[:2], [("action", "unknown"), ("redo", None)])

    def test_the_last_marker_wins_when_a_step_is_redone_twice(self) -> None:
        _, _, state = self.part("twice", answers=["q"], unknown={"9.9.2"})
        _, _, state = self.part("twice", state, answers=["n", "", "q"], unknown={"9.9.2"})
        self.assertEqual(state["inFlight"], "9.9.2")
        _, _, state = self.part("twice", state, answers=["n", "", "q"], unknown={"9.9.4"})
        self.assertEqual(state["inFlight"], "9.9.4")
        _, code, _ = self.part("twice", state, answers=["y", ""])
        self.assertEqual(code, 1)
        self.assertNotIn(self.FINDING, self.summary("twice"))
        self.assertEqual([x["step"] for x in self.lines("twice") if x["kind"] == "redo"], ["9.9.2", "9.9.2"])

    def test_the_marker_survives_scrubbing_and_is_never_a_record(self) -> None:
        _, _, state = self.part("scrub", answers=["q"], unknown={"9.9.2"})
        r, _, state = self.part("scrub", state, answers=["n", "", "q"], unknown={"9.9.4"})
        marker = next(x for x in self.lines("scrub") if x["kind"] == "redo")
        self.assertEqual(r.scrubbed(dict(marker)), marker)
        self.assertEqual((marker["step"], marker["runId"], marker["observed"], marker["screenshot"]),
                         ("9.9.2", "scrub", None, None))
        self.assertNotIn("redo", [x["kind"] for x in r.records])
        resumed = self.runner(run_id="scrub", resume=True, state=state)
        self.assertNotIn("redo", [x["kind"] for x in resumed.records])
        self.assertEqual([(x["step"], x["outcome"]) for x in resumed.records], [("9.9.4", "unknown")])

    def test_a_step_run_for_the_first_time_writes_no_marker(self) -> None:
        self.part("plain", answers=["s", "no spare licences"], unknown={"9.9.2"})
        self.assertEqual([x for x in self.lines("plain") if x["kind"] == "redo"], [])
        # A redo of a step whose stopped attempt left no record has nothing to replace.
        state = {"runId": "plain", "lab": LAB, "completed": ["9.9.1", "9.9.2", "9.9.4"], "inFlight": "9.9.5"}
        r, code, _ = self.part("plain", state, answers=["n", ""])
        self.assertEqual((r.ran, code), (["9.9.5"], 1))
        self.assertEqual([x for x in self.lines("plain") if x["kind"] == "redo"], [])

    def write_results(self, run_id: str, *records: dict) -> None:
        folder = self.tmp / "logs" / run_id
        folder.mkdir(parents=True)
        (folder / "results.jsonl").write_text("".join(json.dumps(x) + "\n" for x in records), encoding="utf-8")

    def record(self, step: str, kind: str, **fields) -> dict:
        record = {"runId": "x", "at": "2026-10-11T10:00:00", "lab": LAB, "step": step, "kind": kind,
                  "label": "Missing button" if kind == "action" else None, "outcome": None, "severity": None,
                  "category": None, "skippedBecause": None, "observed": None, "proposedEdit": None,
                  "screenshot": f"Step-{step}.png" if kind == "action" else None}
        record.update(fields)
        return record

    def test_a_marker_without_later_records_drops_the_step_s_earlier_attempt(self) -> None:
        # A run stopped right after the marker (Ctrl+C before the redo wrote anything): the
        # attempt in flight is the redo, and it found nothing yet.
        self.write_results("cut", self.record("9.9.1", "action", outcome="match"),
                           self.record("9.9.2", "action", outcome="unknown", observed="not found"),
                           self.record("9.9.2", "redo"))
        state = {"runId": "cut", "lab": LAB, "completed": ["9.9.1"], "inFlight": "9.9.2"}
        r, code, _ = self.part("cut", state, answers=["y", ""])
        self.assertEqual([x["step"] for x in r.records if x["step"] in ("9.9.1", "9.9.2")], ["9.9.1"])
        self.assertEqual(code, 0)
        self.assertIn("## unknown (0)\n", self.summary("cut"))
        self.assertNotIn("redo", self.summary("cut"))

    def test_a_results_file_without_markers_is_read_as_before(self) -> None:
        # Written before #222: both attempts of a redone step, no marker. Every record counts.
        self.write_results("old", self.record("9.9.1", "action", outcome="match"),
                           self.record("9.9.2", "action", outcome="unknown", observed="not found"),
                           self.record("9.9.2", "action", outcome="unknown", observed="not found"),
                           self.record("9.9.4", "action", outcome="unknown", observed="not found"))
        state = {"runId": "old", "lab": LAB, "completed": ["9.9.1", "9.9.2"], "inFlight": "9.9.4"}
        r, code, _ = self.part("old", state, answers=["y", ""])
        self.assertEqual(len([x for x in r.records if x["outcome"] == "unknown"]), 3)
        self.assertEqual(code, 3)
        self.assertEqual(self.summary("old").count(self.FINDING), 2)

    def test_a_line_that_is_no_record_of_a_step_is_skipped_with_a_warning(self) -> None:
        # Valid JSON, but not an object, or one without a step id: skipped as a cut-short line is,
        # and said once per line, without its content (it was never scrubbed).
        folder = self.tmp / "logs" / "odd"
        folder.mkdir(parents=True)
        lines = [json.dumps(self.record("9.9.1", "action", outcome="match")), "3", '["9.9.2"]', '"text"',
                 "null", '{"kind": "action", "outcome": "unknown"}', '{"step": ["9.9.2"], "kind": "redo"}',
                 json.dumps(self.record("9.9.2", "action", outcome="unknown", observed="not found"))]
        (folder / "results.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        state = {"runId": "odd", "lab": LAB, "completed": ["9.9.1", "9.9.2"], "inFlight": None}
        out = io.StringIO()
        with redirect_stdout(out):
            r = self.runner(run_id="odd", resume=True, state=state)
        self.assertEqual([(x["step"], x["outcome"]) for x in r.records], [("9.9.1", "match"), ("9.9.2", "unknown")])
        warnings = out.getvalue().splitlines()
        self.assertEqual(warnings, [f"results.jsonl line {n}: no record of a step; skipped." for n in range(2, 8)])
        self.assertNotIn("text", out.getvalue())
        with redirect_stdout(io.StringIO()):
            _, code, _ = self.part("odd", state, answers=[""])
        self.assertEqual(code, 1)

    def test_a_line_without_a_field_the_summary_reads_is_skipped_with_a_warning(self) -> None:
        # A step id but no outcome (or any other field finish() reads): skipped, so the summary
        # neither raises KeyError nor counts it.
        for field in ("kind", "label", "outcome", "severity", "category", "skippedBecause", "observed"):
            with self.subTest(field=field):
                partial = self.record("9.9.2", "action", outcome="unknown", observed="not found")
                del partial[field]
                run_id = f"partial-{field}"
                self.write_results(run_id, self.record("9.9.1", "action", outcome="match"), partial,
                                   self.record("9.9.4", "action", outcome="unknown", observed="not found"))
                state = {"runId": run_id, "lab": LAB, "completed": ["9.9.1", "9.9.2", "9.9.4"], "inFlight": None}
                out = io.StringIO()
                with redirect_stdout(out):
                    r = self.runner(run_id=run_id, resume=True, state=state)
                self.assertEqual(out.getvalue(), "results.jsonl line 2: no record of a step; skipped.\n")
                self.assertEqual([x["step"] for x in r.records], ["9.9.1", "9.9.4"])
                with redirect_stdout(io.StringIO()):
                    _, code, _ = self.part(run_id, state, answers=[""])
                self.assertEqual(code, 1)
                self.assertNotIn(self.FINDING, self.summary(run_id))

    def test_a_run_that_does_not_start_writes_no_marker(self) -> None:
        # 9.9.2 fails (q) and is skipped in the recording; -Resume, then closed input at the view
        # prompt (254). The skip is taken back and the run resumed: 9.9.2's unknown still counts.
        _, _, state = self.part("refused", answers=["q"], unknown={"9.9.2"})
        self.recording["steps"].setdefault("9.9.2", {})["skip"] = "Optional"
        _, code, state = self.part("refused", state, answers=[])
        self.assertEqual(code, run.NOT_STARTED)
        self.assertEqual([x["kind"] for x in self.lines("refused")], ["action"])
        del self.recording["steps"]["9.9.2"]["skip"]
        _, code, _ = self.part("refused", state, answers=["y", ""])
        self.assertEqual(code, 1)
        self.assertIn(self.FINDING, self.summary("refused"))


class RunLogRedactionTests(RunnerTestCase):
    """results.jsonl and summary.md keep what the failure prompt shows (#212): the first line of
    an error, without Playwright's call log, redacted, with no object id and no typed secret."""

    DOMAIN = "contoso.onmicrosoft.com"
    OBJECT_ID = "9f8e7d6c-5b4a-4c3d-8e2f-1a0b9c8d7e6f"
    PASSWORD = "LoveAzeroth!2004"           # the guide's own value for the 'Password' field
    GENERATED = "Qx7!fake-generated"        # what an auto-generated password field holds
    CALL_LOG = ('\nCall log:\n  - waiting for get_by_role("option", name="malfurion.stormrage@contoso.onmicrosoft.com")\n'
                f'    - locator resolved to <input type="password" value="{GENERATED}"/>\n')
    RAW = f"LookupError: option 'malfurion.stormrage@{DOMAIN}' not found in group {OBJECT_ID}{CALL_LOG}"
    SHOWN = "LookupError: option 'malfurion.stormrage@[tenantdomain]' not found in group <id>"

    def results_text(self, run_id: str = "test") -> str:
        return (self.tmp / "logs" / run_id / "results.jsonl").read_text(encoding="utf-8")

    def summary(self, run_id: str = "test") -> str:
        return (self.tmp / "logs" / run_id / "summary.md").read_text(encoding="utf-8")

    def unknown(self, r: run.Runner, observed: str) -> dict:
        record = r.new_record({"id": "9.9.2"}, "field", "User principal name")
        record.update(outcome="unknown", observed=observed)
        return record

    def assert_no_leak(self, *texts: str) -> None:
        for text in texts:
            # The element's HTML is in the call log; in a first line its value is masked.
            for leak in (self.DOMAIN, self.OBJECT_ID, self.PASSWORD, self.GENERATED, "Call log", "locator resolved"):
                self.assertNotIn(leak, text)

    def test_an_observed_error_is_written_redacted_and_on_one_line(self) -> None:
        r = self.runner()
        r.write(self.unknown(r, self.RAW))
        self.assertEqual(json.loads(self.results_text().splitlines()[-1])["observed"], self.SHOWN)
        self.quietly(r.finish)
        self.assertIn(f"## unknown (1)\n- step 9.9.2 field **User principal name**: {self.SHOWN}\n", self.summary())
        out = io.StringIO()
        with redirect_stdout(out):
            r.ask_after_failure({"id": "9.9.2"})        # input closed: 'e'
        self.assertIn(f"  field 'User principal name': unknown: {self.SHOWN}\n", out.getvalue())
        self.assert_no_leak(self.results_text(), self.summary())

    def test_a_timeout_filling_a_password_leaks_neither_the_password_nor_the_html(self) -> None:
        item = {"kind": "field", "label": "Password", "value": self.PASSWORD, "line": 5}
        steps = dict(STEPS, steps=[dict(STEPS["steps"][0], items=[item])] + STEPS["steps"][1:])
        timeout = type("TimeoutError", (run.PlaywrightError,), {})
        # As Playwright 1.63 raises it for a fill() that never finds an editable element.
        raised = ('Locator.fill: Timeout 8000ms exceeded.\nCall log:\n'
                  '  - waiting for get_by_role("textbox", name="Password")\n'
                  f'    - locator resolved to <input id="p" type="password" value="{self.GENERATED}"/>\n'
                  f'    - fill("{self.PASSWORD}")\n  - attempting fill action\n'
                  '    2 × waiting for element to be visible, enabled and editable\n')
        # A first line that carries the typed value and the element itself.
        in_first_line = (f'Locator.fill: cannot type "{self.PASSWORD}" into '
                         f'<input type="password" value="{self.GENERATED}">\nCall log:\n  - fill("{self.PASSWORD}")\n')
        for run_id, message, shown in (
                ("timeout", raised, "TimeoutError: Locator.fill: Timeout 8000ms exceeded."),
                ("first", in_first_line,
                 'TimeoutError: Locator.fill: cannot type "[secret]" into <input type="password" value="[value]">')):
            with self.subTest(run_id=run_id):
                r = run.Runner(FakePage(), steps, self.recording, self.args(run_id=run_id), ask=Answers())
                field = ScreenNode(tag="input", fill_fail=timeout(message))
                with mock.patch.object(run, "all_frames", lambda page: [Screen(("textbox", "Password", field))]), \
                        mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                        mock.patch.object(run, "candidates_on_screen", return_value=[]):
                    record = self.quietly(lambda: r.act_on_label(steps["steps"][0], item, "Password", self.PASSWORD))
                r.write(record)
                self.quietly(r.finish)
                self.assertEqual(record["observed"], shown)
                self.assertIn(f"- step 9.9.1 field **Password**: {shown}\n", self.summary(run_id))
                self.assert_no_leak(self.results_text(run_id), self.summary(run_id))

    def test_a_proposed_edit_refuses_a_new_label_with_data_and_never_redacts_the_guides_text(self) -> None:
        (self.tmp / "guide.md").write_text("# Lab\n\n2. In the Contoso directory, click **+ New group**\n",
                                           encoding="utf-8")
        r = self.runner()
        edit = r.proposed_edit(3, "+ New group", "New group")
        # 'Contoso' is the tenant prefix, but here it is the guide's word: no '[yourtenant]' for it.
        self.assertEqual(edit, {"line": 3, "old": "2. In the Contoso directory, click **+ New group**",
                                "new": "2. In the Contoso directory, click **New group**"})
        # A new label that holds tenant or personal data once scrubbed is no edit at all (#211).
        for name in (f"New group {self.OBJECT_ID}", "Contoso Ltd", f"admin@{self.DOMAIN}", "someone@fabrikam.com",
                     "[tenantname] | Overview", "${SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL}"):
            with self.subTest(name=name):
                self.assertIsNone(r.proposed_edit(3, "+ New group", name))

    def test_the_blade_outline_ends_with_what_each_child_frame_gave(self) -> None:
        r = self.runner()
        frame = BladeStillLoadingTests.Frame
        main = frame('- heading "Policy | Assignments"\n')
        unread = frame(None, {"x": 265, "y": 0, "width": 1269, "height": 891})
        parked = frame("", {"x": -2000, "y": 0, "width": 800, "height": 891})
        main.url, unread.url, parked.url = ("https://portal.azure.com/", "https://reactblade.portal.azure.net/x?t=1",
                                            "https://portal.azure.com/frame")
        r.page.viewport_size = {"width": 1440, "height": 900}
        with mock.patch.object(run, "all_frames", lambda _page: [main, unread, parked]):
            self.quietly(lambda: r.save_blade_outline({"id": "9.9.1"}, {"line": 7}, "Missing", [("heading", "X")]))
        self.assertEqual((r.run_dir / "blade-9.9.1-7.aria.txt").read_text(encoding="utf-8"),
                         'heading "X"\n'
                         "# child frame 1: reactblade.portal.azure.net, in the window, snapshot unreadable\n"
                         "# child frame 2: portal.azure.com, outside the window, snapshot empty\n")

    def test_the_aria_files_mask_ids_and_secret_values_and_keep_every_line(self) -> None:
        r = self.runner()
        # As aria_snapshot() writes a text field: its value after the colon, an auto-generated
        # password's among them.
        tree = ('- listbox:\n  - option "malfurion.stormrage@contoso.onmicrosoft.com"\n'
                f'  - link "Group {self.OBJECT_ID}"\n  - textbox "Password": {self.GENERATED}\n'
                f'  - textbox "Client secret value" [disabled]: {self.PASSWORD}\n  - textbox "Name": bob')
        self.quietly(lambda: r.save_search_tree({"id": "9.9.1"}, tree))
        self.assertEqual((r.run_dir / "search-9.9.1.aria.txt").read_text(encoding="utf-8"),
                         '- listbox:\n  - option "malfurion.stormrage@[tenantdomain]"\n  - link "Group <id>"\n'
                         '  - textbox "Password": [secret]\n  - textbox "Client secret value" [disabled]: [secret]\n'
                         '  - textbox "Name": bob\n')
        outline = [("heading", f"Group {self.OBJECT_ID}"), ("textbox", "Password"), ("link", f"Users of {self.DOMAIN}")]
        self.quietly(lambda: r.save_blade_outline({"id": "9.9.1"}, {"line": 7}, "Missing", outline))
        self.assertEqual((r.run_dir / "blade-9.9.1-7.aria.txt").read_text(encoding="utf-8"),
                         'heading "Group <id>"\ntextbox "Password"\nlink "Users of [tenantdomain]"\n')

    def test_the_aria_files_mask_the_signed_in_account_and_credentials(self) -> None:
        r = self.runner()
        tree = ('- banner:\n  - button "Account manager for marcin.b@fabrikam.example"\n'
                '  - textbox "Primary connection string": DefaultEndpointsProtocol=https;AccountKey=abc==\n'
                '  - text: "SharedAccessKey=xyz="')
        self.quietly(lambda: r.save_search_tree({"id": "9.9.1"}, tree))
        self.assertEqual((r.run_dir / "search-9.9.1.aria.txt").read_text(encoding="utf-8"),
                         '- banner:\n  - button "Account manager for <email>"\n'
                         '  - textbox "Primary connection string": [secret]\n  - text: "SharedAccessKey=[secret]"\n')

    def test_a_search_tree_that_could_not_be_read_keeps_the_error_s_first_line(self) -> None:
        class Dropdown:
            def aria_snapshot(self, timeout=None) -> str:
                raise run.PlaywrightError('Locator.aria_snapshot: Timeout 2000ms exceeded.\nCall log:\n'
                                          '  - waiting for locator("#results")\n'
                                          '    - locator resolved to <div title="marcin.b@fabrikam.example">\n')

        tree = run.tree_of(Dropdown(), None)
        self.assertEqual(tree, f"# the search results: no snapshot ({run.PlaywrightError.__name__}: "
                               "Locator.aria_snapshot: Timeout 2000ms exceeded.)")

    def test_the_summary_scrubs_a_record_that_did_not_come_through_write(self) -> None:
        r = self.runner()
        r.records.append(self.unknown(r, self.RAW))        # as a future path that forgets write() would
        self.quietly(r.finish)
        self.assertIn(f"- step 9.9.2 field **User principal name**: {self.SHOWN}\n", self.summary())
        self.assert_no_leak(self.summary())

    def test_the_summary_names_the_run_folder_without_the_user_s_path(self) -> None:
        r = self.runner()                                   # its log folder is under repo_root
        self.quietly(r.finish)
        self.assertTrue(self.summary().endswith("\nScreenshots and results: logs/test\n"))
        elsewhere = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(elsewhere, ignore_errors=True))
        r = self.runner(log_dir=elsewhere / "logs")
        self.quietly(r.finish)
        summary = (elsewhere / "logs" / "test" / "summary.md").read_text(encoding="utf-8")
        self.assertTrue(summary.endswith("\nScreenshots and results: test\n"))
        self.assertNotIn(str(elsewhere), summary)

    def test_the_candidate_list_is_shown_scrubbed_and_picked_by_number(self) -> None:
        item = {"kind": "action", "labels": ["Owner"], "line": 3}
        step = {"id": "9.9.1", "title": "One", "items": [item], "images": []}
        (self.tmp / "guide.md").write_text("# Lab\n\n2. Click **Owner**\n", encoding="utf-8")
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers("2"))
        candidates = [run.Candidate("link", f"Group {self.OBJECT_ID}"),
                      run.Candidate("button", "Account manager for marcin.b@fabrikam.example"),
                      run.Candidate("link", f"malfurion@{self.DOMAIN}")]
        out = io.StringIO()
        with mock.patch.object(run, "find_exact", return_value=None), \
                mock.patch.object(run, "candidates_on_screen", return_value=candidates), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "find_by_name", return_value=FakeElement()) as find, redirect_stdout(out):
            record = r.act_on_label(step, item, "Owner")
        shown = out.getvalue()
        for line in ("Group <id>", "Account manager for <email>", "malfurion@[tenantdomain]"):
            self.assertIn(line, shown)
        self.assert_no_leak(shown)
        self.assertNotIn("fabrikam", shown)
        # The number picks the candidate the Portal shows, looked up by its name.
        self.assertEqual(record["outcome"], "drift")
        self.assertEqual(find.call_args.args[2], "Account manager for marcin.b@fabrikam.example")

    REASK = ("That text holds an id, an address or a secret, which the recording cannot keep; "
             "type a shorter text, or press Enter if it is not observable.")

    def check_result(self, *answers: str) -> tuple[run.Runner, dict, str, list[str]]:
        """check_result with `answers` at its prompt: the runner, the step's entry, what it
        printed, and every text it looked for on screen."""
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers(*answers))
        entry = r.step_entry({"id": "9.9.1"})
        looked_for: list[str] = []
        out = io.StringIO()
        with mock.patch.object(run, "text_on_screen", lambda page, text: looked_for.append(text) or True), \
                redirect_stdout(out):
            r.check_result({"id": "9.9.1", "expected": "The group shows"}, entry)
        return r, entry, out.getvalue(), looked_for

    def test_a_result_text_with_an_id_or_an_address_is_asked_again_and_never_stored(self) -> None:
        r, entry, out, looked_for = self.check_result(
            f"Group {self.OBJECT_ID} created", "Owner marcin.b@fabrikam.example",
            f"Owner malfurion.stormrage@{self.DOMAIN}")
        self.assertEqual(len(r.ask.prompts), 3)
        self.assertEqual(out.count(self.REASK), 2)
        # Tenant data is a token restore() gives back: the run looks for what is on screen.
        self.assertEqual(entry["result"], {"text": "Owner malfurion.stormrage@[tenantdomain]"})
        self.assertEqual(looked_for, [f"Owner malfurion.stormrage@{self.DOMAIN}"])
        saved = (self.tmp / "rec.json").read_text(encoding="utf-8")
        for kept_out in (self.OBJECT_ID, "fabrikam", "<id>", "<email>", "[secret]", self.DOMAIN):
            self.assertNotIn(kept_out, saved)

    def test_a_result_text_that_cannot_be_kept_then_enter_or_closed_input_stores_nothing(self) -> None:
        _, entry, out, looked_for = self.check_result(f"Group {self.OBJECT_ID} created", "")
        self.assertEqual((entry["result"], entry.get("asked"), looked_for), (None, ["result"], []))
        self.assertIn(self.REASK, out)
        self.recording["steps"]["9.9.1"].pop("asked")           # the same recording, not asked yet
        r, entry, _, looked_for = self.check_result(f"Group {self.OBJECT_ID} created")     # then EOF
        self.assertEqual((entry["result"], entry.get("asked"), looked_for), (None, None, []))   # asked next time
        self.assertEqual(len(r.ask.prompts), 2)

    def test_a_resumed_run_reloads_the_records_as_written_and_cleans_older_ones(self) -> None:
        r = self.runner(run_id="first")
        r.write(self.unknown(r, self.RAW))
        drift = r.new_record({"id": "9.9.2"}, "action", "+ New group")
        drift.update(outcome="drift", severity="cosmetic", observed="[tenantname] | Overview")
        r.write(drift)
        written = [json.loads(line) for line in self.results_text("first").splitlines()]
        # A line a run wrote before #212, as the first lab 1.1 run left it.
        with (self.tmp / "logs" / "first" / "results.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(self.unknown(r, self.RAW)) + "\n")
        state = {"runId": "first", "lab": LAB, "completed": [], "inFlight": None}
        resumed = self.runner(resume=True, state=state, run_id="second")
        self.assertEqual(resumed.records[:2], written)                     # not redacted twice
        self.assertEqual(resumed.records[2]["observed"], self.SHOWN)
        self.quietly(resumed.finish)
        summary = self.summary("first")
        again = self.runner(resume=True, state=state, run_id="third")
        self.assertEqual(again.records, resumed.records)
        self.quietly(again.finish)
        self.assertEqual(self.summary("first"), summary)
        self.assertIn("observed '[tenantname] | Overview'", summary)
        self.assert_no_leak(summary)


class ResumeViewTests(RunnerTestCase):
    """A resumed run's browser is new (#206): before the first step that runs, the Portal is brought
    to the view that step starts from, opened by the run when the recording keeps a view it can
    open, and named with the reason otherwise; and a step done by hand leaves a view too."""

    IN_FLIGHT = {"lab": LAB, "completed": ["9.9.1"], "inFlight": "9.9.2", "finished": False}

    def resume(self, answers, page=None, state=None) -> tuple[ScriptedRunner, str, int]:
        r = self.runner(answers=answers, resume=True, run_id="resume", page=page)
        out = io.StringIO()
        with redirect_stdout(out):
            code = r.run(dict(state or self.IN_FLIGHT))
        return r, out.getvalue(), code

    def test_the_y_answer_says_the_portal_is_brought_to_the_view_the_step_ended_on(self) -> None:
        line = next(text for text in run.Runner.RESUME_PROMPT.splitlines() if text.startswith("  y  "))
        self.assertIn("mark it done, then bring the Portal to the view it ended on", line)
        self.assertNotIn("leave the Portal", run.Runner.RESUME_PROMPT)

    def test_a_view_with_tenant_data_is_opened_restored_and_pinned_to_the_tenant(self) -> None:
        r = self.runner()
        self.assertEqual(r.view_address("https://portal.azure.com/#view/Domains/name/[tenantdomain]"),
                         f"https://portal.azure.com/#@{TENANT_ID}/view/Domains/name/contoso.onmicrosoft.com")

    def test_a_view_that_names_an_object_by_id_or_is_no_portal_view_is_never_opened(self) -> None:
        r = self.runner()
        for view in ("https://portal.azure.com/#view/GroupDetailsMenuBlade/~/Members/groupId/<id>",
                     "https://portal.azure.com/#view/Domains/name/[unknowntoken]",
                     "https://portal.azure.com/#view/Invite/${GUEST}",
                     "https://example.com/#view/One", "http://portal.azure.com/#view/One",
                     "https://portal.azure.com/other#view/One", "https://portal.azure.com/?x=1#view/One",
                     "https://portal.azure.com/#@evil.example/view/One", "https://portal.azure.com/"):
            with self.subTest(view=view):
                self.assertIsNone(r.view_address(view))

    def test_a_view_with_an_object_id_is_named_with_the_reason_and_waited_for(self) -> None:
        self.recording["steps"]["9.9.2"] = {"viewUrl": "https://portal.azure.com/#view/Group/groupId/<id>"}
        r, out, code = self.resume(["y", ""])
        self.assertEqual(code, 0)
        self.assertEqual(r.page.visited, [])
        self.assertIn("Starting at step 9.9.4 (Four). Bring the Portal to the view step 9.9.2 ended on, then "
                      "press Enter (the run cannot open it: it names an object by id, which the recording "
                      "leaves out):\n  https://portal.azure.com/#view/Group/groupId/<id>\n", out)
        self.assertEqual(r.ask.prompts[-1], "> ")
        self.assertEqual(r.ran, ["9.9.4", "9.9.5"])

    # Batch 6 (#614): runs 3 to 5 of step 1.3.9 met the Entra ID overview, the view of step 1.3.8
    # naming the subscription by id; the blade 1.3.9 starts on names none.
    def test_a_view_the_run_cannot_open_gives_way_to_the_blade_the_step_starts_on(self) -> None:
        blade = "Microsoft_Azure_Policy/PolicyMenuBlade.MenuView/~/Assignments"
        self.recording["steps"]["9.9.2"] = {"viewUrl": "https://portal.azure.com/#view/Group/groupId/<id>"}
        self.recording["steps"]["9.9.4"] = {"startBlade": blade}
        r, out, code = self.resume(["y", ""])
        self.assertEqual(code, 0)
        self.assertEqual(r.page.visited[0], f"https://portal.azure.com/#@{TENANT_ID}/view/{blade}")
        self.assertIn(f"Opened the blade step 9.9.4 starts on, as the view step 9.9.2 ended on cannot be "
                      f"opened (it names an object by id, which the recording leaves out):\n"
                      f"  https://portal.azure.com/#view/{blade}\nCheck the Portal shows it, then press Enter.", out)
        self.assertEqual(r.ask.prompts[-1], "> ")

    def test_a_step_without_a_view_is_named_and_waited_for(self) -> None:
        r, out, code = self.resume(["y", ""])          # 9.9.2 has no entry in the recording
        self.assertEqual(code, 0)
        self.assertEqual(r.page.visited, [])
        self.assertIn("No view is recorded for step 9.9.2, the step before it, so the run cannot open it: "
                      "bring the Portal to where step 9.9.2 ends in the guide, then press Enter.", out)
        self.assertEqual(r.ask.prompts[-1], "> ")

    def test_a_view_that_fails_to_open_is_named_with_the_error_and_waited_for(self) -> None:
        self.recording["steps"]["9.9.2"] = {"viewUrl": "https://portal.azure.com/#view/Two"}
        failing = FakePage(goto_fails=run.PlaywrightError(f"net::ERR_ABORTED at https://portal.azure.com/#@{TENANT_ID}/x\nlog"))
        r, out, code = self.resume(["y", ""], page=failing)
        self.assertEqual(code, 0)
        self.assertIn("Bring the Portal to the view step 9.9.2 ended on, then press Enter (the run cannot "
                      "open it: opening it failed: net::ERR_ABORTED at https://portal.azure.com/#@[tenantid]/x):\n"
                      "  https://portal.azure.com/#view/Two\n", out)
        self.assertNotIn(TENANT_ID, out)
        self.assertEqual(r.ran, ["9.9.4", "9.9.5"])

    def test_a_view_that_fails_to_open_is_named_with_the_error_scrubbed(self) -> None:
        # #212: the reason is scrubbed as a record is, ids and other addresses included.
        self.recording["steps"]["9.9.2"] = {"viewUrl": "https://portal.azure.com/#view/Two"}
        failing = FakePage(goto_fails=run.PlaywrightError(
            "Page.goto: net::ERR_ABORTED at https://portal.azure.com/#view/G/groupId/9f8e7d6c-5b4a-4c3d-8e2f-"
            "1a0b9c8d7e6f/owner/marcin.b@fabrikam.example\nCall log:\n  - navigating to \"https://x\"\n"))
        r, out, code = self.resume(["y", ""], page=failing)
        self.assertEqual(code, 0)
        self.assertIn("(the run cannot open it: opening it failed: Page.goto: net::ERR_ABORTED at "
                      "https://portal.azure.com/#view/G/groupId/<id>/owner/<email>):\n", out)
        for leak in ("9f8e7d6c", "fabrikam", "Call log"):
            self.assertNotIn(leak, out)

    def test_the_first_step_of_the_lab_needs_no_view_but_the_person_still_confirms(self) -> None:
        r, out, code = self.resume(["n", ""], state={"lab": LAB, "completed": [], "inFlight": "9.9.1"})
        self.assertEqual(code, 0)
        self.assertEqual(r.page.visited, [])
        self.assertIn("Starting at step 9.9.1 (One). No step of the lab comes before it, so it starts where a new run does", out)
        self.assertEqual(r.ran, ["9.9.1", "9.9.2", "9.9.4", "9.9.5"])

    def test_closed_input_at_the_view_prompt_changes_nothing(self) -> None:
        # The answer to 'did it finish?' is kept only once the Portal is on the next step's view.
        for answer in ("y", "s"):
            with self.subTest(answer=answer):
                r, _, code = self.resume([answer])
                self.assertEqual(code, run.NOT_STARTED)
                self.assertEqual((r.ran, r.records), ([], []))
                self.assertFalse((self.tmp / "state.json").exists())

    def test_nothing_is_brought_back_when_every_step_left_is_done(self) -> None:
        self.recording["steps"].update({"9.9.4": {"skip": "Optional"}, "9.9.5": {"skip": "Optional"}})
        r, _, code = self.resume(["y"])
        self.assertEqual(code, 0)
        self.assertEqual((r.page.visited, r.ask.prompts[1:]), ([], []))
        self.assertTrue(self.state()["finished"])

    def test_a_step_done_by_hand_records_the_view_it_ended_on(self) -> None:
        page = FakePage()
        page.url = f"https://portal.azure.com/#@{TENANT_ID}/view/Done/name/contoso.onmicrosoft.com?tab=1"
        r = self.runner(answers=["c"], failing={"9.9.2"}, page=page)
        self.assertEqual(self.quietly(r.run), 0)
        view = "https://portal.azure.com/#view/Done/name/[tenantdomain]"
        self.assertEqual(self.recording["steps"]["9.9.2"]["viewUrl"], view)
        saved = json.loads((self.tmp / "rec.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["steps"]["9.9.2"]["viewUrl"], view)
        # ... which the next resume opens for the step after it.
        r, out, _ = self.resume([""], state={"lab": LAB, "completed": ["9.9.1", "9.9.2"], "inFlight": None})
        self.assertEqual(r.page.visited, [f"https://portal.azure.com/#@{TENANT_ID}/view/Done/name/contoso.onmicrosoft.com"])
        self.assertNotIn("No view is recorded", out)

    def test_an_opened_view_says_the_blades_before_it_are_not_open(self) -> None:
        self.recording["steps"]["9.9.2"] = {"viewUrl": "https://portal.azure.com/#view/Two"}
        _, out, _ = self.resume(["y", ""])
        self.assertIn("The recording keeps no query string, and the blades the guide opened before it "
                      "are not open: if the step needs them, bring the Portal there by hand first.", out)

    def test_a_view_with_a_token_this_run_cannot_fill_in_names_the_token(self) -> None:
        for token in ("${SKYCRAFT_GUIDE_DRIFT_UNSET}", "[unknowntoken]"):
            with self.subTest(token=token):
                self.recording["steps"]["9.9.2"] = {"viewUrl": f"https://portal.azure.com/#view/Invite/{token}"}
                r, out, _ = self.resume(["y", ""])
                self.assertEqual(r.page.visited, [])
                self.assertIn(f"(the run cannot open it: it keeps {token}, which this run cannot fill in "
                              f"(is the environment variable set?))", out)

    def test_after_s_a_skipped_step_without_a_view_falls_back_to_the_view_it_started_from(self) -> None:
        r, out, code = self.resume(["s", ""])          # 9.9.2 failed before: no view of its own
        self.assertEqual(code, 0)
        self.assertEqual(r.page.visited, [f"https://portal.azure.com/#@{TENANT_ID}/view/One"])
        self.assertIn("Opened the view step 9.9.1 ended on:", out)
        self.assertEqual(r.ran, ["9.9.4", "9.9.5"])
        # A step finished with y that has no view is not passed over: it is named instead.
        r, out, _ = self.resume(["y", ""])
        self.assertEqual(r.page.visited, [])
        self.assertIn("No view is recorded for step 9.9.2", out)

    def test_a_step_done_by_hand_off_the_portal_leaves_the_recording_as_it_is(self) -> None:
        self.recording["steps"]["9.9.2"] = {"viewUrl": "https://portal.azure.com/#view/Two"}
        page = FakePage()
        page.url = "https://login.microsoftonline.com/common/oauth2/authorize#x"
        r = self.runner(answers=["c"], failing={"9.9.2"}, page=page)
        self.quietly(r.run)
        self.assertEqual(self.recording["steps"]["9.9.2"]["viewUrl"], "https://portal.azure.com/#view/Two")

    def test_a_step_done_by_hand_on_a_view_with_personal_data_records_none(self) -> None:
        self.recording["steps"]["9.9.2"] = {"viewUrl": "https://portal.azure.com/#view/Two"}
        page = FakePage()
        page.url = f"https://portal.azure.com/#@{TENANT_ID}/view/User/upn/someone%40example.com"
        r = self.runner(answers=["c"], failing={"9.9.2"}, page=page)
        self.quietly(r.run)
        self.assertIsNone(self.recording["steps"]["9.9.2"]["viewUrl"])
        saved = (self.tmp / "rec.json").read_text(encoding="utf-8")
        self.assertNotIn("example.com", saved)

    def test_a_step_done_by_hand_in_a_closed_window_records_no_view(self) -> None:
        r = self.runner(answers=["c"], failing={"9.9.2"}, page=FakePage(closed=True))
        self.quietly(r.run)
        self.assertNotIn("viewUrl", self.recording["steps"].get("9.9.2", {}))


class RecordedSkipTests(RunnerTestCase):
    """A step entry with '"skip": "<reason>"' (#200): never performed, listed with its reason,
    passed over on resume, and no cause of anything for the steps after it."""

    REASON = "Optional: creates a CNAME record no later step uses"

    def skip(self, *step_ids: str, **extra) -> None:
        for step_id in step_ids:
            self.recording["steps"].setdefault(step_id, {}).update(skip=self.REASON, **extra)

    def test_a_skipped_step_is_not_performed_and_the_summary_gives_the_reason(self) -> None:
        self.skip("9.9.2")
        r = self.runner()
        self.assertEqual(self.quietly(r.run), 0)        # a skip is no finding
        self.assertEqual(r.ran, ["9.9.1", "9.9.4", "9.9.5"])
        self.assertEqual(r.ask.prompts, [])
        self.assertEqual(self.state()["completed"], ["9.9.1", "9.9.2", "9.9.4", "9.9.5"])
        self.assertTrue(self.state()["finished"])
        skipped = [(x["step"], x["skippedBecause"], x["observed"], x["category"])
                   for x in r.records if x["outcome"] == "skipped"]
        self.assertEqual(skipped, [("9.9.2", "9.9.2", self.REASON, run.RECORDED_SKIP)])
        self.assertEqual([x["step"] for x in r.records], ["9.9.2"])     # no screenshot, no other record
        summary = (r.run_dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn(f"## skipped (1)\n- step 9.9.2 skipped by the recording: {self.REASON}\n", summary)

    def test_a_skipped_step_never_touches_the_page(self) -> None:
        # The plain Runner on no page at all: performing any step would raise AttributeError.
        self.skip("9.9.1", "9.9.2", "9.9.4", "9.9.5")
        r = run.Runner(None, STEPS, self.recording, self.args(), ask=Answers())
        self.assertEqual(self.quietly(r.run), 0)
        self.assertEqual([x["step"] for x in r.records if x["outcome"] == "skipped"],
                         ["9.9.1", "9.9.2", "9.9.4", "9.9.5"])

    def test_the_skip_wins_over_the_rest_of_the_entry_which_is_kept_as_it_is(self) -> None:
        self.skip("9.9.2", valueOverrides={"Name": "x"}, viewUrl="https://portal.azure.com/#view/Two",
                  result={"text": "Created"}, labels={"Save": {"decision": "use", "role": "button", "name": "Save"}})
        kept = json.loads(json.dumps(self.recording["steps"]["9.9.2"]))
        r = self.runner()
        self.assertEqual(self.quietly(r.run), 0)
        self.assertEqual(r.ran, ["9.9.1", "9.9.4", "9.9.5"])
        self.assertEqual(self.recording["steps"]["9.9.2"], kept)

    def test_the_steps_after_a_skip_run_and_fail_as_usual(self) -> None:
        self.skip("9.9.2")
        r = self.runner(answers=["e"], failing={"9.9.4"})
        self.assertEqual(self.quietly(r.run), 0)
        self.assertEqual(r.ran, ["9.9.1", "9.9.4"])
        self.assertEqual([(x["step"], x["skippedBecause"]) for x in r.records if x["outcome"] == "skipped"],
                         [("9.9.2", "9.9.2"), ("9.9.5", "9.9.4")])

    def test_after_an_ended_lab_a_skipped_step_keeps_the_recording_s_reason(self) -> None:
        self.skip("9.9.5")
        r = self.runner(answers=["e"], failing={"9.9.2"})
        self.assertEqual(self.quietly(r.run), 0)
        summary = (r.run_dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn("## skipped (2)\n- step 9.9.4 because step 9.9.2 failed\n"
                      f"- step 9.9.5 skipped by the recording: {self.REASON}\n", summary)
        self.assertEqual(self.state()["inFlight"], "9.9.2")

    def test_resume_passes_over_a_skipped_step_and_shows_the_view_before_it(self) -> None:
        self.skip("9.9.2", viewUrl="https://portal.azure.com/#view/Two")    # a skip's own view is not read
        portal = [s for s in STEPS["steps"] if s["portal"]]
        r = self.runner()
        self.assertEqual(r.start_view(portal, 2), ("9.9.1", "https://portal.azure.com/#view/One"))  # 9.9.4: past 9.9.2
        self.skip("9.9.1")
        self.assertEqual(r.start_view(portal, 2), (None, None))
        del self.recording["steps"]["9.9.1"]["skip"]
        state = {"lab": LAB, "completed": ["9.9.1", "9.9.2"], "inFlight": "9.9.4", "finished": False}
        r = self.runner(answers=["n", ""], resume=True, run_id="resume")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(r.run(state), 0)
        self.assertIn("https://portal.azure.com/#view/One", out.getvalue())
        self.assertEqual(r.page.visited, [f"https://portal.azure.com/#@{TENANT_ID}/view/One"])
        self.assertEqual(r.ran, ["9.9.4", "9.9.5"])

    def test_a_step_the_recording_newly_skips_is_skipped_on_resume(self) -> None:
        # Not completed in the stopped part, and skipped in the recording since: not performed.
        self.skip("9.9.4")
        state = {"lab": LAB, "completed": ["9.9.1"], "inFlight": None, "finished": False}
        r = self.runner(answers=[""], resume=True, run_id="resume")
        self.assertEqual(self.quietly(lambda: r.run(state)), 0)
        self.assertEqual(r.ran, ["9.9.2", "9.9.5"])
        self.assertEqual(self.state()["completed"], ["9.9.1", "9.9.2", "9.9.4", "9.9.5"])

    def test_a_step_in_flight_and_skipped_since_is_not_asked_about_and_its_findings_are_dropped(self) -> None:
        # The step failed, the person stopped (q), added a skip to the recording and resumed.
        first = self.runner(answers=["q"], unknown={"9.9.2"}, run_id="first")
        self.assertEqual(self.quietly(first.run), run.ABORTED)
        state = run.load_state(self.tmp / "state.json", LAB)
        self.assertEqual(state["inFlight"], "9.9.2")
        self.skip("9.9.2")
        r = self.runner(answers=[""], resume=True, run_id="second", state=state)
        self.assertEqual(self.quietly(lambda: r.run(state)), 0)     # the stopped attempt's unknown is gone
        self.assertEqual(r.ask.prompts, ["> "])                     # the view, not 'did it finish?'
        self.assertEqual(r.ran, ["9.9.4", "9.9.5"])
        self.assertEqual([(x["step"], x["outcome"], x["category"]) for x in r.records if x["step"] == "9.9.2"],
                         [("9.9.2", "skipped", run.RECORDED_SKIP)])
        summary = (self.tmp / "logs" / "first" / "summary.md").read_text(encoding="utf-8")
        self.assertIn("## unknown (0)", summary)
        self.assertIn(f"## skipped (1)\n- step 9.9.2 skipped by the recording: {self.REASON}\n", summary)
        self.assertEqual(self.state()["completed"], ["9.9.1", "9.9.2", "9.9.4", "9.9.5"])

    def test_a_step_in_flight_and_skipped_since_stays_dropped_after_a_second_resume(self) -> None:
        # As above, but a later step fails and the run is stopped and resumed again (#222): the
        # dropped attempt is behind a marker in results.jsonl, so it is not counted again.
        first = self.runner(answers=["q"], unknown={"9.9.2"}, run_id="first")
        self.quietly(first.run)
        state = run.load_state(self.tmp / "state.json", LAB)
        self.skip("9.9.2")
        second = self.runner(answers=["", "q"], unknown={"9.9.4"}, resume=True, run_id="second", state=state)
        self.assertEqual(self.quietly(lambda: second.run(state)), run.ABORTED)
        state = run.load_state(self.tmp / "state.json", LAB)
        self.assertEqual(state["inFlight"], "9.9.4")
        third = self.runner(answers=["y", ""], resume=True, run_id="third", state=state)
        self.assertEqual(self.quietly(lambda: third.run(state)), 1)
        summary = (self.tmp / "logs" / "first" / "summary.md").read_text(encoding="utf-8")
        self.assertIn("## unknown (1)\n- step 9.9.4 ", summary)
        self.assertIn(f"## skipped (1)\n- step 9.9.2 skipped by the recording: {self.REASON}\n", summary)

    def resume_on_file(self, *records: tuple[str, str, dict]) -> tuple[int, str]:
        """A resume of run 'hand' whose results.jsonl holds `records` (step, kind, fields), with
        9.9.1 and 9.9.2 completed, 9.9.4 in flight (answered y) and 9.9.2 skipped in the recording.
        Returns the exit code and the summary."""
        maker = self.runner()
        lines = []
        for step, kind, fields in records:
            record = maker.new_record({"id": step}, kind, "Missing button" if kind == "action" else None)
            record.update(fields)
            lines.append(json.dumps(record) + "\n")
        folder = self.tmp / "logs" / "hand"
        folder.mkdir(parents=True)
        (folder / "results.jsonl").write_text("".join(lines), encoding="utf-8")
        self.skip("9.9.2")
        state = {"runId": "hand", "lab": LAB, "completed": ["9.9.1", "9.9.2"], "inFlight": "9.9.4"}
        r = self.runner(answers=["y", ""], resume=True, run_id="hand", state=state)
        code = self.quietly(lambda: r.run(state))
        return code, (folder / "summary.md").read_text(encoding="utf-8")

    def test_a_completed_step_with_a_finding_beside_its_recorded_skip_counts_none(self) -> None:
        # Only a step whose records are all recorded skips is left as it is: an unknown beside one
        # is dropped, and the step listed once.
        code, summary = self.resume_on_file(
            ("9.9.1", "action", {"outcome": "match"}),
            ("9.9.2", "action", {"outcome": "unknown", "observed": "not found"}),
            ("9.9.2", "action", {"outcome": "skipped", "skippedBecause": "9.9.2", "observed": self.REASON,
                                 "category": run.RECORDED_SKIP}))
        self.assertEqual(code, 0)
        self.assertIn("## unknown (0)\n", summary)
        self.assertIn(f"## skipped (1)\n- step 9.9.2 skipped by the recording: {self.REASON}\n", summary)

    def test_a_completed_step_without_records_is_still_listed_as_skipped_by_the_recording(self) -> None:
        # Its last line is a marker, so a resume loads no record of it; the skip still lists it.
        code, summary = self.resume_on_file(
            ("9.9.1", "action", {"outcome": "match"}),
            ("9.9.2", "action", {"outcome": "unknown", "observed": "not found"}),
            ("9.9.2", "redo", {"screenshot": None}))
        self.assertEqual(code, 0)
        self.assertIn("## unknown (0)\n", summary)
        self.assertIn(f"## skipped (1)\n- step 9.9.2 skipped by the recording: {self.REASON}\n", summary)

    def test_a_completed_step_skipped_since_drops_its_findings_once(self) -> None:
        # 9.9.2 fails and is done by hand (c), 9.9.4 fails (q); the recording then skips 9.9.2.
        # The skip wins: 9.9.2's unknown is dropped behind a marker, and the step is listed as
        # skipped by the recording, once, however often the run is resumed after that.
        first = self.runner(answers=["c", "q"], unknown={"9.9.2", "9.9.4"}, run_id="first")
        self.quietly(first.run)
        state = run.load_state(self.tmp / "state.json", LAB)
        self.assertEqual((state["completed"], state["inFlight"]), (["9.9.1", "9.9.2"], "9.9.4"))
        self.skip("9.9.2")
        second = self.runner(answers=["y", "", "q"], unknown={"9.9.5"}, resume=True, run_id="second", state=state)
        self.assertEqual(self.quietly(lambda: second.run(state)), run.ABORTED)
        self.assertEqual([(x["step"], x["outcome"]) for x in second.records if x["outcome"] != "match"],
                         [("9.9.4", "unknown"), ("9.9.2", "skipped"), ("9.9.5", "unknown")])
        state = run.load_state(self.tmp / "state.json", LAB)
        third = self.runner(answers=["y", ""], resume=True, run_id="third", state=state)
        self.assertEqual(self.quietly(lambda: third.run(state)), 2)
        summary = (self.tmp / "logs" / "first" / "summary.md").read_text(encoding="utf-8")
        self.assertIn("## unknown (2)\n- step 9.9.4 ", summary)
        self.assertNotIn("- step 9.9.2 action", summary)
        self.assertIn("## done by hand (0)", summary)
        self.assertIn(f"## skipped (1)\n- step 9.9.2 skipped by the recording: {self.REASON}\n", summary)
        lines = [json.loads(x) for x in (self.tmp / "logs" / "first" / "results.jsonl").read_text(
            encoding="utf-8").splitlines()]
        self.assertEqual([(x["kind"], x["outcome"]) for x in lines if x["step"] == "9.9.2"],
                         [("action", "unknown"), ("action", "match"), ("redo", None), ("action", "skipped")])

    def test_starting_at_a_skipped_step_names_the_first_step_that_runs(self) -> None:
        self.skip("9.9.2")
        r = self.runner(answers=[""], from_step="9.9.2")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(r.run(), 0)
        self.assertIn("Starting at step 9.9.4 (Four) (the recording skips step 9.9.2). Opened the view "
                      "step 9.9.1 ended on:\n  https://portal.azure.com/#view/One\n", out.getvalue())
        self.assertEqual(r.page.visited, [f"https://portal.azure.com/#@{TENANT_ID}/view/One"])
        self.assertEqual(r.ran, ["9.9.4", "9.9.5"])
        self.skip("9.9.4", "9.9.5")                                  # nothing left to run: no view to ask for
        r = self.runner(from_step="9.9.2", run_id="all-skipped")
        self.assertEqual(self.quietly(r.run), 0)
        self.assertEqual((r.ran, r.ask.prompts), ([], []))

    def test_a_skip_after_an_ended_lab_keeps_the_failed_step_in_flight(self) -> None:
        self.skip("9.9.5")
        r = self.runner(answers=["e"], failing={"9.9.2"})
        saved: list[tuple[list[str], str | None]] = []
        save_state = r.save_state
        r.save_state = lambda completed, in_flight, finished=False: (
            saved.append((list(completed), in_flight)), save_state(completed, in_flight, finished))
        self.quietly(r.run)
        self.assertEqual(saved[-2:], [(["9.9.1", "9.9.5"], "9.9.2"), (["9.9.1", "9.9.5"], "9.9.2")])

    def test_main_refuses_a_malformed_skip_before_the_browser_opens(self) -> None:
        (self.tmp / "steps.json").write_text(json.dumps(STEPS), encoding="utf-8")
        argv = ["--steps", str(self.tmp / "steps.json"), "--recording", str(self.tmp / "rec.json"),
                "--log-dir", str(self.tmp / "logs"), "--run-id", "x", "--tenant-id", "t", "--tenant-domain", "d",
                "--state", str(self.tmp / "state.json"), "--auth-state", str(self.tmp / "auth.json")]

        class Console(io.StringIO):
            def reconfigure(self, **kwargs) -> None:
                pass

        for value in ("", "   ", None, True):
            with self.subTest(value=value):
                self.recording["steps"]["9.9.2"] = {"skip": value}
                (self.tmp / "rec.json").write_text(json.dumps(self.recording), encoding="utf-8")
                out = Console()
                with mock.patch.object(run, "sync_playwright") as playwright, redirect_stdout(out):
                    self.assertEqual(run.main(argv), run.NOT_STARTED)
                playwright.assert_not_called()
                self.assertIn("The recording cannot be used: step 9.9.2: 'skip' must be", out.getvalue())


class RunFolderTests(RunnerTestCase):
    """A run without --resume never appends to a results.jsonl another run left in its folder: it
    refuses to start (254) before the browser opens, and the file stays as it was."""

    class Console(io.StringIO):
        def reconfigure(self, **kwargs) -> None:
            pass

    def main(self, *extra: str) -> tuple[int, str, mock.MagicMock]:
        (self.tmp / "steps.json").write_text(json.dumps(STEPS), encoding="utf-8")
        argv = ["--steps", str(self.tmp / "steps.json"), "--recording", str(self.tmp / "rec.json"),
                "--log-dir", str(self.tmp / "logs"), "--run-id", "x", "--tenant-id", "t", "--tenant-domain", "d",
                "--state", str(self.tmp / "state.json"), "--auth-state", str(self.tmp / "auth.json"), *extra]
        out = self.Console()
        with mock.patch.object(run, "sync_playwright") as playwright, redirect_stdout(out), \
                mock.patch.object(run, "open_portal", side_effect=OSError("the browser opened")):
            code = run.main(argv)
        return code, out.getvalue(), playwright

    def test_a_new_run_in_a_folder_with_results_refuses_to_start(self) -> None:
        folder = self.tmp / "logs" / "x"
        folder.mkdir(parents=True)
        (folder / "steps.json").write_text("{}", encoding="utf-8")      # the entry point writes it first
        code, out, playwright = self.main()
        self.assertIn("Could not open the Portal", out)                 # no results.jsonl yet: it starts
        (folder / "results.jsonl").write_text('{"step": "9.9.1"}\n', encoding="utf-8")
        for extra in ((), ("--from-step", "9.9.4")):
            with self.subTest(extra=extra):
                code, out, playwright = self.main(*extra)
                self.assertEqual(code, run.NOT_STARTED)
                playwright.assert_not_called()
                self.assertIn("already holds results.jsonl", out)
                self.assertIn("--resume", out)
                self.assertIn("another --run-id", out)
                self.assertEqual((folder / "results.jsonl").read_text(encoding="utf-8"), '{"step": "9.9.1"}\n')


class SubscriptionNameTests(RunnerTestCase):
    """A guide label holding '[yoursubscription]' (1.3.18 item 2, #342) is found, and the person's
    pick of it redacted, only by the run's subscription name: without one (run.py run directly, or
    an empty Az context name) the run refuses to start (254) before the browser opens, rather than
    ask and write the literal name into the public recording."""

    Console = RunFolderTests.Console

    def setUp(self) -> None:
        super().setUp()
        steps = json.loads(json.dumps(STEPS))
        steps["steps"][3]["items"] = [{"kind": "navigation", "labels": ["Subscriptions", "[yoursubscription]"],
                                       "line": 7}]
        self.steps = steps

    def main(self, *extra: str) -> tuple[int, str, mock.MagicMock]:
        (self.tmp / "steps.json").write_text(json.dumps(self.steps), encoding="utf-8")
        argv = ["--steps", str(self.tmp / "steps.json"), "--recording", str(self.tmp / "rec.json"),
                "--log-dir", str(self.tmp / "logs"), "--run-id", "x", "--tenant-id", "t", "--tenant-domain", "d",
                "--state", str(self.tmp / "state.json"), "--auth-state", str(self.tmp / "auth.json"), *extra]
        out = self.Console()
        with mock.patch.object(run, "sync_playwright") as playwright, redirect_stdout(out), \
                mock.patch.object(run, "open_portal", side_effect=OSError("the browser opened")):
            code = run.main(argv)
        return code, out.getvalue(), playwright

    def test_a_label_naming_the_subscription_without_its_name_refuses_to_start(self) -> None:
        for extra in ((), ("--subscription-name", "   "), ("--subscription-name", "Dev")):
            with self.subTest(extra=extra):
                code, out, playwright = self.main(*extra)
                self.assertEqual(code, run.NOT_STARTED)
                playwright.assert_not_called()
                self.assertIn("step 9.9.4", out)
                self.assertIn("[yoursubscription]", out)
                self.assertIn("--subscription-name", out)
                self.assertFalse((self.tmp / "logs" / "x" / "results.jsonl").exists())

    def test_with_the_subscription_name_it_starts(self) -> None:
        code, out, _ = self.main("--subscription-name", "Example Subscription")
        self.assertIn("Could not open the Portal", out)                 # past every refusal

    def test_steps_without_the_token_need_no_name(self) -> None:
        self.steps = STEPS
        code, out, _ = self.main()
        self.assertIn("Could not open the Portal", out)


class AccountNameTests(SubscriptionNameTests):
    """The same for '[youraccount]' (4.4.7, #745): without the signed-in account's display name
    in SKYCRAFT_GUIDE_DRIFT_ACCOUNT, at least Redactor.PREFIX_MIN characters, the run refuses to
    start before the browser opens, and never prints the variable's value."""

    def setUp(self) -> None:
        super().setUp()
        self.steps["steps"][3]["items"] = [{"kind": "search", "labels": ["[youraccount]"], "scope": "blade",
                                            "line": 7}]

    def test_a_label_naming_the_account_without_its_name_refuses_to_start(self) -> None:
        for env in ({}, {run.ACCOUNT_ENV: "   "}, {run.ACCOUNT_ENV: "Al"}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env):
                if not env:
                    os.environ.pop(run.ACCOUNT_ENV, None)      # restored when the patch ends
                code, out, playwright = self.main("--subscription-name", "Example Subscription")
                self.assertEqual(code, run.NOT_STARTED)
                playwright.assert_not_called()
                self.assertIn("step 9.9.4", out)
                self.assertIn(run.ACCOUNT_ENV, out)

    def test_with_the_account_name_it_starts_and_the_name_is_not_printed(self) -> None:
        with mock.patch.dict(os.environ, {run.ACCOUNT_ENV: "Zara Testname"}):
            code, out, _ = self.main()
        self.assertIn("Could not open the Portal", out)
        self.assertNotIn("Zara", out)

    test_a_label_naming_the_subscription_without_its_name_refuses_to_start = None
    test_with_the_subscription_name_it_starts = None
    test_steps_without_the_token_need_no_name = None


class GuardAndLookupTests(RunnerTestCase):
    def test_tree_text_reads_text_and_text_boxes_but_never_link_targets(self) -> None:
        snapshot = ('- link "Switch directory":\n'
                    '  - /url: "#@0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d/view/Overview"\n'
                    '- text: Tenant ID\n'
                    '- textbox "Tenant ID" [disabled]: 11111111-2222-3333-4444-555555555555\n'
                    '- textbox "Primary domain": "Contoso.onmicrosoft.com"\n')
        tree = run.tree_text(snapshot)
        self.assertNotIn("0a1b2c3d", tree)
        self.assertIn("11111111-2222-3333-4444-555555555555", tree)
        self.assertIn("contoso.onmicrosoft.com", tree)
        self.assertIn("tenant id", tree)

    def guard(self, visible_text: str, snapshot: str) -> str | None:
        """guard_tenant on a page whose visible text is `visible_text` and whose one frame has
        the accessibility snapshot `snapshot`; the clock runs out after the first look."""
        class Frame:
            def locator(self, selector):
                return self

            def aria_snapshot(self, timeout=None) -> str:
                return snapshot

        class Page:
            def wait_for_timeout(self, ms) -> None:
                pass

        clock = iter(range(0, 1000, 11))
        with mock.patch.object(run.time, "monotonic", lambda: next(clock)), \
                mock.patch.object(run, "all_frames", lambda page: [Frame()]), \
                mock.patch.object(run, "text_on_screen", lambda page, text: text.lower() in visible_text.lower()):
            return run.guard_tenant(Page(), "contoso.onmicrosoft.com", "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d")

    def test_the_tenant_guard_accepts_the_tenant_id_as_text_or_text_box_value(self) -> None:
        self.assertIsNone(self.guard("Tenant ID 0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d", ""))
        self.assertIsNone(self.guard("Tenant ID", '- textbox "Tenant ID": 0A1B2C3D-4E5F-4A6B-8C7D-9E0F1A2B3C4D'))

    def test_the_tenant_guard_never_accepts_the_domain(self) -> None:
        # The header shows the signed-in account, home domain included, in whatever directory.
        failure = self.guard("admin@contoso.onmicrosoft.com Tenant ID 11111111-2222-3333-4444-555555555555",
                             "- text: admin@contoso.onmicrosoft.com\n"
                             '- textbox "Primary domain": contoso.onmicrosoft.com')
        self.assertIn("does not show tenant ID 0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d", failure)

    def test_destructive_words_anywhere_in_the_name(self) -> None:
        for name in ("Delete", "Delete group", "Bulk delete", "Reset password", "Block sign in", "Purge",
                     "Sign out", "Remove member"):
            with self.subTest(name=name):
                self.assertIsNotNone(run.DESTRUCTIVE.search(name))
        for name in ("Deleted users", "New group", "Blocked", "Signed out", "Removal policy"):
            with self.subTest(name=name):
                self.assertIsNone(run.DESTRUCTIVE.search(name))

    def test_an_element_that_cannot_be_inspected_still_counts(self) -> None:
        class Element:
            def __init__(self, fails: bool) -> None:
                self.fails = fails

            def is_visible(self) -> bool:
                if self.fails:
                    raise run.PlaywrightError("element went away")
                return True

            def bounding_box(self, timeout=None) -> dict:
                return {"x": 10, "y": 5000, "width": 50, "height": 20}

        class Locator:
            items = [Element(False), Element(True)]

            def count(self) -> int:
                return len(self.items)

            def nth(self, index: int):
                return self.items[index]

        self.assertEqual(len(run.visible_in(Locator(), {"width": 1440, "height": 900})), 2)

    def test_same_after_restore(self) -> None:
        r = self.runner()
        tenant = run.Candidate("link", "[yourtenant] Ltd")
        self.assertIs(r.same_after_restore([run.Candidate("button", "New group"), tenant], "Contoso Ltd"), tenant)
        upn = run.Candidate("cell", "khadgar.archmage@[tenantdomain]")
        self.assertIs(r.same_after_restore([upn], "khadgar.archmage@[yourtenant].onmicrosoft.com"), upn)
        self.assertIsNone(r.same_after_restore([run.Candidate("button", "New Group")], "New group"))   # plain case
        self.assertIsNone(r.same_after_restore([tenant, run.Candidate("cell", "[yourtenant] Ltd")], "Contoso Ltd"))
        self.assertIsNone(r.same_after_restore([run.Candidate("link", "[yourtenant] Ltd", count=2)], "Contoso Ltd"))

    def test_wait_for_sign_in_says_it_is_still_waiting_every_minute(self) -> None:
        class Page:
            url = "https://login.microsoftonline.com/common/oauth2"
            waits = 0

            def wait_for_timeout(self, ms) -> None:
                self.waits += 1
                if self.waits == 4:
                    self.url = "https://portal.azure.com/#view/Microsoft_AAD_IAM/ActiveDirectoryMenuBlade/~/Overview"

        clock = iter(range(0, 10_000, 31))                  # 31 s pass between every look at the clock
        said: list[str] = []
        with mock.patch.object(run.time, "monotonic", lambda: next(clock)), \
                mock.patch.object(run, "visible_across_frames", lambda page, make, anywhere=False: ["Tenant ID"]
                                  if page.url.startswith(run.PORTAL) else []):
            run.wait_for_sign_in(Page(), "t", say=said.append)
        self.assertEqual(sum("Still waiting" in line for line in said), 2)


def snapshot_line(role: str, name: str, flags: str = "") -> str:
    """One line of Playwright's aria_snapshot() for an element: the name JSON-escaped in double
    quotes, and the whole key single-quoted, a quote inside it doubled, when YAML needs it, as for
    a ': ' in the name (Playwright's yamlEscapeKeyIfNeeded, for the cases these tests use)."""
    key = f"{role} {json.dumps(name, ensure_ascii=False)}" + (f" {flags}" if flags else "")
    if re.search(r":(\s|$)|\s#|[{}`]", key):
        key = "'" + key.replace("'", "''") + "'"
    return f"- {key}"


class SnapshotKeyTests(unittest.TestCase):
    """snapshot_key: the role and name of one line of an accessibility snapshot, in the form
    Playwright writes it: a YAML key, single-quoted when it holds ': ' or the like (#294)."""

    STANDARD = "Standard: Recommended for most scenarios (general-purpose v2 account)"

    def test_a_quoted_key_gives_its_role_and_name(self) -> None:
        line = "- 'radio \"Standard: Recommended for most scenarios (general-purpose v2 account)\" [checked]'"
        self.assertEqual(snapshot_line("radio", self.STANDARD, "[checked]"), line)     # the fake writes it so
        self.assertEqual(run.snapshot_key(line), ("radio", self.STANDARD))
        self.assertEqual(run.snapshot_key("  - 'radio \"A: b\"':"), ("radio", "A: b"))   # with children

    def test_a_doubled_quote_and_an_escaped_quote_are_undone(self) -> None:
        for name in ("Don't: stop", 'Say "hi": now', "Back\\slash: x", "It's \"quoted\""):
            with self.subTest(name=name):
                self.assertEqual(run.snapshot_key(snapshot_line("button", name)), ("button", name))
        self.assertEqual(run.snapshot_key("- 'button \"Don''t: stop\"'"), ("button", "Don't: stop"))
        self.assertEqual(run.snapshot_key('- button "Say \\"hi\\""'), ("button", 'Say "hi"'))

    def test_a_plain_key_a_text_line_and_other_lines(self) -> None:
        self.assertEqual(run.snapshot_key('- heading "Basics" [level=2]'), ("heading", "Basics"))
        self.assertEqual(run.snapshot_key("- banner:"), ("banner", ""))
        self.assertEqual(run.snapshot_key("- text: Owners"), ("text", ""))
        self.assertEqual(run.snapshot_key("- 'text: Owners: all'"), ("text", ""))
        for line in ('  - /url: "#x"', "", "  plain", "- 'unterminated"):
            with self.subTest(line=line):
                self.assertIsNone(run.snapshot_key(line))

    def test_accessible_name_and_aria_lines_read_quoted_keys(self) -> None:
        self.assertEqual(run.accessible_name(ScreenNode(tree=snapshot_line("radio", self.STANDARD, "[checked]"))),
                         self.STANDARD)
        tree = "\n".join([snapshot_line("radio", self.STANDARD), snapshot_line("radio", "Premium"),
                          snapshot_line("button", "Don't: stop"), snapshot_line("button", 'Say "hi"'),
                          snapshot_line("radio", "Premium"), "- text: x", "- button"])
        with mock.patch.object(run, "all_frames", lambda page: [Screen(tree=tree)]):
            lines = run.aria_lines(FakePage())
        self.assertEqual(lines, [("radio", self.STANDARD, 1, False, False), ("radio", "Premium", 2, False, False),
                                 ("button", "Don't: stop", 1, False, False),
                                 ("button", 'Say "hi"', 1, False, False)])   # no unnamed button

    def test_aria_lines_mark_an_element_inside_a_list_row_but_not_in_a_column_header(self) -> None:
        # #317: a row's link or check box is named after the row's data (example data: the lab's
        # fictional users); a column header's sort button and select-all box are the Portal's labels.
        tree = "\n".join([
            '- button "Add"',
            '- grid "Users":',
            '  - rowgroup:',
            '    - row "Select all Name":',
            '      - columnheader "Select all":',
            '        - checkbox "Select all"',
            '      - columnheader "Name":',
            '        - button "Name"',
            '  - rowgroup:',
            '    - row "Select row Illidan Stormrage Illidan Stormrage":',
            '      - gridcell "Select row Illidan Stormrage":',
            '        - checkbox "Select row Illidan Stormrage"',
            '      - gridcell "Illidan Stormrage":',
            '        - link "Illidan Stormrage":',
            '          - /url: "#x"',
            '    - row "Khadgar Archmage":',
            '      - checkbox "Khadgar Archmage"',
            '      - button "Add"',
            '- link "Illidan Stormrage"',      # also outside a row: the name still counts as a row's
            '- tab "Members"',
        ])
        with mock.patch.object(run, "all_frames", lambda page: [Screen(tree=tree)]):
            lines = run.aria_lines(FakePage())
            candidates = run.candidates_on_screen(FakePage())
        # in_entry, then names_entry, which is looked for only outside an entry: in one, the name
        # is the entry's data already.
        self.assertEqual(lines, [("button", "Add", 2, True, False), ("checkbox", "Select all", 1, False, False),
                                 ("button", "Name", 1, False, False),
                                 ("checkbox", "Select row Illidan Stormrage", 1, True, False),
                                 ("link", "Illidan Stormrage", 2, True, False),
                                 ("checkbox", "Khadgar Archmage", 1, True, False),
                                 ("tab", "Members", 1, False, False)])
        self.assertEqual([(c.in_entry, c.names_entry) for c in candidates], [line[3:] for line in lines])

    def flags(self, *trees: str) -> dict[tuple[str, str], tuple[bool, bool]]:
        """(role, name) -> (in_entry, names_entry) of aria_lines over one frame per tree."""
        with mock.patch.object(run, "all_frames", lambda page: [Screen(tree=t) for t in trees]):
            return {(role, name): (in_entry, names_entry)
                    for role, name, _, in_entry, names_entry in run.aria_lines(FakePage())}

    def in_entry(self, *trees: str) -> dict[tuple[str, str], bool]:
        return {key: flags[0] for key, flags in self.flags(*trees).items()}

    def test_an_option_and_a_tree_item_are_entries_and_a_list_item_is_not(self) -> None:
        # #317 (example data: fictional users and contoso): a picker's selected user is an option
        # holding a 'Remove <user>' button; a tree's item names a resource; a blade menu is a list
        # of links, the Portal's labels.
        tree = "\n".join([
            '- listbox "Selected":',
            '  - option "Illidan Stormrage":',
            '    - button "Remove Illidan Stormrage"',
            '- tree "Management groups":',
            '  - treeitem "Contoso Root Group":',
            '    - link "Contoso Root Group"',
            '- list "Manage":',
            '  - listitem:',
            '    - link "Members"',
        ])
        self.assertEqual(self.in_entry(tree), {("option", "Illidan Stormrage"): False,
                                               ("button", "Remove Illidan Stormrage"): True,
                                               ("treeitem", "Contoso Root Group"): False,
                                               ("link", "Contoso Root Group"): True, ("link", "Members"): False})

    def test_a_name_that_repeats_an_entry_on_screen_names_that_entry(self) -> None:
        # #317 (example data: fictional users): the picker's 'Remove <user>' in a plain list, a
        # profile blade's heading and its breadcrumb repeat the name of a row elsewhere on screen;
        # a short option ('All', under ENTRY_NAME_MIN) does not make every label with 'all' data.
        rows = "\n".join([
            '- grid "Members":',
            '  - row "Khadgar Archmage":',
            '    - gridcell "Khadgar Archmage"',
            '  - row "Chromie Timewalker Guest":',
            '    - rowheader "Chromie Timewalker"',
            '- listbox "Filter":',
            '  - option "All"',
        ])
        blade = "\n".join([
            '- list "Selected":',
            '  - listitem:',
            '    - button "Remove Khadgar Archmage"',
            '- link "Groups | All groups"',
            '- link "Chromie Timewalker"',
            '- heading "chromie timewalker | Overview"',
            '- checkbox "Select all"',
            '- button "Khadgar"',
        ])
        flags = self.flags(rows, blade)
        self.assertEqual({key: names for key, (_, names) in flags.items() if key[0] != "option"},
                         {("button", "Remove Khadgar Archmage"): True, ("link", "Groups | All groups"): False,
                          ("link", "Chromie Timewalker"): True, ("heading", "chromie timewalker | Overview"): True,
                          ("checkbox", "Select all"): False, ("button", "Khadgar"): False})
        self.assertEqual(flags[("button", "Remove Khadgar Archmage")], (False, True))   # in a list item: no entry
        # An option is no label the recording could keep, so its name is not looked for.
        self.assertEqual(self.flags(rows, '- option "Khadgar Archmage"')[("option", "Khadgar Archmage")],
                         (False, False))

    def test_a_row_nested_in_a_column_header_is_a_row_again(self) -> None:
        # #317: the header's flag ends where a new row starts (example data: a fictional user).
        tree = "\n".join([
            '- row "Name":',
            '  - columnheader "Name":',
            '    - button "Name"',
            '    - grid "Filter":',
            '      - row "Illidan Stormrage":',
            '        - link "Illidan Stormrage"',
            '    - button "Sort"',
        ])
        self.assertEqual(self.in_entry(tree), {("button", "Name"): False, ("link", "Illidan Stormrage"): True,
                                             ("button", "Sort"): False})

    def test_a_quoted_ancestor_key_still_opens_a_row(self) -> None:
        # A key with ': ' is single-quoted (snapshot_key); its children are still its own.
        tree = "\n".join([
            "- 'row \"Khadgar Archmage: Guest\"':",
            "  - 'link \"Khadgar Archmage: profile\"'",
            '- link "Home"',
        ])
        self.assertEqual(self.in_entry(tree), {("link", "Khadgar Archmage: profile"): True, ("link", "Home"): False})

    def test_each_frame_starts_outside_every_row(self) -> None:
        first = "\n".join(['- grid "Users":', '  - row "Illidan Stormrage":', '    - link "Illidan Stormrage"'])
        self.assertEqual(self.in_entry(first, '- link "Home"'),
                         {("link", "Illidan Stormrage"): True, ("link", "Home"): False})

    class CountingStack(list):
        """An ancestor stack for snapshot_elements that counts its pushes and pops."""

        def __init__(self) -> None:
            super().__init__()
            self.pushes = self.pops = 0

        def append(self, item) -> None:
            self.pushes += 1
            super().append(item)

        def pop(self, *args):
            self.pops += 1
            return super().pop(*args)

    @staticmethod
    def chain(depth: int) -> str:
        """A chain `depth` deep, one space per level (the smallest snapshot such a chain can be),
        under a row so that every level is in an entry, then a line back at the top."""
        return "\n".join([" " * i + ("- row:" if i == 0 else "- group:") for i in range(depth)]
                         + [" " * depth + '- link "Deepest"', '- link "Top"'])

    def test_the_ancestor_stack_pushes_and_pops_each_line_at_most_once(self) -> None:
        # #317: a line costs O(1) beyond its own length, counted in steps rather than timed, so a
        # busy runner cannot fail it. The chain is 10,000 deep and unwinds all at once at its last
        # line; the flat list has 100,000 lines, each popping its sibling.
        chain = self.chain(10_000)
        flat = "\n".join(f'- button "Action {i}"' for i in range(100_000))
        for name, tree, unwound in (("chain", chain, 10_001), ("flat", flat, 99_999)):
            with self.subTest(snapshot=name):
                stack = self.CountingStack()
                elements = list(run.snapshot_elements(tree, stack))
                lines = len(tree.splitlines())
                self.assertEqual(len(elements), lines)
                self.assertLessEqual(stack.pushes, lines)
                self.assertLessEqual(stack.pops, lines)
                self.assertEqual(stack.pops, unwound)        # the walk does unwind: the bound is reached
        with mock.patch.object(run, "all_frames", lambda page: [Screen(tree=chain)]):
            lines = run.aria_lines(FakePage())
        self.assertEqual({(role, name): inside for role, name, _, inside, _ in lines},
                         {("link", "Deepest"): True, ("link", "Top"): False})


class StaysDisabledTests(unittest.TestCase):
    """stays_disabled (#660): the Portal's template validation extends the wait, up to a limit."""

    @staticmethod
    def wait(element: FakeElement, screen: "Screen") -> tuple[bool, float]:
        page = FakePage()
        page.main_frame = screen
        page.frames = [screen]
        with mock.patch.object(run.time, "monotonic", lambda: page.now):
            return run.stays_disabled(page, element), page.now

    @staticmethod
    def validating() -> "Screen":
        return Screen(("text", "Validating template...", ScreenNode(interactive=False)))

    def test_validation_keeps_the_wait_going_until_the_element_is_enabled(self) -> None:
        stays, waited = self.wait(FakeElement(disabled_for=200), self.validating())     # 50 s
        self.assertFalse(stays)
        self.assertGreater(waited, run.FIND_TIMEOUT_MS / 1000)

    def test_without_validation_the_wait_ends_after_the_normal_time(self) -> None:
        stays, waited = self.wait(FakeElement(disabled_for=200), Screen())
        self.assertTrue(stays)
        self.assertLess(waited, run.FIND_TIMEOUT_MS / 1000 + 1)

    def test_validation_has_a_limit(self) -> None:
        stays, waited = self.wait(FakeElement(disabled=True), self.validating())
        self.assertTrue(stays)
        self.assertGreaterEqual(waited, run.VALIDATION_TIMEOUT_MS / 1000)


class FillFieldBlurTests(unittest.TestCase):
    def test_a_typed_value_is_left_by_the_box(self) -> None:
        """The Portal's Instance count takes a typed value on blur: without it Save stays greyed out (#733)."""
        box = ScreenNode(tag="input", text="3")
        run.fill_field(mock.Mock(), box, "2")
        self.assertEqual(box.blurred_after, ["2"])


class FillTagTests(unittest.TestCase):
    """fill_tag (#659): the Tags grid adds an empty row as soon as a name is typed."""

    def test_the_value_goes_into_the_row_of_the_name(self) -> None:
        screen = Screen()
        rows: list[tuple[ScreenNode, ScreenNode]] = []

        def add_row() -> None:
            name, value = ScreenNode(tag="input"), ScreenNode(tag="input")
            name.on_fill = lambda: add_row() if rows[-1][0] is name else None
            rows.append((name, value))
            screen.add(("combobox", "Name", name), ("combobox", "Value", value))

        add_row()
        page = FakePage()
        page.main_frame = screen
        page.frames = [screen]
        run.fill_tag(page, "Project", "SkyCraft")
        run.fill_tag(page, "Environment", "Platform")
        self.assertEqual([(n.filled, v.filled) for n, v in rows],
                         [(["Project"], ["SkyCraft"]), (["Environment"], ["Platform"]), ([], [])])


    def test_the_value_goes_into_the_row_of_the_name_when_typing_commits_the_row_before(self) -> None:
        # Create action group's grid shows a row as plain cells once another row takes the focus
        # (#669, run 20261208-124832, 1.3.7: Project and Owner lost their values). A Playwright
        # locator finds its nodes again on every call, so this one does too.
        class LazyScreen(Screen):
            def _find(self, role, name):
                find = super()._find
                return types.SimpleNamespace(count=lambda: find(role, name).count(),
                                             nth=lambda i: find(role, name).nth(i),
                                             all=lambda: find(role, name).all())

        screen = LazyScreen()
        rows: list[tuple[ScreenNode, ScreenNode]] = []

        def typed_name(name: ScreenNode) -> None:
            screen.entries[:] = [e for e in screen.entries
                                 if not any(e[2] is n or e[2] is v for n, v in rows if n.filled and n is not name)]
            if rows[-1][0] is name:
                add_row()

        def add_row() -> None:
            name, value = ScreenNode(tag="input"), ScreenNode(tag="input")
            name.on_fill = lambda: typed_name(name)
            rows.append((name, value))
            screen.add(("combobox", "Name", name), ("combobox", "Value", value))

        add_row()
        page = FakePage()
        page.main_frame = screen
        page.frames = [screen]
        for name, value in [("Environment", "Production"), ("Project", "SkyCraft"), ("CostCenter", "MSDN")]:
            run.fill_tag(page, name, value)
        self.assertEqual([(n.filled, v.filled) for n, v in rows],
                         [(["Environment"], ["Production"]), (["Project"], ["SkyCraft"]),
                          (["CostCenter"], ["MSDN"]), ([], [])])


class DismissCalloutTests(unittest.TestCase):
    """dismiss_callout (#656): a dialog's one 'dismiss' button is clicked, nothing else is."""

    @staticmethod
    def page(*entries) -> FakePage:
        page = FakePage()
        page.main_frame = Screen(*entries)
        page.frames = [page.main_frame]
        return page

    def test_a_dialog_with_a_dismiss_button_is_closed(self) -> None:
        dismiss, compare = ScreenNode(), ScreenNode()
        dialog = ScreenNode(children=Screen(("button", "dismiss", dismiss), ("button", "Compare workloads", compare)))
        self.assertTrue(run.dismiss_callout(self.page(("dialog", "", dialog))))
        self.assertEqual((dismiss.clicked, compare.clicked), (1, 0))

    def test_a_dialog_without_one_is_left_alone(self) -> None:
        close, ok = ScreenNode(), ScreenNode()
        dialog = ScreenNode(children=Screen(("button", "Close", close), ("button", "OK", ok)))
        self.assertFalse(run.dismiss_callout(self.page(("dialog", "", dialog))))
        self.assertEqual((close.clicked, ok.clicked), (0, 0))

    def test_a_dismiss_button_outside_a_dialog_is_left_alone(self) -> None:
        dismiss = ScreenNode()
        self.assertFalse(run.dismiss_callout(self.page(("button", "Dismiss", dismiss))))
        self.assertEqual(dismiss.clicked, 0)

    def test_two_dismiss_buttons_in_one_dialog_are_left_alone(self) -> None:
        first, second = ScreenNode(), ScreenNode()
        dialog = ScreenNode(children=Screen(("button", "dismiss", first), ("button", "Dismiss", second)))
        self.assertFalse(run.dismiss_callout(self.page(("dialog", "", dialog))))
        self.assertEqual((first.clicked, second.clicked), (0, 0))


class CommandBarTests(unittest.TestCase):
    """only_one (#647): an empty list's two '+ Create' buttons, the view header's is the command."""

    @staticmethod
    def button(place: str) -> "ScreenNode":
        return ScreenNode(attrs={"view-place": place})

    def test_the_command_bars_button_wins_over_the_empty_states(self) -> None:
        header, body = self.button("header"), self.button("body")
        self.assertIs(run.only_one([body, header]), header)

    def test_the_wizard_footers_button_wins_over_the_lists_paging(self) -> None:
        # 1.2.7: the role list's 'Next' (pagination) and the wizard's own 'Next' (footer bar).
        footer, pager = self.button("footer"), self.button("pager")
        self.assertIs(run.only_one([pager, footer]), footer)
        self.assertIs(run.only_one([footer, pager, self.button("pager")]), footer)

    def test_a_paging_button_never_wins_and_two_footer_buttons_stay_ambiguous(self) -> None:
        for places in (("pager", "pager"), ("footer", "footer"), ("footer", "footer", "pager"),
                       ("footer", "body"), ("footer", ""), ("pager", "body")):
            with self.subTest(places=places):
                with self.assertRaises(run.Ambiguous):
                    run.only_one([self.button(place) for place in places])
        self.assertIs((header := self.button("header")), run.only_one([self.button("pager"), header]))

    def test_two_in_the_content_or_two_in_the_command_bar_stay_ambiguous(self) -> None:
        for places in (("body", "body"), ("header", "header"), ("header", ""), ("header", "body", "")):
            with self.subTest(places=places):
                with self.assertRaises(run.Ambiguous):
                    run.only_one([self.button(place) for place in places])


class BladeStillLoadingTests(unittest.TestCase):
    """blade_still_loading: whether a blade's frame is open while its content is not rendered
    yet (issue #233), from the accessibility outline (role, name) in tree order; aria_outline:
    that outline, without the frames parked outside the window."""

    TOP_BAR = [("banner", ""), ("link", "Microsoft Azure"),
               ("combobox", "Search resources, services, and docs (G+/)"), ("button", "Settings")]
    USERS = [("heading", "Users"), ("button", "Close content 'Users'"), ("searchbox", "Search"),
             ("row", "Name User principal name")]
    NEW_USER = [("heading", "Create new user"), ("button", "Close content 'Create new user'")]

    def test_a_close_button_titled_undefined_anywhere_is_loading(self) -> None:
        self.assertEqual(run.blade_still_loading(self.TOP_BAR + [("button", "Close content 'undefined'")]),
                         run.BLADE_UNTITLED)
        self.assertEqual(run.blade_still_loading(self.TOP_BAR + self.USERS + [("button", "Close content 'undefined'")]),
                         run.BLADE_UNTITLED)
        self.assertEqual(run.blade_still_loading(       # not the last close button: a pane opened over it
            self.TOP_BAR + [("button", "Close content 'undefined'")] + self.USERS), run.BLADE_UNTITLED)

    def test_a_titled_blade_with_no_content_after_its_heading_is_loading(self) -> None:
        for header in (self.NEW_USER, self.NEW_USER[::-1]):
            with self.subTest(header=header):
                self.assertEqual(run.blade_still_loading(
                    self.TOP_BAR + self.USERS + header + [("button", "Maximize"), ("link", "Learn more"),
                                                          ("text", "")]), run.BLADE_EMPTY)

    def test_a_blade_with_content_after_its_heading_is_rendered(self) -> None:
        header = [("heading", "New Group"), ("button", "Close content 'New Group'")]
        for role in ("textbox", "searchbox", "combobox", "checkbox", "radio", "row", "tab", "tabpanel",
                     "table", "grid", "paragraph", "term", "definition"):
            with self.subTest(role=role):
                self.assertIsNone(run.blade_still_loading(self.TOP_BAR + header + [("heading", "Basics"), (role, "x")]))

    def test_controls_of_the_top_bar_or_an_older_blade_do_not_count(self) -> None:
        outline = (self.TOP_BAR + [("heading", "New Group"), ("button", "Close content 'New Group'"),
                                   ("textbox", "Group name"), ("heading", "Add members"),
                                   ("button", "Close content 'Add members'")])
        self.assertEqual(run.blade_still_loading(outline), run.BLADE_EMPTY)

    # Run 20261123-185036 (#614): the blade menu's search box came before the blade's frame, still
    # a bare iframe, and passed for the blade's content.
    def test_a_bare_iframe_after_a_blade_menu_is_still_loading(self) -> None:
        blade = [("heading", "Policy | Assignments"), ("button", "Close content 'Policy | Assignments'"),
                 ("searchbox", "Search box"), ("link", "Assignments")]
        self.assertEqual(run.blade_still_loading(self.TOP_BAR + blade + [("iframe", ""), ("text", "")]),
                         run.BLADE_EMPTY)
        self.assertIsNone(run.blade_still_loading(       # the frame was read: its rows follow it
            self.TOP_BAR + blade + [("iframe", ""), ("button", "Assign policy"), ("table", "")]))
        self.assertIsNone(run.blade_still_loading(self.TOP_BAR + blade))      # a menu blade, no frame

    def test_without_a_titled_blade_frame_nothing_is_loading(self) -> None:
        self.assertIsNone(run.blade_still_loading(self.TOP_BAR))
        self.assertIsNone(run.blade_still_loading(self.TOP_BAR + [("heading", "Overview")]))      # no frame
        self.assertIsNone(run.blade_still_loading(self.TOP_BAR + [("button", "Close content 'Users'")]))  # no heading

    def test_a_part_named_loading_after_the_newest_blade_s_close_button_is_still_loading(self) -> None:
        # Run 20261017-095926, 1.3.18: Cost analysis showed its title and menu while its iframe's
        # date range button read 'Loading... '; the VIEW list came about 13 s after the blade.
        cost = [("heading", "Subscription | Cost analysis"), ("button", "Close content 'Subscription | Cost analysis'"),
                ("link", "Overview"), ("button", "Scope: Subscription"), ("combobox", "Select")]
        self.assertEqual(run.blade_still_loading(self.TOP_BAR + cost + [("button", "Loading... ")]), run.BLADE_BUSY)
        self.assertEqual(run.blade_still_loading(self.TOP_BAR + cost + [("button", "Loading…")]), run.BLADE_BUSY)
        self.assertIsNone(run.blade_still_loading(self.TOP_BAR + cost + [("button", "Invoice (Azure) : Sep 26-Oct 25 ")]))
        # Only a whole name counts, and only after the newest blade's close button.
        self.assertIsNone(run.blade_still_loading(
            self.TOP_BAR + cost + [("button", "Copy to clipboard the value for Current billing period Loading...")]))
        self.assertIsNone(run.blade_still_loading(self.TOP_BAR + [("button", "Loading...")] + cost))

    def test_a_screen_no_frame_could_be_read_is_still_loading(self) -> None:
        # Run 20261017-003656, 1.3.18: the main frame's snapshot timed out while the subscription's
        # overview rendered, the empty outline passed for a rendered blade, and 'Cost analysis' was
        # asked about before the menu with its collapsed group was there to expand.
        self.assertEqual(run.blade_still_loading([]), run.BLADE_UNREAD)
        self.assertEqual(run.outline_of([None]), [])

    class Frame:
        """A frame with an accessibility snapshot (None: unreadable) and its iframe's bounding box
        (None: not rendered; 'gone': frame_element() fails)."""

        def __init__(self, snapshot: str | None, box=None) -> None:
            self.snapshot = snapshot
            self.box = box

        def locator(self, selector):
            return self

        def aria_snapshot(self, timeout=None) -> str:
            if self.snapshot is None:
                raise run.PlaywrightError("frame was detached")
            return self.snapshot

        def frame_element(self):
            if self.box == "gone":
                raise run.PlaywrightError("frame was detached")
            return self

        def bounding_box(self) -> dict | None:     # ElementHandle.bounding_box() takes no timeout
            return self.box

        def dispose(self) -> None:
            pass

    def outline(self, *frames, viewport=None) -> list[tuple[str, str]]:
        page = types.SimpleNamespace(viewport_size=viewport)
        with mock.patch.object(run, "all_frames", lambda _page: list(frames)):
            return run.aria_outline(page)

    def test_the_outline_lists_every_line_of_every_frame_in_order(self) -> None:
        outline = self.outline(
            self.Frame('- banner:\n  - button "Settings"\n- heading "New Group" [level=2]\n'),
            self.Frame(None),
            self.Frame('- textbox "Group name"\n- text: Owners\n  - /url: "#x"\n- button "Say \\"hi\\""\n'
                       "- 'heading \"Step 1: Basics\" [level=2]'\n"))
        self.assertEqual(outline, [("banner", ""), ("button", "Settings"), ("heading", "New Group"),
                                   ("textbox", "Group name"), ("text", ""), ("button", 'Say "hi"'),
                                   ("heading", "Step 1: Basics")])

    WINDOW = {"width": 1440, "height": 900}
    HEADER = ('- heading "Create new user" [level=2]\n'
              "- button \"Close content 'Create new user'\"\n")
    USERS_LIST = '- searchbox "Search"\n- row "Name User principal name"\n'

    def test_rows_of_a_blade_parked_off_the_window_do_not_count_as_the_new_blade_content(self) -> None:
        main = self.Frame(self.HEADER, box="never asked")
        parked = self.Frame(self.USERS_LIST, box={"x": -1300, "y": 40, "width": 900, "height": 800})
        hidden = self.Frame(self.USERS_LIST, box=None)
        gone = self.Frame(self.USERS_LIST, box="gone")
        outline = self.outline(main, parked, hidden, gone, viewport=self.WINDOW)
        self.assertEqual(outline, [("heading", "Create new user"), ("button", "Close content 'Create new user'")])
        self.assertEqual(run.blade_still_loading(outline), run.BLADE_EMPTY)

    def test_the_new_blade_form_in_a_frame_within_the_window_counts(self) -> None:
        main = self.Frame(self.HEADER)
        parked = self.Frame(self.USERS_LIST, box={"x": -1300, "y": 40, "width": 900, "height": 800})
        form = self.Frame('- textbox "User principal name"\n', box={"x": 500, "y": 40, "width": 900, "height": 800})
        outline = self.outline(main, parked, form, viewport=self.WINDOW)
        self.assertEqual(outline[-1], ("textbox", "User principal name"))
        self.assertIsNone(run.blade_still_loading(outline))


# The popups MARK_POPUPS_JS recorded as visible before the search was typed; None when there is
# no record (never made, or deleted by UNMARK_POPUPS_JS). `made` counts the records.
POPUP_RECORD: dict = {"popups": None, "made": 0}


class ScreenNode(FakeElement):
    """One element of a Screen. `interactive`: whether plain text is, or sits inside, a link,
    button or other interactive element (what interactive_text() matches in the browser).
    `on_click` and `on_fill` change the screen, as opening a menu or typing into the search box
    does. `attrs`: its HTML attributes (id, role, aria-controls); `children`: the Screen inside
    it; `rect`: its bounding box; `section`: what RESULT_SECTION_JS reads for a search result
    (group name, nearest heading, text of the whole result); `unreadable`: how many reads of
    the section fail first, as for a result the Portal re-renders; `tree`: its accessibility
    snapshot; `tag` and `text`: its HTML tag and its value or text; `fill_fail`: what fill()
    raises; `shown`: whether it is visible; `read_only`: what READ_ONLY_JS answers; `later`:
    (n, text), the text it shows after n more reads, as a field the Portal updates late;
    `in_header`: whether it sits in a table or grid header (a column's sort button);
    `controls_role`: the role of the element its aria-controls or aria-owns names; `editable`:
    contenteditable; `uninspectable`: FIELD_KIND_JS fails on it. As a check box: `checked`, its
    state; `check_error`: what set_checked() raises (Fluent's tick mark intercepting the click);
    `label`: the node label_of() finds for it, and `more_labels` any others it finds; `flips_after`:
    the number of reads after which `checked` turns over, as a click that went through late. As a
    label: `label_for`, the input it belongs to; `has_link`, whether it holds a link. As an option
    of a list: `selects_on_click` turns its aria-selected over on click. `blade`: what BLADE_OF_JS
    reads, the aria-label and left edge of the region it sits in (None: in no region).
    `next_control`: as a text, the control NEXT_CONTROL_JS finds after it (None: other text comes
    first, or no control), which the script marks with the token it is given. `on_scroll`: as a
    list, what LIST_SCROLL_JS answers (true: the list moved); it shows the options of the next page."""

    container: "Screen | None" = None       # the entries LIST_CONTROLS_JS marks: the list this option is in
    around = ""                # the text of the smallest container that tells it from its twins (NEXT_TO_JS)
    past_section = False        # what PAST_SECTION_JS answers: it sits after the section of the heading asked for

    def __init__(self, interactive: bool = True, on_click=None, on_fill=None, attrs=None, children=None,
                 rect=None, section=("", "", ""), unreadable: int = 0, tree: str = "", tag: str = "div",
                 text: str = "", fill_fail: Exception | None = None, shown: bool = True,
                 read_only: bool = False, in_header: bool = False, controls_role: str = "",
                 editable: bool = False, uninspectable: bool = False, checked: bool = False,
                 check_error: Exception | None = None, label: "ScreenNode | None" = None,
                 label_for: "ScreenNode | None" = None, has_link: bool = False,
                 selects_on_click: bool = False, blade: tuple[str, float] | None = None,
                 next_control: "ScreenNode | None" = None, on_scroll=None) -> None:
        super().__init__()
        self.on_scroll = on_scroll
        self.next_control = next_control
        self.blade = blade
        self.selects_on_click = selects_on_click
        self.label_for = label_for
        self.has_link = has_link
        self.more_labels: list = []
        self.flips_after: int | None = None
        self.in_top_bar = False             # inside the Portal's top bar, [role=banner]
        self.in_pane = False                # inside a pane or dialog opened over the blades
        self.checked = checked
        self.check_error = check_error
        self.label = label
        self.in_header = in_header
        self.controls_role = controls_role
        self.editable = editable
        self.uninspectable = uninspectable
        self.fill_fail = fill_fail
        self.shown = shown
        self.read_only = read_only
        self.later: tuple[int, str] | None = None
        self.interactive = interactive
        self.on_click = on_click
        self.on_fill = on_fill
        self.attrs = attrs or {}
        self.children = children or Screen()
        self.rect = rect or {"x": 0, "y": 0, "width": 100, "height": 20}
        self.section = section
        self.unreadable = unreadable
        self.tree = tree
        self.tag = tag
        self.text = text
        self.filled: list[str] = []
        self.pressed: list[str] = []

    def is_visible(self) -> bool:
        return self.shown

    def bounding_box(self, timeout=None) -> dict:
        return self.rect

    def get_attribute(self, name, timeout=None):
        return self.attrs.get(name)

    def evaluate(self, script, arg=None, timeout=None):
        if script == run.RESULT_SECTION_JS:
            if self.unreadable:
                self.unreadable -= 1
                raise run.PlaywrightError("element was re-rendered")
            return list(self.section)
        if script == run.CONTROL_JS:
            return [self.tag, self.attrs.get("role", ""), self.editable]
        if script == run.NEW_POPUP_JS:
            popups = POPUP_RECORD["popups"]
            return None if popups is None else not any(self is p for p in popups)
        if script == run.READ_ONLY_JS:
            return self.read_only
        if script == run.LABEL_CHECK_JS:
            return [self.label_for is arg, self.has_link]
        if script == run.LIST_CONTROLS_JS:      # marks what the list holding this option holds
            for _, _, node in (self.container.everything() if self.container else ()):
                node.attrs[arg[0]] = arg[1]
            return 0
        if script == run.AROUND_JS:
            return self.around
        if script == run.PIN_JS:
            self.attrs[arg[0]] = arg[1]
            return None
        if script == run.PAST_SECTION_JS:
            return self.past_section
        if script == run.BLADE_OF_JS:
            return list(self.blade) if self.blade else None
        if script == run.NEXT_CONTROL_JS:
            if self.next_control is None or self.interactive:
                return False
            self.next_control.attrs[run.NEXT_CONTROL_ATTR] = arg
            return True
        if script == run.IN_TOP_BAR_JS:
            return self.in_top_bar
        if script == run.IN_PANE_JS:
            return self.in_pane
        if script == run.ENTRY_SELECTED_JS:
            return self.attrs.get("aria-selected") == "true"
        if script == run.ENTRY_TITLE_JS:
            return re.sub(r"\s*\(Guest\)$", "", self.text.split("\n")[0].strip()) == arg
        if script == run.IN_GRID_JS:
            return self.attrs.get("in-grid", False)
        if script == run.FRAME_URL_JS:
            return self.attrs.get("frame-url", "")
        if script == run.ZERO_SIZE_COMBOBOX_JS:       # a box of its own (test_browser_js has the rest)
            return None
        if script == run.HIT_TEST_JS:                  # a click reaches it (test_browser_js has the rest)
            return True
        if script == run.BLADE_ERRORS_JS:              # no blade to read (test_browser_js has the rest)
            return None
        if script == run.LIST_SCROLL_JS:
            return bool(self.on_scroll()) if self.on_scroll else False
        if script == run.FIELD_KIND_JS:
            if self.uninspectable:
                raise run.PlaywrightError("element was detached")
            return [self.tag, self.attrs.get("role", ""), self.attrs.get("type", "").lower(),
                    self.attrs.get("aria-haspopup", "").lower(), self.editable]
        if script == run.VIEW_PLACE_JS:
            return self.attrs.get("view-place", "")
        if script == run.BARE_LABEL_JS:             # a <label> with nothing inside (test_browser_js has the rest)
            return self.tag == "label" and not self.children
        if "tagName" in script:                     # fill_field: [tag, type]
            return [self.tag, self.attrs.get("type", "")]
        raise NotImplementedError(script)

    def candidate(self) -> bool:
        """What FIELD_CANDIDATE_JS answers in the browser, in Python."""
        role = self.attrs.get("role", "")
        plain_button = role == "button" or (not role and self.tag == "button")
        names_list = (bool(self.attrs.get("aria-controls") or self.attrs.get("aria-owns"))
                      and self.controls_role in ("listbox", "menu"))
        opens_list = (self.attrs.get("aria-haspopup", "").lower() in ("listbox", "menu", "true")
                      or ("aria-expanded" in self.attrs and names_list))
        return not self.in_header and (not plain_button or opens_list)

    def aria_snapshot(self, timeout=None) -> str:
        return self.tree

    def element_handle(self, timeout=None):
        return self

    def owner_frame(self):          # blade_of: the screen's nodes are the main frame's
        return None

    def dispose(self) -> None:
        pass

    def inner_text(self, timeout=None) -> str:
        if self.later:
            reads, text = self.later
            self.later = (reads - 1, text) if reads > 1 else None
            if reads <= 1:
                self.text = text
        return self.text

    def input_value(self, timeout=None) -> str:
        return self.inner_text(timeout)

    def get_by_role(self, role, name=None, exact=None):
        return self.children.get_by_role(role, name=name, exact=exact)

    def get_by_text(self, text, exact=None):
        return self.children.get_by_text(text, exact=exact)

    def locator(self, selector: str):
        if selector.startswith("xpath="):            # label_of(): the check box's label
            return ScreenLocator(([self.label] if self.label else []) + self.more_labels)
        return self.children.locator(selector)

    def is_checked(self, timeout=None) -> bool:
        if self.flips_after is not None:
            self.flips_after -= 1
            if self.flips_after < 0:
                self.checked, self.flips_after = not self.checked, None
        return self.checked

    def set_checked(self, checked: bool, timeout=None) -> None:
        if self.check_error:
            raise self.check_error
        self.checked = checked

    def click(self, timeout=None) -> None:
        super().click(timeout)
        if self.selects_on_click:
            self.attrs["aria-selected"] = "false" if self.attrs.get("aria-selected") == "true" else "true"
        if self.on_click:
            self.on_click()

    def fill(self, value, timeout=None) -> None:
        if self.fill_fail:
            raise self.fill_fail
        self.filled.append(value)
        self.text = value
        if self.on_fill:
            self.on_fill()

    def press(self, key, timeout=None) -> None:
        self.pressed.append(key)

    def blur(self, timeout=None) -> None:
        self.blurred_after = list(self.filled)      # what was typed when the box was left


class ScreenLocator:
    def __init__(self, nodes: list) -> None:
        self.nodes = nodes

    def count(self) -> int:
        return len(self.nodes)

    def nth(self, index: int):
        return self.nodes[index]

    def all(self) -> list:
        return list(self.nodes)

    evaluate_all_fails = False
    evaluated_all: list = []        # the scripts evaluate_all was given

    def evaluate_all(self, script):
        """FIELD_CANDIDATES_JS, answered per node as the browser would."""
        ScreenLocator.evaluated_all.append(script)
        if self.evaluate_all_fails:
            raise run.PlaywrightError("frame was detached")
        if script != run.FIELD_CANDIDATES_JS:
            raise NotImplementedError(script)
        return [node.candidate() for node in self.nodes]

    def aria_snapshot(self, timeout=None) -> str:
        return self.nodes[0].aria_snapshot(timeout)

    def and_(self, other: "ScreenLocator") -> "ScreenLocator":
        return ScreenLocator([node for node in self.nodes if any(node is o for o in other.nodes)])


class Screen:
    """A frame of a FakePage, or what is inside a ScreenNode: (role, name, node) entries, role
    'text' for plain text (the name is its whole text, child elements included, as get_by_text
    reads it) and 'label' for a field's label. Lookups see the children of every node too, as a
    DOM query does. A name to look up is a string (exact), a pattern (search) or None (any)."""

    ID = re.compile(r'^\[id="([^"]*)"\]$')

    def __init__(self, *entries, tree: str = "") -> None:
        self.entries = list(entries)
        self.tree = tree                 # the frame's accessibility snapshot ('body')

    def add(self, *entries) -> None:
        self.entries.extend(entries)

    def everything(self):
        for role, name, node in self.entries:
            yield role, name, node
            yield from node.children.everything()

    def _find(self, role: str, name) -> ScreenLocator:
        def hit(n: str) -> bool:
            return name is None or (n == name if isinstance(name, str) else bool(name.search(n)))
        return ScreenLocator([node for r, n, node in self.everything() if r == role and hit(n)])

    def get_by_role(self, role, name=None, exact=None, expanded=None) -> ScreenLocator:
        found = self._find(role, name)
        if expanded is None:
            return found
        want = "true" if expanded else "false"
        return ScreenLocator([node for node in found.nodes if node.attrs.get("aria-expanded") == want])

    def get_by_text(self, text, exact=None) -> ScreenLocator:
        return self._find("text", text)

    def get_by_label(self, text, exact=None) -> ScreenLocator:
        return self._find("label", text)

    def locator(self, selector: str) -> ScreenLocator:
        """interactive_text()'s constraint (every interactive node), '[id="x"]', 'body' and a
        list of '[role=x]' (POPUP_ROLES)."""
        if selector.startswith(":is("):
            return ScreenLocator([node for _, _, node in self.everything() if node.interactive])
        m = re.match(r'^\[(data-[\w-]+)="([^"]*)"\]$', selector)
        if m:
            return ScreenLocator([node for _, _, node in self.everything() if node.attrs.get(m.group(1)) == m.group(2)])
        m = self.ID.match(selector)
        if m:
            return ScreenLocator([node for _, _, node in self.everything() if node.attrs.get("id") == m.group(1)])
        if selector == "body":
            return ScreenLocator([ScreenNode(tree=self.tree)])
        m = re.match(r'^\[role="(\w+)"\]\[aria-label="([^"]*)"\]$', selector)     # a control named by its aria-label
        if m:
            return ScreenLocator([node for r, n, node in self.everything() if r == m.group(1) and n == m.group(2)])
        roles = re.findall(r"\[role=(\w+)\]", selector)
        if roles:
            return ScreenLocator([node for r, _, node in self.everything() if r in roles])
        raise NotImplementedError(selector)

    mark_fails = False                   # MARK_POPUPS_JS raises, as on a page that just navigated

    def evaluate(self, script, arg=None):
        """MARK_POPUPS_JS (record the visible popups in POPUP_RECORD) and UNMARK_POPUPS_JS."""
        if script == run.MARK_POPUPS_JS:
            if self.mark_fails:
                raise run.PlaywrightError("Execution context was destroyed")
            roles = re.findall(r"\[role=(\w+)\]", arg)
            POPUP_RECORD["popups"] = [node for role, _, node in self.everything() if role in roles and node.shown]
            POPUP_RECORD["made"] += 1
        elif script == run.UNMARK_POPUPS_JS:
            POPUP_RECORD["popups"] = None
        elif script == run.SHOWN_TEXT_JS:     # no field drawn as text here (test_browser_js has it)
            return False
        elif script == run.SECTION_CONTROLS_JS:     # SECTION_CONTROLS_JS over the entries, in document order
            place, label, attr, token = arg
            bare = lambda text: re.sub(r"^\+\s*", "", text or "").strip()
            marks, hits, inside = 0, 0, False
            for role, name, node in self.everything():
                if role == "heading":
                    inside = name == place
                    marks += inside
                elif inside and role != "text" and node.interactive and bare(label) in (bare(name), bare(node.attrs.get("aria-label"))):
                    node.attrs[attr] = token
                    hits += 1
            return [marks, hits]
        elif script == run.NEXT_TO_JS:     # the controls whose container (ScreenNode.around) holds the text
            near, label, attr, token = arg
            hits = 0
            for role, name, node in self.everything():
                if role == "button" and name == label and near in node.around:
                    node.attrs[attr] = token
                    hits += 1
            return hits
        elif script == run.BLADE_EDGES_JS:    # the left edges of the blades the nodes sit in (ScreenNode.blade)
            return sorted({node.blade[1] for _, _, node in self.everything() if node.blade})
        else:
            raise NotImplementedError(script)


class FindOnScreenTests(RunnerTestCase):
    """act_on_label against a Screen: how the runner finds what the guide names."""

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text("# Lab\n", encoding="utf-8")
        POPUP_RECORD.update(popups=None, made=0)

    def act(self, screen: Screen, item: dict, label: str, answers=(), candidates=(), runner=None, page=None,
            value=None):
        r = runner or run.Runner(page or FakePage(), STEPS, self.recording, self.args(), ask=Answers(*answers))
        step = {"id": "9.9.1", "title": "One", "items": [item], "images": []}
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=list(candidates)):
            return self.quietly(lambda: r.act_on_label(step, item, label, value)), r

    def test_a_greyed_out_field_is_already_set_only_when_it_holds_the_value(self) -> None:
        # 2.2.12 (#680): Service 'SSH' fills Destination port ranges with 22 and greys the box out.
        item = {"kind": "field", "label": "Destination port ranges", "value": "22", "line": 2}
        for held, expected in (("22", ("match", run.ALREADY_SET)),
                               ("8080", ("unknown", "disabled: 'Destination port ranges'"))):
            with self.subTest(held=held):
                field = ScreenNode(tag="input", text=held)
                field.disabled = True
                record, _ = self.act(Screen(("textbox", item["label"], field)), item, item["label"], value="22")
                self.assertEqual((record["outcome"], record["observed"]), expected)

    SEARCH = {"kind": "search", "labels": ["Microsoft Entra ID"], "line": 2}
    SEARCH_BOX = "Search resources, services, and docs (G+/)"
    ENTRA = "Microsoft Entra ID"

    def search_screen(self, *results, controls: bool = True, tree: str = "- listbox") -> tuple[Screen, ScreenNode]:
        """A page with the global search box, a same-named link outside it (a favourite in the
        portal menu), and, once something is typed, the dropdown holding `results`."""
        self.outside = ScreenNode()
        screen = Screen(("link", self.ENTRA, self.outside))
        dropdown = ScreenNode(attrs={"id": "results"}, children=Screen(*results), tree=tree,
                              rect={"x": 470, "y": 40, "width": 400, "height": 700})
        box = ScreenNode(attrs={"aria-controls": "results"} if controls else {},
                         on_fill=lambda: screen.add(("listbox", "", dropdown)),
                         rect={"x": 470, "y": 5, "width": 400, "height": 30})
        screen.add(("combobox", self.SEARCH_BOX, box))
        return screen, box

    @staticmethod
    def result(heading: str, whole: str = "Microsoft Entra ID", **kwargs) -> ScreenNode:
        return ScreenNode(section=("", heading, whole), **kwargs)

    def tree_file(self) -> Path:
        return self.tmp / "logs" / "test" / "search-9.9.1.aria.txt"

    def test_a_search_opens_the_services_result_inside_the_dropdown(self) -> None:
        market, services = self.result("Marketplace (22)"), self.result("Services (67)")
        screen, box = self.search_screen(("option", self.ENTRA, market), ("option", self.ENTRA, services),
                                         ("text", self.ENTRA, self.result("Documentation (99+)")))
        record, r = self.act(screen, self.SEARCH, self.ENTRA)
        self.assertEqual(box.filled, [self.ENTRA])
        self.assertEqual((record["kind"], record["outcome"], record["observed"]), ("search", "match", self.ENTRA))
        self.assertEqual((services.clicked, market.clicked, self.outside.clicked), (1, 0, 0))
        self.assertEqual(r.ask.prompts, [])
        self.assertFalse(self.tree_file().exists())

    def test_without_aria_controls_the_results_are_the_popup_under_the_search_box(self) -> None:
        services = self.result("Services (67)")
        screen, _ = self.search_screen(("option", self.ENTRA, services), controls=False)
        elsewhere = ScreenNode(rect={"x": 0, "y": 200, "width": 260, "height": 400},
                               children=Screen(("option", self.ENTRA, self.result("Services"))))
        screen.add(("listbox", "", elsewhere))                         # not under the box
        record, _ = self.act(screen, self.SEARCH, self.ENTRA)
        self.assertEqual((record["outcome"], services.clicked), ("match", 1))

    def test_a_list_already_on_the_page_is_never_taken_for_the_results(self) -> None:
        for controls in (True, False):
            with self.subTest(controls=controls):
                screen, box = self.search_screen(controls=controls)
                box.on_fill = None                                         # the dropdown has not rendered yet
                in_grid = ScreenNode()
                grid = ScreenNode(rect={"x": 470, "y": 300, "width": 900, "height": 400},
                                  children=Screen(("option", self.ENTRA, in_grid)))
                screen.add(("grid", "", grid))                              # below the box, overlapping it
                record, r = self.act(screen, self.SEARCH, self.ENTRA)
                self.assertEqual((record["outcome"], in_grid.clicked, self.outside.clicked), ("unknown", 0, 0))
                self.assertIn("no results list identified", self.tree_file().read_text(encoding="utf-8"))

    def test_a_popup_hidden_before_typing_counts_as_new_and_the_record_is_deleted(self) -> None:
        screen, box = self.search_screen(controls=False)
        services = self.result("Services (67)")
        dropdown = ScreenNode(shown=False, rect={"x": 470, "y": 120, "width": 400, "height": 600},
                              children=Screen(("option", self.ENTRA, services)))
        screen.add(("listbox", "", dropdown))                     # in the DOM, hidden, far from the box
        box.on_fill = lambda: setattr(dropdown, "shown", True)
        record, _ = self.act(screen, self.SEARCH, self.ENTRA)
        self.assertEqual((record["outcome"], services.clicked), ("match", 1))
        self.assertEqual((POPUP_RECORD["made"], POPUP_RECORD["popups"]), (1, None))   # forgotten afterwards

    def test_without_a_record_of_the_popups_only_one_right_under_the_box_counts(self) -> None:
        for top, clicked in ((40, 1), (120, 0)):                    # the box's bottom edge is at 35
            with self.subTest(top=top):
                POPUP_RECORD.update(popups=None, made=0)
                screen, box = self.search_screen(controls=False)
                Screen.mark_fails = True
                self.addCleanup(setattr, Screen, "mark_fails", False)
                services = self.result("Services (67)")
                dropdown = ScreenNode(rect={"x": 470, "y": top, "width": 400, "height": 600},
                                      children=Screen(("option", self.ENTRA, services)))
                box.on_fill = lambda dropdown=dropdown: screen.add(("listbox", "", dropdown))
                self.act(screen, self.SEARCH, self.ENTRA)
                self.assertEqual((services.clicked, POPUP_RECORD["made"]), (clicked, 0))

    def test_a_result_without_a_section_never_counts_beside_one_with_a_section(self) -> None:
        unsectioned, market = self.result(""), self.result("Marketplace (22)")
        screen, _ = self.search_screen(("option", self.ENTRA, unsectioned), ("option", self.ENTRA, market))
        record, _ = self.act(screen, self.SEARCH, self.ENTRA)
        self.assertEqual((record["outcome"], unsectioned.clicked, market.clicked), ("unknown", 0, 0))
        self.assertTrue(self.tree_file().is_file())

    def test_a_result_without_a_section_never_counts_when_another_role_pass_found_a_section(self) -> None:
        # RESULT_ROLES tries 'option' first: its only match has no section, the 'link' pass has Services.
        unsectioned, services = self.result(""), self.result("Services (67)")
        screen, _ = self.search_screen(("option", self.ENTRA, unsectioned), ("link", self.ENTRA, services))
        record, _ = self.act(screen, self.SEARCH, self.ENTRA)
        self.assertEqual((record["outcome"], unsectioned.clicked, services.clicked), ("match", 0, 1))

    def test_a_result_without_a_section_is_still_taken_when_no_pass_has_a_section(self) -> None:
        first, second = self.result(""), self.result("")
        screen, _ = self.search_screen(("option", self.ENTRA, first), ("link", self.ENTRA, second))
        record, _ = self.act(screen, self.SEARCH, self.ENTRA)
        self.assertEqual((record["outcome"], first.clicked), ("match", 1))

    def test_one_result_without_a_section_is_taken(self) -> None:
        only = self.result("")
        screen, _ = self.search_screen(("option", self.ENTRA, only))
        record, _ = self.act(screen, self.SEARCH, self.ENTRA)
        self.assertEqual((record["outcome"], only.clicked), ("match", 1))

    def test_several_results_without_a_section_are_ambiguous(self) -> None:
        first, second = self.result(""), self.result("")
        screen, _ = self.search_screen(("option", self.ENTRA, first), ("option", self.ENTRA, second))
        record, _ = self.act(screen, self.SEARCH, self.ENTRA)
        self.assertEqual((record["outcome"], first.clicked, second.clicked), ("unknown", 0, 0))
        self.assertIn("ambiguous: 2 visible results match, none of them under Services", record["observed"])
        self.assertTrue(self.tree_file().is_file())

    def test_a_window_closed_while_typing_the_search_stops_the_run(self) -> None:
        screen, box = self.search_screen()
        box.fill_fail = run.PlaywrightError("Target page, context or browser has been closed")
        page = FakePage()
        page.is_closed = lambda: True
        with self.assertRaises(run.PageClosed):
            self.act(screen, self.SEARCH, self.ENTRA, page=page)

    def test_marketplace_and_highlighted_text_never_count_and_the_tree_is_kept(self) -> None:
        protection = self.result("Services (67)", whole="Microsoft Entra ID Protection")
        market = self.result("Marketplace (22)")
        screen, _ = self.search_screen(("text", self.ENTRA, protection), ("option", self.ENTRA, market),
                                       tree='- option "Admin" [ref=x]: admin@contoso.onmicrosoft.com')
        record, r = self.act(screen, self.SEARCH, self.ENTRA)
        self.assertEqual((record["outcome"], len(r.ask.prompts)), ("unknown", 1))   # the person was asked
        self.assertEqual((protection.clicked, market.clicked, self.outside.clicked), (0, 0, 0))
        tree = self.tree_file().read_text(encoding="utf-8")
        self.assertIn("# the search results", tree)
        self.assertIn("admin@[tenantdomain]", tree)
        self.assertNotIn("contoso.onmicrosoft.com", tree)

    def test_two_results_in_services_stay_ambiguous_and_the_tree_is_kept(self) -> None:
        one, two = self.result("Services (67)"), self.result("Services (67)")
        screen, _ = self.search_screen(("option", self.ENTRA, one), ("option", self.ENTRA, two))
        record, r = self.act(screen, self.SEARCH, self.ENTRA)
        self.assertEqual(record["outcome"], "unknown")
        self.assertIn("ambiguous: 2 visible results in Services match", record["observed"])
        self.assertEqual((one.clicked, two.clicked, r.ask.prompts), (0, 0, []))
        self.assertTrue(self.tree_file().is_file())

    def test_a_result_re_rendered_while_it_is_read_is_looked_up_again(self) -> None:
        services = self.result("Services (67)", unreadable=1)
        screen, _ = self.search_screen(("option", self.ENTRA, services))
        record, _ = self.act(screen, self.SEARCH, self.ENTRA)
        self.assertEqual((record["outcome"], services.clicked), ("match", 1))

    def test_a_search_without_an_exact_result_asks_the_person_as_for_an_action(self) -> None:
        renamed = self.result("Services (67)", whole="Entra ID")
        screen, _ = self.search_screen(("option", "Entra ID", renamed))
        record, r = self.act(screen, self.SEARCH, self.ENTRA, answers=["1"],
                             candidates=[run.Candidate("option", "Entra ID")])
        self.assertEqual(len(r.ask.prompts), 1)
        self.assertEqual((record["kind"], record["outcome"], record["severity"], record["observed"]),
                         ("search", "drift", "misleading", "Entra ID"))
        self.assertEqual(renamed.clicked, 1)
        self.assertEqual(self.recording["steps"]["9.9.1"]["labels"][self.ENTRA]["name"], "Entra ID")
        self.assertTrue(self.tree_file().is_file())

    RG = "Resource groups"
    RM = " Resource Manager"

    def test_resource_groups_resource_manager_is_the_resource_groups_result(self) -> None:
        wanted = self.result("Services (67)", whole="Resource groups Resource Manager")
        keywords = self.result("Services (67)", whole="Subscriptions Keywords: resource groups")
        includes = self.result("Services (67)", whole="Resource Manager Includes: Resource groups")
        offer = self.result("Marketplace (22)", whole="Resource group")
        screen, box = self.search_screen(("option", "Subscriptions Keywords: resource groups", keywords),
                                         ("option", "Resource Manager Includes: Resource groups", includes),
                                         ("option", "Resource groups Resource Manager", wanted),
                                         ("option", "Resource group", offer))
        record, r = self.act(screen, self.SEARCH, self.RG)
        self.assertEqual((record["outcome"], record["kind"]), ("match", "search"))
        self.assertEqual((wanted.clicked, keywords.clicked, includes.clicked, offer.clicked), (1, 0, 0, 0))
        self.assertEqual((r.ask.prompts, box.filled), ([], [self.RG]))
        self.assertFalse(self.tree_file().exists())

    def test_tags_and_management_groups_resource_manager_too(self) -> None:
        for label in ("Tags", "Management groups"):
            with self.subTest(label=label):
                wanted = self.result("Services (67)", whole=f"{label} Resource Manager")
                other = self.result("Services (67)", whole=f"Policy Includes: {label}")
                screen, _ = self.search_screen(("option", f"Policy Includes: {label}", other),
                                               ("option", f"{label} Resource Manager", wanted))
                record, _ = self.act(screen, self.SEARCH, label)
                self.assertEqual((record["outcome"], wanted.clicked, other.clicked), ("match", 1, 0))

    def test_an_exact_result_wins_over_a_category_one(self) -> None:
        exact = self.result("Services (67)", whole=self.RG)
        category = self.result("Services (67)", whole=self.RG + self.RM)
        screen, _ = self.search_screen(("option", self.RG + self.RM, category), ("option", self.RG, exact))
        record, _ = self.act(screen, self.SEARCH, self.RG)
        self.assertEqual((record["outcome"], exact.clicked, category.clicked), ("match", 1, 0))

    def test_a_category_result_outside_services_never_counts(self) -> None:
        market = self.result("Marketplace (22)", whole=self.RG + self.RM)
        docs = self.result("Documentation (99+)", whole=self.RG + self.RM)
        screen, _ = self.search_screen(("option", self.RG + self.RM, market), ("option", self.RG + self.RM, docs))
        record, _ = self.act(screen, self.SEARCH, self.RG)
        self.assertEqual((record["outcome"], market.clicked, docs.clicked), ("unknown", 0, 0))
        self.assertTrue(self.tree_file().is_file())

    def test_two_category_results_in_services_are_ambiguous(self) -> None:
        one, two = (self.result("Services (67)", whole=self.RG + self.RM) for _ in range(2))
        screen, _ = self.search_screen(("option", self.RG + self.RM, one), ("option", self.RG + self.RM, two))
        record, _ = self.act(screen, self.SEARCH, self.RG)
        self.assertEqual((record["outcome"], one.clicked, two.clicked), ("unknown", 0, 0))
        self.assertIn("ambiguous", record["observed"])

    def typed_again_screen(self, appears_on: int):
        """A search whose results list appears only after the `appears_on`th time the label is typed."""
        screen, box = self.search_screen(self.EXACT_ENTRY)
        box.on_fill()                                        # the dropdown the first typing would add:
        listbox = screen.entries.pop()                       # held back until the label is typed again
        typed = []

        def on_fill() -> None:
            if box.text:
                typed.append(box.text)
                if len(typed) == appears_on:
                    screen.add(listbox)
        box.on_fill = on_fill
        return screen, box

    def test_a_search_without_a_results_list_is_typed_again_once(self) -> None:
        self.EXACT_ENTRY = ("option", self.ENTRA, services := self.result("Services (67)"))
        screen, box = self.typed_again_screen(appears_on=2)
        record, r = self.act(screen, self.SEARCH, self.ENTRA)
        self.assertEqual((record["outcome"], services.clicked), ("match", 1))
        self.assertEqual((box.filled, box.pressed), ([self.ENTRA, "", self.ENTRA], ["Escape"]))
        self.assertEqual(r.ask.prompts, [])
        self.assertFalse(self.tree_file().exists())

    def test_a_second_miss_saves_the_tree_and_asks(self) -> None:
        self.EXACT_ENTRY = ("option", self.ENTRA, services := self.result("Services (67)"))
        screen, box = self.typed_again_screen(appears_on=3)
        record, r = self.act(screen, self.SEARCH, self.ENTRA)
        self.assertEqual((record["outcome"], services.clicked, len(r.ask.prompts)), ("unknown", 0, 1))
        self.assertEqual(box.filled.count(self.ENTRA), 2)       # typed twice, not a third time
        self.assertIn("no results list identified", self.tree_file().read_text(encoding="utf-8"))

    def test_a_closed_window_is_not_a_missing_search_box(self) -> None:
        with self.assertRaises(run.PageClosed):
            self.act(Screen(), self.SEARCH, self.ENTRA, page=FakePage(closed=True))

    @staticmethod
    def box(role: str, name: str = "", placeholder: str = "", top: bool = False) -> dict:
        return {"role": role, "name": name, "placeholder": placeholder, "global": top}

    def test_the_blade_search_box_is_the_only_one_besides_the_top_search(self) -> None:
        top = self.box("searchbox", "Search", top=True)                       # in the top bar
        named_top = self.box("searchbox", "Search resources, services, and docs (G+/)")
        for boxes, expected in (
                ([named_top, self.box("searchbox", "Search by role name")], (1, None)),
                ([named_top], (None, "no search box on the open blade")),
                ([top, self.box("textbox", "Display name"), self.box("searchbox", "Search by role name")], (2, None)),
                ([self.box("textbox", "", "Filter by name"), self.box("textbox", "Group name")], (0, None)),
                ([self.box("textbox", "Search members")], (0, None)),
                ([top, self.box("textbox", "Display name")], (None, "no search box on the open blade")),
                ([], (None, "no search box on the open blade")),
                ([self.box("searchbox", "Search"), top, self.box("textbox", "", "Filter items")],
                 (None, "ambiguous: 2 search boxes ('Search', 'Filter items')"))):
            with self.subTest(boxes=boxes):
                self.assertEqual(run.choose_search_box(boxes), expected)

    def test_several_boxes_are_narrowed_by_pane_then_blade_then_name_and_otherwise_stay_ambiguous(self) -> None:
        # 1.2.10: two 'Search box' behind the 'Check access' pane, whose box is 'Search by name or email address'.
        behind = self.box("searchbox", "Search box")
        pane = {**self.box("textbox", "Search by name or email address"), "pane": True}
        wizard = {**self.box("searchbox", "Search by role name or description"), "left": 600.0}
        page = {**self.box("searchbox", "Search"), "left": 0.0}
        for boxes, expected in (
                ([behind, dict(behind), pane], (2, None)),
                ([page, wizard], (1, None)),                                                         # 1.2.5: the wizard blade is right of the page
                ([self.box("searchbox", "Search"), self.box("textbox", "", "Filter by name")], (1, None)),
                ([self.box("searchbox", "Search"), self.box("textbox", "", "Filter items")],
                 (None, "ambiguous: 2 search boxes ('Search', 'Filter items')")),
                ([{**page, "pane": True}, {**wizard, "pane": True}], (1, None)),                     # two panes: the right-most blade
                ([{**page, "left": 0.0}, {**self.box("searchbox", "Search 2"), "left": 0.0}],
                 (None, "ambiguous: 2 search boxes ('Search', 'Search 2')"))):
            with self.subTest(boxes=boxes):
                self.assertEqual(run.choose_search_box(boxes), expected)

    def test_a_blade_search_types_into_the_box_of_the_pane_the_last_item_opened(self) -> None:
        # Step 1.2.10 item 8: 3 boxes, two behind the pane ('Search box', 'Search box').
        behind1, behind2 = ScreenNode(tag="input", tree='- searchbox "Search box"'), ScreenNode(tag="input", tree='- searchbox "Search box"')
        inside = ScreenNode(tag="input", tree='- textbox "Search by name or email address"')
        inside.in_pane = True
        screen = Screen(("searchbox", "Search box", behind1), ("searchbox", "Search box", behind2),
                        ("textbox", "Search by name or email address", inside))
        record, _ = self.act(screen, self.BLADE_SEARCH, "Owner")
        self.assertEqual((behind1.filled, behind2.filled, inside.filled), ([], [], ["Owner"]))

    BLADE_SEARCH = {"kind": "search", "labels": ["Owner"], "scope": "blade", "line": 191}

    def test_a_blade_search_types_into_its_box_and_checks_the_result_without_clicking_it(self) -> None:
        owner = ScreenNode()
        screen = Screen()
        box = ScreenNode(tag="input", tree='- searchbox "Search by role name, description, or ID"', text="old",
                         on_fill=lambda: screen.add(("text", "Owner", owner)))
        screen.add(("searchbox", "Search by role name, description, or ID", box),
                   ("textbox", "Display name", ScreenNode(tag="input", tree='- textbox "Display name"')))
        record, r = self.act(screen, self.BLADE_SEARCH, "Owner")
        self.assertEqual((record["kind"], record["outcome"], record["observed"]), ("search", "match", "Owner"))
        self.assertEqual((box.filled, owner.clicked, r.ask.prompts), (["Owner"], 0, []))

    def test_a_blade_search_does_not_take_text_listed_before_it_for_its_result(self) -> None:
        screen = Screen(("text", "Owner", ScreenNode()))                        # an unfiltered list's row
        box = ScreenNode(tag="input", tree='- searchbox "Search"')
        screen.add(("searchbox", "Search", box))
        record, _ = self.act(screen, self.BLADE_SEARCH, "Owner")
        self.assertEqual((record["outcome"], record["observed"]),
                         ("match", "'Owner' was listed before the search too; the search's effect is not confirmed"))

    def test_a_blade_search_lists_a_guest_row_named_with_its_guest_mark(self) -> None:
        # 1.2.9: the members pane names a guest 'Illidan Stormrage(Guest)' in one text node.
        search = {"kind": "search", "labels": ["Illidan Stormrage"], "scope": "blade", "line": 431}
        for row, outcome in (("Illidan Stormrage(Guest)", "match"), ("Illidan Stormrage (Guest)", "match"),
                             ("Illidan Stormrage", "match"), ("Illidan Stormrage Jr", "unknown"),
                             ("Not Illidan Stormrage(Guest)", "unknown")):
            with self.subTest(row=row):
                box = ScreenNode(tag="input", tree='- searchbox "Search"')
                screen = Screen(("searchbox", "Search", box))
                box.on_fill = lambda screen=screen, row=row: screen.add(("text", row, ScreenNode()))
                record, _ = self.act(screen, search, "Illidan Stormrage")
                self.assertEqual((record["outcome"], record["observed"]),
                                 (outcome, "Illidan Stormrage" if outcome == "match"
                                  else "no result for 'Illidan Stormrage' after the search"))

    ACCOUNT = "Zara Testname"        # made up

    def account_runner(self) -> run.Runner:
        with mock.patch.dict(os.environ, {run.ACCOUNT_ENV: self.ACCOUNT}):
            return run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())

    def test_the_account_token_is_typed_as_the_display_name_and_recorded_as_the_token(self) -> None:
        # 4.4.7 'Search for your own account': the pane lists the signed-in guest as 'Name(Guest)'.
        search = {"kind": "search", "labels": ["[youraccount]"], "scope": "blade", "line": 470}
        box = ScreenNode(tag="input", tree='- searchbox "Search"')
        screen = Screen(("searchbox", "Search", box))
        box.on_fill = lambda: screen.add(("text", f"{self.ACCOUNT}(Guest)", ScreenNode()))
        record, r = self.act(screen, search, "[youraccount]", runner=self.account_runner())
        self.assertEqual((record["outcome"], record["observed"], box.filled), ("match", "[youraccount]", [self.ACCOUNT]))
        self.assertNotIn(self.ACCOUNT, json.dumps(record))
        self.assertNotIn(self.ACCOUNT, r.redactor.redact(f"{self.ACCOUNT}(Guest)"))

    def test_the_account_token_finds_the_accounts_row_by_its_name(self) -> None:
        r = self.account_runner()
        row, looked_up = FakeElement(), []

        def find_exact(page, label, **where):
            looked_up.append(label)
            return row if label == self.ACCOUNT else None
        with mock.patch.object(run, "find_exact", find_exact):
            self.assertIs(r.looking_for("[youraccount]", "action")(), row)
        self.assertEqual(looked_up, [self.ACCOUNT])

    def test_the_lookup_helpers_never_print_the_accounts_display_name(self) -> None:
        # looking_for hands them the restored name; their console lines say the token.
        r = self.account_runner()
        screen = Screen(("combobox", "Location", ScreenNode(attrs={"aria-expanded": "true"})),
                        ("searchbox", "Filter", ScreenNode()), ("button", run.REFRESH, ScreenNode()))
        r.refreshes = [-100.0]
        out = io.StringIO()
        with mock.patch.object(run, "all_frames", lambda page: [screen]), contextlib.redirect_stdout(out):
            r.filter_open_list(self.ACCOUNT)
            r.refresh_again(self.ACCOUNT)
        self.assertIn("[youraccount]", out.getvalue())
        self.assertNotIn(self.ACCOUNT, out.getvalue())

    def test_a_blade_search_with_a_results_list_looks_only_there(self) -> None:
        results = ScreenNode(attrs={"id": "roles"})
        box = ScreenNode(tag="input", tree='- searchbox "Search"', attrs={"aria-controls": "roles"},
                         on_fill=lambda: results.children.add(("text", "Owner", ScreenNode())))
        screen = Screen(("text", "Owner", ScreenNode()), ("searchbox", "Search", box), ("grid", "", results))
        record, _ = self.act(screen, self.BLADE_SEARCH, "Owner")
        self.assertEqual((record["outcome"], record["observed"]), ("match", "Owner"))   # the title outside is not it

    def test_a_blade_search_reads_the_list_only_once_it_has_settled(self) -> None:
        screen = Screen()
        box = ScreenNode(tag="input", tree='- searchbox "Search"')
        screen.add(("searchbox", "Search", box))
        page = self.LoadingPage(lambda n: n == 1 and screen.add(("text", "Owner", ScreenNode())))  # rows render late
        record, _ = self.act(screen, self.BLADE_SEARCH, "Owner", page=page)
        self.assertIn(run.UNCONFIRMED, record["observed"])                 # read as listed before the search
        self.assertGreaterEqual(page.now, run.SETTLE_MS / 1000)

    def test_the_top_bars_search_box_is_never_a_blades(self) -> None:
        top = ScreenNode(tag="input", tree='- searchbox "Search"')
        top.in_top_bar = True
        record, _ = self.act(Screen(("searchbox", "Search", top)), self.BLADE_SEARCH, "Owner")
        self.assertEqual((record["outcome"], record["observed"], top.filled),
                         ("unknown", "no search box on the open blade", []))

    def test_search_outcome(self) -> None:
        self.assertEqual(run.search_outcome("Owner", before=False, after=True), ("match", "Owner"))
        self.assertEqual(run.search_outcome("Owner", before=True, after=True),
                         ("match", "'Owner' was listed before the search too; the search's effect is not confirmed"))
        for before in (False, True):
            self.assertEqual(run.search_outcome("Owner", before=before, after=False),
                             ("unknown", "no result for 'Owner' after the search"))

    def test_a_blade_search_without_a_result_or_a_box_or_with_two_boxes_is_unknown(self) -> None:
        box = ScreenNode(tag="input", tree='- searchbox "Search"')
        record, _ = self.act(Screen(("searchbox", "Search", box)), self.BLADE_SEARCH, "Owner")
        self.assertEqual((record["outcome"], record["observed"]), ("unknown", "no result for 'Owner' after the search"))
        record, _ = self.act(Screen(("textbox", "Display name", ScreenNode(tree='- textbox "Display name"'))),
                             self.BLADE_SEARCH, "Owner")
        self.assertEqual((record["outcome"], record["observed"]), ("unknown", "no search box on the open blade"))
        two = Screen(("searchbox", "Search", ScreenNode(tree='- searchbox "Search"')),
                     ("textbox", "Filter", ScreenNode(tree='- textbox "Filter items"')))
        record, r = self.act(two, self.BLADE_SEARCH, "Owner")
        self.assertEqual((record["outcome"], record["observed"], r.ask.prompts),
                         ("unknown", "ambiguous: 2 search boxes ('Search', 'Filter items')", []))

    def test_a_search_result_gone_before_the_click_is_searched_for_once_more(self) -> None:
        # Run 20261017-123546, 1.3.6: the dropdown re-rendered and is_disabled() timed out on the
        # result it had found.
        class Gone(FakeElement):
            def is_disabled(self, timeout=None) -> bool:
                raise run.PlaywrightError("Timeout 8000ms exceeded.")
        for results, outcome, searches in (([Gone(), FakeElement()], "match", 2), ([Gone(), Gone()], "unknown", 2)):
            with self.subTest(outcome=outcome):
                with mock.patch.object(run, "search_portal", side_effect=results) as search,                         mock.patch.object(run, "close_search") as close:
                    record, _ = self.act(Screen(), self.SEARCH, self.ENTRA)
                self.assertEqual((record["outcome"], search.call_count, close.call_count), (outcome, searches, 1))
                self.assertEqual(results[1].clicked, 1 if outcome == "match" else 0)

    def test_an_action_gone_before_the_click_is_looked_for_once_more_and_never_clicked_twice(self) -> None:
        # Run 20261017-123546, 1.3.6: the Resource groups list re-rendered after a group was
        # created, and scroll_into_view_if_needed() timed out on the Refresh it had found.
        class Gone(FakeElement):
            def scroll_into_view_if_needed(self, timeout=None) -> None:
                raise run.PlaywrightError("Timeout 8000ms exceeded.")

        class ClickFails(FakeElement):
            def click(self, timeout=None) -> None:
                self.clicked += 1
                raise run.PlaywrightError("Timeout 8000ms exceeded.")
        item = {"kind": "action", "labels": ["Refresh"], "line": 5}
        for found, outcome, looks in (([Gone(), FakeElement()], "match", 2), ([Gone(), Gone()], "unknown", 2),
                                      ([ClickFails(), FakeElement()], "unknown", 1)):     # a click is not redone
            with self.subTest(found=[type(f).__name__ for f in found]):
                with mock.patch.object(run, "find_exact", side_effect=found) as find:
                    record, _ = self.act(Screen(), item, "Refresh")
                self.assertEqual((record["outcome"], find.call_count), (outcome, looks))
                self.assertEqual(found[1].clicked, 1 if outcome == "match" else 0)

    def test_a_search_without_a_scope_is_the_global_search(self) -> None:
        self.assertNotIn("scope", self.SEARCH)                               # steps.json from before scopes
        record, _ = self.act(Screen(), self.SEARCH, self.ENTRA)
        self.assertIn("search box is not on screen", record["observed"])     # search_portal's own reason

    def test_a_chain_from_anywhere_searches_for_its_first_label_when_it_is_not_on_screen(self) -> None:
        # 2.3.19 (#689): 'Navigate to **Private DNS zones** -> ...' run from the Entra ID overview.
        item = {"kind": "navigation", "labels": ["Private DNS zones", "skycraft.internal"], "fromAnywhere": True,
                "line": 1073}
        step = {"id": "9.9.1", "title": "One", "items": [item], "images": []}
        singular = FakeElement()
        # (search results in turn, outcome, the names searched for, searches closed); 2.3.20's
        # 'Load balancers' is the service 'Load balancer'.
        for label, results, outcome, names, closed in (
                ("Private DNS zones", [FakeElement()], "match", ["Private DNS zones"], 0),
                ("Load balancers", [None, singular], "match", ["Load balancers", "Load balancer"], 1),
                ("Load balancers", [None, None], "unknown", ["Load balancers", "Load balancer"], 2),
                ("Overview", [None], "unknown", ["Overview"], 1)):
            with self.subTest(label=label, outcome=outcome):
                r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers("u not there"))
                with mock.patch.object(run, "all_frames", lambda page: [Screen()]), \
                        mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                        mock.patch.object(run, "candidates_on_screen", return_value=[]), \
                        mock.patch.object(run, "search_portal", side_effect=results) as search, \
                        mock.patch.object(run, "close_search") as close:
                    record = self.quietly(lambda: r.act_on_label(step, item, label, from_anywhere=True))
                self.assertEqual((record["outcome"], [c.args[1] for c in search.call_args_list], close.call_count),
                                 (outcome, names, closed))
                if outcome == "match":
                    self.assertEqual(results[-1].clicked, 1)

    def test_a_search_result_the_dropdown_highlights_is_clicked_not_taken_as_set(self) -> None:
        # The block review of #640: a highlighted result reads aria-selected, and 'already set' would leave the dropdown open.
        item = {"kind": "navigation", "labels": ["Private DNS zones", "skycraft.internal"], "fromAnywhere": True,
                "line": 1073}
        step = {"id": "9.9.1", "title": "One", "items": [item], "images": []}
        found = FakeElement()
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        with mock.patch.object(run, "all_frames", lambda page: [Screen()]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]), \
                mock.patch.object(run, "search_portal", return_value=found), \
                mock.patch.object(run, "option_selected", return_value=True):
            record = self.quietly(lambda: r.act_on_label(step, item, "Private DNS zones", from_anywhere=True))
        self.assertEqual((record["outcome"], found.clicked), ("match", 1))

    def test_the_menu_entry_of_the_blade_that_is_shown_is_clicked_all_the_same(self) -> None:
        # 4.4.4 item 1: 'Containers' is the selected entry, and a pane is open on top of its blade (#745).
        item = {"kind": "navigation", "labels": ["Containers"], "line": 327}
        for role in ("menuitem", "treeitem", "link"):
            with self.subTest(role=role):
                entry = ScreenNode(attrs={"role": role, "aria-selected": "true"})
                record, _ = self.act(Screen((role, "Containers", entry)), item, "Containers")
                self.assertEqual((record["outcome"], record["observed"] != "already set", entry.clicked), ("match", True, 1))

    def test_a_selected_choice_of_a_pivot_is_still_not_clicked(self) -> None:
        item = {"kind": "action", "labels": ["All"], "line": 3}
        choice = ScreenNode(attrs={"role": "button", "aria-pressed": "true"})
        record, _ = self.act(Screen(("button", "All", choice)), item, "All")
        self.assertEqual((record["observed"], choice.clicked), ("already set", 0))

    def test_a_label_not_opening_a_chain_from_anywhere_is_never_searched_for(self) -> None:
        item = {"kind": "navigation", "labels": ["Settings", "Locks"], "line": 9}
        with mock.patch.object(run, "search_portal") as search:
            record, _ = self.act(Screen(), item, "Settings", answers=("u not there",))
        self.assertEqual((record["outcome"], search.call_count), ("unknown", 0))

    UPN = {"kind": "field", "label": "User principal name", "value": "x", "line": 4}
    UPN_VALUE = "malfurion.stormrage@contoso.onmicrosoft.com"

    def upn_screen(self, shown: str, offered=(), read_only: bool = False) -> tuple[Screen, ScreenNode, ScreenNode]:
        """The Portal's 'User principal name': a labelled <div> holding a text box, an '@' and a
        domain combo box showing `shown`; opening the combo box lists `offered`."""
        local = ScreenNode(tag="input", read_only=read_only)
        domain = ScreenNode(attrs={"role": "combobox"}, text=shown)
        screen = Screen()

        def open_list() -> None:
            for name in offered:
                screen.add(("option", name, ScreenNode(on_click=lambda name=name: setattr(domain, "text", name))))
        domain.on_click = open_list
        container = ScreenNode(children=Screen(("textbox", "", local), ("text", "@", ScreenNode(interactive=False)),
                                               ("combobox", "", domain)))
        screen.add(("label", "User principal name", container),
                   ("textbox", "User principal name", local))   # the container still wins: it holds the domain
        return screen, local, domain

    def test_a_user_principal_name_is_split_over_name_and_domain(self) -> None:
        screen, local, domain = self.upn_screen("Contoso.onmicrosoft.com")    # preselected, other case
        record, _ = self.act(screen, self.UPN, "User principal name", value=self.UPN_VALUE)
        self.assertEqual((record["outcome"], local.filled, domain.clicked), ("match", ["malfurion.stormrage"], 0))

    def test_a_read_only_name_box_stops_the_form_before_the_domain_is_picked(self) -> None:
        # #213: the domain used to be picked first, so a form reported as not filled had been changed.
        screen, local, domain = self.upn_screen("fabrikam.example", offered=["fabrikam.example", "contoso.onmicrosoft.com"],
                                                read_only=True)
        record, _ = self.act(screen, self.UPN, "User principal name", value=self.UPN_VALUE)
        self.assertEqual((record["outcome"], local.filled, domain.clicked, domain.text),
                         ("unknown", [], 0, "fabrikam.example"))
        self.assertIn("read-only", record["observed"])

    def test_a_domain_not_shown_is_picked_from_the_combo_box(self) -> None:
        screen, local, domain = self.upn_screen("fabrikam.example", offered=["fabrikam.example", "CONTOSO.onmicrosoft.com"])
        record, _ = self.act(screen, self.UPN, "User principal name", value=self.UPN_VALUE)
        self.assertEqual((record["outcome"], local.filled, domain.clicked), ("match", ["malfurion.stormrage"], 1))
        self.assertEqual(domain.text, "CONTOSO.onmicrosoft.com")

    def test_a_domain_not_offered_is_unknown_and_nothing_is_typed(self) -> None:
        screen, local, _ = self.upn_screen("fabrikam.example", offered=["fabrikam.example"])
        record, _ = self.act(screen, self.UPN, "User principal name", value=self.UPN_VALUE)
        self.assertEqual((record["outcome"], local.filled), ("unknown", []))     # the domain comes first
        self.assertIn("the domain combo box: option 'contoso.onmicrosoft.com' not found", record["observed"])

    def test_a_domain_option_that_does_not_take_is_unknown(self) -> None:
        screen, _, domain = self.upn_screen("fabrikam.example", offered=["contoso.onmicrosoft.com"])
        domain.on_click = lambda: screen.add(("option", "contoso.onmicrosoft.com", ScreenNode()))   # clicking it changes nothing
        record, _ = self.act(screen, self.UPN, "User principal name", value=self.UPN_VALUE)
        self.assertEqual(record["outcome"], "unknown")
        self.assertIn("was clicked, but the field shows 'fabrikam.example'", record["observed"])

    def test_a_domain_the_field_shows_late_is_waited_for(self) -> None:
        screen, local, domain = self.upn_screen("fabrikam.example")
        option = ScreenNode(on_click=lambda: setattr(domain, "later", (3, "contoso.onmicrosoft.com")))
        domain.on_click = lambda: screen.add(("option", "contoso.onmicrosoft.com", option))
        record, _ = self.act(screen, self.UPN, "User principal name", value=self.UPN_VALUE)
        self.assertEqual((record["outcome"], option.clicked, local.filled), ("match", 1, ["malfurion.stormrage"]))

    def test_a_column_sort_button_or_a_plain_button_is_never_a_field(self) -> None:
        # Step 1.1.4 on the Users list: the 'User principal name' column header sorts the list.
        for role, node in (("label", ScreenNode(tag="button", in_header=True)),       # sort button
                           ("label", ScreenNode(tag="button")),                       # plain button
                           ("label", ScreenNode(attrs={"role": "button"})),           # role=button
                           ("combobox", ScreenNode(attrs={"role": "combobox"}, in_header=True))):
            with self.subTest(role=role, attrs=node.attrs, in_header=node.in_header):
                screen = Screen((role, "User principal name", node))
                record, r = self.act(screen, self.UPN, "User principal name", value=self.UPN_VALUE)
                self.assertEqual((record["outcome"], node.clicked, len(r.ask.prompts)), ("unknown", 0, 1))
                self.assertEqual(record["observed"], "no answer (input closed)")   # asked, not 'option not found'

    def test_the_field_test_runs_in_the_lookup_once_per_locator_not_once_per_element(self) -> None:
        header, area = ScreenNode(tag="button", in_header=True), ScreenNode(tag="textarea")
        screen = Screen(("label", "Group description", header), ("label", "Group description", area))
        ScreenLocator.evaluated_all = []
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIs(run.find_field(FakePage(), "Group description"), area)
        self.assertEqual(ScreenLocator.evaluated_all, [run.FIELD_CANDIDATES_JS])
        self.assertFalse(hasattr(run, "can_be_field"))

    def test_an_element_the_field_test_rejects_is_never_inspected_or_waited_on(self) -> None:
        header = ScreenNode(tag="button", in_header=True)
        header.is_visible = lambda: (_ for _ in ()).throw(AssertionError("looked at a non-field"))
        screen = Screen(("label", "Group description", header))
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIsNone(run.find_field(FakePage(), "Group description"))

    def test_when_the_field_test_cannot_run_every_element_is_kept(self) -> None:
        area, header = ScreenNode(tag="textarea"), ScreenNode(tag="button", in_header=True)
        looked_at: list[str] = []
        header.is_visible = lambda: looked_at.append("header") or True
        screen = Screen(("label", "Group description", area), ("label", "Group description", header))
        self.addCleanup(setattr, ScreenLocator, "evaluate_all_fails", False)
        ScreenLocator.evaluate_all_fails = True
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIs(run.find_field(FakePage(), "Group description"), area)
        self.assertEqual(looked_at, ["header"])

    DESCRIPTION = {"kind": "field", "label": "Group description", "value": "x", "line": 6}

    def test_of_several_labelled_elements_the_one_that_takes_a_value_is_the_field(self) -> None:
        # Step 1.1.6, New Group: the text area and the info icon next to its label share the name.
        for info in (ScreenNode(tag="button", attrs={"aria-expanded": "false"}),   # a callout button
                     ScreenNode(tag="i"),                                           # an icon container
                     ScreenNode(tag="button", attrs={"aria-haspopup": "true"})):   # opens a callout
            with self.subTest(info=info.attrs, tag=info.tag):
                area = ScreenNode(tag="textarea")
                screen = Screen(("label", "Group description", area), ("label", "Group description", info))
                record, _ = self.act(screen, self.DESCRIPTION, "Group description", value="Admins of SkyCraft")
                self.assertEqual((record["outcome"], area.filled, info.clicked), ("match", ["Admins of SkyCraft"], 0))

    def test_a_button_that_opens_a_list_wins_only_when_nothing_takes_a_value(self) -> None:
        dropdown = ScreenNode(tag="button", attrs={"aria-haspopup": "listbox"})
        icon = ScreenNode(tag="button", attrs={"aria-expanded": "false"})
        with mock.patch.object(run, "all_frames", lambda page: [Screen(("label", "Group type", dropdown),
                                                                     ("label", "Group type", icon))]):
            self.assertIs(run.find_exact(FakePage(), "Group type", field=True), dropdown)

    def test_a_radio_and_a_combo_box_of_one_name_are_resolved_to_the_combo_box(self) -> None:
        # Step 2.1.10, Add peering: Peering type's radio and the remote network's combo box are both
        # named 'Virtual network' (#730).
        radio = ScreenNode(tag="input", attrs={"type": "radio"})
        combo = ScreenNode(attrs={"role": "combobox"})
        with mock.patch.object(run, "all_frames", lambda page: [Screen(("label", "Virtual network", radio),
                                                                     ("label", "Virtual network", combo))]):
            self.assertIs(run.find_exact(FakePage(), "Virtual network", field=True), combo)

    def test_two_radios_of_one_name_stay_ambiguous(self) -> None:
        screen = Screen(("label", "Peering type", ScreenNode(tag="input", attrs={"type": "radio"})),
                        ("label", "Peering type", ScreenNode(tag="input", attrs={"type": "radio"})))
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            with self.assertRaises(run.Ambiguous):
                run.find_exact(FakePage(), "Peering type", field=True)

    def test_of_two_equal_fields_the_one_in_the_frame_of_the_last_field_wins(self) -> None:
        # Step 2.1.8: the Add a subnet pane and the Create virtual network form behind it each have
        # a 'Starting address' (#730).
        behind = ScreenNode(tag="input", attrs={"type": "text", "frame-url": "https://sandbox-1/x"})
        pane = ScreenNode(tag="input", attrs={"type": "text", "frame-url": "https://sandbox-2/x"})
        screen = Screen(("label", "Starting address", behind), ("label", "Starting address", pane))
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIs(run.find_exact(FakePage(), "Starting address", field=True,
                                         prefer_frame="https://sandbox-2/x"), pane)
            with self.assertRaises(run.Ambiguous):
                run.find_exact(FakePage(), "Starting address", field=True)
            with self.assertRaises(run.Ambiguous):      # both in the preferred frame: still a guess
                run.find_exact(FakePage(), "Starting address", field=True, prefer_frame="https://sandbox-3/x")

    def test_two_fields_of_one_label_stay_ambiguous_and_say_what_they_are(self) -> None:
        screen = Screen(("label", "Group description", ScreenNode(tag="textarea")),
                        ("label", "Group description", ScreenNode(tag="input", attrs={"type": "text"})),
                        ("label", "Group description", ScreenNode(tag="button", attrs={"aria-haspopup": "true"})))
        record, _ = self.act(screen, self.DESCRIPTION, "Group description", value="x")
        self.assertEqual(record["outcome"], "unknown")
        self.assertEqual(record["observed"], "ambiguous: 3 visible elements match (textarea, input[type=text], button) "
                                             "named 'Group description'")

    def test_an_element_that_cannot_be_inspected_keeps_the_match_ambiguous(self) -> None:
        screen = Screen(("label", "Group description", ScreenNode(tag="textarea")),
                        ("label", "Group description", ScreenNode(tag="input", uninspectable=True)))
        record, _ = self.act(screen, self.DESCRIPTION, "Group description", value="x")
        self.assertEqual((record["outcome"], record["observed"]),
                         ("unknown", "ambiguous: 2 visible elements match (textarea, ?) named 'Group description'"))

    def test_a_contenteditable_element_takes_a_value(self) -> None:
        editor = ScreenNode(editable=True)
        callout = ScreenNode(tag="button", attrs={"aria-haspopup": "true"})
        with mock.patch.object(run, "all_frames", lambda page: [Screen(("label", "Group description", editor),
                                                                     ("label", "Group description", callout))]):
            self.assertIs(run.find_exact(FakePage(), "Group description", field=True), editor)

    def test_a_button_that_opens_a_list_is_a_field(self) -> None:
        for attrs, controls_role in (({"aria-haspopup": "listbox"}, ""), ({"aria-haspopup": "true"}, ""),
                                     ({"aria-haspopup": "menu"}, ""),
                                     ({"aria-expanded": "false", "aria-controls": "list"}, "listbox"),
                                     ({"aria-expanded": "false", "aria-owns": "list"}, "menu")):
            with self.subTest(attrs=attrs):
                dropdown = ScreenNode(tag="button", attrs=attrs, controls_role=controls_role)
                with mock.patch.object(run, "all_frames", lambda page: [Screen(("label", "Group type", dropdown))]):
                    self.assertIs(run.find_exact(FakePage(), "Group type", field=True), dropdown)

    def test_aria_expanded_alone_does_not_make_a_button_a_field(self) -> None:
        for attrs, controls_role in (({"aria-expanded": "false"}, ""),                         # an info callout
                                     ({"aria-expanded": "false", "aria-controls": "tip"}, "dialog")):
            with self.subTest(attrs=attrs):
                button = ScreenNode(tag="button", attrs=attrs, controls_role=controls_role)
                with mock.patch.object(run, "all_frames", lambda page: [Screen(("label", "Group type", button))]):
                    self.assertIsNone(run.find_exact(FakePage(), "Group type", field=True))

    PASSWORD = {"kind": "field", "label": "Auto-generate password", "value": "☐ Unchecked", "line": 7}
    INTERCEPTED = run.PlaywrightError(
        'Timeout 2000ms exceeded.\n  - <i data-icon-name="CheckMark" class="ms-Checkbox-checkmark"> from '
        '<label for="checkbox-72" class="ms-Checkbox-label"> subtree intercepts pointer events')

    def check_box(self, label_toggles: bool = True, has_label: bool = True, error=None):
        """Step 1.1.2's Fluent UI check box, ticked, whose tick mark intercepts the click."""
        box = ScreenNode(tag="input", attrs={"role": "checkbox", "type": "checkbox", "id": "checkbox-72"},
                         checked=True, check_error=error or self.INTERCEPTED)
        if has_label:
            box.label = ScreenNode(on_click=(lambda: setattr(box, "checked", not box.checked)) if label_toggles else None,
                                   label_for=box)
        return Screen(("checkbox", "Auto-generate password", box)), box

    def test_an_intercepted_check_box_is_set_through_its_label_once(self) -> None:
        screen, box = self.check_box()
        record, r = self.act(screen, self.PASSWORD, "Auto-generate password", value="☐ Unchecked")
        self.assertEqual((record["outcome"], box.checked, box.label.clicked, r.ask.prompts), ("match", False, 1, []))

    def test_a_label_click_that_does_not_take_is_unknown_and_never_repeated(self) -> None:
        screen, box = self.check_box(label_toggles=False)
        record, _ = self.act(screen, self.PASSWORD, "Auto-generate password", value="☐ Unchecked")
        self.assertEqual((record["outcome"], box.checked, box.label.clicked), ("unknown", True, 1))
        self.assertIn("its label was clicked to make it unchecked, but it is still checked", record["observed"])

    def test_an_intercepted_check_box_without_a_label_is_unknown(self) -> None:
        screen, box = self.check_box(has_label=False)
        record, _ = self.act(screen, self.PASSWORD, "Auto-generate password", value="☐ Unchecked")
        self.assertEqual((record["outcome"], box.checked), ("unknown", True))
        self.assertIn("was intercepted (Timeout 2000ms exceeded.), and it has no label to click", record["observed"])

    def test_a_label_that_is_not_the_one_for_this_input_is_never_clicked(self) -> None:
        for case, why in (("two", "it has 2 labels on screen, not one"),
                          ("other", "its label belongs to another control"),
                          ("link", "its label holds a link, which a click could follow")):
            with self.subTest(case=case):
                screen, box = self.check_box()
                if case == "two":
                    box.more_labels = [ScreenNode(label_for=box)]
                elif case == "other":
                    box.label.label_for = ScreenNode()
                else:
                    box.label.has_link = True
                record, _ = self.act(screen, self.PASSWORD, "Auto-generate password", value="☐ Unchecked")
                self.assertEqual((record["outcome"], box.checked, box.label.clicked), ("unknown", True, 0))
                self.assertIn(f"was intercepted (Timeout 2000ms exceeded.), and {why}", record["observed"])

    def test_a_late_click_is_waited_for_and_not_toggled_back(self) -> None:
        screen, box = self.check_box()
        box.flips_after = 3                                              # the 4th read shows it cleared
        record, r = self.act(screen, self.PASSWORD, "Auto-generate password", value="☐ Unchecked")
        self.assertEqual((record["outcome"], box.checked, box.label.clicked), ("match", False, 0))

    def test_any_other_check_box_failure_does_not_click_the_label(self) -> None:
        screen, box = self.check_box(error=run.PlaywrightError("Element is not attached to the DOM"))
        record, _ = self.act(screen, self.PASSWORD, "Auto-generate password", value="☐ Unchecked")
        self.assertEqual((record["outcome"], box.label.clicked), ("unknown", 0))
        self.assertIn("Element is not attached to the DOM", record["observed"])

    def test_a_read_only_field_is_unknown_at_once(self) -> None:
        field = ScreenNode(tag="input", read_only=True)
        screen = Screen(("textbox", "Mail nickname", field))
        record, _ = self.act(screen, dict(self.UPN, label="Mail nickname"), "Mail nickname", value="malfurion")
        self.assertEqual((record["outcome"], record["observed"], field.filled),
                         ("unknown", "read-only: 'Mail nickname'", []))
        field.text = "malfurion"                                   # read-only, but already right
        record, _ = self.act(screen, dict(self.UPN, label="Mail nickname"), "Mail nickname", value="malfurion")
        self.assertEqual((record["outcome"], record["observed"]), ("match", "already set"))

    def test_a_domain_offered_twice_is_ambiguous(self) -> None:
        screen, local, _ = self.upn_screen("fabrikam.example", offered=["contoso.onmicrosoft.com"] * 2)
        record, _ = self.act(screen, self.UPN, "User principal name", value=self.UPN_VALUE)
        self.assertEqual((record["outcome"], local.filled), ("unknown", []))
        self.assertTrue(record["observed"].startswith("Ambiguous: 2 visible elements match"), record["observed"])

    def test_options_are_looked_up_in_the_list_the_combo_box_controls(self) -> None:
        screen, local, domain = self.upn_screen("fabrikam.example")
        elsewhere = ScreenNode()
        screen.add(("option", "contoso.onmicrosoft.com", elsewhere))       # another list on the page
        in_list = ScreenNode(on_click=lambda: setattr(domain, "text", "contoso.onmicrosoft.com"))
        listbox = ScreenNode(attrs={"id": "domains"}, children=Screen())
        domain.attrs["aria-controls"] = "domains"
        domain.on_click = lambda: (screen.add(("listbox", "", listbox)),
                                   listbox.children.add(("option", "contoso.onmicrosoft.com", in_list)))
        record, _ = self.act(screen, self.UPN, "User principal name", value=self.UPN_VALUE)
        self.assertEqual((record["outcome"], in_list.clicked, elsewhere.clicked), ("match", 1, 0))
        self.assertEqual(local.filled, ["malfurion.stormrage"])

    def test_a_labelled_container_with_one_text_box_fills_it(self) -> None:
        inner = ScreenNode(tag="input")
        screen = Screen(("label", "Display name", ScreenNode(children=Screen(("textbox", "", inner)))))
        record, _ = self.act(screen, dict(self.UPN, label="Display name"), "Display name", value="Malfurion")
        self.assertEqual((record["outcome"], inner.filled), ("match", ["Malfurion"]))

    def test_any_other_labelled_container_is_unknown(self) -> None:
        screen = Screen(("label", "Display name", ScreenNode(children=Screen(("textbox", "", ScreenNode(tag="input")),
                                                                             ("textbox", "", ScreenNode(tag="input"))))))
        record, _ = self.act(screen, dict(self.UPN, label="Display name"), "Display name", value="Malfurion")
        self.assertEqual(record["outcome"], "unknown")
        self.assertIn("holds 2 text box(es), 0 combo box(es) and 0 radio(s)", record["observed"])

    def expiry(self):
        """4.4.3's Expiry time: a date box, a time box and a time zone combo box under one label."""
        date, time_, zone = ScreenNode(tag="input"), ScreenNode(tag="input"), ScreenNode(attrs={"role": "combobox"})
        group = ScreenNode(children=Screen(("textbox", "", date), ("textbox", "", time_), ("combobox", "", zone)))
        return Screen(("label", "Expiry time", group)), date, time_, zone

    def test_a_date_and_a_time_box_under_one_label_take_the_two_parts_of_the_value(self) -> None:
        screen, date, time_, zone = self.expiry()
        record, _ = self.act(screen, dict(self.UPN, label="Expiry time"), "Expiry time", value="12/24/2026 3:07:09 PM")
        self.assertEqual((record["outcome"], date.filled, time_.filled), ("match", ["12/24/2026"], ["3:07:09 PM"]))
        self.assertEqual((date.pressed, time_.pressed, zone.clicked, zone.filled), (["Tab"], ["Tab"], 0, []))

    def test_two_boxes_and_a_value_of_one_word_stay_unknown(self) -> None:
        screen, date, time_, _ = self.expiry()
        record, _ = self.act(screen, dict(self.UPN, label="Expiry time"), "Expiry time", value="12/24/2026")
        self.assertEqual((record["outcome"], date.filled, time_.filled), ("unknown", [], []))

    PERFORMANCE = {"kind": "field", "label": "Performance", "value": "x", "line": 8}

    @staticmethod
    def radio(name: str, native: bool = True, checked: bool = False) -> tuple[str, str, ScreenNode]:
        """One option of a radio group, as Fluent UI's ChoiceGroup draws it (native: an
        <input type=radio> named by its <label for>) or as a [role=radio] element that carries
        aria-checked; either way get_by_role('radio') finds it and aria_snapshot() names it."""
        attrs = {"type": "radio", "id": f"choice-{name}"} if native else {"role": "radio"}
        node = ScreenNode(tag="input" if native else "div", attrs=attrs, checked=checked,
                          tree=snapshot_line("radio", name, "[checked]" if checked else ""))
        return "radio", name, node

    def radio_group(self, *options, extra=()) -> tuple[Screen, list[ScreenNode]]:
        """A storage account's 'Performance': a [role=radiogroup] labelled by the field's label,
        holding `options` (radio()) and anything in `extra`."""
        group = ScreenNode(attrs={"role": "radiogroup"}, children=Screen(*options, *extra))
        return Screen(("label", "Performance", group)), [node for _, _, node in options]

    def test_a_radio_group_picks_the_radio_named_as_the_value(self) -> None:
        for native in (True, False):
            for value in ("Premium", "  premium "):              # regardless of case and surrounding spaces
                with self.subTest(native=native, value=value):
                    screen, (standard, premium) = self.radio_group(self.radio("Standard", native, checked=True),
                                                                   self.radio("Premium", native))
                    record, r = self.act(screen, self.PERFORMANCE, "Performance", value=value)
                    self.assertEqual((record["outcome"], record["observed"], r.ask.prompts),
                                     ("match", "Performance", []))
                    self.assertEqual((premium.checked, standard.clicked, premium.clicked), (True, 0, 0))

    def test_a_radio_already_selected_is_already_set(self) -> None:
        screen, (standard, premium) = self.radio_group(self.radio("Standard", checked=True), self.radio("Premium"))
        standard.check_error = AssertionError("set_checked() called on the radio already selected")
        record, _ = self.act(screen, self.PERFORMANCE, "Performance", value="standard")
        self.assertEqual((record["outcome"], record["observed"], premium.checked), ("match", "already set", False))

    def test_an_intercepted_radio_is_selected_through_its_label(self) -> None:
        screen, (standard, premium) = self.radio_group(self.radio("Standard", checked=True), self.radio("Premium"))
        premium.check_error = self.INTERCEPTED
        premium.label = ScreenNode(on_click=lambda: setattr(premium, "checked", True), label_for=premium)
        record, _ = self.act(screen, self.PERFORMANCE, "Performance", value="Premium")
        self.assertEqual((record["outcome"], premium.checked, premium.label.clicked), ("match", True, 1))

    ENFORCEMENT = {"kind": "field", "label": "Policy enforcement", "value": "x", "line": 8}

    def enforcement(self, groups: int = 1) -> tuple[Screen, list[ScreenNode], list[ScreenNode]]:
        """Run B's blade-1.3.5: a <label>, a wrapper <div> and `groups` radiogroup(s) of one name,
        'Default (enforcement)' selected among Default, Do not enforce and Enroll."""
        screen = Screen(("label", "Policy enforcement", ScreenNode(tag="label")),
                        ("label", "Policy enforcement", ScreenNode(tag="div")))
        radios, groupnodes = [], []
        for _ in range(groups):
            options = [self.radio("Default (enforcement)", checked=True), self.radio("Do not enforce"),
                       self.radio("Enroll")]
            group = ScreenNode(attrs={"role": "radiogroup"}, children=Screen(*options))
            screen.add(("label", "Policy enforcement", group))
            radios.append([node for _, _, node in options])
            groupnodes.append(group)
        return screen, radios[0], groupnodes

    def test_policy_enforcement_label_div_and_radiogroup_take_the_radiogroup(self) -> None:
        screen, radios, _ = self.enforcement()
        radios[0].check_error = AssertionError("set_checked() called on the radio already selected")
        record, _ = self.act(screen, self.ENFORCEMENT, "Policy enforcement", value="Default (enforcement)")
        self.assertEqual((record["outcome"], record["observed"]), ("match", "already set"))

    def test_do_not_enforce_is_selected(self) -> None:
        screen, radios, _ = self.enforcement()
        record, _ = self.act(screen, self.ENFORCEMENT, "Policy enforcement", value="Do not enforce")
        self.assertEqual((record["outcome"], radios[1].checked, radios[2].checked), ("match", True, False))

    def test_two_radiogroups_of_the_name_stay_ambiguous(self) -> None:
        screen, radios, _ = self.enforcement(groups=2)
        record, _ = self.act(screen, self.ENFORCEMENT, "Policy enforcement", value="Do not enforce")
        self.assertEqual(record["outcome"], "unknown")
        self.assertIn("4 visible elements match", record["observed"])
        self.assertFalse(radios[1].checked)

    def test_a_radio_group_without_the_value_names_its_options(self) -> None:
        screen, radios = self.radio_group(self.radio("Standard", checked=True), self.radio("Premium"))
        record, _ = self.act(screen, self.PERFORMANCE, "Performance", value="Hot (for daily use)")
        self.assertEqual((record["outcome"], [radio.checked for radio in radios]), ("unknown", [True, False]))
        self.assertEqual(record["observed"], "LookupError: no radio is named 'Hot (for daily use)'; "
                                             "the options are 'Standard', 'Premium'")

    def test_two_radios_of_the_value_are_ambiguous(self) -> None:
        screen, radios = self.radio_group(self.radio("Standard"), self.radio("standard"), self.radio("Premium"))
        record, _ = self.act(screen, self.PERFORMANCE, "Performance", value="Standard")
        self.assertEqual((record["outcome"], [radio.checked for radio in radios]), ("unknown", [False, False, False]))
        self.assertEqual(record["observed"], "Ambiguous: 2 radios match 'Standard'")

    def test_a_radio_group_with_a_text_box_picks_a_radio_and_never_types(self) -> None:
        # An 'Other' option with its own text box: the value still names a radio.
        box = ScreenNode(tag="input")
        screen, radios = self.radio_group(self.radio("Standard"), self.radio("Other"), extra=[("textbox", "", box)])
        record, _ = self.act(screen, self.PERFORMANCE, "Performance", value="Other")
        self.assertEqual((record["outcome"], [radio.checked for radio in radios], box.filled),
                         ("match", [False, True], []))
        box = ScreenNode(tag="input")
        screen, radios = self.radio_group(self.radio("Standard"), self.radio("Other"), extra=[("textbox", "", box)])
        record, _ = self.act(screen, self.PERFORMANCE, "Performance", value="Premium")
        self.assertEqual((record["outcome"], [radio.checked for radio in radios], box.filled),
                         ("unknown", [False, False], []))
        self.assertEqual(record["observed"], "LookupError: no radio is named 'Premium'; "
                                             "the options are 'Standard', 'Other'")

    def test_a_user_principal_name_beside_a_radio_is_no_field(self) -> None:
        local, domain = ScreenNode(tag="input"), ScreenNode(attrs={"role": "combobox"}, text="contoso.onmicrosoft.com")
        _, _, radio = self.radio("Invite")
        container = ScreenNode(children=Screen(("textbox", "", local), ("combobox", "", domain),
                                               ("radio", "Invite", radio)))
        screen = Screen(("label", "User principal name", container))
        record, _ = self.act(screen, self.UPN, "User principal name", value=self.UPN_VALUE)
        self.assertEqual((record["outcome"], local.filled, domain.clicked, radio.checked), ("unknown", [], 0, False))
        self.assertIn("holds 1 text box(es), 1 combo box(es) and 1 radio(s)", record["observed"])

    STANDARD = "Standard: Recommended for most scenarios (general-purpose v2 account)"
    PREMIUM = "Premium: Recommended for scenarios that require low latency."

    def test_a_value_names_a_radio_by_the_part_before_its_colon(self) -> None:
        # Step 4.1.2: the Portal names the radios after their description.
        screen, (standard, premium) = self.radio_group(self.radio(self.STANDARD), self.radio(self.PREMIUM))
        record, _ = self.act(screen, self.PERFORMANCE, "Performance", value=" standard ")
        self.assertEqual((record["outcome"], standard.checked, premium.checked), ("match", True, False))
        record, _ = self.act(screen, self.PERFORMANCE, "Performance", value="Standard")
        self.assertEqual((record["outcome"], record["observed"]), ("match", "already set"))

    def test_a_value_names_a_radio_followed_by_its_description(self) -> None:
        # Step 4.1.2 on the React form (#657): no colon, and the group is reached by its role.
        options = (self.radio(self.STANDARD.replace(":", "")), self.radio(self.PREMIUM.replace(":", "")))
        group = ScreenNode(attrs={"role": "radiogroup"}, children=Screen(*options))
        standard, premium = (node for _, _, node in options)
        record, _ = self.act(Screen(("radiogroup", "Performance", group)), self.PERFORMANCE, "Performance",
                             value="Premium")
        self.assertEqual((record["outcome"], standard.checked, premium.checked), ("match", False, True))

    def test_a_description_match_needs_a_capital_and_comes_last(self) -> None:
        names = ["Standard Recommended for most", "Premium Recommended", "Standardized storage"]
        self.assertEqual(run.radio_matches(names, "standard"), [0])
        self.assertEqual(run.radio_matches(["Standard lowercase"], "Standard"), [])
        self.assertEqual(run.radio_matches(["Standard Recommended", "Standard"], "Standard"), [1])

    def test_two_links_of_one_name_are_told_apart_by_the_place_the_guide_names(self) -> None:
        # Step 2.2.10 item 4 (#703): 'Create new' under the resource group and under the public IP.
        class Box:
            def __init__(self, y: float | None) -> None:
                self.y = y

            def bounding_box(self) -> dict | None:
                return None if self.y is None else {"x": 0, "y": self.y, "width": 80, "height": 20}

        resource_group, public_ip, tags = Box(100), Box(400), Box(900)
        place = [Box(380)]
        with mock.patch.object(run, "visible_across_frames", lambda page, make, anywhere=False: place):
            self.assertIs(run.nearest_below(None, "Public IP address (IPv4)", [resource_group, public_ip]), public_ip)
            self.assertIs(run.nearest_below(None, "x", [public_ip, resource_group, tags]), public_ip)
            self.assertIsNone(run.nearest_below(None, "x", [resource_group]))       # nothing below the place
            self.assertIsNone(run.nearest_below(None, "x", [Box(400), Box(401)]))    # a tie
            self.assertIsNone(run.nearest_below(None, "x", [Box(None), Box(None)]))
            choose = run.below_place(None, "x")
            self.assertIs(choose([resource_group, public_ip], False), public_ip)
        with mock.patch.object(run, "visible_across_frames", lambda page, make, anywhere=False: []):
            self.assertIsNone(run.nearest_below(None, "x", [resource_group, public_ip]))      # not on screen
        for marks, expected in (([Box(380), Box(385)], public_ip),       # a label and its tooltip: both agree
                                ([Box(10), Box(380)], None)):             # two places that pick different links
            with mock.patch.object(run, "visible_across_frames", lambda page, make, anywhere=False, m=marks: m):
                self.assertIs(run.nearest_below(None, "x", [resource_group, public_ip]), expected)

    def access_policy_pane(self, with_stored: bool = True):
        """The container's Access policy pane (4.4.3, #745): the stored access policy button is named
        'Add stored access policy' and shows '+ Add policy'; the immutable storage one is named
        'Add policy'. Returns (screen, stored, immutable)."""
        stored = ScreenNode(attrs={"aria-label": "+ Add policy"})
        immutable = ScreenNode()
        entries = [("heading", "Stored access policies", ScreenNode(interactive=False))]
        entries += [("button", "Add stored access policy", stored)] if with_stored else []
        entries += [("heading", "Immutable blob storage", ScreenNode(interactive=False)),
                    ("button", "Add policy", immutable), ("text", "Add policy", ScreenNode())]
        if with_stored:
            entries.append(("text", "Add policy", ScreenNode()))
        return Screen(*entries), stored, immutable

    def test_a_control_under_a_named_heading_is_the_one_in_that_section_not_the_other_sections_of_its_name(self) -> None:
        # Step 4.4.3 item 7: the run clicked the immutable storage '+ Add policy' (a legal hold), because
        # it was the only button that the name 'Add policy' matched.
        screen, stored, immutable = self.access_policy_pane()
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIs(run.find_exact(FakePage(), "+ Add policy", within="Stored access policies"), stored)
            self.assertIs(run.find_exact(FakePage(), "+ Add policy", within="Immutable blob storage"), immutable)

    def test_a_section_without_the_control_never_gives_another_sections(self) -> None:
        screen, _, immutable = self.access_policy_pane(with_stored=False)
        immutable.past_section = True      # it sits after the end of the 'Stored access policies' section
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIsNone(run.find_exact(FakePage(), "+ Add policy", within="Stored access policies"))

    def test_a_place_that_is_no_heading_leaves_the_lookup_as_it_was(self) -> None:
        # 'Under **Settings**' names a menu group, not a heading: the control is taken as before.
        control = ScreenNode()
        screen = Screen(("button", "Networking", control))
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIs(run.find_exact(FakePage(), "Networking", within="Settings"), control)

    def test_a_control_next_to_a_text_is_the_one_in_the_container_that_holds_it(self) -> None:
        # Step 4.4.5 item 4: the Access keys page has a Rotate key button per key, so 'Rotate key' was ambiguous.
        key1, key2 = ScreenNode(), ScreenNode()
        key1.around, key2.around = "key1 Last rotated", "key2 Last rotated"
        screen = Screen(("button", "Rotate key", key1), ("button", "Rotate key", key2))
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIs(run.find_exact(FakePage(), "Rotate key", near="key1"), key1)
            self.assertIs(run.find_exact(FakePage(), "Rotate key", near="key2"), key2)
            with self.assertRaises(run.Ambiguous):
                run.find_exact(FakePage(), "Rotate key")

    def test_no_container_that_tells_the_controls_apart_finds_nothing_never_a_page_wide_match(self) -> None:
        screen = Screen(("button", "Rotate key", ScreenNode()), ("button", "Rotate key", ScreenNode()))
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIsNone(run.find_exact(FakePage(), "Rotate key", near="key1"))
        lone = ScreenNode()
        with mock.patch.object(run, "all_frames", lambda page: [Screen(("button", "Manage", lone))]):
            self.assertIsNone(run.find_exact(FakePage(), "Manage", near="Public network access"))
            self.assertIs(run.find_exact(FakePage(), "Manage"), lone)

    def test_the_named_neighbours_control_missing_leaves_the_item_unresolved_with_no_click_on_another(self) -> None:
        # Review of 9960534: with key1's control missing and key2's visible, 'next to key1' took key2's.
        key2 = ScreenNode()
        key2.around = "key2 Last rotated"
        screen = Screen(("button", "Rotate key", key2))
        item = {"kind": "action", "labels": ["Rotate key"], "nextTo": "key1", "line": 1}
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIsNone(run.find_exact(FakePage(), "Rotate key", near="key1"))
        record, r = self.act(screen, item, "Rotate key")
        self.assertEqual((record["outcome"], key2.clicked), ("unknown", 0))

    def test_a_named_row_without_the_control_leaves_the_item_unresolved_with_no_click_on_another_row(self) -> None:
        # Review of 9960534: a missing named row resolved to another row's lone menu button.
        other = ScreenNode()
        screen = Screen(("row", "Select row $logs Private Available",
                         ScreenNode(children=Screen(("rowheader", "$logs", ScreenNode()), ("button", "...", other)))))
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIsNone(run.find_exact(FakePage(), "...", row="dev-assets"))
        item = {"kind": "action", "labels": ["...", "Access policy"], "row": "dev-assets", "line": 1}
        record, _ = self.act(screen, item, "...")
        self.assertEqual((record["outcome"], other.clicked), ("unknown", 0))

    def test_a_scoped_item_that_is_not_found_is_never_given_to_a_recording_or_a_page_wide_name(self) -> None:
        wrong = ScreenNode()
        screen = Screen(("button", "Rotate key", wrong))
        item = {"kind": "action", "labels": ["Rotate key"], "nextTo": "key1", "line": 1}
        with mock.patch.object(run, "decide", side_effect=lambda *a: run.Decision(kind="skip", decided_by="human")) as decided:
            self.act(screen, item, "Rotate key")
        self.assertEqual([type(d) for d in decided.call_args.args[4]], [run.HumanDecider])

    def test_a_destructive_control_next_to_a_text_is_clicked_only_when_a_person_confirms_it(self) -> None:
        # Review of 25f6604: the lookup can hand over key2's button for key1, so it never clicks on its own.
        for label in ("Rotate key", "Delete", "Regenerate"):
            for answers, clicks in ((["y"], 1), (["n"], 0), ([""], 0), ([], 0)):
                with self.subTest(label=label, answers=answers):
                    node = ScreenNode()
                    node.around = "key1 Last rotated"
                    item = {"kind": "action", "labels": [label], "nextTo": "key1", "line": 1}
                    record, r = self.act(Screen(("button", label, node)), item, label, answers=answers)
                    self.assertEqual((record["outcome"], node.clicked), ("match" if clicks else "unknown", clicks))
                    self.assertEqual(len(r.ask.prompts), 1)

    def test_a_person_s_pick_for_a_missing_neighbour_is_confirmed_too(self) -> None:
        key2 = ScreenNode()
        item = {"kind": "action", "labels": ["Rotate key"], "nextTo": "key1", "line": 1}
        # The first text names key2 only: it is refused with no second question, whatever the answer.
        for around, last, clicks, prompts in (("key2 Last rotated", "y", 0, 1), ("Key1 or key2", "n", 0, 2),
                                              ("Key1 or key2", "y", 1, 2)):
            with self.subTest(around=around, last=last):
                key2.around = around
                _, r = self.act(Screen(("button", "Rotate key", key2)), item, "Rotate key", answers=["1", last],
                                candidates=[run.Candidate("button", "Rotate key")])
                self.assertEqual((key2.clicked, len(r.ask.prompts)), (clicks, prompts))

    def test_a_secret_beside_the_control_is_masked_before_the_text_is_cut(self) -> None:
        key = "Zm9v" * 21 + "Zg=="
        # The last two straddle the cut: masked after it, their first part would be shown.
        for around, secrets in ((f"key1 Rotate key {key}", ()),
                                (f"key1 {'x ' * 90}{key}", ()),
                                (f"key1 {'x ' * 94}hunter2-typed", ("hunter2-typed",)),
                                # Review of 48aa57b: a typed secret inside a key, or overlapping one, split it.
                                (f"key1 {'Zm9v' * 5}Test{'YWJj' * 16}", ("Test",)),
                                (f"key1 hunter2 {'Zm9v' * 10}", ("hunter2 Zm9vZm9v",))):
            node = ScreenNode()
            node.around = around
            r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers("n"))
            r.secrets = set(secrets)
            out = io.StringIO()
            with mock.patch.object(run, "all_frames", lambda page: [Screen(("button", "Rotate key", node))]), \
                    contextlib.redirect_stdout(out):
                self.assertIsNone(r.confirmed_next_to(node, "Rotate key", "key1"))
            self.assertIn("in: key1", out.getvalue())
            for leaked in ("Zm9v", "hunter2"):
                self.assertNotIn(leaked, out.getvalue())

    def test_a_neighbour_past_the_cut_is_not_shown_so_nobody_is_asked(self) -> None:
        node = ScreenNode()
        node.around = "x " * 150 + "key1"
        item = {"kind": "action", "labels": ["Rotate key"], "nextTo": "key1", "line": 1}
        record, r = self.act(Screen(("button", "Rotate key", node)), item, "Rotate key", answers=["y"])
        self.assertEqual((record["outcome"], node.clicked, r.ask.prompts), ("unknown", 0, []))

    def test_the_names_in_the_confirmation_are_masked_too(self) -> None:
        node = ScreenNode()
        node.around = "hunter2-typed Delete"
        answers = Answers("n")
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=answers)
        r.secrets = {"hunter2-typed"}
        out = io.StringIO()
        with mock.patch.object(run, "all_frames", lambda page: [Screen(("button", "Delete", node))]), \
                contextlib.redirect_stdout(out):
            r.confirmed_next_to(node, "Delete hunter2-typed", "hunter2-typed")
        self.assertIn("The guide says 'Delete ", out.getvalue())
        self.assertNotIn("hunter2", out.getvalue() + answers.prompts[0])

    def test_a_harmless_control_next_to_a_text_is_clicked_without_a_question(self) -> None:
        node = ScreenNode()
        node.around = "Public network access"
        item = {"kind": "action", "labels": ["Manage"], "nextTo": "Public network access", "line": 1}
        _, r = self.act(Screen(("button", "Manage", node)), item, "Manage")
        self.assertEqual((node.clicked, r.ask.prompts), (1, []))

    def test_the_neighbour_belongs_to_the_first_label_only(self) -> None:
        item = {"labels": ["Manage", "Save"], "nextTo": "Public network access"}
        self.assertEqual((run.next_to_of(item, "Manage"), run.next_to_of(item, "Save")), ("Public network access", None))

    def test_the_role_word_of_the_sentence_picks_the_tab_or_the_button_of_the_same_name(self) -> None:
        # Step 1.2.10: the IAM blade has a 'Check access' tab and a 'Check access' button.
        tab, button = ScreenNode(), ScreenNode()
        screen = Screen(("tab", "Check access", tab), ("button", "Check access", button))
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIs(run.find_exact(FakePage(), "Check access", role="tab"), tab)
            self.assertIs(run.find_exact(FakePage(), "Check access", role="button"), button)

    def test_without_the_role_word_or_with_no_control_of_that_role_the_lookup_is_as_before(self) -> None:
        only = ScreenNode()
        with mock.patch.object(run, "all_frames", lambda page: [Screen(("button", "Save", only))]):
            self.assertIs(run.find_exact(FakePage(), "Save", role="link"), only)
            self.assertIs(run.find_exact(FakePage(), "Save"), only)

    def test_the_role_belongs_to_the_label_it_follows_and_not_to_a_repeated_label(self) -> None:
        item = {"labels": ["Check access", "Add"], "roles": ["tab", None]}
        self.assertEqual((run.role_of(item, "Check access"), run.role_of(item, "Add")), ("tab", None))
        self.assertIsNone(run.role_of({"labels": ["A", "A"], "roles": ["tab", None]}, "A"))

    def test_one_button_of_a_name_is_ambiguous_when_another_shows_the_same_text_and_no_section_is_named(self) -> None:
        screen, _, immutable = self.access_policy_pane()
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            with self.assertRaises(run.Ambiguous):
                run.find_exact(FakePage(), "+ Add policy")
        lone = Screen(("button", "Add policy", ScreenNode()), ("text", "Add policy", ScreenNode()))
        with mock.patch.object(run, "all_frames", lambda page: [lone]):
            self.assertIsNotNone(run.find_exact(FakePage(), "+ Add policy"))

    def test_an_option_may_carry_a_remark_in_parentheses_after_its_name(self) -> None:
        # Step 2.3.8: the Public IP address list shows 'dev-skycraft-swc-lb-pip (172.130.76.70)'.
        wanted = run.option_names("dev-skycraft-swc-lb-pip")
        names = ["dev-skycraft-swc-lb-pip (172.130.76.70)", "dev-skycraft-swc-lb-pip", "prod-skycraft-swc-lb-pip (1.2.3.4)",
                 "dev-skycraft-swc-lb-pip-2 (1.2.3.4)"]
        self.assertEqual([[n for n in names if (c.match(n) if hasattr(c, "match") else c == n)] for c in wanted],
                         [["dev-skycraft-swc-lb-pip"], [], [], ["dev-skycraft-swc-lb-pip (172.130.76.70)"], [], []])

    def test_an_option_may_carry_the_period_it_stands_for_after_its_name(self) -> None:
        # Cost analysis date picker (#716): 'Last 30 days Nov 11-Dec 10', 'This year 2026'.
        wanted = run.option_names("Last 30 days")[-2]
        names = ["Last 30 days Nov 11-Dec 10", "Last 3 months Sep-Nov 2026", "Last 30 days", "Last 30 days (x)"]
        self.assertEqual([n for n in names if wanted.match(n)], ["Last 30 days Nov 11-Dec 10"])
        self.assertTrue(run.option_names("This year")[-2].match("This year 2026"))

    def test_an_option_may_say_after_its_name_that_it_can_be_associated(self) -> None:
        wanted = run.option_names("AuthSubnet")[-1]
        names = ["AuthSubnet, can be associated to network security group", "AuthSubnet, cannot be associated to it",
                 "AuthSubnet2, can be associated to network security group"]
        self.assertEqual([n for n in names if wanted.match(n)], names[:1])

    def test_a_remark_after_the_name_is_no_part_of_it_when_the_field_is_read_back(self) -> None:
        self.assertEqual(run.TRAILING_REMARK.sub("", "dev-skycraft-swc-lb-pip (172.130.76.70)"), "dev-skycraft-swc-lb-pip")
        self.assertEqual(run.TRAILING_REMARK.sub("", "Sweden Central"), "Sweden Central")

    def test_a_description_in_parentheses_names_the_radio_too(self) -> None:
        # Step 2.3.8: the load balancer's SKU radios read 'Standard (Distribute traffic to ...)'.
        names = ["Standard (Distribute traffic to backend resources)",
                 "Gateway (Direct traffic to network virtual appliances)"]
        self.assertEqual(run.radio_matches(names, "Standard"), [0])
        self.assertEqual(run.radio_matches(names, "gateway"), [1])
        self.assertEqual(run.radio_matches(["Standard (legacy)", "Standard"], "Standard"), [1])
        self.assertEqual(run.radio_matches(["Standardized (x)"], "Standard"), [])

    def test_an_exact_name_wins_over_a_part_before_a_colon(self) -> None:
        screen, (exact, prefixed) = self.radio_group(self.radio("Standard"), self.radio("Standard: legacy"))
        record, _ = self.act(screen, self.PERFORMANCE, "Performance", value="Standard")
        self.assertEqual((record["outcome"], exact.checked, prefixed.checked), ("match", True, False))

    def test_two_radios_of_the_part_before_a_colon_are_ambiguous(self) -> None:
        screen, radios = self.radio_group(self.radio("Standard: HDD"), self.radio("Standard: legacy"),
                                          self.radio(self.PREMIUM))
        record, _ = self.act(screen, self.PERFORMANCE, "Performance", value="Standard")
        self.assertEqual((record["outcome"], [radio.checked for radio in radios]), ("unknown", [False, False, False]))
        self.assertEqual(record["observed"], "Ambiguous: 2 radios match 'Standard'")

    def test_a_remark_after_the_value_is_dropped_when_nothing_else_matches(self) -> None:
        # Step 3.2.4: '| Public inbound ports | None (NSG already on subnet) |'.
        screen, (none, allow) = self.radio_group(self.radio("None"), self.radio("Allow selected ports"))
        record, _ = self.act(screen, self.PERFORMANCE, "Performance", value="None (NSG already on subnet)")
        self.assertEqual((record["outcome"], none.checked, allow.checked), ("match", True, False))
        screen, (with_remark, bare) = self.radio_group(self.radio("None (NSG already on subnet)"), self.radio("None"))
        record, _ = self.act(screen, self.PERFORMANCE, "Performance", value="None (NSG already on subnet)")
        self.assertEqual((record["outcome"], with_remark.checked, bare.checked), ("match", True, False))   # whole first
        screen, (standard, premium) = self.radio_group(self.radio(self.STANDARD), self.radio(self.PREMIUM))
        record, _ = self.act(screen, self.PERFORMANCE, "Performance", value="Premium (for the lab)")
        self.assertEqual((record["outcome"], standard.checked, premium.checked), ("match", False, True))   # then a part

    def radio_field(self, name: str, checked: bool = False) -> tuple[Screen, ScreenNode, dict]:
        """A radio that find_field finds by its own name: the field's label is the radio's name."""
        _, _, radio = self.radio(name, checked=checked)
        return Screen(("radio", name, radio)), radio, dict(self.PERFORMANCE, label=name)

    def test_a_radio_found_as_the_field_is_selected_by_a_checked_value_or_its_name(self) -> None:
        for value in ("✅ Checked", "Allow selected ports", "allow selected ports (SSH only)"):
            with self.subTest(value=value):
                screen, radio, item = self.radio_field("Allow selected ports")
                record, _ = self.act(screen, item, item["label"], value=value)
                self.assertEqual((record["outcome"], radio.checked), ("match", True))
        screen, radio, item = self.radio_field(self.STANDARD)
        record, _ = self.act(screen, item, item["label"], value="Standard")
        self.assertEqual((record["outcome"], radio.checked), ("match", True))
        for name in ("Disabled", "No"):              # its name is read before the checkbox state
            with self.subTest(name=name):
                screen, radio, item = self.radio_field(name)
                record, _ = self.act(screen, item, item["label"], value=name)
                self.assertEqual((record["outcome"], radio.checked), ("match", True))
        screen, radio, item = self.radio_field("Allow selected ports", checked=True)
        radio.check_error = AssertionError("set_checked() called on a radio already selected")
        record, _ = self.act(screen, item, item["label"], value="Allow selected ports")
        self.assertEqual((record["outcome"], record["observed"]), ("match", "already set"))

    def test_a_radio_found_as_the_field_is_never_cleared(self) -> None:
        screen, radio, item = self.radio_field("Allow selected ports", checked=True)
        radio.check_error = AssertionError("set_checked() called to clear a radio")
        record, _ = self.act(screen, item, item["label"], value="☐ Unchecked")
        self.assertEqual((record["outcome"], radio.checked), ("unknown", True))
        self.assertEqual(record["observed"], "LookupError: a radio cannot be cleared; pick another option")
        screen, radio, item = self.radio_field("Allow selected ports")                  # not selected: nothing to do
        radio.check_error = AssertionError("set_checked() called on a radio not selected")
        record, _ = self.act(screen, item, item["label"], value="☐ Unchecked")
        self.assertEqual((record["outcome"], record["observed"], radio.checked), ("match", "already set", False))

    def test_a_radio_found_as_the_field_with_another_value_is_unknown(self) -> None:
        screen, radio, item = self.radio_field("Allow selected ports")
        record, _ = self.act(screen, item, item["label"], value="HTTPS (443)")
        self.assertEqual((record["outcome"], radio.checked), ("unknown", False))
        self.assertEqual(record["observed"], "LookupError: 'HTTPS (443)' is neither a checkbox state nor "
                                             "this radio's name, 'Allow selected ports'")

    def test_a_text_box_of_the_label_is_preferred_to_a_container(self) -> None:
        for second in ("textbox", "label"):          # named by role, or labelled as well
            with self.subTest(second=second):
                container, input_ = ScreenNode(), ScreenNode(tag="input")
                screen = Screen(("label", "Display name", container), (second, "Display name", input_))
                record, _ = self.act(screen, dict(self.UPN, label="Display name"), "Display name", value="Malfurion")
                self.assertEqual((record["outcome"], input_.filled), ("match", ["Malfurion"]))
        input_ = ScreenNode(tag="input")                  # two labelled containers: the text box still decides
        screen = Screen(("label", "Display name", ScreenNode()), ("label", "Display name", ScreenNode()),
                        ("textbox", "Display name", input_))
        record, _ = self.act(screen, dict(self.UPN, label="Display name"), "Display name", value="Malfurion")
        self.assertEqual((record["outcome"], input_.filled), ("match", ["Malfurion"]))

    def test_a_leading_plus_is_dropped_when_nothing_has_the_full_name(self) -> None:
        item = {"kind": "navigation", "labels": ["+ New user", "Create new user"], "line": 3}
        toolbar = ScreenNode()
        record, r = self.act(Screen(("menuitem", "New user", toolbar)), item, "+ New user")
        self.assertEqual((record["outcome"], record["severity"], record["observed"]), ("match", None, "+ New user"))
        self.assertEqual((toolbar.clicked, r.ask.prompts), (1, []))
        self.assertEqual(self.recording["steps"]["9.9.1"]["labels"], {})     # exact: nothing to record
        full, bare = ScreenNode(), ScreenNode()
        with mock.patch.object(run, "all_frames", lambda page: [Screen(("button", "+ Add", full), ("button", "Add", bare))]):
            self.assertIs(run.find_exact(FakePage(), "+ Add"), full)       # the full name first
        with mock.patch.object(run, "all_frames", lambda page: [Screen(("button", "+", bare))]):
            self.assertIs(run.find_exact(FakePage(), "+"), bare)           # nothing left to look up

    def test_plain_text_counts_only_inside_an_interactive_element(self) -> None:
        caption, link_text = ScreenNode(interactive=False), ScreenNode(interactive=True)
        with mock.patch.object(run, "all_frames", lambda page: [Screen(("text", "Users", caption))]):
            self.assertIsNone(run.find_exact(FakePage(), "Users"))          # the overview's static caption
        with mock.patch.object(run, "all_frames", lambda page: [Screen(("text", "Users", caption),
                                                                     ("text", "Users", link_text))]):
            self.assertIs(run.find_exact(FakePage(), "Users"), link_text)   # the caption does not make it two
        with mock.patch.object(run, "all_frames", lambda page: [Screen(("text", "Users", link_text),
                                                                     ("text", "Users", ScreenNode()))]):
            self.assertIsNone(run.find_exact(FakePage(), "Users"))          # two links: not found, not a guess
        # '<a>Users<span> (preview)</span></a>': the whole text is not 'Users', whatever its own text node says.
        with mock.patch.object(run, "all_frames", lambda page: [Screen(("text", "Users (preview)", link_text))]):
            self.assertIsNone(run.find_exact(FakePage(), "Users"))
        captured = []
        scope = Screen(("text", "Users", link_text))
        with mock.patch.object(Screen, "get_by_text", lambda self, text, exact=None: captured.append((text, exact))
                               or Screen._find(self, "text", text)):
            self.assertEqual(run.interactive_text(scope, "Users").nodes, [link_text])
        self.assertEqual(captured, [("Users", True)])                       # get_by_text, exact: the whole text

    NAVIGATION = {"kind": "navigation", "labels": ["Users", "All users"], "line": 1}

    def test_collapsed_menu_groups_are_expanded_once_before_the_person_is_asked(self) -> None:
        users, all_users = ScreenNode(), ScreenNode()
        screen = Screen(("text", "Users", ScreenNode(interactive=False)))
        expand = ScreenNode(on_click=lambda: screen.add(("link", "Users", users),
                                                        ("button", "Collapse all headers", ScreenNode())))
        screen.add(("button", "Expand all headers", expand), ("button", "Toggle Manage", ScreenNode()))
        record, r = self.act(screen, self.NAVIGATION, "Users")
        self.assertEqual((record["outcome"], record["observed"]), ("match", "Users"))
        self.assertEqual((expand.clicked, users.clicked, r.ask.prompts), (1, 1, []))
        self.assertEqual(self.recording["steps"]["9.9.1"]["labels"], {})     # exact: nothing to record
        # The same item's next label is not on screen: no second expansion, the person is asked.
        record, r = self.act(screen, self.NAVIGATION, "All users", runner=r)
        self.assertEqual((record["outcome"], expand.clicked, len(r.ask.prompts)), ("unknown", 1, 1))
        screen.add(("link", "All users", all_users))
        record, _ = self.act(screen, self.NAVIGATION, "All users", runner=r)
        self.assertEqual((record["outcome"], all_users.clicked), ("match", 1))
        self.assertIsNone(run.DESTRUCTIVE.search(run.EXPAND_ALL))

    def test_a_command_in_the_toolbar_s_overflow_is_found_after_opening_it_once(self) -> None:
        # Run 20261017-123546, 1.3.6: the resource group's pane beside the list was narrow, and
        # 'Delete resource group' was under 'More commands'.
        item = {"kind": "action", "labels": ["Delete resource group"], "line": 1}
        for name in ("More commands", "7 more items"):      # the newer command bar's name (#673)
            with self.subTest(name=name):
                delete = ScreenNode()
                screen = Screen()
                more = ScreenNode(on_click=lambda screen=screen, delete=delete:
                                  screen.add(("menuitem", "Delete resource group", delete)))
                screen.add(("menuitem", name, more))
                record, r = self.act(screen, item, "Delete resource group")
                self.assertEqual((record["outcome"], more.clicked, delete.clicked, r.ask.prompts), ("match", 1, 1, []))
        # A label that is in no overflow: opened once, then the person is asked.
        record, r = self.act(Screen(("button", "More commands", ScreenNode())), item, "Delete resource group",
                             candidates=[run.Candidate("button", "More commands")])
        self.assertEqual((record["outcome"], len(r.ask.prompts)), ("unknown", 1))
        self.assertTrue(r.overflow_opened)

    def test_without_an_expand_button_the_person_is_asked_at_once(self) -> None:
        toggle = ScreenNode()
        screen = Screen(("text", "Users", ScreenNode(interactive=False)), ("button", "Toggle Manage", toggle))
        record, r = self.act(screen, self.NAVIGATION, "Users", candidates=[run.Candidate("button", "Toggle Manage")])
        self.assertEqual((record["outcome"], toggle.clicked, len(r.ask.prompts)), ("unknown", 0, 1))
        self.assertFalse(r.expanded)

    def test_every_item_of_a_step_may_expand_the_menu_once(self) -> None:
        links = [("link", "Users", ScreenNode()), ("link", "Groups", ScreenNode())]
        screen = Screen()
        expand = ScreenNode(on_click=lambda: screen.add(links.pop(0)))
        screen.add(("button", "Expand all headers", expand))
        step = {"id": "9.9.1", "title": "One", "expected": None, "images": [],
                "items": [{"kind": "action", "labels": ["Users"], "line": 1},
                          {"kind": "action", "labels": ["Groups"], "line": 2}]}
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now):
            self.assertTrue(self.quietly(lambda: r.run_step(step)))
        self.assertEqual(expand.clicked, 2)

    def test_refresh_is_clicked_again_until_the_new_resource_is_listed(self) -> None:
        # Run 20261208-143037, 1.3.6 (#677): the first Refresh came before the new group was listed.
        for appears_after, outcome in ((2, "match"), (99, "unknown")):
            with self.subTest(appears_after=appears_after):
                group = ScreenNode()
                screen = Screen()

                def clicked(screen=screen, group=group, appears_after=appears_after) -> None:
                    refresh.clicks_seen += 1
                    if refresh.clicks_seen == appears_after:
                        screen.add(("link", "rg-test-with-tag", group))
                refresh = ScreenNode(on_click=lambda: clicked())
                refresh.clicks_seen = 0
                screen.add(("button", "Refresh", refresh))
                step = {"id": "9.9.1", "title": "One", "expected": None, "images": [],
                        "items": [{"kind": "action", "labels": ["Refresh", "rg-test-with-tag"], "line": 1}]}
                r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
                with mock.patch.object(run, "all_frames", lambda page: [screen]),                         mock.patch.object(run.time, "monotonic", lambda: r.page.now),                         mock.patch.object(run, "candidates_on_screen", return_value=[]):
                    self.quietly(lambda: r.run_step(step))
                self.assertEqual(next(x["outcome"] for x in r.records if x["label"] == "rg-test-with-tag"), outcome)
                self.assertEqual(group.clicked, int(outcome == "match"))
                self.assertLessEqual(refresh.clicked, run.REFRESH_TRIES)
                self.assertGreater(refresh.clicked, 1)

    def test_a_label_behind_a_collapsed_group_is_found_soon_after_expanding(self) -> None:
        users = ScreenNode()
        screen = Screen()
        expand = ScreenNode(on_click=lambda: screen.add(("link", "Users", users),
                                                        ("button", "Collapse all headers", ScreenNode())))
        screen.add(("button", "Expand all headers", expand))
        record, r = self.act(screen, self.NAVIGATION, "Users")
        self.assertEqual((record["outcome"], users.clicked, expand.clicked, r.ask.prompts), ("match", 1, 1, []))
        found_at = r.page.now - run.SETTLE_MS / 1000                       # clicking Users waits SETTLE_MS
        self.assertLess(found_at, run.SETTLE_MS / 1000 + 0.6)            # not the whole FIND_TIMEOUT_MS

    def test_a_label_that_never_appears_expands_once_and_asks_at_the_deadline(self) -> None:
        screen = Screen()
        expand = ScreenNode(on_click=lambda: screen.add(("button", "Collapse all headers", ScreenNode())))
        screen.add(("button", "Expand all headers", expand))
        record, r = self.act(screen, self.NAVIGATION, "Users")
        self.assertEqual((record["outcome"], expand.clicked, len(r.ask.prompts)), ("unknown", 1, 1))
        self.assertGreaterEqual(r.page.now, run.FIND_TIMEOUT_MS / 1000)

    class LoadingPage(FakePage):
        """A page whose blade is still rendering: `on_wait(n)` runs at its n-th wait."""

        def __init__(self, on_wait) -> None:
            super().__init__()
            self.waits = 0
            self.on_wait = on_wait

        def wait_for_timeout(self, ms) -> None:
            super().wait_for_timeout(ms)
            self.waits += 1
            self.on_wait(self.waits)

    def test_an_element_that_renders_late_is_used_without_asking(self) -> None:
        create = ScreenNode()
        screen = Screen()
        page = self.LoadingPage(lambda n: n == 2 and screen.add(("button", "Create", create)))
        record, r = self.act(screen, {"kind": "action", "labels": ["Create"], "line": 1}, "Create", page=page)
        self.assertEqual((record["outcome"], create.clicked, r.ask.prompts), ("match", 1, []))
        self.assertEqual(page.waits - 1, 2)                       # found on the third look; then SETTLE_MS
        field = ScreenNode(tag="input")
        screen = Screen()
        page = self.LoadingPage(lambda n: n == 2 and screen.add(("textbox", "Group name", field)))
        record, r = self.act(screen, {"kind": "field", "label": "Group name", "value": "x", "line": 2},
                             "Group name", page=page, value="SkyCraft-Admins")
        self.assertEqual((record["outcome"], field.filled, r.ask.prompts), ("match", ["SkyCraft-Admins"], []))

    def test_an_ambiguity_that_clears_before_the_deadline_is_not_reported(self) -> None:
        kept, gone = ScreenNode(), ScreenNode()
        screen = Screen(("button", "Create", kept), ("button", "Create", gone))
        page = self.LoadingPage(lambda n: n == 1 and screen.entries.pop())   # the old blade goes away
        record, _ = self.act(screen, {"kind": "action", "labels": ["Create"], "line": 1}, "Create", page=page)
        self.assertEqual((record["outcome"], kept.clicked, gone.clicked), ("match", 1, 0))
        screen = Screen(("button", "Create", ScreenNode()), ("button", "Create", ScreenNode()))
        record, r = self.act(screen, {"kind": "action", "labels": ["Create"], "line": 1}, "Create")
        self.assertEqual((record["outcome"], record["observed"], r.ask.prompts),
                         ("unknown", "ambiguous: 2 visible elements match named 'Create'", []))

    TOP_BAR = ('- banner:\n'
               '  - link "Microsoft Azure"\n'
               '  - combobox "Search resources, services, and docs (G+/)"\n'
               '  - button "Settings"\n')
    NEW_GROUP = '- heading "New Group" [level=2]\n' "- button \"Close content 'New Group'\"\n"

    @staticmethod
    def waiting_lines(said) -> list[str]:
        return [str(c.args[0]) for c in said.call_args_list if c.args and "still loading" in str(c.args[0])]

    def blade_outline(self, line: int) -> str:
        """The outline kept for the item on guide line `line` of step 9.9.1, the only one kept."""
        kept = sorted((self.tmp / "logs" / "test").glob("blade-*.aria.txt"))
        self.assertEqual([path.name for path in kept], [f"blade-9.9.1-{line}.aria.txt"])
        return kept[0].read_text(encoding="utf-8")

    def test_a_label_on_a_blade_still_loading_is_waited_for_beyond_the_lookup_time(self) -> None:
        field = ScreenNode(tag="input")
        screen = Screen(tree=self.TOP_BAR + '- heading "Create new user" [level=2]\n'
                                            "- button \"Close content 'Create new user'\"\n")
        rendered_at = run.FIND_TIMEOUT_MS / 1000 + 10                     # past the normal lookup

        def render(_waits: int) -> None:
            if page.now >= rendered_at and not screen.entries:
                screen.add(("textbox", "User principal name", field))
                screen.tree += '- textbox "User principal name"\n'

        page = self.LoadingPage(render)
        item = {"kind": "field", "label": "User principal name", "value": "x", "line": 2}
        with mock.patch("builtins.print") as said:
            record, r = self.act(screen, item, "User principal name", page=page, value="khadgar")
        self.assertEqual((record["outcome"], field.filled, r.ask.prompts), ("match", ["khadgar"], []))
        self.assertGreaterEqual(page.now, rendered_at)
        waiting = self.waiting_lines(said)
        self.assertEqual(len(waiting), 1)                                   # said once, not every look
        self.assertIn("User principal name", waiting[0])
        self.assertIn(f"{run.BLADE_EMPTY_TIMEOUT_MS // 1000} s", waiting[0])
        self.assertEqual(list((self.tmp / "logs" / "test").glob("blade-*")), [])     # found: nothing kept

    def test_a_label_missing_from_a_rendered_blade_is_asked_about_after_the_normal_time(self) -> None:
        screen = Screen(("textbox", "Group name", ScreenNode(tag="input")),
                        tree=self.TOP_BAR + self.NEW_GROUP + '- textbox "Group name"\n')
        item = {"kind": "field", "label": "Group type", "value": "Security", "line": 2}
        reads = mock.Mock(side_effect=run.frame_snapshots)
        with mock.patch("builtins.print") as said, mock.patch.object(run, "frame_snapshots", reads):
            record, r = self.act(screen, item, "Group type", value="Security")
        self.assertEqual((record["outcome"], len(r.ask.prompts)), ("unknown", 1))
        self.assertLess(r.page.now, run.FIND_TIMEOUT_MS / 1000 + 1)
        self.assertFalse(self.waiting_lines(said))
        self.assertEqual(reads.call_count, 1)        # one read for the deployment and the blade, the one kept
        self.assertTrue(self.blade_outline(2).endswith(                    # what the check read
            'heading "New Group"\nbutton "Close content \'New Group\'"\ntextbox "Group name"\n'))

    def test_no_outline_is_kept_for_a_label_the_recording_has_a_decision_for(self) -> None:
        screen = Screen(tree=self.TOP_BAR + self.NEW_GROUP + '- textbox "Group name"\n')
        self.recording["steps"]["9.9.1"]["labels"]["Group type"] = {"decision": "gone", "at": "2026-10-08T10:00:00Z"}
        item = {"kind": "field", "label": "Group type", "value": "Security", "line": 2}
        with mock.patch("builtins.print") as said:
            record, r = self.act(screen, item, "Group type", value="Security")
        self.assertEqual((record["outcome"], record["severity"], r.ask.prompts), ("drift", "blocking", []))
        self.assertEqual(list((self.tmp / "logs" / "test").glob("blade-*")), [])
        self.assertFalse([c for c in said.call_args_list if c.args and "outline" in str(c.args[0])])

    def test_each_item_of_a_step_keeps_its_own_outline(self) -> None:
        screen = Screen(tree=self.TOP_BAR + self.NEW_GROUP + '- textbox "Group name"\n')
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        for line, label in ((3, "Group type"), (4, "Membership type")):
            with mock.patch("builtins.print"):
                self.act(screen, {"kind": "field", "label": label, "value": "x", "line": line}, label, runner=r)
        self.assertEqual(sorted(path.name for path in (self.tmp / "logs" / "test").glob("blade-*")),
                         ["blade-9.9.1-3.aria.txt", "blade-9.9.1-4.aria.txt"])

    # Run 20261207-173041 (#633): the definition picker's rows each hold a radio 'Select'.
    def picker(self, *names: str) -> tuple[Screen, dict[str, ScreenNode]]:
        radios = {name: ScreenNode() for name in names}
        screen = Screen(*[("row", f"Select {name} 1.1.0 General BuiltIn",
                           ScreenNode(children=Screen(("radio", "Select", radios[name]),
                                                      ("gridcell", name, ScreenNode(interactive=False)))))
                          for name in names])
        return screen, radios

    PICK = {"kind": "action", "labels": ["Allowed locations"], "line": 489}

    def test_the_chosen_control_is_taken_from_the_row_whose_cell_is_the_label(self) -> None:
        # The picker-row lookup (find_row_control, #342) finds it before anyone is asked; #633's
        # row lookup of an answer stays for a control it does not cover.
        screen, radios = self.picker("Allowed locations for resource groups", "Allowed locations", "Azure Cosmos DB allowed locations")
        with mock.patch("builtins.print"):
            record, r = self.act(screen, self.PICK, "Allowed locations", answers=[],
                                 candidates=[run.Candidate("radio", "Select", count=3, in_entry=True)])
        self.assertEqual((record["outcome"], r.ask.prompts), ("match", []))
        self.assertEqual([radios[n].clicked for n in radios], [0, 1, 0])

    def test_a_recorded_row_control_is_replayed_from_the_row_whose_cell_is_the_label(self) -> None:
        # #637: replay ran into 13 radios 'Select' and asked again (run 20261207-193801).
        # The picker-row lookup finds the row's one control first, so the outcome is a match.
        self.recording["steps"]["9.9.1"]["labels"]["Allowed locations"] = {
            "decision": "use", "role": "radio", "name": "Select", "severity": "misleading"}
        screen, radios = self.picker("Allowed locations for resource groups", "Allowed locations", "Azure Cosmos DB allowed locations")
        with mock.patch("builtins.print"):
            record, r = self.act(screen, self.PICK, "Allowed locations", answers=[],
                                 candidates=[run.Candidate("radio", "Select", count=3, in_entry=True)])
        self.assertEqual((record["outcome"], r.ask.prompts), ("match", []))
        self.assertEqual([radios[n].clicked for n in radios], [0, 1, 0])

    def test_a_recorded_row_control_no_row_singles_out_is_never_clicked(self) -> None:
        self.recording["steps"]["9.9.1"]["labels"]["Allowed locations"] = {
            "decision": "use", "role": "radio", "name": "Select", "severity": "misleading"}
        screen, radios = self.picker("Allowed locations", "Allowed locations", "Other")
        with mock.patch("builtins.print"):
            record, r = self.act(screen, self.PICK, "Allowed locations", answers=[],
                                 candidates=[run.Candidate("radio", "Select", count=3, in_entry=True)])
        self.assertEqual((record["outcome"], r.ask.prompts), ("unknown", []))
        self.assertEqual(sum(node.clicked for node in radios.values()), 0)

    def test_rows_that_do_not_single_out_one_control_stay_ambiguous(self) -> None:
        screen, radios = self.picker("Allowed locations", "Allowed locations", "Other")
        with mock.patch("builtins.print"):
            record, _ = self.act(screen, self.PICK, "Allowed locations", answers=["c 1"],
                                 candidates=[run.Candidate("radio", "Select", count=3, in_entry=True)])
        self.assertEqual(record["outcome"], "unknown")
        self.assertTrue(record["observed"].startswith("ambiguous: 2 visible rows have a cell named exactly"))
        self.assertEqual(sum(node.clicked for node in radios.values()), 0)

    # Run 20261207-180328: the region list renders only some options until its Filter box is used.
    def region_list(self, filters: int = 1, open_list: bool = True) -> tuple[Screen, ScreenNode, list[ScreenNode]]:
        screen = Screen(("option", "East US", ScreenNode()),
                        ("combobox", "Location", ScreenNode(attrs={"aria-expanded": "true" if open_list else "false"})))
        sweden = ScreenNode()
        boxes = []
        for _ in range(filters):
            box = ScreenNode(on_fill=lambda: screen.add(("option", "Sweden Central", sweden))
                             if not any(n == "Sweden Central" for _, n, _ in screen.entries) else None)
            screen.add(("searchbox", "Filter", box))
            boxes.append(box)
        return screen, sweden, boxes

    TICK = {"kind": "action", "labels": ["Sweden Central"], "line": 497}

    def test_an_option_the_list_has_not_rendered_is_found_through_its_filter_box(self) -> None:
        screen, sweden, (box,) = self.region_list()
        with mock.patch("builtins.print"):
            record, r = self.act(screen, self.TICK, "Sweden Central")
        self.assertEqual((record["outcome"], sweden.clicked, box.filled, r.ask.prompts),
                         ("match", 1, ["Sweden Central"], []))

    def test_the_cost_analysis_filter_list_has_a_text_box_named_filter_items(self) -> None:
        # 1.3.18 (#718): 'Select a filter property' lists 25 options, 'Tag' below the window's edge,
        # and a text box 'Filter items...' that narrows them.
        screen, sweden, _ = self.region_list(filters=0)
        box = ScreenNode(on_fill=lambda: screen.add(("option", "Sweden Central", sweden)))
        screen.add(("textbox", "Filter items...", box))
        with mock.patch("builtins.print"):
            record, _ = self.act(screen, self.TICK, "Sweden Central")
        self.assertEqual((record["outcome"], sweden.clicked, box.filled), ("match", 1, ["Sweden Central"]))

    def test_no_filter_box_is_guessed_between_two(self) -> None:
        screen, sweden, boxes = self.region_list(filters=2)
        with mock.patch("builtins.print"):
            record, r = self.act(screen, self.TICK, "Sweden Central", answers=["u not on screen"])
        self.assertEqual((record["outcome"], sweden.clicked, [b.filled for b in boxes]), ("unknown", 0, [[], []]))

    def test_a_filter_box_without_an_open_list_is_left_alone(self) -> None:
        screen, sweden, (box,) = self.region_list(open_list=False)     # a grid's filter, no drop-down open
        with mock.patch("builtins.print"):
            record, _ = self.act(screen, self.TICK, "Sweden Central", answers=["u not on screen"])
        self.assertEqual((record["outcome"], box.filled, sweden.clicked), ("unknown", [], 0))

    def test_a_filter_box_that_renders_late_is_still_used(self) -> None:
        screen = Screen(("combobox", "Location", ScreenNode(attrs={"aria-expanded": "true"})))
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        box = ScreenNode()
        with mock.patch.object(run, "all_frames", lambda page: [screen]), mock.patch("builtins.print"):
            r.filter_open_list("Sweden Central")             # the list has no filter box yet
            screen.add(("searchbox", "Filter", box))
            r.filter_open_list("Sweden Central")
            r.filter_open_list("Sweden Central")             # typed once: not again
        self.assertEqual(box.filled, ["Sweden Central"])

    def test_no_reload_once_the_step_has_set_a_value(self) -> None:
        screen, _, page = self.frame_out_of_reach(reload_brings_it=True)
        r = run.Runner(page, STEPS, self.recording, self.args(), ask=Answers("g"))
        r.step_changed = True                                # an earlier item of the step filled a field
        with mock.patch("builtins.print"):
            self.act(screen, self.BASICS, "Basics", runner=r)
        self.assertEqual((page.reloads, len(r.ask.prompts)), (0, 1))

    # Run 20261123-172651 (#614): the blade's frame held the Portal's error screen, not its list.
    ASSIGNMENTS = ('- heading "Policy | Assignments" [level=2]\n'
                   "- button \"Close content 'Policy | Assignments'\"\n"
                   '- searchbox "Search box"\n'
                   '- link "Assignments"\n')
    ERROR_SCREEN = ('- button "Refresh"\n'
                    '- button "Get support"\n'
                    '- button "Perform self-diagnostics"\n'
                    '- heading "Summary" [level=2]\n'
                    '- button "Copy to clipboard the value for Copy error summary to clipboard"\n'
                    '- text: The blade failed to load.\n')
    ASSIGN = {"kind": "action", "labels": ["Assign policy"], "line": 483}

    def error_screen(self, clears: bool) -> tuple[Screen, ScreenNode, ScreenNode]:
        """The Assignments blade showing the Portal's error screen; its Refresh brings the list
        and 'Assign policy' back when `clears`."""
        screen = Screen(tree=self.TOP_BAR + self.ASSIGNMENTS + self.ERROR_SCREEN)
        assign = ScreenNode()

        def refreshed() -> None:
            if clears:
                screen.tree = self.TOP_BAR + self.ASSIGNMENTS + '- button "Assign policy"\n- table\n'
                screen.add(("button", "Assign policy", assign))

        refresh = ScreenNode(on_click=refreshed)
        screen.add(("button", "Refresh", refresh))
        return screen, refresh, assign

    def test_the_portals_error_screen_is_refreshed_once_and_the_label_found_after_it(self) -> None:
        screen, refresh, assign = self.error_screen(clears=True)
        with mock.patch("builtins.print"):
            record, r = self.act(screen, self.ASSIGN, "Assign policy")
        self.assertEqual((record["outcome"], refresh.clicked, assign.clicked, r.ask.prompts),
                         ("match", 1, 1, []))
        self.assertEqual(list((self.tmp / "logs" / "test").glob("blade-*")), [])

    def test_an_error_screen_a_refresh_does_not_clear_ends_the_item_without_asking(self) -> None:
        screen, refresh, _ = self.error_screen(clears=False)
        with mock.patch("builtins.print"):
            record, r = self.act(screen, self.ASSIGN, "Assign policy")
        self.assertEqual((record["outcome"], refresh.clicked, r.ask.prompts), ("unknown", 1, []))
        self.assertEqual(record["observed"], "the Portal showed its error screen in the blade, still after "
                                             "one Refresh: The blade failed to load.")
        self.assertIn('button "Perform self-diagnostics"', self.blade_outline(483))
        error = (self.tmp / "logs" / "test" / "blade-9.9.1-483.error.txt").read_text(encoding="utf-8")
        self.assertIn("The blade failed to load.", error)

    def test_an_error_screen_without_a_single_refresh_ends_the_item_without_a_click(self) -> None:
        screen, refresh, _ = self.error_screen(clears=False)
        other = ScreenNode()
        screen.add(("button", "Refresh", other))             # two blades' Refresh: none is guessed
        with mock.patch("builtins.print"):
            record, r = self.act(screen, self.ASSIGN, "Assign policy")
        self.assertEqual((record["outcome"], refresh.clicked, other.clicked, r.ask.prompts),
                         ("unknown", 0, 0, []))
        self.assertTrue(record["observed"].startswith(
            "the Portal showed its error screen in the blade, with no single Refresh to retry"))

    # Run 20261207-121258 (#614): the Portal showed the Assign policy form, while the frame list held
    # no child frame in the window, so the blade read as an empty one with a bare iframe.
    ASSIGN_FORM = ('- heading "Assign policy" [level=2]\n'
                   "- button \"Close content 'Assign policy'\"\n"
                   '- iframe\n')
    BASICS = {"kind": "action", "labels": ["Basics"], "line": 484}

    def frame_out_of_reach(self, reload_brings_it: bool) -> tuple[Screen, ScreenNode, FakePage]:
        screen = Screen(tree=self.TOP_BAR + self.ASSIGN_FORM)
        basics = ScreenNode()
        page = FakePage()

        def reloaded() -> None:
            if reload_brings_it:
                screen.tree = self.TOP_BAR + self.ASSIGN_FORM + '- tab "Basics"\n'
                screen.add(("tab", "Basics", basics))

        page.on_reload = reloaded
        return screen, basics, page

    def test_a_blade_whose_frame_is_out_of_reach_is_reloaded_once_and_the_label_found_after_it(self) -> None:
        screen, basics, page = self.frame_out_of_reach(reload_brings_it=True)
        with mock.patch("builtins.print"):
            record, r = self.act(screen, self.BASICS, "Basics", page=page)
        self.assertEqual((record["outcome"], page.reloads, basics.clicked, r.ask.prompts), ("match", 1, 1, []))
        self.assertEqual(list((self.tmp / "logs" / "test").glob("blade-*")), [])

    def test_a_reload_that_does_not_bring_the_frame_back_asks_the_person_as_before(self) -> None:
        screen, _, page = self.frame_out_of_reach(reload_brings_it=False)
        with mock.patch("builtins.print"):
            record, r = self.act(screen, self.BASICS, "Basics", page=page, answers=["g"])
        self.assertEqual((page.reloads, len(r.ask.prompts)), (1, 1))
        self.assertIn("iframe", self.blade_outline(484))

    def test_an_empty_blade_with_a_child_frame_in_the_window_is_not_reloaded(self) -> None:
        screen, _, page = self.frame_out_of_reach(reload_brings_it=True)
        r = run.Runner(page, STEPS, self.recording, self.args(), ask=Answers("g"))
        step = {"id": "9.9.1", "title": "One", "items": [self.BASICS], "images": []}
        with mock.patch.object(run, "all_frames", lambda page: [screen, Screen()]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]), \
                mock.patch("builtins.print"):
            self.quietly(lambda: r.act_on_label(step, self.BASICS, "Basics", None))
        self.assertEqual((page.reloads, len(r.ask.prompts)), (0, 1))     # viewport None: the frame counts

    def test_a_blade_that_never_gets_its_title_is_asked_about_after_the_longer_limit(self) -> None:
        screen = Screen(tree=self.TOP_BAR + "- button \"Close content 'undefined'\"\n")
        with mock.patch("builtins.print") as said:
            record, r = self.act(screen, {"kind": "action", "labels": ["Create"], "line": 1}, "Create")
        self.assertEqual((record["outcome"], len(r.ask.prompts)), ("unknown", 1))
        limit = (run.FIND_TIMEOUT_MS + run.BLADE_LOAD_TIMEOUT_MS) / 1000
        self.assertGreaterEqual(r.page.now, limit)
        self.assertLess(r.page.now, limit + 1)
        self.assertEqual(len(self.waiting_lines(said)), 1)
        self.assertIn("button \"Close content 'undefined'\"", self.blade_outline(1))

    def test_a_titled_blade_that_stays_empty_is_asked_about_after_the_grace_limit(self) -> None:
        screen = Screen(tree=self.TOP_BAR + self.NEW_GROUP)
        with mock.patch("builtins.print"):
            record, r = self.act(screen, {"kind": "action", "labels": ["Create"], "line": 1}, "Create")
        self.assertEqual((record["outcome"], len(r.ask.prompts)), ("unknown", 1))
        limit = (run.FIND_TIMEOUT_MS + run.BLADE_EMPTY_TIMEOUT_MS) / 1000
        self.assertGreaterEqual(r.page.now, limit)
        self.assertLess(r.page.now, limit + 1)
        self.assertIn('heading "New Group"', self.blade_outline(1))

    def test_a_blade_that_renders_without_the_label_is_asked_about_after_one_more_lookup(self) -> None:
        screen = Screen(tree=self.TOP_BAR + self.NEW_GROUP)
        rendered_at = run.FIND_TIMEOUT_MS / 1000 + 5

        def render(_waits: int) -> None:
            if page.now >= rendered_at and "textbox" not in screen.tree:
                screen.tree += '- textbox "Group name"\n'

        page = self.LoadingPage(render)
        with mock.patch("builtins.print"):
            record, r = self.act(screen, {"kind": "action", "labels": ["Create"], "line": 1}, "Create", page=page)
        self.assertEqual((record["outcome"], len(r.ask.prompts)), ("unknown", 1))
        self.assertGreaterEqual(page.now, rendered_at + run.FIND_TIMEOUT_MS / 1000)   # the normal time again
        self.assertLess(page.now, rendered_at + run.FIND_TIMEOUT_MS / 1000 + 1)      # not the whole limit

    def test_an_ambiguity_on_a_blade_that_has_rendered_is_reported_after_the_normal_time(self) -> None:
        screen = Screen(tree=self.TOP_BAR + self.NEW_GROUP)
        rendered_at = run.FIND_TIMEOUT_MS / 1000 + 5

        def render(_waits: int) -> None:
            if page.now >= rendered_at and not screen.entries:
                screen.add(("button", "Create", ScreenNode()), ("button", "Create", ScreenNode()))
                screen.tree += '- textbox "Group name"\n- button "Create"\n- button "Create"\n'

        page = self.LoadingPage(render)
        with mock.patch("builtins.print"):
            record, r = self.act(screen, {"kind": "action", "labels": ["Create"], "line": 1}, "Create", page=page)
        self.assertEqual((record["outcome"], record["observed"], r.ask.prompts),
                         ("unknown", "ambiguous: 2 visible elements match named 'Create'", []))
        self.assertLess(page.now, rendered_at + run.FIND_TIMEOUT_MS / 1000 + 1)      # not the whole limit

    def test_a_search_without_the_search_box_is_unknown(self) -> None:
        record, r = self.act(Screen(), self.SEARCH, "Microsoft Entra ID")
        self.assertEqual(record["outcome"], "unknown")
        self.assertIn("search box is not on screen", record["observed"])
        self.assertEqual(r.ask.prompts, [])


class NewestBladeTests(RunnerTestCase):
    """Two blades show the same menu entry (a resource group list and the pane opened from it, run B
    of #342): the step works on the newest, right-most blade; its collapsed groups are opened."""

    act = FindOnScreenTests.act
    LIST = ("Resource Manager | Resource groups [tenantname]", 0)
    PANE = ("prod-skycraft-swc-rg Resource group", 700)
    ACTION = {"kind": "action", "labels": ["Tags"], "line": 1}

    def blade_screen(self, **kwargs) -> tuple[Screen, dict[str, ScreenNode]]:
        nodes = {"list_tags": ScreenNode(blade=self.LIST), "pane_tags": ScreenNode(blade=self.PANE)}
        return Screen(("link", "Tags", nodes["list_tags"]), ("link", "Tags", nodes["pane_tags"])), nodes

    def test_tags_in_the_list_menu_and_the_open_pane_takes_the_pane(self) -> None:
        screen, nodes = self.blade_screen()
        screen.add(("button", "Close content 'prod-skycraft-swc-rg'", ScreenNode(blade=self.PANE)))
        record, r = self.act(screen, self.ACTION, "Tags")
        self.assertEqual((record["outcome"], nodes["pane_tags"].clicked, nodes["list_tags"].clicked, r.ask.prompts),
                         ("match", 1, 0, []))

    def test_two_matches_in_the_newest_blade_stay_ambiguous(self) -> None:
        screen, nodes = self.blade_screen()
        second = ScreenNode(blade=self.PANE)
        screen.add(("link", "Tags", second))
        record, _ = self.act(screen, self.ACTION, "Tags")
        self.assertEqual(record["outcome"], "unknown")
        self.assertEqual((nodes["pane_tags"].clicked, nodes["list_tags"].clicked, second.clicked), (0, 0, 0))

    def test_a_control_only_the_older_blade_shows_is_held_back_then_taken(self) -> None:
        # 1.2.4: '+ Add' right after Access control (IAM) is clicked: the subscription blade has not
        # rendered its command bar yet, and the Subscriptions list's 'Add' opens 'Create a subscription'.
        list_add, pane_add = ScreenNode(blade=self.LIST), ScreenNode(blade=self.PANE)
        screen = Screen(("button", "Add", list_add), ("heading", "Access control (IAM)", ScreenNode(blade=self.PANE)))
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        now = [0.0]
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: now[0]):
            look = r.looking_for("+ Add", "navigation")
            self.assertIsNone(look())                      # held: the newest blade may still render its own
            screen.add(("button", "Add", pane_add))
            self.assertIs(look(), pane_add)                # rendered: the newest blade's control wins
            screen.entries.pop()
            now[0] = run.BLADE_HOLD_MS / 1000
            self.assertIs(look(), list_add)                # never rendered: the guide may mean the list's

    def test_a_field_in_the_older_blade_is_not_held_back(self) -> None:
        field = ScreenNode(blade=self.LIST)
        screen = Screen(("textbox", "Name", field), ("heading", "pane", ScreenNode(blade=self.PANE)))
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: 0.0):
            self.assertIs(r.looking_for("Name", "field")(), field)

    ROW_ITEM = {"kind": "action", "labels": ["...", "Access policy"], "row": "dev-assets", "line": 1}

    def container_rows(self) -> tuple[Screen, dict[str, ScreenNode]]:
        """The containers list of 4.4.3 (run 20261222-153206): every row ends in a 'Context menu'
        button, and the row's cells and selection box name the container."""
        menus = {name: ScreenNode() for name in ("$logs", "dev-assets")}
        rows = [("row", f"Select row {name} Private Available",
                 ScreenNode(children=Screen(("gridcell", f"Select row {name}", ScreenNode()),
                                            ("rowheader", name, ScreenNode()),
                                            ("button", name, ScreenNode()),
                                            ("button", "Context menu", menus[name]))))
                for name in menus]
        return Screen(*rows), menus

    def test_the_row_menu_of_the_named_row_is_the_guides_dots_button(self) -> None:
        screen, menus = self.container_rows()
        record, r = self.act(screen, self.ROW_ITEM, "...")
        self.assertEqual((record["outcome"], menus["dev-assets"].clicked, menus["$logs"].clicked, r.ask.prompts),
                         ("match", 1, 0, []))

    def test_a_row_menu_is_not_taken_when_no_row_has_the_name_or_the_item_names_none(self) -> None:
        screen, menus = self.container_rows()
        record, _ = self.act(screen, dict(self.ROW_ITEM, row="dev-assets-2"), "...")
        self.assertEqual((record["outcome"], menus["dev-assets"].clicked, menus["$logs"].clicked), ("unknown", 0, 0))
        record, _ = self.act(screen, {k: v for k, v in self.ROW_ITEM.items() if k != "row"}, "...")
        self.assertEqual((record["outcome"], menus["dev-assets"].clicked, menus["$logs"].clicked), ("unknown", 0, 0))

    def test_a_match_outside_any_region_keeps_it_ambiguous(self) -> None:
        outside = ScreenNode()
        screen = Screen(("link", "Tags", outside), ("link", "Tags", ScreenNode(blade=self.PANE)))
        record, _ = self.act(screen, self.ACTION, "Tags")
        self.assertEqual((record["outcome"], outside.clicked), ("unknown", 0))

    def two_menus(self, entry: str, pane_toggle: str | None = None):
        """The list's and the pane's menus, each with an 'Expand all headers' button; the pane's
        opens its groups and shows `entry` (under `pane_toggle`'s group when given)."""
        screen, nodes = self.blade_screen()
        shown = ScreenNode(blade=self.PANE)
        nodes["entry"] = shown
        nodes["list_expand"] = ScreenNode(blade=self.LIST)
        nodes["pane_expand"] = ScreenNode(blade=self.PANE, on_click=lambda: screen.add(
            ("link", entry, shown), ("button", "Collapse all headers", ScreenNode(blade=self.PANE))))
        screen.add(("button", "Expand all headers", nodes["list_expand"]),
                   ("button", "Expand all headers", nodes["pane_expand"]))
        if pane_toggle:
            screen.add(("button", pane_toggle, ScreenNode(blade=self.PANE)))
        return screen, nodes

    def test_locks_shows_after_the_panes_expand_all_headers(self) -> None:
        screen, nodes = self.two_menus("Locks", "Toggle Settings")
        record, r = self.act(screen, {"kind": "action", "labels": ["Locks"], "line": 1}, "Locks")
        self.assertEqual((record["outcome"], nodes["entry"].clicked, r.ask.prompts), ("match", 1, []))
        self.assertEqual((nodes["pane_expand"].clicked, nodes["list_expand"].clicked), (1, 0))

    def test_budgets_under_the_panes_cost_management_group(self) -> None:
        screen, nodes = self.two_menus("Budgets", "Toggle Cost Management")
        record, r = self.act(screen, {"kind": "navigation", "labels": ["Budgets"], "line": 1}, "Budgets")
        self.assertEqual((record["outcome"], nodes["entry"].clicked, r.ask.prompts), ("match", 1, []))
        self.assertEqual((nodes["pane_expand"].clicked, nodes["list_expand"].clicked), (1, 0))

    def test_an_expand_click_while_the_menu_loads_is_tried_again(self) -> None:
        # Run B, 1.3.15: the click landed while the menu read 'Loading...' and changed nothing.
        monitoring = ScreenNode(blade=self.PANE)
        screen = Screen()
        clicks = []

        def opens() -> None:
            clicks.append(1)
            if len(clicks) == 2:
                screen.add(("link", "Monitoring", monitoring), ("button", "Collapse all headers",
                                                                   ScreenNode(blade=self.PANE)))
        expand = ScreenNode(blade=self.PANE, on_click=opens)
        screen.add(("button", "Expand all headers", expand))
        record, r = self.act(screen, {"kind": "action", "labels": ["Monitoring"], "line": 1}, "Monitoring")
        self.assertEqual((record["outcome"], expand.clicked, monitoring.clicked, r.ask.prompts), ("match", 2, 1, []))

    def test_expand_is_clicked_at_most_three_times(self) -> None:
        expand = ScreenNode(blade=self.PANE)
        screen = Screen(("button", "Expand all headers", expand))
        record, r = self.act(screen, {"kind": "action", "labels": ["Monitoring"], "line": 1}, "Monitoring")
        self.assertEqual((record["outcome"], expand.clicked, len(r.ask.prompts)), ("unknown", run.EXPAND_TRIES, 1))
        self.assertEqual(run.EXPAND_TRIES, 3)
        self.assertFalse(r.expanded)

    def test_the_groups_are_read_five_times_after_an_expand_click_whatever_settle_ms_is(self) -> None:
        for settle in (3, run.SETTLE_MS):
            with self.subTest(settle=settle):
                expand = ScreenNode(blade=self.PANE)
                screen = Screen(("button", "Expand all headers", expand))
                r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
                reads = []
                with mock.patch.object(run, "SETTLE_MS", settle), \
                        mock.patch.object(run, "all_frames", lambda page: [screen]), \
                        mock.patch.object(run.Runner, "groups_open", lambda self, blade: reads.append(blade) and False):
                    self.quietly(lambda: r.expand_menu_groups("Monitoring"))
                self.assertEqual((expand.clicked, len(reads)), (1, 5))


class DeploymentStateTests(unittest.TestCase):
    """snapshot_text and deployment_state (#328): what one snapshot line shows, and whether the
    screen shows a Portal deployment that is still running or has failed."""

    def test_a_line_shows_its_name_or_else_its_inline_text(self) -> None:
        for line, text in (('- heading "Deployment is in progress" [level=2]', "Deployment is in progress"),
                           ("- 'heading \"Deployment failed: x\" [level=2]'", "Deployment failed: x"),
                           ("- text: Deployment in progress...", "Deployment in progress..."),
                           ("  - paragraph: Your deployment failed", "Your deployment failed"),
                           ('- text: "Resource \'vm\' failed: Conflict"', "Resource 'vm' failed: Conflict"),
                           ("- text: 'It''s done'", "It's done"),
                           ('- button "Go to resource"', "Go to resource"),
                           ("- list:", ""), ("- /url: https://x", ""), ("no line", "")):
            with self.subTest(line=line):
                self.assertEqual(run.snapshot_text(line), text)

    def test_a_running_deployment_is_read_from_the_overview_or_a_notification(self) -> None:
        for text in ("Deployment is in progress", "Deployment in progress...", "deployment is in progress",
                     "Initializing deployment..."):
            with self.subTest(text=text):
                self.assertEqual(run.deployment_state(["Home", text, "Deployment name: x"]), (text, []))

    def test_every_failure_comes_once_with_the_text_that_follows_it(self) -> None:
        self.assertEqual(run.deployment_state(["Home", "Your deployment failed", "", "Conflict: subnet in use", "x"]),
                         (None, ["Your deployment failed; Conflict: subnet in use"]))
        self.assertEqual(run.deployment_state(["Deployment failed"]), (None, ["Deployment failed"]))
        self.assertEqual(run.deployment_state(["Deployment failed", "a", "Your deployment failed", "b",
                                               "Deployment failed", "a"]),
                         (None, ["Deployment failed; a", "Your deployment failed; b"]))

    def test_the_banner_before_the_failure_heading_is_its_error(self) -> None:
        banner = "The zone(s) 'None' for resource 'x' is not supported. The supported zones are '1,2,3'."
        for texts in (["Home", "Refresh", banner, "Your deployment failed", "Copilot Diagnose Button", "Deployment details"],
                      ["Home", banner, "Click here for details", "Your deployment failed", "Diagnose with Copilot"]):
            with self.subTest(texts=texts):
                self.assertEqual(run.deployment_state(texts), (None, [f"Your deployment failed; {banner}"]))

    def test_the_real_overview_gives_one_failure_with_its_banner(self) -> None:
        # Read from a failed deployment's overview in the Portal on 2026-12-10 (#706): the heading comes twice,
        # once with its Copilot button in its name, and the buttons and icons follow it.
        banner = "Resource /x/y referenced by resource /x/z was not found. Click here for details"
        texts = ["Delete", "Cancel", "Redeploy", "Download", "Refresh", banner,
                 "Your deployment failed Copilot Diagnose Button", "Your deployment failed", "Copilot Diagnose Button",
                 "Copilot Icon", "Diagnose with Copilot", "Offering icon", "Deployment name : probe-fail Subscription :"]
        self.assertEqual(run.deployment_state(texts), (None, [f"Your deployment failed; {banner}"]))

    def test_a_failure_without_a_banner_keeps_the_next_line_that_is_no_button(self) -> None:
        # The toolbar's last button right before the heading is no banner; the Copilot button after it is no error.
        self.assertEqual(run.deployment_state(["Home", "Refresh", "Your deployment failed", "Copilot Diagnose Button",
                                               "Diagnose with Copilot", "Conflict: subnet in use"]),
                         (None, ["Your deployment failed; Conflict: subnet in use"]))
        self.assertEqual(run.deployment_state(["Your deployment failed", "Copilot Diagnose Button"]),
                         (None, ["Your deployment failed"]))

    def test_a_running_deployment_comes_with_the_failures_on_screen(self) -> None:
        self.assertEqual(run.deployment_state(["Deployment failed", "Deployment is in progress"]),
                         ("Deployment is in progress", ["Deployment failed"]))

    def test_a_deployment_status_after_a_failure_is_not_its_detail(self) -> None:
        # The detail is the failure's identity: another deployment's status changes as it ends.
        for status in ("Deployment is in progress", "Your deployment is complete", "Deployment succeeded",
                       "Your deployment failed"):
            with self.subTest(status=status):
                self.assertIn("Deployment failed", run.deployment_state(["Deployment failed", "", status])[1])

    def test_a_finished_deployment_and_other_text_are_no_deployment(self) -> None:
        for texts in ([], ["Your deployment is complete", "Go to resource"], ["Deployment succeeded"],
                      ["Deployments", "Deployment name", "Deployment details"],
                      ["How to check the deployment is in progress"]):
            with self.subTest(texts=texts):
                self.assertEqual(run.deployment_state(texts), (None, []))

    def test_a_screen_whose_main_frame_says_nothing_is_no_reading(self) -> None:
        self.assertIsNone(run.texts_of([]))
        self.assertIsNone(run.texts_of([None, '- heading "Deployment is in progress"']))
        self.assertIsNone(run.texts_of(["  \n", '- heading "Deployment is in progress"']))
        self.assertEqual(run.texts_of(['- heading "Home"', None, "- text: x"]), ["Home", "x"])

    def test_the_maximum_wait_is_an_argument_of_30_minutes_by_default(self) -> None:
        required = ["--steps", "s", "--recording", "r", "--log-dir", "l", "--run-id", "i", "--tenant-id", "t",
                    "--tenant-domain", "d", "--state", "s", "--auth-state", "a"]
        self.assertEqual(run.parse_args(required).deployment_timeout_minutes, 30)
        self.assertEqual(run.parse_args(required + ["--deployment-timeout-minutes", "90"]).deployment_timeout_minutes, 90)
        self.assertIsNone(run.parse_args(required).console_dir)                                # #631
        self.assertEqual(run.parse_args(required + ["--console-dir", "c"]).console_dir, Path("c"))
        for wrong in ("0", "-5", "ten"):
            with self.subTest(wrong=wrong), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                run.parse_args(required + ["--deployment-timeout-minutes", wrong])


class DeploymentWaitTests(RunnerTestCase):
    """A lookup that finds nothing while the Portal shows a deployment still running waits for it
    to end, up to the maximum (#328): a label, a form's first field, a resource a chain names and
    the Expected Result. A failed deployment is reported as such, and a step with no deployment
    keeps its timing."""

    TOP_BAR = FindOnScreenTests.TOP_BAR
    RUNNING = TOP_BAR + '- heading "Deployment is in progress" [level=2]\n- text: "Deployment name: Microsoft.VM-1"\n'
    COMPLETE = TOP_BAR + '- heading "Your deployment is complete" [level=2]\n- button "Go to resource"\n'
    OBJECT_ID = "11111111-2222-4333-8444-555555555555"
    FAILED = (TOP_BAR + '- heading "Your deployment failed" [level=2]\n'
              f'- text: "Resource {OBJECT_ID} in contoso.onmicrosoft.com failed: Conflict"\n')
    GO = {"kind": "action", "labels": ["Go to resource"], "line": 4}
    STEP = {"id": "9.9.1", "title": "One", "items": [GO], "images": [], "expected": "Deployment succeeds"}

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text("# Lab\n", encoding="utf-8")
        POPUP_RECORD.update(popups=None, made=0)

    act = FindOnScreenTests.act
    LoadingPage = FindOnScreenTests.LoadingPage

    def ending(self, screen: Screen, at: float, tree: str, *entries) -> FakePage:
        """A page whose deployment ends `at` seconds after the start: from the first wait at or
        after that moment, the screen shows `tree` and `entries`."""
        def end(_waits: int) -> None:
            if page.now >= at and screen.tree != tree:
                screen.tree = tree
                screen.add(*entries)

        page = self.LoadingPage(end)
        return page

    @staticmethod
    def said(printed) -> list[str]:
        return [str(c.args[0]) for c in printed.call_args_list if c.args]

    def test_a_label_that_shows_once_the_deployment_completes_is_used_without_asking(self) -> None:
        go = ScreenNode()
        screen = Screen(tree=self.RUNNING)
        page = self.ending(screen, 150, self.COMPLETE, ("button", "Go to resource", go))
        with mock.patch("builtins.print") as printed:
            record, r = self.act(screen, self.GO, "Go to resource", page=page)
        self.assertEqual((record["outcome"], go.clicked, r.ask.prompts), ("match", 1, []))
        self.assertGreaterEqual(page.now, 150)
        self.assertLess(page.now, 150 + run.DEPLOYMENT_POLL_MS / 1000 + run.SETTLE_MS / 1000 + 1)
        lines = self.said(printed)
        waiting = [line for line in lines if "deployment is still running" in line]
        self.assertEqual(len(waiting), 1)                                 # said once, not every poll
        self.assertIn("30 min", waiting[0])
        self.assertIn("'Go to resource'", waiting[0])
        self.assertEqual(len([line for line in lines if line.startswith("  still waiting")]), 2)   # each minute
        self.assertIn("Found 'Go to resource' after waiting 2 min 25 s for the deployment.", lines)
        self.assertEqual(self.recording["steps"]["9.9.1"]["labels"], {})

    def test_a_failed_deployment_is_reported_as_such_and_nobody_is_asked(self) -> None:
        screen = Screen(tree=self.RUNNING)
        page = self.ending(screen, 90, self.FAILED)
        with mock.patch("builtins.print") as printed:
            record, r = self.act(screen, self.GO, "Go to resource", page=page)
        self.assertEqual((record["outcome"], record["severity"], r.ask.prompts), ("unknown", None, []))
        self.assertLess(page.now, 90 + run.DEPLOYMENT_POLL_MS / 1000 + 1)
        self.assertTrue(record["observed"].startswith("the Portal's deployment failed: Your deployment failed; "))
        r.write(record)                                                   # scrubbed as any observed text
        written = json.loads((self.tmp / "logs" / "test" / "results.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(written["observed"], "the Portal's deployment failed: Your deployment failed; "
                                              "Resource <id> in [tenantdomain] failed: Conflict")
        self.assertEqual(self.recording["steps"]["9.9.1"]["labels"], {})
        self.assertTrue(any("deployment failed" in line for line in self.said(printed)))

    def test_a_deployment_that_failed_before_the_lookup_ended_is_reported_without_waiting(self) -> None:
        record, r = self.act(Screen(tree=self.FAILED), self.GO, "Go to resource")
        self.assertEqual((record["outcome"], r.ask.prompts), ("unknown", []))
        self.assertIn("the Portal's deployment failed", record["observed"])
        self.assertLess(r.page.now, run.FIND_TIMEOUT_MS / 1000 + 1)

    def test_a_deployment_still_running_at_the_maximum_is_reported_and_nobody_is_asked(self) -> None:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(deployment_timeout_minutes=2), ask=Answers())
        with mock.patch("builtins.print") as printed:
            record, _ = self.act(Screen(tree=self.RUNNING), self.GO, "Go to resource", runner=r)
        self.assertEqual((record["outcome"], r.ask.prompts), ("unknown", []))
        self.assertEqual(record["observed"], "the Portal's deployment was still running after 2 min, "
                                             "the longest the run waits (-DeploymentTimeoutMinutes)")
        start = run.FIND_TIMEOUT_MS / 1000
        self.assertGreaterEqual(r.page.now, start + 120)
        self.assertLess(r.page.now, start + 120 + run.DEPLOYMENT_POLL_MS / 1000 + 1)
        self.assertTrue(any("2 min" in line for line in self.said(printed) if "still running" in line))

    def test_a_label_missing_without_a_deployment_is_asked_about_after_the_normal_time(self) -> None:
        screen = Screen(tree=self.COMPLETE)                               # a finished deployment is none
        with mock.patch("builtins.print") as printed:
            record, r = self.act(screen, self.GO, "Go to resource")
        self.assertEqual((record["outcome"], len(r.ask.prompts)), ("unknown", 1))
        self.assertLess(r.page.now, run.FIND_TIMEOUT_MS / 1000 + 1)
        self.assertFalse([line for line in self.said(printed) if "deployment" in line])

    def test_a_label_still_missing_after_the_deployment_is_asked_about_after_one_more_lookup(self) -> None:
        screen = Screen(tree=self.RUNNING)
        page = self.ending(screen, 60, self.COMPLETE)                     # no 'Go to resource' after all
        with mock.patch("builtins.print") as printed:
            record, r = self.act(screen, self.GO, "Go to resource", page=page)
        self.assertEqual((record["outcome"], len(r.ask.prompts)), ("unknown", 1))
        self.assertIn("The deployment has ended after 55 s: looking for 'Go to resource' again.", self.said(printed))
        self.assertGreaterEqual(page.now, 60 + run.FIND_TIMEOUT_MS / 1000)
        self.assertLess(page.now, 60 + run.DEPLOYMENT_POLL_MS / 1000 + run.FIND_TIMEOUT_MS / 1000 + 1)

    def stuck_overview(self) -> tuple[Screen, ScreenNode, ScreenNode]:
        """An overview that keeps 'Deployment is in progress' until its Refresh is clicked, as the
        Bastion overview did on 2026-10-15: the screen, the Refresh button and 'Go to resource'."""
        go = ScreenNode()
        screen = Screen(tree=self.RUNNING)

        def complete() -> None:
            screen.tree = self.COMPLETE
            screen.add(("button", "Go to resource", go))

        refresh = ScreenNode(on_click=complete)
        screen.add(("button", "Refresh", refresh))
        return screen, refresh, go

    def test_an_overview_that_lags_is_refreshed_between_polls(self) -> None:
        screen, refresh, go = self.stuck_overview()
        page = FakePage()
        with mock.patch("builtins.print") as printed:
            record, r = self.act(screen, self.GO, "Go to resource", page=page)
        self.assertEqual((record["outcome"], go.clicked, refresh.clicked, page.reloads, r.ask.prompts),
                         ("match", 1, 1, 0, []))
        start = run.FIND_TIMEOUT_MS / 1000
        self.assertGreaterEqual(page.now, start + run.DEPLOYMENT_REFRESH_S)
        self.assertLess(page.now, start + run.DEPLOYMENT_REFRESH_S + run.DEPLOYMENT_POLL_MS / 1000
                        + run.SETTLE_MS / 1000 + 1)
        self.assertIn("The overview still says the deployment is in progress: clicked its Refresh, "
                      f"and again every {run.DEPLOYMENT_REFRESH_S} s while it does.", self.said(printed))

    def test_an_overview_is_refreshed_every_interval_and_said_once(self) -> None:
        refresh = ScreenNode()                                            # the overview never catches up
        screen = Screen(("button", "Refresh", refresh), tree=self.RUNNING)
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(deployment_timeout_minutes=2), ask=Answers())
        with mock.patch("builtins.print") as printed:
            record, _ = self.act(screen, self.GO, "Go to resource", runner=r)
        self.assertEqual(record["outcome"], "unknown")
        self.assertEqual((refresh.clicked, r.page.reloads), (120 // run.DEPLOYMENT_REFRESH_S - 1, 0))
        self.assertEqual(len([line for line in self.said(printed) if "clicked its Refresh" in line]), 1)

    def test_the_newest_refresh_button_is_clicked(self) -> None:
        screen, refresh, go = self.stuck_overview()
        older = ScreenNode()                                              # a blade behind the overview
        screen.entries.insert(0, ("button", "Refresh", older))
        with mock.patch("builtins.print"):
            record, _ = self.act(screen, self.GO, "Go to resource")
        self.assertEqual((record["outcome"], older.clicked, refresh.clicked), ("match", 0, 1))

    def test_the_refresh_of_the_overviews_frame_is_clicked_not_a_child_frames(self) -> None:
        screen, refresh, go = self.stuck_overview()                       # the overview is in the main frame
        unrelated = ScreenNode()
        child = Screen(("button", "Refresh", unrelated), tree=self.TOP_BAR)   # an Entra blade's own Refresh
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        step = {"id": "9.9.1", "title": "One", "items": [self.GO], "images": []}
        with mock.patch.object(run, "all_frames", lambda page: [screen, child]),                 mock.patch.object(run.time, "monotonic", lambda: r.page.now),                 mock.patch.object(run, "candidates_on_screen", return_value=[]),                 mock.patch("builtins.print"):
            record = self.quietly(lambda: r.act_on_label(step, self.GO, "Go to resource", None))
        self.assertEqual((record["outcome"], unrelated.clicked, refresh.clicked), ("match", 0, 1))

    def test_an_overview_without_a_refresh_button_is_reloaded(self) -> None:
        go = ScreenNode()
        screen = Screen(tree=self.RUNNING)
        page = FakePage()

        def complete() -> None:
            screen.tree = self.COMPLETE
            screen.add(("button", "Go to resource", go))

        page.on_reload = complete
        with mock.patch("builtins.print") as printed:
            record, r = self.act(screen, self.GO, "Go to resource", page=page)
        self.assertEqual((record["outcome"], go.clicked, page.reloads, r.ask.prompts), ("match", 1, 1, []))
        self.assertTrue(any("reloaded the page" in line for line in self.said(printed)))

    def test_a_refresh_that_fails_does_not_end_the_wait(self) -> None:
        refresh = ScreenNode()
        refresh.fail = run.PlaywrightError("Element is not attached to the DOM")
        screen = Screen(("button", "Refresh", refresh), tree=self.RUNNING)
        page = self.ending(screen, 100, self.COMPLETE, ("button", "Go to resource", ScreenNode()))
        with mock.patch("builtins.print") as printed:
            record, _ = self.act(screen, self.GO, "Go to resource", page=page)
        self.assertEqual((record["outcome"], page.reloads), ("match", 0))
        self.assertGreaterEqual(refresh.calls.count("click"), 1)
        self.assertFalse([line for line in self.said(printed) if "overview still says" in line])

    def test_a_running_notification_alone_is_waited_for_without_a_refresh(self) -> None:
        # 'Initializing deployment...' is a notification, which updates by itself: no click, no reload.
        notification = self.TOP_BAR + "- text: Initializing deployment...\n"
        other = ScreenNode()                                              # the blade under the pane
        screen = Screen(("button", "Refresh", other), tree=notification)
        page = self.ending(screen, 100, self.COMPLETE, ("button", "Go to resource", ScreenNode()))
        with mock.patch("builtins.print") as printed:
            record, r = self.act(screen, self.GO, "Go to resource", page=page)
        self.assertEqual((record["outcome"], other.clicked, page.reloads, r.ask.prompts), ("match", 0, 0, []))
        self.assertGreaterEqual(page.now, 100)
        self.assertEqual(len([line for line in self.said(printed) if "deployment is still running" in line]), 1)

    def on(self, screen: Screen, r: run.Runner, call):
        """`call()` with `screen` as the page's only frame and the page's clock for time."""
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]), mock.patch("builtins.print"):
            return call()

    def test_a_form_field_and_a_resource_wait_for_the_deployment_too(self) -> None:
        field = ScreenNode(tag="input")
        screen = Screen(tree=self.RUNNING)
        page = self.ending(screen, 100, self.COMPLETE + '- textbox "Name"\n', ("textbox", "Name", field))
        r = run.Runner(page, STEPS, self.recording, self.args(), ask=Answers())
        item = {"kind": "field", "label": "Name", "value": "x", "line": 5}
        record = self.on(screen, r, lambda: r.act_on_label(self.STEP, item, "Name", "web-01", form_start=True))
        self.assertEqual((record["outcome"], field.filled, r.ask.prompts, r.records), ("match", ["web-01"], [], []))
        self.assertGreaterEqual(page.now, 100)
        link = ScreenNode()
        screen = Screen(tree=self.RUNNING)
        page = self.ending(screen, 100, self.COMPLETE, ("link", "dev-skycraft-swc-lb", link))
        r = run.Runner(page, STEPS, self.recording, self.args(), ask=Answers())
        chain = {"kind": "navigation", "labels": ["dev-skycraft-swc-lb"], "resources": [0], "line": 6}
        record = self.on(screen, r, lambda: r.open_resource(self.STEP, chain, "dev-skycraft-swc-lb"))
        self.assertEqual((record["outcome"], link.clicked), ("match", 1))
        self.assertGreaterEqual(page.now, 100)

    SEARCH_BOX = FindOnScreenTests.SEARCH_BOX
    OLD_FAILURE = '- text: Deployment failed\n- text: "Deployment to resource group \'rg-old\' failed."\n'

    def test_an_earlier_failure_left_on_screen_does_not_fail_a_deployment_that_completes(self) -> None:
        # The race: the running line goes, the old failure stays, and 'Go to resource' renders a moment later.
        go = ScreenNode()
        screen = Screen(tree=self.RUNNING + self.OLD_FAILURE)

        def finish(_waits: int) -> None:
            if page.now >= 60 and "complete" not in screen.tree:
                screen.tree = self.COMPLETE + self.OLD_FAILURE
            if page.now >= 66 and not screen.entries:
                screen.add(("button", "Go to resource", go))

        page = self.LoadingPage(finish)
        with mock.patch("builtins.print") as printed:
            record, r = self.act(screen, self.GO, "Go to resource", page=page)
        self.assertEqual((record["outcome"], go.clicked, r.ask.prompts), ("match", 1, []))
        self.assertIn("The deployment has ended after 55 s: looking for 'Go to resource' again.", self.said(printed))
        self.assertEqual(r.reported_failures, {"Deployment failed; Deployment to resource group 'rg-old' failed."})

    def test_a_stale_failure_right_before_a_running_overview_keeps_its_identity(self) -> None:
        # The failure line has no detail of its own: the overview's status follows it and changes.
        go = ScreenNode()
        screen = Screen(tree=self.TOP_BAR + "- text: Deployment failed\n" + self.RUNNING[len(self.TOP_BAR):])

        def finish(_waits: int) -> None:
            if page.now >= 60 and "complete" not in screen.tree:
                screen.tree = self.TOP_BAR + "- text: Deployment failed\n" + self.COMPLETE[len(self.TOP_BAR):]
            if page.now >= 66 and not screen.entries:
                screen.add(("button", "Go to resource", go))

        page = self.LoadingPage(finish)
        with mock.patch("builtins.print"):
            record, r = self.act(screen, self.GO, "Go to resource", page=page)
        self.assertEqual((record["outcome"], go.clicked, r.ask.prompts), ("match", 1, []))

    def test_a_failure_a_wait_passed_over_is_not_reported_at_the_next_miss(self) -> None:
        go = ScreenNode()
        screen = Screen(tree=self.RUNNING + self.OLD_FAILURE)
        page = self.ending(screen, 60, self.COMPLETE + self.OLD_FAILURE, ("button", "Go to resource", go))
        r = run.Runner(page, STEPS, self.recording, self.args(), ask=Answers())
        with mock.patch("builtins.print"):
            first, _ = self.act(screen, self.GO, "Go to resource", runner=r)
            second, _ = self.act(screen, {"kind": "action", "labels": ["Overview"], "line": 7}, "Overview", runner=r)
        self.assertEqual((first["outcome"], go.clicked), ("match", 1))
        self.assertEqual((second["outcome"], len(r.ask.prompts)), ("unknown", 1))       # asked, not blamed
        self.assertNotIn("deployment failed", second["observed"] or "")

    def test_a_failure_already_reported_lets_the_lookup_go_on_as_usual(self) -> None:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        first, _ = self.act(Screen(tree=self.FAILED), self.GO, "Go to resource", runner=r)
        self.assertEqual((first["outcome"], r.ask.prompts), ("unknown", []))
        with mock.patch("builtins.print") as printed:           # the person skipped the step; the next one misses
            second, _ = self.act(Screen(tree=self.FAILED), {"kind": "action", "labels": ["Overview"], "line": 7},
                                 "Overview", runner=r)
        self.assertEqual((second["outcome"], len(r.ask.prompts)), ("unknown", 1))       # the person is asked
        self.assertIn("A deployment failure is still on screen, reported already: looking for 'Overview' as usual.",
                      self.said(printed))
        self.assertLess(r.page.now, 2 * (run.FIND_TIMEOUT_MS / 1000 + 1))

    def test_an_answer_about_a_label_looked_up_past_a_failure_is_used_but_never_recorded(self) -> None:
        overview = ScreenNode()
        item = {"kind": "action", "labels": ["Overview"], "line": 7}
        for answer, outcome, clicked in (("1", "drift", 1), ("g", "drift", 0), ("i", "match", 0)):
            with self.subTest(answer=answer):
                self.recording["steps"]["9.9.1"]["labels"] = {}
                r = run.Runner(FakePage(), STEPS, self.recording, self.args(run_id=f"past-{answer}"),
                               ask=Answers(answer))
                self.act(Screen(tree=self.FAILED), self.GO, "Go to resource", runner=r)   # reported: unknown
                overview.clicked = 0
                screen = Screen(("link", "Overview (preview)", overview), tree=self.FAILED)
                with mock.patch("builtins.print") as printed:
                    record, _ = self.act(screen, item, "Overview", runner=r,
                                         candidates=[run.Candidate("link", "Overview (preview)")])
                self.assertEqual((record["outcome"], overview.clicked, len(r.ask.prompts)), (outcome, clicked, 1))
                self.assertIn(run.PAST_FAILURE, self.said(printed))
                self.assertEqual(self.recording["steps"]["9.9.1"]["labels"], {})
                saved = json.loads((self.tmp / "rec.json").read_text(encoding="utf-8"))
                self.assertNotIn("Overview", saved["steps"].get("9.9.1", {}).get("labels", {}))
                if answer == "1":
                    self.assertEqual((record["severity"], record["workaround"], record["proposedEdit"]),
                                     ("misleading", True, None))

    def test_a_failure_already_reported_lets_a_resource_be_searched_for(self) -> None:
        lb = "dev-skycraft-swc-lb"
        screen = Screen(tree=self.FAILED)
        found = ScreenNode(section=("", "Resources", lb))
        ResourceTests.with_search(self, screen, ("option", lb, found))
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        chain = {"kind": "navigation", "labels": [lb], "resources": [0], "line": 6}
        r.reported_failures.add("Your deployment failed; Resource " + self.OBJECT_ID
                                + " in contoso.onmicrosoft.com failed: Conflict")
        record = self.on(screen, r, lambda: r.open_resource(self.STEP, chain, lb, at_start=True))
        self.assertEqual((record["outcome"], record["observed"], found.clicked),
                         ("match", "opened from the Portal's search", 1))

    def test_a_screen_that_cannot_be_read_for_a_while_does_not_end_the_wait(self) -> None:
        go = ScreenNode()

        class Unreadable(Screen):
            """A frame whose snapshot times out while `blind` is set, as on a Portal re-rendering."""
            blind = False

            def locator(self, selector: str):
                if selector == "body" and self.blind:
                    class Body:
                        def aria_snapshot(self, timeout=None):
                            raise run.PlaywrightError("Timeout 2000ms exceeded")
                    return Body()
                return super().locator(selector)

        screen = Unreadable(tree=self.RUNNING)

        def render(_waits: int) -> None:
            screen.blind = 30 <= page.now < 45 or 70 <= page.now < 75
            if page.now >= 50 and screen.tree == self.RUNNING:
                screen.tree = ""                                 # empty for a moment: navigating
            if page.now >= 60 and screen.tree == "":
                screen.tree = self.RUNNING
            if page.now >= 100 and not screen.entries:
                screen.tree = self.COMPLETE
                screen.add(("button", "Go to resource", go))

        page = self.LoadingPage(render)
        with mock.patch("builtins.print") as printed:
            record, r = self.act(screen, self.GO, "Go to resource", page=page)
        self.assertEqual((record["outcome"], go.clicked, r.ask.prompts), ("match", 1, []))
        self.assertFalse([line for line in self.said(printed) if "has ended" in line])

    def check(self, screen: Screen, page: FakePage, **args) -> tuple[dict, run.Runner, list[str]]:
        """check_result for STEP, whose recorded result is 'Your deployment is complete', against
        `screen`: the record written, the runner and what the console said."""
        self.recording["steps"]["9.9.1"]["result"] = {"text": "Your deployment is complete"}
        r = run.Runner(page, STEPS, self.recording, self.args(**args), ask=Answers())
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "text_on_screen", lambda page, text: text in screen.tree), \
                mock.patch("builtins.print") as printed:
            r.check_result(self.STEP, r.step_entry(self.STEP))
        return r.records[-1], r, self.said(printed)

    def test_the_expected_result_waits_for_the_deployment(self) -> None:
        screen = Screen(tree=self.RUNNING)
        page = self.ending(screen, 400, self.COMPLETE)
        record, _, said = self.check(screen, page)
        self.assertEqual((record["kind"], record["outcome"]), ("result", "match"))
        self.assertGreaterEqual(page.now, 400)
        self.assertLess(page.now, 400 + run.DEPLOYMENT_POLL_MS / 1000 + 1)
        self.assertTrue(any("the Expected Result" in line for line in said if "still running" in line))

    def test_the_expected_result_of_a_failed_deployment_is_reported_as_such(self) -> None:
        screen = Screen(tree=self.RUNNING)
        record, _, _ = self.check(screen, self.ending(screen, 30, self.FAILED))
        self.assertEqual((record["outcome"], record["severity"]), ("unknown", None))
        self.assertTrue(record["observed"].startswith(
            "the Portal's deployment failed: Your deployment failed; Resource <id>"))

    def test_an_expected_result_missing_after_the_deployment_says_how_long_it_was_looked_for(self) -> None:
        screen = Screen(tree=self.RUNNING)
        record, _, _ = self.check(screen, self.ending(screen, 100, self.TOP_BAR))
        self.assertEqual((record["outcome"], record["observed"]),
                         ("drift", f"text not on screen within {run.RESULT_TIMEOUT_S} s, 1 min 25 s of waiting "
                                   f"for a deployment, and {run.RESULT_TIMEOUT_S} s after it ended"))

    def test_the_expected_result_of_a_deployment_past_the_maximum_is_unknown(self) -> None:
        record, r, _ = self.check(Screen(tree=self.RUNNING), FakePage(), deployment_timeout_minutes=1)
        self.assertEqual(record["outcome"], "unknown")
        self.assertIn("still running after 1 min", record["observed"])
        self.assertGreaterEqual(r.page.now, run.RESULT_TIMEOUT_S + 60)
        self.assertLess(r.page.now, run.RESULT_TIMEOUT_S + 60 + run.DEPLOYMENT_POLL_MS / 1000 + 1)

    DENIAL = "has locks applied"

    def bell_check(self, expected: str, bell: bool = True, in_pane: bool = True) -> tuple[dict, list[str]]:
        """check_result for a step whose Expected Result is `expected` and whose recorded text is DENIAL:
        the toast is gone; the Notifications button (when `bell`) shows the text (when `in_pane`) and
        Escape closes the pane. Returns the record and the keys pressed."""
        screen = Screen(tree=self.TOP_BAR)
        pressed: list[str] = []
        page = FakePage()
        page.keyboard = mock.Mock(press=lambda key: (pressed.append(key), setattr(screen, "tree", self.TOP_BAR)))
        if bell:
            screen.add(("button", "Notifications", ScreenNode(
                on_click=lambda: setattr(screen, "tree", self.TOP_BAR + (f"- text: {self.DENIAL}\n" if in_pane else "")))))
        step = {**self.STEP, "expected": expected}
        self.recording["steps"]["9.9.1"]["result"] = {"text": self.DENIAL}
        r = run.Runner(page, STEPS, self.recording, self.args(), ask=Answers())
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "text_on_screen", lambda page, text: text in screen.tree), \
                mock.patch("builtins.print"):
            r.check_result(step, r.step_entry(step))
        return r.records[-1], pressed

    def test_a_result_the_guide_puts_in_the_notification_bell_is_looked_for_there(self) -> None:
        record, pressed = self.bell_check("A notification says it (open the notification bell if it is not on screen).")
        self.assertEqual((record["outcome"], record["observed"]), ("match", "found in the notification bell"))
        self.assertEqual(pressed, ["Escape"])

    def test_a_result_that_the_bell_does_not_hold_either_is_reported_as_before(self) -> None:
        for bell, in_pane in ((True, False), (False, False)):
            with self.subTest(bell=bell):
                record, _ = self.bell_check("Open the notification bell.", bell=bell, in_pane=in_pane)
                self.assertEqual((record["outcome"], record["observed"]),
                                 ("drift", f"text not on screen within {run.RESULT_TIMEOUT_S} s"))

    def test_a_result_the_guide_does_not_put_in_the_bell_is_not_looked_for_there(self) -> None:
        record, pressed = self.bell_check("A notification says it.")
        self.assertEqual((record["outcome"], pressed), ("drift", []))

    def tab_check(self, expected: str, tab: str) -> dict:
        """check_result when the text DENIAL shows only after the tab named `tab` is clicked."""
        screen = Screen(tree=self.TOP_BAR)
        screen.add(("tab", tab, ScreenNode(on_click=lambda: setattr(screen, "tree", f"- text: {self.DENIAL}\n"))))
        self.recording["steps"]["9.9.1"]["result"] = {"text": self.DENIAL}
        step = {**self.STEP, "expected": expected}
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "text_on_screen", lambda page, text: text in screen.tree), \
                mock.patch("builtins.print"):
            r.check_result(step, r.step_entry(step))
        return r.records[-1]

    def test_a_result_the_guide_puts_on_a_tab_is_looked_for_there(self) -> None:
        on_tab = "On the **Role assignments** tab of **Access Control (IAM)**, the role is listed."
        record = self.tab_check(on_tab, "Role assignments")
        self.assertEqual((record["outcome"], record["observed"]), ("match", "found on the Role assignments tab"))
        self.assertEqual(self.tab_check(on_tab, "Deny assignments")["outcome"], "drift")
        self.assertEqual(self.tab_check("The role is listed.", "Role assignments")["outcome"], "drift")

    def test_an_expected_result_without_a_deployment_keeps_its_timing(self) -> None:
        record, r, said = self.check(Screen(tree=self.TOP_BAR), FakePage())
        self.assertEqual((record["outcome"], record["severity"], record["observed"]),
                         ("drift", "misleading", f"text not on screen within {run.RESULT_TIMEOUT_S} s"))
        self.assertGreaterEqual(r.page.now, run.RESULT_TIMEOUT_S)
        self.assertLess(r.page.now, run.RESULT_TIMEOUT_S + 1)
        self.assertFalse([line for line in said if "deployment" in line])


class ResourceTests(RunnerTestCase):
    """A resource a navigation chain names in a code span (#199): opened as the one link, grid
    cell or row of its exact name, or else, when it opens the chain, as the exact result of the
    Portal's global search; never asked about; and blocking drift of the step, with no proposed
    edit, when it is not found."""

    LB = "dev-skycraft-swc-lb"
    ITEM = {"kind": "navigation", "labels": ["Load balancers", LB, "Backend pools"], "resources": [1], "line": 594}
    STEP = {"id": "9.9.1", "title": "One", "portal": True, "expected": None, "images": ["images/Step-9.9.1.png"],
            "items": [ITEM]}

    SEARCH_BOX = "Search resources, services, and docs (G+/)"

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text("# Lab\n", encoding="utf-8")
        POPUP_RECORD.update(popups=None, made=0)

    def with_search(self, screen: Screen, *results) -> ScreenNode:
        """Put the Portal's global search box on `screen`; once something is typed into it, its
        dropdown holds `results`. Returns the box."""
        dropdown = ScreenNode(attrs={"id": "results"}, children=Screen(*results), tree="- listbox")
        box = ScreenNode(attrs={"aria-controls": "results"}, on_fill=lambda: screen.add(("listbox", "", dropdown)))
        screen.add(("combobox", self.SEARCH_BOX, box))
        return box

    @staticmethod
    def result(section: str, whole: str) -> ScreenNode:
        return ScreenNode(section=("", section, whole))

    def open(self, screen: Screen, name: str = LB, at_start: bool = True) -> tuple[dict, run.Runner, mock.MagicMock]:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]) as candidates:
            record = self.quietly(lambda: r.open_resource(self.STEP, self.ITEM, name, at_start=at_start))
        return record, r, candidates

    def test_the_link_of_that_name_is_clicked_without_asking(self) -> None:
        link, button = ScreenNode(), ScreenNode()
        record, r, _ = self.open(Screen(("button", self.LB, button), ("link", self.LB, link)))
        self.assertEqual((record["kind"], record["label"], record["outcome"]), ("navigation", self.LB, "match"))
        self.assertEqual((link.clicked, button.clicked, r.ask.prompts), (1, 0, []))
        self.assertEqual(self.recording["steps"]["9.9.1"]["labels"], {})        # nothing to replay

    def test_a_grid_cell_or_a_row_of_that_name_counts_too(self) -> None:
        for role in ("gridcell", "row"):
            with self.subTest(role=role):
                node = ScreenNode()
                record, _, _ = self.open(Screen((role, self.LB, node), ("link", self.LB + "-pip", ScreenNode())))
                self.assertEqual((record["outcome"], node.clicked), ("match", 1))

    def test_a_resource_not_on_screen_is_opened_from_the_global_search(self) -> None:
        screen = Screen(("link", self.LB + "-pip", ScreenNode()))
        found, near = self.result("Resources", self.LB), self.result("Resources", self.LB + "-pip")
        box = self.with_search(screen, ("option", self.LB, found), ("option", self.LB + "-pip", near))
        record, r, candidates = self.open(screen)
        self.assertEqual((record["outcome"], record["observed"]), ("match", "opened from the Portal's search"))
        self.assertEqual((box.filled, box.pressed, found.clicked, near.clicked, r.ask.prompts),
                         ([self.LB], [], 1, 0, []))                              # opened: nothing to close
        self.assertGreaterEqual(r.page.now, run.FIND_TIMEOUT_MS / 1000)          # the screen first, as long as a label
        candidates.assert_not_called()

    def test_a_resource_result_named_by_its_name_and_type_is_opened(self) -> None:
        # Run 20261208-101645 (#650): option "dev-skycraft-swc-vnet Virtual network", the name in a
        # <strong>; the result's text reads 'dev-skycraft-swc-vnetVirtual network' (probe, same day).
        for whole in (f"{self.LB}Load balancer", f"{self.LB} Load balancer"):
            with self.subTest(whole=whole):
                option, name = self.result("Resources", whole), self.result("Resources", whole)
                docs = self.result("Documentation (99+)", whole)
                screen = Screen()
                self.with_search(screen, ("option", whole, option), ("text", self.LB, name), ("text", self.LB, docs))
                record, r, _ = self.open(screen)
                self.assertEqual((record["outcome"], record["observed"]), ("match", "opened from the Portal's search"))
                self.assertEqual((name.clicked, option.clicked, docs.clicked, r.ask.prompts), (1, 0, 0, []))

    def test_a_longer_resource_name_is_not_taken_for_the_name_and_type(self) -> None:
        longer = self.result("Resources", f"{self.LB}-pipPublic IP address")   # the name highlighted in it
        screen = Screen()
        self.with_search(screen, ("text", self.LB, longer))
        record, _, _ = self.open(screen)
        self.assertEqual((record["outcome"], longer.clicked), ("drift", 0))

    def test_two_resources_named_by_name_and_type_stay_ambiguous(self) -> None:
        first, second = (self.result("Resources", f"{self.LB}Load balancer") for _ in range(2))
        screen = Screen()
        self.with_search(screen, ("text", self.LB, first), ("text", self.LB, second))
        record, _, _ = self.open(screen)
        # An ambiguous text match counts as not found (find_in_roles): no result opened.
        self.assertEqual((record["outcome"], record["severity"]), ("drift", "blocking"))
        self.assertEqual((first.clicked, second.clicked), (0, 0))

    def test_later_in_a_chain_a_resource_is_looked_for_on_screen_only(self) -> None:
        # The label before it opened a picker or a list (5.3.6, 5.2.3): a search would leave it.
        screen = Screen(("link", self.LB + "-pip", ScreenNode()))
        found = self.result("Resources", self.LB)
        box = self.with_search(screen, ("option", self.LB, found))
        record, r, _ = self.open(screen, at_start=False)
        self.assertEqual((record["outcome"], record["severity"], record["category"]),
                         ("drift", "blocking", run.MISSING_RESOURCE))
        self.assertEqual(record["observed"], f"no link, cell or row named '{self.LB}' on screen")
        self.assertEqual((box.filled, found.clicked, r.ask.prompts), ([], 0, []))
        self.assertFalse((self.tmp / "logs" / "test" / "search-9.9.1.aria.txt").exists())
        on_screen = ScreenNode()
        record, _, _ = self.open(Screen(("gridcell", self.LB, on_screen)), at_start=False)
        self.assertEqual((record["outcome"], record["observed"], on_screen.clicked), ("match", None, 1))

    def test_the_global_search_types_the_name_with_its_placeholders_filled(self) -> None:
        self.recording["placeholders"]["[yourtenant]"] = "contoso"
        screen = Screen()
        vault = self.result("Resources", "contoso-skycraft-kv")
        box = self.with_search(screen, ("option", "contoso-skycraft-kv", vault))
        record, _, _ = self.open(screen, name="[yourtenant]-skycraft-kv")
        self.assertEqual((record["outcome"], box.filled, vault.clicked), ("match", ["contoso-skycraft-kv"], 1))

    def test_a_resource_neither_on_screen_nor_in_the_search_is_blocking_drift_of_the_step(self) -> None:
        button = ScreenNode()
        screen = Screen(("button", self.LB, button), ("link", self.LB + "-pip", ScreenNode()))
        box = self.with_search(screen, ("option", self.LB + "-pip", self.result("Resources", self.LB + "-pip")))
        record, r, candidates = self.open(screen)
        self.assertEqual((record["outcome"], record["severity"], record["category"]),
                         ("drift", "blocking", run.MISSING_RESOURCE))
        self.assertEqual(record["observed"], f"no link, cell or row named '{self.LB}' on screen, "
                                             "and no result of that name in the Portal's search")
        self.assertIsNone(record["proposedEdit"])
        self.assertEqual((r.ask.prompts, button.clicked), ([], 0))               # no candidate prompt, no stand-in
        candidates.assert_not_called()
        self.assertEqual(self.recording["steps"]["9.9.1"]["labels"], {})
        self.assertTrue((self.tmp / "logs" / "test" / "blade-9.9.1-594.aria.txt").is_file())
        self.assertTrue((self.tmp / "logs" / "test" / "search-9.9.1.aria.txt").is_file())
        self.assertEqual((box.filled, box.pressed), ([self.LB, ""], ["Escape"]))   # the search is closed again

    def test_several_exact_results_in_the_search_or_no_search_box_are_unknown(self) -> None:
        screen = Screen()
        first, second = self.result("Resources", self.LB), self.result("Resources", self.LB)
        box = self.with_search(screen, ("option", self.LB, first), ("option", self.LB, second))
        record, r, _ = self.open(screen)
        self.assertEqual((record["outcome"], record["observed"]),
                         ("unknown", f"ambiguous: 2 visible results match, none of them under Services named '{self.LB}'"))
        self.assertEqual((first.clicked, second.clicked, r.ask.prompts), (0, 0, []))
        self.assertEqual((box.filled, box.pressed), ([self.LB, ""], ["Escape"]))   # the search is closed again
        record, _, _ = self.open(Screen())
        self.assertEqual((record["outcome"], record["observed"]),
                         ("unknown", "LookupError: the Portal's search box is not on screen"))

    def test_two_resources_of_that_name_are_unknown_not_a_guess(self) -> None:
        first, second = ScreenNode(), ScreenNode()
        record, _, _ = self.open(Screen(("link", self.LB, first), ("link", self.LB, second)))
        self.assertEqual((record["outcome"], record["observed"]),
                         ("unknown", f"ambiguous: 2 visible elements match named '{self.LB}'"))
        self.assertEqual((first.clicked, second.clicked), (0, 0))

    def test_a_placeholder_is_filled_from_the_recording_and_one_left_is_unknown(self) -> None:
        self.recording["placeholders"]["[yourtenant]"] = "contoso"
        vault = ScreenNode()
        record, _, _ = self.open(Screen(("link", "contoso-skycraft-kv", vault)), name="[yourtenant]-skycraft-kv")
        self.assertEqual((record["outcome"], record["label"], vault.clicked), ("match", "[yourtenant]-skycraft-kv", 1))
        literal = ScreenNode()
        record, r, _ = self.open(Screen(("link", "skycraft-auth-[uniqueID]", literal)), name="skycraft-auth-[uniqueID]")
        self.assertEqual((record["outcome"], literal.clicked, r.ask.prompts), ("unknown", 0, []))
        self.assertEqual(record["observed"], "resource name 'skycraft-auth-[uniqueID]' has an unresolved placeholder; "
                                             "add a placeholder to the recording")

    def test_run_step_opens_the_resources_and_clicks_the_labels_in_order(self) -> None:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        done: list[tuple] = []

        def acting(how: str, **fields):
            def act(step, item, label, **where):
                done.append((how, label, *(v for k, v in where.items() if k not in ("state", "state_only", "from_anywhere"))))  # #296
                record = r.new_record(step, item["kind"], label)
                record.update(outcome="match", **fields)
                return record
            return act

        with mock.patch.object(r, "act_on_label", side_effect=acting("label")), \
                mock.patch.object(r, "open_resource", side_effect=acting("resource")):
            self.assertTrue(self.quietly(lambda: r.run_step(self.STEP)))
        self.assertEqual(done, [("label", "Load balancers"), ("resource", self.LB, False), ("label", "Backend pools")])
        done.clear()
        first = dict(self.ITEM, labels=[self.LB, "Backend pools"], resources=[0])
        with mock.patch.object(r, "act_on_label", side_effect=acting("label")), \
                mock.patch.object(r, "open_resource", side_effect=acting("resource")):
            self.assertTrue(self.quietly(lambda: r.run_step(dict(self.STEP, items=[first]))))
        self.assertEqual(done, [("resource", self.LB, True), ("label", "Backend pools")])   # at the start: searchable
        done.clear()
        missing = acting("resource", severity="blocking", category=run.MISSING_RESOURCE)
        with mock.patch.object(r, "act_on_label", side_effect=acting("label")), \
                mock.patch.object(r, "open_resource", side_effect=lambda *a, **k: dict(missing(*a, **k), outcome="drift")):
            self.assertFalse(self.quietly(lambda: r.run_step(self.STEP)))
        self.assertEqual(done, [("label", "Load balancers"), ("resource", self.LB, False)])   # the chain stops there
        screenshot = [x for x in r.records if x["kind"] == "screenshot"][-1]
        self.assertEqual((screenshot["outcome"], screenshot["category"]), ("match", None))   # the images are not stale

    def test_run_step_lets_only_the_first_label_of_an_item_from_anywhere_search(self) -> None:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        seen: list[tuple] = []

        def act(step, item, label, **where):
            seen.append((label, where.get("from_anywhere")))
            record = r.new_record(step, item["kind"], label)
            record.update(outcome="match")
            return record
        items = [{"kind": "action", "labels": ["Virtual networks"], "fromAnywhere": True, "line": 3},
                 {"kind": "navigation", "labels": ["Private DNS zones", "skycraft.internal"], "fromAnywhere": True,
                  "line": 4},
                 {"kind": "action", "labels": ["Overview"], "line": 5}]
        with mock.patch.object(r, "act_on_label", side_effect=act):
            self.assertTrue(self.quietly(lambda: r.run_step(dict(self.STEP, items=items))))
        self.assertEqual(seen, [("Virtual networks", True), ("Private DNS zones", True),
                                ("skycraft.internal", False), ("Overview", False)])

    def test_run_step_opens_the_picker_of_a_field_before_its_chain(self) -> None:
        # 'Destination: **Send to Log Analytics workspace** -> `law`' (#250): the field's
        # picker first, then the chain; a resource at the chain's start is inside the picker, so
        # it is looked for on screen only, never in the Portal's search.
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        done: list[tuple] = []

        def acting(how: str, outcome: str = "match"):
            def act(step, item, label, **where):
                done.append((how, label, *(v for k, v in where.items() if k not in ("state", "state_only", "from_anywhere"))))  # #296
                record = r.new_record(step, item["kind"], label)
                record.update(outcome=outcome)
                return record
            return act

        picker = {"kind": "navigation", "field": "Destination", "labels": ["Send to Log Analytics workspace", "law"],
                  "resources": [1], "line": 236}
        with mock.patch.object(r, "act_on_label", side_effect=acting("label")), \
                mock.patch.object(r, "open_resource", side_effect=acting("resource")):
            self.assertTrue(self.quietly(lambda: r.run_step(dict(self.STEP, items=[picker]))))
        self.assertEqual(done, [("label", "Destination", True), ("label", "Send to Log Analytics workspace"),
                                ("resource", "law", False)])
        done.clear()
        first = dict(picker, field="Backup policy", labels=["SkyCraft-Blob-Policy", "Select"], resources=[0])
        with mock.patch.object(r, "act_on_label", side_effect=acting("label")), \
                mock.patch.object(r, "open_resource", side_effect=acting("resource")):
            self.assertTrue(self.quietly(lambda: r.run_step(dict(self.STEP, items=[first]))))
        self.assertEqual(done, [("label", "Backup policy", True), ("resource", "SkyCraft-Blob-Policy", False),
                                ("label", "Select")])
        done.clear()
        with mock.patch.object(r, "act_on_label", side_effect=acting("label", outcome="unknown")), \
                mock.patch.object(r, "open_resource", side_effect=acting("resource")):
            self.assertFalse(self.quietly(lambda: r.run_step(dict(self.STEP, items=[picker]))))
        self.assertEqual(done, [("label", "Destination", True)])                   # no picker: the chain stops

    def test_a_fields_picker_is_found_as_a_field_and_clicked_not_filled(self) -> None:
        picker = {"kind": "navigation", "field": "Log Analytics workspace", "labels": ["law"], "resources": [0],
                  "line": 236}
        box = ScreenNode(attrs={"role": "combobox"})
        screen = Screen(("combobox", "Log Analytics workspace", box))
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]):
            record = self.quietly(lambda: r.act_on_label(self.STEP, picker, "Log Analytics workspace", open_field=True))
        self.assertEqual((record["kind"], record["label"], record["outcome"]),
                         ("navigation", "Log Analytics workspace", "match"))
        self.assertEqual((box.clicked, box.filled, r.ask.prompts), (1, [], []))

    def test_the_summary_counts_a_missing_resource_as_blocking_and_proposes_no_edit(self) -> None:
        r = self.runner()
        record = r.new_record(self.STEP, "navigation", self.LB)
        record.update(outcome="drift", severity="blocking", category=run.MISSING_RESOURCE,
                      observed=f"no link, cell or row named '{self.LB}' on screen")
        r.records.append(record)
        self.assertEqual(self.quietly(r.finish), 1)
        summary = (r.run_dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn(f"## blocking (1)\n- step 9.9.1 navigation `{self.LB}`: no link, cell or row named '{self.LB}' "
                      "on screen (an earlier step or lab, or the view, not the guide)\n", summary)
        self.assertIn("## proposed edits (0)\n- none", summary)


class FieldValueTests(RunnerTestCase):
    """A field value parse.py marked '"literal": false' is never typed unless the recording
    resolves it (#202); the step fails on it like on any unknown, so the person is asked."""

    SCOPE = {"kind": "field", "label": "Scope", "value": 'Click the "..." button', "line": 3, "literal": False}

    def run_field(self, item: dict) -> tuple[bool, run.Runner, mock.MagicMock]:
        step = {"id": "9.9.1", "title": "One", "expected": None, "images": [], "items": [item]}
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        match = r.new_record(step, "field", item["label"])
        match.update(outcome="match")
        with mock.patch.object(run.Runner, "act_on_label", return_value=match) as act, \
                mock.patch.object(run.Runner, "check_result"):
            done = self.quietly(lambda: r.run_step(step))
        return done, r, act

    def test_an_instruction_without_an_override_is_unknown_and_not_typed(self) -> None:
        done, r, act = self.run_field(self.SCOPE)
        self.assertFalse(done)
        act.assert_not_called()
        field = [record for record in r.records if record["kind"] == "field"]
        self.assertEqual([(record["label"], record["outcome"]) for record in field], [("Scope", "unknown")])
        self.assertEqual(field[0]["observed"], "value 'Click the \"...\" button' is an instruction, not text to "
                                               "type; add a valueOverride for this field to the recording")

    def test_with_an_override_the_override_is_typed(self) -> None:
        self.recording["steps"]["9.9.1"]["valueOverrides"]["Scope"] = "dev-skycraft-swc-rg"
        done, _, act = self.run_field(self.SCOPE)
        self.assertTrue(done)
        self.assertEqual(act.call_args.args[-1], "dev-skycraft-swc-rg")

    def test_a_bracket_token_a_placeholder_resolves_is_typed(self) -> None:
        self.recording["placeholders"]["[yourtenant]"] = "contoso"
        done, _, act = self.run_field({"kind": "field", "label": "User principal name", "line": 3, "literal": False,
                                       "value": "malfurion.stormrage@[yourtenant].onmicrosoft.com"})
        self.assertTrue(done)
        self.assertEqual(act.call_args.args[-1], "malfurion.stormrage@contoso.onmicrosoft.com")


class CheckItemRunTests(RunnerTestCase):
    """A check item is looked for on the blade reached at its place in the step (#292); the
    step's own Expected Result still comes last."""

    NAV = {"kind": "navigation", "labels": ["Subnets", "A"], "line": 3}
    STEP = {"id": "9.9.1", "title": "One", "expected": "Done", "images": [], "items": [
        NAV, {"kind": "check", "text": "first list", "line": 4},
        {"kind": "navigation", "labels": ["Subnets", "B"], "line": 5},
        {"kind": "check", "text": "second list", "line": 6}]}

    def run_it(self, step: dict) -> tuple[bool, list[tuple]]:
        events: list[tuple] = []
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())

        def act(_self, _step, item, label, *args, **kwargs):
            events.append(("act", label))
            record = r.new_record(step, "navigation", label)
            record.update(outcome="match")
            return record

        def check(_self, _step, _entry, text=None, slot=None):
            events.append(("check", slot, text))

        with mock.patch.object(run.Runner, "act_on_label", act), \
                mock.patch.object(run.Runner, "open_resource", act), \
                mock.patch.object(run.Runner, "check_result", check), \
                mock.patch.object(run.Runner, "check_start", return_value=None):
            done = self.quietly(lambda: r.run_step(step))
        return done, events

    def test_each_check_runs_after_the_navigation_before_it_and_the_result_last(self) -> None:
        done, events = self.run_it(self.STEP)
        self.assertTrue(done)
        self.assertEqual(events, [("act", "Subnets"), ("act", "A"), ("check", 0, "first list"),
                                  ("act", "Subnets"), ("act", "B"), ("check", 1, "second list"),
                                  ("check", None, None)])

    def test_a_failed_item_stops_the_step_before_the_checks_after_it(self) -> None:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        with mock.patch.object(run.Runner, "act_on_label") as act, \
                mock.patch.object(run.Runner, "check_result") as check, \
                mock.patch.object(run.Runner, "check_start", return_value=None):
            bad = r.new_record(self.STEP, "navigation", "Subnets")
            bad.update(outcome="unknown", observed="not found")
            act.return_value = bad
            done = self.quietly(lambda: r.run_step(self.STEP))
        self.assertFalse(done)
        check.assert_not_called()

    def test_a_check_slot_is_asked_once_and_kept_apart_from_the_result(self) -> None:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers("Subnets: A"))
        entry = r.step_entry({"id": "9.9.1"})
        looked_for: list[str] = []
        with mock.patch.object(run, "text_on_screen", lambda page, text: looked_for.append(text) or True):
            self.quietly(lambda: r.check_result({"id": "9.9.1", "expected": "Done"}, entry, "first list", slot=0))
            self.quietly(lambda: r.check_result({"id": "9.9.1", "expected": "Done"}, entry, "first list", slot=0))
        self.assertEqual(len(r.ask.prompts), 1)
        self.assertEqual(entry["checks"], {"check0": {"text": "Subnets: A"}})
        self.assertIsNone(entry["result"])
        self.assertEqual(looked_for, ["Subnets: A", "Subnets: A"])
        self.assertEqual([x["kind"] for x in r.records], ["check", "check"])


class UnreadTableRunTests(RunnerTestCase):
    """A table the parser cannot read is an unknown item, so its step does not pass (#680)."""

    STEP = {"id": "9.9.1", "title": "One", "expected": "Done", "images": [], "items": [
        {"kind": "unread", "header": "Type | % of budget", "line": 5},
        {"kind": "action", "labels": ["Create"], "line": 10}]}

    def test_the_step_fails_with_an_unknown_record_and_goes_no_further(self) -> None:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        with mock.patch.object(run.Runner, "act_on_label") as act, \
                mock.patch.object(run.Runner, "check_result") as check, \
                mock.patch.object(run.Runner, "check_start", return_value=None):
            done = self.quietly(lambda: r.run_step(self.STEP))
        self.assertFalse(done)
        act.assert_not_called()
        check.assert_not_called()
        record = r.records[0]
        self.assertEqual((record["kind"], record["label"], record["outcome"], record["severity"], record["observed"]),
                         ("unread", "Type | % of budget", "unknown", None,
                          "the guide's table Type | % of budget is not read"))

    def test_an_instruction_to_carry_out_by_hand_stops_the_step_as_well(self) -> None:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        step = {**self.STEP, "items": [{"kind": "unread", "header": "Copy the URL", "byHand": True, "line": 5}]}
        with mock.patch.object(run.Runner, "check_start", return_value=None):
            self.assertFalse(self.quietly(lambda: r.run_step(step)))
        self.assertEqual((r.records[0]["label"], r.records[0]["observed"]),
                         ("Copy the URL", "an instruction to carry out by hand"))


class AlertRowRunTests(RunnerTestCase):
    """An 'alert' item enters one alert condition (#680): a match with what was entered, or unknown
    with the reason when the grid or an empty row is not found."""

    STEP = {"id": "9.9.1", "title": "One", "expected": None, "images": [], "items": [
        {"kind": "alert", "type": "Actual cost", "percent": "50", "line": 5}]}

    def run_it(self, **fill) -> dict:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        with mock.patch.object(run, "fill_alert_row", **fill) as fill_row, \
                mock.patch.object(run.Runner, "check_start", return_value=None):
            self.quietly(lambda: r.run_step(self.STEP))
        fill_row.assert_called_once_with(r.page, "Actual cost", "50")
        return r.records[0]

    def test_a_filled_row_is_a_match_that_says_what_was_entered(self) -> None:
        record = self.run_it(return_value="Actual cost 50")
        self.assertEqual((record["kind"], record["label"], record["outcome"], record["observed"]),
                         ("field", "Actual cost alert", "match", "Actual cost 50"))

    def test_a_grid_or_row_that_is_not_found_is_unknown(self) -> None:
        record = self.run_it(side_effect=LookupError("no empty row in the alert conditions"))
        self.assertEqual((record["outcome"], record["observed"]), ("unknown", "LookupError: no empty row in the alert conditions"))


class SubmitErrorElement(FakeElement):
    """A submit button whose blade (BLADE_ERRORS_JS) shows `after` once it was clicked: a list of
    error texts, or None for a blade that closed."""

    def __init__(self, after, before=()) -> None:
        super().__init__()
        self.before, self.after = list(before), after

    def evaluate(self, script, arg=None, timeout=None):
        if script == run.BLADE_ERRORS_JS:
            return self.after if self.clicked else self.before
        return super().evaluate(script, arg, timeout)

    def evaluate_handle(self, script, arg=None, timeout=None):
        return self

    def dispose(self) -> None:
        pass


class SubmitErrorTests(RunnerTestCase):
    """A submit after which the same blade shows a validation error is not gone through (#680)."""

    STEP = NothingToSaveTests.STEP
    act = NothingToSaveTests.act

    def test_a_new_error_on_the_blade_after_save_is_unknown(self) -> None:
        element = SubmitErrorElement(["Name is required."])
        record = self.act("Save", element, index=1)
        self.assertEqual((record["outcome"], record["observed"], element.clicked),
                         ("unknown", "after 'Save' the blade shows: Name is required.", 1))

    def test_an_error_that_was_there_before_the_click_and_stays_is_unknown_too(self) -> None:
        element = SubmitErrorElement(["Name is required."], before=["Name is required."])
        self.assertEqual(self.act("Save", element, index=1)["outcome"], "unknown")

    def test_a_blade_that_shows_no_error_after_the_click_is_a_match(self) -> None:
        element = SubmitErrorElement([], before=["Name is required."])
        self.assertEqual(self.act("Save", element, index=1)["outcome"], "match")

    def test_a_blade_that_closed_is_no_error(self) -> None:
        self.assertEqual(self.act("Save", SubmitErrorElement(None), index=1)["outcome"], "match")

    def test_a_label_that_submits_nothing_is_not_looked_at(self) -> None:
        self.assertEqual(self.act("Next", SubmitErrorElement(["Name is required."]), index=1)["outcome"], "match")

    def test_an_error_the_expected_result_calls_a_refusal_is_a_match(self) -> None:
        # 1.3.6 (#698): the policy test expects Create to be denied.
        for expected in ("Creation is **denied** by `Require-Environment-Tag-RG`", "The delete fails."):
            with self.subTest(expected=expected):
                self.STEP = {**NothingToSaveTests.STEP, "expected": expected}
                record = self.act("Save", SubmitErrorElement(["Failed to create the resource group."]), index=1)
                self.assertEqual((record["outcome"], record["observed"]),
                                 ("match", "refused as expected: Failed to create the resource group."))

    def test_an_error_when_the_expected_result_names_no_refusal_stays_unknown(self) -> None:
        self.STEP = {**NothingToSaveTests.STEP, "expected": "The group is created."}
        self.assertEqual(self.act("Save", SubmitErrorElement(["Name is required."]), index=1)["outcome"], "unknown")


class ScreenshotReviewTests(RunnerTestCase):
    """The summary lists every screenshot the guide references, with its age and the run's own
    screenshot of the step, and keeps the drift flag as a hint (#214)."""

    def setUp(self) -> None:
        super().setUp()
        self.steps = {"lab": LAB, "guide": "mod/lab/guide.md", "steps": [
            {"id": "9.9.1", "title": "One", "portal": True, "items": [], "expected": None,
             "images": ["images/Step-9.9.1.png"], "sectionImages": ["images/Banner.png"]},
            {"id": "9.9.2", "title": "Two", "portal": True, "items": [], "expected": None,
             "images": ["images/Step-9.9.2.png"]}], "trailingImages": ["images/end.png"]}

    def runner_for_steps(self) -> run.Runner:
        r = run.Runner(FakePage(), self.steps, self.recording, self.args(), ask=Answers())
        (r.run_dir / "Step-9.9.1.png").write_bytes(b"png")
        stale = r.new_record(self.steps["steps"][0], "screenshot", None)
        stale.update(outcome="drift", category="stale", observed="images/Step-9.9.1.png")
        r.records.append(stale)
        return r

    def test_every_image_is_listed_with_its_age_the_run_screenshot_and_the_hint(self) -> None:
        r = self.runner_for_steps()
        with mock.patch.object(run, "image_age", lambda root, path: "2026-01-02" if "9.9.1" in path else "unknown"):
            lines = r.screenshot_review()
        self.assertEqual(lines, [
            "- step 9.9.1 `images/Step-9.9.1.png`: last changed 2026-01-02; run screenshot `Step-9.9.1.png`; "
            "drift hint: yes",
            "- step 9.9.1 (section image above the step) `images/Banner.png`: last changed unknown; "
            "run screenshot `Step-9.9.1.png`; drift hint: yes",
            "- step 9.9.2 `images/Step-9.9.2.png`: last changed unknown; "
            "no run screenshot (step not run); drift hint: no",
            "- after the last step `images/end.png`: last changed unknown; no step, no run screenshot"])

    def test_the_age_is_asked_of_git_for_the_path_next_to_the_guide(self) -> None:
        r = self.runner_for_steps()
        asked: list[str] = []
        with mock.patch.object(run, "image_age", lambda root, path: asked.append(path) or "x"):
            r.screenshot_review()
        self.assertEqual(asked[0], "mod/lab/images/Step-9.9.1.png")

    def test_finish_writes_the_section_and_keeps_the_stale_hint_section(self) -> None:
        r = self.runner_for_steps()
        self.quietly(r.finish)
        summary = (r.run_dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn("## guide screenshots for review (4)\n- step 9.9.1 `images/Step-9.9.1.png`: last changed ",
                      summary)
        self.assertIn("## stale screenshots (1)", summary)

    def test_image_age_is_the_date_of_the_last_commit_or_says_it_cannot_tell(self) -> None:
        done = mock.Mock(returncode=0, stdout="2026-03-04\n")
        with mock.patch.object(run.subprocess, "run", return_value=done) as call:
            self.assertEqual(run.image_age(self.tmp, "a/b.png"), "2026-03-04")
        self.assertEqual(call.call_args.args[0], ["git", "log", "-1", "--format=%cs", "--", "a/b.png"])
        with mock.patch.object(run.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="")):
            self.assertEqual(run.image_age(self.tmp, "a/b.png"), "not committed")
        with mock.patch.object(run.subprocess, "run", return_value=mock.Mock(returncode=128, stdout="")):
            self.assertEqual(run.image_age(self.tmp, "a/b.png"), "unknown")
        with mock.patch.object(run.subprocess, "run", side_effect=OSError):
            self.assertEqual(run.image_age(self.tmp, "a/b.png"), "unknown")


class PromptValueTests(RunnerTestCase):
    """The prompt about a field that is not found shows the value the runner types, after the
    recording's placeholders and overrides, scrubbed as the rest of the prompt (#210)."""

    GUEST = "me@example.com"
    PASSWORD = "Fake!Pass9"
    ENV = {"SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL": GUEST, "SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX": "contoso",
           "SKYCRAFT_GUIDE_DRIFT_PASSWORD": PASSWORD}

    def prompt_for(self, label: str, value: str, override: str | None = None, literal: bool = True) -> str:
        """What the console shows when the field `label` with the guide's `value` is not found and
        input is closed at the prompt."""
        item = {"kind": "field", "label": label, "value": value, "line": 3}
        if not literal:
            item["literal"] = False
        step = {"id": "9.9.1", "title": "One", "items": [item], "images": []}
        if override is not None:
            self.recording["steps"]["9.9.1"]["valueOverrides"][label] = override
        self.recording["placeholders"]["[yourtenant]"] = "${SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX}"
        out = io.StringIO()
        with mock.patch.dict("os.environ", self.ENV):
            r = run.Runner(FakePage(), {**STEPS, "steps": [step]}, self.recording, self.args(), ask=Answers())
            action, typed = run.field_action(self.recording, step, item)
            self.assertEqual(action, "type")
            with mock.patch.object(run, "find_exact", return_value=None), \
                    mock.patch.object(run, "candidates_on_screen", return_value=[run.Candidate("button", "Next")]), \
                    mock.patch.object(run.time, "monotonic", lambda: r.page.now), redirect_stdout(out):
                record = r.act_on_label(step, item, label, typed)
        self.assertEqual((record["outcome"], record["observed"]), ("unknown", "no answer (input closed)"))
        return out.getvalue()

    def test_the_guide_value_when_nothing_changes_it(self) -> None:
        self.assertIn("\n  value to type: Malfurion Stormrage\n", self.prompt_for("Display name", "Malfurion Stormrage"))

    def test_an_override_is_shown_instead_of_the_guide_value(self) -> None:
        shown = self.prompt_for("Group name", "SkyCraft-Admins", override="Contoso-Admins")
        self.assertIn("\n  value to type: Contoso-Admins (from the recording's valueOverrides)\n", shown)
        self.assertNotIn("SkyCraft-Admins", shown)

    def test_a_placeholder_is_filled_and_the_value_scrubbed(self) -> None:
        shown = self.prompt_for("User principal name", "malfurion.stormrage@[yourtenant].onmicrosoft.com", literal=False)
        self.assertIn("\n  value to type: malfurion.stormrage@[tenantdomain] (the guide's, with the recording's "
                      "placeholders; environment variable SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX)\n", shown)
        self.assertNotIn("contoso.onmicrosoft.com", shown)

    def test_an_environment_variable_is_named_and_its_address_redacted(self) -> None:
        shown = self.prompt_for("Email", "guest@example.org", override="${SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL}")
        self.assertIn("\n  value to type: ${SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL} (from the recording's valueOverrides; "
                      "environment variable SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL)\n", shown)
        self.assertNotIn(self.GUEST, shown)
        self.assertNotIn("guest@example.org", shown)

    def test_a_secret_field_shows_its_value_masked(self) -> None:
        shown = self.prompt_for("Password", "LoveAzeroth!2004")
        self.assertIn("\n  value to type: [secret]\n", shown)
        self.assertNotIn("LoveAzeroth!2004", shown)
        shown = self.prompt_for("Password", "LoveAzeroth!2004", override="${SKYCRAFT_GUIDE_DRIFT_PASSWORD}")
        self.assertIn("\n  value to type: [secret] (from the recording's valueOverrides; "
                      "environment variable SKYCRAFT_GUIDE_DRIFT_PASSWORD)\n", shown)
        self.assertNotIn(self.PASSWORD, shown)

    def test_a_plain_field_read_from_the_environment_shows_its_value_masked(self) -> None:
        # Any value read from the environment is a secret, but an address and the tenant prefix.
        self.ENV = {**self.ENV, "SKYCRAFT_TEST_DISPLAY": "Contoso Display"}
        shown = self.prompt_for("Display name", "Malfurion Stormrage", override="${SKYCRAFT_TEST_DISPLAY}")
        self.assertIn("\n  value to type: [secret] (from the recording's valueOverrides; "
                      "environment variable SKYCRAFT_TEST_DISPLAY)\n", shown)
        self.assertNotIn("Contoso Display", shown)

    def run_tag(self, value: str, override: str | None = None, env: dict | None = None):
        """run_step on a step with one tag 'Owner' whose guide value is `value`: whether it went
        through, the tag's record, the fill_tag mock and results.jsonl."""
        item = {"kind": "tag", "name": "Owner", "value": value, "line": 3}
        step = {"id": "9.9.1", "title": "One", "expected": None, "images": [], "items": [item]}
        if override is not None:
            self.recording["steps"]["9.9.1"]["valueOverrides"]["Owner"] = override
        with mock.patch.dict("os.environ", env or {}):
            r = run.Runner(FakePage(), {**STEPS, "steps": [step]}, self.recording, self.args(), ask=Answers())
            with mock.patch.object(run, "fill_tag") as fill, mock.patch.object(run.Runner, "check_result"):
                done = self.quietly(lambda: r.run_step(step))
        [tag] = [record for record in r.records if record["kind"] == "tag"]
        results = (self.tmp / "logs" / "test" / "results.jsonl").read_text(encoding="utf-8")
        return done, tag, fill, results

    def test_a_tag_the_grid_has_already_is_recorded_as_already_set(self) -> None:
        item = {"kind": "tag", "name": "Owner", "value": "SkyCraft-Admins", "line": 3}
        step = {"id": "9.9.1", "title": "One", "expected": None, "images": [], "items": [item]}
        r = run.Runner(FakePage(), {**STEPS, "steps": [step]}, self.recording, self.args(), ask=Answers())
        with mock.patch.object(run, "fill_tag", return_value=run.ALREADY_SET),                 mock.patch.object(run.Runner, "check_result"):
            self.assertTrue(self.quietly(lambda: r.run_step(step)))
        [tag] = [record for record in r.records if record["kind"] == "tag"]
        self.assertEqual((tag["outcome"], tag["observed"]), ("match", run.ALREADY_SET))

    def test_a_tag_record_observes_the_value_typed_not_the_guides(self) -> None:
        done, tag, fill, _ = self.run_tag("SkyCraft-Admins", override="Contoso-Admins")
        self.assertTrue(done)
        self.assertEqual(fill.call_args.args[1:], ("Owner", "Contoso-Admins"))
        self.assertEqual((tag["outcome"], tag["observed"]), ("match", "Contoso-Admins"))

    def test_a_tag_value_read_from_the_environment_is_kept_masked(self) -> None:
        done, tag, fill, results = self.run_tag("SkyCraft-Admins", override="${SKYCRAFT_TEST_OWNER}",
                                                env={"SKYCRAFT_TEST_OWNER": "Contoso Owner"})
        self.assertTrue(done)
        self.assertEqual(fill.call_args.args[1:], ("Owner", "Contoso Owner"))
        self.assertEqual((tag["outcome"], tag["observed"]), ("match", "[secret]"))
        self.assertNotIn("Contoso Owner", results)

    def test_a_tag_value_that_is_no_text_to_type_is_never_typed(self) -> None:
        for value, override, outcome, observed in (
                ("IT-001", "[Leave blank]", "match", "left out: [Leave blank]"),
                ("skycraft-[uniqueID]", None, "unknown",
                 "value 'skycraft-[uniqueID]' has an unresolved [token]; add a placeholder or a valueOverride "
                 "to the recording"),
                ('Click the "..." button', None, "unknown",
                 "value 'Click the \"...\" button' is an instruction, not text to type; add a valueOverride for "
                 "this tag to the recording")):
            with self.subTest(value=value):
                self.recording["steps"]["9.9.1"]["valueOverrides"].pop("Owner", None)
                done, tag, fill, _ = self.run_tag(value, override=override)
                fill.assert_not_called()
                self.assertEqual((done, tag["outcome"], tag["observed"]), (outcome == "match", outcome, observed))
                (self.tmp / "logs" / "test" / "results.jsonl").unlink()


GROUPS = "Microsoft_AAD_IAM/GroupsManagementMenuBlade/~/AllGroups"
USERS = "Microsoft_AAD_UsersAndTenants/UserManagementMenuBlade/~/AllUsers"
CREATE_USER = "Microsoft_AAD_UsersAndTenants/CreateUser.ReactView"


def address(view: str) -> str:
    """A Portal view pinned to the tenant, with a query, as the Portal shows it."""
    return f"https://portal.azure.com/#@{TENANT_ID}/{view}?feature.x=1"


def page_on(view: str) -> "FakePage":
    """A FakePage on `view` (address)."""
    page = FakePage()
    page.url = address(view)
    return page


class MovingPage(FakePage):
    """A FakePage whose address changes as time passes, as the Portal's does a moment after a
    Create or Save: after each wait it shows the next of `views`, staying on the last; with
    `cycle`, it starts over instead and never settles."""

    def __init__(self, *views: str, cycle: bool = False) -> None:
        super().__init__()
        self.views = [address(view) for view in views]
        self.cycle = cycle
        self.url = self.views[0]
        self.waits = 0

    def wait_for_timeout(self, ms) -> None:
        super().wait_for_timeout(ms)
        self.waits += 1
        at = self.waits % len(self.views) if self.cycle else min(self.waits, len(self.views) - 1)
        self.url = self.views[at]


class StartBladeTests(RunnerTestCase):
    """The blade a step starts on (#207): recorded once the step's first item went through on it,
    and compared with the open blade before the first item of every later run."""

    STEP = {"id": "9.9.2", "title": "Two", "portal": True, "expected": None, "images": ["images/two.png"],
            "items": [{"kind": "action", "labels": ["+ New group"], "line": 3},
                      {"kind": "action", "labels": ["Create"], "line": 4}]}
    MESSAGE = (f"the step starts on {GROUPS}, the Portal is on {USERS}; "
               "the guide does not say how to get there")

    def run_step(self, page, outcomes=("match", "match"), answers=(), step=None, moves_to=None):
        """run_step with every label and resource 'performed' as `outcomes` says, in turn; the
        first one moves the Portal to `moves_to` when it is given, as a click does. The clock is
        the page's, so waiting costs no time."""
        r = run.Runner(page, STEPS, self.recording, self.args(), ask=Answers(*answers))
        acted: list[str] = []
        left = list(outcomes)

        def act(step, item, label, *rest, **kwargs):
            acted.append(label)
            if moves_to is not None and len(acted) == 1:
                page.url = address(moves_to)
            record = r.new_record(step, item["kind"], label)
            record.update(outcome=left.pop(0) if left else "match")
            return record

        out = io.StringIO()
        with mock.patch.object(r, "act_on_label", side_effect=act), \
                mock.patch.object(r, "open_resource", side_effect=act), \
                mock.patch.object(run.time, "monotonic", lambda: page.now), redirect_stdout(out):
            done = r.run_step(step or self.STEP)
        return r, done, acted, out.getvalue()

    def entry(self) -> dict:
        return self.recording["steps"].get("9.9.2", {})

    @staticmethod
    def wrong_blade(r) -> list[dict]:
        return [x for x in r.records if x.get("category") == run.WRONG_BLADE]

    def test_a_step_without_a_recorded_blade_records_the_redacted_blade_it_started_on(self) -> None:
        page = page_on("view/Microsoft_AAD_IAM/GroupDetailsMenuBlade/~/Members/groupId/"
                       "11111111-2222-3333-4444-555555555555")
        r, done, _, _ = self.run_step(page)
        self.assertTrue(done)
        self.assertEqual(self.entry()["startBlade"], "Microsoft_AAD_IAM/GroupDetailsMenuBlade/~/Members")
        saved = json.loads((self.tmp / "rec.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["steps"]["9.9.2"]["startBlade"], "Microsoft_AAD_IAM/GroupDetailsMenuBlade/~/Members")
        self.assertEqual((r.ask.prompts, self.wrong_blade(r)), ([], []))

    def test_the_blade_is_recorded_when_a_later_item_fails_too(self) -> None:
        _, done, _, _ = self.run_step(page_on(f"view/{GROUPS}"), outcomes=("match", "unknown"))
        self.assertFalse(done)
        self.assertEqual(self.entry()["startBlade"], GROUPS)

    def test_a_step_whose_first_item_failed_records_no_blade(self) -> None:
        # It may have started on the wrong blade: that is not the one to compare later runs with.
        for outcome, severity in (("unknown", None), ("drift", "blocking")):
            with self.subTest(outcome=outcome):
                self.recording["steps"].pop("9.9.2", None)
                r = run.Runner(page_on(f"view/{USERS}"), STEPS, self.recording, self.args(), ask=Answers())
                failed = r.new_record(self.STEP, "action", "+ New group")
                failed.update(outcome=outcome, severity=severity)
                with mock.patch.object(r, "act_on_label", return_value=failed):
                    self.assertFalse(self.quietly(lambda: r.run_step(self.STEP)))
                self.assertNotIn("startBlade", self.entry())

    def test_the_recorded_blade_the_portal_is_on_is_not_reported(self) -> None:
        for recorded in (GROUPS, GROUPS.lower()):        # compared regardless of case
            with self.subTest(recorded=recorded):
                self.recording["steps"]["9.9.2"] = {"startBlade": recorded}
                r, done, acted, _ = self.run_step(page_on(f"view/{GROUPS}/x/1"))
                self.assertTrue(done)
                self.assertEqual((acted, r.ask.prompts, self.wrong_blade(r)), (["+ New group", "Create"], [], []))
                self.assertEqual(self.entry()["startBlade"], recorded)

    def test_another_blade_is_misleading_drift_and_the_person_brings_the_portal_there(self) -> None:
        self.recording["steps"]["9.9.2"] = {"startBlade": GROUPS}
        r, done, acted, out = self.run_step(page_on(f"view/{USERS}"), answers=[""])
        self.assertTrue(done)                            # misleading: the step goes on
        [drift] = self.wrong_blade(r)
        self.assertEqual((drift["kind"], drift["label"], drift["outcome"], drift["severity"], drift["observed"],
                          drift["proposedEdit"]), ("blade", GROUPS, "drift", "misleading", self.MESSAGE, None))
        self.assertIs(r.records[0], drift)               # before the step's first item
        self.assertIn(f"Step 9.9.2: {self.MESSAGE}.\nBring the Portal to {GROUPS}, then press Enter.", out)
        self.assertEqual((r.ask.prompts, acted), (["> "], ["+ New group", "Create"]))
        self.assertEqual(self.entry()["startBlade"], GROUPS)     # the recording keeps its blade
        screenshot = [x for x in r.records if x["kind"] == "screenshot"][-1]
        self.assertEqual((screenshot["outcome"], screenshot["category"]), ("match", None))   # images not stale

    def test_closed_input_at_the_prompt_goes_on_with_the_step(self) -> None:
        self.recording["steps"]["9.9.2"] = {"startBlade": GROUPS}
        r, done, acted, _ = self.run_step(page_on(f"view/{USERS}"))
        self.assertTrue(done)
        self.assertEqual((len(self.wrong_blade(r)), acted), (1, ["+ New group", "Create"]))

    def test_a_view_the_run_cannot_name_is_neither_compared_nor_recorded(self) -> None:
        for url in ("https://portal.azure.com/#view/UserBlade/upn/someone%40example.com",
                    "https://login.microsoftonline.com/common/oauth2/authorize#x"):
            for recorded in (None, GROUPS):
                with self.subTest(url=url, recorded=recorded):
                    self.recording["steps"]["9.9.2"] = {} if recorded is None else {"startBlade": recorded}
                    page = FakePage()
                    page.url = url
                    r, done, _, _ = self.run_step(page)
                    self.assertTrue(done)
                    self.assertEqual((r.ask.prompts, self.wrong_blade(r)), ([], []))
                    self.assertEqual(self.entry().get("startBlade"), recorded)
                    self.assertNotIn("example.com", (self.tmp / "rec.json").read_text(encoding="utf-8"))

    def test_a_step_that_starts_with_the_global_search_or_a_resource_starts_anywhere(self) -> None:
        for first in ({"kind": "search", "labels": ["Microsoft Entra ID"], "line": 2, "scope": "global"},
                      {"kind": "search", "labels": ["Microsoft Entra ID"], "line": 2},
                      {"kind": "navigation", "labels": ["dev-skycraft-swc-lb", "Backend pools"], "line": 2,
                       "resources": [0]},
                      {"kind": "navigation", "labels": ["Private DNS zones", "skycraft.internal"], "line": 2,
                       "fromAnywhere": True}):      # #689
            for recorded in (None, GROUPS):
                with self.subTest(first=first, recorded=recorded):
                    self.recording["steps"]["9.9.2"] = {} if recorded is None else {"startBlade": recorded}
                    r, done, _, _ = self.run_step(page_on(f"view/{USERS}"), step=dict(self.STEP, items=[first]))
                    self.assertTrue(done)
                    self.assertEqual((r.ask.prompts, self.wrong_blade(r)), ([], []))
                    self.assertEqual(self.entry().get("startBlade"), recorded)

    def test_a_picker_chain_that_opens_with_a_resource_does_not_start_anywhere(self) -> None:
        # The resource is looked for in the picker the field opens (#250), never in the global search.
        item = {"kind": "navigation", "labels": ["prod-skycraft-swc-vnet", "Confirm selection"], "line": 2,
                "resources": [0], "field": "Flow log type"}
        self.assertFalse(run.starts_anywhere(item))
        self.assertTrue(run.starts_anywhere({key: value for key, value in item.items() if key != "field"}))

    def test_a_blade_search_does_not_start_anywhere(self) -> None:
        self.recording["steps"]["9.9.2"] = {"startBlade": GROUPS}
        step = dict(self.STEP, items=[{"kind": "search", "labels": ["Owner"], "line": 2, "scope": "blade"}])
        r, _, _, _ = self.run_step(page_on(f"view/{USERS}"), answers=[""], step=step)
        self.assertEqual(len(self.wrong_blade(r)), 1)

    def test_the_summary_lists_a_wrong_blade_under_misleading_and_counts_nothing(self) -> None:
        self.recording["steps"]["9.9.2"] = {"startBlade": GROUPS}
        r, _, _, _ = self.run_step(page_on(f"view/{USERS}"), answers=[""])
        self.assertEqual(self.quietly(r.finish), 0)
        summary = (r.run_dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn(f"## misleading (1)\n- step 9.9.2: {self.MESSAGE}\n", summary)
        self.assertIn("## stale screenshots (0)\n- none", summary)
        self.assertIn("## proposed edits (0)\n- none", summary)

    def test_main_refuses_a_malformed_start_blade_before_the_browser_opens(self) -> None:
        (self.tmp / "steps.json").write_text(json.dumps(STEPS), encoding="utf-8")
        argv = ["--steps", str(self.tmp / "steps.json"), "--recording", str(self.tmp / "rec.json"),
                "--log-dir", str(self.tmp / "logs"), "--run-id", "x", "--tenant-id", "t", "--tenant-domain", "d",
                "--state", str(self.tmp / "state.json"), "--auth-state", str(self.tmp / "auth.json")]

        class Console(io.StringIO):
            def reconfigure(self, **kwargs) -> None:
                pass

        for value in ("", "   ", True, 1):
            with self.subTest(value=value):
                self.recording["steps"]["9.9.2"] = {"startBlade": value}
                (self.tmp / "rec.json").write_text(json.dumps(self.recording), encoding="utf-8")
                out = Console()
                with mock.patch.object(run, "sync_playwright") as playwright, redirect_stdout(out), \
                        mock.patch.object(run, "open_portal", side_effect=OSError("the browser opened")):
                    self.assertEqual(run.main(argv), run.NOT_STARTED)
                playwright.assert_not_called()
                self.assertIn("The recording cannot be used: step 9.9.2: 'startBlade' must be", out.getvalue())

    def test_the_blade_recorded_is_the_one_before_the_first_item(self) -> None:
        r, _, _, out = self.run_step(page_on(f"view/{GROUPS}"), moves_to=f"view/{CREATE_USER}")
        self.assertEqual(self.entry()["startBlade"], GROUPS)        # not where the first item led
        self.assertIn(f"Recorded: step 9.9.2 starts on {GROUPS}\n", out)
        self.assertIsNone(r.start_seen)

    def test_the_address_is_read_once_two_readings_agree(self) -> None:
        # Step 1.1.8 ends on AddGroup.ReactView; the Portal shows All groups a moment later.
        page = MovingPage("view/Microsoft_AAD_IAM/AddGroup.ReactView", f"view/{GROUPS}")
        self.run_step(page)
        self.assertEqual(self.entry()["startBlade"], GROUPS)
        self.assertGreaterEqual(page.waits, 2)

    def test_an_address_that_never_settles_records_no_blade(self) -> None:
        page = MovingPage(f"view/{USERS}", f"view/{GROUPS}", cycle=True)
        r, done, _, out = self.run_step(page)
        self.assertTrue(done)
        self.assertNotIn("startBlade", self.entry())
        self.assertNotIn("Recorded:", out)

    def test_another_blade_that_turns_into_the_recorded_one_is_not_reported(self) -> None:
        self.recording["steps"]["9.9.2"] = {"startBlade": GROUPS}
        page = MovingPage("view/Microsoft_AAD_IAM/AddGroup.ReactView", "view/Microsoft_AAD_IAM/AddGroup.ReactView",
                          "view/Microsoft_AAD_IAM/AddGroup.ReactView", f"view/{GROUPS}")
        r, done, _, _ = self.run_step(page)
        self.assertTrue(done)
        self.assertEqual((r.ask.prompts, self.wrong_blade(r)), ([], []))

    def test_a_blade_and_its_overview_are_the_same_blade(self) -> None:
        lb = "resource/subscriptions/<id>/resourceGroups/dev-rg/providers/Microsoft.Network/loadBalancers/dev-lb"
        for recorded, view in ((f"{lb}/overview", lb), (lb, f"{lb}/overview"),
                               ("Microsoft_AAD_IAM/ActiveDirectoryMenuBlade/~/Overview",
                                "view/Microsoft_AAD_IAM/ActiveDirectoryMenuBlade")):
            with self.subTest(recorded=recorded, view=view):
                self.recording["steps"]["9.9.2"] = {"startBlade": recorded}
                r, _, _, _ = self.run_step(page_on(view))
                self.assertEqual((r.ask.prompts, self.wrong_blade(r)), ([], []))

    def test_resource_lists_of_two_types_are_two_blades(self) -> None:
        browse = "HubsExtension/BrowseResource.ReactView/resourceType/"
        self.recording["steps"]["9.9.2"] = {"startBlade": browse + "Microsoft.Network%2FloadBalancers"}
        r, _, _, _ = self.run_step(page_on(f"view/{browse}Microsoft.Network%2FvirtualNetworks"), answers=[""])
        self.assertEqual(len(self.wrong_blade(r)), 1)


class StartBladeExcuseTests(RunnerTestCase):
    """A step whose start is not the guide's doing (#207): the first one after a resume or
    --from-step, whose browser is new, and the first after a step the recording skips."""

    STEPS = {"lab": LAB, "guide": "guide.md", "steps": [
        {"id": f"9.9.{n}", "title": f"Step {n}", "portal": True, "expected": None, "images": [],
         "items": [{"kind": "action", "labels": ["Go"], "line": n}]} for n in (1, 2, 3)]}

    def run_lab(self, page, answers=(), state=None, failing=(), **overrides):
        """r.run() with every step's item performed, except in the steps of `failing` (unknown)."""
        r = run.Runner(page, self.STEPS, self.recording, self.args(**overrides), ask=Answers(*answers), state=state)

        def act(step, item, label, *rest, **kwargs):
            record = r.new_record(step, item["kind"], label)
            record.update(outcome="unknown" if step["id"] in failing else "match")
            return record

        out = io.StringIO()
        with mock.patch.object(r, "act_on_label", side_effect=act), \
                mock.patch.object(run.time, "monotonic", lambda: page.now), redirect_stdout(out):
            code = r.run(state)
        return r, code, out.getvalue()

    @staticmethod
    def wrong_blade(r) -> list[dict]:
        return [x for x in r.records if x.get("category") == run.WRONG_BLADE]

    def test_a_resumed_run_names_the_blade_and_does_not_blame_the_guide(self) -> None:
        self.recording["steps"]["9.9.2"] = {"startBlade": GROUPS}      # 9.9.1 ended on view/One
        state = {"lab": LAB, "completed": ["9.9.1"], "inFlight": None, "finished": False}
        r, code, out = self.run_lab(FakePage(), answers=["", ""], state=state, resume=True, run_id="resume")
        self.assertEqual(code, 0)
        self.assertIn(f"Starting at step 9.9.2 (Step 2). It starts on {GROUPS}. Opened the view step 9.9.1 ended on", out)
        self.assertIn(f"Step 9.9.2 starts on {GROUPS}, the Portal is on One (the browser of this run is new: "
                      f"the blades the guide opened before the step are not open).\nBring the Portal to {GROUPS}", out)
        self.assertEqual((self.wrong_blade(r), r.ask.prompts), ([], ["> ", "> "]))
        self.assertEqual(self.recording["steps"]["9.9.3"]["startBlade"], "One")    # later steps as usual

    def test_the_step_after_a_recorded_skip_is_neither_blamed_nor_recorded(self) -> None:
        self.recording["steps"]["9.9.1"] = {"skip": "Optional"}
        self.recording["steps"]["9.9.2"] = {"startBlade": GROUPS}
        r, code, out = self.run_lab(page_on(f"view/{USERS}"), answers=[""])
        self.assertEqual(code, 0)
        self.assertIn(f"Step 9.9.2 starts on {GROUPS}, the Portal is on {USERS} (the recording skips step 9.9.1, "
                      "the step before it).", out)
        self.assertEqual(self.wrong_blade(r), [])
        del self.recording["steps"]["9.9.2"]["startBlade"]
        self.recording["steps"].pop("9.9.3", None)
        r, _, _ = self.run_lab(page_on(f"view/{USERS}"))
        self.assertNotIn("startBlade", self.recording["steps"]["9.9.2"])     # depends on the skip
        self.assertEqual(self.recording["steps"]["9.9.3"]["startBlade"], USERS)

    def test_the_step_after_one_skipped_with_s_is_neither_blamed_nor_recorded(self) -> None:
        self.recording["steps"]["9.9.2"] = {"startBlade": GROUPS}
        r, code, out = self.run_lab(page_on(f"view/{USERS}"), answers=["s", "no licence", ""], failing={"9.9.1"})
        self.assertEqual(code, 1)                        # 9.9.1's unknown still counts
        self.assertIn(f"Step 9.9.2 starts on {GROUPS}, the Portal is on {USERS} (step 9.9.1 was skipped after "
                      "it failed).", out)
        self.assertEqual(self.wrong_blade(r), [])
        del self.recording["steps"]["9.9.2"]["startBlade"]
        self.recording["steps"].pop("9.9.3", None)
        self.run_lab(page_on(f"view/{USERS}"), answers=["s", "no licence"], failing={"9.9.1"})
        self.assertNotIn("startBlade", self.recording["steps"]["9.9.2"])     # wherever 9.9.1 left the Portal
        self.assertEqual(self.recording["steps"]["9.9.3"]["startBlade"], USERS)

    def test_the_step_after_one_done_by_hand_is_checked_as_usual(self) -> None:
        self.recording["steps"]["9.9.2"] = {"startBlade": GROUPS}
        r, _, _ = self.run_lab(page_on(f"view/{USERS}"), answers=["c", ""], failing={"9.9.1"})
        self.assertEqual([x["step"] for x in self.wrong_blade(r)], ["9.9.2"])


class NoProposedEditTests(RunnerTestCase):
    """A drift proposes a guide edit only when its new text belongs in the guide (#211): never a
    Portal name that holds tenant or personal data. The drift is written to results.jsonl all
    the same, with the reason in 'notProposed', and the summary lists it under 'not proposed'."""

    STEP = {"id": "9.9.2", "title": "Two", "portal": True, "expected": None, "images": [],
            "items": [{"kind": "action", "labels": ["Microsoft Entra ID"], "line": 3}]}
    LINE = "1. Go back to **Microsoft Entra ID** home page"
    # As the lab 1.1 run saw them: the tenant's overview carries its name, and the Users entry
    # the resumed browser offered was the overview's 'View all N users' link.
    CANDIDATES = [run.Candidate("link", "Contoso Ltd | Overview"), run.Candidate("link", "Entra ID"),
                  run.Candidate("link", "View all 5 users"), run.Candidate("link", "someone@fabrikam.com"),
                  run.Candidate("link", "New group 9f8e7d6c-5b4a-4c3d-8e2f-1a0b9c8d7e6f")]
    TOKEN_REASON = "the Portal's name holds tenant or personal data ([tenantname])"

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text(f"# Lab\n\n{self.LINE}\n", encoding="utf-8")

    def runner_for(self, *answers: str, page=None, **overrides) -> run.Runner:
        return run.Runner(page or FakePage(), STEPS, self.recording, self.args(tenant_name="Contoso Ltd", **overrides),
                          ask=Answers(*answers))

    def act(self, r: run.Runner, before=None) -> dict:
        """act_on_label for the step's label, which is not on screen; `before(r)` runs first, under
        the same clock (check_start). The record is written, as run_step writes it; what the run
        printed is in self.console."""
        clock = iter(range(0, 1_000_000, 1))               # 1 s passes between every look at the clock
        self.element = FakeElement()
        self.console = io.StringIO()
        with mock.patch.object(run, "find_exact", return_value=None), \
                mock.patch.object(run, "candidates_on_screen", return_value=self.CANDIDATES), \
                mock.patch.object(run.time, "monotonic", lambda: next(clock)), \
                mock.patch.object(run, "find_by_name", return_value=self.element) as self.find_by_name, \
                redirect_stdout(self.console):
            if before is not None:
                before(r)
            record = r.act_on_label(self.STEP, self.STEP["items"][0], "Microsoft Entra ID")
        r.write(record)
        return record

    def labels(self) -> dict:
        saved = json.loads((self.tmp / "rec.json").read_text(encoding="utf-8"))
        return saved["steps"].get("9.9.2", {}).get("labels", {})

    def summary(self, r: run.Runner) -> str:
        self.quietly(r.finish)
        return (r.run_dir / "summary.md").read_text(encoding="utf-8")

    def test_a_renamed_element_proposes_its_name(self) -> None:
        r = self.runner_for("2")
        record = self.act(r)
        self.assertEqual((record["outcome"], record["severity"], record["observed"], record["notProposed"]),
                         ("drift", "misleading", "Entra ID", None))
        self.assertEqual(record["proposedEdit"], {"line": 3, "old": self.LINE,
                                                  "new": "1. Go back to **Entra ID** home page"})
        self.assertIn("## proposed edits (1)\n- guide.md:3\n", self.summary(r))

    def test_a_cosmetic_difference_proposes_its_name_too(self) -> None:
        # Often a real rename (a change of case): the edit is what fixes the guide.
        record = self.act(self.runner_for("c 2"))
        self.assertEqual((record["severity"], record["notProposed"]), ("cosmetic", None))
        self.assertEqual(record["proposedEdit"]["new"], "1. Go back to **Entra ID** home page")

    def test_a_name_with_the_tenants_name_is_drift_without_an_edit(self) -> None:
        r = self.runner_for("1")
        record = self.act(r)
        self.assertEqual((record["outcome"], record["severity"], record["observed"]),
                         ("drift", "misleading", "[tenantname] | Overview"))
        self.assertEqual((record["proposedEdit"], record["notProposed"]), (None, self.TOKEN_REASON))
        self.assertEqual(self.labels()["Microsoft Entra ID"]["name"], "[tenantname] | Overview")   # replay finds it
        summary = self.summary(r)
        self.assertIn("## misleading (1)\n- step 9.9.2 action **Microsoft Entra ID**: observed "
                      "'[tenantname] | Overview'\n", summary)
        self.assertIn("## proposed edits (0)\n- none\n\n## not proposed (1)\n- step 9.9.2 action "
                      f"**Microsoft Entra ID**: observed '[tenantname] | Overview': {self.TOKEN_REASON}\n", summary)
        results = (r.run_dir / "results.jsonl").read_text(encoding="utf-8")
        self.assertEqual(json.loads(results.splitlines()[-1])["notProposed"], self.TOKEN_REASON)

    def test_a_replayed_name_with_a_token_proposes_no_edit_either(self) -> None:
        self.recording["steps"]["9.9.2"] = {"labels": {"Microsoft Entra ID": {
            "decision": "use", "role": "link", "name": "[tenantname] | Overview", "severity": "misleading"}}}
        r = self.runner_for()                                   # no answers: replay decides
        record = self.act(r)
        self.assertEqual((record["severity"], record["proposedEdit"], record["notProposed"]),
                         ("misleading", None, self.TOKEN_REASON))

    def test_a_replayed_name_that_only_scrub_masks_proposes_no_edit(self) -> None:
        # The Redactor leaves another directory's address and an object id alone; scrub does not.
        # A person's pick of such a name is never recorded since #315, but a recording made before
        # it may hold one (tests/Guide-Drift-Recording.Tests.ps1 fails it in CI).
        for candidate, token in ((self.CANDIDATES[3], "<email>"), (self.CANDIDATES[4], "<id>")):
            with self.subTest(token=token):
                self.recording["steps"]["9.9.2"] = {"labels": {"Microsoft Entra ID": {
                    "decision": "use", "role": candidate.role, "name": candidate.name, "severity": "misleading"}}}
                record = self.act(self.runner_for(run_id=f"scrub-{token[1:-1]}"))     # no answers: replay
                self.assertEqual((record["outcome"], record["workaround"]), ("drift", False))
                self.assertIsNone(record["proposedEdit"])
                self.assertTrue(record["notProposed"].endswith(f"({token})"), record["notProposed"])

    UNRECORDABLE = ("That element's name holds an id, an address or a secret, which the recording cannot keep: "
                    "it is used as a workaround in this run, with no guide edit, and the next run asks again.")

    def test_a_pick_whose_name_holds_an_id_or_an_outside_address_is_a_workaround_never_recorded(self) -> None:
        # #315: replay looks the element up by the name the recording keeps, so a masked name would
        # never be found, and the recording is public. The run acts on it and goes on.
        for answer, severity, name in (("4", "misleading", "someone@fabrikam.com"),
                                       ("c 5", "cosmetic", "New group 9f8e7d6c-5b4a-4c3d-8e2f-1a0b9c8d7e6f")):
            with self.subTest(answer=answer):
                self.recording["steps"].pop("9.9.2", None)
                r = self.runner_for(answer, run_id=f"unrecordable-{answer[-1]}")
                record = self.act(r)
                self.assertEqual(self.element.clicked, 1)
                self.assertEqual(self.find_by_name.call_args.args[1:], ("link", name))   # this run's element
                self.assertEqual((record["outcome"], record["severity"], record["workaround"]),
                                 ("drift", severity, True))
                self.assertEqual((record["proposedEdit"], record["notProposed"]), (None, run.WORKAROUND_REASON))
                self.assertIn(self.UNRECORDABLE, self.console.getvalue())
                self.assertEqual(self.labels(), {})                # asked again on the next run
                saved = (self.tmp / "rec.json").read_text(encoding="utf-8")
                for kept_out in ("fabrikam", "9f8e7d6c", "<id>", "<email>", "[secret]"):
                    self.assertNotIn(kept_out, saved)
                results = (r.run_dir / "results.jsonl").read_text(encoding="utf-8")
                self.assertNotIn("fabrikam", results)
                self.assertNotIn("9f8e7d6c", results)

    def test_a_pick_whose_name_the_recording_keeps_is_recorded_without_the_note(self) -> None:
        record = self.act(self.runner_for("w 4", run_id="w"))      # a workaround already: no note
        self.assertEqual((record["workaround"], self.labels()), (True, {}))
        self.assertNotIn(self.UNRECORDABLE, self.console.getvalue())
        # Tenant data is a token restore() gives back: replay finds such a name, so it is recorded.
        record = self.act(self.runner_for("1"))
        self.assertEqual((record["workaround"], self.labels()["Microsoft Entra ID"]["name"]),
                         (False, "[tenantname] | Overview"))
        self.assertNotIn(self.UNRECORDABLE, self.console.getvalue())

    def test_a_step_whose_first_pick_cannot_be_recorded_goes_through_and_records_no_start_blade(self) -> None:
        r = self.run_whole_step("5")
        self.assertEqual([x["workaround"] for x in r.records if x["kind"] == "action"], [True])
        self.assertNotIn("startBlade", self.recording["steps"].get("9.9.2", {}))
        self.assertEqual(self.recording["steps"].get("9.9.2", {}).get("labels", {}), {})

    def test_the_first_reason_that_applies_is_the_one_given(self) -> None:
        # A workaround, a wrong blade and an excused start come before the token in the name.
        excuse = "the browser of this run is new: the blades the guide opened before the step are not open"
        r = self.runner_for("w 1", run_id="workaround")
        self.assertEqual(self.act(r)["notProposed"], run.WORKAROUND_REASON)
        r = self.runner_for("1", run_id="wrong-blade")
        r.excused["9.9.2"] = excuse
        drift = r.new_record({"id": "9.9.2"}, "blade", GROUPS)
        drift.update(outcome="drift", severity="misleading", category=run.WRONG_BLADE, observed="elsewhere")
        r.write(drift)
        self.assertEqual(self.act(r)["notProposed"], self.WRONG_BLADE_REASON)
        self.recording["steps"].pop("9.9.2", None)
        r = self.runner_for("1", run_id="excused")
        r.excused["9.9.2"] = excuse
        self.assertEqual(self.act(r)["notProposed"],
                         f"the step started where the run, not the guide, left the Portal ({excuse})")

    def run_whole_step(self, *answers: str, step=None, no_form: bool = False) -> run.Runner:
        """run_step on a blade the recording does not know yet, the label not on screen. With
        `no_form`, the step's first item is a field whose form is not open: find_form writes its
        wrong-blade record and, as the person opened the form, takes the blade to record from
        there; the field is then filled without a browser."""
        r = self.runner_for(*answers, page=page_on(f"view/{GROUPS}"), run_id="-".join(answers))

        def form_not_open(step, item, label, value, look, renew=None):
            drift = r.new_record(step, "field", label)
            drift.update(outcome="drift", severity="misleading", category=run.WRONG_BLADE, observed="no form")
            r.write(drift)
            r.start_seen = r.open_blade()
            return None

        clock = iter(range(0, 1_000_000, 1))
        with mock.patch.object(run, "find_exact", return_value=None), \
                mock.patch.object(run, "candidates_on_screen", return_value=self.CANDIDATES), \
                mock.patch.object(run.time, "monotonic", lambda: next(clock)), \
                mock.patch.object(run, "find_by_name", return_value=FakeElement()), \
                mock.patch.object(run, "fill_field", return_value=None), \
                mock.patch.object(r, "find_form", side_effect=form_not_open) as find_form, \
                redirect_stdout(io.StringIO()):
            self.assertTrue(r.run_step(step or self.STEP))
        self.assertEqual(find_form.called, no_form)
        return r

    def test_a_workaround_at_the_first_item_records_no_start_blade(self) -> None:
        # The person reached the guide's place another way: the blade the step began on may not be its own.
        r = self.run_whole_step("w 3")
        self.assertEqual([x["workaround"] for x in r.records if x["kind"] == "action"], [True])
        self.assertNotIn("startBlade", self.recording["steps"].get("9.9.2", {}))
        self.recording["steps"].pop("9.9.2", None)
        r = self.run_whole_step("2")                                 # a rename: recorded as usual
        self.assertEqual([x["workaround"] for x in r.records if x["kind"] == "action"], [False])
        self.assertEqual(self.recording["steps"]["9.9.2"]["startBlade"], GROUPS)

    def test_a_workaround_after_a_form_that_was_not_open_records_no_start_blade(self) -> None:
        step = dict(self.STEP, items=[{"kind": "field", "label": "Microsoft Entra ID", "value": "x", "line": 3}])
        r = self.run_whole_step("w 3", step=step, no_form=True)
        drifts = [(x["category"], x["workaround"]) for x in r.records if x["outcome"] == "drift"]
        self.assertEqual(drifts, [(run.WRONG_BLADE, False), (None, True)])
        self.assertNotIn("startBlade", self.recording["steps"].get("9.9.2", {}))
        self.recording["steps"].pop("9.9.2", None)
        self.run_whole_step("2", step=step, no_form=True)            # the form's blade, as find_form leaves it
        self.assertEqual(self.recording["steps"]["9.9.2"]["startBlade"], GROUPS)

    def test_the_summary_holds_back_an_older_edit_that_brings_a_token_into_the_guide(self) -> None:
        # A record written before #211, reloaded on -Resume, may carry such an edit.
        r = self.runner_for()
        for label, new, observed in (("Microsoft Entra ID", "1. Go back to **[tenantname] | Overview** home page",
                                      "[tenantname] | Overview"),
                                     ("[yourtenant] Ltd", "1. Open **[yourtenant] Limited**", "[yourtenant] Limited")):
            old = r.new_record({"id": "9.9.2"}, "action", label)
            old.pop("notProposed")
            old.update(outcome="drift", severity="misleading", observed=observed,
                       proposedEdit={"line": 3, "old": self.LINE if label == "Microsoft Entra ID"
                                     else "1. Open **[yourtenant] Ltd**", "new": new})
            r.records.append(old)
        summary = self.summary(r)
        # The guide's own '[yourtenant]' stays: the edit brings no token the line did not have.
        self.assertIn("## proposed edits (1)\n- guide.md:3\n  - old: `1. Open **[yourtenant] Ltd**`\n", summary)
        self.assertNotIn("**[tenantname] | Overview**", summary)
        self.assertIn(f"## not proposed (1)\n- step 9.9.2 action **Microsoft Entra ID**: observed "
                      f"'[tenantname] | Overview': {self.TOKEN_REASON}\n", summary)

    def test_an_element_used_as_a_workaround_is_drift_without_an_edit_and_is_not_recorded(self) -> None:
        r = self.runner_for("w 3")
        record = self.act(r)
        self.assertEqual(self.element.clicked, 1)               # acted on all the same
        self.assertEqual((record["outcome"], record["severity"], record["observed"]),
                         ("drift", "misleading", "View all 5 users"))
        reason = "used as a workaround, not as the guide's element"
        self.assertEqual((record["proposedEdit"], record["notProposed"]), (None, reason))
        self.assertEqual(self.labels(), {})     # replay would take it for the guide's element: asked again
        self.assertIn("## proposed edits (0)\n- none\n\n## not proposed (1)\n- step 9.9.2 action "
                      f"**Microsoft Entra ID**: observed 'View all 5 users': {reason}\n", self.summary(r))

    WRONG_BLADE_REASON = "the Portal was not where the guide leads in this step (wrong-blade)"

    def test_a_step_that_started_on_the_wrong_blade_proposes_no_edit(self) -> None:
        self.recording["steps"]["9.9.2"] = {"startBlade": GROUPS}
        r = self.runner_for("", "2", page=page_on(f"view/{USERS}"))     # Enter at the blade prompt, then 2
        record = self.act(r, before=lambda r: r.check_start(self.STEP))
        self.assertEqual([x["category"] for x in r.records], [run.WRONG_BLADE, None])
        self.assertEqual((record["severity"], record["observed"]), ("misleading", "Entra ID"))
        self.assertEqual((record["proposedEdit"], record["notProposed"]), (None, self.WRONG_BLADE_REASON))
        self.assertEqual(self.labels()["Microsoft Entra ID"]["name"], "Entra ID")     # the decision stays recorded
        self.assertIn("## proposed edits (0)\n- none\n\n## not proposed (1)\n- step 9.9.2 action "
                      f"**Microsoft Entra ID**: observed 'Entra ID': {self.WRONG_BLADE_REASON}\n", self.summary(r))

    def test_a_form_not_open_in_the_step_counts_as_well_and_another_steps_does_not(self) -> None:
        for step_id, proposed in (("9.9.1", True), ("9.9.2", False)):
            with self.subTest(step=step_id):
                self.recording["steps"].pop("9.9.2", None)
                r = self.runner_for("2", run_id=step_id)
                drift = r.new_record({"id": step_id}, "field", "User principal name")
                drift.update(outcome="drift", severity="misleading", category=run.WRONG_BLADE, observed="no form")
                r.write(drift)
                record = self.act(r)
                self.assertEqual(record["proposedEdit"] is not None, proposed)
                self.assertEqual(record["notProposed"], None if proposed else self.WRONG_BLADE_REASON)

    def test_a_step_whose_start_is_excused_proposes_no_edit(self) -> None:
        # After a resume, a step the recording skips or one skipped with 's': whether or not a
        # blade is recorded to compare with, the blades the guide opened before it are not open.
        excuse = "the browser of this run is new: the blades the guide opened before the step are not open"
        r = self.runner_for("2")
        r.excused["9.9.2"] = excuse
        record = self.act(r)
        reason = f"the step started where the run, not the guide, left the Portal ({excuse})"
        self.assertEqual((record["severity"], record["proposedEdit"], record["notProposed"]),
                         ("misleading", None, reason))
        r.excused = {"9.9.1": excuse}                             # another step's excuse
        self.assertIsNotNone(self.act(r)["proposedEdit"])


class FormOpenTests(RunnerTestCase):
    """Before the first field of a form is filled in, an editable control for it must be on
    screen (#207): a lookup never lands on a list, as step 1.1.4's 'User principal name' did."""

    UPN = {"kind": "field", "label": "User principal name", "value": "x", "line": 4}
    MESSAGE = (f"no form with a field 'User principal name' is open; the Portal is on {USERS}; "
               "the guide does not say how to get there")

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text("# Lab\n", encoding="utf-8")

    @staticmethod
    def users_list() -> Screen:
        """The Users list: 'User principal name' is only its column's sort button."""
        return Screen(("label", "User principal name", ScreenNode(tag="button", in_header=True)))

    def form_runner(self, page=None, ask=None) -> run.Runner:
        return run.Runner(page or page_on(f"view/{USERS}"), STEPS, self.recording, self.args(), ask=ask or Answers())

    def act(self, screen: Screen, r: run.Runner | None = None, form_start: bool = True, value: str = "chromie"):
        r = r or self.form_runner()
        step = {"id": "9.9.1", "title": "One", "items": [self.UPN], "images": []}
        out = io.StringIO()
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]), redirect_stdout(out):
            record = r.act_on_label(step, self.UPN, "User principal name", value, form_start=form_start)
        return record, r, out.getvalue()

    @staticmethod
    def opening_the_form(screen: Screen, field: ScreenNode, page=None):
        """The person at the prompt: opens the form (its field appears, the address changes).
        Input is closed at any other prompt."""
        def ask(text: str) -> str:
            ask.prompts.append(text)
            if text != "> ":
                raise EOFError
            screen.add(("textbox", "User principal name", field))
            if page is not None:
                page.url = f"https://portal.azure.com/#@{TENANT_ID}/view/{CREATE_USER}"
            return ""
        ask.prompts = []
        return ask

    def test_a_form_open_at_once_is_filled_without_a_report(self) -> None:
        field = ScreenNode(tag="input")
        record, r, _ = self.act(Screen(("textbox", "User principal name", field)))
        self.assertEqual((record["outcome"], field.filled, r.ask.prompts, r.records), ("match", ["chromie"], [], []))

    def test_a_labelled_container_with_a_text_box_counts_as_a_form(self) -> None:
        local = ScreenNode(tag="input")
        domain = ScreenNode(attrs={"role": "combobox"}, text="contoso.onmicrosoft.com")
        container = ScreenNode(children=Screen(("textbox", "", local), ("combobox", "", domain)))
        record, r, _ = self.act(Screen(("label", "User principal name", container)),
                                value="chromie@contoso.onmicrosoft.com")
        self.assertEqual((record["outcome"], local.filled, r.records), ("match", ["chromie"], []))

    def test_a_list_instead_of_the_form_is_reported_and_the_person_opens_the_form(self) -> None:
        screen, field = self.users_list(), ScreenNode(tag="input")
        record, r, out = self.act(screen, self.form_runner(ask=self.opening_the_form(screen, field)))
        [drift] = r.records
        self.assertEqual((drift["kind"], drift["label"], drift["outcome"], drift["severity"], drift["category"],
                          drift["observed"]),
                         ("field", "User principal name", "drift", "misleading", run.WRONG_BLADE, self.MESSAGE))
        self.assertIn(f"Step 9.9.1: {self.MESSAGE}.\nOpen the form, then press Enter.", out)
        self.assertEqual((r.ask.prompts, record["outcome"], field.filled), (["> "], "match", ["chromie"]))

    def test_a_read_only_field_is_no_form(self) -> None:
        # A user's Overview shows 'User principal name' as a read-only text box.
        screen = Screen(("textbox", "User principal name", ScreenNode(tag="input", read_only=True)))
        record, r, _ = self.act(screen, self.form_runner(ask=Answers("")))
        self.assertEqual([x["category"] for x in r.records], [run.WRONG_BLADE])
        self.assertEqual((record["outcome"], record["observed"]), ("unknown", "read-only: 'User principal name'"))

    def test_a_form_that_does_not_open_goes_on_as_today(self) -> None:
        record, r, _ = self.act(self.users_list())       # input closed at both prompts
        self.assertEqual([x["category"] for x in r.records], [run.WRONG_BLADE])
        self.assertEqual(r.ask.prompts, ["> ", run.HumanDecider.PROMPT])     # then asked about the label
        self.assertEqual((record["outcome"], record["observed"]), ("unknown", "no answer (input closed)"))

    def test_a_later_field_of_the_form_is_not_checked(self) -> None:
        _, r, _ = self.act(self.users_list(), form_start=False)
        self.assertEqual((r.records, r.ask.prompts), ([], [run.HumanDecider.PROMPT]))

    def test_a_first_field_with_a_recorded_decision_is_not_checked(self) -> None:
        self.recording["steps"]["9.9.1"]["labels"]["User principal name"] = {
            "decision": "use", "role": "textbox", "name": "Username", "severity": "misleading"}
        _, r, _ = self.act(self.users_list())
        self.assertEqual([x for x in r.records if x.get("category") == run.WRONG_BLADE], [])

    def test_run_step_checks_the_first_field_acted_on_of_each_form(self) -> None:
        step = {"id": "9.9.1", "title": "One", "portal": True, "expected": None, "images": [], "items": [
            {"kind": "action", "labels": ["+ New user"], "line": 2},
            {"kind": "field", "label": "Usage location", "value": "[Leave blank]", "line": 4},
            {"kind": "field", "label": "User principal name", "value": "x", "line": 5},
            {"kind": "field", "label": "Display name", "value": "y", "line": 6},
            {"kind": "action", "labels": ["Next"], "line": 7},
            {"kind": "field", "label": "Department", "value": "z", "line": 8}]}
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        calls: list[tuple[str, bool]] = []

        def act(step, item, label, value=None, form_start=False, state=None, state_only=False, from_anywhere=False):
            calls.append((label, form_start))
            record = r.new_record(step, item["kind"], label)
            record.update(outcome="match")
            return record

        with mock.patch.object(r, "act_on_label", side_effect=act):
            self.assertTrue(self.quietly(lambda: r.run_step(step)))
        self.assertEqual(calls, [("+ New user", False), ("User principal name", True), ("Display name", False),
                                 ("Next", False), ("Department", True)])

    def test_a_form_opened_at_the_prompt_is_the_blade_the_step_starts_on(self) -> None:
        page = page_on(f"view/{USERS}")
        screen, field = self.users_list(), ScreenNode(tag="input")
        r = self.form_runner(page=page, ask=self.opening_the_form(screen, field, page))
        step = {"id": "9.9.2", "title": "Two", "portal": True, "expected": None, "images": [], "items": [self.UPN]}
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]):
            self.assertTrue(self.quietly(lambda: r.run_step(step)))
        self.assertEqual(self.recording["steps"]["9.9.2"]["startBlade"], CREATE_USER)

    def test_only_a_text_field_is_held_back_by_read_only(self) -> None:
        # fill_field picks, ticks or opens these: aria-readonly does not stop it.
        for node in (ScreenNode(attrs={"role": "combobox"}, read_only=True),
                     ScreenNode(tag="button", attrs={"aria-haspopup": "listbox"}, read_only=True),
                     ScreenNode(tag="input", attrs={"type": "checkbox"}, read_only=True),
                     ScreenNode(attrs={"role": "switch"}, read_only=True),
                     ScreenNode(tag="select", read_only=True)):
            with self.subTest(tag=node.tag, attrs=node.attrs):
                self.assertTrue(run.editable(node, "x"))
        self.assertFalse(run.editable(ScreenNode(tag="input", read_only=True, text="y"), "x"))
        self.assertFalse(run.editable(ScreenNode(tag="textarea", read_only=True), "x"))

    def test_a_read_only_text_field_that_already_shows_the_value_is_a_form(self) -> None:
        field = ScreenNode(tag="input", read_only=True, text="chromie")
        record, r, _ = self.act(Screen(("textbox", "User principal name", field)))
        self.assertEqual((record["outcome"], record["observed"], r.records), ("match", "already set", []))

    def test_a_labelled_container_holding_any_control_that_takes_a_value_is_a_form(self) -> None:
        radios = ScreenNode(children=Screen(("radio", "Assigned", ScreenNode(tag="input", attrs={"type": "radio"})),
                                            ("radio", "Dynamic", ScreenNode(tag="input", attrs={"type": "radio"}))))
        self.assertTrue(run.editable(radios, "Assigned"))
        _, r, _ = self.act(Screen(("label", "User principal name", radios)))
        self.assertEqual(r.records, [])                  # no form drift; filling it is fill_parts' business
        self.assertFalse(run.editable(ScreenNode(children=Screen(("text", "x", ScreenNode()))), "x"))

    def test_a_wrong_blade_and_a_missing_form_of_one_cause_make_one_record(self) -> None:
        self.recording["steps"]["9.9.2"] = {"startBlade": CREATE_USER}
        page = page_on(f"view/{USERS}")
        r = self.form_runner(page=page, ask=Answers("", ""))
        step = {"id": "9.9.2", "title": "Two", "portal": True, "expected": None, "images": [], "items": [self.UPN]}
        out = io.StringIO()
        with mock.patch.object(run, "all_frames", lambda page: [self.users_list()]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]), redirect_stdout(out):
            r.run_step(step)
        self.assertEqual([x["kind"] for x in r.records if x.get("category") == run.WRONG_BLADE], ["blade"])
        self.assertIn(f"Step 9.9.2: no form with a field 'User principal name' is open; the Portal is on {USERS}.\n"
                      "Open the form, then press Enter.", out.getvalue())

    def test_a_form_missing_later_in_the_step_changes_neither_the_recorded_blade_nor_the_record_s_cause(self) -> None:
        page = page_on(f"view/{USERS}")
        field = ScreenNode(tag="input")
        screen = self.users_list()
        screen.add(("button", "+ New user",
                    ScreenNode(on_click=lambda: setattr(page, "url", address(f"view/{USERS}/new")))))
        r = self.form_runner(page=page, ask=self.opening_the_form(screen, field, page))
        step = {"id": "9.9.2", "title": "Two", "portal": True, "expected": None, "images": [], "items": [
            {"kind": "action", "labels": ["+ New user"], "line": 3}, self.UPN]}
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]):
            self.assertTrue(self.quietly(lambda: r.run_step(step)))
        self.assertEqual(self.recording["steps"]["9.9.2"]["startBlade"], USERS)    # not the form's blade
        self.assertIsNone(r.start_seen)
        self.assertEqual([x["kind"] for x in r.records if x.get("category") == run.WRONG_BLADE], ["field"])

    def run_two_items(self, page, answers=(), excuse=None) -> tuple[run.Runner, Screen]:
        """A runner and the Users list with a '+ New user' button whose click changes nothing,
        for run_items; step 9.9.2 is excused when `excuse` is given."""
        screen = self.users_list()
        screen.add(("button", "+ New user", ScreenNode()))
        r = self.form_runner(page=page, ask=Answers(*answers))
        if excuse:
            r.excused["9.9.2"] = excuse
        return r, screen

    def run_items(self, r, screen, items) -> None:
        step = {"id": "9.9.2", "title": "Two", "portal": True, "expected": None, "images": [], "items": items}
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]):
            self.quietly(lambda: r.run_step(step))

    def test_a_form_missing_after_a_reported_start_at_a_later_item_is_its_own_cause(self) -> None:
        self.recording["steps"]["9.9.2"] = {"startBlade": CREATE_USER}
        r, screen = self.run_two_items(page_on(f"view/{USERS}"), answers=["", ""])
        self.run_items(r, screen, [{"kind": "action", "labels": ["+ New user"], "line": 3}, self.UPN])
        self.assertEqual([x["kind"] for x in r.records if x.get("category") == run.WRONG_BLADE], ["blade", "field"])

    def test_an_excused_step_on_the_right_blade_or_none_recorded_still_reports_a_missing_form(self) -> None:
        for recorded in (USERS, None):
            with self.subTest(recorded=recorded):
                self.recording["steps"]["9.9.2"] = {} if recorded is None else {"startBlade": recorded}
                r, screen = self.run_two_items(page_on(f"view/{USERS}"), answers=[""], excuse="the run was resumed")
                self.run_items(r, screen, [self.UPN])
                self.assertEqual([x["kind"] for x in r.records if x.get("category") == run.WRONG_BLADE], ["field"])


class StopTests(RunnerTestCase):
    def test_a_closed_window_stops_before_the_candidate_prompt(self) -> None:
        r = run.Runner(FakePage(closed=True), STEPS, self.recording, self.args(), ask=Answers())
        step = {"id": "9.9.1", "title": "One", "items": [], "images": []}
        with mock.patch.object(run, "find_exact", return_value=None), self.assertRaises(run.PageClosed):
            r.act_on_label(step, {"kind": "action", "line": 1}, "+ New group")
        self.assertEqual(r.ask.prompts, [])

    def main(self, *patches) -> tuple[int, str, str]:
        """run.main() on the test steps with Playwright faked and `patches` applied: the exit
        code, what it printed and what it wrote to stderr."""
        (self.tmp / "steps.json").write_text(json.dumps(STEPS), encoding="utf-8")
        argv = ["--steps", str(self.tmp / "steps.json"), "--recording", str(self.tmp / "rec.json"),
                "--log-dir", str(self.tmp / "logs"), "--run-id", "x", "--tenant-id", TENANT_ID,
                "--tenant-domain", "contoso.onmicrosoft.com", "--state", str(self.tmp / "state.json"),
                "--auth-state", str(self.tmp / "auth.json")]

        class Playwright:
            def __enter__(self):
                return self

            def __exit__(self, *exc) -> bool:
                return False

        class Console(io.StringIO):
            def reconfigure(self, **kwargs) -> None:
                pass

        out, err = Console(), io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(run, "sync_playwright", Playwright))
            for patch in patches:
                stack.enter_context(patch)
            stack.enter_context(redirect_stdout(out))
            stack.enter_context(redirect_stderr(err))
            code = run.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_main_reports_a_failure_to_open_the_portal_as_not_started(self) -> None:
        code, out, _ = self.main(mock.patch.object(run, "open_portal", side_effect=OSError("disk full")))
        self.assertEqual(code, run.NOT_STARTED)
        self.assertIn("Could not open the Portal: OSError: disk full", out)

    # What a Playwright error carries (#212): tenant data in its first line, and a call log with
    # the element's HTML (an auto-generated password's value) and the value typed.
    CRASH = ("Locator.fill: Target page, context or browser has been closed: option "
             "'malfurion.stormrage@contoso.onmicrosoft.com' in 9f8e7d6c-5b4a-4c3d-8e2f-1a0b9c8d7e6f\nCall log:\n"
             '  - locator resolved to <input type="password" value="Qx7!fake-generated"/>\n'
             '  - fill("LoveAzeroth!2004")\n')
    SHOWN = (f"{run.PlaywrightError.__name__}: Locator.fill: Target page, context or browser has been closed: option "
             "'malfurion.stormrage@[tenantdomain]' in <id>")

    def assert_no_leak(self, text: str) -> None:
        for leak in ("contoso.onmicrosoft.com", "9f8e7d6c", TENANT_ID, "Qx7!fake-generated",
                     "LoveAzeroth!2004", "Call log", "<input"):
            self.assertNotIn(leak, text)

    def test_main_prints_a_browser_error_before_the_first_step_scrubbed(self) -> None:
        for error in (run.PlaywrightError(self.CRASH), SystemExit(f"GUARD FAILED: no tenant ID {TENANT_ID}")):
            with self.subTest(error=type(error).__name__):
                code, out, err = self.main(mock.patch.object(run, "open_portal", side_effect=error))
                self.assertEqual(code, run.NOT_STARTED)
                self.assert_no_leak(out + err)
        self.assertIn(f"The browser stopped before the first step: {self.SHOWN}\n",
                      self.main(mock.patch.object(run, "open_portal", side_effect=run.PlaywrightError(self.CRASH)))[1])

    def test_main_prints_a_crash_mid_run_as_frames_and_a_scrubbed_first_line(self) -> None:
        def crash(runner, state=None):
            raise run.PlaywrightError(self.CRASH)

        def summary_fails(runner):
            raise LookupError("summary of contoso.onmicrosoft.com")

        code, out, err = self.main(mock.patch.object(run, "open_portal", return_value=(mock.Mock(), FakePage())),
                                   mock.patch.object(run.Runner, "run", crash),
                                   mock.patch.object(run.Runner, "finish", summary_fails))
        self.assertEqual(code, run.ABORTED)
        self.assertIn(f"Stopped ({self.SHOWN}). Progress is in", out)
        # Enough to debug: the frames, the type and the first line of each error.
        self.assertIn("Traceback (most recent call last):\n", err)
        self.assertRegex(err, r'File ".*test_runner\.py", line \d+, in crash\n')
        self.assertIn(f"{self.SHOWN}\n", err)
        self.assertIn("LookupError: summary of [tenantdomain]\n", err)
        self.assert_no_leak(out + err)

    def test_once_the_runner_exists_main_scrubs_with_its_redactor_and_secrets(self) -> None:
        def crash(runner, state=None):
            runner.secrets.add("Fresh!Secret7")         # what only the runner knows
            raise LookupError("could not type Fresh!Secret7")

        code, out, err = self.main(mock.patch.object(run, "open_portal", return_value=(mock.Mock(), FakePage())),
                                   mock.patch.object(run.Runner, "run", crash))
        self.assertEqual(code, run.ABORTED)
        self.assertIn("Stopped (LookupError: could not type [secret]).", out)
        self.assertNotIn("Fresh!Secret7", out + err)

    def test_the_traceback_follows_the_chain_of_errors(self) -> None:
        redactor = run.Redactor("contoso.onmicrosoft.com", TENANT_ID)
        try:
            try:
                raise run.PlaywrightError(self.CRASH)
            except run.PlaywrightError as error:
                raise LookupError("the domain combo box: contoso.onmicrosoft.com") from error
        except LookupError as error:
            text = run.redacted_traceback(error, redactor, {"LoveAzeroth!2004"})
        self.assertLess(text.index(self.SHOWN), text.index("LookupError: the domain combo box: [tenantdomain]"))
        self.assertEqual(text.count("Traceback (most recent call last):"), 2)
        self.assert_no_leak(text)


class StatedStateTests(RunnerTestCase):
    """An action or navigation label the guide gives a state ('Check **X**', 'Uncheck **X**',
    parse.py's "checked" and "unchecked", #296): a check box, switch or radio found for it is set
    to that state, never toggled; any other element is clicked as before."""

    LABEL = "Send to Log Analytics workspace"
    ITEM = {"kind": "action", "labels": [LABEL], "checked": [0], "line": 4}

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text("# Lab\n", encoding="utf-8")

    def act(self, screen: Screen, state: bool | None, item: dict | None = None, label: str = LABEL,
            state_only: bool = False, value: str | None = None):
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        item = item or self.ITEM
        step = {"id": "9.9.1", "title": "One", "items": [item], "images": []}
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]):
            return self.quietly(lambda: r.act_on_label(step, item, label, value=value, state=state,
                                                                state_only=state_only))

    def box(self, checked: bool, role: str = "checkbox", native: bool = True) -> tuple[Screen, ScreenNode]:
        """A check box (an <input type=checkbox> or a [role=checkbox]) or a [role=switch] named LABEL."""
        attrs = {"type": "checkbox", "id": "checkbox-1"} if native and role == "checkbox" else {"role": role}
        node = ScreenNode(tag="input" if native and role == "checkbox" else "button", attrs=attrs, checked=checked)
        return Screen((role, self.LABEL, node)), node

    def test_a_box_already_in_the_state_is_already_set_and_never_clicked(self) -> None:
        for state in (True, False):
            for role, native in (("checkbox", True), ("checkbox", False), ("switch", False)):
                with self.subTest(state=state, role=role, native=native):
                    screen, node = self.box(checked=state, role=role, native=native)
                    node.check_error = AssertionError("set_checked() called on a box already in the state")
                    record = self.act(screen, state)
                    self.assertEqual((record["outcome"], record["observed"]), ("match", "already set"))
                    self.assertEqual((node.checked, node.clicked), (state, 0))

    def test_a_box_in_the_other_state_is_set_to_the_one_asked_for(self) -> None:
        for state in (True, False):
            for role, native in (("checkbox", True), ("checkbox", False), ("switch", False)):
                with self.subTest(state=state, role=role, native=native):
                    screen, node = self.box(checked=not state, role=role, native=native)
                    record = self.act(screen, state)
                    self.assertEqual((record["outcome"], record["observed"]), ("match", self.LABEL))
                    self.assertEqual((node.checked, node.clicked), (state, 0))   # set_checked(), no plain click

    def test_an_intercepted_box_is_set_through_its_label_once(self) -> None:
        screen, node = self.box(checked=False)
        node.check_error = run.PlaywrightError("Timeout 2000ms exceeded.\n  - <label> intercepts pointer events")
        node.label = ScreenNode(on_click=lambda: setattr(node, "checked", not node.checked), label_for=node)
        record = self.act(screen, True)
        self.assertEqual((record["outcome"], node.checked, node.label.clicked), ("match", True, 1))

    def test_a_box_whose_state_does_not_change_is_unknown(self) -> None:
        screen, node = self.box(checked=True)
        node.set_checked = lambda checked, timeout=None: None      # returns, but nothing changed
        record = self.act(screen, False)
        self.assertEqual((record["outcome"], node.checked), ("unknown", True))
        self.assertIn("it is still checked", record["observed"])

    def test_any_other_element_is_clicked_as_before(self) -> None:
        for state in (True, False, None):
            with self.subTest(state=state):
                button = ScreenNode(tag="button")
                record = self.act(Screen(("button", self.LABEL, button)), state)
                self.assertEqual((record["outcome"], button.clicked), ("match", 1))

    def test_a_disabled_box_already_in_the_state_is_already_set(self) -> None:
        # A box the Portal greys out in the state the guide asks for is no failure.
        for state in (True, False):
            with self.subTest(state=state):
                screen, node = self.box(checked=state)
                node.disabled = True
                record = self.act(screen, state)
                self.assertEqual((record["outcome"], record["observed"], node.clicked), ("match", "already set", 0))
                self.assertNotIn("is_disabled", node.calls)
        screen, node = self.box(checked=False)                 # in the other state: it cannot be set
        node.disabled = True
        record = self.act(screen, True)
        self.assertEqual((record["outcome"], record["observed"], node.checked),
                         ("unknown", f"disabled: '{self.LABEL}'", False))

    def test_a_disabled_box_already_in_a_field_rows_state_is_already_set(self) -> None:
        # Step 4.1.2's Advanced tab (#658): '| Enable network file system v3 | unchecked |', greyed out.
        field = {"kind": "field", "labels": [self.LABEL], "line": 4}
        for value, checked in (("unchecked", False), ("checked", True)):
            with self.subTest(value=value):
                screen, node = self.box(checked=checked)
                node.disabled = True
                record = self.act(screen, None, item=field, value=value)
                self.assertEqual((record["outcome"], record["observed"], node.clicked), ("match", "already set", 0))
        screen, node = self.box(checked=False)                 # in the other state: it cannot be set
        node.disabled = True
        record = self.act(screen, None, item=field, value="checked")
        self.assertEqual((record["outcome"], record["observed"]), ("unknown", f"disabled: '{self.LABEL}'"))

    def test_a_state_only_label_that_is_no_toggle_is_unknown_and_never_clicked(self) -> None:
        # 'Toggle **X** to **Enabled**', 'Leave **X** unchecked': the words are no click.
        for state in (True, False):
            with self.subTest(state=state):
                button = ScreenNode(tag="button")
                record = self.act(Screen(("button", self.LABEL, button)), state, state_only=True)
                wanted = "checked" if state else "unchecked"
                self.assertEqual((record["outcome"], record["observed"], button.clicked),
                                 ("unknown", f"the guide sets '{self.LABEL}' to {wanted}, but it is no switch, "
                                             "check box or radio", 0))
        screen, node = self.box(checked=True, role="switch", native=False)     # a switch is set as usual
        record = self.act(screen, False, state_only=True)
        self.assertEqual((record["outcome"], node.checked, node.clicked), ("match", False, 0))

    def test_switches_are_looked_up_and_listed_as_candidates(self) -> None:
        self.assertIn("switch", run.ACTION_ROLES)
        self.assertIn("switch", run.CANDIDATE_ROLES)

    def test_a_box_without_a_state_is_clicked_as_before(self) -> None:
        screen, node = self.box(checked=True)
        node.check_error = AssertionError("set_checked() called for a label without a state")
        record = self.act(screen, None)
        self.assertEqual((record["outcome"], node.clicked), ("match", 1))

    def test_a_radio_is_selected_by_checked_and_never_cleared(self) -> None:
        def radio(checked: bool) -> tuple[Screen, ScreenNode]:
            node = ScreenNode(tag="input", attrs={"type": "radio", "id": "choice-1"}, checked=checked,
                              tree=snapshot_line("radio", self.LABEL, "[checked]" if checked else ""))
            return Screen(("radio", self.LABEL, node)), node

        screen, node = radio(checked=False)
        record = self.act(screen, True)
        self.assertEqual((record["outcome"], node.checked, node.clicked), ("match", True, 0))
        screen, node = radio(checked=True)
        node.check_error = AssertionError("set_checked() called on a radio already selected")
        record = self.act(screen, True)
        self.assertEqual((record["outcome"], record["observed"]), ("match", "already set"))
        record = self.act(screen, False)                       # 'Uncheck' on a selected radio
        self.assertEqual((record["outcome"], node.checked, node.clicked), ("unknown", True, 0))
        self.assertEqual(record["observed"], "LookupError: a radio cannot be cleared; pick another option")
        screen, node = radio(checked=False)
        node.check_error = AssertionError("set_checked() called on a radio not selected")
        record = self.act(screen, False)
        self.assertEqual((record["outcome"], record["observed"], node.checked), ("match", "already set", False))

    def option(self, selected: bool | None, role: str = "option", selects: bool = True) -> tuple[Screen, ScreenNode]:
        """An entry of a multi-select list (1.3.9's 'North Europe') whose state is aria-selected."""
        attrs = {"role": role} if selected is None else {"role": role, "aria-selected": str(selected).lower()}
        node = ScreenNode(tag="div", attrs=attrs, selects_on_click=selects)
        return Screen((role, self.LABEL, node)), node

    def test_an_option_already_selected_is_already_set_and_not_clicked(self) -> None:
        for role in ("option", "treeitem"):
            with self.subTest(role=role):
                screen, node = self.option(True, role)
                record = self.act(screen, True)
                self.assertEqual((record["outcome"], record["observed"], node.clicked), ("match", "already set", 0))

    def test_toggle_kind_reads_the_state_of_every_option_role(self) -> None:
        for role in run.OPTION_ROLES:
            for attr in ("aria-selected", "aria-checked"):
                with self.subTest(role=role, attr=attr):
                    node = ScreenNode(tag="div", attrs={"role": role, attr: "true"})
                    self.assertEqual(run.toggle_kind(node)[0], "option")
                    self.assertTrue(run.toggle_state(node, "option"))

    def test_an_unselected_option_is_clicked_once_and_read_back(self) -> None:
        screen, node = self.option(False)
        record = self.act(screen, True)
        self.assertEqual((record["outcome"], record["observed"], node.clicked), ("match", self.LABEL, 1))
        self.assertEqual(node.attrs["aria-selected"], "true")

    def test_an_option_whose_state_does_not_change_is_unknown(self) -> None:
        screen, node = self.option(False, selects=False)
        record = self.act(screen, True)
        self.assertEqual((record["outcome"], node.clicked), ("unknown", 1))
        self.assertIn("it was clicked to make it checked, but it is still unchecked", record["observed"])

    def test_unchecked_clears_a_selected_option(self) -> None:
        screen, node = self.option(True)
        record = self.act(screen, False)
        self.assertEqual((record["outcome"], node.clicked, node.attrs["aria-selected"]), ("match", 1, "false"))
        screen, node = self.option(False)                      # already clear: left as it is
        record = self.act(screen, False)
        self.assertEqual((record["outcome"], record["observed"], node.clicked), ("match", "already set", 0))

    def test_an_option_holding_one_check_box_sets_the_box(self) -> None:
        box = ScreenNode(tag="input", attrs={"type": "checkbox"}, checked=False)
        node = ScreenNode(tag="div", attrs={"role": "option"}, children=Screen(("checkbox", "", box)))
        record = self.act(Screen(("option", self.LABEL, node)), True)
        self.assertEqual((record["outcome"], box.checked, node.clicked), ("match", True, 0))
        box.check_error = AssertionError("set_checked() called on a box already in the state")
        record = self.act(Screen(("option", self.LABEL, node)), True)
        self.assertEqual((record["outcome"], record["observed"]), ("match", "already set"))

    def test_an_option_without_a_state_attribute_is_clicked_as_before(self) -> None:
        screen, node = self.option(None)
        record = self.act(screen, True)
        self.assertEqual((record["outcome"], node.clicked), ("match", 1))
        screen, node = self.option(None)                       # stateOnly: the words are no click
        record = self.act(screen, True, state_only=True)
        self.assertEqual((record["outcome"], node.clicked), ("unknown", 0))

    def test_run_step_gives_each_label_the_state_the_item_marks(self) -> None:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        items = [{"kind": "navigation", "labels": ["Upload", "Overwrite if files already exist", "Upload"],
                  "checked": [1], "line": 5},
                 {"kind": "navigation", "field": "Type", "labels": ["A", "B"], "unchecked": [0], "line": 6},
                 {"kind": "action", "labels": ["Recovery", "Enable soft delete for blobs"], "checked": [1], "line": 7},
                 {"kind": "action", "labels": ["Save"], "line": 8},
                 {"kind": "action", "labels": ["Admin user", "Health"], "checked": [0], "unchecked": [1],
                  "stateOnly": [1], "line": 9}]
        step = {"id": "9.9.1", "title": "One", "portal": True, "items": items, "expected": None, "images": []}
        calls = []

        def act_on_label(runner, step, item, label, value=None, form_start=False, open_field=False, state=None,
                         state_only=False, from_anywhere=False):
            calls.append((label, state) + (("only",) if state_only else ()))
            record = runner.new_record(step, item["kind"], label)
            record.update(outcome="match", observed=None)
            return record

        with mock.patch.object(run.Runner, "act_on_label", act_on_label), \
                mock.patch.object(run.Runner, "check_start", return_value=None), \
                mock.patch.object(run.Runner, "check_result"):
            self.assertTrue(self.quietly(lambda: r.run_step(step)))
        self.assertEqual(calls, [("Upload", None), ("Overwrite if files already exist", True), ("Upload", None),
                                 ("Type", None), ("A", False), ("B", None),
                                 ("Recovery", None), ("Enable soft delete for blobs", True), ("Save", None),
                                 ("Admin user", True), ("Health", False, "only")])


class DecoratedNameTests(RunnerTestCase):
    """An element whose accessible name is the guide's label plus one of the Portal's decorations
    (decide.DECORATIONS: a list row's check box 'Select row X' for an action, a required field's
    marker 'X *', a field label's info icon and marker 'X information *') is the guide's element
    (#244): the lookup finds it once SETTLE_MS of looking has not found the plain name, the record
    is a match, nobody is asked, nothing is recorded and no guide edit is proposed."""

    MEMBER = "Khadgar Archmage"
    PICK = {"kind": "action", "labels": [MEMBER], "line": 3}
    EMAIL = {"kind": "field", "label": "Email", "value": "chromie@contoso.com", "line": 4}

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text("# Lab\n\n4. Search for and select **Khadgar Archmage**\n"
                                           "   - **Email**: `chromie@contoso.com`\n", encoding="utf-8")

    @staticmethod
    def find(screen: Screen, label: str, field: bool = False):
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            return run.find_exact(FakePage(), label, field)

    @staticmethod
    def listed(screen: Screen) -> list:
        """What candidates_on_screen() reads off `screen`: its named elements of a candidate role."""
        counts: dict = {}
        for role, name, _ in screen.everything():
            if name and role in run.CANDIDATE_ROLES:
                counts[(role, name)] = counts.get((role, name), 0) + 1
        return [run.Candidate(role, name, count) for (role, name), count in counts.items()]

    def act(self, screen: Screen, item: dict, label: str, value=None, state=None, r=None):
        r = r or run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        step = {"id": "9.9.1", "title": "One", "items": [item], "images": []}
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=self.listed(screen)):
            record = self.quietly(lambda: r.act_on_label(step, item, label, value, form_start=item["kind"] == "field",
                                                         state=state))
        return record, r

    def picker(self, *more) -> tuple[Screen, ScreenNode]:
        """A member picker: each row shows the member's name as plain text and holds a check box
        named 'Select row <name>'."""
        box = ScreenNode(attrs={"role": "checkbox"})
        return Screen(("text", self.MEMBER, ScreenNode(interactive=False)),
                      ("checkbox", f"Select row {self.MEMBER}", box),
                      ("text", "Chromie Timewalker", ScreenNode(interactive=False)),
                      ("checkbox", "Select row Chromie Timewalker", ScreenNode()), *more), box

    def assertMatchWithoutAsking(self, record: dict, r: run.Runner) -> None:
        self.assertEqual((record["outcome"], record["severity"], record.get("proposedEdit")), ("match", None, None))
        self.assertEqual(r.ask.prompts, [])
        self.assertEqual(self.recording["steps"]["9.9.1"]["labels"], {})       # exact: nothing to record

    def test_a_row_s_check_box_is_the_member_the_guide_selects(self) -> None:
        screen, box = self.picker()
        self.assertIs(self.find(screen, self.MEMBER), box)
        record, r = self.act(screen, self.PICK, self.MEMBER)
        self.assertMatchWithoutAsking(record, r)
        self.assertEqual((record["observed"], box.clicked), (self.MEMBER, 1))

    def test_each_suffix_of_a_field_label_is_the_field(self) -> None:
        for suffix in (" *", " information *"):
            with self.subTest(suffix=suffix):
                field = ScreenNode(tag="input")
                screen = Screen(("button", "information", ScreenNode(tag="button")),   # the info icon itself
                                ("textbox", f"Email{suffix}", field), ("textbox", "Display name", ScreenNode(tag="input")))
                self.assertIs(self.find(screen, "Email", field=True), field)
                self.recording["steps"]["9.9.1"]["labels"] = {}
                record, r = self.act(screen, self.EMAIL, "Email", value="chromie@contoso.com")
                self.assertMatchWithoutAsking(record, r)
                self.assertEqual((field.filled, r.records), (["chromie@contoso.com"], []))   # a form: no wrong-blade

    def test_the_info_icon_s_suffix_alone_is_no_decoration(self) -> None:
        # Known gap: no run has seen a field named 'Email information', so the person is asked.
        screen = Screen(("textbox", "Email information", ScreenNode(tag="input")))
        self.assertIsNone(self.find(screen, "Email", field=True))

    def test_a_decorated_name_is_matched_whole(self) -> None:
        for role, name, label, field in (("textbox", "Work Email information *", "Email", True),
                                         ("textbox", "Work Email *", "Email", True),
                                         ("textbox", "Email information * (optional)", "Email", True),
                                         ("checkbox", f"Select row {self.MEMBER} Jr", self.MEMBER, False),
                                         ("checkbox", f"Select rows {self.MEMBER}", self.MEMBER, False)):
            with self.subTest(name=name):
                self.assertIsNone(self.find(Screen((role, name, ScreenNode(tag="input"))), label, field=field))

    def test_a_slash_in_the_label_is_escaped_for_the_browser(self) -> None:
        # Playwright hands the pattern to the browser as a literal '/.../': an unescaped '/' ends it.
        box, patterns = ScreenNode(), []
        screen = Screen(("checkbox", "Select row Read/Write", box))
        with mock.patch.object(Screen, "get_by_role", lambda self, role, name=None, exact=None:
                               patterns.append(name) or Screen._find(self, role, name)):
            self.assertIs(self.find(screen, "Read/Write"), box)
        decorated = [p.pattern for p in patterns if isinstance(p, re.Pattern)]
        self.assertTrue(decorated)
        for pattern in decorated:
            self.assertIsNone(re.search(r"(?<!\\)/", pattern), pattern)

    def test_an_option_compared_regardless_of_case_escapes_a_slash_for_the_browser(self) -> None:
        # pick_option's pattern (ignore_case) goes to the browser as a literal '/.../' too.
        box, patterns = ScreenNode(text="10.1.0.0/16"), []
        option = ScreenNode(on_click=lambda: setattr(box, "text", "10.0.0.0/16"))
        screen = Screen(("combobox", "Address space", box))
        box.on_click = lambda: screen.add(("option", "10.0.0.0/16", option), ("option", "10.1.0.0/16", ScreenNode()))
        page = FakePage()
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: page.now), \
                mock.patch.object(Screen, "get_by_role", lambda self, role, name=None, exact=None:
                                  patterns.append(name) or Screen._find(self, role, name)):
            self.assertIsNone(run.pick_option(page, box, "div", "10.0.0.0/16", ignore_case=True))
        self.assertEqual((option.clicked, box.text), (1, "10.0.0.0/16"))
        [pattern] = {p.pattern for p in patterns if isinstance(p, re.Pattern)}
        self.assertIsNone(re.search(r"(?<!\\)/", pattern), pattern)

    def test_a_row_s_check_box_is_never_a_field(self) -> None:
        screen = Screen(("checkbox", "Select row Email", ScreenNode(tag="input", attrs={"type": "checkbox"})))
        self.assertIsNone(self.find(screen, "Email", field=True))
        self.assertIsNotNone(self.find(screen, "Email"))                    # an action selects the row

    def test_a_decoration_counts_only_on_the_roles_it_decorates(self) -> None:
        # The info icon is a button named 'Email information': clicking it opens a callout, not the field.
        for name in ("Email information", "Email information *", "Email *"):
            with self.subTest(name=name):
                info = Screen(("button", name, ScreenNode(tag="button")))
                self.assertIsNone(self.find(info, "Email"))
                self.assertIsNone(self.find(info, "Email", field=True))
        for role in ("button", "link", "row", "cell"):          # only a check box is a row's 'Select row'
            with self.subTest(role=role):
                self.assertIsNone(self.find(Screen((role, f"Select row {self.MEMBER}", ScreenNode())), self.MEMBER))
        self.assertEqual(decide.DECORATED_FIELDS, run.FIELD_ROLES)  # a field's decorations: on every field role
        # An action is never looked up in a text box, decorated or not.
        self.assertIsNone(self.find(Screen(("textbox", "Email *", ScreenNode(tag="input"))), "Email"))

    def test_the_plain_label_wins_over_a_decorated_one(self) -> None:
        link = ScreenNode()
        screen, _ = self.picker(("link", self.MEMBER, link))
        self.assertIs(self.find(screen, self.MEMBER), link)
        text = ScreenNode(interactive=True)                     # plain text inside a link counts as well
        screen, _ = self.picker(("text", self.MEMBER, text))
        self.assertIs(self.find(screen, self.MEMBER), text)
        plain, starred = ScreenNode(tag="input"), ScreenNode(tag="input")
        screen = Screen(("textbox", "Group name *", starred), ("textbox", "Group name", plain))
        self.assertIs(self.find(screen, "Group name", field=True), plain)
        bare = ScreenNode()                                      # '+ New user': the bare name is plain too
        screen = Screen(("checkbox", "Select row + New user", ScreenNode()), ("menuitem", "New user", bare))
        self.assertIs(self.find(screen, "+ New user"), bare)

    def test_a_plain_label_on_screen_twice_is_still_not_found(self) -> None:
        # As before #244: two links of the label are not found, and the person decides.
        screen, box = self.picker(("text", self.MEMBER, ScreenNode()), ("text", self.MEMBER, ScreenNode()))
        self.assertIsNone(self.find(screen, self.MEMBER))
        record, r = self.act(screen, self.PICK, self.MEMBER)
        self.assertEqual((record["outcome"], r.ask.prompts, box.clicked), ("unknown", [run.HumanDecider.PROMPT], 0))

    def test_two_decorated_matches_are_ambiguous(self) -> None:
        screen, box = self.picker(("checkbox", f"Select row {self.MEMBER}", ScreenNode()))
        with self.assertRaises(run.Ambiguous):
            self.find(screen, self.MEMBER)
        record, r = self.act(screen, self.PICK, self.MEMBER)
        self.assertEqual((record["outcome"], record["observed"], box.clicked),
                         ("unknown", f"ambiguous: 2 visible elements match named '{self.MEMBER}'", 0))
        self.assertEqual(r.ask.prompts, [])
        screen = Screen(("textbox", "Email *", ScreenNode(tag="input")),         # two decorations, one each
                        ("textbox", "Email information *", ScreenNode(tag="input")))
        with self.assertRaises(run.Ambiguous):
            self.find(screen, "Email", field=True)

    def test_decorated_matches_of_every_role_are_collected_together(self) -> None:
        screen = Screen(("textbox", "Email *", ScreenNode(tag="input")),
                        ("checkbox", "Email information *", ScreenNode(tag="input", attrs={"type": "checkbox"})))
        with self.assertRaises(run.Ambiguous):
            self.find(screen, "Email", field=True)
        screen, _ = self.picker(("radio", f"{self.MEMBER} *", ScreenNode()))
        with self.assertRaises(run.Ambiguous):
            self.find(screen, self.MEMBER)

    def test_of_a_decorated_container_and_its_input_the_input_is_the_field(self) -> None:
        # A combo box's container and the input inside it, both named 'Region *': one_field decides.
        container, input_ = ScreenNode(tag="div"), ScreenNode(tag="input")
        screen = Screen(("combobox", "Region *", container), ("textbox", "Region *", input_))
        self.assertIs(self.find(screen, "Region", field=True), input_)

    def test_a_plain_name_a_blade_shows_a_moment_later_wins_over_a_decorated_one(self) -> None:
        screen, box = self.picker()
        link = ScreenNode()

        class Rendering(FakePage):
            def wait_for_timeout(self, ms) -> None:      # the blade renders the plain link after the first look
                super().wait_for_timeout(ms)
                if not any(node is link for _, _, node in screen.everything()):
                    screen.add(("link", DecoratedNameTests.MEMBER, link))

        r = run.Runner(Rendering(), STEPS, self.recording, self.args(), ask=Answers())
        record, _ = self.act(screen, self.PICK, self.MEMBER, r=r)
        self.assertEqual((record["outcome"], link.clicked, box.clicked), ("match", 1, 0))

    def test_the_settle_time_starts_again_once_a_loading_blade_has_rendered(self) -> None:
        # The blade is still loading past the normal lookup time; once it has rendered, its rows'
        # check boxes come first and the member's name as a link a moment later.
        screen = Screen(tree=FindOnScreenTests.TOP_BAR + FindOnScreenTests.NEW_GROUP)
        box, link = ScreenNode(attrs={"role": "checkbox"}), ScreenNode()
        rendered_at = run.FIND_TIMEOUT_MS / 1000 + 5

        def render(_waits: int) -> None:
            if "row" not in screen.tree:
                if page.now >= rendered_at:
                    screen.tree += f'- row "{self.MEMBER}"\n'
            elif not screen.entries:
                screen.add(("checkbox", f"Select row {self.MEMBER}", box))
            elif len(screen.entries) == 1 and page.now >= rendered_at + 0.5:
                screen.add(("link", self.MEMBER, link))

        page = FindOnScreenTests.LoadingPage(render)
        r = run.Runner(page, STEPS, self.recording, self.args(), ask=Answers())
        with mock.patch("builtins.print"):
            record, _ = self.act(screen, self.PICK, self.MEMBER, r=r)
        self.assertEqual((record["outcome"], link.clicked, box.clicked), ("match", 1, 0))

    def test_the_settle_time_starts_again_once_the_person_has_opened_the_form(self) -> None:
        screen = FormOpenTests.users_list()
        decorated, plain = ScreenNode(tag="input"), ScreenNode(tag="input")
        opened = []

        def ask(text: str) -> str:
            if text != "> ":
                raise EOFError
            opened.append(page.now)                  # the form opens: its required marker's name first
            screen.add(("textbox", "User principal name *", decorated))
            return ""

        def render(_waits: int) -> None:
            if opened and page.now >= opened[0] + 0.5 and not plain.filled and len(screen.entries) == 2:
                screen.add(("textbox", "User principal name", plain))

        page = FindOnScreenTests.LoadingPage(render)
        r = run.Runner(page, STEPS, self.recording, self.args(), ask=ask)
        item = {"kind": "field", "label": "User principal name", "value": "x", "line": 4}
        with mock.patch("builtins.print"):
            record, _ = self.act(screen, item, "User principal name", value="khadgar", r=r)
        self.assertEqual((record["outcome"], plain.filled, decorated.filled), ("match", ["khadgar"], []))

    UPN = {"kind": "field", "label": "User principal name", "value": "x", "line": 4}
    UNTITLED = FindOnScreenTests.TOP_BAR + "- button \"Close content 'undefined'\"\n"
    NEW_USER = (FindOnScreenTests.TOP_BAR + '- heading "New user" [level=2]\n'
                "- button \"Close content 'New user'\"\n" '- textbox "Display name"\n')

    def form_blade_rendering(self, *fields) -> tuple[Screen, FakePage]:
        """A form's blade still loading (its title reads 'undefined') past the normal lookup time;
        once it has rendered, `fields` ((name, node) of text boxes) appear one per poll."""
        screen = Screen(tree=self.UNTITLED)
        rendered_at = run.FIND_TIMEOUT_MS / 1000 + 5
        waiting = list(fields)

        def render(_waits: int) -> None:
            if screen.tree == self.UNTITLED:
                if page.now >= rendered_at:
                    screen.tree = self.NEW_USER
            elif waiting:
                name, node = waiting.pop(0)
                screen.add(("textbox", name, node))

        page = FindOnScreenTests.LoadingPage(render)
        return screen, page

    def test_on_a_form_that_renders_late_a_plain_field_after_a_decorated_one_wins(self) -> None:
        decorated, plain = ScreenNode(tag="input"), ScreenNode(tag="input")
        screen, page = self.form_blade_rendering(("User principal name *", decorated), ("User principal name", plain))
        r = run.Runner(page, STEPS, self.recording, self.args(), ask=Answers())
        with mock.patch("builtins.print"):
            record, _ = self.act(screen, self.UPN, "User principal name", value="khadgar", r=r)
        self.assertEqual((record["outcome"], plain.filled, decorated.filled, r.records), ("match", ["khadgar"], [], []))
        self.assertGreater(page.now, run.FIND_TIMEOUT_MS / 1000 + 5)        # found on the rendered blade

    def test_on_a_form_that_renders_late_a_read_only_field_is_still_no_form(self) -> None:
        read_only = ScreenNode(tag="input", read_only=True)
        screen, page = self.form_blade_rendering(("User principal name", read_only))
        r = run.Runner(page, STEPS, self.recording, self.args(), ask=Answers(""))
        with mock.patch("builtins.print"):
            record, _ = self.act(screen, self.UPN, "User principal name", value="khadgar", r=r)
        self.assertEqual([x["category"] for x in r.records], [run.WRONG_BLADE])
        self.assertEqual((record["outcome"], read_only.filled), ("unknown", []))

    def test_a_row_found_through_its_decoration_is_clicked_as_before(self) -> None:
        # 'Search for and select **X**' states no state (parse.py, #296), so the check box is
        # clicked, as when the person picked it: a row already ticked is cleared by that click.
        screen, box = self.picker()
        box.checked = True
        record, _ = self.act(screen, self.PICK, self.MEMBER)
        self.assertEqual((record["outcome"], box.calls[-1], box.clicked), ("match", "click", 1))
        # 'Check **X**' states one: a row already ticked is left as it is.
        screen, box = self.picker()
        box.checked = True
        record, _ = self.act(screen, dict(self.PICK, checked=[0]), self.MEMBER, state=True)
        self.assertEqual((record["outcome"], record["observed"], box.clicked), ("match", "already set", 0))

    def test_a_decorated_name_never_proposes_a_guide_edit(self) -> None:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        step = {"id": "9.9.1", "title": "One", "items": [self.PICK], "images": []}
        self.assertIsNone(r.proposed_edit(3, self.MEMBER, f"Select row {self.MEMBER}"))
        self.assertIsNone(r.proposed_edit(4, "Email", "Email information *"))
        self.assertIsNotNone(r.proposed_edit(3, self.MEMBER, "Khadgar"))           # a rename still proposes
        drift = run.Decision(kind="drift", name=f"Select row {self.MEMBER}", role="checkbox", severity="cosmetic")
        self.assertEqual(r.not_proposed(step, drift, self.MEMBER),
                         "the Portal's name only decorates the guide's label (a list row's check box)")
        self.assertIsNone(r.not_proposed(step, run.Decision(kind="drift", name="Khadgar", severity="cosmetic"),
                                         self.MEMBER))

    def test_the_summary_holds_back_an_older_edit_that_only_decorates_the_label(self) -> None:
        # A results.jsonl written before #244, reloaded on -Resume, proposes 'Select row X'.
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        old = r.new_record({"id": "9.9.1"}, "action", self.MEMBER)
        line = "4. Search for and select **Khadgar Archmage**"
        old.update(outcome="drift", severity="cosmetic", observed=f"Select row {self.MEMBER}",
                   proposedEdit={"line": 3, "old": line, "new": line.replace("**Khadgar", "**Select row Khadgar")})
        r.records.append(old)
        self.quietly(r.finish)
        summary = (r.run_dir / "summary.md").read_text(encoding="utf-8")
        self.assertIn("## proposed edits (0)\n- none", summary)
        self.assertIn(f"## not proposed (1)\n- step 9.9.1 action **{self.MEMBER}**: observed "
                      f"'Select row {self.MEMBER}': the Portal's name only decorates the guide's label "
                      "(a list row's check box)", summary)

    def test_a_replay_of_lab_1_1_finds_the_decorated_elements_and_reports_no_cosmetic_drift(self) -> None:
        # The four elements lab 1.1's replay of 2026-10-08 reported as cosmetic drift, on screens
        # like the ones the run saw, with the recording as committed: nobody is asked, nothing is
        # recorded, and the summary has no drift and no proposed edit.
        lab = Path(__file__).resolve().parent.parent / "recordings" / "lab-1.1.json"
        self.recording = json.loads(lab.read_text(encoding="utf-8"))
        (self.tmp / "rec.json").write_text(json.dumps(self.recording), encoding="utf-8")
        before = json.dumps(self.recording, sort_keys=True)
        for step_id, entry in self.recording["steps"].items():
            for label, decision in entry["labels"].items():
                self.assertIsNone(run.decoration_of(decision.get("name") or "", label), (step_id, label))
        guide = ["# Lab 1.1", "", "   - **Email**: `istormrage@illidari.com`",
                 "2. Search for and select **Malfurion Stormrage**", "4. Search for and select **Khadgar Archmage**",
                 "4. Search for and select **Chromie Timewalker**"]
        (self.tmp / "guide.md").write_text("\n".join(guide) + "\n", encoding="utf-8")
        steps = {"lab": "1.1", "guide": "guide.md", "steps": [
            {"id": step_id, "title": step_id, "portal": True, "items": [], "expected": None, "images": []}
            for step_id in ("1.1.5", "1.1.7", "1.1.8", "1.1.9")]}
        r = run.Runner(FakePage(), steps, self.recording, self.args(), ask=Answers())
        email = ScreenNode(tag="input")
        invite = Screen(("textbox", "Email information *", email), ("button", "information", ScreenNode(tag="button")),
                        ("button", "information", ScreenNode(tag="button")),
                        ("textbox", "Display name", ScreenNode(tag="input")),
                        ("textbox", "Invite redirect URL information *", ScreenNode(tag="input")))
        record, _ = self.act(invite, {"kind": "field", "label": "Email", "value": "x", "line": 3}, "Email",
                             value="istormrage@illidari.com", r=r)
        r.write(record)
        clicked = []
        for step_id, line, member, other in (("1.1.7", 4, "Malfurion Stormrage", "Illidan Stormrage"),
                                             ("1.1.8", 5, "Khadgar Archmage", "Chromie Timewalker"),
                                             ("1.1.9", 6, "Chromie Timewalker", "Khadgar Archmage")):
            box = ScreenNode()
            screen = Screen(("text", member, ScreenNode(interactive=False)), ("checkbox", f"Select row {member}", box),
                            ("text", other, ScreenNode(interactive=False)),
                            ("checkbox", f"Select row {other}", ScreenNode()),
                            ("button", "Group name information", ScreenNode(tag="button")),
                            ("checkbox", "Select row Azure Resource Manager", ScreenNode()))
            item = {"kind": "action", "labels": [member], "line": line}
            step = {"id": step_id, "title": step_id, "items": [item], "images": []}
            with mock.patch.object(run, "all_frames", lambda page, screen=screen: [screen]), \
                    mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                    mock.patch.object(run, "candidates_on_screen", return_value=self.listed(screen)):
                r.write(self.quietly(lambda: r.act_on_label(step, item, member)))
            clicked.append(box.clicked)
        self.assertEqual(([x["outcome"] for x in r.records], email.filled, clicked),
                         (["match"] * 4, ["istormrage@illidari.com"], [1, 1, 1]))
        self.assertEqual(r.ask.prompts, [])
        self.assertEqual(json.dumps(json.loads((self.tmp / "rec.json").read_text(encoding="utf-8")), sort_keys=True),
                         before)
        self.assertEqual(self.quietly(r.finish), 0)
        summary = (r.run_dir / "summary.md").read_text(encoding="utf-8")
        for section in ("blocking", "misleading", "cosmetic", "unknown", "proposed edits", "not proposed"):
            self.assertIn(f"## {section} (0)\n- none", summary)


class DisplayNameTests(RunnerTestCase):
    """A recording's views and result texts hold no display name seen in the run (#320): the list
    entries on screen and the signed-in account's. Fictional names only."""

    ENTRY = "Khadgar Archmage"

    def runner_seeing(self, *names: str, **overrides) -> run.Runner:
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(**overrides), ask=Answers("Khadgar Archmage"))
        patch = mock.patch.object(run, "entry_names_on_screen", lambda page: list(names))
        patch.start()
        self.addCleanup(patch.stop)
        return r

    def test_the_names_are_whole_words_above_the_minimum_length(self) -> None:
        r = self.runner_seeing(self.ENTRY, "Li", "Groups")
        self.assertTrue(r.holds_name("Welcome, khadgar archmage"))
        self.assertTrue(r.holds_name("Khadgar%20Archmage".replace("%20", " ")))
        self.assertFalse(r.holds_name("Khadgar Archmages"))      # not a whole word
        self.assertFalse(r.holds_name("Li"))                     # entry name too short
        self.assertFalse(r.holds_name("Archmage"))               # only part of the name
        self.assertFalse(r.holds_name(None))

    def test_the_signed_in_account_name_counts_without_being_on_screen(self) -> None:
        r = self.runner_seeing(account_name=["Jaina Proudmoore"])
        self.assertTrue(r.holds_name("Signed in as Jaina Proudmoore"))
        self.assertFalse(r.holds_name("Jaina"))

    def test_a_name_seen_earlier_still_counts_once_it_left_the_screen(self) -> None:
        shown = [self.ENTRY]
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        with mock.patch.object(run, "entry_names_on_screen", lambda page: list(shown)):
            r.learn_names()
            shown.clear()
            self.assertTrue(r.holds_name(f"Profile of {self.ENTRY}"))

    def test_a_screen_that_cannot_be_read_keeps_the_names_known(self) -> None:
        r = self.runner_seeing(self.ENTRY)
        r.learn_names()
        with mock.patch.object(run, "entry_names_on_screen", side_effect=run.PlaywrightError("gone")):
            self.assertTrue(r.holds_name(self.ENTRY))

    def test_a_result_text_with_a_name_is_asked_again_and_never_stored(self) -> None:
        r = self.runner_seeing(self.ENTRY)
        r.ask = Answers(f"{self.ENTRY} created", "Group created")
        entry = r.step_entry({"id": "9.9.1"})
        out = io.StringIO()
        with mock.patch.object(run, "text_on_screen", lambda page, text: True), redirect_stdout(out):
            r.check_result({"id": "9.9.1", "expected": "x"}, entry)
        self.assertEqual(len(r.ask.prompts), 2)
        self.assertEqual(out.getvalue().count("holds a display name seen in this run"), 1)
        self.assertEqual(entry["result"], {"text": "Group created"})
        self.assertNotIn("Khadgar", (self.tmp / "rec.json").read_text(encoding="utf-8"))

    def test_a_check_text_from_the_guide_is_kept_though_it_holds_a_seen_name(self) -> None:
        # #654: 'Microsoft.Sql' at step 2.2.21, with a seen name 'Microsoft'.
        r = self.runner_seeing("Microsoft")
        r.ask = Answers("Microsoft.Sql")
        entry = r.step_entry({"id": "9.9.1"})
        with mock.patch.object(run, "text_on_screen", lambda page, text: True), redirect_stdout(io.StringIO()):
            r.check_result({"id": "9.9.1", "expected": "Microsoft.Sql; Microsoft.Storage"}, entry)
        self.assertEqual((len(r.ask.prompts), entry["result"]), (1, {"text": "Microsoft.Sql"}))

    def test_a_refused_text_names_its_own_words_that_match(self) -> None:
        r = self.runner_seeing(self.ENTRY)
        r.ask = Answers(f"{self.ENTRY} created", "")
        out = io.StringIO()
        with mock.patch.object(run, "text_on_screen", lambda page, text: True), redirect_stdout(out):
            r.check_result({"id": "9.9.1", "expected": "x"}, r.step_entry({"id": "9.9.1"}))
        self.assertIn(f"its words '{self.ENTRY.casefold()}'", out.getvalue())

    def test_a_view_with_a_name_is_recorded_as_none_and_says_why(self) -> None:
        r = self.runner_seeing(self.ENTRY)
        r.page.url = address("Microsoft_AAD_UsersAndTenants/UserProfileMenuBlade/~/overview/name/Khadgar%20Archmage")
        out = io.StringIO()
        with redirect_stdout(out):
            r.record_view({"id": "9.9.1"})
        self.assertIsNone(self.recording["steps"]["9.9.1"]["viewUrl"])
        self.assertIn("holds a display name", out.getvalue())
        self.assertNotIn("Khadgar", (self.tmp / "rec.json").read_text(encoding="utf-8"))

    def test_a_view_without_a_name_is_recorded(self) -> None:
        r = self.runner_seeing(self.ENTRY)
        r.page.url = address(USERS)
        self.quietly(lambda: r.record_view({"id": "9.9.1"}))
        self.assertEqual(self.recording["steps"]["9.9.1"]["viewUrl"],
                         f"https://portal.azure.com/#{USERS}")


class PickerRowTests(RunnerTestCase):
    """A policy picker's row names its policy in a cell and holds a radio named 'Select' (1.3.5,
    1.3.9; #342): that radio is the element the guide's 'select **X**' names (find_row_control),
    a match with nobody asked, nothing recorded and no guide edit."""

    PICK = {"kind": "action", "labels": ["Allowed locations"], "line": 3}

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text("# Lab\n\n3. Select **Allowed locations**\n", encoding="utf-8")

    @staticmethod
    def radio(checked: bool = False) -> ScreenNode:
        return ScreenNode(attrs={"role": "radio"}, tag="input", checked=checked, tree='- radio "Select"')

    @staticmethod
    def box(name: str = "Select") -> ScreenNode:
        return ScreenNode(attrs={"role": "checkbox"}, tag="input", tree=f'- checkbox "{name}"')

    @staticmethod
    def row(name: str, *controls: tuple[str, ScreenNode], cell: str = "gridcell") -> tuple[str, str, ScreenNode]:
        parts = [(role, "Select", node) for role, node in controls] + [(cell, name, ScreenNode(interactive=False))]
        return "row", f"Select {name} 1.1.0 General BuiltIn", ScreenNode(children=Screen(*parts))

    HEADER = ("row", "Name Version Category Type",
              ScreenNode(children=Screen(("columnheader", "Name", ScreenNode()), ("columnheader", "Version", ScreenNode()))))

    @staticmethod
    def find(screen: Screen, label: str = "Allowed locations"):
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            return run.find_exact(FakePage(), label)

    def act(self, screen: Screen, state=None):
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        step = {"id": "9.9.1", "title": "One", "items": [self.PICK], "images": []}
        listed = [run.Candidate(role, name) for role, name, _ in screen.everything() if name]
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=listed):
            record = self.quietly(lambda: r.act_on_label(step, self.PICK, "Allowed locations", state=state))
        return record, r

    def test_a_picker_row_is_selected_by_its_select_radio(self) -> None:
        radio = self.radio()
        screen = Screen(self.HEADER, self.row("Require a tag on resource groups", ("radio", ScreenNode())),
                        self.row("Allowed locations", ("radio", radio)))
        self.assertIs(self.find(screen), radio)
        record, r = self.act(screen)
        self.assertEqual((record["outcome"], record["severity"], record.get("proposedEdit")), ("match", None, None))
        self.assertEqual((r.ask.prompts, self.recording["steps"]["9.9.1"]["labels"]), ([], {}))
        self.assertTrue(radio.checked)

    def test_the_row_named_exactly_wins_among_three(self) -> None:
        radio = self.radio()
        screen = Screen(self.HEADER,
                        self.row("Azure Cosmos DB allowed locations", ("radio", ScreenNode())),
                        self.row("Allowed locations", ("radio", radio)),
                        self.row("Allowed locations for resource groups", ("radio", ScreenNode())))
        self.assertIs(self.find(screen), radio)

    def test_a_cell_role_row_counts_as_well(self) -> None:
        radio = self.radio()
        self.assertIs(self.find(Screen(self.row("Allowed locations", ("radio", radio), cell="cell"))), radio)

    def test_two_rows_of_that_exact_name_are_ambiguous(self) -> None:
        screen = Screen(self.row("Allowed locations", ("radio", self.radio())),
                        self.row("Allowed locations", ("radio", self.radio())))
        with self.assertRaises(run.Ambiguous):
            self.find(screen)

    def test_a_row_already_selected_is_already_set(self) -> None:
        radio = self.radio(checked=True)
        record, _ = self.act(Screen(self.row("Allowed locations", ("radio", radio))))
        self.assertEqual((record["outcome"], record["observed"], radio.clicked), ("match", "already set", 0))

    def test_a_check_box_row_is_ticked_never_cleared(self) -> None:
        box = self.box()
        box.checked = True
        record, _ = self.act(Screen(self.row("Allowed locations", ("checkbox", box))))
        self.assertEqual((record["outcome"], record["observed"], box.checked, box.clicked), ("match", "already set", True, 0))
        box = self.box()
        record, _ = self.act(Screen(self.row("Allowed locations", ("checkbox", box))))
        self.assertEqual((record["outcome"], box.checked), ("match", True))

    def test_a_check_box_that_only_decorates_the_label_is_no_row_control(self) -> None:
        screen = Screen(self.row("Allowed locations", ("checkbox", self.box("Allowed locations *"))))
        self.assertIsNone(self.find(screen))

    def test_a_row_without_one_selection_control_is_not_found(self) -> None:
        # A row with no control at all is a list entry, clicked by its name cell (EntryCellTests, #745).
        for controls in ((("radio", self.radio()), ("radio", self.radio())),
                         (("checkbox", self.box()), ("checkbox", self.box()))):
            with self.subTest(controls=len(controls)):
                self.assertIsNone(self.find(Screen(self.row("Allowed locations", *controls))))

    def test_the_header_row_is_no_row(self) -> None:
        header = ("row", "Allowed locations",
                  ScreenNode(children=Screen(("columnheader", "Allowed locations", ScreenNode()),
                                             ("gridcell", "Allowed locations", ScreenNode()),
                                             ("radio", "Select", self.radio()))))
        self.assertIsNone(self.find(Screen(header)))

    def test_a_hidden_row_is_no_row(self) -> None:
        hidden = self.row("Allowed locations", ("radio", self.radio()))
        hidden[2].shown = False
        self.assertIsNone(self.find(Screen(hidden)))

    def test_the_plain_name_still_wins_over_a_row(self) -> None:
        link = ScreenNode()
        screen = Screen(("link", "Allowed locations", link), self.row("Allowed locations", ("radio", self.radio())))
        self.assertIs(self.find(screen), link)


class EntryCellTests(RunnerTestCase):
    """A list entry with no control in it (the Add role assignment blade's role grid, the Select
    members pane's user grid) is selected by a click on its name cell (find_entry_cell, #745)."""

    PICK = {"kind": "action", "labels": ["Owner"], "line": 3}
    HEADER = PickerRowTests.HEADER

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text("# Lab\n\n3. Click **Owner**\n", encoding="utf-8")

    @staticmethod
    def cell(selected: bool = False) -> ScreenNode:
        return ScreenNode(interactive=False, attrs={"aria-selected": "true"} if selected else {})

    @classmethod
    def row(cls, name: str, cell: ScreenNode | None = None, *extra: tuple[str, str, ScreenNode]) -> tuple[str, str, ScreenNode]:
        parts = [("gridcell", name, cell or cls.cell()), ("gridcell", "Grants full access", ScreenNode(interactive=False)),
                 *extra]
        return "row", f"{name} Grants full access", ScreenNode(children=Screen(*parts))

    @staticmethod
    def find(screen: Screen, label: str = "Owner"):
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            return run.find_exact(FakePage(), label)

    def act(self, screen: Screen):
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        step = {"id": "9.9.1", "title": "One", "items": [self.PICK], "images": []}
        listed = [run.Candidate(role, name) for role, name, _ in screen.everything() if name]
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=listed):
            record = self.quietly(lambda: r.act_on_label(step, self.PICK, "Owner"))
        return record, r

    def test_the_name_cell_of_the_row_is_the_guides_element_and_is_clicked(self) -> None:
        cell = self.cell()
        screen = Screen(self.HEADER, self.row("Contributor"), self.row("Owner", cell))
        self.assertIs(self.find(screen), cell)
        self.assertTrue(getattr(cell, run.ENTRY_CELL_MARK, False))
        record, r = self.act(screen)
        self.assertEqual((record["outcome"], record["severity"], record.get("proposedEdit")), ("match", None, None))
        self.assertEqual((r.ask.prompts, cell.clicked), ([], 1))

    def test_only_the_whole_name_is_the_cell(self) -> None:
        screen = Screen(self.HEADER, self.row("Owner Access Reviewer"), self.row("Co-Owner"))
        self.assertIsNone(self.find(screen))

    def test_a_row_that_was_already_selected_is_not_clicked_again(self) -> None:
        cell = self.cell(selected=True)
        record, _ = self.act(Screen(self.HEADER, self.row("Owner", cell)))
        self.assertEqual((record["outcome"], record["observed"]), ("match", run.ALREADY_SET))
        self.assertEqual(cell.clicked, 0)

    def test_two_rows_of_that_name_are_ambiguous(self) -> None:
        with self.assertRaises(run.Ambiguous):
            self.find(Screen(self.row("Owner"), self.row("Owner")))

    def test_the_header_row_is_no_entry(self) -> None:
        self.assertIsNone(self.find(Screen(self.HEADER), "Name"))

    def test_a_row_with_a_radio_or_check_box_is_the_pickers_and_not_this_ones(self) -> None:
        radio = ("radio", "Select", ScreenNode(attrs={"role": "radio"}, tree='- radio "Select"'))
        picked = PickerRowTests.row("Owner", ("radio", radio[2]))
        self.assertIs(self.find(Screen(picked)), radio[2])
        two = PickerRowTests.row("Owner", ("radio", ScreenNode()), ("radio", ScreenNode()))
        self.assertIsNone(self.find(Screen(two)))

    @classmethod
    def entry(cls, title: str, subtitle: str, cell: ScreenNode | None = None) -> tuple[str, str, ScreenNode]:
        """A members pane row: the name cell runs its two lines together as its accessible name."""
        cell = cell or cls.cell()
        cell.text = f"{title}\n{subtitle}"
        return cls.row(f"{title} {subtitle}", cell)

    def test_a_user_group_or_guest_is_found_by_the_first_line_of_its_name_cell(self) -> None:
        for title, subtitle, label in (("Malfurion Stormrage", "malfurion@example.test", "Malfurion Stormrage"),
                                       ("SkyCraft-Developers", "Development team for SkyCraft deployment",
                                        "SkyCraft-Developers"),
                                       ("Illidan Stormrage(Guest)", "illidan_example.test#EXT#@t.example.test",
                                        "Illidan Stormrage")):
            with self.subTest(label=label):
                cell = self.cell()
                self.assertIs(self.find(Screen(self.HEADER, self.entry(title, subtitle, cell)), label), cell)

    def test_a_cell_that_only_starts_with_the_name_is_another_entry(self) -> None:
        for title in ("Malfurion Stormrage the Elder", "Malfurion"):
            with self.subTest(title=title):
                screen = Screen(self.HEADER, self.entry(title, "malfurion@example.test"))
                self.assertIsNone(self.find(screen, "Malfurion Stormrage"))
        self.assertIsNone(self.find(Screen(self.HEADER, self.entry("Owner Access Reviewer", "reviews")), "Owner"))

    @classmethod
    def result_row(cls, name: str, text: str, cell: ScreenNode | None = None) -> tuple[str, str, ScreenNode]:
        """The Check access pane's 'Search results' row (1.2.10): named by the display name, one cell
        that names itself by its whole text (guid, initials, display name, address)."""
        return "row", name, ScreenNode(children=Screen(("gridcell", text, cell or cls.cell())))

    def test_a_row_named_by_the_display_name_is_clicked_by_its_only_cell(self) -> None:
        cell = self.cell()
        grid = ("grid", "Search results", ScreenNode(children=Screen(
            self.result_row("Khadgar Archmage", "1b4e KA Khadgar Archmage khadgar@example.test", cell))))
        screen = Screen(("radio", "User, group, or service principal", ScreenNode()),
                        ("textbox", "Search by name or email address", ScreenNode()), grid)
        self.assertIs(self.find(screen, "Khadgar Archmage"), cell)
        self.assertTrue(getattr(cell, run.ENTRY_CELL_MARK, False))

    def test_another_display_name_or_an_address_only_is_not_the_row(self) -> None:
        for name, text in (("Khadgar Archmage2", "1b4e KA Khadgar Archmage2 k2@example.test"),
                           ("Khadgar Archmage Jr", "1b4e KJ Khadgar Archmage Jr kj@example.test"),
                           ("Someone Else", "1b4e SE Someone Else khadgar.archmage@example.test")):
            with self.subTest(name=name):
                self.assertIsNone(self.find(Screen(self.result_row(name, text)), "Khadgar Archmage"))

    def test_two_rows_named_alike_in_the_results_are_ambiguous(self) -> None:
        with self.assertRaises(run.Ambiguous):
            self.find(Screen(self.result_row("Khadgar Archmage", "a"), self.result_row("Khadgar Archmage", "b")),
                      "Khadgar Archmage")

    def test_a_results_row_with_no_cell_is_clicked_itself(self) -> None:
        row = ScreenNode()
        self.assertIs(self.find(Screen(("row", "Khadgar Archmage", row)), "Khadgar Archmage"), row)

    def test_the_plain_name_wins_over_the_name_with_an_address(self) -> None:
        plain = self.cell()
        screen = Screen(self.entry("Owner", "owner@example.test"), self.row("Owner", plain))
        self.assertIs(self.find(screen), plain)

    def test_two_users_of_that_name_are_ambiguous(self) -> None:
        with self.assertRaises(run.Ambiguous):
            self.find(Screen(self.entry("Owner", "a@example.test"), self.entry("Owner", "b@example.test")))


class OnlyIfTests(RunnerTestCase):
    """An item under 'Only if the wizard shows an Assignment type tab:' (parse.py's "onlyIf", #745) is
    performed only when that tab is on screen; Entra ID Free has none, and that is no drift."""

    GATE = {"tab": "Assignment type"}
    FIELDS = [{"kind": "field", "label": "Assignment type", "value": "Active", "line": 4, "onlyIf": GATE},
              {"kind": "field", "label": "Assignment duration", "value": "Permanent", "line": 5, "onlyIf": GATE}]

    @staticmethod
    def tabs(*names: str) -> Screen:
        return Screen(*[("tab", name, ScreenNode()) for name in names])

    def go(self, screen: Screen, items=None):
        step = {"id": "9.9.1", "title": "One", "expected": None, "images": [], "items": items or self.FIELDS}
        r = run.Runner(FakePage(), {**STEPS, "steps": [step]}, self.recording, self.args(), ask=Answers())

        def typed(step, item, label, *args, **kwargs) -> dict:
            return {**r.new_record(step, item["kind"], label), "outcome": "match", "observed": "typed"}
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.Runner, "act_on_label", side_effect=typed) as act, \
                mock.patch.object(run.Runner, "check_result"):
            self.quietly(lambda: r.run_step(step))
        return r, act

    def test_no_such_tab_skips_each_item_with_the_reason_and_asks_nobody(self) -> None:
        r, act = self.go(self.tabs("Role", "Members", "Conditions", "Review + assign"))
        act.assert_not_called()
        self.assertEqual([(x["label"], x["outcome"], x["category"]) for x in r.records if x["label"]],
                         [("Assignment type", "skipped", run.CONDITIONAL_SKIP),
                          ("Assignment duration", "skipped", run.CONDITIONAL_SKIP)])
        self.assertIn("not present in this tenant", r.records[0]["observed"])
        self.assertEqual(r.ask.prompts, [])

    def test_the_tab_on_screen_gives_the_items_as_today(self) -> None:
        r, act = self.go(self.tabs("Role", "Members", "Assignment type", "Review + assign"))
        self.assertEqual([c.args[2] for c in act.call_args_list], ["Assignment type", "Assignment duration"])
        self.assertEqual({x["outcome"] for x in r.records if x["label"]}, {"match"})

    def test_a_tab_that_only_starts_with_the_name_is_the_tab(self) -> None:
        _, act = self.go(self.tabs("Role", "Members", "Assignment type (preview)"))
        self.assertEqual(act.call_count, 2)

    def test_a_blade_without_a_tab_strip_yet_is_no_evidence(self) -> None:
        for screen in (Screen(), self.tabs("Members")):
            with self.subTest(tabs=screen.entries):
                _, act = self.go(screen)
                self.assertEqual(act.call_count, 2)

    def test_a_missing_label_of_an_unconditional_item_is_never_skipped(self) -> None:
        plain = [{k: v for k, v in item.items() if k != "onlyIf"} for item in self.FIELDS]
        r, act = self.go(self.tabs("Role", "Members", "Conditions", "Review + assign"), plain)
        self.assertEqual(act.call_count, 2)
        self.assertNotIn("skipped", {x["outcome"] for x in r.records})

    def test_an_item_after_the_conditional_ones_is_performed(self) -> None:
        after = {"kind": "action", "labels": ["Review + assign"], "line": 7}
        r, act = self.go(self.tabs("Role", "Members", "Review + assign"), self.FIELDS + [after])
        self.assertEqual([x["outcome"] for x in r.records if x["label"]], ["skipped", "skipped", "match"])
        self.assertEqual(act.call_args_list[-1].args[2], "Review + assign")


class OnlyIfListedTests(RunnerTestCase):
    """'Only if `dev-assets` is not in the containers list: click **+ Add container**. ... go on to
    item 6' (parse.py's "onlyIf" with "absent", #745): the items it governs are skipped when the
    resource is listed on the blade, and performed as today when it is not."""

    GATE = {"absent": "dev-assets", "lead": 3}
    ITEMS = [{"kind": "action", "labels": ["+ Add container"], "line": 3, "onlyIf": GATE},
             {"kind": "field", "label": "Name", "value": "dev-assets", "line": 5, "onlyIf": GATE},
             {"kind": "action", "labels": ["Create"], "line": 7, "onlyIf": GATE},
             {"kind": "action", "labels": ["...", "Access policy"], "row": "dev-assets", "line": 8}]

    def go(self, screen: Screen, after_first=None):
        step = {"id": "9.9.1", "title": "One", "expected": None, "images": [], "items": self.ITEMS}
        r = run.Runner(FakePage(), {**STEPS, "steps": [step]}, self.recording, self.args(), ask=Answers())

        def typed(step, item, label, *args, **kwargs) -> dict:
            if after_first and label == "+ Add container":
                after_first()        # the pane the click opens covers the list
            return {**r.new_record(step, item["kind"], label), "outcome": "match", "observed": "typed"}
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.Runner, "act_on_label", side_effect=typed) as act, \
                mock.patch.object(run.Runner, "check_result"):
            self.quietly(lambda: r.run_step(step))
        return r, act

    def test_a_listed_container_skips_the_governed_items_and_not_the_one_after_them(self) -> None:
        for role in ("button", "link", "rowheader", "gridcell"):
            with self.subTest(role=role):
                r, act = self.go(Screen((role, "dev-assets", ScreenNode())))
                self.assertEqual([(x["label"], x["outcome"]) for x in r.records if x["label"]],
                                 [("+ Add container", "skipped"), ("Name", "skipped"), ("Create", "skipped"),
                                  ("...", "match"), ("Access policy", "match")])
                self.assertEqual([c.args[2] for c in act.call_args_list], ["...", "Access policy"])
                self.assertEqual((r.records[0]["category"], r.ask.prompts), (run.CONDITIONAL_SKIP, []))
                self.assertIn("resource already exists", r.records[0]["observed"])

    def test_a_container_that_is_not_listed_gives_the_items_as_today(self) -> None:
        r, act = self.go(Screen(("button", "$logs", ScreenNode())))
        self.assertEqual([c.args[2] for c in act.call_args_list], ["+ Add container", "Name", "Create", "...", "Access policy"])
        self.assertNotIn("skipped", {x["outcome"] for x in r.records})

    def test_the_decision_is_taken_at_the_lead_before_its_click_opens_the_pane(self) -> None:
        screen = Screen()
        r, act = self.go(screen, after_first=lambda: screen.add(("button", "dev-assets", ScreenNode())))
        self.assertEqual(len(act.call_args_list), 5)      # not listed at the lead: Name and Create go on

    def test_the_name_of_a_row_that_only_contains_the_name_is_not_the_container(self) -> None:
        r, act = self.go(Screen(("button", "dev-assets-2", ScreenNode())))
        self.assertEqual(act.call_count, 5)


class TextLabelTests(RunnerTestCase):
    """A field whose label is plain text beside it, not its accessible name (1.3.7's unnamed
    combo boxes under 'Category', 'Sub-category', 'Impact level'; 1.3.15's 'Name' above a text
    box named by its placeholder; #342): find_by_text_label, the guide's element, nothing recorded."""

    @staticmethod
    def label(text: str, control: ScreenNode | None) -> tuple[str, str, ScreenNode]:
        return "text", text, ScreenNode(interactive=False, next_control=control)

    @staticmethod
    def combo() -> ScreenNode:
        return ScreenNode(attrs={"role": "combobox"}, tag="div")

    def advisor(self) -> tuple[Screen, list[ScreenNode]]:
        """Run B's Create Advisor Alerts iframe: three combo boxes without a name; their labels
        are the text before each (Step-1.3.7.png)."""
        boxes = [self.combo() for _ in range(3)]
        screen = Screen(("radiogroup", "Configured by", ScreenNode()),
                        self.label("Category", boxes[0]), ("combobox", "", boxes[0]),
                        self.label("Sub-category", boxes[1]), ("combobox", "", boxes[1]),
                        self.label("Impact level", boxes[2]), ("combobox", "", boxes[2]))
        return screen, boxes

    @staticmethod
    def find(screen: Screen, label: str, field: bool = True, **kwargs):
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            return run.find_exact(FakePage(), label, field=field, **kwargs)

    def test_category_is_the_unnamed_combobox_after_its_text(self) -> None:
        screen, boxes = self.advisor()
        for text, box in zip(("Category", "Sub-category", "Impact level"), boxes):
            with self.subTest(label=text):
                self.assertIs(self.find(screen, text), box)

    def test_a_label_with_an_info_icon_and_its_tooltip_still_names_the_control(self) -> None:
        # Create Advisor Alerts (#672): the label holds the icon's glyph and its hidden tooltip text.
        box = self.combo()
        screen = Screen(self.label("Select existing resource groupAlerts will be saved", box),
                        ("combobox", "Resource group", box), ("combobox", "Resource group", self.combo()))
        self.assertIs(self.find(screen, "Select existing resource group"), box)
        self.assertIsNone(self.find(Screen(self.label("Select existing resource groups", box)),
                                    "Select existing resource group"))

    def test_name_is_the_textbox_named_by_its_placeholder(self) -> None:
        # blade-1.3.16: textbox "Enter a unique name" under the text "Name"
        box = ScreenNode(attrs={"role": "textbox"}, tag="input")
        screen = Screen(self.label("Name", box), ("textbox", "Enter a unique name", box))
        self.assertIs(self.find(screen, "Name"), box)

    def test_text_with_other_text_before_the_control_is_no_label(self) -> None:
        screen = Screen(self.label("Category", None), ("text", "Choose carefully", ScreenNode(interactive=False)),
                        ("combobox", "", self.combo()))
        self.assertIsNone(self.find(screen, "Category"))

    def test_a_text_label_on_screen_twice_is_ambiguous(self) -> None:
        first, second = self.combo(), self.combo()
        screen = Screen(self.label("Category", first), ("combobox", "", first),
                        self.label("Category", second), ("combobox", "", second))
        with self.assertRaises(run.Ambiguous):
            self.find(screen, "Category")

    def test_a_field_named_by_its_accessible_name_still_wins(self) -> None:
        named, other = ScreenNode(attrs={"role": "textbox"}, tag="input"), self.combo()
        screen = Screen(self.label("Name", other), ("textbox", "Name", named))
        self.assertIs(self.find(screen, "Name"), named)

    def test_it_counts_only_once_the_decorated_names_may(self) -> None:
        screen, _ = self.advisor()
        self.assertIsNone(self.find(screen, "Category", decorated=False))

    def test_interactive_text_is_no_label(self) -> None:
        screen = Screen(("text", "Category", ScreenNode(interactive=True, next_control=self.combo())))
        self.assertIsNone(self.find(screen, "Category"))

    def test_the_newest_blade_wins_among_equal_labels(self) -> None:
        old, new = self.combo(), self.combo()
        old.blade, new.blade = ("Earlier", 0.0), ("Newest", 500.0)
        screen = Screen(self.label("Category", old), ("combobox", "", old),
                        self.label("Category", new), ("combobox", "", new))
        self.assertIs(self.find(screen, "Category"), new)

    def test_an_action_uses_it_only_for_a_control_that_opens_a_list(self) -> None:
        box, button = self.combo(), ScreenNode(attrs={"role": "button"}, tag="button")
        self.assertIs(self.find(Screen(self.label("Category", box), ("combobox", "", box)), "Category", field=False), box)
        self.assertIsNone(self.find(Screen(self.label("Category", button), ("button", "", button)), "Category", field=False))
        listbox = ScreenNode(attrs={"role": "button", "aria-haspopup": "listbox"}, tag="button")
        self.assertIs(self.find(Screen(self.label("Category", listbox), ("button", "", listbox)), "Category", field=False), listbox)

    FIELD = {"kind": "field", "label": "Name", "value": "budget", "line": 4}

    def test_a_form_whose_first_field_is_found_by_its_text_is_open(self) -> None:
        (self.tmp / "guide.md").write_text("# Lab\n", encoding="utf-8")
        box = ScreenNode(attrs={"role": "textbox"}, tag="input")
        screen = Screen(self.label("Name", box), ("textbox", "Enter a unique name", box))
        r = run.Runner(page_on(f"view/{USERS}"), STEPS, self.recording, self.args(), ask=Answers())
        step = {"id": "9.9.1", "title": "One", "items": [self.FIELD], "images": []}
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]):
            record = self.quietly(lambda: r.act_on_label(step, self.FIELD, "Name", "budget", form_start=True))
        self.assertEqual((record["outcome"], box.filled, r.ask.prompts, r.records, self.recording["steps"]["9.9.1"]["labels"]),
                         ("match", ["budget"], [], [], {}))


class ReopenedListTests(RunnerTestCase):
    """The picks a guide lists after 'Open the VIEW menu and explore: A, B, C' (#714, 1.3.18): the
    list closes after each pick, so each following item opens it again."""

    NAMES = ("Cost by resource", "Cost by service", "Daily costs")

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text("# Lab\n", encoding="utf-8")
        POPUP_RECORD.update(popups=None, made=0)
        self.screen = Screen()
        self.picked: list[str] = []
        self.options = {name: ScreenNode(on_click=lambda name=name: self.pick(name)) for name in self.NAMES}
        self.view = ScreenNode(attrs={"role": "combobox"}, tag="div", on_click=self.open_list)
        self.screen.add(("combobox", "VIEW", self.view))
        self.runner = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())

    def open_list(self) -> None:
        self.screen.add(*(("option", name, node) for name, node in self.options.items()))

    def pick(self, name: str) -> None:
        self.picked.append(name)
        self.screen.entries = [e for e in self.screen.entries if e[0] != "option"]     # the list closes

    def go(self, label: str, line: int) -> dict:
        item = {"kind": "action", "labels": [label], "line": line}
        step = {"id": "9.9.1", "title": "One", "items": [item], "images": []}
        r = self.runner
        with mock.patch.object(run, "all_frames", lambda page: [self.screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]):
            record = self.quietly(lambda: r.act_on_label(step, item, label))
            self.quietly(r.close_list)
        return record

    def test_each_pick_opens_the_list_again(self) -> None:
        records = [self.go("VIEW", 4)] + [self.go(name, 5 + i) for i, name in enumerate(self.NAMES)]
        self.assertEqual([r["outcome"] for r in records], ["match"] * 4)
        self.assertEqual(self.picked, list(self.NAMES))

    def test_an_open_list_is_not_clicked_shut(self) -> None:
        self.go("VIEW", 4)
        self.go(self.NAMES[0], 5)
        self.assertEqual(self.view.clicked, 1)      # only the item that opened it: the first pick found it open
        self.go(self.NAMES[1], 6)
        self.assertEqual(self.view.clicked, 2)      # closed by the first pick: opened again for the second

    def test_a_label_the_list_does_not_hold_closes_it_and_ends_the_picks(self) -> None:
        self.go("VIEW", 4)
        self.go(self.NAMES[0], 5)
        record = self.go("Last 30 days", 8)
        self.assertEqual(record["outcome"], "unknown")                 # on no screen: the usual lookup failed
        self.assertEqual((self.view.pressed, self.runner.listed), (["Escape"], None))
        self.assertEqual(self.view.clicked, 2)                          # one click to look, none afterwards


class DateRangeButtonTests(RunnerTestCase):
    """'Click the date range button (it shows the current period) and, under Relative dates, click
    Last 30 days' (#716, 1.3.18): the button has no label, so the runner opens it first."""

    ITEM = {"kind": "action", "labels": ["Last 30 days"], "within": "Relative dates", "opens": "date range", "line": 9}

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text("# Lab\n", encoding="utf-8")
        POPUP_RECORD.update(popups=None, made=0)

    def act(self, screen: Screen):
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        step = {"id": "9.9.1", "title": "One", "items": [self.ITEM], "images": []}
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]):
            return self.quietly(lambda: r.act_on_label(step, self.ITEM, "Last 30 days"))

    def test_the_button_that_shows_a_period_is_opened_first(self) -> None:
        for shown in ("Dec 2026 ", "Sep-Nov 2026 ", "Nov 11-Dec 10 "):    # the Portal's name ends in an icon glyph
            with self.subTest(shown=shown):
                screen, last = Screen(), ScreenNode()
                # The picker's options are named with their period: 'Last 30 days Nov 11-Dec 10'.
                button = ScreenNode(tag="button", on_click=lambda: screen.add(
                    ("option", "Last 7 days Dec 4-10", ScreenNode()), ("option", "Last 30 days Nov 11-Dec 10", last)))
                screen.add(("button", shown, button), ("button", "Add filter", ScreenNode(tag="button")))
                record = self.act(screen)
                self.assertEqual((record["outcome"], button.clicked, last.clicked), ("match", 1, 1))

    def test_without_such_a_button_nothing_is_clicked_and_the_label_is_looked_for_as_before(self) -> None:
        screen, other = Screen(), ScreenNode(tag="button")
        screen.add(("button", "Add filter", other))
        record = self.act(screen)
        self.assertEqual((record["outcome"], other.clicked), ("unknown", 0))


class ApplyFilterTests(RunnerTestCase):
    """The rest of 1.3.18's 'Add filter' items (#718): the tag name, the value ticked, and the check
    mark (no name in the accessibility tree) that applies the filter. The Portal opens each list on
    its own once the choice before it is made."""

    ITEM = {"kind": "action", "labels": ["Add filter", "Tag"], "filter": {"name": "project", "value": "skycraft"},
            "line": 11}

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text("# Lab\n", encoding="utf-8")
        POPUP_RECORD.update(popups=None, made=0)

    def apply(self, screen: Screen, item: dict | None = None):
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        item = item or self.ITEM
        step = {"id": "9.9.1", "title": "One", "items": [item], "images": []}
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]):
            return self.quietly(lambda: r.apply_filter(step, item))

    @staticmethod
    def filter_screen(opened: str = "true"):
        """The tag name list (open as the Portal leaves it, or closed), the value list that follows
        a pick, and the check mark that goes once clicked. Returns the screen and the nodes."""
        screen, nodes = Screen(), {}
        nodes["project"] = ScreenNode(tag="div")
        nodes["skycraft"] = ScreenNode(tag="div")
        nodes["name"] = ScreenNode(attrs={"role": "combobox", "aria-expanded": opened}, tag="div")
        nodes["value"] = ScreenNode(attrs={"role": "combobox", "aria-expanded": "true"}, tag="div")
        nodes["check"] = ScreenNode(tag="div")
        nodes["check"].on_click = lambda: screen.entries.remove(
            next(e for e in screen.entries if e[2] is nodes["check"]))
        nodes["project"].on_click = lambda: screen.add(
            ("combobox", "Select a filter value", nodes["value"]), ("option", "skycraft", nodes["skycraft"]),
            ("button", "Select filter", nodes["check"]))
        nodes["name"].on_click = lambda: screen.add(("option", "project", nodes["project"]))
        screen.add(("combobox", "Selection", nodes["name"]))
        if opened == "true":
            screen.add(("option", "project", nodes["project"]))
        return screen, nodes

    def test_the_tag_name_and_the_value_are_picked_and_the_check_mark_applies_the_filter(self) -> None:
        screen, nodes = self.filter_screen()
        record = self.apply(screen)
        self.assertEqual((record["outcome"], record["observed"]), ("match", "applied"))
        self.assertEqual((nodes["project"].clicked, nodes["skycraft"].clicked, nodes["check"].clicked), (1, 1, 1))

    def test_a_list_the_portal_opened_is_not_clicked_shut(self) -> None:
        screen, nodes = self.filter_screen("true")
        self.apply(screen)
        self.assertEqual(nodes["name"].clicked, 0)

    def test_a_list_that_is_closed_is_clicked_open(self) -> None:
        screen, nodes = self.filter_screen("false")
        record = self.apply(screen)
        self.assertEqual((record["outcome"], nodes["name"].clicked), ("match", 1))

    def test_a_filter_without_a_tag_name_picks_only_the_value(self) -> None:
        screen, nodes = self.filter_screen()
        screen.entries.clear()
        screen.add(("combobox", "Select a filter value", nodes["value"]), ("option", "skycraft", nodes["skycraft"]),
                   ("button", "Select filter", nodes["check"]))
        record = self.apply(screen, {**self.ITEM, "filter": {"value": "skycraft"}})
        self.assertEqual((record["outcome"], nodes["skycraft"].clicked, nodes["check"].clicked), ("match", 1, 1))

    def test_without_the_check_mark_the_filter_is_not_applied(self) -> None:
        screen, nodes = self.filter_screen()
        screen.entries.clear()
        screen.add(("combobox", "Select a filter value", nodes["value"]), ("option", "skycraft", nodes["skycraft"]))
        record = self.apply(screen, {**self.ITEM, "filter": {"value": "skycraft"}})
        self.assertEqual(record["outcome"], "unknown")


class ListOptionTests(RunnerTestCase):
    """A list option picked by its name (#342): the roles option and treeitem, a region prefix
    ('(Europe) Sweden Central'), a filter box, a list that scrolls, and the list's tree kept when
    the option is missing."""

    @staticmethod
    def pick(page, box, value, tag="div", **kwargs):
        with mock.patch.object(run.time, "monotonic", lambda: page.now):
            return run.pick_option(page, box, tag, value, **kwargs)

    def opened(self, role: str, names: list[str], owned: bool = False):
        """A combo box that shows `names` as `role` entries once clicked; an option sets its text."""
        screen, page = Screen(), FakePage()
        box = ScreenNode(attrs={"role": "combobox"}, tag="div")
        options = {}
        for name in names:
            options[name] = ScreenNode(on_click=lambda name=name: setattr(box, "text", name))
        if owned:
            box.attrs["aria-controls"] = "list"
            popup = ScreenNode(attrs={"id": "list"}, children=Screen(*((role, n, o) for n, o in options.items())))
            box.on_click = lambda: screen.add(("tree", "List of options", popup))
        else:
            box.on_click = lambda: screen.add(*((role, n, o) for n, o in options.items()))
        screen.add(("combobox", "Field", box))
        return screen, page, box, options

    def test_a_multi_select_list_that_stays_open_is_closed_before_the_next_field(self) -> None:
        # 4.4.2: 'Virtual networks' of the Add networks pane keeps its check box list open after the
        # pick and covers 'Subnets', whose click timed out (run 20261222-152714).
        screen, page, box, options = self.opened("option", ["dev-skycraft-swc-vnet", "prod-skycraft-swc-vnet"])
        box.attrs["aria-expanded"] = "true"
        box.press = lambda key, timeout=None: (box.pressed.append(key), box.attrs.update({"aria-expanded": "false"}))
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIsNone(self.pick(page, box, "prod-skycraft-swc-vnet"))
        self.assertEqual((options["prod-skycraft-swc-vnet"].clicked, box.pressed, box.attrs["aria-expanded"]),
                         (1, ["Escape"], "false"))

    def test_a_single_select_list_that_closed_itself_gets_no_escape(self) -> None:
        # Escape on a pane's combo box that is not open could close the whole pane.
        screen, page, box, options = self.opened("option", ["Sweden Central"])
        box.attrs["aria-expanded"] = "true"
        options["Sweden Central"].on_click = lambda: (setattr(box, "text", "Sweden Central"),
                                                      box.attrs.update({"aria-expanded": "false"}))
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIsNone(self.pick(page, box, "Sweden Central"))
        self.assertEqual(box.pressed, [])

    def test_reset_period_monthly_is_a_treeitem_under_calendar_months(self) -> None:
        # blade-1.3.16: combobox "Reset period", dialog > tree "List of options" > treeitem "Monthly"
        names = ["Billing month", "Monthly", "Quarterly", "Annually"]
        for owned in (False, True):
            with self.subTest(owned=owned):
                screen, page, box, options = self.opened("treeitem", names, owned)
                with mock.patch.object(run, "all_frames", lambda page: [screen]):
                    self.assertIsNone(self.pick(page, box, "Monthly"))
                self.assertEqual((options["Monthly"].clicked, options["Quarterly"].clicked, box.text), (1, 0, "Monthly"))

    def test_region_sweden_central_finds_the_europe_prefixed_option(self) -> None:
        # Step-1.3.6.png: a list of '(Europe) North Europe', '(Europe) Sweden Central', ...
        names = ["(Europe) North Europe", "(Europe) Sweden Central", "(US) East US"]
        screen, page, box, options = self.opened("option", names)
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIsNone(self.pick(page, box, "Sweden Central"))
        self.assertEqual((options["(Europe) Sweden Central"].clicked, options["(Europe) North Europe"].clicked,
                          box.text), (1, 0, "(Europe) Sweden Central"))

    def test_region_sweden_central_finds_the_option_named_after_its_group_too(self) -> None:
        # list-1.3.6-224 (run 20261017-123546): group 'Recommended' > option 'Recommended: (Europe)
        # Sweden Central', with the filter box holding 'Sweden Central'.
        names = ["Recommended: (Europe) Sweden Central", "Recommended: (Europe) North Europe"]
        screen, page, box, options = self.opened("option", names)
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIsNone(self.pick(page, box, "Sweden Central"))
        self.assertEqual((options[names[0]].clicked, options[names[1]].clicked), (1, 0))
        # The region's own entry, without the group's heading, comes first.
        screen, page, box, options = self.opened("option", ["Recommended: (Europe) Sweden Central",
                                                            "(Europe) Sweden Central"])
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIsNone(self.pick(page, box, "Sweden Central"))
        self.assertEqual((options["(Europe) Sweden Central"].clicked,
                          options["Recommended: (Europe) Sweden Central"].clicked), (1, 0))

    def test_a_group_heading_without_a_colon_before_a_region_counts_too(self) -> None:
        # list-1.3.7-333 (run 20261208-124832): tree items 'Recommended (Europe) Sweden Central'.
        names = ["Recommended (US) East US", "Recommended (Europe) Sweden Central", "Other (Europe) North Europe"]
        screen, page, box, options = self.opened("treeitem", names)
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIsNone(self.pick(page, box, "Sweden Central"))
        self.assertEqual([options[n].clicked for n in names], [0, 1, 0])
        self.assertIsNone(run.GROUP_PREFIX.match("North Sweden Central"))     # no region after it

    def test_a_field_showing_the_region_on_its_first_line_shows_the_value(self) -> None:
        # Run 20261017-123546, 1.3.6: after the click the Region field read '(Europe) Sweden
        # Central' and more text on the next line.
        screen, page, box, options = self.opened("option", ["Recommended: (Europe) Sweden Central"])
        options["Recommended: (Europe) Sweden Central"].on_click = lambda: setattr(
            box, "text", "(Europe) Sweden Central\nRecommended")
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIsNone(self.pick(page, box, "Sweden Central"))
        box.text = "(Europe) Sweden Central\nRecommended"
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertEqual(self.pick(page, box, "Sweden Central"), "already set")

    def test_an_exact_name_wins_over_a_prefixed_one(self) -> None:
        screen, page, box, options = self.opened("option", ["Sweden Central", "(Europe) Sweden Central"])
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIsNone(self.pick(page, box, "Sweden Central"))
        self.assertEqual((options["Sweden Central"].clicked, options["(Europe) Sweden Central"].clicked), (1, 0))

    def test_a_field_showing_the_prefixed_name_is_already_set(self) -> None:
        screen, page, box, options = self.opened("option", ["(Europe) Sweden Central"])
        box.text = "(Europe) Sweden Central"
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertEqual(self.pick(page, box, "Sweden Central"), "already set")
        self.assertEqual(box.clicked, 0)

    def test_two_options_after_removing_the_prefix_are_ambiguous(self) -> None:
        screen, page, box, options = self.opened("option", ["(Europe) Sweden Central", "(Asia Pacific) Sweden Central"])
        with mock.patch.object(run, "all_frames", lambda page: [screen]), self.assertRaises(run.Ambiguous):
            self.pick(page, box, "Sweden Central")
        self.assertEqual([o.clicked for o in options.values()], [0, 0])

    def test_the_filter_box_is_typed_into_first(self) -> None:
        for editable in (False, True):
            with self.subTest(editable=editable):
                screen, page = Screen(), FakePage()
                box = ScreenNode(attrs={"role": "combobox", "aria-controls": "list"}, tag="input" if editable else "div")
                option = ScreenNode(on_click=lambda: setattr(box, "text", "(Europe) Sweden Central"))
                children = Screen()
                popup = ScreenNode(attrs={"id": "list"}, children=children)
                filter_box = ScreenNode(tag="input", on_fill=lambda: children.add(
                    ("option", "(Europe) Sweden Central", option)))
                if editable:        # the combo box is the filter: the popup has no text box of its own
                    box.on_fill = filter_box.on_fill
                else:
                    children.add(("searchbox", "Filter", filter_box))
                box.on_click = lambda: screen.add(("listbox", "Regions", popup))
                screen.add(("combobox", "Region", box))
                with mock.patch.object(run, "all_frames", lambda page: [screen]):
                    self.assertIsNone(self.pick(page, box, "(Europe) Sweden Central", tag=box.tag))
                typed = box.filled if editable else filter_box.filled
                self.assertEqual((typed, option.clicked), (["Sweden Central"], 1))

    def paged(self, pages: list[list[str]], end_scrolls: bool = True):
        """A list that shows pages[0], and the next page after each scroll (`state['scrolls']`
        counts them); with `end_scrolls` False the last page cannot be scrolled past."""
        screen, page, state = Screen(), FakePage(), {"scrolls": 0}
        box = ScreenNode(attrs={"role": "combobox", "aria-controls": "list"}, tag="div")
        children, options = Screen(), {}

        def show(index: int) -> None:
            children.entries.clear()
            for name in pages[index]:
                options[name] = ScreenNode(on_click=lambda name=name: setattr(box, "text", name))
                children.add(("option", name, options[name]))

        def scroll() -> bool:
            state["scrolls"] += 1
            if state["scrolls"] >= len(pages) and not end_scrolls:
                return False
            show(min(state["scrolls"], len(pages) - 1))
            return True

        popup = ScreenNode(attrs={"id": "list"}, children=children, on_scroll=scroll)
        show(0)
        box.on_click = lambda: screen.add(("listbox", "Regions", popup))
        screen.add(("combobox", "Region", box))
        return screen, page, box, options, state, popup

    def test_an_option_shown_only_after_scrolling_is_found(self) -> None:
        screen, page, box, options, state, _ = self.paged([["(Europe) North Europe"], ["(Europe) Norway East"],
                                                           ["(Europe) Sweden Central"]])
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIsNone(self.pick(page, box, "Sweden Central"))
        self.assertEqual((state["scrolls"], options["(Europe) Sweden Central"].clicked), (2, 1))

    def test_scrolling_stops_after_twenty_pages(self) -> None:
        pages = [[f"(Europe) Region {n}"] for n in range(40)]
        screen, page, box, _, state, _ = self.paged(pages)
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                self.assertRaisesRegex(LookupError, "option 'Sweden Central' not found"):
            self.pick(page, box, "Sweden Central")
        self.assertEqual((state["scrolls"], run.LIST_SCROLL_PAGES), (20, 20))

    def test_scrolling_stops_when_the_list_does_not_move(self) -> None:
        screen, page, box, _, state, _ = self.paged([["(Europe) North Europe"], ["(Europe) Norway East"]],
                                                    end_scrolls=False)
        with mock.patch.object(run, "all_frames", lambda page: [screen]), self.assertRaises(LookupError):
            self.pick(page, box, "Sweden Central")
        self.assertEqual(state["scrolls"], 2)       # the second scroll found the end: nothing moved

    def test_a_missing_option_saves_the_list_tree_scrubbed(self) -> None:
        tree = ('- listbox "Regions":\n  - option "(Europe) North Europe"\n'
                '  - option "Item 11111111-2222-4333-8444-555555555555"')
        screen, page, box, _, _, popup = self.paged([["(Europe) North Europe"]])
        popup.tree = tree
        seen = []
        with mock.patch.object(run, "all_frames", lambda page: [screen]), self.assertRaises(LookupError):
            self.pick(page, box, "Sweden Central", diagnose=seen.append)
        self.assertEqual(len(seen), 1)
        self.assertIn("(Europe) North Europe", seen[0])
        # the runner keeps it as list-<step>-<line>.aria.txt, scrubbed as the blade outlines are
        (self.tmp / "guide.md").write_text("# Lab\n", encoding="utf-8")
        r = run.Runner(page_on(f"view/{USERS}"), STEPS, self.recording, self.args(), ask=Answers())
        step = {"id": "9.9.1", "title": "One", "items": [], "images": []}
        self.quietly(lambda: r.save_list_tree(step, {"line": 7}, seen[0]))
        saved = (r.run_dir / "list-9.9.1-7.aria.txt").read_text(encoding="utf-8")
        self.assertIn("(Europe) North Europe", saved)
        self.assertNotIn("11111111-2222", saved)
        self.assertIn("<id>", saved)


class OpenedListTests(RunnerTestCase):
    """A multi-select list opened by the label before it (1.3.9's 'Allowed locations' above the
    combo box 'Location'; #342): the item's later labels are options of that list, set to the
    state the guide gives them, and the list is closed when the item ends."""

    ITEM = {"kind": "action", "labels": ["Allowed locations", "Sweden Central", "North Europe"],
            "checked": [1, 2], "line": 5}

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text("# Lab\n", encoding="utf-8")

    def parameters(self, ticked=(), late=()):
        """Run B's Parameters tab: the text 'Allowed locations' before the combo box 'Location'; once
        clicked, it opens a list with a Filter box and check box options under a heading (Europe).
        Options in `late` appear only after the filter box is typed into. Returns (screen, combo box,
        options by name, filter box)."""
        screen, combo = Screen(), ScreenNode(attrs={"role": "combobox", "aria-controls": "locations"}, tag="div")
        options = {name: ScreenNode(attrs={"role": "option", "aria-selected": "true" if name in ticked else "false"},
                                    selects_on_click=True, text=name)
                   for name in ("North Europe", "Sweden Central", "West Europe")}
        children = Screen(("text", "Europe", ScreenNode(interactive=False)))
        for name, option in options.items():
            if name not in late:
                children.add(("option", name, option))

        def type_in_filter() -> None:
            for name in late:
                if all(entry[2] is not options[name] for entry in children.entries):
                    children.add(("option", name, options[name]))

        filter_box = ScreenNode(tag="input", on_fill=type_in_filter)
        children.add(("searchbox", "Filter", filter_box))
        popup = ScreenNode(attrs={"id": "locations"}, children=children)
        for option in options.values():
            option.container = children
        shown = ("listbox", "Location", popup)
        combo.on_click = lambda: shown in screen.entries or screen.add(shown)

        def press(key, timeout=None) -> None:
            combo.pressed.append(key)
            if key == "Escape" and shown in screen.entries:
                screen.entries.remove(shown)

        combo.press = press
        screen.add(("text", "Allowed locations", ScreenNode(interactive=False, next_control=combo)),
                   ("combobox", "Location", combo))
        return screen, combo, options, filter_box

    def perform(self, screen: Screen, items: list[dict] | None = None):
        r = run.Runner(FakePage(), STEPS, self.recording, self.args(), ask=Answers())
        step = {"id": "9.9.1", "title": "One", "expected": None, "images": [], "items": items or [self.ITEM]}
        with mock.patch.object(run, "all_frames", lambda page: [screen]), \
                mock.patch.object(run.time, "monotonic", lambda: r.page.now), \
                mock.patch.object(run, "candidates_on_screen", return_value=[]):
            done = self.quietly(lambda: r.run_step(step))
        return r, done

    @staticmethod
    def outcomes(r: run.Runner) -> list[tuple[str, str]]:
        return [(x["label"], x["outcome"]) for x in r.records if x["kind"] == "action"]

    def test_allowed_locations_opens_the_location_combobox_and_ticks_both_regions(self) -> None:
        screen, combo, options, _ = self.parameters()
        r, done = self.perform(screen)
        self.assertTrue(done)
        self.assertEqual(self.outcomes(r), [("Allowed locations", "match"), ("Sweden Central", "match"),
                                            ("North Europe", "match")])
        self.assertEqual((combo.clicked, options["Sweden Central"].clicked, options["North Europe"].clicked,
                          options["West Europe"].clicked), (1, 1, 1, 0))
        self.assertEqual([options[n].attrs["aria-selected"] for n in ("Sweden Central", "North Europe", "West Europe")],
                         ["true", "true", "false"])
        self.assertEqual((r.ask.prompts, self.recording["steps"]["9.9.1"]["labels"]), ([], {}))

    def test_north_europe_already_ticked_stays_ticked(self) -> None:
        # Run B clicked North Europe, which was ticked already, and unticked it.
        screen, _, options, _ = self.parameters(ticked=("North Europe",))
        r, done = self.perform(screen)
        self.assertTrue(done)
        self.assertEqual((options["North Europe"].clicked, options["North Europe"].attrs["aria-selected"]), (0, "true"))
        self.assertEqual((options["Sweden Central"].clicked, options["Sweden Central"].attrs["aria-selected"]), (1, "true"))
        self.assertEqual([x["observed"] for x in r.records if x["label"] == "North Europe"], ["already set"])

    def test_sweden_central_appears_after_typing_in_the_filter_box(self) -> None:
        screen, _, options, filter_box = self.parameters(late=("Sweden Central",))
        r, done = self.perform(screen)
        self.assertTrue(done)
        self.assertEqual((filter_box.filled, options["Sweden Central"].clicked, options["North Europe"].clicked),
                         (["Sweden Central"], 1, 1))

    def test_the_list_is_closed_after_the_item(self) -> None:
        screen, combo, _, _ = self.parameters()
        self.perform(screen, [dict(self.ITEM, labels=["Allowed locations", "Sweden Central"], checked=[1])])
        self.assertEqual((combo.pressed, [e for e in screen.entries if e[0] == "listbox"]), (["Escape"], []))

    def test_whether_the_control_opens_a_list_is_read_before_the_click(self) -> None:
        # The Portal may re-render or remove the clicked control; it is read while it is there.
        screen, combo, options, _ = self.parameters()
        opens = combo.on_click

        def click() -> None:
            opens()
            combo.uninspectable = True                  # FIELD_KIND_JS fails from now on
        combo.on_click = click
        r, done = self.perform(screen, [dict(self.ITEM, labels=["Allowed locations", "Sweden Central"], checked=[1])])
        self.assertTrue(done)
        self.assertEqual((combo.pressed, options["Sweden Central"].attrs["aria-selected"]), (["Escape"], "true"))

    def test_a_list_the_last_label_opened_stays_open_for_the_next_item(self) -> None:
        screen, combo, _, _ = self.parameters()
        self.perform(screen, [{"kind": "action", "labels": ["Allowed locations"], "line": 5}])
        self.assertEqual((combo.clicked, combo.pressed), (1, []))

    def test_a_list_that_closed_itself_is_not_closed_again(self) -> None:
        screen, combo, options, _ = self.parameters()
        options["Sweden Central"].on_click = lambda: screen.entries.remove(
            next(e for e in screen.entries if e[0] == "listbox"))
        self.perform(screen, [dict(self.ITEM, labels=["Allowed locations", "Sweden Central"], checked=[1])])
        self.assertEqual(combo.pressed, [])

    SELECT = {"kind": "navigation", "field": "Allowed locations", "labels": ["Sweden Central", "North Europe"],
              "checked": [0, 1], "stateOnly": [0, 1], "line": 5}

    def test_a_field_row_that_selects_options_ticks_each_and_closes_the_list(self) -> None:
        # 4.4.3's Permissions: 'Select **Read** and **List** only' (#745).
        screen, combo, options, _ = self.parameters()
        r, done = self.perform(screen, [self.SELECT])
        self.assertTrue(done)
        self.assertEqual([options[n].attrs["aria-selected"] for n in ("Sweden Central", "North Europe", "West Europe")],
                         ["true", "true", "false"])
        self.assertEqual((combo.clicked, combo.pressed, [e for e in screen.entries if e[0] == "listbox"]),
                         (1, ["Escape"], []))

    def test_only_passes_when_no_other_option_is_ticked(self) -> None:
        screen, _, _, _ = self.parameters()
        r, done = self.perform(screen, [dict(self.SELECT, only=True)])
        self.assertTrue(done)
        self.assertEqual([(x["label"], x["outcome"]) for x in r.records if x["label"] == "Allowed locations only"],
                         [("Allowed locations only", "match")])

    def test_only_reports_another_option_that_was_ticked_and_clears_nothing(self) -> None:
        screen, _, options, _ = self.parameters(ticked=("West Europe",))
        r, done = self.perform(screen, [dict(self.SELECT, only=True)])
        self.assertFalse(done)
        record = next(x for x in r.records if x["label"] == "Allowed locations only")
        self.assertEqual(record["outcome"], "unknown")
        self.assertIn("West Europe", record["observed"])
        self.assertEqual((options["West Europe"].clicked, options["West Europe"].attrs["aria-selected"]), (0, "true"))

    def test_only_looks_in_the_list_not_at_the_page_s_other_check_boxes(self) -> None:
        # Live 4.4.3: the policies grid behind the pane has 'Select row ...' check boxes, ticked or not.
        screen, _, _, _ = self.parameters()
        screen.add(("checkbox", "Select row dev-policy", ScreenNode(tag="input", attrs={"type": "checkbox"}, checked=True, text="Select row dev-policy")),
                   ("checkbox", "Select all rows", ScreenNode(tag="input", attrs={"type": "checkbox"}, checked=True, text="Select all rows")),
                   ("checkbox", "Another box", ScreenNode(tag="input", attrs={"type": "checkbox"}, checked=True, text="Another box")))
        r, done = self.perform(screen, [dict(self.SELECT, only=True)])
        self.assertTrue(done)
        self.assertEqual(next(x for x in r.records if x["label"] == "Allowed locations only")["outcome"], "match")

    def test_a_grid_row_selector_inside_the_list_is_not_an_option(self) -> None:
        screen = Screen()
        box = ScreenNode(tag="input", attrs={"type": "checkbox", "aria-label": "Select row x"}, checked=True)
        read = ScreenNode(tag="input", attrs={"type": "checkbox", "aria-label": "Read"}, checked=True)
        write = ScreenNode(tag="input", attrs={"type": "checkbox", "aria-label": "Write"}, checked=True)
        inside = Screen(("checkbox", "Read", read), ("checkbox", "Select row x", box), ("checkbox", "Write", write))
        for node in (read, box, write):
            node.container = inside
        screen.add(*inside.entries)
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertEqual(run.ticked_others(FakePage(), ["Read"]), ["Write"])

    def test_without_only_another_ticked_option_is_not_looked_at(self) -> None:
        screen, _, _, _ = self.parameters(ticked=("West Europe",))
        r, done = self.perform(screen, [self.SELECT])
        self.assertTrue(done)
        self.assertFalse([x for x in r.records if (x["label"] or "").endswith(" only")])

    def test_a_then_entry_after_the_row_menu_is_looked_up_in_the_menu_that_opened(self) -> None:
        # 4.4.4 item 10: the toolbar's 'Delete' behind the pane and the row menu's 'Delete' (#745).
        toolbar, entry, dots = ScreenNode(), ScreenNode(), ScreenNode()
        screen = Screen(("menuitem", "Delete", toolbar), ("button", "...", dots))
        menu = ("menu", "", ScreenNode(children=Screen(("menuitem", "Delete", entry))))
        dots.on_click = lambda: screen.add(menu)
        item = {"kind": "action", "labels": ["...", "Delete"], "line": 9}
        r, done = self.perform(screen, [item])
        self.assertTrue(done)
        self.assertEqual((dots.clicked, entry.clicked, toolbar.clicked), (1, 1, 0))

    def test_a_menu_that_never_opens_leaves_the_entry_unresolved_and_the_toolbars_same_name_unclicked(self) -> None:
        # Review of 9960534: a late or failed menu opening selected the background toolbar's Delete.
        toolbar, dots = ScreenNode(), ScreenNode()
        screen = Screen(("menuitem", "Delete", toolbar), ("button", "...", dots))     # the click opens nothing
        r, done = self.perform(screen, [{"kind": "action", "labels": ["...", "Delete"], "line": 9}])
        self.assertEqual((done, dots.clicked, toolbar.clicked), (False, 1, 0))

    def test_a_menu_that_opens_late_is_waited_for(self) -> None:
        toolbar, entry, dots = ScreenNode(), ScreenNode(), ScreenNode()
        screen = Screen(("menuitem", "Delete", toolbar), ("button", "...", dots))
        shown = {"calls": 0}
        menu = ("menu", "", ScreenNode(children=Screen(("menuitem", "Delete", entry))))
        original = run.find_in_menu

        def late(page, label):
            shown["calls"] += 1
            if shown["calls"] == 3:
                screen.add(menu)
            return original(page, label)
        with mock.patch.object(run, "find_in_menu", late):
            r, done = self.perform(screen, [{"kind": "action", "labels": ["...", "Delete"], "line": 9}])
        self.assertEqual((done, entry.clicked, toolbar.clicked), (True, 1, 0))

    def test_close_is_the_newest_panes_close_content_button(self) -> None:
        # 4.4.4 item 8 (#745): the pane's X is named "Close content 'Generate SAS'".
        older = ScreenNode(blade=("Containers", 0))
        newest = ScreenNode(blade=("Generate SAS", 700))
        screen = Screen(("button", "Close content 'Containers'", older), ("button", "Close content 'Generate SAS'", newest))
        with mock.patch.object(run, "all_frames", lambda page: [screen]):
            self.assertIs(run.find_exact(FakePage(), "Close"), newest)

    def test_an_exact_close_button_wins_and_a_blade_still_loading_is_not_a_close(self) -> None:
        exact, pane, loading = ScreenNode(), ScreenNode(), ScreenNode()
        with mock.patch.object(run, "all_frames", lambda page: [Screen(("button", "Close", exact),
                                                                     ("button", "Close content 'Generate SAS'", pane))]):
            self.assertIs(run.find_exact(FakePage(), "Close"), exact)
        with mock.patch.object(run, "all_frames", lambda page: [Screen(("button", "Close content 'undefined'", loading))]):
            self.assertIsNone(run.find_exact(FakePage(), "Close", decorated=False))

    def test_a_label_not_in_the_list_is_looked_for_on_screen(self) -> None:
        screen, combo, options, _ = self.parameters()
        save = ScreenNode()
        screen.add(("button", "Save", save))
        item = {"kind": "action", "labels": ["Allowed locations", "Sweden Central", "Save"], "checked": [1], "line": 5}
        r, done = self.perform(screen, [item])
        self.assertTrue(done)
        self.assertEqual((save.clicked, options["Sweden Central"].clicked), (1, 1))

    def test_the_list_is_forgotten_with_the_item(self) -> None:
        screen, combo, options, _ = self.parameters()
        other = ScreenNode()
        screen.add(("button", "North Europe", other))
        first = {"kind": "action", "labels": ["Allowed locations", "Sweden Central"], "checked": [1], "line": 5}
        second = {"kind": "action", "labels": ["North Europe"], "line": 6}
        r, done = self.perform(screen, [first, second])
        self.assertTrue(done)
        self.assertEqual((options["North Europe"].clicked, other.clicked), (0, 1))


class LateViewTests(RunnerTestCase):
    """A label the recording says a view lists only later ("lateLabels", 1.3.10's Compliance
    grid, #342) is waited for by refreshing the view, for as long as the recording allows."""

    LABEL = "Require-Environment-Tag-RG"
    ITEM = {"kind": "action", "labels": [LABEL], "line": 4}
    # Run A's Compliance grid, trimmed to the rows a test needs (no Scope cell: it names the
    # subscription).
    GRID = ('- heading "Policy | Compliance" [level=1]\n'
            '- menuitem "Refresh"\n'
            '- grid:\n'
            '  - row "Name Scope Compliance state":\n'
            '    - columnheader "Name"\n'
            '  - row "Enforce-Project-Tag":\n'
            '    - link "Enforce-Project-Tag"\n'
            '  - row "Restrict-Azure-Regions":\n'
            '    - link "Restrict-Azure-Regions"\n')
    LEFT, RIGHT = ("Policy | Overview", 0), ("Policy | Compliance", 500)

    class ReloadPage(FakePage):
        def __init__(self, on_reload=None) -> None:
            super().__init__()
            self.reloads = 0
            self.on_reload = on_reload

        def reload(self, wait_until=None) -> None:
            self.reloads += 1
            if self.on_reload:
                self.on_reload(self.reloads)

    def setUp(self) -> None:
        super().setUp()
        (self.tmp / "guide.md").write_text("# Lab\n", encoding="utf-8")
        POPUP_RECORD.update(popups=None, made=0)

    act = FindOnScreenTests.act

    def allow(self, minutes) -> None:
        self.recording["steps"].setdefault("9.9.1", {})["lateLabels"] = {self.LABEL: minutes}

    def refreshing(self, shows_after: int):
        """A screen with a Refresh menu item in each of two blades; the grid row appears at the
        `shows_after`-th click of the right-most blade's."""
        link, clicks = ScreenNode(), []
        screen = Screen(tree=self.GRID)

        def refreshed() -> None:
            clicks.append(1)
            if len(clicks) == shows_after:
                screen.add(("link", self.LABEL, link))
        left = ScreenNode(blade=self.LEFT)
        right = ScreenNode(blade=self.RIGHT, on_click=refreshed)
        screen.add(("menuitem", "Refresh", left), ("menuitem", "Refresh", right))
        return screen, link, left, right

    @staticmethod
    def said(printed) -> list[str]:
        return [str(c.args[0]) for c in printed.call_args_list if c.args]

    def test_compliance_lists_the_assignment_after_two_refreshes(self) -> None:
        self.allow(30)
        screen, link, left, right = self.refreshing(shows_after=2)
        with mock.patch("builtins.print") as printed:
            record, r = self.act(screen, self.ITEM, self.LABEL)
        self.assertEqual((record["outcome"], link.clicked, r.ask.prompts), ("match", 1, []))
        self.assertEqual((right.clicked, left.clicked), (2, 0))             # the newest blade's Refresh
        self.assertGreaterEqual(r.page.now, 2 * run.LATE_POLL_S)
        self.assertLess(r.page.now, 3 * run.LATE_POLL_S + run.FIND_TIMEOUT_MS / 1000)
        waiting = [line for line in self.said(printed) if "may be listed only later" in line]
        self.assertIn("up to 30 min", waiting[0])
        self.assertEqual(len(waiting), 1)                                  # said once, not every look
        self.assertIn(f"'{self.LABEL}'", waiting[0])
        self.assertEqual(self.recording["steps"]["9.9.1"]["labels"], {})

    def test_the_page_is_reloaded_when_no_refresh_is_on_screen(self) -> None:
        self.allow(30)
        link, screen = ScreenNode(), Screen(tree=self.GRID)
        page = self.ReloadPage(lambda n: n == 1 and screen.add(("link", self.LABEL, link)))
        record, r = self.act(screen, self.ITEM, self.LABEL, page=page)
        self.assertEqual((record["outcome"], link.clicked, r.ask.prompts), ("match", 1, []))
        self.assertEqual(page.reloads, 1)

    def test_the_label_is_asked_about_after_the_limit(self) -> None:
        self.allow(2)
        screen, link, left, right = self.refreshing(shows_after=99)
        with mock.patch("builtins.print") as printed:
            record, r = self.act(screen, self.ITEM, self.LABEL)
        self.assertEqual((record["outcome"], len(r.ask.prompts), link.clicked), ("unknown", 1, 0))
        start = run.FIND_TIMEOUT_MS / 1000
        self.assertGreaterEqual(r.page.now, start + 2 * 60)
        self.assertLess(r.page.now, start + 2 * 60 + run.LATE_POLL_S + run.FIND_TIMEOUT_MS / 1000)
        self.assertEqual(right.clicked, 2)                                 # one refresh a minute, the last at the limit
        self.assertTrue(any("2 min" in line and "asking" in line for line in self.said(printed)))

    def test_one_late_minute_refreshes_once_looks_once_and_then_asks(self) -> None:
        self.allow(1)
        screen, link, left, right = self.refreshing(shows_after=99)
        looks = []
        exact = run.find_exact
        with mock.patch.object(run, "find_exact", lambda *a, **k: looks.append(right.clicked) or exact(*a, **k)):
            record, r = self.act(screen, self.ITEM, self.LABEL)
        self.assertEqual((record["outcome"], len(r.ask.prompts), right.clicked, left.clicked), ("unknown", 1, 1, 0))
        start = run.FIND_TIMEOUT_MS / 1000
        self.assertGreaterEqual(r.page.now, start + run.LATE_POLL_S + run.FIND_TIMEOUT_MS / 1000)
        self.assertLess(r.page.now, start + run.LATE_POLL_S + run.FIND_TIMEOUT_MS / 1000 + 1)
        self.assertTrue(looks and looks[-1] == 1)                          # looked at after the refresh

    def test_one_late_minute_finds_a_label_its_one_refresh_shows(self) -> None:
        self.allow(1)
        screen, link, left, right = self.refreshing(shows_after=1)
        record, r = self.act(screen, self.ITEM, self.LABEL)
        self.assertEqual((record["outcome"], link.clicked, r.ask.prompts, right.clicked), ("match", 1, [], 1))

    def test_the_newest_blades_refresh_menu_item_wins_over_an_older_blades_button(self) -> None:
        # The Compliance blade's Refresh is a menu item; the Overview blade parked left of it has a button.
        self.allow(30)
        link, older, clicks = ScreenNode(), ScreenNode(blade=self.LEFT), []
        screen = Screen(tree=self.GRID)
        newest = ScreenNode(blade=self.RIGHT, on_click=lambda: screen.add(("link", self.LABEL, link)))
        screen.add(("button", "Refresh", older), ("menuitem", "Refresh", newest))
        page = self.ReloadPage()
        record, r = self.act(screen, self.ITEM, self.LABEL, page=page)
        self.assertEqual((record["outcome"], newest.clicked, older.clicked, page.reloads), ("match", 1, 0, 0))

    def test_refresh_buttons_and_menu_items_the_newest_blade_cannot_tell_apart_reload_the_page(self) -> None:
        self.allow(30)
        link, screen = ScreenNode(), Screen(tree=self.GRID)
        button, item = ScreenNode(blade=self.RIGHT), ScreenNode(blade=self.RIGHT)
        screen.add(("button", "Refresh", button), ("menuitem", "Refresh", item))
        page = self.ReloadPage(lambda n: n == 1 and screen.add(("link", self.LABEL, link)))
        record, r = self.act(screen, self.ITEM, self.LABEL, page=page)
        self.assertEqual((record["outcome"], button.clicked, item.clicked, page.reloads), ("match", 0, 0, 1))

    def test_a_reload_that_times_out_is_reported_and_the_wait_goes_on(self) -> None:
        self.allow(30)
        link, screen = ScreenNode(), Screen(tree=self.GRID)

        def reloaded(n: int) -> None:
            if n == 1:
                raise run.PlaywrightError("Timeout 30000ms exceeded.")
            screen.add(("link", self.LABEL, link))
        page = self.ReloadPage(reloaded)
        with mock.patch("builtins.print") as printed:
            record, r = self.act(screen, self.ITEM, self.LABEL, page=page)
        self.assertEqual((record["outcome"], link.clicked, page.reloads, r.ask.prompts), ("match", 1, 2, []))
        said = [line for line in self.said(printed) if "reload" in line.lower()]
        self.assertEqual(len(said), 1)
        self.assertIn("Timeout 30000ms exceeded", said[0])

    def test_a_window_closed_during_the_reload_stops_the_run(self) -> None:
        self.allow(30)
        screen = Screen(tree=self.GRID)
        page = self.ReloadPage()

        def closed(n: int) -> None:
            page.closed = True
            raise run.PlaywrightError("Target page, context or browser has been closed")
        page.on_reload = closed
        with self.assertRaises(run.PageClosed):
            self.act(screen, self.ITEM, self.LABEL, page=page)
        self.assertEqual(page.reloads, 1)

    def test_no_wait_without_a_late_label(self) -> None:
        screen, link, left, right = self.refreshing(shows_after=1)
        self.recording["steps"].setdefault("9.9.1", {})["lateLabels"] = {"Another-Assignment": 30}
        record, r = self.act(screen, self.ITEM, self.LABEL)
        self.assertEqual((record["outcome"], len(r.ask.prompts), right.clicked), ("unknown", 1, 0))
        self.assertLess(r.page.now, run.FIND_TIMEOUT_MS / 1000 + 1)


if __name__ == "__main__":
    unittest.main()


class ConsoleDirectoryTests(unittest.TestCase):
    """--console-dir (#631): answers come from lines appended to answers.txt, the console is copied."""

    def test_each_answer_is_the_next_complete_line_appended_to_the_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "answers.txt"
            path.write_text("", encoding="utf-8")
            ask = run.file_answers(path, poll_s=0)
            writes = iter(["", "fir", "first\r\nsec", "first\r\nsecond\n"])
            sleeps = []

            def sleep(_: float) -> None:    # the person appends while the run waits
                sleeps.append(1)
                path.write_bytes(next(writes).encode())     # bytes as appended, no newline translation
            with mock.patch.object(run.time, "sleep", sleep), redirect_stdout(io.StringIO()) as out:
                self.assertEqual(ask("> "), "first")
                self.assertEqual(ask("> "), "second")
            self.assertEqual(len(sleeps), 4)                 # nothing was answered from a partial line
            self.assertEqual(out.getvalue(), "> \nfirst\n> \nsecond\n")

    def test_a_bare_cr_or_a_half_written_character_is_waited_for(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "answers.txt"
            path.write_bytes(b"first\r")
            ask = run.file_answers(path, poll_s=0)
            writes = iter([b"first\r\n\xc5", b"first\r\n\xc5\xbc\n"])    # 'ż' split over two appends
            sleeps = []

            def sleep(_: float) -> None:
                sleeps.append(1)
                path.write_bytes(next(writes))
            with mock.patch.object(run.time, "sleep", sleep), redirect_stdout(io.StringIO()):
                self.assertEqual(ask("> "), "first")
                self.assertEqual(ask("> "), "ż")
            self.assertEqual(len(sleeps), 2)

    def test_the_tee_copies_what_is_written_to_the_log(self) -> None:
        console, log = io.StringIO(), io.StringIO()
        tee = run.Tee(console, log)
        print("Check the Portal shows it, then press Enter.", file=tee)
        self.assertEqual(console.getvalue(), log.getvalue())
        self.assertEqual(log.getvalue(), "Check the Portal shows it, then press Enter.\n")
