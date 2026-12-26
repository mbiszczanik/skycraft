"""The guide drift runner's pure helpers: everything that touches the recording but not the
browser (issue #189).

run.py drives Chromium through Playwright and imports these; keeping them here lets the unit
tests (tools/guide-drift/tests/test_redact.py) run on the CI runner, which has no Playwright.

  Redactor             keeps the tenant domain, tenant id and guest addresses out of the
                       committed recording, and restores them when a recorded name is looked up;
                       its view_url leaves ids and generated resource names out of a view (#342)
  expand_env           expands '${NAME}' references from the environment at the moment of use
  env_secrets          the '${NAME}' references whose values are addresses (for the Redactor)
  missing_env          the '${NAME}' references the environment does not set
  resolve_value        a field value with the recording's placeholders and overrides applied
  prompt_value         the value the decider's prompt shows for a field: the one the runner
                       types, and where the recording changed it from the guide's (#210)
  tag_action           field_action for a tag item (#210)
  resource_name        a resource name of a navigation chain with the placeholders filled, or
                       None when a placeholder is left (#199)
  value_action         type it, leave it ('[Leave blank]'), or report an unresolved [token]
  field_action         what to do with a field item and the value to do it with: as above, or
                       report a value parse.py marked '"literal": false' that the recording
                       does not resolve (#202)
  checkbox_state       the check box state a field value names, if any
  EntryNames           the names of a screen's list entries, and whether a name holds one (#317)
  is_portal_label      whether a candidate's name is a label of the Portal's, not a list's or a
                       row's data (#317)
  rejected_candidates  the reference set of candidates not chosen: only the Portal's labels,
                       without tenant data (#317)
  skip_reason          why the recording skips a step ('"skip": "<reason>"', #200), or None
  late_minutes         how long the recording lets a view that lists a label only later be refreshed
                       for ('"lateLabels": {"<label>": <minutes>}', #342), or None
  late_label_problems  every 'lateLabels' entry that is not whole minutes from 1 to 60, or no label of its step (run.py
                       refuses to start on one, as for a skip without a reason)
  account_steps        the steps a run performs whose labels hold '[youraccount]' (#745)
  subscription_steps   the steps a run performs whose labels hold '[yoursubscription]' (run.py
                       refuses to start on one without the subscription's name, #342)
  view_blade           the blade part of a recorded view, what a step's start is compared by (#207)
  same_blade           whether two blades are the same, regardless of case and of a trailing
                       'overview' (#207)
  start_blade          the blade the recording says a step starts on ('"startBlade"', #207), or
                       None when it is not recorded yet
  write_json           writes the recording or the state file atomically
  one_line             the first line of a text, cut before a Playwright call log (#212)
  error_text           an exception before scrub: '<type>: <first line>' (#212)
  only_checkbox_state  whether a value is a check box state and nothing else (#212)
  typed_secrets        every value the runner types into a password or credential field (#212),
                       and every value read from the environment but an address and the tenant
                       prefix (#210)
  env_override_problems  a placeholder that reads a variable of neither kind, or a valueOverride
                       that reads one into a field that names no secret (#210)
  mask_secret_values   an accessibility snapshot with the value of a credential field masked (#212)
  scrub                a free text as a run log keeps it: one line (or every line of an
                       accessibility tree), secrets, credentials, object ids, tenant data,
                       other addresses, typed and element values as tokens; scrubbing twice
                       changes nothing (#212)
  redaction_tokens     the tokens of REDACTION_TOKENS (the Redactor's and scrub's) and the
                       '${NAME}' references in a text: a Portal name with one is never proposed
                       as a guide's label (#211)
"""
from __future__ import annotations

import datetime as dt
import difflib
import json
import os
import re
import time
import unicodedata
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import unquote, urlsplit

from decide import Candidate, decided_labels
from parse import BRACKET_TOKEN, value_is_literal

# '${NAME}', or '${NAME|upn}' for the guest user principal name form of an address (the
# Redactor writes that form; see Redactor.__init__).
ENV_REF = re.compile(r"\$\{(?P<name>[A-Z0-9_]+)(?P<upn>\|upn)?\}")
# The environment variables whose values a run log may show (#210); every other value read from
# the environment is a secret to it (typed_secrets). The tenant prefix, which Invoke-GuideDrift.ps1
# sets and the Redactor writes as '[yourtenant]', and the addresses the Redactor writes back as
# their '${NAME}' (env_secrets). A recording's placeholder reads no other variable, as it fills any
# label; its valueOverride reads one only into a field that names a secret (env_override_problems,
# tests/Guide-Drift-Recording.Tests.ps1).
TENANT_PREFIX_ENV = "SKYCRAFT_GUIDE_DRIFT_TENANT_PREFIX"
ADDRESS_ENV = frozenset({"SKYCRAFT_GUIDE_DRIFT_GUEST_EMAIL", "SKYCRAFT_GUIDE_DRIFT_ALERT_EMAIL"})
# The name of the run's subscription (#236), set by Invoke-GuideDrift.ps1 in subscription mode. Every
# recording inherits it for the Subscription field (SUBSCRIPTION_VALUE). Its value is identifying
# and no recording may read it: it is no ADDRESS_ENV or the tenant prefix, so env_override_problems
# refuses a placeholder or valueOverride that does, and typed_secrets masks it in every run log
# whether or not the recording refers to it.
SUBSCRIPTION_ENV = "SKYCRAFT_GUIDE_DRIFT_SUBSCRIPTION"
# The display name of the signed-in account (#745), set by Invoke-GuideDrift.ps1: the members pane
# lists it as 'Name(Guest) <address>', and the guide's 'Search for your own account' / 'Click your
# account' (parse.py's ACCOUNT_TOKEN, Redactor.ACCOUNT) are looked up by it. Like the subscription's
# name it is identifying: no recording may read it (env_override_problems), and typed_secrets masks
# it in every run log.
ACCOUNT_ENV = "SKYCRAFT_GUIDE_DRIFT_ACCOUNT"


def account_display_name() -> str:
    """The signed-in account's display name (ACCOUNT_ENV), '' when it is not set."""
    return os.environ.get(ACCOUNT_ENV, "").strip()
# The guides' spellings of the field's value: '[Your subscription]', '[Your Subscription]' and a
# bare 'Your subscription'; the whole value, in any case.
SUBSCRIPTION_VALUE = re.compile(r"\s*(?:\[\s*your subscription\s*\]|your subscription)\s*", re.IGNORECASE)


def env_names(recording: dict) -> set[str]:
    """The NAME of every '${NAME}' or '${NAME|upn}' the recording refers to."""
    return {m.group("name") for m in ENV_REF.finditer(json.dumps(recording))}


def expand_env(value: str) -> str:
    def replace(m: re.Match) -> str:
        name = m.group("name")
        if name not in os.environ:
            raise SystemExit(f"environment variable {name} is not set; the recording needs it")
        return os.environ[name].replace("@", "_") if m.group("upn") else os.environ[name]
    return ENV_REF.sub(replace, value)


