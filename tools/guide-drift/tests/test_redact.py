"""Unit tests for recording.py, which keeps tenant data out of the recording (issue #189).

Redactor, env_secrets, rejected_candidates and the run log's scrub (#212) are pure and live
outside run.py, so they are tested without a browser and without Playwright, which the CI runner
does not install.

Standard library unittest only; tests/Guide-Drift-Python.Tests.ps1 runs this suite in CI.
Run by hand from the repository root:

    python -B -m unittest discover -s tools/guide-drift/tests -v
"""
import datetime as dt
import json
import os
import random
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import recording  # noqa: E402
import recording as recording_module  # noqa: E402
from decide import Candidate  # noqa: E402
from recording import (Redactor, env_secrets, expand_env, field_action, missing_env,  # noqa: E402
                       late_label_problems, late_minutes, rejected_candidates, resolve_value,
                       resource_name, same_blade, skip_reason, start_blade, value_action, view_blade, write_json)

DOMAIN = "contoso.onmicrosoft.com"
TENANT = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
TOKEN = "${SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL}"
UPN_TOKEN = "${SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL|upn}"


class RedactorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.redactor = Redactor(DOMAIN, TENANT, {TOKEN: "me@example.com"})

    def test_domain_and_tenant_id_round_trip(self) -> None:
        text = f"admin@{DOMAIN} in directory {TENANT}"
        redacted = self.redactor.redact(text)
        self.assertEqual(redacted, "admin@[tenantdomain] in directory [tenantid]")
        self.assertEqual(self.redactor.restore(redacted), text)

    def test_redaction_ignores_case_and_restores_lower_case(self) -> None:
        redactor = Redactor("Contoso.OnMicrosoft.com", TENANT.upper())
        redacted = redactor.redact(f"admin@CONTOSO.onmicrosoft.COM {TENANT.upper()}")
        self.assertEqual(redacted, "admin@[tenantdomain] [tenantid]")
        self.assertEqual(redactor.restore(redacted), f"admin@{DOMAIN} {TENANT}")

    def test_tenant_prefix_becomes_the_guides_placeholder_and_restores(self) -> None:
        redacted = self.redactor.redact(f"Contoso directory, admin@{DOMAIN}")
        self.assertEqual(redacted, "[yourtenant] directory, admin@[tenantdomain]")
        self.assertEqual(self.redactor.restore(redacted), f"contoso directory, admin@{DOMAIN}")

    def test_tenant_prefix_inside_a_longer_name_is_left_alone(self) -> None:
        for text in ("contoso-admins", "contosoville", "my_contoso", "SkyCraft-Contoso-RG"):
            with self.subTest(text=text):
                self.assertEqual(self.redactor.redact(text), text)

    def test_matcher_keeps_plain_names_exact(self) -> None:
        self.assertEqual(self.redactor.matcher("New group"), "New group")

    def test_matcher_matches_a_restored_name_whole_and_regardless_of_case(self) -> None:
        pattern = self.redactor.matcher("[yourtenant] Ltd")
        for name in ("Contoso Ltd", "contoso ltd", "CONTOSO LTD"):
            with self.subTest(name=name):
                self.assertIsNotNone(pattern.search(name))
        for name in ("Contoso Ltd 2", "My Contoso Ltd"):
            with self.subTest(name=name):
                self.assertIsNone(pattern.search(name))
        self.assertIsNotNone(self.redactor.matcher(f"{TOKEN} (Guest)").search("Me@Example.com (Guest)"))

    def test_matcher_escapes_a_slash_for_the_browser(self) -> None:
        # Playwright hands the pattern to the browser as a literal '/.../' (#244): an unescaped '/'
        # in the name would end it early.
        pattern = self.redactor.matcher("[yourtenant] Read/Write")
        self.assertNotRegex(pattern.pattern, r"(?<!\\)/")
        self.assertIsNotNone(pattern.search("Contoso Read/Write"))
        self.assertIsNone(pattern.search("Contoso Read\\/Write"))
        self.assertEqual(recording.literal_pattern("a/b.c"), r"a\/b\.c")

    def test_short_tenant_prefix_is_not_redacted(self) -> None:
        redactor = Redactor("abc.onmicrosoft.com", TENANT)
        self.assertEqual(redactor.redact("abc and abc.onmicrosoft.com"), "abc and [tenantdomain]")

    def test_tenant_display_name_becomes_a_token_and_restores_as_given(self) -> None:
        redactor = Redactor(DOMAIN, TENANT, tenant_name="Northwind Traders")
        redacted = redactor.redact("Switch to NORTHWIND TRADERS (Northwind Traders-Archive)")
        # Case-insensitive, and only as a whole name: '-Archive' makes it another directory's name.
        self.assertEqual(redacted, "Switch to [tenantname] (Northwind Traders-Archive)")
        self.assertEqual(redactor.restore("[tenantname] overview"), "Northwind Traders overview")
        self.assertIsNotNone(redactor.matcher("[tenantname]").search("NORTHWIND TRADERS"))

    def test_tenant_display_name_is_redacted_before_the_prefix_it_contains(self) -> None:
        redactor = Redactor(DOMAIN, TENANT, tenant_name="Contoso Ltd")
        self.assertEqual(redactor.redact("Contoso Ltd and Contoso"), "[tenantname] and [yourtenant]")
        self.assertEqual(redactor.restore("[tenantname] and [yourtenant]"), "Contoso Ltd and contoso")

    def test_short_or_missing_display_name_is_not_redacted(self) -> None:
        for name in ("", "  ", "Abc"):
            with self.subTest(name=name):
                self.assertEqual(Redactor(DOMAIN, TENANT, tenant_name=name).redact("Abc corp"), "Abc corp")

    def test_the_subscription_name_becomes_yoursubscription_and_back(self) -> None:
        redactor = Redactor(DOMAIN, TENANT, subscription_name="Example Subscription")
        redacted = redactor.redact("example subscription | Overview (Example Subscription-Archive)")
        # Case-insensitive, and only as a whole name, like the tenant's display name.
        self.assertEqual(redacted, "[yoursubscription] | Overview (Example Subscription-Archive)")
        self.assertEqual(redactor.restore("[yoursubscription] | Overview"), "Example Subscription | Overview")
        self.assertIsNotNone(redactor.matcher("[yoursubscription]").search("EXAMPLE SUBSCRIPTION"))
        self.assertEqual(redactor.redact(redacted), redacted)

    def test_a_subscription_name_that_holds_the_tenant_name_is_redacted_whole(self) -> None:
        # The block review of #640: with the tenant's name first, 'Production' was left behind.
        for tenant, subscription, text, expected in (
                ("Contoso Ltd", "Contoso Ltd Production", "Contoso Ltd Production | Overview",
                 "[yoursubscription] | Overview"),
                ("Contoso Ltd Production", "Contoso Ltd", "Contoso Ltd Production and Contoso Ltd",
                 "[tenantname] and [yoursubscription]")):
            with self.subTest(tenant=tenant):
                redactor = Redactor(DOMAIN, TENANT, tenant_name=tenant, subscription_name=subscription)
                self.assertEqual(redactor.redact(text), expected)
                self.assertEqual(redactor.restore(expected), text)

    def test_a_short_subscription_name_is_left_alone(self) -> None:
        for name in ("", "  ", "Dev"):
            with self.subTest(name=name):
                self.assertEqual(Redactor(DOMAIN, TENANT, subscription_name=name).redact("Dev subscription"),
                                 "Dev subscription")

    def test_guest_upn_becomes_the_upn_token_and_restores(self) -> None:
        upn = f"me_example.com#EXT#@{DOMAIN}"
        redacted = self.redactor.redact(upn)
        self.assertEqual(redacted, f"{UPN_TOKEN}#EXT#@[tenantdomain]")
        self.assertEqual(self.redactor.restore(redacted), upn)

    def test_guest_address_becomes_the_token_and_restores(self) -> None:
        redacted = self.redactor.redact("Invite me@example.com")
        self.assertEqual(redacted, f"Invite {TOKEN}")
        self.assertEqual(self.redactor.restore(redacted), "Invite me@example.com")

    def test_none_passes_through(self) -> None:
        self.assertIsNone(self.redactor.redact(None))
        self.assertIsNone(self.redactor.restore(None))

    def test_view_url_drops_tenant_pin_queries_and_object_ids(self) -> None:
        url = (f"https://portal.azure.com/?feature.x=1#@{DOMAIN}/view/Blade/id/"
               "11111111-2222-3333-4444-555555555555?q=1")
        self.assertEqual(self.redactor.view_url(url), "https://portal.azure.com/#view/Blade/id/<id>")

    def test_view_url_maps_an_id_without_hyphens_to_the_id_token(self) -> None:
        for raw in ("view/Blade/id/1111111122223333444455555555aaaa",
                    "view/Blade/id/%2F1111111122223333444455555555aaaa"):     # right after '%2F'
            with self.subTest(raw=raw):
                self.assertEqual(self.redactor.view_url(f"https://portal.azure.com/#{raw}"),
                                 f"https://portal.azure.com/#{raw[:raw.index('id/') + 3]}"
                                 f"{'%2F' if '%2F' in raw else ''}<id>")
        # A longer run of hex digits is no GUID; inside a longer segment it is kept (as a whole
        # segment it is a generated resource name: test_view_url_masks_a_generated_resource_name).
        longer = "https://portal.azure.com/#view/Blade/hash/x" + "a" * 40
        self.assertEqual(self.redactor.view_url(longer), longer)

    # A made-up Policy assignment name: the Portal names an assignment with 24 hex digits.
    ASSIGNMENT = "0123456789abcdef01234567"

    def test_view_url_masks_a_generated_resource_name(self) -> None:
        # Step 1.3.10's Compliance view names the assignment in its address (#342).
        base = "https://portal.azure.com/#view/Microsoft_Azure_Policy/PolicyComplianceDetail.ReactView/assignmentId/"
        for raw, kept in (
                (f"%2Fproviders%2Fmicrosoft.authorization%2Fpolicyassignments%2F{self.ASSIGNMENT}/scopes~/x",
                 "%2Fproviders%2Fmicrosoft.authorization%2Fpolicyassignments%2F<id>/scopes~/x"),
                (f"%2Fproviders%2Fpolicyassignments%2f{self.ASSIGNMENT.upper()}",       # lower-case '%2f'
                 "%2Fproviders%2Fpolicyassignments%2f<id>"),
                (f"providers/policyassignments/{self.ASSIGNMENT}", "providers/policyassignments/<id>"),
                (f"%252Fpolicyassignments%252F{self.ASSIGNMENT}%252Fx", "%252Fpolicyassignments%252F<id>%252Fx"),
                ("hash/" + "a" * 40, "hash/<id>"),
                # A double-encoded id is no HEX_ID ('2F' is hex too), but a whole segment all the same.
                ("%252F1111111122223333444455555555aaaa", "%252F<id>"),
                (f"%2F{self.ASSIGNMENT}%2Fx", "%2F<id>%2Fx"),
                ("name/" + "1" * 20, "name/<id>")):
            with self.subTest(raw=raw):
                self.assertEqual(self.redactor.view_url(base + raw), base + kept)
        # Partly encoded, it is a whole segment only once decoded: recorded as none.
        for raw in (f"name/{self.ASSIGNMENT}%31", f"name/{self.ASSIGNMENT}%2561"):
            with self.subTest(raw=raw):
                self.assertIsNone(self.redactor.view_url(base + raw))

    def test_view_url_keeps_a_short_hex_run_and_one_inside_a_word(self) -> None:
        for raw in ("name/" + "1" * 19, f"name/{self.ASSIGNMENT}x", f"name/x{self.ASSIGNMENT}",
                    "name/Microsoft.Authorization", "name/deadbeef"):
            with self.subTest(raw=raw):
                url = f"https://portal.azure.com/#view/Blade/{raw}"
                self.assertEqual(self.redactor.view_url(url), url)

    def test_view_url_keeps_nothing_that_holds_personal_or_tenant_data_once_decoded(self) -> None:
        for fragment in ("view/User/upn/someone%40example.com",            # an address, encoded
                         "view/User/upn/someone_example.com%23EXT%23",     # a guest UPN, encoded
                         "view/User/upn/someone_example.com%23ext%23",
                         "view/Blade/filter%3Fname",                       # a query, encoded
                         "view/Blade/id/1111111122223333444455555555aaa%61",   # an id, partly encoded
                         "view/Blade/id/11111111%2D2222-3333-4444-555555555555",
                         "view/Invite/me%40example.com",
                         # Double-encoded, as the Portal encodes blade inputs ('%2540' is '%40').
                         "view/User/upn/someone%2540example.com",
                         "view/User/u/someone%2540example%252Ecom",
                         "view/User/upn/someone_example.com%2523EXT%2523",
                         "view/User/upn/someone%EF%BC%A0example.com",      # a fullwidth at sign
                         "view/User/upn/x%2525252525252540example.com"):   # never stops decoding
            with self.subTest(fragment=fragment):
                self.assertIsNone(self.redactor.view_url(f"https://portal.azure.com/#@{DOMAIN}/{fragment}"))

    def test_view_url_keeps_no_tenant_name_that_only_decoding_shows(self) -> None:
        redactor = Redactor(DOMAIN, TENANT, tenant_name="Fabrikam Labs")
        self.assertIsNone(redactor.view_url("https://portal.azure.com/#view/Tenant/name/Fabrikam%20Labs"))
        self.assertEqual(redactor.view_url("https://portal.azure.com/#view/Tenant/name/Fabrikam Labs"),
                         "https://portal.azure.com/#view/Tenant/name/[tenantname]")

    def test_view_url_keeps_encoded_text_without_personal_data(self) -> None:
        url = "https://portal.azure.com/#view/Blade/name/SkyCraft%20Admins"
        self.assertEqual(self.redactor.view_url(url), url)