def missing_env(recording: dict) -> list[str]:
    """Every ${NAME} the recording refers to that the environment does not set."""
    return sorted(name for name in env_names(recording) if name not in os.environ)


REPLACE_ATTEMPTS = 20
REPLACE_PAUSE_S = 0.05


def write_json(path: Path, data: dict) -> None:
    """Write `data` as indented UTF-8 JSON through a temporary file and os.replace, so Ctrl+C or
    a closed window mid-write never leaves a truncated recording or state file behind.

    On Windows, replacing a file that was replaced a moment ago can fail with PermissionError
    (WinError 5) while an antivirus scanner or the search indexer still holds it open. The
    replace is retried for about a second before the error is raised."""
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for attempt in range(1, REPLACE_ATTEMPTS + 1):
        try:
            os.replace(temp, path)
            return
        except PermissionError:
            if attempt == REPLACE_ATTEMPTS:
                raise
            time.sleep(REPLACE_PAUSE_S)


GUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
# A GUID written without hyphens: 32 hex digits that are not part of a longer run, also right
# after a percent-encoded character ('%2F' and the id).
HEX_ID = re.compile(r"(?:(?<=%[0-9a-fA-F]{2})|(?<![0-9a-fA-F]))[0-9a-fA-F]{32}(?![0-9a-fA-F])")
# A generated resource name in a path (#342): 20 or more hex digits, in either case, that make a
# whole path segment, after '/' or a percent-encoded one ('%2F', '%2f', double-encoded '%252F'),
# with no letter or digit after them, also none percent-encoded ('%61'). The Portal names a Policy
# assignment with 24 hex digits, and step 1.3.10's Compliance view carries it after
# 'policyassignments%2F'. Masked as OBJECT_ID with its '/' kept (Redactor.view_url, scrub); a run
# of fewer digits, or one inside a longer word, is kept.
RESOURCE_HEX_NAME = re.compile(r"(?P<sep>/|%(?:25)*2[fF])[0-9a-fA-F]{20,}(?![0-9A-Za-z])"
                               r"(?!%(?:25)*(?:3[0-9]|[46][1-9a-fA-F]|[57][0-9aA]))")
DECODE_ROUNDS = 5


def fully_decoded(text: str) -> str | None:
    """`text` percent-decoded until it stops changing (the Portal double-encodes blade inputs:
    '%2540' is '%40', then '@'), NFKC-normalised so that a fullwidth '＠' reads as '@'. None when
    it still changes after DECODE_ROUNDS rounds: such text is not to be trusted either way.
    tests/Guide-Drift-Recording.Tests.ps1 (Get-ViewUrlProblem) decodes the same way."""
    for _ in range(DECODE_ROUNDS):
        decoded = unquote(text)
        if decoded == text:
            return unicodedata.normalize("NFKC", text)
        text = decoded
    return None


# What a run log writes in place of a secret (typed_secrets, a credential), an object id, an
# e-mail address outside the tenant, a value a Playwright call typed and an element's value (scrub).
SECRET = "[secret]"
OBJECT_ID = "<id>"
EMAIL = "<email>"
TYPED = "[typed]"
VALUE = "[value]"
RUN_LOG_TOKENS = {SECRET, OBJECT_ID, EMAIL, TYPED, VALUE}


def sub_outside(pattern: re.Pattern, replacement: str | Callable[[re.Match], str], text: str,
                protected: re.Pattern) -> str:
    """`text` with every match of `pattern` replaced by `replacement` (a string, or a function of
    the match), except inside a match of `protected` (the tokens a redaction writes), so that
    redacting twice changes nothing more than redacting once. Every token starts and ends with a
    character that is no letter, digit, '_' or '-', so a pattern's lookarounds read the text
    beside a token as they would without the split."""
    def replace(part: str) -> str:
        return pattern.sub(replacement if callable(replacement) else lambda _: replacement, part)

    pieces, at = [], 0
    for token in protected.finditer(text):
        pieces += [replace(text[at:token.start()]), token.group()]
        at = token.end()
    pieces.append(replace(text[at:]))
    return "".join(pieces)


# A run of characters no label holds: an access key, a token or a signature shown as plain text.
LONG_CODE = re.compile(r"[A-Za-z0-9+/=_%.~-]{32,}")


def mask_long_codes(text: str, secrets: Iterable[str] = ()) -> str:
    """`text` with every LONG_CODE and every one of `secrets` replaced by SECRET. All are found in the
    text as given and overlapping ones hidden as one: replaced one after another, a secret inside a
    key would split it into parts too short for LONG_CODE."""
    known = [m.span() for value in secrets if value for m in re.finditer(re.escape(value), text)]
    codes = [m.span() for m in LONG_CODE.finditer(text)]
    pieces, at = [], 0
    for start, end in sorted(known + codes):
        if start >= at:
            pieces += [text[at:start], SECRET]
        at = max(at, end)
    return "".join(pieces) + text[at:]


def literal_pattern(text: str) -> str:
    """`text` as a regular expression that matches it literally (re.escape), with '/' escaped
    as well: Playwright hands a Python pattern to the browser as a JavaScript regular expression
    literal, '/.../', which an unescaped '/' in a name ('Read/Write') would end early."""
    return re.escape(text).replace("/", r"\/")


class Redactor:
    """Keeps tenant data out of the committed recording, which lives in a public repository.
    The tenant's domain and id become tokens on the way into the recording and are restored on
    the way out, so a recorded name such as 'malfurion.stormrage@[tenantdomain]' still finds its
    element. The tenant prefix (the domain's first label, as in a directory named 'contoso')
    becomes '[yourtenant]', the guides' own placeholder, when it is at least 4 characters long;
    a shorter one would clobber ordinary words. The tenant's display name ('Contoso Ltd', shown
    in the directory switcher and on the Entra overview) becomes '[tenantname]' under the same
    rule, and the run's subscription name ('Example Subscription', shown on the subscription's
    blades and in the list of subscriptions) becomes '[yoursubscription]', the guides' own
    placeholder, under it as well. tests/Guide-Drift-Recording.Tests.ps1 is the backstop: it
    fails on any literal e-mail address, *.onmicrosoft.com domain, guest user principal name or
    GUID in a recording.

    Restored values are lower case, as the Portal shows domains and ids (the display name comes
    back as given); a display name that spells the prefix in another case ('Contoso') comes back
    as 'contoso'. matcher() therefore matches a restored name regardless of case."""

    DOMAIN = "[tenantdomain]"
    TENANT = "[tenantid]"
    NAME = "[tenantname]"
    PREFIX = "[yourtenant]"
    SUBSCRIPTION = "[yoursubscription]"
    ACCOUNT = "[youraccount]"
    # Every fixed token above; an address from the environment becomes its '${NAME}' (ENV_REF).
    # A new token goes here too, so that REDACTION_TOKENS covers it (#211).
    TOKENS = frozenset({DOMAIN, TENANT, NAME, PREFIX, SUBSCRIPTION, ACCOUNT})
    PREFIX_MIN = 4

    def __init__(self, domain: str, tenant_id: str, secrets: dict[str, str] | None = None,
                 tenant_name: str = "", subscription_name: str = "", account_name: str = "") -> None:
        # The Portal shows domains in lower case; restore() must give back what is on screen.
        self.domain = domain.lower()
        self.tenant_id = tenant_id.lower()
        self._pairs: list[tuple[re.Pattern, str, str]] = []
        # Secret values first (the guest address, also in the '_' form a guest UPN uses:
        # 'me_example.com#EXT#@<tenant>'), then the tenant domain and id.
        for token, value in (secrets or {}).items():
            upn = value.replace("@", "_")
            self._pairs.append((re.compile(re.escape(value), re.IGNORECASE), token, value))
            # A distinct token for the UPN form, so restore() knows which form to give back.
            self._pairs.append((re.compile(re.escape(upn), re.IGNORECASE), token[:-1] + "|upn}", upn))
        self._pairs.append((re.compile(re.escape(self.domain), re.IGNORECASE), self.DOMAIN, self.domain))
        self._pairs.append((re.compile(re.escape(self.tenant_id), re.IGNORECASE), self.TENANT, self.tenant_id))
        # The display name and the prefix are bounded by anything but a letter, digit, '_' or '-':
        # 'contoso Ltd' is redacted, 'contoso-admins' and 'contosoville' are not. The display name
        # and the subscription's name go before the prefix they often contain ('Contoso Ltd' in
        # contoso.onmicrosoft.com), the longer of the two first, so one that holds the other
        # ('Contoso Ltd Production' and 'Contoso Ltd') is redacted whole (block review of #640).
        names = [(tenant_name.strip(), self.NAME), (subscription_name.strip(), self.SUBSCRIPTION),
                 (account_name.strip(), self.ACCOUNT)]
        for text, token in sorted(names, key=lambda pair: -len(pair[0])):
            if len(text) >= self.PREFIX_MIN:
                self._pairs.append((re.compile(rf"(?<![\w-]){re.escape(text)}(?![\w-])", re.IGNORECASE),
                                    token, text))
        # Last, so the full domain is already a token.
        prefix = self.domain.split(".", 1)[0]
        if len(prefix) >= self.PREFIX_MIN:
            self._pairs.append((re.compile(rf"(?<![\w-]){re.escape(prefix)}(?![\w-])", re.IGNORECASE),
                                self.PREFIX, prefix))
        # Its own tokens and those of a run log (scrub), longest first: redact() leaves them alone.
        tokens = {token for _, token, _ in self._pairs} | RUN_LOG_TOKENS
        self.tokens = re.compile("|".join(re.escape(t) for t in sorted(tokens, key=len, reverse=True)))

    def redact(self, text: str | None) -> str | None:
        """`text` with tenant data replaced by tokens. A token already in it is left as it is
        (sub_outside), so redacting a redacted text again changes nothing, even for a tenant
        named like a token ('tenantname', #212)."""
        if text is None:
            return None
        for pattern, token, _ in self._pairs:
            text = sub_outside(pattern, token, text, self.tokens)
        return text

    def redact_escaped(self, text: str) -> str:
        """`text` with tenant data written as a regular expression escapes it (re.escape:
        'contoso\\.onmicrosoft\\.com', 'me@example\\.com', 'Contoso\\ Ltd') replaced by the same
        tokens: Playwright prints a locator that looks a name up by pattern (matcher,
        pick_option) with the pattern in the first line of an error (#212). Such a pattern is
        written with literal_pattern since #244, which escapes '/' as well ('R\\/D'): both forms
        are replaced. Not restored: a run log only."""
        for _, token, value in self._pairs:
            for escaped in dict.fromkeys((literal_pattern(value), re.escape(value))):
                if escaped != value:
                    text = sub_outside(re.compile(re.escape(escaped), re.IGNORECASE), token, text, self.tokens)
        return text

    def restore(self, text: str | None) -> str | None:
        if text is None:
            return None
        for _, token, value in reversed(self._pairs):
            text = text.replace(token, value)
        return text

    def matcher(self, name: str) -> str | re.Pattern[str]:
        """What to look a recorded name up by on screen. A name without tokens is returned as it
        is, for an exact, case-sensitive match. A name restore() changed becomes a whole-string,
        case-insensitive pattern, because the restored value is lower case and the screen may
        not be: '[yourtenant] Ltd' must find 'Contoso Ltd'."""
        restored = self.restore(name)
        if restored == name:
            return name
        return re.compile("^" + literal_pattern(restored) + "$", re.IGNORECASE)

    def view_url(self, url: str) -> str | None:
        """The Portal view without the tenant pin ('#@<tenant>/'), query strings (before or inside
        the fragment), object ids (GUIDs, with or without hyphens: '<id>'), generated resource
        names (RESOURCE_HEX_NAME, #342: a path segment of 20 or more hex digits, as a Policy
        assignment's name follows 'policyassignments%2F', becomes '<id>' after its '/') or tenant
        data, for the recording; a resume opens it again (run.py, Runner.view_address). None when
        the view cannot be kept without tenant or personal data: once fully percent-decoded
        (fully_decoded: '%40' and the Portal's double-encoded '%2540' are '@'), it still holds an
        address or a user principal name ('@', '#EXT#'), a query, an id or such a name (one partly
        percent-encoded is whole only once decoded), or text the Redactor would replace (an encoded
        tenant name, 'Contoso%20Ltd'); or it does not stop decoding."""
        parts = urlsplit(url)
        fragment = re.sub(r"^@[^/]*/?", "", parts.fragment).split("?", 1)[0]
        view = f"{parts.scheme}://{parts.netloc}{parts.path}#{fragment}"
        view = HEX_ID.sub("<id>", GUID.sub("<id>", view))
        view = self.redact(RESOURCE_HEX_NAME.sub(lambda m: m.group("sep") + "<id>", view))
        decoded = fully_decoded(view)
        if (decoded is None or "@" in decoded or "?" in decoded or "#ext#" in decoded.casefold()
                or GUID.search(decoded) or HEX_ID.search(decoded) or RESOURCE_HEX_NAME.search(decoded)
                or self.redact(decoded) != decoded):
            return None
        return view


# Every token a redaction writes: the Redactor's own and a run log's (scrub). A text that holds one
# held tenant or personal data the redaction took out (#211).
REDACTION_TOKENS = Redactor.TOKENS | RUN_LOG_TOKENS
REDACTION_TOKEN = re.compile("|".join([re.escape(t) for t in sorted(REDACTION_TOKENS, key=len, reverse=True)]
                                      + [ENV_REF.pattern]))


def redaction_tokens(text: str | None) -> list[str]:
    """The redaction tokens in `text`, in order (#211): REDACTION_TOKENS, and the '${NAME}' or
    '${NAME|upn}' the Redactor writes for an address from the environment. A Portal name that
    holds one carries tenant or personal data (the tenant's name, an object id, an address), so
    run.py never proposes it as a guide's label. A guide's own placeholder that is no token
    ('<your name>', '[uniqueID]') is not one; '[yourtenant]' is, as the Redactor writes it for
    the tenant prefix."""
    return [m.group() for m in REDACTION_TOKEN.finditer(text or "")]