class EnvSecretsTests(unittest.TestCase):
    def test_only_addresses_become_secrets(self) -> None:
        recording = {"placeholders": {"[yourtenant]": "${SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX}"},
                     "steps": {"1.1.5": {"valueOverrides": {"Email": TOKEN}}}}
        env = {"SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX": "contoso",
               "SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL": "me@example.com"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(env_secrets(recording), {TOKEN: "me@example.com"})

    def test_unset_variable_is_not_a_secret(self) -> None:
        recording = {"steps": {"1.1.5": {"valueOverrides": {"Email": TOKEN}}}}
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(env_secrets(recording), {})

    def test_a_recorded_upn_token_counts_as_a_reference(self) -> None:
        # A recording whose only mention of the guest is a redacted UPN still needs the variable,
        # or restore() could not find the guest's row again.
        recording = {"steps": {"1.1.6": {"labels": {"x": {"name": f"{UPN_TOKEN}#EXT#@[tenantdomain]"}}}}}
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(missing_env(recording), ["SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL"])
        with mock.patch.dict(os.environ, {"SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL": "me@example.com"}):
            self.assertEqual(env_secrets(recording), {TOKEN: "me@example.com"})


class ValueTests(unittest.TestCase):
    RECORDING = {"placeholders": {"[yourtenant]": "${SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX}"},
                 "steps": {"1.1.5": {"valueOverrides": {"Email": TOKEN}}}}
    ENV = {"SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX": "contoso", "SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL": "me@example.com"}

    def test_expand_env_gives_the_address_or_its_upn_form(self) -> None:
        with mock.patch.dict(os.environ, self.ENV):
            self.assertEqual(expand_env(f"{TOKEN} / {UPN_TOKEN}"), "me@example.com / me_example.com")

    def test_expand_env_stops_on_a_missing_variable(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(SystemExit, "GUEST_EMAIL"):
            expand_env(TOKEN)

    def test_missing_env_lists_unset_names_sorted(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(missing_env(self.RECORDING),
                             ["SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL", "SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX"])
        with mock.patch.dict(os.environ, self.ENV):
            self.assertEqual(missing_env(self.RECORDING), [])

    def test_resolve_value_applies_overrides_then_placeholders(self) -> None:
        with mock.patch.dict(os.environ, self.ENV):
            self.assertEqual(resolve_value(self.RECORDING, {"id": "1.1.5"}, "Email", "guest@example.org"),
                             "me@example.com")
            self.assertEqual(resolve_value(self.RECORDING, {"id": "1.1.2"}, "User principal name",
                                           "malfurion.stormrage@[yourtenant].onmicrosoft.com"),
                             "malfurion.stormrage@contoso.onmicrosoft.com")
            self.assertEqual(resolve_value(self.RECORDING, {"id": "1.1.6"}, "Group name", "SkyCraft-Admins"),
                             "SkyCraft-Admins")

    def test_resource_name_fills_placeholders_or_is_none_while_a_token_is_left(self) -> None:
        with mock.patch.dict(os.environ, self.ENV):
            self.assertEqual(resource_name(self.RECORDING, "dev-skycraft-swc-lb"), "dev-skycraft-swc-lb")
            self.assertEqual(resource_name(self.RECORDING, "[yourtenant]-skycraft-kv"), "contoso-skycraft-kv")
            self.assertIsNone(resource_name(self.RECORDING, "skycraft-auth-[uniqueID]"))
            self.assertIsNone(resource_name(self.RECORDING, "<your name>-vm"))

    def test_value_action(self) -> None:
        for value, action in (("[Leave blank]", "skip"), (" [Leave blank] ", "skip"),
                              ("skycraft-auth-[uniqueID]", "unresolved"), ("SkyCraft-Admins", "type"), ("", "type")):
            with self.subTest(value=value):
                self.assertEqual(value_action(value), action)


class SubscriptionPlaceholderTests(unittest.TestCase):
    """The built-in placeholder for the Subscription field (#236): the run's subscription name,
    for the guides' three spellings, in every recording unless it overrides the field."""

    NAME = "Fictional Hollow Subscription"
    ENV = {recording.SUBSCRIPTION_ENV: NAME}
    RECORDING = {"placeholders": {}, "steps": {"1.2.3": {"valueOverrides": {"Resource group": "dev-rg"}}}}

    def action(self, value: str, rec: dict | None = None, label: str = "Subscription", env: dict | None = None):
        item = {"kind": "field", "label": label, "value": value, "line": 7}
        if not recording.value_is_literal(value):
            item["literal"] = False
        with mock.patch.dict(os.environ, self.ENV if env is None else env, clear=True):
            return field_action(rec or self.RECORDING, {"id": "1.2.3"}, item)

    def test_every_guide_spelling_is_typed_as_the_subscription_name(self) -> None:
        for value in ("[Your subscription]", "[Your Subscription]", "Your subscription", "your SUBSCRIPTION",
                      "[ Your subscription ]", " Your subscription "):
            with self.subTest(value=value):
                self.assertEqual(self.action(value), ("type", self.NAME))

    def test_only_the_whole_value_is_replaced(self) -> None:
        for value in ("Your subscription's default", "Select your subscription", "[Your subscription] (Free Trial)",
                      "[Your resource group]"):
            with self.subTest(value=value):
                self.assertNotEqual(self.action(value)[1], self.NAME)

    def test_a_name_that_looks_like_a_token_is_still_typed(self) -> None:
        name = "Your team [prod] subscription"
        self.assertEqual(self.action("[Your subscription]", env={recording.SUBSCRIPTION_ENV: name}), ("type", name))

    def test_a_valueoverride_wins(self) -> None:
        rec = {"placeholders": {}, "steps": {"1.2.3": {"valueOverrides": {"Subscription": "Other"}}}}
        self.assertEqual(self.action("[Your subscription]", rec), ("type", "Other"))

    def test_a_recording_placeholder_wins(self) -> None:
        rec = {"placeholders": {"[Your subscription]": "Chosen"}, "steps": {}}
        self.assertEqual(self.action("[Your subscription]", rec), ("type", "Chosen"))

    def test_without_the_variable_the_value_is_left_as_the_guide_gives_it(self) -> None:
        self.assertEqual(self.action("[Your subscription]", env={}), ("unresolved", "[Your subscription]"))
        self.assertEqual(self.action("Your subscription", env={}), ("instruction", "Your subscription"))
        self.assertEqual(self.action("[Your subscription]", env={recording.SUBSCRIPTION_ENV: "  "}),
                         ("unresolved", "[Your subscription]"))

    def test_the_prompt_names_the_variable_and_the_name_is_a_typed_secret(self) -> None:
        item = {"kind": "field", "label": "Subscription", "value": "[Your subscription]", "line": 7,
                "literal": False}
        with mock.patch.dict(os.environ, self.ENV, clear=True):
            shown = recording.prompt_value(self.RECORDING, {"id": "1.2.3"}, item)
            secrets = recording.typed_secrets(self.RECORDING, {"steps": []})
        self.assertEqual(shown, f"{self.NAME} (the guide's, with the built-in subscription placeholder; "
                                f"environment variable {recording.SUBSCRIPTION_ENV})")
        self.assertEqual(secrets, {self.NAME})
        redactor = Redactor(DOMAIN, TENANT)
        self.assertEqual(recording.scrub(shown, redactor, secrets),
                         "[secret] (the guide's, with the built-in subscription placeholder; "
                         f"environment variable {recording.SUBSCRIPTION_ENV})")

    def test_no_secret_without_the_variable(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(recording.typed_secrets(self.RECORDING, {"steps": []}), set())

    def test_a_recording_may_not_read_the_variable_into_a_field(self) -> None:
        ref = "${" + recording.SUBSCRIPTION_ENV + "}"
        rec = {"placeholders": {"[sub]": ref}, "steps": {"1.2.3": {"valueOverrides": {"Subscription": ref}}}}
        self.assertEqual(len(recording.env_override_problems(rec)), 2)
        self.assertEqual(recording.env_override_problems(self.RECORDING), [])


class FieldActionTests(unittest.TestCase):
    """A field value parse.py marked '"literal": false' is typed only when the recording resolves
    it (#202): an override for the field, or placeholders that leave a literal."""

    RECORDING = {"placeholders": {"[yourtenant]": "${SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX}"},
                 "steps": {"1.3.5": {"valueOverrides": {"Policy definition": "Require a tag on resource groups",
                                                        "Action group": "[Leave blank]"}}}}
    ENV = {"SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX": "contoso"}

    def action(self, step: str, label: str, value: str, literal: bool = False) -> tuple[str, str]:
        item = {"kind": "field", "label": label, "value": value, "line": 7}
        if not literal:
            item["literal"] = False
        with mock.patch.dict(os.environ, self.ENV):
            return field_action(self.RECORDING, {"id": step}, item)

    def test_an_instruction_without_an_override_is_reported_not_typed(self) -> None:
        self.assertEqual(self.action("1.3.5", "Scope", 'Click the "..." button'),
                         ("instruction", 'Click the "..." button'))
        self.assertEqual(self.action("1.3.8", "Allowed locations", "Select:"), ("instruction", "Select:"))

    def test_a_bracket_token_without_an_override_or_placeholder_is_unresolved(self) -> None:
        # A whole bracketed value used to be left as is and counted as a match.
        for value in ("[IP of dev-skycraft-swc-lb-pip]", "skycraft-auth-[uniqueID] (must be globally unique)"):
            with self.subTest(value=value):
                self.assertEqual(self.action("2.3.2", "IP address", value), ("unresolved", value))

    def test_an_override_is_taken_as_written(self) -> None:
        self.assertEqual(self.action("1.3.5", "Policy definition", 'Click the "..." button'),
                         ("type", "Require a tag on resource groups"))
        self.assertEqual(self.action("1.3.5", "Action group", "(leave blank for now)"), ("skip", "[Leave blank]"))

    def test_placeholders_that_leave_a_literal_make_it_typed(self) -> None:
        self.assertEqual(self.action("1.1.2", "User principal name", "malfurion.stormrage@[yourtenant].onmicrosoft.com"),
                         ("type", "malfurion.stormrage@contoso.onmicrosoft.com"))

    def test_a_literal_value_goes_to_value_action(self) -> None:
        self.assertEqual(self.action("1.1.6", "Group name", "SkyCraft-Admins", literal=True), ("type", "SkyCraft-Admins"))
        self.assertEqual(self.action("3.3.8", "Insecure connections", "Uncheck", literal=True), ("type", "Uncheck"))


class MovingValueTests(unittest.TestCase):
    """[tomorrow], [today] and [now] in a valueOverride are the date and time of the run, in the
    local time zone (4.4.3's Expiry time, #745)."""

    NOW = dt.datetime(2026, 12, 31, 15, 7, 9, tzinfo=dt.timezone(dt.timedelta(hours=1)))

    def action(self, override: str) -> tuple[str, str]:
        recording = {"steps": {"4.4.3": {"valueOverrides": {"Expiry time": override}}}}
        item = {"kind": "field", "label": "Expiry time", "value": "Enter tomorrow's date and the current time",
                "literal": False, "line": 291}
        with mock.patch.object(recording_module, "local_now", return_value=self.NOW):
            return field_action(recording, {"id": "4.4.3"}, item)

    def test_tomorrow_is_the_next_day_across_a_year_end_and_now_is_the_time_of_day(self) -> None:
        self.assertEqual(self.action("[tomorrow] [now]"), ("type", "01/01/2027 3:07:09 PM"))
        self.assertEqual(self.action("[today]"), ("type", "12/31/2026"))

    def test_the_guide_s_own_sentence_stays_an_instruction_without_an_override(self) -> None:
        item = {"kind": "field", "label": "Expiry time", "value": "Enter tomorrow's date and the current time",
                "literal": False, "line": 291}
        self.assertEqual(field_action({"steps": {}}, {"id": "4.4.3"}, item)[0], "instruction")


class PromptValueTests(unittest.TestCase):
    """What the decider's prompt shows after 'value to type:' for a field (#210): the value the
    runner types (field_action), where the recording changed it, which environment variable it
    comes from, and no value at all when the runner types none. Not scrubbed here: the prompt
    scrubs every line it prints (run.py), a typed secret among them."""

    RECORDING = {"placeholders": {"[yourtenant]": "${SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX}", "[region]": "swedencentral"},
                 "steps": {"1.1.5": {"valueOverrides": {"Email": TOKEN}},
                           "1.1.6": {"valueOverrides": {"Group name": "Contoso-Admins",
                                                        "Owners": "[Leave blank]"}}}}
    ENV = {"SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX": "contoso", "SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL": "me@example.com"}

    def shown(self, step: str, label: str, value: str, literal: bool = True) -> str:
        item = {"kind": "field", "label": label, "value": value, "line": 7}
        if not literal:
            item["literal"] = False
        with mock.patch.dict(os.environ, self.ENV):
            return recording.prompt_value(self.RECORDING, {"id": step}, item)

    def test_the_guide_value_when_nothing_changes_it(self) -> None:
        self.assertEqual(self.shown("1.1.4", "Display name", "Malfurion Stormrage"), "Malfurion Stormrage")

    def test_an_override_says_so(self) -> None:
        self.assertEqual(self.shown("1.1.6", "Group name", "SkyCraft-Admins"),
                         "Contoso-Admins (from the recording's valueOverrides)")

    def test_placeholders_say_so(self) -> None:
        self.assertEqual(self.shown("1.1.6", "Location", "[region]"),
                         "swedencentral (the guide's, with the recording's placeholders)")

    def test_an_environment_variable_is_named(self) -> None:
        self.assertEqual(self.shown("1.1.5", "Email", "guest@example.org"),
                         "me@example.com (from the recording's valueOverrides; "
                         "environment variable SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL)")
        self.assertEqual(self.shown("1.1.2", "User principal name", "malfurion.stormrage@[yourtenant].onmicrosoft.com",
                                    literal=False),
                         "malfurion.stormrage@contoso.onmicrosoft.com (the guide's, with the recording's "
                         "placeholders; environment variable SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX)")

    def test_several_environment_variables_are_named_once_each_sorted(self) -> None:
        rec = {"placeholders": {"[a]": "${SKYCRAFT_B}", "[b]": "${SKYCRAFT_A}"}, "steps": {}}
        item = {"kind": "field", "label": "Name", "value": "[a]-[b]-[a]", "line": 7}
        with mock.patch.dict(os.environ, {"SKYCRAFT_A": "x", "SKYCRAFT_B": "y"}):
            self.assertEqual(recording.prompt_value(rec, {"id": "1.1.1"}, item),
                             "y-x-y (the guide's, with the recording's placeholders; "
                             "environment variables SKYCRAFT_A, SKYCRAFT_B)")

    def test_a_value_the_runner_does_not_type_is_not_shown(self) -> None:
        for args, shown in (
                (("1.3.5", "Scope", 'Click the "..." button', False),
                 "none: the guide's value is an instruction, not text to type"),
                (("2.3.2", "IP address", "[IP of dev-skycraft-swc-lb-pip]", False),
                 "none: the value has a [token] the recording does not resolve"),
                (("2.3.2", "Name", "skycraft-auth-[uniqueID]", True),
                 "none: the value has a [token] the recording does not resolve"),
                (("1.1.6", "Owners", "malfurion.stormrage", True),
                 "none: '[Leave blank]' leaves the field as it is (from the recording's valueOverrides)")):
            with self.subTest(args=args):
                self.assertEqual(self.shown(*args), shown)


class EnvironmentValueTests(unittest.TestCase):
    """A value read from the environment is a secret to a run log, wherever it is typed (#210),
    except an address the Redactor writes back as its '${NAME}' and the tenant prefix; and a
    recording reads any other variable only into a field that names a secret."""

    STEPS = {"steps": [{"id": "1.1.4", "items": [{"kind": "field", "label": "Display name", "value": "Malfurion"},
                                                 {"kind": "tag", "name": "Owner", "value": "[owner]"}]}]}
    ENV = {"SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX": "contoso", "SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL": "me@example.com",
           "SKYCRAFT_TEST_DISPLAY": "Contoso Display", "SKYCRAFT_TEST_OWNER": "Contoso Owner"}

    def test_every_environment_value_but_an_address_and_the_tenant_prefix_is_a_typed_secret(self) -> None:
        rec = {"placeholders": {"[yourtenant]": "${SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX}", "[owner]": "${SKYCRAFT_TEST_OWNER}"},
               "steps": {"1.1.4": {"valueOverrides": {"Display name": "${SKYCRAFT_TEST_DISPLAY}"}},
                         "1.1.5": {"valueOverrides": {"Email": TOKEN}}}}
        with mock.patch.dict(os.environ, self.ENV):
            self.assertEqual(recording.typed_secrets(rec, self.STEPS), {"Contoso Display", "Contoso Owner"})

    def test_a_blank_or_unset_environment_value_is_no_secret(self) -> None:
        rec = {"placeholders": {}, "steps": {"1.1.4": {"valueOverrides": {"Display name": "${SKYCRAFT_TEST_DISPLAY}"}}}}
        with mock.patch.dict(os.environ, {"SKYCRAFT_TEST_DISPLAY": "  "}):
            self.assertEqual(recording.typed_secrets(rec, self.STEPS), set())
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(recording.typed_secrets(rec, self.STEPS), set())

    def test_the_names_the_run_may_show_live_in_one_place(self) -> None:
        self.assertEqual(recording.TENANT_PREFIX_ENV, "SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX")
        self.assertEqual(recording.ADDRESS_ENV, frozenset({"SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL",
                                                     "SKYCRAFT_GUIDE_DRIFT_ALERT_EMAIL"}))

    def test_an_override_reads_an_address_the_tenant_prefix_or_a_secret_only(self) -> None:
        rec = {"steps": {"1.1.2": {"valueOverrides": {"Password": "${SKYCRAFT_TEST_PASSWORD}",
                                                      "Domain": "${SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX}.example"}},
                         "1.1.5": {"valueOverrides": {"Email": TOKEN, "Invited user": UPN_TOKEN, "Group": "SkyCraft"}},
                         "1.1.6": {"labels": {}}},
               "placeholders": {"[yourtenant]": "${SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX}", "[guest]": TOKEN,
                                "[region]": "swedencentral"}}
        self.assertEqual(recording.env_override_problems(rec), [])

    def test_an_override_that_reads_another_variable_into_a_plain_field_is_a_problem(self) -> None:
        rec = {"steps": {"1.1.4": {"valueOverrides": {"Display name": "${SKYCRAFT_TEST_DISPLAY} (${SKYCRAFT_TEST_B})",
                                                      "Owner": "x-${SKYCRAFT_TEST_DISPLAY}"}}}}
        self.assertEqual(recording.env_override_problems(rec), [
            "step 1.1.4 valueOverride 'Display name' reads ${SKYCRAFT_TEST_DISPLAY}, which is neither an address "
            "variable nor the tenant prefix, and 'Display name' names no secret: its value is masked or redacted "
            "in every run log",
            "step 1.1.4 valueOverride 'Display name' reads ${SKYCRAFT_TEST_B}, which is neither an address "
            "variable nor the tenant prefix, and 'Display name' names no secret: its value is masked or redacted "
            "in every run log",
            "step 1.1.4 valueOverride 'Owner' reads ${SKYCRAFT_TEST_DISPLAY}, which is neither an address "
            "variable nor the tenant prefix, and 'Owner' names no secret: its value is masked or redacted "
            "in every run log"])

    def test_a_placeholder_reads_only_an_address_or_the_tenant_prefix(self) -> None:
        # A placeholder fills any label, so a secret's variable is a problem there too.
        rec = {"placeholders": {"[yourtenant]": "${SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX}",
                                "[password]": "${SKYCRAFT_TEST_PASSWORD}", "[owner]": "${SKYCRAFT_TEST_OWNER}-x"},
               "steps": {"1.1.2": {"valueOverrides": {"Password": "${SKYCRAFT_TEST_PASSWORD}"}}}}
        self.assertEqual(recording.env_override_problems(rec), [
            "placeholder '[password]' reads ${SKYCRAFT_TEST_PASSWORD}, which is neither an address variable nor "
            "the tenant prefix: a placeholder fills any label, and its value is masked or redacted in every run log",
            "placeholder '[owner]' reads ${SKYCRAFT_TEST_OWNER}, which is neither an address variable nor "
            "the tenant prefix: a placeholder fills any label, and its value is masked or redacted in every run log"])


class TagActionTests(unittest.TestCase):
    """A tag's value is decided as a field's is (field_action, #210): its name is the key of its
    valueOverride, and a value that is no text to type is reported, never typed as written."""

    RECORDING = {"placeholders": {"[env]": "Production"},
                 "steps": {"2.1.3": {"valueOverrides": {"CostCenter": "[Leave blank]", "Owner": "Contoso-Admins"}}}}

    def action(self, name: str, value: str) -> tuple[str, str]:
        return recording.tag_action(self.RECORDING, {"id": "2.1.3"}, {"kind": "tag", "name": name, "value": value})

    def test_a_literal_value_is_typed_with_placeholders_and_overrides(self) -> None:
        self.assertEqual(self.action("Project", "SkyCraft"), ("type", "SkyCraft"))
        self.assertEqual(self.action("Environment", "[env]"), ("type", "Production"))
        self.assertEqual(self.action("Owner", "SkyCraft-Admins"), ("type", "Contoso-Admins"))

    def test_a_value_that_is_no_text_to_type_is_not_typed(self) -> None:
        self.assertEqual(self.action("CostCenter", "IT-001"), ("skip", "[Leave blank]"))
        self.assertEqual(self.action("Name", "skycraft-[uniqueID]"), ("unresolved", "skycraft-[uniqueID]"))
        self.assertEqual(self.action("Note", "[Leave blank]"), ("unresolved", "[Leave blank]"))
        self.assertEqual(self.action("Owner2", 'Click the "..." button'), ("instruction", 'Click the "..." button'))


class SkipReasonTests(unittest.TestCase):
    """'"skip": "<reason>"' on a step entry (#200): the reason, or an error, never a silent
    'not skipped' that would perform the step the recording meant to leave out."""

    def recording(self, entry: dict) -> dict:
        return {"steps": {"9.9.1": entry}}

    def test_no_entry_or_no_key_is_no_skip(self) -> None:
        self.assertIsNone(skip_reason({"steps": {}}, "9.9.1"))
        self.assertIsNone(skip_reason(self.recording({"labels": {}, "result": None}), "9.9.1"))

    def test_the_reason_is_returned_stripped(self) -> None:
        self.assertEqual(skip_reason(self.recording({"skip": "  Conceptual: no Portal path \n"}), "9.9.1"),
                         "Conceptual: no Portal path")

    def test_a_reason_without_text_or_not_a_string_raises(self) -> None:
        for value in ("", "  \t", None, 0, 1, True, False, [], ["optional"], {}):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "step 9.9.1: 'skip' must be"):
                skip_reason(self.recording({"skip": value}), "9.9.1")


class SubscriptionStepsTests(unittest.TestCase):
    """The steps a run performs whose labels name the run's subscription as '[yoursubscription]'
    (#342): without the subscription's name the run cannot find, or redact, it."""

    @staticmethod
    def steps(*labels_by_step: tuple[str, bool, list[str]]) -> dict:
        return {"steps": [{"id": step, "portal": portal, "items": [{"kind": "navigation", "labels": labels}]}
                          for step, portal, labels in labels_by_step]}

    def test_a_portal_step_with_the_token_in_a_label_needs_the_name(self) -> None:
        steps = self.steps(("9.9.1", True, ["Subscriptions"]), ("9.9.2", True, ["Cost analysis", "[yoursubscription]"]),
                           ("9.9.3", True, ["[yoursubscription] | Overview"]))
        self.assertEqual(recording.subscription_steps(steps, {"steps": {}}), ["9.9.2", "9.9.3"])

    def test_a_step_without_a_portal_part_or_skipped_by_the_recording_does_not(self) -> None:
        steps = self.steps(("9.9.1", False, ["[yoursubscription]"]), ("9.9.2", True, ["[yoursubscription]"]))
        self.assertEqual(recording.subscription_steps(steps, {"steps": {"9.9.2": {"skip": "Optional"}}}), [])
        self.assertEqual(recording.subscription_steps(self.steps(("9.9.1", True, ["[yourtenant]"])), {"steps": {}}),
                         [])


class AccountNameTests(unittest.TestCase):
    """The signed-in account's display name (#745): '[youraccount]' in a label, the name in every
    place the run writes. A made-up name."""

    NAME = "Zara Testname"
    ENV = {recording.ACCOUNT_ENV: NAME}

    def test_the_redactor_masks_the_name_and_the_guest_mark_and_restores_it(self) -> None:
        redactor = Redactor(DOMAIN, TENANT, account_name=self.NAME)
        for text, redacted in ((f"{self.NAME}(Guest)", "[youraccount](Guest)"),
                               (f"{self.NAME} | Overview", "[youraccount] | Overview"),
                               (f"{self.NAME.upper()}", "[youraccount]"),
                               (f"{self.NAME}son", f"{self.NAME}son")):          # not a whole word
            with self.subTest(text=text):
                self.assertEqual(redactor.redact(text), redacted)
        self.assertEqual(redactor.restore("[youraccount]"), self.NAME)
        self.assertIn("[youraccount]", Redactor.TOKENS)
        self.assertIn("[youraccount]", recording.REDACTION_TOKENS)

    def test_a_name_too_short_to_redact_is_not_a_token(self) -> None:
        self.assertEqual(Redactor(DOMAIN, TENANT, account_name="Al").restore("[youraccount]"), "[youraccount]")

    def test_the_name_is_a_typed_secret_whether_or_not_a_recording_refers_to_it(self) -> None:
        with mock.patch.dict(os.environ, self.ENV, clear=True):
            secrets = recording.typed_secrets({"placeholders": {}, "steps": {}}, {"steps": []})
            self.assertEqual(recording.account_display_name(), self.NAME)
        self.assertEqual(secrets, {self.NAME})
        self.assertEqual(recording.scrub(f"typed {self.NAME}", Redactor(DOMAIN, TENANT), secrets), "typed [secret]")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(recording.account_display_name(), "")

    def test_a_recording_may_not_read_the_variable(self) -> None:
        ref = "${" + recording.ACCOUNT_ENV + "}"
        rec = {"placeholders": {"[me]": ref}, "steps": {"4.4.7": {"valueOverrides": {"Search": ref}}}}
        self.assertEqual(len(recording.env_override_problems(rec)), 2)

    def test_the_steps_that_need_the_name_are_the_performed_portal_steps_with_the_token(self) -> None:
        steps = SubscriptionStepsTests.steps(("9.9.1", True, ["[yoursubscription]"]), ("9.9.2", True, ["[youraccount]"]),
                                             ("9.9.3", False, ["[youraccount]"]), ("9.9.4", True, ["[youraccount]"]))
        self.assertEqual(recording.account_steps(steps, {"steps": {"9.9.4": {"skip": "Optional"}}}), ["9.9.2"])


class LateLabelTests(unittest.TestCase):
    """'"lateLabels": {"<label>": <minutes>}' on a step entry (#342): how long a view that lists the
    label only later is refreshed for. Whole minutes from 1 to 60, never a silent 'no wait'."""

    def recording(self, late: object) -> dict:
        return {"steps": {"9.9.1": {"lateLabels": late}, "9.9.2": {"labels": {}}}}

    def test_the_minutes_of_a_label_are_returned(self) -> None:
        recording = self.recording({"Require-Environment-Tag-RG": 30})
        self.assertEqual(late_minutes(recording, "9.9.1", "Require-Environment-Tag-RG"), 30)
        self.assertIsNone(late_minutes(recording, "9.9.1", "Enforce-Project-Tag"))
        self.assertIsNone(late_minutes(recording, "9.9.2", "Require-Environment-Tag-RG"))
        self.assertIsNone(late_minutes(recording, "9.9.3", "Require-Environment-Tag-RG"))
        self.assertEqual(late_label_problems(recording), [])

    def test_a_late_label_of_zero_or_of_text_is_refused(self) -> None:
        for value in (0, -5, 61, 1.5, "30", "", None, True, False, [30]):
            with self.subTest(minutes=value):
                problems = late_label_problems(self.recording({"Require-Environment-Tag-RG": value}))
                self.assertEqual(len(problems), 1)
                self.assertIn("step 9.9.1: 'lateLabels' 'Require-Environment-Tag-RG' must be", problems[0])
        for edge in (1, 60):
            self.assertEqual(late_label_problems(self.recording({"A": edge})), [])
        for late in ([], ["A"], "A", 30, None):
            with self.subTest(late=late):
                self.assertEqual(len(late_label_problems(self.recording(late))), 1)
        self.assertEqual(late_label_problems(self.recording({})), [])

    def test_a_late_label_that_is_no_label_of_its_step_is_refused_with_the_steps(self) -> None:
        # The block review of #640: a typo in the key read as 'wait for nothing'.
        steps = {"steps": [{"id": "9.9.1", "items": [
            {"kind": "navigation", "labels": ["Compliance", "Require-Environment-Tag-RG"], "line": 3}]}]}
        self.assertEqual(late_label_problems(self.recording({"Require-Environment-Tag-RG": 30}), steps), [])
        self.assertEqual(late_label_problems(self.recording({"Require-Enviroment-Tag-RG": 30}), steps),
                         ["step 9.9.1: 'lateLabels' 'Require-Enviroment-Tag-RG' is not a label of the step"])
        self.assertEqual(late_label_problems(self.recording({"Require-Enviroment-Tag-RG": 30})), [])   # no steps


class ViewBladeTests(unittest.TestCase):
    """The blade part of a recorded view (#207): what a step's start is compared by."""

    def test_a_view_address_keeps_the_extension_the_blade_and_its_menu_entry(self) -> None:
        portal = "https://portal.azure.com/#"
        for view, blade in (
                ("view/Microsoft_AAD_IAM/GroupDetailsMenuBlade/~/Members/groupId/<id>",
                 "Microsoft_AAD_IAM/GroupDetailsMenuBlade/~/Members"),
                ("view/Microsoft_AAD_IAM/ActiveDirectoryMenuBlade/~/Overview",
                 "Microsoft_AAD_IAM/ActiveDirectoryMenuBlade/~/Overview"),
                ("view/Microsoft_AAD_UsersAndTenants/UserProfileMenuBlade/~/overview/userId/<id>/hidePreviewBanner~/true",
                 "Microsoft_AAD_UsersAndTenants/UserProfileMenuBlade/~/overview"),
                ("view/Microsoft_AAD_UsersAndTenants/InviteUser.ReactView/tenantType/AAD",
                 "Microsoft_AAD_UsersAndTenants/InviteUser.ReactView"),
                ("view/Microsoft_AAD_IAM/AddGroup.ReactView", "Microsoft_AAD_IAM/AddGroup.ReactView"),
                ("blade/Microsoft_AAD_IAM/GroupsManagementMenuBlade/~/AllGroups",
                 "Microsoft_AAD_IAM/GroupsManagementMenuBlade/~/AllGroups")):
            with self.subTest(view=view):
                self.assertEqual(view_blade(portal + view), blade)

    def test_any_other_address_is_its_whole_fragment(self) -> None:
        resource = ("resource/subscriptions/<id>/resourceGroups/dev-skycraft-swc-rg/providers/"
                    "Microsoft.Network/loadBalancers/dev-skycraft-swc-lb/backendPools")
        self.assertEqual(view_blade("https://portal.azure.com/#" + resource), resource)
        self.assertEqual(view_blade("https://portal.azure.com/#home"), "home")

    def test_a_browse_blade_keeps_the_resource_type_it_lists(self) -> None:
        portal = "https://portal.azure.com/#view/HubsExtension/"
        for view, blade in (
                ("BrowseResource.ReactView/resourceType/Microsoft.Network%2FloadBalancers",
                 "HubsExtension/BrowseResource.ReactView/resourceType/Microsoft.Network%2FloadBalancers"),
                ("BrowseResource/resourceType/Microsoft.Network%2FvirtualNetworks/filter/x",
                 "HubsExtension/BrowseResource/resourceType/Microsoft.Network%2FvirtualNetworks"),
                ("BrowseResource/resourceType/Microsoft.Network/loadBalancers",      # a plain '/'
                 "HubsExtension/BrowseResource/resourceType/Microsoft.Network/loadBalancers"),
                ("BrowseResourceGroups.ReactView", "HubsExtension/BrowseResourceGroups.ReactView")):
            with self.subTest(view=view):
                self.assertEqual(view_blade(portal + view), blade)
        # Any other blade's inputs are still left out.
        self.assertEqual(view_blade("https://portal.azure.com/#view/Other/Blade/resourceType/x"), "Other/Blade")

    def test_same_blade_ignores_case_and_a_trailing_overview(self) -> None:
        lb = "resource/subscriptions/<id>/resourceGroups/dev-rg/providers/Microsoft.Network/loadBalancers/dev-lb"
        self.assertTrue(same_blade(lb, lb + "/overview"))
        self.assertTrue(same_blade(lb + "/Overview", lb.upper()))
        self.assertTrue(same_blade("Microsoft_AAD_IAM/ActiveDirectoryMenuBlade/~/Overview",
                                   "Microsoft_AAD_IAM/ActiveDirectoryMenuBlade"))
        self.assertFalse(same_blade("Microsoft_AAD_IAM/GroupDetailsMenuBlade/~/Members",
                                    "Microsoft_AAD_IAM/GroupDetailsMenuBlade"))
        self.assertFalse(same_blade(lb, lb + "/backendPools"))
        self.assertFalse(same_blade("HubsExtension/BrowseResource/resourceType/Microsoft.Network%2FloadBalancers",
                                    "HubsExtension/BrowseResource/resourceType/Microsoft.Network%2FvirtualNetworks"))

    def test_no_view_or_an_empty_fragment_is_no_blade(self) -> None:
        for view in (None, "https://portal.azure.com/#", "https://portal.azure.com/"):
            with self.subTest(view=view):
                self.assertIsNone(view_blade(view))

    def test_a_redacted_view_gives_a_redacted_blade_and_one_with_personal_data_none(self) -> None:
        redactor = Redactor(DOMAIN, TENANT)
        view = redactor.view_url(f"https://portal.azure.com/#@{DOMAIN}/view/Domains/DomainMenuBlade/~/Overview"
                                 f"/name/{DOMAIN}?x=1")
        self.assertEqual(view_blade(view), "Domains/DomainMenuBlade/~/Overview")
        self.assertIsNone(view_blade(redactor.view_url(
            "https://portal.azure.com/#view/UserBlade/upn/someone%40example.com")))


class StartBladeTests(unittest.TestCase):
    """'"startBlade": "<blade>"' in a step entry (#207): optional; absent is 'not recorded yet'."""

    def recording(self, **entry) -> dict:
        return {"steps": {"1.1.6": entry}}

    def test_no_entry_no_key_or_null_is_not_recorded(self) -> None:
        self.assertIsNone(start_blade({"steps": {}}, "1.1.6"))
        self.assertIsNone(start_blade(self.recording(labels={}), "1.1.6"))
        self.assertIsNone(start_blade(self.recording(startBlade=None), "1.1.6"))

    def test_the_blade_is_returned_as_recorded(self) -> None:
        blade = "Microsoft_AAD_IAM/GroupsManagementMenuBlade/~/AllGroups"
        self.assertEqual(start_blade(self.recording(startBlade=blade), "1.1.6"), blade)

    def test_a_blade_without_text_or_not_a_string_raises(self) -> None:
        for value in ("", "   ", True, 1, ["Microsoft_AAD_IAM/AddGroup.ReactView"]):
            with self.subTest(value=value), self.assertRaisesRegex(
                    ValueError, r"^step 1\.1\.6: 'startBlade' must be the blade part of a Portal view, a non-empty string"):
                start_blade(self.recording(startBlade=value), "1.1.6")


class RejectedCandidatesTests(unittest.TestCase):
    def test_drops_addresses_guids_and_the_chosen_name(self) -> None:
        candidates = [Candidate("button", "New group"), Candidate("button", "New user"),
                      Candidate("link", f"admin@{DOMAIN}"),
                      Candidate("link", "11111111-2222-3333-4444-555555555555"),
                      Candidate("tab", "Groups")]
        rejected = rejected_candidates(candidates, "+ New group", "New group")
        self.assertEqual(sorted(rejected), sorted(['button "New user"', 'tab "Groups"']))

    def test_drops_table_cells_which_hold_user_data(self) -> None:
        candidates = [Candidate("cell", "Malfurion Stormrage"), Candidate("cell", "New group members"),
                      Candidate("button", "New user")]
        self.assertEqual(rejected_candidates(candidates, "+ New group", None), ['button "New user"'])

    def test_keeps_at_most_twenty_most_similar_first(self) -> None:
        candidates = [Candidate("button", f"Unrelated thing {i}") for i in range(30)]
        candidates.insert(17, Candidate("button", "New groups"))
        rejected = rejected_candidates(candidates, "+ New group", None)
        self.assertEqual(len(rejected), 20)
        self.assertEqual(rejected[0], 'button "New groups"')

    # Example data only: the lab's fictional names and contoso (#317).

    def test_keeps_the_portals_labels_of_every_label_role(self) -> None:
        labels = [Candidate("button", "Add members"), Candidate("link", "Groups | All groups"),
                  Candidate("menuitem", "Delete"), Candidate("tab", "Enterprise applications"),
                  Candidate("heading", "Add members"), Candidate("textbox", "Group name"),
                  Candidate("combobox", "Group type"), Candidate("checkbox", "Select all"),
                  Candidate("radio", "Assigned"), Candidate("switch", "Enable"),
                  Candidate("button", "Close content 'Add members'", count=2)]
        self.assertEqual(sorted(rejected_candidates(labels, "Malfurion Stormrage", None)),
                         sorted(str(c) for c in labels))

    def test_keeps_a_field_label_with_the_portals_decorations(self) -> None:
        # An info icon's ' information' and a required field's ' *' (#244) decorate the Portal's
        # own label, not a row's data.
        labels = [Candidate("textbox", "Email information *"), Candidate("button", "Group name information")]
        self.assertEqual(sorted(rejected_candidates(labels, "Email", None)), sorted(str(c) for c in labels))

    def test_drops_a_list_rows_check_box_whose_name_is_the_rows_data(self) -> None:
        for name in ("Select row Illidan Stormrage", "select row Contoso Reporting", "Select row ",
                     "Select row", "  Select row Khadgar Archmage"):
            with self.subTest(name=name):
                self.assertEqual(rejected_candidates([Candidate("checkbox", name), Candidate("button", "Add")],
                                                     "Malfurion Stormrage", None), ['button "Add"'])

    def test_drops_the_row_prefix_in_any_role(self) -> None:
        candidates = [Candidate("button", "Select row Chromie Timewalker"),
                      Candidate("link", "Select row Contoso Reporting"), Candidate("tab", "Basics")]
        self.assertEqual(rejected_candidates(candidates, "Chromie Timewalker", None), ['tab "Basics"'])

    def test_keeps_a_name_that_only_starts_like_the_row_prefix(self) -> None:
        candidates = [Candidate("button", "Select rows to compare"), Candidate("button", "Selection")]
        self.assertEqual(sorted(rejected_candidates(candidates, "Select", None)),
                         sorted(['button "Select rows to compare"', 'button "Selection"']))

    def test_drops_every_element_inside_a_list_row(self) -> None:
        # aria_lines (run.py) marks an element inside a row of a table or grid, not in a column
        # header: its name is the row's data, whatever its role.
        candidates = [Candidate("link", "Malfurion Stormrage", in_entry=True),
                      Candidate("checkbox", "Khadgar Archmage", in_entry=True),
                      Candidate("button", "More actions", in_entry=True),
                      Candidate("link", "Users"), Candidate("button", "Name")]
        self.assertEqual(sorted(rejected_candidates(candidates, "Malfurion Stormrage", None)),
                         sorted(['link "Users"', 'button "Name"']))

    def test_drops_the_entries_of_lists_and_trees(self) -> None:
        # A drop-down's or the global search's options and a tree's items name resources and
        # directory objects, as a table's cells do.
        candidates = [Candidate("option", "Illidan Stormrage"), Candidate("option", "dev-skycraft-swc-rg"),
                      Candidate("treeitem", "Contoso Root Group"), Candidate("cell", "Chromie Timewalker"),
                      Candidate("gridcell", "Khadgar Archmage"), Candidate("row", "Khadgar Archmage"),
                      Candidate("button", "Add")]
        self.assertEqual(rejected_candidates(candidates, "Khadgar Archmage", None), ['button "Add"'])

    def test_drops_a_name_that_repeats_a_list_entrys_name(self) -> None:
        # aria_lines (run.py) marks a name that holds an entry's on screen (EntryNames): a picker's
        # 'Remove <user>' button, a profile blade's heading, a breadcrumb.
        candidates = [Candidate("button", "Remove Khadgar Archmage", names_entry=True),
                      Candidate("heading", "Chromie Timewalker | Overview", names_entry=True),
                      Candidate("link", "Chromie Timewalker", names_entry=True), Candidate("link", "Users")]
        self.assertEqual(rejected_candidates(candidates, "Khadgar Archmage", None), ['link "Users"'])

    def test_a_candidate_is_a_label_only_with_a_label_role_and_no_row_or_tenant_data(self) -> None:
        self.assertTrue(recording.is_portal_label(Candidate("button", "New group")))
        self.assertFalse(recording.is_portal_label(Candidate("option", "New group")))
        self.assertFalse(recording.is_portal_label(Candidate("checkbox", "Select row Illidan Stormrage")))
        self.assertFalse(recording.is_portal_label(Candidate("link", "Illidan Stormrage", in_entry=True)))
        self.assertFalse(recording.is_portal_label(Candidate("button", "Remove Illidan Stormrage", names_entry=True)))
        self.assertFalse(recording.is_portal_label(Candidate("link", f"admin@{DOMAIN}")))
        self.assertFalse(recording.is_portal_label(Candidate("link", "11111111-2222-3333-4444-555555555555")))


class EntryNamesTests(unittest.TestCase):
    """EntryNames: whether a name holds a list entry's name on screen, as whole words, regardless
    of case and punctuation, from ENTRY_NAME_MIN characters on (#317). Example data only: the
    lab's fictional names and contoso."""

    def test_a_name_holds_an_entry_as_whole_words_in_any_case_and_punctuation(self) -> None:
        entries = recording.EntryNames(["Illidan Stormrage", "dev-skycraft-swc-rg", "Contoso Reporting"])
        for name in ("Illidan Stormrage", "Remove Illidan Stormrage", "illidan stormrage | Overview",
                     "Home > Users > Illidan  Stormrage", "Delete dev-skycraft-swc-rg", "CONTOSO REPORTING (2)"):
            with self.subTest(name=name):
                self.assertTrue(entries.held_by(name))
        for name in ("Illidan", "Stormrage Illidan", "Illidan Stormrages", "dev-skycraft-swc", "Contoso",
                     "New group", ""):
            with self.subTest(name=name):
                self.assertFalse(entries.held_by(name))

    def test_an_entry_name_shorter_than_the_minimum_is_not_looked_for(self) -> None:
        self.assertEqual(recording.ENTRY_NAME_MIN, 6)
        short = recording.EntryNames(["All", "None", "Yes", "Name", "Owner", "Users", "Group", "Li Wa"])
        for name in ("Groups | All groups", "Select all", "None", "Owner", "Users", "Add Group", "Li Wa"):
            with self.subTest(name=name):
                self.assertFalse(short.held_by(name))
        self.assertTrue(recording.EntryNames(["Li Wei"]).held_by("Remove Li Wei"))     # six characters
        self.assertTrue(recording.EntryNames(["Groups"]).held_by("Groups | All groups"))

    def test_no_entries_hold_nothing(self) -> None:
        self.assertFalse(recording.EntryNames([]).held_by("Illidan Stormrage"))
        self.assertFalse(recording.EntryNames(["", "  ", "--"]).held_by("Illidan Stormrage"))

    def test_an_entry_name_of_more_than_the_maximum_words_is_not_looked_for(self) -> None:
        # A row's whole text: its cells are entries of their own.
        self.assertEqual(recording.ENTRY_WORDS_MAX, 12)
        twelve = " ".join(f"word{i}" for i in range(12))
        thirteen = twelve + " word12"
        entries = recording.EntryNames([twelve, thirteen, "Illidan Stormrage"])
        self.assertTrue(entries.held_by(f"Remove {twelve}"))
        self.assertTrue(entries.held_by(f"{thirteen} and Illidan Stormrage"))
        self.assertFalse(recording.EntryNames([thirteen]).held_by(thirteen))

    def test_held_by_looks_at_no_more_than_entry_words_max_words_per_word_of_the_name(self) -> None:
        # #317, counted in steps rather than timed: a name of 1,001 words against rows of 1,001
        # words (too long to be looked for) and 1,000 cells that share ENTRY_WORDS_MAX - 1 words
        # with the name from every one of its words, so that nearly every walk goes the whole
        # window before it fails.
        window = recording.ENTRY_WORDS_MAX
        vocabulary = [f"w{i}" for i in range(1_000)]
        rows = [" ".join(vocabulary) + f" r{i}" for i in range(10)]
        cells = [" ".join(vocabulary[k:k + window - 1] + ["zz"]) for k in range(1_000)]
        entries = recording.EntryNames(rows + cells)
        name = " ".join(vocabulary) + " c0"
        self.assertFalse(entries.held_by(name))
        words = len(recording.entry_words(name))
        self.assertLessEqual(entries.steps, window * words)
        self.assertGreaterEqual(entries.steps, window * (words - window))     # the window is reached
        self.assertTrue(entries.held_by(f"{name} {cells[500]}"))               # and a cell is still found

    def test_a_shorter_entry_inside_a_longer_one_is_found_on_the_way(self) -> None:
        entries = recording.EntryNames(["Illidan Stormrage", "Illidan Stormrage Guest Contoso"])
        self.assertTrue(entries.held_by("Illidan Stormrage Guest"))
        self.assertFalse(entries.held_by("Illidan Guest Contoso"))


class WriteJsonTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = self.tmp / "state.json"

    def test_a_replace_blocked_for_a_moment_is_retried(self) -> None:
        real_replace = os.replace
        calls = []

        def replace(source, target):
            calls.append(target)
            if len(calls) <= 2:          # an antivirus scanner holds the file twice
                raise PermissionError(5, "Access is denied")
            real_replace(source, target)

        with mock.patch.object(recording.os, "replace", replace), \
                mock.patch.object(recording.time, "sleep") as sleep:
            write_json(self.path, {"a": 1})
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"a": 1})
        self.assertEqual((len(calls), sleep.call_count), (3, 2))
        self.assertFalse((self.tmp / "state.json.tmp").exists())

    def test_a_replace_that_stays_blocked_raises(self) -> None:
        with mock.patch.object(recording.os, "replace", side_effect=PermissionError(5, "Access is denied")) as replace, \
                mock.patch.object(recording.time, "sleep") as sleep, self.assertRaises(PermissionError):
            write_json(self.path, {"a": 1})
        self.assertEqual((replace.call_count, sleep.call_count),
                         (recording.REPLACE_ATTEMPTS, recording.REPLACE_ATTEMPTS - 1))



class RunLogTextTests(unittest.TestCase):
    """What a run log keeps of an error or a free text (#212): its first line, without the
    Playwright call log, typed values or element values, and redacted (recording.scrub)."""

    # The formats Playwright 1.63 raises (playwright/_impl/_helper.py parse_error and
    # _connection.py format_call_log: '<api>: <message>' + '\nCall log:\n' + its lines).
    TIMEOUT = ('Locator.fill: Timeout 8000ms exceeded.\nCall log:\n'
               '  - waiting for get_by_role("textbox", name="Password")\n'
               '    - locator resolved to <input id="p" readonly type="password" value="Qx7!fake-generated"/>\n'
               '    - fill("LoveAzeroth!2004")\n  - attempting fill action\n'
               '    2 × waiting for element to be visible, enabled and editable\n'
               '      - element is not editable\n')
    STRICT = ('Locator.fill: Error: strict mode violation: get_by_label("Password") resolved to 2 elements:\n'
              '    1) <input value="Qx7!fake-generated" aria-label="Password"/> aka get_by_role("textbox").first\n'
              '    2) <input value="b" aria-label="Password"/> aka get_by_role("textbox").nth(1)\n\n'
              'Call log:\n  - waiting for get_by_label("Password")\n')

    def setUp(self) -> None:
        self.redactor = Redactor(DOMAIN, TENANT, {TOKEN: "me@example.com"})

    def test_one_line_keeps_the_first_line_and_drops_the_call_log(self) -> None:
        self.assertEqual(recording.one_line(self.TIMEOUT), "Locator.fill: Timeout 8000ms exceeded.")
        self.assertEqual(recording.one_line(self.STRICT),
                         'Locator.fill: Error: strict mode violation: get_by_label("Password") resolved to 2 elements:')
        self.assertEqual(recording.one_line("\n  not found  \nmore"), "not found")
        self.assertEqual(recording.one_line("Call log:\n  - fill(\"x\")"), "")

    def scrub(self, text: str, secrets=frozenset(), redactor=None, whole=False) -> str:
        return recording.scrub(text, redactor or self.redactor, set(secrets), whole=whole)

    def test_scrub_masks_a_typed_value_and_an_element_value_in_the_first_line(self) -> None:
        text = 'Locator.fill: fill("LoveAzeroth!2004") failed on <input type="password" value="Qx7!fake-generated"/>'
        self.assertEqual(self.scrub(text),
                         'Locator.fill: fill("[typed]") failed on <input type="password" value="[value]"/>')
        self.assertEqual(self.scrub("type('a\\'b') then prefill(\"c\\\"d\")"),
                         "type(\"[typed]\") then prefill(\"[typed]\")")
        # Another attribute holding '>' does not hide the value.
        self.assertEqual(self.scrub('<input aria-label="a > b" value="Qx7!fake-generated"> and value=bare'),
                         '<input aria-label="a > b" value="[value]"> and value="[value]"')
        self.assertEqual(self.scrub('<input aria-label="a > b" value=Qx7!fake>'), '<input aria-label="a > b" value="[value]">')
        self.assertEqual(self.scrub("value '[Leave blank]' is an instruction"),
                         "value '[Leave blank]' is an instruction")        # the runner's own words stay

    def test_error_text_is_the_type_and_the_first_line(self) -> None:
        timeout = type("TimeoutError", (Exception,), {})
        self.assertEqual(recording.error_text(timeout(self.TIMEOUT)),
                         "TimeoutError: Locator.fill: Timeout 8000ms exceeded.")
        self.assertEqual(recording.error_text(LookupError("")), "LookupError")

    def test_scrub_redacts_tenant_data_object_ids_and_secrets_on_one_line(self) -> None:
        text = (f"LookupError: option 'malfurion.stormrage@{DOMAIN}' not found in {TENANT}, group "
                "9f8e7d6c-5b4a-4c3d-8e2f-1a0b9c8d7e6f (9F8E7D6C5B4A4C3D8E2F1A0B9C8D7E6F) for me@example.com, "
                "typed LoveAzeroth!2004\nCall log:\n  - <input value=\"Qx7!fake-generated\">")
        self.assertEqual(recording.scrub(text, self.redactor, {"LoveAzeroth!2004"}),
                         "LookupError: option 'malfurion.stormrage@[tenantdomain]' not found in [tenantid], group "
                         f"<id> (<id>) for {TOKEN}, typed [secret]")
        self.assertIsNone(recording.scrub(None, self.redactor, set()))

    def test_scrub_is_idempotent(self) -> None:
        secrets = {"LoveAzeroth!2004", "secret"}
        redactor = Redactor("tenantname.onmicrosoft.com", TENANT, {TOKEN: "me@example.com"},
                            tenant_name="tenantname")
        for text in (self.TIMEOUT, self.STRICT, f"Contoso admin@{DOMAIN} {TENANT} LoveAzeroth!2004",
                     "tenantname [tenantname] [yourtenant] <id> [secret] secret ${SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL}",
                     "plain text"):
            for r in (self.redactor, redactor):
                with self.subTest(text=text, domain=r.domain):
                    once = recording.scrub(text, r, secrets)
                    self.assertEqual(recording.scrub(once, r, secrets), once)

    def test_redaction_leaves_its_own_tokens_alone(self) -> None:
        # A tenant named like a token used to turn '[tenantname]' into '[[tenantname]]' on a second pass.
        redactor = Redactor("tenantname.onmicrosoft.com", TENANT, tenant_name="tenantname")
        once = redactor.redact("tenantname and tenantname.onmicrosoft.com")
        self.assertEqual(once, "[tenantname] and [tenantdomain]")
        self.assertEqual(redactor.redact(once), once)

    def test_typed_secrets_are_the_values_of_secret_fields(self) -> None:
        steps = {"steps": [{"id": "1.1.2", "items": [
            {"kind": "field", "label": "User principal name", "value": "malfurion.stormrage@[yourtenant].onmicrosoft.com"},
            {"kind": "field", "label": "Auto-generate password", "value": "☐ Unchecked"},
            {"kind": "field", "label": "Password", "value": "LoveAzeroth!2004"},
            {"kind": "action", "labels": ["Password reset"]}]},
            {"id": "1.1.3", "items": [{"kind": "field", "label": "Password", "value": "LoveAzeroth!2004"},
                                      {"kind": "field", "label": "Client secret", "value": "[Leave blank]"}]},
            {"id": "1.1.4", "items": [{"kind": "field", "label": "Confirm password", "value": "Ignored!1"}]}]}
        rec = {"placeholders": {}, "steps": {"1.1.4": {"valueOverrides": {"Confirm password": "${SKYCRAFT_TEST_PASSWORD}"}}}}
        with mock.patch.dict(os.environ, {"SKYCRAFT_TEST_PASSWORD": "Fake!Override9"}):
            self.assertEqual(recording.typed_secrets(rec, steps), {"LoveAzeroth!2004", "Ignored!1", "Fake!Override9"})
        with mock.patch.dict(os.environ, {}, clear=True):          # an unset variable is left out, not raised
            self.assertEqual(recording.typed_secrets(rec, steps), {"LoveAzeroth!2004", "Ignored!1"})

    def test_a_password_that_holds_a_check_box_word_is_still_a_secret(self) -> None:
        passwords = {"Password": "No!Access2024", "Admin password": "Yes-Man#2024", "Key1": "on_call 42 Off"}
        steps = {"steps": [{"id": "1.1.2", "items": (
            [{"kind": "field", "label": label, "value": value} for label, value in passwords.items()]
            + [{"kind": "field", "label": "Confirm password", "value": "[from the environment]", "literal": False},
               {"kind": "field", "label": "Auto-generate password", "value": "☐ Unchecked"},
               {"kind": "field", "label": "Require password change", "value": "✅ Checked (or uncheck if already have Defender)"},
               {"kind": "field", "label": "Show password", "value": "leave unchecked"},
               {"kind": "field", "label": "Password writeback", "value": "☑ Checked"}])}]}
        rec = {"placeholders": {}, "steps": {"1.1.2": {"valueOverrides": {"Confirm password": "${SKYCRAFT_TEST_PASSWORD}"}}}}
        with mock.patch.dict(os.environ, {"SKYCRAFT_TEST_PASSWORD": "Off-Grid!99"}):
            self.assertEqual(recording.typed_secrets(rec, steps), set(passwords.values()) | {"Off-Grid!99"})
        for value in ("☐ Unchecked", "✅", "leave unchecked", "Disabled.", "☑ Checked (VMs will auto-register)"):
            with self.subTest(value=value):
                self.assertTrue(recording.only_checkbox_state(value))
        for value in ("No!Access2024", "Off-Grid!99", "On call", "Checked-In#7", ""):
            with self.subTest(value=value):
                self.assertFalse(recording.only_checkbox_state(value))

    def test_secret_fields_are_named_as_the_portal_labels_credentials(self) -> None:
        for label in ("Password", "Client secret", "Connection string", "Primary connection string", "SAS token",
                      "Blob SAS URL", "Shared access signature", "Access key", "Storage account key", "Primary key",
                      "key1", "Key 2", "Passphrase"):
            with self.subTest(label=label):
                self.assertIsNotNone(recording.SECRET_FIELD.search(label))
        for label in ("Key vault name", "Key type", "Display name", "Keyboard layout", "Saskatoon"):
            with self.subTest(label=label):
                self.assertIsNone(recording.SECRET_FIELD.search(label))

    def test_scrub_masks_credentials_in_connection_strings_and_sas_addresses(self) -> None:
        cases = {
            "DefaultEndpointsProtocol=https;AccountName=sa;AccountKey=abc+/def==;EndpointSuffix=core.windows.net":
                "DefaultEndpointsProtocol=https;AccountName=sa;AccountKey=[secret];EndpointSuffix=core.windows.net",
            "Endpoint=sb://ns.servicebus.windows.net/;SharedAccessKeyName=Root;SharedAccessKey=xyz=":
                "Endpoint=sb://ns.servicebus.windows.net/;SharedAccessKeyName=Root;SharedAccessKey=[secret]",
            "https://sa.blob.core.windows.net/c?sv=2022-11-02&sig=abc%2Bdef%3D&se=2026":
                "https://sa.blob.core.windows.net/c?sv=2022-11-02&sig=[secret]&se=2026",
            "Server=tcp:db;User ID=admin;Password=p@ss.w0rd;Encrypt=True":
                "Server=tcp:db;User ID=admin;Password=[secret];Encrypt=True",
        }
        for text, kept in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.scrub(text), kept)
        tree = ('- textbox "Connection string": AccountKey=abc\n- textbox "key1": abc\n'
                '- textbox "SAS token" [disabled]: sv=1\n- textbox "Key vault name": kv-skycraft')
        self.assertEqual(self.scrub(tree, whole=True),
                         '- textbox "Connection string": [secret]\n- textbox "key1": [secret]\n'
                         '- textbox "SAS token" [disabled]: [secret]\n- textbox "Key vault name": kv-skycraft')

    def test_scrub_masks_every_address_outside_the_tenant(self) -> None:
        self.assertEqual(self.scrub(f"Signed in as marcin.b@fabrikam.example, user malfurion@{DOMAIN}, guest "
                                    f"me@example.com, me_example.com#EXT#@{DOMAIN}, o'neil@sub.example.org"),
                         f"Signed in as <email>, user malfurion@[tenantdomain], guest {TOKEN}, "
                         f"{UPN_TOKEN}#EXT#@[tenantdomain], <email>")
        self.assertEqual(self.scrub("- button \"Account manager for Marcin (marcin@fabrikam.example)\"", whole=True),
                         "- button \"Account manager for Marcin (<email>)\"")
        # A quote before an address is not part of it.
        self.assertEqual(self.scrub("LookupError: option 'x@gmail.com' not found"),
                         "LookupError: option '<email>' not found")
        self.assertEqual(self.scrub("'o'neil@example.org'"), "'<email>'")

    def test_scrub_over_masks_what_only_looks_like_a_secret_an_address_or_a_call(self) -> None:
        # The known limits recording.scrub documents: masked, never leaked.
        self.assertEqual(self.scrub("Group@2x.png ResetPassword=true type('a') set value=x"),
                         '<email> ResetPassword=[secret] type("[typed]") set value="[value]"')

    def test_scrub_masks_ids_first_so_the_tenant_prefix_beside_one_goes_too(self) -> None:
        hex_id = "9f8e7d6c5b4a4c3d8e2f1a0b9c8d7e6f"
        encoded = "9f8e7d6c%2D5b4a%2d4c3d%2D8e2f%2D1a0b9c8d7e6f"
        cases = {
            f"contoso{hex_id}": "[yourtenant]<id>",
            f"{hex_id}-contoso": "<id>-contoso",
            f"{hex_id}contoso": f"{hex_id}contoso",    # 33 hex digits in a row: no id, no prefix
            f"group {encoded}": "group <id>",
            TENANT.replace("-", ""): "[tenantid]",
            TENANT.replace("-", "%2D"): "[tenantid]",
            TENANT.upper(): "[tenantid]",
        }
        for text, kept in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.scrub(text), kept)

    def test_scrub_masks_a_generated_resource_name_in_a_path(self) -> None:
        # A Policy assignment is named with 24 hex digits (made up here); the Portal's address and an
        # outline's '/url:' line carry it after its resource type (#342).
        name = "0123456789abcdef01234567"
        cases = {
            f"Page.goto: #view/assignmentId/%2Fproviders%2Fpolicyassignments%2F{name}/scopes~": (
                "Page.goto: #view/assignmentId/%2Fproviders%2Fpolicyassignments%2F<id>/scopes~"),
            f"- /url: /providers/Microsoft.Authorization/policyAssignments/{name.upper()}": (
                "- /url: /providers/Microsoft.Authorization/policyAssignments/<id>"),
            f"policyassignments%252F{name}%252F": "policyassignments%252F<id>%252F",
            f"name {name} outside a path": f"name {name} outside a path",       # no path segment: kept
            f"/x{name}": f"/x{name}",
            "/" + "1" * 19: "/" + "1" * 19,
        }
        for text, kept in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.scrub(text, whole=True), kept)
                self.assertEqual(self.scrub(kept, whole=True), kept)                # idempotent

    def test_scrub_masks_tenant_data_as_a_regular_expression_escapes_it(self) -> None:
        redactor = Redactor(DOMAIN, TENANT, {TOKEN: "me@example.com"}, tenant_name="Contoso Ltd")
        text = ('Locator.click: Error: strict mode violation: get_by_role("option", name=re.compile('
                r'r"^malfurion\.stormrage@contoso\.onmicrosoft\.com$", re.IGNORECASE)) resolved to 2 elements:')
        self.assertEqual(self.scrub(text, redactor=redactor),
                         'Locator.click: Error: strict mode violation: get_by_role("option", name=re.compile('
                         r'r"^malfurion\.stormrage@[tenantdomain]$", re.IGNORECASE)) resolved to 2 elements:')
        self.assertEqual(self.scrub(r"^me@example\.com$ ^me_example\.com\#EXT\#$ ^Contoso\ Ltd$", redactor=redactor),
                         rf"^{TOKEN}$ ^{UPN_TOKEN}\#EXT\#$ ^[tenantname]$")

    def test_scrub_masks_tenant_data_as_literal_pattern_escapes_it(self) -> None:
        # Since #244 a pattern for the browser escapes '/' as well (literal_pattern): a tenant name
        # with one must still be masked in an error that prints the pattern.
        redactor = Redactor(DOMAIN, TENANT, tenant_name="Northwind R/D Labs")
        escaped = recording.literal_pattern("Northwind R/D Labs")
        self.assertIn(r"\/", escaped)
        text = ('Locator.click: Error: strict mode violation: get_by_role("link", name=re.compile('
                f'r"^{escaped} Overview$", re.IGNORECASE)) resolved to 2 elements:')
        self.assertEqual(self.scrub(text, redactor=redactor),
                         'Locator.click: Error: strict mode violation: get_by_role("link", name=re.compile('
                         'r"^[tenantname] Overview$", re.IGNORECASE)) resolved to 2 elements:')
        self.assertEqual(redactor.redact_escaped(f"^{escaped}$"), "^[tenantname]$")
        self.assertEqual(redactor.redact_escaped(f"^{re.escape('Northwind R/D Labs')}$"), "^[tenantname]$")

    ADJACENT = ("contoso9f8e7d6c5b4a4c3d8e2f1a0b9c8d7e6f", "9f8e7d6c5b4a4c3d8e2f1a0b9c8d7e6fcontoso",
                "contoso<id>", "<id>contoso", "[tenantdomain]contoso", "contoso[secret]", "contoso<email>",
                'value="contoso"contoso', 'fill("contoso")contoso', "a@b.cocontoso", "contoso@b.co",
                "contoso.onmicrosoft.comcontoso", "AccountKey=contoso;contoso", "sig=[secret]x",
                f"{TENANT}contoso", "secretcontoso", "LoveAzeroth!2004contoso", "Contoso Ltdcontoso")

    def test_scrub_is_idempotent_for_text_beside_a_token(self) -> None:
        redactor = Redactor(DOMAIN, TENANT, {TOKEN: "me@example.com"}, tenant_name="Contoso Ltd")
        for text in self.ADJACENT:
            for whole in (False, True):
                with self.subTest(text=text, whole=whole):
                    once = self.scrub(text, {"LoveAzeroth!2004", "secret"}, redactor, whole)
                    self.assertEqual(self.scrub(once, {"LoveAzeroth!2004", "secret"}, redactor, whole), once)

    def test_scrub_is_idempotent_for_random_text(self) -> None:
        pieces = ["contoso", "Contoso Ltd", ".onmicrosoft.com", DOMAIN, TENANT, TENANT.replace("-", ""),
                  "9f8e7d6c-5b4a-4c3d-8e2f-1a0b9c8d7e6f", "9f8e7d6c", "%2D", "me@example.com", "me_example.com",
                  "#EXT#@", "@", ".", "-", "_", " ", "\n", '"', "'", "<", ">", "=", ";", "&", "\\", "(", ")",
                  "[tenantid]", "[yourtenant]", "<id>", "<email>", "[secret]", "[typed]", "[value]", TOKEN,
                  "fill(", "value=", "<input ", "AccountKey=", "sig=", "Password=", "Call log:",
                  "LoveAzeroth!2004", "secret", "x", "ab", "b.co", "%40", "re.escape", "\\."]
        generator = random.Random(212)
        redactor = Redactor(DOMAIN, TENANT, {TOKEN: "me@example.com"}, tenant_name="Contoso Ltd")
        for _ in range(3000):
            text = "".join(generator.choice(pieces) for _ in range(generator.randint(1, 12)))
            whole = generator.random() < 0.5
            once = self.scrub(text, {"LoveAzeroth!2004"}, redactor, whole)
            self.assertEqual(self.scrub(once, {"LoveAzeroth!2004"}, redactor, whole), once, repr(text))