def env_secrets(recording: dict) -> dict[str, str]:
    """'${NAME}' -> value for every environment reference in the recording whose value is an
    address (contains '@'): the Redactor writes the token back wherever the value appears.
    Short non-address values such as the tenant prefix are covered by the domain itself and
    would otherwise clobber ordinary words."""
    secrets = {}
    for name in env_names(recording):
        value = os.environ.get(name, "")
        if "@" in value:
            secrets[f"${{{name}}}"] = value
    return secrets


# The roles whose names are the Portal's own labels (#317): actions, navigation, tabs, headings
# and fields ('switch' as #296 collects it). The other roles run.py collects name a list's entries,
# which are data: a table's cell, a drop-down's or the global search's option, a tree's item
# (resources, directory objects, a person's display name).
LABEL_ROLES = frozenset({"button", "link", "menuitem", "tab", "heading", "textbox", "combobox",
                         "checkbox", "radio", "switch"})
# The name the Portal gives a list row's check box: 'Select row ' and the row's data (#244, #317).
ROW_PREFIX = re.compile(r"^\s*select row\b", re.IGNORECASE)


# The shortest entry name EntryNames looks for, in characters of its case-folded words joined by
# one space (#317). The Portal's short words that are also filter values and column values ('All',
# 'None', 'Yes', 'Name', 'Type', 'Owner', 'Users', 'Group') have five letters or fewer and stand in
# many labels ('Groups | All groups', 'Select all'); a display name of a first and a last name has
# six characters or more ('Li Wei'), and so has every service principal's name in the tenant. The
# price: a common cell value of six characters or more ('Groups', 'Member', 'Security', 'Assigned')
# is looked for too, and takes the labels that hold it out of the rejected list on a screen that
# shows it; that list only grows thinner, and nothing replays it.
ENTRY_NAME_MIN = 6
# The longest entry name EntryNames looks for, in words (#317), which bounds held_by to that many
# steps per word of the name. A longer one is a row's whole text, whose cells are entries of their
# own, or text no label repeats.
ENTRY_WORDS_MAX = 12
ENTRY_WORD = re.compile(r"\w+")
ENTRY_END = ""          # a trie node's mark that an entry name ends there; no word is empty


def entry_words(name: str) -> tuple[str, ...]:
    """A name's words, case-folded: what EntryNames compares (punctuation and spacing aside)."""
    return tuple(ENTRY_WORD.findall(name.casefold()))


class EntryNames:
    """The names of the list entries on a screen (run.py, aria_lines: rows, cells, options, tree
    items), from ENTRY_NAME_MIN characters to ENTRY_WORDS_MAX words (#317). held_by(name) says
    whether a name holds one as whole words, regardless of case and punctuation: 'Remove Illidan
    Stormrage' and 'Illidan Stormrage | Overview' hold the row 'Illidan Stormrage', 'Groups | All
    groups' does not hold the option 'All' (too short) and 'Allowed members' does not hold
    'Allowed member' (not a whole word). Such a name repeats an entry's data, so it is no label of
    the Portal's. The names are a trie of words, walked from each word of the name for at most
    ENTRY_WORDS_MAX words: linear in the name's length. `steps` counts the words the walks have
    looked at, which the tests hold to ENTRY_WORDS_MAX per word of a name."""

    def __init__(self, names: Iterable[str]) -> None:
        self.steps = 0
        self.trie: dict = {}
        for words in map(entry_words, names):
            if len(words) > ENTRY_WORDS_MAX or len(" ".join(words)) < ENTRY_NAME_MIN:
                continue
            node = self.trie
            for word in words:
                node = node.setdefault(word, {})
            node[ENTRY_END] = {}

    def held_by(self, name: str) -> bool:
        return self.held_words(name) is not None

    def held_words(self, name: str) -> tuple[str, ...] | None:
        """The words of `name`, case-folded, that make up the first entry it holds (held_by); None
        when it holds none. They are the name's own words, so saying them reveals no entry."""
        words = entry_words(name)
        for start in range(len(words)):
            node = self.trie
            # The window and the cap in __init__ (no entry of more than ENTRY_WORDS_MAX words is
            # registered) guard the same bound: with the cap alone, a walk would stop by itself
            # one lookup later, where the trie has no deeper word; the window keeps the bound at
            # exactly ENTRY_WORDS_MAX whatever the trie holds.
            for end, word in enumerate(words[start:start + ENTRY_WORDS_MAX], start + 1):
                self.steps += 1
                node = node.get(word)
                if node is None:
                    break
                if ENTRY_END in node:
                    return words[start:end]
        return None


def is_portal_label(candidate: Candidate) -> bool:
    """Whether a candidate's name is a label of the Portal's, which a public recording may keep,
    rather than data (#317): its role is one of LABEL_ROLES; it is in no list's entry (in_entry,
    which run.py's aria_lines sets for an element in a row, an option or a tree item, whatever
    its name) and does not repeat an entry's name (names_entry, EntryNames); its name is not a
    row check box's ('Select row ...', ROW_PREFIX, in any role) and holds no '@' (a user
    principal name, the signed-in account) and no GUID (an object or subscription id). A field
    label the Portal decorates ('Email information *', #244) is a label."""
    return (candidate.role in LABEL_ROLES and not candidate.in_entry and not candidate.names_entry
            and not ROW_PREFIX.match(candidate.name) and "@" not in candidate.name
            and not GUID.search(candidate.name))


def rejected_candidates(candidates: list[Candidate], label: str, chosen: str | None) -> list[str]:
    """The 20 visible candidates most like the label, other than the chosen one, as 'role "name"':
    the reference set issue #190 needs, without committing the whole screen to the recording.
    Only the Portal's labels are kept (is_portal_label, an allowlist, #317): left out entirely are
    a list's entries (table cells, options, tree items), every element in one, every name that
    repeats one's name and every row check box ('Select row <display name>'), which name users,
    service principals and resources, and names with an '@' or a GUID."""
    others = [c for c in candidates if c.name != chosen and is_portal_label(c)]
    others.sort(key=lambda c: difflib.SequenceMatcher(None, c.name.lower(), label.lower()).ratio(),
                reverse=True)
    return [str(c) for c in others[:20]]


def skip_reason(recording: dict, step_id: str) -> str | None:
    """The reason the recording gives for skipping step `step_id` ('"skip": "Optional: creates a
    CNAME record"', #200), stripped; None when the step entry has no 'skip' key. The step is then
    not performed at all, whatever else its entry records: its decisions, overrides and result
    are kept for the day the skip is removed, and not read while it stays. A 'skip' that is not
    a string with text in it raises ValueError rather than reading as 'not skipped', which would
    perform the very step the recording meant to leave out; run.py checks every entry before the
    browser opens, and tests/Guide-Drift-Recording.Tests.ps1 rejects such an entry in CI."""
    entry = recording["steps"].get(step_id, {})
    if "skip" not in entry:
        return None
    reason = entry["skip"]
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError(f"step {step_id}: 'skip' must be the reason the step is skipped, "
                         f"a non-empty string, not {json.dumps(reason)}")
    return reason.strip()


LATE_MINUTES_MAX = 60


def late_minutes(recording: dict, step_id: str, label: str) -> int | None:
    """How many minutes the recording lets step `step_id` refresh a view that does not list
    `label` yet ('"lateLabels": {"Require-Environment-Tag-RG": 30}', #342: a Policy compliance
    grid fills in minutes after an assignment is made); None when the entry does not say, which
    is no wait at all. A value that late_label_problems rejects is none too: run.py refuses to
    start on it before any step runs."""
    late = recording["steps"].get(step_id, {}).get("lateLabels")
    minutes = late.get(label) if isinstance(late, dict) else None
    return minutes if is_late_minutes(minutes) else None


def is_late_minutes(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= LATE_MINUTES_MAX


def late_label_problems(recording: dict, steps: dict | None = None) -> list[str]:
    """Why a step entry's 'lateLabels' cannot be used, one text per fault: it is not an object of
    label to minutes, or a label's minutes are not a whole number from 1 to 60 (0, text such as
    "30", a fraction and a boolean are not). run.py refuses to start on any, as on a 'skip'
    without a reason (skip_reason), so a typo cannot read as 'wait for nothing' or 'wait for
    ever'. With the parsed `steps`, a label that is none of its step's labels (decided_labels) is
    one too, as in tests/Guide-Drift-Recording.Tests.ps1: the run would never wait for it (block
    review of #640). Empty when every entry is well-formed."""
    parsed = {step["id"]: step for step in (steps or {}).get("steps", ())}
    problems: list[str] = []
    for step_id, entry in recording.get("steps", {}).items():
        if "lateLabels" not in entry:
            continue
        late = entry["lateLabels"]
        if not isinstance(late, dict):
            problems.append(f"step {step_id}: 'lateLabels' must be an object of label to minutes, "
                            f"not {json.dumps(late)}")
            continue
        known = ({label for item in parsed[step_id]["items"] for label in decided_labels(item)}
                 if step_id in parsed else None)
        for label, minutes in late.items():
            if not is_late_minutes(minutes):
                problems.append(f"step {step_id}: 'lateLabels' '{label}' must be whole minutes from 1 to "
                                f"{LATE_MINUTES_MAX}, not {json.dumps(minutes)}")
            if known is not None and label not in known:
                problems.append(f"step {step_id}: 'lateLabels' '{label}' is not a label of the step")
    return problems


def account_steps(steps: dict, recording: dict) -> list[str]:
    """The ids of the steps a run performs with a label that holds Redactor.ACCOUNT, the guide's
    '[youraccount]' ('Search for your own account', 4.4.7, #745). Only the signed-in account's
    display name (ACCOUNT_ENV) finds such a label (Redactor.restore) and keeps it out of what the
    run writes; run.py refuses to start (254) when this is not empty and the name is missing or
    too short to redact (Redactor.PREFIX_MIN)."""
    return [step["id"] for step in steps.get("steps", [])
            if step.get("portal") and skip_reason(recording, step["id"]) is None
            and any(Redactor.ACCOUNT in label for item in step.get("items", ())
                    for label in item.get("labels", ()))]


def subscription_steps(steps: dict, recording: dict) -> list[str]:
    """The ids of the steps a run performs (a portal part, no 'skip' in the recording) with a label
    that holds Redactor.SUBSCRIPTION, the guide's '[yoursubscription]' (1.3.18 item 2, #342). Only
    the run's subscription name finds such a label (Redactor.restore) and keeps it out of what the
    run writes; without it the label is not found, and the person's pick of the subscription's link
    would reach the public recording as the literal name. run.py refuses to start (254) when this is
    not empty and --subscription-name is missing or too short to redact (Redactor.PREFIX_MIN)."""
    return [step["id"] for step in steps.get("steps", [])
            if step.get("portal") and skip_reason(recording, step["id"]) is None
            and any(Redactor.SUBSCRIPTION in label for item in step.get("items", ())
                    for label in item.get("labels", ()))]


def view_blade(view: str | None) -> str | None:
    """The blade part of a view as Redactor.view_url records it (#207). For a '#view/' or
    '#blade/' address: the extension and the blade, and the menu entry after '~' when there is
    one, without the blade's inputs ('Microsoft_AAD_IAM/GroupDetailsMenuBlade/~/Members' of
    '#view/Microsoft_AAD_IAM/GroupDetailsMenuBlade/~/Members/groupId/<id>'). The one input kept
    is a HubsExtension Browse blade's resourceType, which is what the list shows
    ('HubsExtension/BrowseResource.ReactView/resourceType/Microsoft.Network%2FloadBalancers'):
    without it every resource list would be the same blade. A type written with a plain '/'
    keeps the segment after it too. For any other address ('#resource/subscriptions/<id>/...',
    '#home'): the whole fragment. None for no view and for an empty fragment. It is cut from the
    redacted view, so it holds nothing view_url would not record."""
    if view is None:
        return None
    fragment = urlsplit(view).fragment.strip("/")
    if not fragment:
        return None
    kind, _, path = fragment.partition("/")
    if kind not in ("view", "blade") or not path:
        return fragment
    parts = path.split("/")
    blade = parts[:2]
    if len(parts) >= 4 and parts[2] == "~":
        blade += parts[2:4]
    elif (len(parts) >= 4 and parts[0] == "HubsExtension" and parts[1].startswith("Browse")
          and "resourceType" in parts[2:-1]):
        at = parts.index("resourceType", 2)
        blade += parts[at:at + 2]
        if "%2f" not in parts[at + 1].casefold() and at + 2 < len(parts):
            blade.append(parts[at + 2])     # 'Microsoft.Network/loadBalancers' unencoded
    return "/".join(blade)


# A blade's own overview, which the Portal opens when no menu entry is named: '<resource>' and
# '<resource>/overview', 'X/~/Overview' and 'X', are the same blade.
TRAILING_OVERVIEW = re.compile(r"(?:/~)?/overview$|/~$", re.IGNORECASE)


def same_blade(one: str, other: str) -> bool:
    """Whether two blades (view_blade) are the same one: compared regardless of case and of a
    trailing overview (TRAILING_OVERVIEW)."""
    def key(blade: str) -> str:
        return TRAILING_OVERVIEW.sub("", blade.strip("/")).casefold()
    return key(one) == key(other)


def start_blade(recording: dict, step_id: str) -> str | None:
    """The blade the recording says step `step_id` starts on ('"startBlade":
    "Microsoft_AAD_IAM/GroupsManagementMenuBlade/~/AllGroups"', #207): the view_blade of the view
    the Portal showed when the step's first item went through in a supervised run. None when the
    entry has no such key, or null: not recorded yet, and the run records it. Anything but a
    string with text in it raises ValueError, as a 'skip' does (skip_reason): run.py checks every
    entry before the browser opens, and tests/Guide-Drift-Recording.Tests.ps1 rejects such an
    entry, and a blade with tenant or personal data, in CI."""
    blade = recording["steps"].get(step_id, {}).get("startBlade")
    if blade is None:
        return None
    if not isinstance(blade, str) or not blade.strip():
        raise ValueError(f"step {step_id}: 'startBlade' must be the blade part of a Portal view, "
                         f"a non-empty string, not {json.dumps(blade)}")
    return blade


def value_override(recording: dict, step: dict, label: str) -> str | None:
    """The recording's valueOverrides entry for `label` in `step`, as written; None when none."""
    return recording["steps"].get(step["id"], {}).get("valueOverrides", {}).get(label)


def subscription_name(text: str) -> str | None:
    """The run's subscription name (SUBSCRIPTION_ENV) when `text`, the value of a field once the
    recording's placeholders are applied, is the guides' Subscription value (SUBSCRIPTION_VALUE);
    None otherwise, and when the variable is not set or blank (tenant mode): the value is then
    left as the guide gives it."""
    name = os.environ.get(SUBSCRIPTION_ENV, "")
    return name if name.strip() and SUBSCRIPTION_VALUE.fullmatch(text) else None


def local_now() -> dt.datetime:
    """The current date and time in the computer's time zone."""
    return dt.datetime.now().astimezone()


def moving_values(text: str) -> str:
    """`text` with the run-time tokens replaced (#745), as a valueOverride of a date or a time
    holds them: '[tomorrow]' the next day's date, '[today]' today's, as the Portal's en-US date
    boxes show them ('12/24/2026'), and '[now]' the time ('3:07:09 PM'), all in the local time
    zone, so a guide's 'Enter tomorrow's date and the current time' is '[tomorrow]' and '[now]'
    in two valueOverrides or '[tomorrow] [now]' in one."""
    if "[" not in text:
        return text
    now = local_now()
    for token, moment in (("[today]", now), ("[tomorrow]", now + dt.timedelta(days=1))):
        text = text.replace(token, moment.strftime("%m/%d/%Y"))
    return text.replace("[now]", now.strftime("%I:%M:%S %p").lstrip("0"))


def resolve_value(recording: dict, step: dict, label: str, value: str) -> str:
    override = value_override(recording, step, label)
    if override is not None:
        return moving_values(expand_env(override))
    filled = moving_values(fill_placeholders(recording, value))
    name = subscription_name(filled)
    return filled if name is None else name


def fill_placeholders(recording: dict, text: str) -> str:
    """`text` with each of the recording's placeholders ('[yourtenant]') replaced."""
    for placeholder, replacement in recording.get("placeholders", {}).items():
        if placeholder in text:
            text = text.replace(placeholder, expand_env(replacement))
    return text


# What is left of a placeholder in a resource name: '[yourtenant]', '<your name>'.
NAME_TOKEN = re.compile(r"\[[^\]]+\]|<[^<>]+>")


def resource_name(recording: dict, name: str) -> str | None:
    """The resource name a navigation chain gives in a code span (#199) with the recording's
    placeholders filled; None when a bracket or angle-bracket token is left, so the runner
    reports the step rather than looking for the token."""
    name = fill_placeholders(recording, name)
    return None if NAME_TOKEN.search(name) else name


# Checkbox and toggle states as the guides write them: '✅ Checked', '❌ Unchecked', '☐',
# 'Enabled', `Uncheck`, 'leave unchecked'. Matched per word, not as the whole value.
CHECKED_WORDS = {"✅", "✔", "checked", "check", "ticked", "tick", "enabled", "yes", "on", "true"}
UNCHECKED_WORDS = {"☐", "❌", "✗", "unchecked", "uncheck", "unticked", "untick", "disabled", "no", "off", "false"}


# A remark after a state: '✅ Checked (or uncheck if already have Defender)' (3.2.5).
REMARK = re.compile(r"\([^()]*\)")


def checkbox_state(value: str) -> bool | None:
    """True or False for a checkbox or toggle value, None when it states neither or both
    ('Leave default', 'Checked or unchecked'), so the runner reports it instead of guessing. A
    remark in parentheses is not read."""
    words = set(re.findall(r"[✅✔☐❌✗]|[a-z]+", REMARK.sub(" ", value).casefold()))
    on, off = bool(words & CHECKED_WORDS), bool(words & UNCHECKED_WORDS)
    return on if on != off else None


def value_action(value: str) -> str:
    """How to treat a field value once placeholders and overrides are applied: 'skip' when the
    whole value is a bracketed instruction (an override '[Leave blank]' leaves the field as it
    is), 'unresolved' when a bracket token is left ('skycraft-auth-[uniqueID]'), otherwise
    'type'."""
    if re.fullmatch(r"\[[^\]]+\]", value.strip()):
        return "skip"
    return "unresolved" if BRACKET_TOKEN.search(value) else "type"


def field_action(recording: dict, step: dict, item: dict) -> tuple[str, str]:
    """What the runner does with a field item, and the value it does it with (#202).

    The value is the recording's valueOverrides entry for the field, or else the guide's value
    with the recording's placeholders applied (resolve_value). An override, and a value parse.py
    did not mark '"literal": false', go to value_action. A value it did mark is typed only when
    the placeholders made it a literal ('[yourtenant]' in an address); otherwise the action is
    'unresolved' when a bracket token is left and 'instruction' when it is still prose ('Click
    the "..." button', 'Select:'), and the runner reports the field instead of typing it."""
    value = resolve_value(recording, step, item["label"], item["value"])
    if item.get("prose") and value_override(recording, step, item["label"]) is None:
        return "instruction", value      # words about the value (#733), however literal they look
    if (item.get("literal", True) is False and value_override(recording, step, item["label"]) is None
            and not value_is_literal(value)):
        if subscription_name(fill_placeholders(recording, item["value"])) is not None:
            return "type", value        # the subscription's name, whatever it looks like
        return ("unresolved" if BRACKET_TOKEN.search(value) else "instruction"), value
    return value_action(value), value


def tag_action(recording: dict, step: dict, item: dict) -> tuple[str, str]:
    """field_action for a tag item (#210): its name is the key of its valueOverride, and its value
    is read as parse.py reads a field's (value_is_literal; parse.py marks no tag). So a tag value
    is typed only when it is text to type once the recording is applied: an override's '[Leave
    blank]' leaves the tag out ('skip'), and a [token] left ('skycraft-[uniqueID]') or prose is
    reported ('unresolved', 'instruction'), never typed as written."""
    return field_action(recording, step, {"label": item["name"], "value": item["value"],
                                          "literal": value_is_literal(item["value"])})


def prompt_value(recording: dict, step: dict, item: dict) -> str:
    """What the decider's prompt shows after 'value to type:' for a field item (#210): the value
    the runner types (field_action), not the guide's. When the recording changed it, where from,
    in parentheses: '(from the recording's valueOverrides)' or '(the guide's, with the recording's
    placeholders)', then the environment variables it was read from, by name only ('; environment
    variable NAME').

    When the runner types nothing it says 'none' and why: a bracketed value such as an override's
    '[Leave blank]' leaves the field as it is, the guide's value is an instruction, or a [token]
    is left. run.py asks about none of these fields: it leaves the first as it is and reports the
    other two without looking the field up. These branches only keep the function total.

    Not scrubbed here: the prompt scrubs every line it prints (run.py). So the value of a field
    that names a secret, and every value read from the environment but an address and the tenant
    prefix, shows as '[secret]' (typed_secrets); an address from the environment shows as its
    '${NAME}' (the Redactor), and the tenant prefix as '[yourtenant]'."""
    action, value = field_action(recording, step, item)
    override = value_override(recording, step, item["label"])
    if override is not None:
        source, references = "from the recording's valueOverrides", [override]
    else:
        # The placeholders fill_placeholders replaced, in its order, as the recording writes them.
        references, text = [], item["value"]
        for placeholder, replacement in recording.get("placeholders", {}).items():
            if placeholder in text:
                references.append(replacement)
                text = text.replace(placeholder, replacement)
        source = "the guide's, with the recording's placeholders" if references else ""
        if subscription_name(text) is not None:
            references.append("${" + SUBSCRIPTION_ENV + "}")
            source = source or "the guide's, with the built-in subscription placeholder"
    names = sorted({m.group("name") for reference in references for m in ENV_REF.finditer(reference)})
    if names:
        source += f"; environment variable{'s' if len(names) > 1 else ''} {', '.join(names)}"
    note = f" ({source})" if source else ""
    if action == "type":
        return value + note
    if action == "skip":
        return f"none: '{value.strip()}' leaves the field as it is{note}"
    if action == "instruction":
        return "none: the guide's value is an instruction, not text to type"
    return "none: the value has a [token] the recording does not resolve"


# --- what a run log keeps (#212) -------------------------------------------------------------

# Playwright's errors read '<api>: <message>', then '\nCall log:\n' and one line per thing it did
# (playwright/_impl/_helper.py parse_error, _connection.py format_call_log). The call log holds
# the element's HTML, a password field's value attribute among it, and the value typed into it.
CALL_LOG = re.compile(r"\s*Call log:")
# A value the runner typed, as Playwright names the call: 'fill("...")', also in a first line.
TYPED_CALL = re.compile(r"""(?P<call>fill|type|press_sequentially|pressSequentially)\("""
                        r"""(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')""")
# An element's value attribute, as Playwright prints the element: '<input value="..." .../>',
# whatever other attributes hold ('aria-label="a > b"').
VALUE_ATTRIBUTE = re.compile(r"""(?P<head>\svalue=)(?:"[^"]*"|'[^']*'|[^\s>]+)""")
# A GUID with its hyphens, also percent-encoded ('%2D'), as a Portal address may carry it.
GUID_ANY = re.compile(r"[0-9a-fA-F]{8}(?:(?:-|%2[dD])[0-9a-fA-F]{4}){3}(?:-|%2[dD])[0-9a-fA-F]{12}")
# An e-mail address: the signed-in account in the Portal's top bar, a user of another directory.
# One in the tenant's domain is redacted first ('[tenantdomain]' is no domain here), so it stays
# findable as 'malfurion.stormrage@[tenantdomain]'.
# The first character is no quote, so that 'x@example.com' in quotes keeps its opening one.
EMAIL_ADDRESS = re.compile(r"[A-Za-z0-9._%+-][A-Za-z0-9._%+'-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
# A credential in a connection string or a SAS address: 'AccountKey=...', 'SharedAccessKey=...',
# 'Password=...', '&sig=...'. No word boundary before the key: what stands before it may be an id
# or tenant data that scrub replaces later ('<id>sig=' must not read differently on a second pass).
CREDENTIAL = re.compile(r"""(?P<head>(?:AccountKey|SharedAccessKey|SharedAccessSignature|Password|Pwd|sig)=)"""
                        r"""[^;&\s"'<>]+""", re.IGNORECASE)


def one_line(text: str) -> str:
    """The first line of `text` with text in it, stripped, cut before a Playwright call log
    ('Call log:' and all after it). What is left is masked by scrub."""
    lines = [line.strip() for line in CALL_LOG.split(text, 1)[0].splitlines() if line.strip()]
    return lines[0] if lines else ""


def error_text(error: BaseException) -> str:
    """An exception as a record's 'observed' keeps it, before scrub: '<type>: <first line>'
    (one_line), without Playwright's call log; the type alone when the message is empty."""
    line = one_line(str(error))
    return f"{type(error).__name__}: {line}" if line else type(error).__name__


# A field whose value is a secret, as the Portal labels it: what the runner types into it is never
# written to a run log, and its value in an accessibility snapshot is masked (mask_secret_values).
SECRET_FIELD = re.compile(r"password|passphrase|secret|connection string|\bSAS\b|shared access signature"
                          r"|access key|account key|(?:primary|secondary) key|\bkey ?[12]\b", re.IGNORECASE)
# What a check box value may hold besides a state word: its marks, and 'leave' ('leave unchecked').
CHECKBOX_MARKS = "✅✔☐❌✗☑✓"
CHECKBOX_FILLER = {"leave"}


def only_checkbox_state(value: str) -> bool:
    """Whether `value` is a check box state and nothing else ('☐ Unchecked', 'leave unchecked',
    '✅ Checked (or uncheck if already have Defender)'): every word of it, once a remark in
    parentheses is left out, is a state word or a mark. A password that holds such a word
    ('No!Access2024', 'Off-Grid!99') is not."""
    words = re.findall(rf"[{CHECKBOX_MARKS}]|[^\s{CHECKBOX_MARKS}]+", REMARK.sub(" ", value).casefold())
    allowed = CHECKED_WORDS | UNCHECKED_WORDS | set(CHECKBOX_MARKS) | CHECKBOX_FILLER
    return bool(words) and all(word.strip(".,;:") in allowed for word in words)


def typed_secrets(recording: dict, steps: dict) -> set[str]:
    """Every value the runner may type into a field whose label names a secret (SECRET_FIELD:
    'Password', 'Client secret', 'Connection string'), as the guide writes it and as the
    recording resolves it (a valueOverride, an environment variable, placeholders;
    field_action). A check box state and nothing else ('Auto-generate password': '☐ Unchecked',
    only_checkbox_state) and a bracketed instruction ('[Leave blank]') are not typed, so they are
    no secret; nor is a value whose environment variable is not set (the run refuses to start
    then). A value the Portal generates is never typed: the runner never reads it, the call log
    that showed it is cut (one_line), and its field's value in an accessibility snapshot is
    masked (mask_secret_values).

    Also every value the recording reads from the environment, whatever field, tag or text it
    goes into (#210), but an address the Redactor writes back as its '${NAME}' (env_secrets) and
    the tenant prefix (TENANT_PREFIX_ENV), which it writes as '[yourtenant]': the prompt and the
    records show '[secret]', never the value. A blank or unset one is left out. A short value
    masks every text it appears in, so a variable that is no secret belongs in ADDRESS_ENV or
    TENANT_PREFIX_ENV."""
    secrets = set()
    for step in steps.get("steps", []):
        for item in step.get("items", []):
            if item.get("kind") != "field" or not SECRET_FIELD.search(item.get("label", "")):
                continue
            values = [item.get("value", "")]
            try:
                values.append(field_action(recording, step, item)[1])
            except SystemExit:          # expand_env: a variable that is not set
                pass
            secrets |= {value for value in values
                        if value.strip() and value_action(value) == "type" and not only_checkbox_state(value)}
    shown = {token[2:-1] for token in env_secrets(recording)} | {TENANT_PREFIX_ENV}
    # The subscription's name is masked even when no recording refers to it: the built-in does.
    secrets |= {os.environ[name] for name in (env_names(recording) | {SUBSCRIPTION_ENV, ACCOUNT_ENV}) - shown
                if os.environ.get(name, "").strip()}
    return secrets


def env_override_problems(recording: dict) -> list[str]:
    """Why `recording` reads the environment where it should not (#210). Each '${NAME}' of a
    placeholder must be an address variable (ADDRESS_ENV) or the tenant prefix (TENANT_PREFIX_ENV):
    a placeholder fills any label. Each '${NAME}' of a valueOverride must be one of those too, or
    sit under a label that names a secret (SECRET_FIELD). A value read from the environment is
    masked as '[secret]' in every run log (typed_secrets) or, an address, redacted as its
    '${NAME}' (the Redactor), so a field that names no secret would be reported under a mask. One
    problem per variable and placeholder or override, by name only, placeholders first; [] when
    there is none. tests/Guide-Drift-Recording.Tests.ps1 runs it on every recording."""
    shown = ADDRESS_ENV | {TENANT_PREFIX_ENV}

    def names(value: object) -> list[str]:
        found = dict.fromkeys(m.group("name") for m in ENV_REF.finditer(json.dumps(value)))
        return [name for name in found if name not in shown]

    problems = [f"placeholder '{placeholder}' reads ${{{name}}}, which is neither an address variable nor the "
                "tenant prefix: a placeholder fills any label, and its value is masked or redacted in every run log"
                for placeholder, value in (recording.get("placeholders") or {}).items() for name in names(value)]
    for step_id, entry in recording.get("steps", {}).items():
        for label, value in (entry.get("valueOverrides") or {}).items():
            if SECRET_FIELD.search(label):
                continue
            problems += [f"step {step_id} valueOverride '{label}' reads ${{{name}}}, which is neither an address "
                         f"variable nor the tenant prefix, and '{label}' names no secret: its value is masked or "
                         "redacted in every run log" for name in names(value)]
    return problems


# A text field in an accessibility snapshot, as aria_snapshot() writes it with its value after
# the colon: '- textbox "Password": <value>', '- textbox "Client secret" [disabled]: <value>'.
SNAPSHOT_TEXTBOX = re.compile(r'^(?P<head>\s*- textbox "(?P<name>(?:[^"\\]|\\.)*)"[^:\n]*): (?P<value>.+)$',
                              re.MULTILINE)


def mask_secret_values(text: str) -> str:
    """`text` with the value of every text field whose name names a secret (SECRET_FIELD) in
    an accessibility snapshot as SECRET: the Portal's auto-generated password is there, and the
    runner never knows it."""
    return SNAPSHOT_TEXTBOX.sub(lambda m: f"{m.group('head')}: {SECRET}" if SECRET_FIELD.search(m.group("name"))
                                else m.group(0), text)


SCRUB_ROUNDS = 5


def scrub(text: str | None, redactor: Redactor, secrets: set[str] | frozenset[str] = frozenset(),
          whole: bool = False) -> str | None:
    """What a run log (results.jsonl, summary.md, the *.aria.txt files, an error on the console)
    keeps of a free text such as a record's 'observed'. In this order:

      1. its first line, cut before a Playwright call log (one_line); with `whole`, every line
         (an accessibility tree)
      2. the value of a secret text field in an accessibility snapshot (mask_secret_values),
         every typed secret (longest first) and every credential ('AccountKey=...', 'sig=...')
         as SECRET
      3. object ids (GUIDs, with hyphens, '%2D' or none) as OBJECT_ID, the tenant id as the
         Redactor's '[tenantid]': first, so that 'contoso<32 hex digits>' loses the prefix too;
         then a generated resource name in a path (RESOURCE_HEX_NAME, #342: 20 or more hex
         digits as a path segment, after '/' or '%2F', a Policy assignment's name) as OBJECT_ID
      4. tenant data, also as a regular expression escapes it, as the Redactor's tokens
      5. every e-mail address left (outside the tenant's domain) as EMAIL
      6. a value a Playwright call typed ('fill("[typed]")') and an element's value attribute
         ('value="[value]"')

    Steps 2 to 6 are repeated until they change nothing (at most SCRUB_ROUNDS times): a token
    one step writes can make text beside it match another step it did not match before (32 hex
    digits glued to the tenant domain are an id only once the domain is '[tenantdomain]'). Tokens
    already in the text are left alone (sub_outside). So scrubbing a scrubbed text changes
    nothing: records reloaded on -Resume stay as they were written.

    Known limits. Tenant data, an address or an id in another form (percent-encoded '%40', in
    base64, in a JSON escape) is not recognised. Text that only looks like one is masked too:
    'Group@2x.png' becomes '<email>', 'ResetPassword=true' becomes 'ResetPassword=[secret]', a
    quoted argument of 'type(' or 'fill(' in prose becomes '"[typed]"', ' value=x' becomes
    ' value="[value]"', and 32 hex digits that are no id become '<id>', as does any path segment
    of 20 or more hex digits. A generated resource name outside a path (a grid cell, prose) is
    not recognised."""
    if text is None:
        return None
    protected = redactor.tokens
    tenant = re.sub(r"-|%2[dD]", "", redactor.tenant_id).casefold()

    def object_id(m: re.Match) -> str:
        return Redactor.TENANT if re.sub(r"-|%2[dD]", "", m.group()).casefold() == tenant else OBJECT_ID

    def masked(text: str) -> str:
        text = mask_secret_values(text)
        for value in sorted(secrets, key=len, reverse=True):
            text = sub_outside(re.compile(re.escape(value)), SECRET, text, protected)
        text = sub_outside(CREDENTIAL, lambda m: m.group("head") + SECRET, text, protected)
        for pattern in (GUID_ANY, HEX_ID):
            text = sub_outside(pattern, object_id, text, protected)
        text = sub_outside(RESOURCE_HEX_NAME, lambda m: m.group("sep") + OBJECT_ID, text, protected)
        text = redactor.redact(redactor.redact_escaped(text))
        text = sub_outside(EMAIL_ADDRESS, EMAIL, text, protected)
        text = TYPED_CALL.sub(lambda m: f'{m.group("call")}("{TYPED}"', text)
        return VALUE_ATTRIBUTE.sub(lambda m: f'{m.group("head")}"{VALUE}"', text)

    text = str(text) if whole else one_line(str(text))
    for _ in range(SCRUB_ROUNDS):
        again = masked(text)
        if again == text:
            break
        text = again
    return text