class CheckboxStateTests(unittest.TestCase):
    """The guides write checkbox values with a mark and a word; the whole value never matched a
    single word, so '✅ Checked' used to be reported as 'not a checkbox state'."""

    def test_checked_forms(self):
        for value in ("✅ Checked", "✅", "Checked", "checked", "Enabled", "Yes", "On", "✔ Enabled",
                      "✅ Checked (or uncheck if already have Defender)", "☑ Checked (VMs will auto-register)"):
            with self.subTest(value=value):
                self.assertIs(recording.checkbox_state(value), True)

    def test_unchecked_forms(self):
        for value in ("❌ Unchecked", "☐ Unchecked", "☐", "Uncheck", "leave unchecked", "Disabled", "No", "Off",
                      "☐ Unchecked (no VMs in hub)"):
            with self.subTest(value=value):
                self.assertIs(recording.checkbox_state(value), False)

    def test_neither_or_both_is_none(self):
        for value in ("Leave default", "Standard_LRS", "", "Checked or unchecked"):
            with self.subTest(value=value):
                self.assertIsNone(recording.checkbox_state(value))


class RedactionTokenTests(unittest.TestCase):
    """The tokens a redaction writes (#211): a Portal name that holds one carries tenant or
    personal data, so run.py never proposes it as a guide's label."""

    def test_every_token_is_found_where_it_stands(self):
        for token in sorted(recording.REDACTION_TOKENS) + [TOKEN, UPN_TOKEN]:
            with self.subTest(token=token):
                self.assertEqual(recording.redaction_tokens(f"{token} | Overview"), [token])
        self.assertEqual(recording.redaction_tokens("[tenantname] users at <email> and <id>"),
                         ["[tenantname]", "<email>", "<id>"])

    def test_a_name_without_a_token_has_none(self):
        for text in ("View all 5 users", "+ New group", "[Leave blank]", "<your name>", "skycraft-[uniqueID]",
                     "$100", "${lowercase}", "", None):
            with self.subTest(text=text):
                self.assertEqual(recording.redaction_tokens(text), [])

    def test_yoursubscription_is_a_redaction_token(self):
        self.assertIn("[yoursubscription]", recording.REDACTION_TOKENS)
        self.assertIn(Redactor.SUBSCRIPTION, Redactor.TOKENS)
        self.assertEqual(recording.redaction_tokens("[yoursubscription] | Overview"), ["[yoursubscription]"])

    def test_every_token_constant_is_a_redaction_token(self):
        # A token constant added to recording.py, or to the Redactor, without adding it to
        # REDACTION_TOKENS would let a guide edit carry it.
        shape = re.compile(r"^\[[a-z]+\]$|^<[a-z]+>$")
        constants = {name: value for scope in (vars(recording), vars(Redactor)) for name, value in scope.items()
                     if isinstance(value, str) and shape.match(value)}
        self.assertGreaterEqual(set(constants), {"SECRET", "OBJECT_ID", "EMAIL", "TYPED", "VALUE",
                                                 "DOMAIN", "TENANT", "NAME", "PREFIX", "SUBSCRIPTION"})
        for name, value in constants.items():
            with self.subTest(name=name):
                self.assertIn(value, recording.REDACTION_TOKENS)

    def test_every_token_the_redactor_and_scrub_write_is_found(self):
        # The backstop for a token added later: whatever redact() and scrub() write must be found.
        redactor = Redactor(DOMAIN, TENANT, {TOKEN: "me@example.com"}, tenant_name="Contoso Ltd")
        text = (f"Contoso Ltd, contoso, admin@{DOMAIN}, {TENANT}, me@example.com, me_example.com#EXT#@{DOMAIN}, "
                '9f8e7d6c-5b4a-4c3d-8e2f-1a0b9c8d7e6f, someone@fabrikam.com, AccountKey=abc, fill("x"), value=y, '
                "Secret!1")
        scrubbed = recording.scrub(text, redactor, {"Secret!1"})
        written = set(re.findall(r"\[[^\]]+\]|<[^<>]+>|\$\{[^}]+\}", scrubbed))
        written |= {token for _, token, _ in redactor._pairs}
        self.assertGreaterEqual(written, {"[tenantname]", "[yourtenant]", "[tenantdomain]", "[tenantid]", TOKEN,
                                          UPN_TOKEN, "<id>", "<email>", "[secret]", "[typed]", "[value]"})
        for token in written:
            with self.subTest(token=token):
                self.assertEqual(recording.redaction_tokens(token), [token])


if __name__ == "__main__":
    unittest.main()
