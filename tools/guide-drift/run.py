#!/usr/bin/env python3
"""Perform one lab guide's portal steps in a visible browser and report drift (issue #189).

Driven by tools/Invoke-GuideDrift.ps1, which resolves the tenant and parses the guide first.
Opens Chromium headed at 1440x900 on the Microsoft Entra ID overview of the tenant and waits,
without a timeout, until the overview shows its 'Tenant ID' field: the person signs in there
(multi-factor included; there is no unattended sign-in). The run then refuses to start unless
the Portal is in English and the overview shows the expected tenant ID (the domain is no proof:
the account's own address in the header carries it in any directory). Only then is the browser
session saved to --auth-state, so the next run skips the password.

Everything a run leaves behind goes under --log-dir/<run id>/ and is gitignored: results.jsonl (one
record per check, appended as the run goes and never rewritten, and a "redo" marker before a
redone step's new attempt, or before a step the recording now skips, when the earlier attempt
left records), Step-X.Y.N.png (full window, for manual cropping and anonymisation), summary.md,
blade-<step>-<line>.aria.txt for a label that was not found (the outline the loading check
read, redacted), and list-<step>-<line>.aria.txt for a list option that was not found (the open
list's accessibility tree, redacted). Only the recording is written back into the repository.

summary.md, and results.jsonl behind it, are what gets copied into an issue or a pull request, so
they hold the text the failure prompt shows (issue #212). A record's "observed" is scrubbed before
it is written (Runner.scrubbed, recording.scrub): one line, the first of an error, without the
Playwright call log after it (which holds the element's HTML, an auto-generated password in a value
attribute among it, and the value the runner typed); every value the runner types into a field whose
label names a password, secret or other credential, every value read from the environment but an
address and the tenant prefix (recording.typed_secrets, #210), and every credential in a connection
string or SAS address ('AccountKey=', 'sig=') as '[secret]'; object ids, and a generated resource
name as a path segment (20 or more hex digits, #342), as '<id>'; tenant data and the run's
subscription name (--subscription-name, '[yoursubscription]'), also as a regular expression escapes
it, as the Redactor's tokens; any other e-mail address as '<email>'; a value a call typed and an
element's value attribute as '[typed]' and '[value]' (recording.scrub lists what it cannot recognise
and what it masks that only looks like one of these: 'Group@2x.png', 'ResetPassword=true').
Scrubbing twice changes nothing, so the records a -Resume reloads stay as written. A results.jsonl
written before #212 keeps its old lines as they are: a resume cleans them for the summary only, so
such a file is not safe to share. A proposed edit's new label is scrubbed the same way; the rest of
its line is the guide's own text and is never redacted. The summary names the run folder relative to
the repository (or by its name alone), never by an absolute path. The *.aria.txt files are scrubbed
with every line kept, and the value of a text field named like a password or other credential is
masked there too (the Portal's auto-generated password is in an accessibility snapshot). The text a
step's result is checked by, as the person types it, is kept in the recording scrubbed the same way.
The screenshots are not scrubbed: crop and anonymise them by hand.

When a label is not on screen, the person answers at the prompt (decide.py). For a field it shows
the value the run will type, not the guide's (recording.prompt_value, #210): after the recording's
placeholders and valueOverrides, saying '(from the recording's valueOverrides)' or '(the guide's,
with the recording's placeholders)' and naming any environment variable it was read from, scrubbed
as the candidates are. So a typed secret shows as '[secret]', and so does any value read from the
environment but an address, shown as its '${NAME}', and the tenant prefix, shown as '[yourtenant]'
(recording.typed_secrets): a recording's placeholder reads no other variable, as it fills any label,
and its valueOverride reads one only into a field that names a secret
(recording.env_override_problems, checked by tests/Guide-Drift-Recording.Tests.ps1). A tag is
decided as a field is (recording.tag_action): its value is typed, and its record keeps the value
typed, scrubbed; an override's '[Leave blank]' leaves it out ('left out'), and a [token] left or an
instruction is reported as unknown, never typed as written. At the prompt, a number uses that
element as the guide's, renamed (misleading drift); 'c <number>' uses it, the difference cosmetic;
'w <number>' uses it as a workaround, not as the guide's element (#211: misleading drift, never
written to the recording, so the next run asks again); 'g' gone (blocking drift); 'i' ignore; 'u'
unknown. A pick by number or with 'c' whose name the recording cannot keep, as it holds an id, an
address outside the tenant or a secret (Runner.recordable, the rule a typed result text follows), is
used as a workaround all the same, and the console says so (#315): replay looks the element up by
the name the recording keeps, and a masked one would never be found. A drift acted on under another
name proposes a guide edit (the summary's 'proposed edits': the guide line with the bold label
replaced), misleading or cosmetic (a change of case is a real rename), only when its new text
belongs in the guide (Runner.not_proposed, #211). It proposes none when the element was used as a
workaround (and a workaround at the step's first item records no start blade); when the step has a
wrong-blade record earlier in the step or its start is excused (see the start of a step below), as
the Portal was then not where the guide leads; or when the Portal's name, scrubbed, holds a
redaction token (recording.redaction_tokens: '[tenantname]', '[yoursubscription]', '<id>',
'[secret]' or any other the Redactor or scrub writes), as it carries tenant or personal data; or
when the Portal's name is the label plus one of its decorations (see the lookup below, #244), which
the learner does not see. The first of these that applies is the reason given. Such a drift is
written to results.jsonl all the same; the record's "notProposed" and the summary's 'not proposed'
say why, and a workaround's record has "workaround": true. The summary also holds back an edit that
a record written before #211 proposes and that brings a token into the guide line, and one that a
record written before #244 proposes for a decorated name.

The console is scrubbed only in part: an error before or during the run is shown as a record
keeps it, a crash as its frames (file, line, function) and each error's scrubbed first line
(redacted_traceback), never Python's own traceback, and the decider's list of candidates is
scrubbed. The rest is not: Invoke-GuideDrift.ps1 prints the tenant (id and domain) and the
subscription before the run, and run.py prints the run folder's absolute path. Copy the summary,
not the console.

The runner acts only on a visible element within the window's width (the Portal parks earlier blades
off to the left; below the fold is fine, it scrolls there first), and only on one: several matches
are reported as unknown rather than guessed, except that when each of them sits in a blade (a
[role=region], or a <section> named by aria-labelledby or aria-label, which the Portal's blades are),
the blades differ and the right-most, newest blade holds only one, that one is acted
on (newest_blade: a resource group's pane stays open beside the list it came from, and both menus
show 'Tags'). A decorated name (find_decorated, below) keeps the stricter rule on purpose: several
are ambiguous wherever they sit, as a decoration is a looser match than the plain name. It refuses
to click or fill an element whose name contains the word delete, remove, reset, revoke, disable,
block, purge or sign out, unless the guide's own label does too. A guide's 'Search for **X**' is
typed into the Portal's global search, and the result named exactly X in its dropdown is opened (the
Services entry, never Marketplace or Documentation); when the Portal lists a service category under
another name, its Services entry with the group's words after the label ('Resource groups Resource
Manager' for 'Resource groups', #342: decide.Decoration.search) is the result, but only when there
is no exact one, and never under Marketplace or Documentation or beside several. A search whose
results never load (no results list before the deadline) is closed and typed once more; when that
fails, or no result is found, the dropdown's accessibility tree (the whole frame when there was no
list) is kept as search-<step>.aria.txt in the run folder. A search inside a blade ('Search for
**"Owner"**' in a role assignment, scope 'blade') is typed into that blade's own search box, the
only one on screen besides the top one, and the result is checked for, not clicked: the guide's next
item clicks it. Plain text counts only when it is, or sits inside, a link, button or other
interactive element. When nothing on screen has the label's name, an element whose name is the label
plus one of the Portal's decorations, words the screen does not show beside the label
(decide.DECORATIONS, #244: a list row's check box 'Select row X' for an action, a required field's
marker 'X *', a field label's info icon and marker, 'X information *', or a search result's group,
'X Resource Manager', found in the global search only), is the guide's element as well
(find_decorated): a match, so nobody is asked, nothing is recorded and no guide edit is proposed. It
is looked for once SETTLE_MS of looking has not found the plain name, which a blade still rendering
may show later, and that time starts again once a loading blade has rendered and once the person has
opened a form. A decoration counts only on the roles it decorates (a button or link of those words
is another element), two decorated elements are ambiguous as two plain ones are, and a plain name
that is on screen more than once as text is not found as before, never replaced by a decorated one.
Known gap: a field label with an info icon and no required marker is presumably named 'X
information', but no run has seen one, so that suffix alone is no decoration and the person is
asked. Such a row's check box is acted on as one the person picked: 'Search for and select **X**'
states no state (parse.py, #296), so it is clicked, which clears a row already ticked; 'Check **X**'
leaves it ticked. A person who picks a decorated name on a role it decorates all the same (by number
or with 'c') uses it, no drift either (decide.py).

A picker row is the guide's element as well (find_row_control, #342): a policy picker names the
policy in a cell of the row and holds a radio named 'Select' (or a check box) in it, so for an
action nothing else has the name, the visible row (never the header row) with a grid cell or cell
named exactly the label gives its one radio, or else its one check box that is no decoration of the
label. 'Allowed locations' is not the row 'Azure Cosmos DB allowed locations'; two rows of that
exact cell are ambiguous, and a row without one such control is not found. It is looked for after
the decorated names, from SETTLE_MS on, is a match with nothing recorded and no guide edit, and is
selected as a stated 'Check' is (set_state: a radio is selected, a check box ticked), so a row
already selected is 'already set' and selecting never clears it.

A field (and an action whose control opens a list) is the guide's element as well when its label is
plain text with the control right after it (find_by_text_label, #342): the Advisor alert's three
combo boxes have no accessible name and the texts 'Category', 'Sub-category' and 'Impact level'
before them; a budget's 'Name' is a text box named 'Enter a unique name'. The text must be the label
alone (whole text, no link, button or other interactive element), and the first control after it in
document order (input, select, textarea, or role combobox, textbox, listbox, spinbutton, radiogroup)
must come before any other text, whatever its own name. The same text twice is ambiguous unless the
controls sit in different blades, when the newest blade's is the one. It is looked for after the
decorated names, from SETTLE_MS on, is a match with nothing recorded and no guide edit, and counts
as a field that can be filled in, so a form whose first field is found this way is open (find_form)
and writes no wrong-blade record.

A label is looked for until FIND_TIMEOUT_MS has passed, as a blade renders its controls after its
heading; when SETTLE_MS of that finds nothing, the blade menu's collapsed groups are opened ('Expand
all headers', the newest blade's button when several blades show one) and the looking goes on to the
same deadline. The groups count as open once that blade shows 'Collapse all headers' within
SETTLE_MS; a click while the menu still reads 'Loading...' changes nothing, so it is clicked again
on a later look, EXPAND_TRIES times at most per item. When the deadline passes while a blade is
still loading (blade_still_loading: a close button reads "Close content 'undefined'", or the newest
blade's title heading has no content after it, or a part of it is named 'Loading...' as Cost
analysis' date range button is while its VIEW list has not come yet, or no frame could be read at
all, as when the Portal
was too busy to answer within the snapshot's time while a subscription's overview rendered, run
20261017-003656), the console says so once and the label is looked for up to BLADE_LOAD_TIMEOUT_MS
more (BLADE_EMPTY_TIMEOUT_MS for a titled, busy or unread blade); once the blade has rendered, it is looked
for FIND_TIMEOUT_MS again. Only then is the person asked. A blade
showing the Portal's error screen instead (blade_shows_error, #614) gets its Refresh clicked once
and the label looked for again; still missing, the item is unknown with the screen's text, kept as
blade-<step>-<line>.error.txt, and nobody is asked. A blade still empty at its limit whose iframe is
on screen while no child frame is in the window (blade_frame_out_of_reach, #614) gets the page
reloaded once per item, and the label is looked for again before the person is asked.

A combo box whose own box has no width or no height (ng-select, Cost analysis' VIEW list: a
zero-width input inside the visible container) counts as visible when its nearest ancestor with a
box is (ZERO_SIZE_COMBOBOX_JS), and is clicked there (click_target): Playwright neither sees nor
clicks a zero-width element. An action is looked up among combo boxes too, after every other action
role, so 'Open the **VIEW** list' opens it and the item's next label is picked from that list.

A Portal deployment takes from seconds to ten minutes, so before the blade check, a lookup that
found nothing waits for one that the screen shows still running (issue #328, wait_for_deployment):
a line of the accessibility tree, in the main frame or a child frame within the window's columns,
whose whole text starts with 'Deployment is in progress' (the deployment overview), 'Deployment
in progress' or 'Initializing deployment' (its notification; DEPLOYMENT_RUNNING_TEXT, which says
where the texts come from and that no run has confirmed them yet). The console says so once, and
how long the run waits at most (--deployment-timeout-minutes, 30 by default), then every
DEPLOYMENT_SAY_S how long it has waited. The label is looked for every DEPLOYMENT_POLL_MS
meanwhile; a read of the screen whose main frame cannot be read or shows nothing says nothing, and
the wait goes on. While the overview itself says 'Deployment is in progress', it is refreshed every
DEPLOYMENT_REFRESH_S between polls (refresh_overview: the last visible Refresh button, else a
reload of the page), as it can keep that title after ARM has finished. Once the deployment has ended,
the label is looked for FIND_TIMEOUT_MS again, then as above. A failure ('Your deployment failed',
'Deployment failed') ends the item as unknown with the Portal's text and the line after it,
scrubbed as any observed text, and so does a deployment still running after the longest wait; the
person is not asked about the label then, and nothing is recorded: nothing about it is known to be
missing. Only a new failure counts: one on screen when a wait starts is an earlier deployment's,
means only that the running one has ended once it is gone, and counts as reported; one this run
has reported (the overview or notification of a step that failed and was skipped or done by hand,
or the same text from a new deployment) is said to be still on screen, and the lookup goes on as
without a deployment (the blade check, the recording's decision, the global search, the person);
what the person answers there is used in this run only, a pick as a workaround, and never recorded,
as the Portal may not be where the guide leads. A
failure's identity is its text and the line after it, unless that line is a deployment's status
too (DEPLOYMENT_STATUS_TEXTS). A label, a form's first field (find_form) and a resource
a chain names are waited for so, and the Expected Result is too after its RESULT_TIMEOUT_S
(check_result). Without a deployment on screen nothing waits longer than before, and a recording
needs nothing for it; a label's miss reads the screen once for both checks, as the blade check
alone did, and the Expected Result's miss reads it once more than before. The start of a step
(check_start) is not waited for: the deployment overview's address is set when it opens, not when
it ends.

A view can list a label minutes after the step before it made it: Policy's Compliance grid shows
an assignment only after the next evaluation (step 1.3.10). A step entry says so with '"lateLabels":
{"<label>": <minutes>}', whole minutes from 1 to 60 (recording.late_minutes; run.py refuses to start
on any other value, recording.late_label_problems, as on a skip without a reason). Only for that
label, once the lookup above found nothing and before the recording's decision or the person is
asked (Runner.wait_for_late_view): the console says once how long the run waits, then every
LATE_POLL_S the view is refreshed (Runner.refresh_view: the newest blade's one visible 'Refresh'
is clicked, a button or a menu item alike, chosen among both roles together by newest_blade; when
the screen shows none, or several it cannot tell apart, the page is reloaded, and a reload that
times out is said on the console and the wait goes on) and the label is looked for
FIND_TIMEOUT_MS; every DEPLOYMENT_SAY_S the console says how long the run has waited. The refresh
comes before the limit is checked, so N minutes give N refreshes, the last one at the limit and
looked at too. After that it goes on as without the wait, so a label that never shows is still
reported or asked about; a label without an entry is never waited for, as a real drift would
cost minutes on every run.

A resource a navigation chain names in a code span ('**Load balancers** -> `dev-skycraft-swc-lb`
-> **Backend pools**', parse.py's "resources") is opened as the one visible link, grid cell or row
of that exact name, once the recording's placeholders are filled; a name with a placeholder left
is unknown. It is looked for as long as a label. When it opens the chain and is not on screen
(such a chain may start from anywhere: 'Navigate to `prodskycraftswcsa` -> ...'), the name is
typed into the Portal's global search and the result named exactly so is opened, as for a
'Search for **X**' item; a search that finds nothing is closed again. Later in a chain it is
looked for on screen only: the label before it opened the list or picker it is in (an endpoint
picker in a wizard, a vault's backup items), and a search would leave that. The person is never
asked about it: when it is not found, the step fails with blocking drift in category
'missing-resource' and no proposed edit, as an earlier step, another lab or the view the run is
on is at fault, not the guide's name (issue #199). Its screenshot is not marked stale for it.

A navigation item with a "field" (parse.py, issue #250: 'Flow log type: **Virtual network** ->
**+ Select target resource** -> ... -> `prod-skycraft-swc-vnet`') picks that field's value
through its chain: the field is looked up as a field is and clicked, never filled, which opens
its picker; it is asked about like any label when it is not found. The chain's labels and
resource names follow; a resource at the chain's start is listed in the picker, so it is looked
for on screen only.

A label of an action or navigation item that opens a list (#342: 1.3.9's **Allowed locations** is
the text before the combo box 'Location', found by that text, find_by_text_label) keeps it as
Runner.open_list for the rest of the item; whether the control opens a list (opens_a_list) is read
before it is clicked, as a click may close a form or open a blade. Each later label is looked for as
an option of that list first (find_in_list: an option or tree item in the popup the combo box names,
else on screen, under a region prefix too; when it is not there, the list's filter box is typed
into, then the list is scrolled, as pick_option does), and is put in the state the guide gives it as
any option is (toggle_kind: 'already set' without a click for a region that is ticked already), or
clicked when the guide gives none. A label the list does not hold is looked for on screen as before.
When the item ends (also when it failed), a list still open is closed with Escape on its combo box,
so the next tab click is not intercepted, unless no later label was looked for in it: a list that
the item's last label opened is the next item's to pick from. The list is forgotten at each item.

When a step does not go through, the person chooses: c, finish it by hand and continue; s, skip
this step and continue with the next one, giving the reason, which the summary lists under
'skipped' (the step's own findings stay counted, and a later step that needed it may fail too
and is asked about the same way); e, end the lab: skip the rest and finish; or q, stop and keep
the state. Closed input ends the lab. A step finished by hand (c) records the view the Portal
shows when the person answers, as a step that went through does (issue #206). --state records
the completed steps (a skipped step among them, so a resume passes over it) and the step a
-Resume starts at (the one in progress, or the one that failed); a resume first asks whether
that step finished (y), must be redone (n) or is skipped (s, as above but without a reason). A
run that ends normally, whatever was skipped, marks the state finished, and it cannot be resumed.
A resumed run is the same run: it keeps the state's run id (ignoring --run-id), writes into the
same --log-dir/<run id>/ folder, and its summary and exit code cover every step of every part. A
step redone (n) counts only its new attempt, however often the run is resumed after it (issue
#222): before that attempt, when the earlier attempt left records, results.jsonl gets a marker
("kind": "redo", the step's id), and so does a step the recording skips since (see below); a
resume drops the step's records before its last marker, so the file keeps every attempt while the
summary, the exit code and the failure prompt see the last one only. The marker is never a finding
and never in summary.md. A results.jsonl written before #222 has no markers: every record in it
counts, so a step redone and completed there may still count its earlier attempt. A line of
results.jsonl that is JSON but no record of a step is skipped with a warning; a line cut short is
skipped without one. --resume with --from-step at a later step does not redo the step in flight:
it is passed over, and its records stay counted. A run without --resume refuses to start (254)
when its run folder already holds a results.jsonl, rather than append to another run's records or
move them aside: continue that run with --resume, or give this one another --run-id.

A resumed run, and one started with --from-step, has a new browser on the Microsoft Entra ID
overview, not where the stopped run left the Portal (issue #206). So before the first step that
runs, the Portal is brought to the view that step starts from (Runner.start_view): the view the
recording keeps for the last step performed before it, passing over steps the recording skips.
After y that is the view the step in flight ended on; after n, the view the step before it ended
on, so that it is redone from there; after s, the skipped step's own view when it has one (from
an earlier run), or else the view it started from, as a failed step records none. The run opens
that view itself, pinned to the tenant, when it can: not when the view names an object by id
('<id>': the recording leaves ids out), keeps a '[token]' or '${NAME}' this run cannot fill in
(an environment variable that is not set), or is no Portal view; then it opens the blade the
recording says the step starts on, when that one can be opened (#614). Otherwise it prints the view
and why it cannot open it, or says that no view is recorded for that step. Either way it waits
for Enter, as the recording keeps no query string and a view opened on its own has none of the
blades the guide opened before it: the person checks the Portal and corrects it. The answer to
the resume question is saved only then, so closed input there leaves the state as it was.

A view is recorded only from a Portal page, and only without tenant or personal data
(Redactor.view_url): the tenant pin, query strings, object ids (with or without hyphens) and
generated resource names (a path segment of 20 or more hex digits: a Policy assignment's name in
step 1.3.10's Compliance view, #342) are left out, as '<id>' for an id or a name, and a view that
still holds an address, a guest user principal name, an id, such a name or tenant data once
percent-decoded is recorded as none.

Each step starts on a blade, and the run checks it is the right one (issue #207). The recording
keeps, as the step's "startBlade", the blade part of the view the step began on (view_blade:
'Microsoft_AAD_IAM/GroupDetailsMenuBlade/~/Members', without the blade's inputs except a Browse
blade's resourceType, cut from the redacted view, so a view recorded as none gives none). It is
recorded only when none is, once the step's first item has gone through, with or without the
person's help (a step whose first item fails may have started on the wrong blade), from the address
read before that item once two readings SETTLE_MS apart agree (the Portal changes it a moment after
a Create or Save), and the console says "Recorded: step X starts on <blade>" so that the person
notices a wrong one. Before the first item of a step with a recorded blade, the open blade is
compared with it (same_blade: regardless of case and of a trailing overview) for up to
FIND_TIMEOUT_MS; when it never matches, the run reports misleading drift in category 'wrong-blade',
"the step starts on X, the Portal is on Y; the guide does not say how to get there", asks the
person to bring the Portal to X and press Enter (closed input goes on as well), and performs the
step. The first step after a resume or --from-step (its browser is new; the resume message names
the blade), the first step after a step the recording skips, and the first after a step the person
skipped with 's' (the Portal is wherever the failed step left it) are asked about the same way,
with the reason and without a record: the guide is not at fault there. No blade is recorded for the
latter two, as it would depend on the skip: so while a recorded skip stays, the start of the step
after it is not checked (a blade recorded before the skip was added is only asked about). A step
whose first item is a global search, or a chain that opens with a resource name (looked up there),
may start anywhere and is neither checked nor recorded, and neither is a step begun on a view the
run cannot name. A recorded blade that is wrong is deleted from the recording by hand; the next
supervised run records it again. The first field acted on after anything but a field starts a form
(the rows of a form table, or '**Label**: value' items in a row), and is looked for only as a field
that can be filled in (editable, as fill_field would act on it: a text field that is not read-only
or already shows the value, any other control, or a labelled container holding a control that takes
a value), so the lookup never lands on a list's column or a read-only summary. When there is none,
the run reports the same drift ("no form with a field 'X' is open; ..."), unless the step's start
was already reported or excused (one cause, one record), asks the person to open the form and press
Enter, then looks the field up as usual; when this happens at the step's first item, the form's
blade is the one recorded. A first field the recording holds a decision for is not checked: replay
finds it. Neither drift makes the guide's screenshots stale or counts in the exit code.

A field is filled as its control takes a value: a text box is typed into, a combo box or a drop-down
has the option of the value picked, a check box or switch is ticked or cleared. An option is an
entry of role option or treeitem (a tree is a list too: Cost Management's 'Reset period'), looked
for inside the list the combo box names, else on screen; its name matches whole, or else after the
region prefix the Portal puts before a location ('Sweden Central' picks '(Europe) Sweden Central';
two such entries are ambiguous), and a field showing the prefixed name is already set. When the open
list holds one search box or text box, or the combo box is an editable input, the value (without its
prefix) is typed into it first; an option still missing is looked for in a list that scrolls, a page
at a time, up to LIST_SCROLL_PAGES pages. One not found leaves the open list's tree, scrubbed, as
list-<step>-<line>.aria.txt in the run folder. A field label that names a container rather than a
control (fill_parts) is filled through what it holds: its one text box; the Portal's user principal
name, a text box and a domain combo box; or a radio group (issue #294: a storage account's
'Performance', Standard or Premium), radios and no combo box, a text box among them or not (an
'Other' option's), where the radio the value names is selected and nothing is typed. When a <label>,
a wrapper and a radio group all carry the field's name (1.3.5's 'Policy enforcement', #342), the
radio group that holds radios is the field (one_field: after a control that takes a value and a
button that opens a list), and it is filled so. The value names a radio, compared regardless of case
and of surrounding whitespace, by its whole accessible name; when no radio has that name, by the
part of the name before its first ':' (the Portal names the radios 'Standard: Recommended for most
scenarios (general-purpose v2 account)' and 'Premium: ...'); when none has that either, by the same
two with the value's remarks in parentheses removed ('None (NSG already on subnet)' names 'None'). A
value that names no radio is unknown, and the observation lists the radios' names; one that names
several by the rule that matched is unknown as ambiguous. A radio already selected is 'already set',
so a re-run changes nothing. A radio found as the field itself (by its own name, or picked by the
person) is selected when the value names it or states 'checked'; 'unchecked' leaves one not selected
as it is, and is unknown for a selected one, which only selecting another radio clears. Accessible
names come from the accessibility snapshot, read as the YAML Playwright writes (snapshot_key): a key
holding ': ' is single-quoted and its name JSON-escaped.

A check box is ticked or cleared with set_checked(), or through its label when Fluent UI's tick mark
intercepts that click, and its state is then read back: one that does not change is unknown. A label
of an action or a navigation that the guide gives a state ('Check **X**', 'Uncheck **X**', 'Under
**Recovery**, enable **X**'; parse.py's "checked" and "unchecked", issue #296) is looked up as any
other label (a switch is among the roles looked for), and when the element found is a check box,
switch or radio it is set as a field's state is (set_state), never toggled: 'already set' without a
click when it holds the state (also when it is disabled), ticked or cleared otherwise. A radio is
selected for 'checked'; 'unchecked' leaves one not selected as it is and is unknown for a selected
one. So a box the Portal's default or an earlier run ticked (5.2.8's diagnostic setting, edited
after a deployment script created it) is not cleared. An entry of a multi-select list (role option,
treeitem, menuitemcheckbox or menuitemradio) is set the same way, by its aria-selected or
aria-checked, read back after one click (unknown when it does not change), so an option already
selected ('North Europe' in 1.3.9's Allowed locations, #342) is not clicked again and cleared; an
entry without that attribute that holds exactly one check box is set through the box, and one with
neither is clicked as before. Any other element, a button named 'Enable ...', is clicked as a label
without a state is, unless the words that give the state are no click (parse.py's "stateOnly":
'Toggle **X** to **Enabled**', 'Leave **X** unchecked', 'Make sure **X** is checked'): then it is
unknown, "the guide sets 'X' to checked, but it is no switch, check box or radio".

A step whose recording entry carries '"skip": "<reason>"' (an optional or conceptual step that
would create resources, or the other option of a lettered pair; issue #200) is never performed:
the Portal is not touched for it, no screenshot is taken, and the summary lists it under
'skipped' with that reason. It counts as completed, so a resume passes over it, and later steps
run as usual. The step after it therefore starts on the view the step before the skip ended on,
without the blade the skipped step would have opened or the resources it would have created, and
fails if it needed them: skip only a step whose blade and resources no later step needs, or skip
those later steps too. The skip wins over everything else the entry records: its decisions, value
overrides and result are kept, for the day the skip is removed, but not read. The reason must
be a non-empty string (recording.skip_reason); the run refuses to start otherwise. A step that
was in flight when a run stopped and is skipped in the recording since (it failed, the person
answered q and added the skip) is not asked about on -Resume: its stopped attempt's findings are
dropped, as a redone step's are (behind a marker, issue #222), and it is skipped like any other.
So are the findings of a step completed in an earlier part and skipped in the recording since:
the resume lists it as skipped by the recording, once. All of this is written only once the
resume has its answers, so a run that does not start (254) leaves results.jsonl as it was.

A step the run performs whose label holds '[youraccount]' ('Search for your own account', 4.4.7,
recording.account_steps) needs the signed-in account's display name in the environment variable
SKYCRAFT_GUIDE_DRIFT_ACCOUNT (Invoke-GuideDrift.ps1 reads it from Azure), else the run refuses to
start (254) as for the subscription's name.

A step the run performs whose label holds '[yoursubscription]' (1.3.18 item 2,
recording.subscription_steps) needs the run's subscription name: without --subscription-name, or
with one shorter than the Redactor redacts (Redactor.PREFIX_MIN), the run refuses to start (254)
before the browser opens, as the label would not be found and the person's pick of the
subscription's link would reach the recording as the literal name.

Exit code: blocking drifts plus unknowns, capped at 250, when the run ends normally; 254 when a
precondition, a guard or the state stopped it before the first step; 255 when it stopped mid-run
(Ctrl+C, 'q', a closed window, a crash) with the state kept for -Resume, so nothing is cleaned up.

Usage (normally via Invoke-GuideDrift.ps1):
  python run.py --steps steps.json --recording recordings/lab-1.1.json --log-dir <dir>
                --run-id 20261007-100000 --tenant-id <guid> --tenant-domain contoso.onmicrosoft.com
                --state <path> --auth-state <path> [--tenant-name "Contoso Ltd"]
                [--subscription-name "Example Subscription"]
                [--from-step 1.1.6] [--resume] [--deployment-timeout-minutes 30]
"""
from __future__ import annotations

import argparse
import datetime as dt
import itertools
import json
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Callable, Iterator, TypeVar
from urllib.parse import urlsplit

from playwright.sync_api import Browser, ElementHandle, Error as PlaywrightError, Frame, Locator, Page, sync_playwright

sys.path.insert(0, str(Path(__file__).parent))
from decide import DECORATIONS, decoration_of  # noqa: E402
from recording import literal_pattern  # noqa: E402
from decide import Candidate, Decision, HumanDecider, ReplayDecider, decide, label_key  # noqa: E402
from recording import (LABEL_ROLES, REMARK, EntryNames, Redactor, checkbox_state, env_secrets,  # noqa: E402
                       missing_env, field_action, late_label_problems, late_minutes, rejected_candidates,
                       resource_name, skip_reason, subscription_steps, fully_decoded, same_blade,
                       start_blade, view_blade, write_json, account_display_name, account_steps, ACCOUNT_ENV)
from recording import (error_text, mask_long_codes, one_line, prompt_value, redaction_tokens, scrub, tag_action,  # noqa: E402
                       typed_secrets)

Found = TypeVar("Found")     # what in_time() looks for

PORTAL = "https://portal.azure.com"
ENTRA_OVERVIEW = "/view/Microsoft_AAD_IAM/ActiveDirectoryMenuBlade/~/Overview"
# A token left in a recorded view once the Redactor restored it: '[token]' or '${NAME}', which this
# run cannot fill in, so the view is not opened on resume (#206).
UNFILLED_TOKEN = re.compile(r"\[[^\]]*\]|\$\{[^}]*\}?")
# Two reasons a drift proposes no guide edit (Runner.not_proposed, #211): the element was used as a
# workaround ('w <number>'), and the Portal's name holds a redaction token.
WORKAROUND_REASON = "used as a workaround, not as the guide's element"
TOKEN_REASON = "the Portal's name holds tenant or personal data ({token})"
# A name that is the guide's label plus a decoration the screen does not show (#244).
DECORATION_REASON = "the Portal's name only decorates the guide's label ({what})"


def guide_at_fault(record: dict) -> bool:
    """Whether a drift record says the guide differs from the Portal (#318): it proposes an edit, or
    it is held back only for its token reason (the Portal's name holds tenant data, so the label
    differs but cannot be written into the guide). A drift with any other 'notProposed' reason, a
    workaround, a wrong blade, an excused start or a decoration, says nothing about the guide."""
    why = record.get("notProposed")
    return not why or why.startswith(TOKEN_REASON.split("{")[0])
# Why a pick at the prompt is used as a workaround and not recorded (#315): replay looks the element
# up by the name the recording keeps, and the recording cannot keep this one (Runner.recordable).
UNRECORDABLE_NAME = ("That element's name holds an id, an address or a secret, which the recording cannot keep: "
                     "it is used as a workaround in this run, with no guide edit, and the next run asks again.")
# Why the person's answer about a label looked up past a deployment failure is not recorded (#328).
PAST_FAILURE = ("A deployment failure is on screen, so that answer is used in this run only, as a workaround with "
                "no guide edit, and is not written to the recording: the next run asks again.")
SETTLE_MS = 1500
FIND_TIMEOUT_MS = 8000
CHECK_TIMEOUT_MS = 2000     # set_checked() before the label is tried, and the wait for its effect
LATE_CLICK_MS = 750         # how long an intercepted set_checked() may take to show, before the label
RESULT_TIMEOUT_S = 15
# A text the guide says is in the notification bell ('open the notification bell if it is not on
# screen', 1.3.12) is looked for in the Notifications pane when its toast is gone (#710).
BELL_IN_GUIDE = re.compile(r"notification bell", re.IGNORECASE)
BELL_BUTTON = "Notifications"
# A result the guide puts on a tab ('On the **Role assignments** tab of ...', 4.4.7): after the Add role
# assignment wizard the Portal shows the Check access tab, so the named tab is opened (#759).
TAB_IN_RESULT = re.compile(r"^(?:On the|The) \*\*([^*]+)\*\* tab\b")
# 'Browse for files' opens the system's file dialog; the item names the file in a code span (4.2.11,
# 4.4.8: 'choose your `hello-skycraft.txt`'), which the runner hands over without a dialog (#759).
BROWSE_FILES = "Browse for files"
TEXT_FILE = re.compile(r"`([\w.-]+\.txt)`")
BELL_LOOK_S = 5
# How much longer a label is looked for while the newest blade is still loading (issue #233): on a
# slow Portal a blade's frame opens well before its form or list does.
BLADE_LOAD_TIMEOUT_MS = 60000
# The same for a blade whose title is there but whose content is not: a blade that has nothing
# but its title and buttons for good (a read-only summary) costs this much, not a minute.
BLADE_EMPTY_TIMEOUT_MS = 20000
# What the Portal shows while a deployment runs and once it has failed (#328), as the whole text of
# one line of the accessibility tree (snapshot_text), regardless of case. The deployment overview
# a Create opens is titled 'Deployment is in progress', then 'Your deployment is complete' or 'Your
# deployment failed' (Microsoft Learn: container-apps/quickstart-portal, and
# troubleshoot/azure/azure-kubernetes/extensions/troubleshoot-failed-kubernetes-deployment-offer);
# the notification of a deployment reads 'Deployment in progress...', then 'Deployment succeeded' or
# 'Deployment failed'. No guide screenshot shows either and no run has read them yet: the first
# supervised run of a lab that deploys confirms them (blade-*.aria.txt keeps what a lookup that
# found nothing read). A complete or succeeded deployment is none: nothing is waited for.
# The Chrome pass of Module 2 (2026-10-15, #328) saw the overview texts and a notification that
# reads 'Initializing deployment...' first.
DEPLOYMENT_RUNNING_TEXT = re.compile(r"^(?:deployment is in progress|deployment in progress|initializing deployment)\b",
                                     re.IGNORECASE)
# The overview's own running title: it can stay after ARM has finished until its Refresh is
# clicked (Bastion, a private DNS zone, a load balancer; #328). A notification updates by itself.
DEPLOYMENT_OVERVIEW_RUNNING = re.compile(r"^deployment is in progress\b", re.IGNORECASE)
DEPLOYMENT_FAILED_TEXT = re.compile(r"^(?:your deployment failed|deployment failed)\b", re.IGNORECASE)
DEPLOYMENT_ENDED_TEXT = re.compile(r"^(?:your deployment is complete|deployment succeeded)\b", re.IGNORECASE)
DEPLOYMENT_STATUS_TEXTS = (DEPLOYMENT_RUNNING_TEXT, DEPLOYMENT_FAILED_TEXT, DEPLOYMENT_ENDED_TEXT)
# How long a lookup waits at most for a deployment still running (--deployment-timeout-minutes,
# -DeploymentTimeoutMinutes), how often it looks again meanwhile, and how often the console says
# that it is still waiting.
DEPLOYMENT_TIMEOUT_MIN = 30
DEPLOYMENT_POLL_MS = 5000
DEPLOYMENT_SAY_S = 60
# How often a wait refreshes a deployment overview still running: its Refresh button, or a reload
# of the page when there is none.
DEPLOYMENT_REFRESH_S = 30
# A view that lists a label only later ("lateLabels", Runner.wait_for_late_view): how often it is
# refreshed, and the button that does it.
LATE_POLL_S = 60
REFRESH = "Refresh"
# A blade's or pane's close button, named after its title: "Close content 'New Group'". The title
# reads 'undefined' while the blade's content is still loading.
BLADE_CLOSE = re.compile(r"^Close content '(?P<title>.*)'$")
BLADE_CLOSE_LOADED = re.compile(r"^Close content '(?!undefined'$).*'$")      # not of a blade still loading
# The close button of a callout the Portal opens over a form after a choice; while it is open the
# form's controls are out of the accessibility tree (#656: 'Compare workloads' after a storage
# account's Primary service).
CALLOUT_DISMISS = re.compile(r"^dismiss$", re.IGNORECASE)
UNTITLED_BLADE = "undefined"
# What blade_still_loading() answers: a close button titled 'undefined', a titled blade with no
# content after its heading, or no frame read at all.
BLADE_UNTITLED, BLADE_EMPTY, BLADE_UNREAD, BLADE_BUSY = "untitled", "empty", "unread", "busy"
# The whole name of an element the Portal shows while a part of a blade still loads: Cost analysis'
# date range button reads 'Loading... ' for seconds after the blade's title, and its VIEW list
# comes only then (run 20261017-095926, about 13 s after the blade opened).
LOADING_NAME = re.compile(r"^Loading(?:\.\.\.|\u2026)?\s*$")
# What a rendered blade shows after its title: form controls, list rows, tabs, tables, prose.
# Buttons, links and bare text do not count, as the blade's header has them (Maximize, Close)
# before anything else renders.
BLADE_CONTENT_ROLES = ("textbox", "searchbox", "combobox", "checkbox", "radio", "switch", "spinbutton",
                       "slider", "listbox", "row", "tab", "tabpanel", "table", "grid", "paragraph",
                       "term", "definition")
CANDIDATE_ROLES = ("button", "link", "menuitem", "tab", "treeitem", "option", "textbox",
                   "combobox", "checkbox", "radio", "switch", "heading", "cell")
FIELD_ROLES = ("textbox", "combobox", "checkbox", "radio")
ACTION_ROLES = ("button", "link", "menuitem", "tab", "treeitem", "option", "checkbox", "radio", "switch")
# What an action's plain name is looked up among (find_exact): a list the guide opens by its name
# ('Open the **VIEW** list', 1.3.18) too, last, so a button or link of that name wins.
ACTION_LOOKUP_ROLES = ACTION_ROLES + ("combobox",)
RESULT_ROLES = ("option", "link", "button", "menuitem")    # entries of the global search's results
# A resource in a Portal list: the link in its name cell, the cell, or the whole row (#199).
RESOURCE_ROLES = ("link", "gridcell", "row")
MISSING_RESOURCE = "missing-resource"    # the category of a resource that is not on screen
RECORDED_SKIP = "recorded-skip"          # the category of a step the recording skips (#200)
CONDITIONAL_SKIP = "conditional-skip"    # the category of an item whose "Only if" does not hold (#745)
# The category of a step that starts on another blade than the recorded one, or of a form whose
# first field cannot be filled in on the open blade: the guide leaves out how to get there (#207).
WRONG_BLADE = "wrong-blade"
# The kind of the marker a redo appends to results.jsonl before its new attempt (#222): a resume
# drops the step's records before its last marker. Never one of the runner's records.
REDO = "redo"
# The fields of a record that finish(), the summary lines and the prompts read without a default:
# every record has them since #189, and a results.jsonl line without one is skipped on resume.
RECORD_FIELDS = ("step", "kind", "label", "outcome", "severity", "category", "skippedBecause", "observed")
# The Portal's global search box, named "Search resources, services, and docs (G+/)".
SEARCH_BOX = re.compile(r"^Search resources")
# A blade's own search box (search scope 'blade'): a search box, or a text box whose accessible
# name or placeholder says search or filter.
BLADE_SEARCH_NAME = re.compile(r"search|filter", re.IGNORECASE)
IN_TOP_BAR_JS = "e => e.closest('[role=banner]') !== null"     # the Portal's top bar, not a blade
# A side pane or dialog the Portal opened over its blades ('Check access' in the IAM blade, 1.2.10).
IN_PANE_JS = ("e => e.closest('[role=dialog], [role=complementary], [aria-modal=true], "
              "[class*=contextpane], [class*=ContextPane]') !== null")
# A box whose name says what it searches by ('Search by name or email address').
BOX_BY_NAME = re.compile(r"\b(?:name|e-?mail)\b", re.IGNORECASE)
# A line of an aria_snapshot() as Playwright writes it (snapshot_key): '- ' and a YAML key,
# 'role "name" [flags]', with the name JSON-escaped; the whole key is single-quoted, a quote in it
# doubled, when YAML needs it, as for a ': ' in the name ("- 'radio \"Standard: Recommended
# ...\" [checked]'"). A line holding a child's text or a property ('- text: x', '- /url: y')
# has no name.
SNAPSHOT_LINE = re.compile(r"^\s*-\s+(?:'(?P<quoted>(?:[^']|'')*)'|(?P<plain>[^'].*))")
SNAPSHOT_KEY = re.compile(r'^(?P<role>[a-z]+)(?:\s+"(?P<name>(?:[^"\\]|\\.)*)")?')
LEADING_PLUS = re.compile(r"^\s*\+\s*")   # '+ New user': the Portal names the item 'New user'
# What plain text must be, or sit inside, to count as the element a guide label names.
INTERACTIVE = ("a, button, [role=link], [role=button], [role=menuitem], [role=treeitem], [role=tab], "
               "[role=option], [role=checkbox], [role=radio]")
# A blade menu's button that opens all its collapsed groups ('Manage', 'Monitoring', 'Help').
EXPAND_ALL = "Expand all headers"
COLLAPSE_ALL = "Collapse all headers"       # what a blade's menu shows once its groups are open
# What a conditional item's record observes when its condition does not hold (condition_unmet).
CONDITION_UNMET = "condition not met"
# What a field's or tag's record observes when the form showed the value already, and what a disabled
# submit observes when every value of its form was (Runner.form_unchanged).
ALREADY_SET = "already set"
NOTHING_TO_SAVE = "disabled: nothing to save, every value was already set"
# What a kept outline holds when no frame could be read (save_blade_outline, BLADE_UNREAD).
UNREAD_OUTLINE = "(no frame could be read: the Portal did not answer within the snapshot's time)"
EXPAND_TRIES = 3                            # clicks of 'Expand all headers' per item, while the menu loads
# A blade toolbar's overflow ('...'), which holds the commands that do not fit: a resource group's
# pane opened beside the list is narrow, and 'Delete resource group' goes there (run
# 20261017-123546, 1.3.6). A button or a menu item (OVERFLOW_ROLES).
MORE_COMMANDS = "More commands"
# The newer command bar names it by what it holds: '7 more items' (run 20261208-124832, 1.3.12, #673).
OVERFLOW_NAME = re.compile(r"^(?:More commands|\d+ more items)$")
OVERFLOW_ROLES = ("button", "menuitem")
# The closest region (a blade) holding the element: [its name, its left edge], or null. A region is
# an element of role region, or a <section> named by aria-labelledby or aria-label, which is one
# without the attribute: the Portal's blades are such sections ('section.fxs-blade', labelled by the
# title and subtitle; run 20261017-003656). The name is the text of the elements aria-labelledby
# names, joined by a space, or else the aria-label, as the accessible name is computed.
REGION_OF_JS = "e => e.closest('[role=region], section[aria-labelledby], section[aria-label]')"
BLADE_OF_JS = r"""e => {
  const r = e.closest('[role=region], section[aria-labelledby], section[aria-label]');
  if (!r) return null;
  const ids = (r.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean);
  const texts = ids.map(id => document.getElementById(id)).filter(Boolean).map(x => x.textContent.trim());
  const name = texts.length ? texts.join(' ') : (r.getAttribute('aria-label') || '');
  return [name, r.getBoundingClientRect().left];
}"""
# The blade a submit button sits in (#680): its region, or the body of the child frame that is a
# React blade; null in the main frame outside any region, where no one blade can be told.
BLADE_ROOT_JS = r"""e => {
  const r = e.closest('[role=region], section[aria-labelledby], section[aria-label]');
  if (r) return r;
  const view = e.ownerDocument.defaultView;
  return view && view !== view.top ? e.ownerDocument.body : null;
}"""
# The validation errors that blade shows: the text of every visible role=alert that reads as an
# error ('Validation passed' is an alert too) and every visible text line saying 'is required',
# 'not valid' or 'Validation failed' (a bare 'Required' marks a field, not an error); null when the
# blade is gone or hidden (it closed, or the Portal moved on). Given the blade itself, it reads the same blade.
BLADE_ERRORS_JS = r"""e => {
  const root = (""" + BLADE_ROOT_JS + r""")(e);
  if (!root || !root.isConnected || !root.getClientRects().length) return null;
  const shown = n => n.getClientRects().length > 0 && getComputedStyle(n).visibility !== 'hidden';
  const pattern = /\b(?:is|are) required\b|not valid|validation failed/i;
  const alarming = /\b(?:is|are) required\b|not valid|failed|error|must\b|cannot\b/i;
  // An icon font glyph (private use area) on its own first line would be all a one-line log keeps (#698).
  const clean = s => (s || '').replace(/[\uE000-\uF8FF]/g, '').trim();
  const texts = [];
  for (const a of root.querySelectorAll('[role=alert]')) {
    const t = clean(a.innerText);
    if (t && shown(a) && alarming.test(t) && !/\b(?:passed|succeeded)\b/i.test(t)) texts.push(t);
  }
  const walker = e.ownerDocument.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const t = clean(n.textContent), p = n.parentElement;
    if (t && t.length <= 300 && pattern.test(t) && p && shown(p) && !p.closest('[role=alert]')) texts.push(t);
  }
  return texts;
}"""
# Whether a click at the element's centre reaches it (receives_click): the element at that point is
# the element or inside it; true when the centre is outside the window, which a scroll fixes, and for
# an element without a width or height, which click_target clicks at its ancestor.
HIT_TEST_JS = r"""e => {
  const r = e.getBoundingClientRect();
  if (r.width === 0 || r.height === 0) return true;
  const x = r.left + r.width / 2, y = r.top + r.height / 2;
  if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return true;
  const hit = document.elementFromPoint(x, y);
  // A Fluent UI check box is a transparent input under its label's drawn box; the label passes the click on (#675).
  return !hit || hit === e || e.contains(hit) || [...(e.labels || [])].some(l => l.contains(hit));
}"""
# Two things a scroll does reach, so they are scrolled to the middle and tested again: a tab the blade's
# sticky title covers (Create budget's 'Set alerts' after Next, 1.3.17), and any element scrolled out of
# its vertically scrolling pane (Create virtual network's '+ Add a subnet', 2.1.2, #730). Nothing else:
# scrolling would make a command a toolbar clips (overflow hidden) reachable, which it is not.
TAB_SCROLL_JS = ("e => { const r = e.getBoundingClientRect(), y = r.top + r.height / 2; let out = false; "
                 "for (let n = e.parentElement; n; n = n.parentElement) { "
                 "if (n.scrollHeight <= n.clientHeight || !/auto|scroll/.test(getComputedStyle(n).overflowY)) continue; "
                 "const b = n.getBoundingClientRect(); out = out || y < b.top || y > b.bottom; } "
                 "if (!out && e.getAttribute('role') !== 'tab') return false; "
                 "e.scrollIntoView({block: 'center'}); return (" + HIT_TEST_JS + ")(e); }")
# What blade_of names a blade that is an iframe in no region (a React blade).
IFRAME_BLADE = "(iframe)"
# A field the Portal fixes and draws as plain text, with no control to fill (Add a subnet's 'Name' for
# Azure Bastion, 2.1.2, #730): the label and the value, as leaf text, in one row (at most four
# ancestors up) that holds no control.
SHOWN_TEXT_JS = r"""([label, value]) => {
  const clean = s => (s || '').replace(/[*-]/g, '').replace(/\s+/g, ' ').trim();
  const leaves = root => [...root.querySelectorAll('*')].filter(n => !n.children.length && n.getClientRects().length);
  const controls = 'input, select, textarea, [role=combobox], [role=textbox], [role=checkbox], [role=radio], [role=switch]';
  const named = [...document.querySelectorAll('*')].filter(n => n.getClientRects().length && clean(n.textContent) === label);
  return named.some(n => {
    for (let i = 0, row = n.parentElement; row && i < 4; i++, row = row.parentElement) {
      if (row.querySelector(controls)) return false;
      if (leaves(row).some(x => !n.contains(x) && clean(x.textContent) === value)) return true;
    }
    return false;
  });
}"""
# A combo box whose own box has no width or no height (ng-select's input: Cost analysis' VIEW list,
# run 20261017-003656, a zero-width input inside a 150 px container): the nearest ancestor, at most
# four up, whose box has both, when it is visible and holds no other control; it may be fully
# transparent, as ng-select's '.ng-input' is (opacity 0), since a click still reaches it. Answers that
# ancestor's {x, width} (visible_in checks it against the window's columns), and marks it with
# CLICK_PROXY_ATTR = the token when one is given (click_target clicks it); null for any other
# element, or when no such ancestor is found.
CLICK_PROXY_ATTR = "data-skycraft-click-proxy"
ZERO_SIZE_COMBOBOX_JS = r"""(e, token) => {
  if (e.getAttribute('role') !== 'combobox') return null;
  const own = e.getBoundingClientRect();
  if (own.width > 0 && own.height > 0) return null;
  const controls = 'input, select, textarea, button, a[href], [role=combobox], [role=textbox], '
                 + '[role=button], [role=link], [role=checkbox], [role=radio]';
  let n = e.parentElement;
  for (let i = 0; n && i < 4; i++, n = n.parentElement) {
    const r = n.getBoundingClientRect();
    if (r.width > 0 && r.height > 0) {
      if (!n.checkVisibility({visibilityProperty: true})) return null;
      if (n.querySelectorAll(controls).length !== 1) return null;
      if (token !== null) n.setAttribute('""" + CLICK_PROXY_ATTR + r"""', token);
      return {x: r.x, width: r.width};
    }
  }
  return null;
}"""
# The control that follows a non-interactive text in document order (find_by_text_label, #342): an
# input, select or textarea, or an element of role combobox, textbox, listbox, spinbutton or
# radiogroup, visible, with no other visible text between the two (an icon font glyph, U+E000-U+F8FF, is none: #692). It marks that control with
# NEXT_CONTROL_ATTR = the token it is given (a locator can then find it in its frame) and answers
# whether there is one. A text that is, or sits inside, an interactive element (INTERACTIVE)
# answers false.
NEXT_CONTROL_ATTR = "data-skycraft-next-control"
NEXT_CONTROL_TOKENS = itertools.count(1)
NEXT_CONTROL_JS = (
    "(e, token) => { if (e.closest('" + INTERACTIVE + "')) return false; "
    "const control = 'input:not([type=hidden]), select, textarea, [role=combobox], [role=textbox], "
    "[role=listbox], [role=spinbutton], [role=radiogroup]'; "
    "const shown = n => n.getClientRects().length > 0; "
    "const walker = e.ownerDocument.createTreeWalker(e.ownerDocument.body, "
    "NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT); walker.currentNode = e; "
    "for (let n = walker.nextNode(); n; n = walker.nextNode()) { if (e.contains(n)) continue; "
    "if (n.nodeType === 1) { if (n.matches(control) && shown(n)) { "
    "n.setAttribute('" + NEXT_CONTROL_ATTR + "', token); return true; } } "
    "else if (n.textContent.replace(/[\\uE000-\\uF8FF]/g, '').trim()) { const p = n.parentElement; "
    "if (p && !/^(SCRIPT|STYLE|NOSCRIPT)$/.test(p.tagName) && shown(p)) return false; } } "
    "return false; }")
LIST_FILTER = "Filter"     # the filter box of an open multi-select list (#296, run 20261207-180328)
# The Cost analysis filter list's box is a text box, not a search box (#718, 1.3.18).
LIST_FILTER_ITEMS = re.compile(r"^Filter items\b")
# The two combo boxes under Cost analysis's 'Add filter' once its property is chosen (#718): the
# tag name ('Selection') and the values ('Select a filter value', a list of check boxes).
FILTER_NAME_BOX = re.compile(r"^Selection$")
FILTER_VALUE_BOX = re.compile(r"^Select a filter value$")
FILTER_APPLY = '[role="button"][aria-label="Select filter"]'     # the check mark: no name in the accessibility tree
# refresh_again (#677): the Portal's Refresh (REFRESH), clicked again this often while a new resource is missing.
REFRESH_TRIES = 4
REFRESH_EVERY_S = 3
VALUE_CHOICE_ROLES = ("option", "radio", "checkbox", "switch", "combobox")
# The global search's dropdown when the box names none in aria-controls or aria-owns: a popup of
# these roles that was not visible before typing (MARK_POPUPS_JS records the visible ones first,
# NEW_POPUP_JS asks, UNMARK_POPUPS_JS forgets them after the search). Only when that record could
# not be made does a popup that starts within POPUP_GAP_PX of the box's bottom edge count instead.
POPUP_ROLES = "[role=listbox], [role=dialog], [role=menu], [role=tree], [role=grid]"
POPUP_GAP_PX = 8
MARK_POPUPS_JS = ("selector => { window.__guideDriftPopups = new Set([...document.querySelectorAll(selector)]"
                  ".filter(e => e.getClientRects().length > 0)); }")
NEW_POPUP_JS = "e => window.__guideDriftPopups ? !window.__guideDriftPopups.has(e) : null"
UNMARK_POPUPS_JS = "() => { delete window.__guideDriftPopups; }"
# A text field the person cannot type into: fill() would wait out its whole timeout.
READ_ONLY_JS = ("e => e.readOnly === true || e.hasAttribute('readonly') "
                "|| e.getAttribute('aria-readonly') === 'true'")
# Sections of the global search's dropdown: the service itself, an offer to buy, articles.
SEARCH_PREFERRED = re.compile(r"^Services\b", re.IGNORECASE)
SEARCH_EXCLUDED = re.compile(r"^(?:Marketplace|Documentation)\b", re.IGNORECASE)
# The section where the search lists resources, each as its name and its type (#650).
SEARCH_RESOURCES = re.compile(r"^Resources\b", re.IGNORECASE)
SEARCH_SECTION = re.compile(r"^(?:Services|Marketplace|Documentation)\b", re.IGNORECASE)
# For one search result inside the dropdown `root`: [its group's name, the nearest heading before
# it, the text of the whole result it is or sits in], each with whitespace normalised. A group or
# heading outside the dropdown (the page's own title) is no section: ''.
RESULT_SECTION_JS = r"""(e, {interactive, root}) => {
  const clean = t => (t || '').replace(/\s+/g, ' ').trim();
  const inside = n => !!n && root.contains(n);
  const group = e.closest('[role=group]');
  let name = inside(group) ? group.getAttribute('aria-label') : '';
  if (!name && inside(group) && group.getAttribute('aria-labelledby')) {
    name = group.getAttribute('aria-labelledby').split(/\s+/)
      .map(id => (document.getElementById(id) || {}).textContent).join(' ');
  }
  const heading = document.evaluate(
    "preceding::*[self::h1 or self::h2 or self::h3 or self::h4 or self::h5 or self::h6 or @role='heading'][1]",
    e, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue;
  const result = e.closest(interactive) || e;
  // The result's own name, without the resource type and category the Portal prints after it (#684).
  const own = result.querySelector('.fxs-menu-result-name');
  return [clean(name), clean(inside(heading) ? heading.textContent : ''),
          clean((own || result).textContent)];
}"""
# An element that takes a value itself; a labelled element that is none of these is a container
# (find_field, fill_parts). CONTROL_JS reads [tag, role attribute, contenteditable].
CONTROL_TAGS = ("input", "textarea", "select", "button")
CONTROL_ROLES = ("textbox", "searchbox", "combobox", "spinbutton", "slider", "checkbox", "radio",
                 "switch", "button", "listbox")
CONTROL_JS = "e => [e.tagName.toLowerCase(), e.getAttribute('role') || '', e.isContentEditable]"
# What a field candidate is (field_kind): [tag, role attribute, type attribute, aria-haspopup,
# contenteditable].
FIELD_KIND_JS = ("e => [e.tagName.toLowerCase(), e.getAttribute('role') || '', "
                 "(e.getAttribute('type') || '').toLowerCase(), (e.getAttribute('aria-haspopup') || '').toLowerCase(), "
                 "e.isContentEditable]")
VALUE_ROLES = ("textbox", "searchbox", "combobox", "checkbox", "radio", "switch", "listbox", "spinbutton",
               "slider")
NOT_VALUE_INPUTS = ("button", "submit", "reset", "image", "hidden")
# Whether a labelled element can be a form field at all: nothing in a table or grid header (a
# column's sort button is named after the column, 'User principal name' on the Users list), and
# a plain button only when it opens a list: aria-haspopup listbox, menu or true, or aria-expanded
# together with aria-controls or aria-owns naming a listbox or menu (aria-expanded alone is what
# an info icon's callout button has too).
FIELD_CANDIDATE_JS = r"""e => {
  if (e.closest('th, thead, [role=columnheader], [role=rowheader]')) return false;
  const role = e.getAttribute('role') || '';
  const plainButton = role === 'button' || (!role && e.tagName.toLowerCase() === 'button');
  if (!plainButton) return true;
  const popup = (e.getAttribute('aria-haspopup') || '').toLowerCase();
  if (['listbox', 'menu', 'true'].includes(popup)) return true;
  if (!e.hasAttribute('aria-expanded')) return false;
  const ids = ((e.getAttribute('aria-controls') || '') + ' ' + (e.getAttribute('aria-owns') || ''))
    .split(/\s+/).filter(Boolean);
  return ids.some(id => {
    const target = document.getElementById(id);
    return !!target && ['listbox', 'menu'].includes(target.getAttribute('role'));
  });
}"""
# FIELD_CANDIDATE_JS over every element of a locator in one call (visible_in's `keep_js`).
FIELD_CANDIDATES_JS = f"els => els.map({FIELD_CANDIDATE_JS})"
# Roles of an entry of a multi-select list, whose state is aria-selected or aria-checked (toggle_kind).
OPTION_ROLES = ("option", "treeitem", "menuitemcheckbox", "menuitemradio")
CHECK_ROLES = ("checkbox", "option", "menuitemcheckbox")      # ticked_others: what a multi-select list holds
# What pick_option picks from (#342): an entry of a drop-down list, or of the tree that is one
# (Cost Management's 'Reset period').
PICK_ROLES = ("option", "treeitem")
# The Portal's location lists put the geography before a region's name: '(Europe) Sweden Central'.
REGION_PREFIX = re.compile(r"^\([^()]+\)\s+")
# A list that groups its options names each after its group's heading: Create a resource group's
# Region list puts 'Recommended: (Europe) Sweden Central' under 'Recommended' (run 20261017-123546);
# the action group form's tree drops the colon when a region follows: 'Recommended (Europe) Sweden
# Central' (run 20261208-124832, 1.3.7).
TRAILING_REMARK = re.compile(r"\s+\([^()]*\)$")     # 'dev-skycraft-swc-lb-pip (172.130.76.70)': the name, then a remark
GROUP_PREFIX = re.compile(r"^(?:[^:()]+:\s+|[A-Z][A-Za-z]*\s+(?=\())")
# A list that scrolls (virtualised: only the entries in view exist) is scrolled a page at a time,
# this many pages at most, while the option is missing. LIST_SCROLL_JS scrolls the nearest
# scrollable ancestor of the element (or, failing that, its first scrollable descendant) by its
# own height and answers whether it moved.
LIST_SCROLL_PAGES = 20
LIST_SCROLL_JS = (
    "e => { const scrolls = n => n.scrollHeight > n.clientHeight + 1 "
    "&& !/^(visible|hidden)$/.test(getComputedStyle(n).overflowY); let list = null; "
    "for (let n = e; n && !list; n = n.parentElement) if (scrolls(n)) list = n; "
    "if (!list) list = [...e.querySelectorAll('*')].find(scrolls) || null; if (!list) return false; "
    "const before = list.scrollTop; list.scrollTop = before + list.clientHeight; "
    "return list.scrollTop > before; }")
# What toggle_kind reads of an element: [tag, type attribute].
TAG_TYPE_JS = "e => [e.tagName.toLowerCase(), (e.getAttribute('type') || '').toLowerCase()]"
# For a check box's label (label_of): [whether it belongs to the input, whether it holds a link].
LABEL_CHECK_JS = "(label, input) => [label.control === input, label.querySelector('a') !== null]"
# Never acted on unless the guide itself names such an element: a wrong replay or a mistyped
# number must not delete a user or sign the person out halfway through a lab.
DESTRUCTIVE = re.compile(r"\b(delete|remove|reset|revoke|rotate|regenerate|disable|block|purge|sign out)\b", re.IGNORECASE)


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--steps", type=Path, required=True)
    p.add_argument("--recording", type=Path, required=True)
    p.add_argument("--log-dir", type=Path, required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--tenant-id", required=True)
    p.add_argument("--tenant-domain", required=True)
    p.add_argument("--tenant-name", default="",
                   help="the tenant's display name, kept out of the recording as [tenantname]")
    p.add_argument("--account-name", action="append", default=[],
                   help="display name of the signed-in account, kept out of a recorded view or result "
                        "text (#320); may be repeated")
    p.add_argument("--subscription-name", default="",
                   help="the run's subscription name, kept out of the recording as [yoursubscription]")
    p.add_argument("--state", type=Path, required=True)
    p.add_argument("--auth-state", type=Path, required=True)
    p.add_argument("--from-step")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--deployment-timeout-minutes", type=whole_minutes, default=DEPLOYMENT_TIMEOUT_MIN,
                   help="how long a lookup waits at most for a Portal deployment still running (#328)")
    p.add_argument("--console-dir", type=Path, default=None,
                   help="copy the console to console.log there and read answers from answers.txt (#631)")
    return p.parse_args(argv)


class Tee:
    """A text stream copied, as written, to a console log (#631): an agent that started the run
    reads console.log, as a native process's output never reaches Start-Transcript."""

    def __init__(self, stream, log) -> None:
        self.stream, self.log = stream, log

    def write(self, text: str) -> int:
        self.stream.write(text)
        self.log.write(text)
        self.log.flush()
        return len(text)

    def flush(self) -> None:
        self.stream.flush()
        self.log.flush()

    def __getattr__(self, name):
        return getattr(self.stream, name)


def file_answers(path: Path, poll_s: float = 1.0) -> Callable[[str], str]:
    """input() for --console-dir (#631): print the prompt, then wait for the next complete line
    (ending with a newline) appended to `path`, and echo it as a console shows what was typed."""
    used = 0    # bytes of the file already answered with

    def ask(text: str) -> str:
        nonlocal used
        print(text, flush=True)
        while True:
            # Bytes, not text: a bare CR is no line end yet, and a half-written character is not decoded.
            data = path.read_bytes() if path.exists() else b""
            end = data.find(b"\n", used)
            if end >= 0:
                line, used = data[used:end].rstrip(b"\r").decode("utf-8", errors="replace"), end + 1
                print(line, flush=True)
                return line
            time.sleep(poll_s)
    return ask


def whole_minutes(text: str) -> int:
    """A number of minutes, at least 1, for argparse."""
    try:
        minutes = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number of minutes: {text!r}") from None
    if minutes < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1 minute: {minutes}")
    return minutes


def duration(seconds: float) -> str:
    """'45 s', '2 min', '2 min 5 s': how long the console says a wait took."""
    minutes, rest = divmod(int(seconds), 60)
    if not minutes:
        return f"{rest} s"
    return f"{minutes} min" + (f" {rest} s" if rest else "")


def all_frames(page: Page) -> list[Frame]:
    """Main frame first, then every child frame: Entra ID blades render inside iframes."""
    return [page.main_frame] + [f for f in page.frames if f is not page.main_frame]


def snapshot_key(line: str) -> tuple[str, str] | None:
    """(role, name) of one line of an aria_snapshot() (SNAPSHOT_LINE), the name '' when it has
    none; None for a line that is no element's (a property such as '- /url: x', or no list item).
    A single-quoted key is unquoted ('' is one quote) and the name decoded as the JSON string
    Playwright wrote; a name that does not decode is kept as written."""
    m = SNAPSHOT_LINE.match(line)
    if not m:
        return None
    key = m.group("plain") if m.group("quoted") is None else m.group("quoted").replace("''", "'")
    k = SNAPSHOT_KEY.match(key)
    if not k:
        return None
    name = k.group("name") or ""
    try:
        name = json.loads(f'"{name}"')
    except ValueError:
        pass
    return k.group("role"), name


def aria_outline(page: Page) -> list[tuple[str, str]]:
    """(role, name) of every element line of the accessibility tree, across frames (main frame
    first), in tree order; the name is '' when the element has none. What blade_still_loading()
    reads. A child frame whose iframe lies outside the window's columns is left out: Entra ID
    blades render in iframes and the Portal parks earlier ones off to the left, where their rows
    would follow the new blade's heading and pass for its content. So is a frame that cannot be
    read."""
    return outline_of(frame_snapshots(page))


def frame_snapshots(page: Page) -> list[str | None]:
    """The aria_snapshot() of the main frame and of every child frame whose iframe lies within the
    window's columns (aria_outline says why), main frame first; None for a frame that cannot be
    read. One read of the screen gives both the outline (outline_of) and the texts a deployment is
    read from (texts_of), so a lookup that found nothing reads it once (#328)."""
    snapshots: list[str | None] = []
    frames = all_frames(page)
    for frame in frames:
        if frame is not frames[0] and not frame_in_window(frame, page.viewport_size):
            continue
        try:
            snapshots.append(frame.locator("body").aria_snapshot(timeout=2000))
        except PlaywrightError:     # timed out, or the frame went away while the Portal navigated
            snapshots.append(None)
    return snapshots


def blade_frame_out_of_reach(outline: list[tuple[str, str]], page: Page) -> bool:
    """Whether the newest blade is an empty one whose bare iframe is in the outline
    (blade_still_loading gives BLADE_EMPTY) while no child frame's iframe is in the window: the frame
    that renders the blade is missing from Playwright's frame list (#614)."""
    if blade_still_loading(outline) != BLADE_EMPTY or ("iframe", "") not in outline:
        return False
    viewport = getattr(page, "viewport_size", None)
    try:
        return not any(frame_in_window(frame, viewport) for frame in all_frames(page)[1:])
    except (PlaywrightError, AttributeError):
        return False


def frame_facts(page: Page) -> list[str]:
    """One line per child frame for a kept outline (#614): its URL's host, whether its iframe is in
    the window's columns, and what its snapshot gave (lines, empty, unreadable)."""
    try:
        frames = all_frames(page)[1:]
    except (PlaywrightError, AttributeError):
        return []
    facts = []
    for number, frame in enumerate(frames, 1):
        host = urlsplit(getattr(frame, "url", "") or "").hostname or "no URL"
        where = "in the window" if frame_in_window(frame, getattr(page, "viewport_size", None)) else "outside the window"
        try:
            snapshot = frame.locator("body").aria_snapshot(timeout=2000)
            got = f"{len(snapshot.splitlines())} lines" if snapshot.strip() else "empty"
        except PlaywrightError:
            got = "unreadable"
        facts.append(f"# child frame {number}: {host}, {where}, snapshot {got}")
    return facts


def outline_of(snapshots: list[str | None]) -> list[tuple[str, str]]:
    """aria_outline() of the frames frame_snapshots() read; a frame that could not be read is left out."""
    return [key for snapshot in snapshots if snapshot is not None
            for key in map(snapshot_key, snapshot.splitlines()) if key is not None]


# The inline text of a snapshot line once its key is read (snapshot_text): 'paragraph: x', 'text: x',
# 'heading [level=2]: x'. YAML quotes the text when it needs to.
SNAPSHOT_INLINE = re.compile(r'^[a-z]+(?:\s+"(?:[^"\\]|\\.)*")?(?:\s+\[[^\]]*\])*:\s+(?P<text>.+)$')


def snapshot_text(line: str) -> str:
    """What one line of an aria_snapshot() shows (#328): the element's name (snapshot_key), or else
    the text written after it ('- paragraph: x', '- text: x'), unquoted; '' for a line with
    neither (a list, a property such as '- /url: x', no list item)."""
    key = snapshot_key(line)
    if key is None:
        return ""
    if key[1]:
        return key[1]
    m = SNAPSHOT_LINE.match(line)
    inline = SNAPSHOT_INLINE.match(m.group("plain") if m.group("quoted") is None
                                   else m.group("quoted").replace("''", "'"))
    if not inline:
        return ""
    text = inline.group("text").strip()
    if len(text) > 1 and text[0] == text[-1] == '"':
        try:
            return json.loads(text)
        except ValueError:
            return text[1:-1]
    if len(text) > 1 and text[0] == text[-1] == "'":
        return text[1:-1].replace("''", "'")
    return text


def texts_of(snapshots: list[str | None]) -> list[str] | None:
    """snapshot_text of every line of the frames frame_snapshots() read, in tree order: what
    deployment_state() reads. None when the main frame could not be read or shows nothing (the
    Portal navigating): such a read says nothing about a deployment, so a wait goes on (#328)."""
    if not snapshots or snapshots[0] is None or not snapshots[0].strip():
        return None
    return [snapshot_text(line) for snapshot in snapshots if snapshot is not None
            for line in snapshot.splitlines()]


def screen_texts(page: Page) -> list[str] | None:
    """texts_of() a fresh read of the screen."""
    return texts_of(frame_snapshots(page))


# Buttons of the deployment overview, which the text of a failure is never taken from (#706): the
# heading's own Copilot button comes right after it, the toolbar's buttons right before the banner.
DEPLOYMENT_OVERVIEW_BUTTONS = re.compile(
    r"^(?:diagnose with copilot|copilot diagnose button|copilot|delete|redeploy|refresh|cancel|download|"
    r"give feedback|click here for details|copilot icon|offering icon)$", re.IGNORECASE)
# The heading's accessible name carries its Copilot button ('Your deployment failed Copilot Diagnose Button').
DEPLOYMENT_HEADING_BUTTON = re.compile(r"\s+Copilot Diagnose Button$", re.IGNORECASE)
# Lines of the overview's own page that are no error: its properties ('Deployment name: x', 'Start time: x').
DEPLOYMENT_PROPERTY = re.compile(r"^(?:deployment name|subscription|resource group|start time|duration|correlation id)\b",
                                 re.IGNORECASE)
DEPLOYMENT_BANNER_MIN = 20


def deployment_state(texts: list[str]) -> tuple[str | None, list[str]]:
    """What the screen (texts_of) shows of Portal deployments (#328): the text of the first line
    whose whole text starts as DEPLOYMENT_RUNNING_TEXT does, None when there is none; and every
    failure on screen, in tree order, once each: a line that starts as DEPLOYMENT_FAILED_TEXT
    does, '; ' and the error the Portal gives with it (#706): the red banner right before it (the
    nearest earlier line, when it is neither a button of the overview nor a deployment's status or property and is a sentence of DEPLOYMENT_BANNER_MIN
    characters or more), else the next line with text that is no button, unless that line is a deployment's
    status itself (DEPLOYMENT_STATUS_TEXTS: another deployment's, which changes as that one runs and
    ends, so the failure would not stay the same failure). A failure may be an earlier deployment's,
    left on screen: Runner.wait_for_deployment tells them apart."""
    running = next((text.strip() for text in texts if DEPLOYMENT_RUNNING_TEXT.match(text.strip())), None)
    failures: list[str] = []
    for index, text in enumerate(texts):
        if DEPLOYMENT_FAILED_TEXT.match(text.strip()):
            earlier = [t.strip() for t in texts[:index] if t.strip() and t.strip().lower() != "click here for details"]
            before = earlier[-1] if earlier else ""
            heading = DEPLOYMENT_HEADING_BUTTON.sub("", text.strip())
            if DEPLOYMENT_FAILED_TEXT.match(before) and before.startswith(heading):
                continue    # the heading's own text again, after its name with the button
            banner = (before if len(before) >= DEPLOYMENT_BANNER_MIN and " " in before
                      and not DEPLOYMENT_OVERVIEW_BUTTONS.match(before)
                      and not DEPLOYMENT_PROPERTY.match(before)
                      and not any(status.match(before) for status in DEPLOYMENT_STATUS_TEXTS) else "")
            after = banner or next((t.strip() for t in texts[index + 1:]
                                    if t.strip() and not DEPLOYMENT_OVERVIEW_BUTTONS.match(t.strip())), "")
            if any(status.match(after) for status in DEPLOYMENT_STATUS_TEXTS):
                after = ""
            failure = heading + (f"; {after}" if after else "")
            if failure not in failures:
                failures.append(failure)
    return running, failures


# The Portal's error screen in a blade's frame (#614, run 20261123-172651): self-diagnostics and a
# copy of the error summary where the blade's content belongs.
BLADE_ERROR_DIAGNOSE = "Perform self-diagnostics"
BLADE_ERROR_SUMMARY = re.compile(r"\bcopy error summary\b", re.IGNORECASE)
BLADE_ERROR_HEADING = "Summary"


def blade_shows_error(outline: list[tuple[str, str]]) -> bool:
    """Whether the screen (aria_outline) holds the Portal's error screen: both of its buttons."""
    buttons = [name for role, name in outline if role == "button"]
    return BLADE_ERROR_DIAGNOSE in buttons and any(BLADE_ERROR_SUMMARY.search(name) for name in buttons)


def blade_error_text(texts: list[str] | None) -> str:
    """The first text after the error screen's 'Summary' heading (texts_of), '' when there is none."""
    texts = [text.strip() for text in texts or []]
    if BLADE_ERROR_HEADING not in texts:
        return ""
    after = texts[texts.index(BLADE_ERROR_HEADING) + 1:]
    return next((text for text in after if text and not BLADE_ERROR_SUMMARY.search(text)), "")


def blade_still_loading(outline: list[tuple[str, str]]) -> str | None:
    """Whether a blade's frame is open while its content has not rendered yet (issue #233), from
    aria_outline(): BLADE_UNREAD when the outline is empty, as no frame could be read (the main
    frame's snapshot timed out while a subscription's overview rendered, run 20261017-003656: the
    lookup then gave up before the blade's menu was there to expand); BLADE_UNTITLED when any
    close button reads "Close content 'undefined'"; BLADE_BUSY when an element after the newest
    blade's close button is named 'Loading...' as a whole (LOADING_NAME);
    BLADE_EMPTY when the newest blade (the one whose "Close content '<title>'" button comes last)
    has a heading named after its title but no content (BLADE_CONTENT_ROLES) after the later of
    the two; None otherwise. The top bar's search box and an older blade's fields come before
    them, so they do not count. Without a close button, or without the title heading, nothing is
    said to be loading and the lookup keeps its normal time."""
    if not outline:
        return BLADE_UNREAD
    closes = [(index, m.group("title")) for index, (role, name) in enumerate(outline)
              if role == "button" and (m := BLADE_CLOSE.match(name))]
    if not closes:
        return None
    if any(title == UNTITLED_BLADE for _, title in closes):
        return BLADE_UNTITLED
    close_at, title = closes[-1]
    if any(LOADING_NAME.match(name) for _, name in outline[close_at + 1:]):
        return BLADE_BUSY
    headings = [index for index, (role, name) in enumerate(outline) if role == "heading" and name == title]
    if not headings:
        return None
    start = max(close_at, headings[-1])
    rest = outline[start + 1:]
    # A blade menu's search box comes before the blade's frame (#614): a bare iframe with nothing
    # after it is a frame not rendered yet, whatever came before it.
    frames = [index for index, (role, _) in enumerate(rest) if role == "iframe"]
    if frames:
        rest = rest[frames[-1] + 1:]
    return None if any(role in BLADE_CONTENT_ROLES for role, _ in rest) else BLADE_EMPTY


# A list's entry (#317): what an element inside one is named after is the entry's data (a user's
# display name, a resource name), not the Portal's label. A list item is none: blade menus are
# lists of links.
ENTRY_ROLES = ("row", "option", "treeitem")
# The lines whose names are a list entry's data, wherever they stand (#317): a candidate whose name
# holds one (recording.EntryNames) is named after the entry, as a picker's 'Remove <name>' is.
ENTRY_NAME_ROLES = ("row", "cell", "gridcell", "rowheader", "option", "treeitem")


def snapshot_elements(snapshot: str,
                      ancestors: list | None = None) -> Iterator[tuple[tuple[str, str], bool]]:
    """(role, name) of every element line of one frame's aria_snapshot() (snapshot_key), in tree
    order, and whether it sits in a list's entry (aria_lines' in_entry, #317). The snapshot's
    indentation gives the ancestors: `ancestors` is the stack of (indent, under_entry,
    under_header) of the open elements a line may sit in, each line pushed once and popped at
    most once, so a line costs O(1) beyond its own length. It starts empty; a test passes a list
    that counts its pushes and pops."""
    ancestors = [] if ancestors is None else ancestors
    for line in snapshot.splitlines():
        key = snapshot_key(line)
        if key is None:
            continue
        indent = len(line) - len(line.lstrip())
        while ancestors and ancestors[-1][0] >= indent:
            ancestors.pop()
        under_entry, under_header = (ancestors[-1][1], ancestors[-1][2]) if ancestors else (False, False)
        yield key, under_entry and not under_header
        if key[0] in ENTRY_ROLES:
            under_entry, under_header = True, False
        elif key[0] == "columnheader":
            under_header = True
        ancestors.append((indent, under_entry, under_header))


def aria_lines(page: Page) -> list[tuple[str, str, int, bool, bool]]:
    """(role, name, count, in_entry, names_entry) of every named element the accessibility tree
    exposes, across frames, in first-seen order. count is how many elements share that role and
    name: the Portal keeps earlier blades in the DOM, so 'Create' or 'Delete' often appears more
    than once, and a candidate that stands for several elements must never be clicked by name
    alone. Both flags keep an element out of the recording (recording.rejected_candidates, #317):

      in_entry     at least one of them sits in a list's entry (ENTRY_ROLES: a table's or grid's
                   row, a list box's option, a tree's item) and not in a column header of that
                   row; the snapshot's indentation gives its ancestors, and an entry nested in a
                   header starts afresh. Its name is then the entry's data.
      names_entry  its name holds, as whole words, the name of a list's entry anywhere on screen
                   (ENTRY_NAME_ROLES, recording.EntryNames): a picker's 'Remove <user>' button, a
                   profile blade's heading or a breadcrumb that repeats a row's name. Looked for
                   only where it decides something: in a candidate the recording could keep (a
                   role of recording.LABEL_ROLES, not in_entry); False for any other.

    Each line costs O(1) beyond its own length (snapshot_elements; EntryNames.held_by is linear
    in a name's length). Every frame starts at the top, whatever line the previous one ended
    inside."""
    counts: dict[tuple[str, str], int] = {}
    in_entry: dict[tuple[str, str], bool] = {}
    entry_names: list[str] = []
    for frame in all_frames(page):
        try:
            snapshot = frame.locator("body").aria_snapshot(timeout=2000)
        except PlaywrightError:     # timed out, or the frame went away while the Portal navigated
            continue
        for key, inside in snapshot_elements(snapshot):
            role = key[0]
            if key[1] and role in CANDIDATE_ROLES:
                counts[key] = counts.get(key, 0) + 1
                in_entry[key] = in_entry.get(key, False) or inside
            if key[1] and role in ENTRY_NAME_ROLES:
                entry_names.append(key[1])
    entries = EntryNames(entry_names)
    lines = []
    for (role, name), count in list(counts.items())[:300]:
        inside = in_entry[(role, name)]
        lines.append((role, name, count, inside, role in LABEL_ROLES and not inside and entries.held_by(name)))
    return lines


def entry_names_on_screen(page: Page) -> list[str]:
    """The names of the list entries on screen (ENTRY_NAME_ROLES, the set aria_lines hands
    EntryNames, #317): what a recording's view or result text must not repeat (#320)."""
    names: list[str] = []
    for frame in all_frames(page):
        try:
            snapshot = frame.locator("body").aria_snapshot(timeout=2000)
        except PlaywrightError:     # timed out, or the frame went away while the Portal navigated
            continue
        names += [key[1] for key, _ in snapshot_elements(snapshot) if key[1] and key[0] in ENTRY_NAME_ROLES]
    return names


# --- finding and acting --------------------------------------------------------------------

class Ambiguous(LookupError):
    """Several visible elements match. The runner never clicks one of them by guess: earlier
    Portal blades stay in the DOM, and the first match in DOM order is often the wrong one."""


class PageClosed(Exception):
    """The browser window is gone. The run stops at once (ABORTED, state kept) rather than ask
    the person to choose among the candidates of an empty screen."""


class DeploymentStopped(Exception):
    """A lookup gave up on a Portal deployment (#328): it failed, or it was still running after the
    longest wait. Its message is the record's 'observed'; the step is unknown, and the person is
    not asked about the label, as nothing about it is missing yet."""


class BladeError(DeploymentStopped):
    """The blade shows the Portal's error screen (blade_shows_error, #614) and one Refresh did not
    clear it. Handled as DeploymentStopped: the item is unknown, and nobody is asked about a label
    the Portal never rendered."""


class ReadOnly(LookupError):
    """The text field to type into is read-only (readonly, aria-readonly): reported at once
    rather than after fill() has waited out its timeout."""


# The element's left and the left and right of its nearest ancestor that scrolls sideways and is
# narrower than its content (overflow-x auto or scroll), in the element's frame; null without one.
# A grid's row commands past its right edge (the Locks list's Delete, 1.3.14, #674) are in one.
SCROLL_PARENT_JS = r"""e => {
  for (let n = e.parentElement; n; n = n.parentElement) {
    const o = getComputedStyle(n).overflowX;
    if ((o === 'auto' || o === 'scroll') && n.scrollWidth > n.clientWidth) {
      const a = n.getBoundingClientRect();
      return [e.getBoundingClientRect().left, a.left, a.right];
    }
  }
  return null;
}"""


def in_window_columns(element: Locator, viewport: dict | None) -> bool:
    """Whether the element overlaps the window horizontally. The Portal parks earlier blades off
    to the side (far left), where the DOM still calls them visible; acting on one is a guess.
    Vertical position does not count: long forms and lists scroll, and the runner scrolls an
    element into view before acting on it. For the same reason an element right of the window
    counts when a sideways-scrolling ancestor that overlaps the window holds it (SCROLL_PARENT_JS)."""
    if viewport is None:
        return True
    box = element.bounding_box(timeout=1000)
    if overlaps_columns(box, viewport):
        return True
    if box is None or box["x"] < viewport["width"]:
        return False
    # Right of the window: it counts when a horizontally scrolling ancestor in the window holds it (#674).
    found = element.evaluate(SCROLL_PARENT_JS, timeout=1000)
    if found is None:
        return False
    own_left, parent_left, parent_right = found
    shift = box["x"] - own_left          # the frame's offset in the window
    return overlaps_columns({"x": parent_left + shift, "width": parent_right - parent_left}, viewport)


def overlaps_columns(box: dict | None, viewport: dict) -> bool:
    """Whether a bounding box (None: not rendered) overlaps the window's columns."""
    if box is None:
        return False
    return box["x"] + box["width"] > 0 and box["x"] < viewport["width"]


def frame_in_window(frame: Frame, viewport: dict | None) -> bool:
    """Whether a child frame's iframe overlaps the window's columns, as in_window_columns() asks
    of an element; the iframe is an ElementHandle, whose bounding_box() takes no timeout. A frame
    whose iframe cannot be read (it went away) does not count."""
    if viewport is None:
        return True
    try:
        iframe = frame.frame_element()
        try:
            return overlaps_columns(iframe.bounding_box(), viewport)
        finally:
            iframe.dispose()
    except PlaywrightError:
        return False


def visible_in(locator: Locator, viewport: dict | None, keep_js: str | None = None) -> list[Locator]:
    """The elements of `locator` that are visible and, when `viewport` is given, overlap the
    window horizontally. is_visible() does not wait. A combo box without a width or height of its
    own counts by the ancestor it is clicked at (ZERO_SIZE_COMBOBOX_JS). An element that cannot be
    inspected (it went away mid-check) still counts: dropping it could turn two matches into one,
    and the runner would act on a guess. A frame that goes away raises PlaywrightError from
    count(), which callers handle per frame. `keep_js` maps all elements to booleans in one call
    (FIELD_CANDIDATES_JS); the ones answered false are never looked at, so a lookup and its wait
    only see what can match. When it cannot run, every element is kept, as for one that cannot
    be inspected."""
    keep: list[bool] | None = None
    if keep_js is not None:
        try:
            keep = list(locator.evaluate_all(keep_js))
        except PlaywrightError:
            keep = None
    found = []
    for index in range(locator.count()):
        if keep is not None and index < len(keep) and not keep[index]:
            continue
        element = locator.nth(index)
        try:
            if element.is_visible():
                counts = in_window_columns(element, viewport)
            else:
                box = element.evaluate(ZERO_SIZE_COMBOBOX_JS, None, timeout=1000)
                counts = box is not None and (viewport is None or overlaps_columns(box, viewport))
        except PlaywrightError:
            counts = True
        if counts:
            found.append(element)
    return found


def click_target(element: Locator) -> Locator:
    """Where to click `element`: itself, or for a combo box without a width or height of its own
    the ancestor ZERO_SIZE_COMBOBOX_JS marks (Playwright refuses to click a zero-width element,
    and the ancestor opens the list). An element that cannot be inspected is clicked itself, and
    the error that follows is reported."""
    token = str(next(NEXT_CONTROL_TOKENS))
    try:
        box = element.evaluate(ZERO_SIZE_COMBOBOX_JS, token, timeout=1000)
    except PlaywrightError:
        return element
    if box is None:
        return element
    return element.locator(f'xpath=ancestor::*[@{CLICK_PROXY_ATTR}="{token}"][1]')


def visible_across_frames(page: Page, make_locator: Callable[[Frame], Locator],
                          anywhere: bool = False, keep_js: str | None = None) -> list[Locator]:
    """Visible matches in every frame; outside the window's columns too when `anywhere`;
    only those `keep_js` keeps when it is given (visible_in)."""
    found: list[Locator] = []
    for frame in all_frames(page):
        try:
            found += visible_in(make_locator(frame), None if anywhere else page.viewport_size, keep_js)
        except PlaywrightError:     # the frame detached or navigated: nothing to act on there
            continue
    return found


# Where an element sits in a view: its command bar ('header') or its content ('body'). An empty
# list shows '+ Create' in both (#647); a subscription's Access control (IAM) shows '+ Add' in its
# command bar and an 'Add' button in its 'Grant access' card. React views mark them
# .reactviewheader and .reactviewbody, the classic blades .fxs-commandBar and .fxs-part. A wizard's
# footer bar ('Previous', 'Next', 'Review + assign': .msportalfx-docking-footer) is 'footer', and a
# list's paging bar or anything inside a grid or table is 'pager' (the Add role assignment blade's
# role list pages with its own 'Next', #745).
VIEW_PLACE_JS = ("e => e.closest('.reactviewheader, .fxs-commandBar') ? 'header' : "
                 "(e.closest('nav[aria-label=Pagination], .fxc-gc-pager, [role=grid], [role=table]') ? 'pager' : "
                 "(e.closest('.msportalfx-docking-footer') ? 'footer' : "
                 "(e.closest('.reactviewbody, .fxs-part') ? 'body' : '')))")


def only_one(found: list[Locator], by_text: bool = False) -> Locator | None:
    """The one element of `found`, or None when it is empty; raises Ambiguous when there are
    several, unless exactly one sits in a React view's command bar and every other in its content
    (VIEW_PLACE_JS, #647): that one is the command; or exactly one sits in a wizard's footer bar
    and every other in a list's paging bar or a grid (#745): the footer's 'Next', not the list's.
    The default choice of find_in_roles, whose signature `by_text` belongs to."""
    if len(found) > 1:
        try:
            places = [element.evaluate(VIEW_PLACE_JS, timeout=1000) for element in found]
        except PlaywrightError:
            places = []
        if places.count("footer") == 1 and places.count("pager") == len(found) - 1:
            return found[places.index("footer")]
        places = ["body" if place == "pager" else place for place in places]    # a grid is content
        if places.count("header") == 1 and places.count("body") == len(found) - 1:
            return found[places.index("header")]
        raise Ambiguous(f"{len(found)} visible elements match")
    return found[0] if found else None


def newest_blade(found: list[Locator], by_text: bool = False) -> Locator | None:
    """Like only_one, except that several matches may be told apart by the blade they sit in: the
    Portal keeps earlier blades open to the left of the newest one (a resource group's pane beside
    the list it was opened from), and both show a 'Tags' link. When every match sits in a region
    (BLADE_OF_JS), the regions differ and the right-most one holds exactly one match, that is the
    one (the step works on the newest blade); an element in a child frame counts in the blade of
    the iframe that shows it (blade_of). Otherwise (two in that blade, one outside any
    region, a region that cannot be read, regions at the same place) it raises Ambiguous."""
    if len(found) < 2:
        return only_one(found, by_text)
    blades = []
    for element in found:
        try:
            blades.append(blade_of(element))
        except PlaywrightError:
            blades.append(None)
    if any(blade is None for blade in blades) or len({tuple(blade) for blade in blades}) < 2:
        return only_one(found, by_text)
    right = max(blade[1] for blade in blades)
    newest = [element for element, blade in zip(found, blades) if blade[1] == right]
    if len(newest) == 1:
        return newest[0]
    return only_one(newest, by_text)      # the older blades' controls are not in the running


def nearest_below(page: Page, place: str, found: list[Locator]) -> Locator | None:
    """The one of `found` that sits closest below the text `place` (text_label), or None when
    the place is not on screen exactly once, none of `found` is below it, or two tie. The guide's
    'Under **Public IP address (IPv4)**, click **Create new**' (2.2.10) names a link the form
    shows twice, once under the resource group and once under that field (#703)."""
    try:
        marks = [box for box in (m.bounding_box() for m in visible_across_frames(
            page, lambda f: f.get_by_text(text_label(place)))) if box]
        tops = [box and box["y"] for box in (element.bounding_box() for element in found)]
    except PlaywrightError:     # the form re-rendered while it was read
        return None
    picks = set()
    for mark in marks:         # the place may show twice (a label and its tooltip): every one must agree
        below = sorted((top - mark["y"], index) for index, top in enumerate(tops)
                       if top is not None and top >= mark["y"] - 2)
        if not below or (len(below) > 1 and below[1][0] - below[0][0] <= 2):
            return None
        picks.add(below[0][1])
    print(f"  '{place}' shown {len(marks)} time(s); the controls are at {tops}; taking {sorted(picks)}")
    return found[picks.pop()] if len(picks) == 1 else None


# The controls of the section a heading starts (#745): every element after the heading `place` in
# document order and before the next heading of the same or a higher level, a button or link
# (role or tag) named `label` by its accessible name or by its text, leading '+' and icon glyphs
# dropped. The Portal's Access policy pane has two buttons that show '+ Add policy': the stored
# access policy one under 'Stored access policies' (named 'Add stored access policy') and the
# immutable storage one under 'Immutable blob storage' (named 'Add policy'). Marks every hit with
# [attr=token]; answers [headings named place, hits].
SECTION_CONTROLS_JS = (
    "([place, label, attr, token]) => { "
    "const norm = s => (s || '').replace(/[\\uE000-\\uF8FF]/g, '').replace(/\\s+/g, ' ').trim(); "
    "const bare = s => norm(s).replace(/^\\+\\s*/, ''); "
    "const level = h => +(h.getAttribute('aria-level') || (/^H[1-6]$/.test(h.tagName) ? h.tagName[1] : 2)); "
    "const heads = [...document.querySelectorAll('h1,h2,h3,h4,h5,h6,[role=heading]')]; "
    "const marks = heads.filter(h => norm(h.textContent) === norm(place)); "
    "const controls = [...document.querySelectorAll('button,a,[role=button],[role=link],[role=menuitem]')]; "
    "let hits = 0; "
    "for (const mark of marks) { "
    "const after = new Set(heads.filter(h => (mark.compareDocumentPosition(h) & 4) && level(h) <= level(mark))); "
    "const end = heads.find(h => after.has(h)); "
    "for (const e of controls) { "
    "if (!(mark.compareDocumentPosition(e) & 4) || mark.contains(e)) continue; "
    "if (end && !(end.compareDocumentPosition(e) & 2)) continue; "
    "const names = [e.getAttribute('aria-label'), e.textContent]; "
    "if (!names.some(n => n && bare(n) === bare(label))) continue; "
    "e.setAttribute(attr, token); hits++; } } "
    "return [marks.length, hits]; }")


def find_under_heading(page: Page, label: str, place: str) -> Locator | None:
    """The visible control `label` in the section of the heading `place` (SECTION_CONTROLS_JS), or
    None when the place is no heading on screen or its section holds none; raises Ambiguous when
    the section holds two (newest_blade)."""
    token = str(next(NEXT_CONTROL_TOKENS))
    controls: list[Locator] = []
    viewport = page.viewport_size
    for frame in all_frames(page):
        try:
            _, hits = frame.evaluate(SECTION_CONTROLS_JS, [place, label, NEXT_CONTROL_ATTR, token])
            if hits:
                controls += [e for e in visible_in(frame.locator(f'[{NEXT_CONTROL_ATTR}="{token}"]'), viewport)
                             if receives_click(e)]
        except PlaywrightError:     # the frame detached or navigated: nothing to find there
            continue
    return newest_blade(controls)


# The control `label` next to the text `near` ('Next to `key1`, click **Rotate key**', #745): from each
# button or link of that name (accessible name or text, leading '+' and icon glyphs dropped) the walk
# goes up to the first ancestor whose text holds `near`; that container counts only when it holds
# exactly one control of the name, so a container of both rows ('key1' and 'key2' in one table) is
# no answer. The control's own block (the container's child that holds it) must also not hold a
# sibling of the neighbour (text that differs from `near` only in its digits: 'key2' for 'key1'): a
# shared ancestor of two sections would hand over key2's button when key1's is missing. Marks every
# hit with [attr=token]; answers the number of hits.
NEXT_TO_JS = (
    "([near, label, attr, token]) => { "
    "const norm = s => (s || '').replace(/[\\uE000-\\uF8FF]/g, '').replace(/\\s+/g, ' ').trim(); "
    "const bare = s => norm(s).replace(/^\\+\\s*/, ''); "
    "const named = e => [e.getAttribute('aria-label'), e.textContent].some(n => n && bare(n) === bare(label)); "
    "const kinds = 'button,a,[role=button],[role=link]'; "
    "const mask = s => norm(s).toLowerCase().replace(/[0-9]+/g, '#'); "
    "const controls = [...document.querySelectorAll(kinds)].filter(named); "
    "const hasSibling = (block) => { "
    "const walk = document.createTreeWalker(block, NodeFilter.SHOW_TEXT); "
    "for (let n = walk.nextNode(); n; n = walk.nextNode()) { "
    "if (n.parentElement && n.parentElement.closest(kinds)) continue; "
    "const t = norm(n.textContent); "
    "if (t && mask(t).includes(mask(near)) && !t.includes(norm(near))) return true; } "
    "return false; }; "
    "let hits = 0; "
    "for (const e of controls) { "
    "for (let a = e.parentElement; a && a !== document.body; a = a.parentElement) { "
    "if (!norm(a.textContent).includes(norm(near))) continue; "
    "let block = e; while (block.parentElement && block.parentElement !== a) block = block.parentElement; "
    "if (controls.filter(c => a.contains(c)).length === 1 && !hasSibling(block)) { e.setAttribute(attr, token); hits++; } "
    "break; } } "
    "return hits; }")


# The text of the smallest container that says more than the control itself: what a person needs to
# tell key1's 'Rotate key' from key2's (confirmed_next_to, which masks it before it is cut and shown).
AROUND_JS = (
    "e => { const norm = s => (s || '').replace(/[\\uE000-\\uF8FF]/g, '').replace(/\\s+/g, ' ').trim(); "
    "const own = norm(e.innerText); let a = e; "
    "while (a.parentElement && norm(a.innerText) === own) a = a.parentElement; "
    "return norm(a.innerText); }")
# Ties a locator to the element it finds now: a locator is looked up again at every use (pinned).
PIN_JS = "(e, [attr, token]) => e.setAttribute(attr, token)"
AROUND_SHOWN = 200      # characters of AROUND_JS's text a person is shown


def pinned(page: Page, element: Locator) -> Locator | None:
    """A locator of the very element `element` finds now, never of one that takes its place later;
    None when it is gone already."""
    token = str(next(NEXT_CONTROL_TOKENS))
    element.evaluate(PIN_JS, [NEXT_CONTROL_ATTR, token], timeout=FIND_TIMEOUT_MS)
    for frame in all_frames(page):
        found = frame.locator(f'[{NEXT_CONTROL_ATTR}="{token}"]')
        if found.count() == 1:
            return found.nth(0)
    return None


def find_next_to(page: Page, label: str, near: str) -> Locator | None:
    """The visible control `label` in the smallest container that also holds the text `near`
    (NEXT_TO_JS), or None when no container tells the controls apart (the item is then unresolved); raises Ambiguous when several of them are left (newest_blade)."""
    token = str(next(NEXT_CONTROL_TOKENS))
    controls: list[Locator] = []
    viewport = page.viewport_size
    for frame in all_frames(page):
        try:
            if frame.evaluate(NEXT_TO_JS, [near, label, NEXT_CONTROL_ATTR, token]):
                controls += [e for e in visible_in(frame.locator(f'[{NEXT_CONTROL_ATTR}="{token}"]'), viewport)
                             if receives_click(e)]
        except PlaywrightError:     # the frame detached or navigated: nothing to find there
            continue
    return newest_blade(controls)


# Whether the element lies after the section that the heading `place` starts (past its end): in
# another section, such as 'Immutable blob storage' after 'Stored access policies'. False when
# `place` is no heading on screen, or the element is before or inside its section.
PAST_SECTION_JS = (
    "(e, place) => { "
    "const norm = s => (s || '').replace(/\\s+/g, ' ').trim(); "
    "const level = h => +(h.getAttribute('aria-level') || (/^H[1-6]$/.test(h.tagName) ? h.tagName[1] : 2)); "
    "const heads = [...document.querySelectorAll('h1,h2,h3,h4,h5,h6,[role=heading]')]; "
    "const marks = heads.filter(h => norm(h.textContent) === norm(place)); "
    "return marks.length > 0 && marks.every(mark => { "
    "const end = heads.find(h => (mark.compareDocumentPosition(h) & 4) && level(h) <= level(mark)); "
    "return !!end && !!(end.compareDocumentPosition(e) & 4); }); }")


def past_section(element: Locator, place: str) -> bool:
    """Whether `element` sits after the end of the section the heading `place` starts
    (PAST_SECTION_JS): a control the guide's 'Under **place**' does not mean."""
    try:
        return bool(element.evaluate(PAST_SECTION_JS, place, timeout=1000))
    except PlaywrightError:
        return False


def same_name_buttons(page: Page, name: str) -> Locator | None:
    """The one visible button that shows the text `name`, or None when there is none; raises
    Ambiguous when several do and they are not told apart by newest_blade. A button may be named
    differently from its text ('Add stored access policy' shows '+ Add policy'), so the second
    button that shows the same text is not seen by an accessible-name lookup (#745)."""
    return newest_blade(visible_across_frames(
        page, lambda f: f.get_by_text(name, exact=True).and_(f.locator(":is(button, [role=button]), :is(button, [role=button]) *"))))


# The date range button of Cost analysis, named by the period it shows: 'Dec 2026', 'Sep-Nov 2026',
# 'Nov 11-Dec 10' (the Daily costs view), 'Last 30 days' (1.3.18, #716). The name ends in a space and
# an icon glyph of the private use area (the drop-down arrow).
PERIOD_BUTTON = re.compile(r"^\s*(?:[A-Z][a-z]{2}(?:-[A-Z][a-z]{2})?\s+\d{4}"
                           r"|[A-Z][a-z]{2}\s+\d{1,2}(?:,?\s+\d{4})?\s*-\s*[A-Z][a-z]{2}\s+\d{1,2}(?:,?\s+\d{4})?"
                           r"|Last\s+\d+\s+(?:days|months))[\s-]*$")


def within_of(item: dict, label: str) -> str | None:
    """The place the item's first label is under (parse.py's "within"); None for any other label."""
    labels = item.get("labels") or []
    return item.get("within") if labels and labels[0] == label else None


def row_of(item: dict, label: str) -> str | None:
    """The list row the item's first label is in (parse.py's "row", #745); None for any other label."""
    labels = item.get("labels") or []
    return item.get("row") if labels and labels[0] == label else None


def role_of(item: dict, label: str) -> str | None:
    """The ARIA role the sentence names the label ('Click the **Check access** button', parse.py's
    "roles", #745); None for none, and for a label the item repeats (its "tabs" tell those apart)."""
    labels, roles = item.get("labels") or [], item.get("roles") or []
    return roles[labels.index(label)] if label in labels and labels.count(label) == 1 and len(roles) == len(labels) else None


def next_to_of(item: dict, label: str) -> str | None:
    """The text the item's first label is next to (parse.py's "nextTo", #745); None for any other label."""
    labels = item.get("labels") or []
    return item.get("nextTo") if labels and labels[0] == label else None


# What the Portal calls the button at the end of a list row that the guide calls '...' (More):
# the containers list's is 'Context menu' (run 20261222-153206, 4.4.3).
ROW_MENU_NAMES = ("...", "More", "More actions", "Context menu")


def find_in_named_row(page: Page, row_name: str, label: str) -> Locator | None:
    """The one visible button named `label` in the list row that names `row_name` in a cell, row
    header or selection box ('Select row dev-assets'): every row of a list has its own '...' menu,
    so the guide names the row (parse.py's "row"). For '...' and its other names (ROW_MENU_NAMES)
    the row's menu button is the control. None when no row names it; raises Ambiguous when
    several controls do."""
    names = ROW_MENU_NAMES if label in ROW_MENU_NAMES else (label,)
    named = (row_name, f"Select row {row_name}")
    viewport = page.viewport_size
    found: list[Locator] = []
    for row in visible_across_frames(page, lambda f: f.get_by_role("row")):
        try:
            if any(row.get_by_role(role, name=name, exact=True).count()
                   for role in ("gridcell", "cell", "rowheader", "checkbox") for name in named):
                found += [e for name in names for e in visible_in(row.get_by_role("button", name=name, exact=True),
                                                                  viewport)]
        except PlaywrightError:     # the row went away while the list re-rendered
            continue
    return only_one(found)


def below_place(page: Page, place: str) -> Choose:
    """newest_blade, except that several matches are first told apart by the place the guide
    names (nearest_below)."""
    def choose(found: list[Locator], by_text: bool = False) -> Locator | None:
        picked = nearest_below(page, place, found) if len(found) > 1 else None
        return picked if picked is not None else newest_blade(found, by_text)
    return choose


def page_left(handle: ElementHandle, blade: list) -> list:
    """`blade` (BLADE_OF_JS of `handle`) with the left edge of its region on the page, which
    bounding_box gives across frames; raises PlaywrightError when the region has no box."""
    region = handle.evaluate_handle(REGION_OF_JS)
    try:
        element = region.as_element()
        box = element.bounding_box() if element is not None else None
    finally:
        region.dispose()
    if box is None:
        raise PlaywrightError("the blade's region has no box on the page")
    return [blade[0], box["x"]]


def blade_of(element: Locator) -> list | None:
    """The blade the element sits in (BLADE_OF_JS): the closest region in its own frame, or, for
    an element of a child frame outside any region there, the region holding the iframe that
    shows that frame, and so on up to the main frame. Cost analysis renders in an iframe of the
    subscription's blade, so its 'Add filter' has no region of its own, while the Subscriptions
    list beside it has an 'Add filter' too (run 20261017-095926). A React blade is an iframe of
    its own beside the others, in no region (the Resource groups list and a group's pane, each
    with a 'More commands', run 20261017-123546): the outermost such iframe then stands for the
    blade, as [IFRAME_BLADE, its left edge]. None for an element of the main frame that no
    region holds; raises PlaywrightError when the element or a frame cannot be read. A region in
    a child frame stands by its left edge on the page, not in its frame, so blades of different
    frames compare (page_left)."""
    blade = element.evaluate(BLADE_OF_JS, timeout=1000)
    handle = element.element_handle(timeout=1000)
    try:
        frame = handle.owner_frame()
        if blade is not None:
            return blade if frame is None or frame.parent_frame is None else page_left(handle, blade)
    finally:
        handle.dispose()
    outermost = None        # the left edge of the iframe in the main frame that shows the element
    while frame is not None and frame.parent_frame is not None:
        iframe = frame.frame_element()
        try:
            blade = iframe.evaluate(BLADE_OF_JS)
            if blade is not None:
                return page_left(iframe, blade)
            box = iframe.bounding_box()
        finally:
            iframe.dispose()
        if box is not None:
            outermost = box["x"]
        frame = frame.parent_frame
    return None if outermost is None else [IFRAME_BLADE, outermost]


# The left edges of the blades the Portal has open side by side: sections that no other blade holds.
BLADE_EDGES_JS = r"""() => [...document.querySelectorAll('section.fxs-blade')]
  .filter(b => b.getClientRects().length && !b.parentElement.closest('section.fxs-blade'))
  .map(b => b.getBoundingClientRect().left)"""
# How long a control that only an older blade shows is not taken (in_older_blade, looking_for):
# less than FIND_TIMEOUT_MS, so the lookup still ends with the older blade's control.
BLADE_HOLD_MS = 4000


def in_older_blade(page: Page, element: Locator) -> bool:
    """Whether another blade is open to the right of the blade the element sits in (blade_of).
    The Portal keeps the earlier blades beside the newest one, and a click that opens a view in
    the newest blade renders its controls a moment later: until then a name such as '+ Add'
    is found only in the list to the left, which clicks into another form (run 20261222-131141,
    1.2.4: the Subscriptions list's 'Add', 'Create a subscription', instead of Access control (IAM)'s).
    False when the blade cannot be told (the element is in no blade, the page cannot be read)."""
    try:
        blade = blade_of(element)
        edges = all_frames(page)[0].evaluate(BLADE_EDGES_JS) if blade is not None else []
    except PlaywrightError:
        return False
    return bool(edges) and blade[1] < max(edges) - 1


def unique_visible(page: Page, make_locator: Callable[[Frame], Locator]) -> Locator | None:
    """The one visible element `make_locator(frame)` matches across all frames, or None when there
    is none; raises Ambiguous when there are several."""
    return only_one(visible_across_frames(page, make_locator))


def dismiss_callout(page: Page) -> bool:
    """Close a callout the Portal opened over a blade: click the button named 'dismiss'
    (CALLOUT_DISMISS) of a visible dialog when it has exactly one such button, and nothing else
    (#656). True when one was clicked; any other dialog is left to the person."""
    for frame in all_frames(page):
        try:
            for dialog in visible_in(frame.locator("[role=dialog]"), None):
                buttons = visible_in(dialog.get_by_role("button", name=CALLOUT_DISMISS), None)
                if len(buttons) == 1:
                    buttons[0].click(timeout=FIND_TIMEOUT_MS)
                    page.wait_for_timeout(SETTLE_MS // 2)
                    return True
        except PlaywrightError:     # the frame or the dialog went away mid-check
            continue
    return False


def text_on_screen(page: Page, text: str) -> bool:
    """Whether the text is visible anywhere on the page: presence, not position, so a created
    group listed below the fold still counts."""
    return bool(visible_across_frames(page, lambda f: f.get_by_text(text, exact=False), anywhere=True))


def interactive_text(scope: Frame | Locator, label: str) -> Locator:
    """Text whose whole text is `label` (get_by_text, exact: whitespace normalised, child elements
    included, so '<a>Users<span> (preview)</span></a>' is not 'Users') and that is, or sits
    inside, an interactive element (INTERACTIVE); clicking the text clicks that element. The
    constraint is part of the locator rather than a check after it, so a re-render between
    count() and nth(k) cannot move a match onto a static caption."""
    return scope.get_by_text(label, exact=True).and_(scope.locator(f":is({INTERACTIVE}), :is({INTERACTIVE}) *"))


# find_in_roles' choice among the visible matches of one role (by_text False) or of the text.
Choose = Callable[[list[Locator], bool], "Locator | None"]


def receives_click(element: Locator) -> bool:
    """Whether a click at the element's centre reaches it (HIT_TEST_JS): a toolbar too narrow for
    its commands clips the last ones, which Playwright still calls visible, and the click times out
    (run 20261017-123546, 1.3.6's 'Delete resource group' beside the '...' that holds it). An
    element whose centre is outside the window counts, as it is scrolled into view first; so does
    one that cannot be inspected: the click then reports what went wrong."""
    try:
        return bool(element.evaluate(HIT_TEST_JS, timeout=1000)
                    or element.evaluate(TAB_SCROLL_JS, timeout=1000))
    except PlaywrightError:
        return True


def find_in_roles(page: Page, label: str, roles: tuple[str, ...], root: Locator | None = None,
                  choose: Choose = newest_blade, reachable: bool = False) -> Locator | None:
    """The visible element of the first of `roles` whose accessible name is exactly `label`, then
    plain text that is, or sits inside, an interactive element (interactive_text). Static text is
    never a match: the Entra overview's 'Basic information' table has a 'Users' caption, and
    clicking it navigates nowhere. Every frame is searched, or only inside `root` when it is
    given (the global search's results). `choose` picks among the matches of one role, or of the
    text: by default there must be at most one, or one in the newest blade (newest_blade), and
    several others raise Ambiguous. An ambiguous text match counts as not found, so the person
    picks a role-specific candidate. A `choose` with a `survey` attribute is first given every
    match of every pass (the roles and the text), so it can judge them as one set (search_result).
    `reachable`: only an element a click at its centre reaches counts (receives_click), so a
    command a narrow toolbar clips is not found, and the one in its overflow is
    (Runner.open_overflow)."""
    def matches(make_locator: Callable[[Frame | Locator], Locator]) -> list[Locator]:
        if root is None:
            found = visible_across_frames(page, make_locator)
        else:
            try:
                found = visible_in(make_locator(root), page.viewport_size)
            except PlaywrightError:     # the results went away while the Portal reloaded them
                return []
        return [element for element in found if receives_click(element)] if reachable else found

    by_role = [(role, matches(lambda s, role=role: s.get_by_role(role, name=label, exact=True)))
               for role in roles] if hasattr(choose, "survey") else None
    texts = None
    if by_role is not None:
        texts = matches(lambda s: interactive_text(s, label))
        choose.survey([e for _, found in by_role for e in found] + texts)
    for role in roles:
        found = dict(by_role)[role] if by_role is not None else             matches(lambda s, role=role: s.get_by_role(role, name=label, exact=True))
        element = choose(found, False)
        if element is not None:
            return element
    try:
        return choose(texts if texts is not None else matches(lambda s: interactive_text(s, label)), True)
    except Ambiguous:
        return None


def is_control(element: Locator) -> bool:
    """Whether the element takes a value itself (CONTROL_TAGS, CONTROL_ROLES, contenteditable)
    rather than being a container labelled for one. An element that cannot be inspected counts
    as a control: it is acted on as before, and the error that follows is reported."""
    try:
        tag, role, editable = element.evaluate(CONTROL_JS, timeout=1000)
    except PlaywrightError:
        return True
    return tag in CONTROL_TAGS or role in CONTROL_ROLES or bool(editable)


def field_kind(element: Locator) -> tuple[str, str | None]:
    """(what the element is, for a message: its role, or its tag; and its tier for one_field):
    'value' for an element that takes a value itself (a text box or text area, a select, a combo
    box, check box, radio, switch, list box, spin button or slider, or contenteditable), 'dropdown'
    for a button that opens a list (aria-haspopup listbox, menu or true), None for anything else,
    such as the info icon next to a label. An element that cannot be inspected is '?', with no
    tier."""
    try:
        tag, role, input_type, popup, editable = element.evaluate(FIELD_KIND_JS, timeout=1000)
    except PlaywrightError:
        return "?", None
    what = role or (f"{tag}[type={input_type}]" if tag == "input" and input_type else tag)
    if editable or role in VALUE_ROLES or (not role and (tag in ("textarea", "select")
                                                         or (tag == "input" and input_type not in NOT_VALUE_INPUTS))):
        return what, "value"
    if (role == "button" or (not role and tag == "button")) and popup in ("listbox", "menu", "true"):
        return what, "dropdown"
    return what, None


RADIO_KINDS = ("radio", "input[type=radio]")     # a check box named like a text box stays ambiguous (#730)
FRAME_URL_JS = "() => location.href"


IN_GRID_JS = "e => !!e.closest('[role=grid]')"


def one_field(found: list[Locator], prefer_frame: str | None = None) -> Locator | None:
    """The field among the elements a label matches: the only one, or else the only one that
    takes a value, or else the only button that opens a list (field_kind), or else the only
    radiogroup holding radios (Policy enforcement: a <label>, a wrapper <div> and the radiogroup
    all carry the name). Fluent UI forms put more than the field under a label ('Group
    description' and its info icon). Raises Ambiguous naming what matched ('textarea, button'),
    so a live run shows what collided, and whenever one of them could not be inspected: it may
    be the field, and dropping it would be a guess. When that is still several, the only one that
    is no radio wins (#730: Peering type's radio and the remote network's combo box
    are both named 'Virtual network'), then the only one in the frame `prefer_frame` names, the
    blade the previous field was filled in (#730: the Add a subnet pane over the Create virtual
    network form, both with a 'Starting address')."""
    if len(found) <= 1:
        return found[0] if found else None
    kinds = [field_kind(element) for element in found]
    inspected = all(what != "?" for what, _ in kinds)
    for tier in ("value", "dropdown", "group") if inspected else ():
        if tier == "group":     # the radio group of the name, beside its <label> and a wrapper <div>
            picked = [element for element, (what, _) in zip(found, kinds)
                      if what == "radiogroup" and parts_of(element, "radio")]
        else:
            picked = [element for element, (_, kind) in zip(found, kinds) if kind == tier]
        if len(picked) == 1:
            return picked[0]
        if picked:
            break
    if inspected:
        unchecked = [element for element, (what, _) in zip(found, kinds) if what not in RADIO_KINDS]
        if len(unchecked) == 1:
            return unchecked[0]
        try:    # a grid row's control gives way to the form's own (Scale rule's two 'Operator' boxes, #680)
            outside = [element for element in found if not element.evaluate(IN_GRID_JS, timeout=1000)]
        except PlaywrightError:
            outside = []
        if len(outside) == 1:
            return outside[0]
        if prefer_frame:
            try:
                here = [element for element in found if element.evaluate(FRAME_URL_JS, timeout=1000) == prefer_frame]
            except PlaywrightError:
                here = []
            if len(here) == 1:
                return here[0]
    raise Ambiguous(f"{len(found)} visible elements match ({', '.join(what for what, _ in kinds)})")


def is_read_only(element: Locator) -> bool:
    """Whether the text field is read-only (READ_ONLY_JS). One that cannot be inspected is not:
    fill() then reports what went wrong."""
    try:
        return bool(element.evaluate(READ_ONLY_JS, timeout=1000))
    except PlaywrightError:
        return False


def parts_of(container: Locator, role: str) -> list[Locator]:
    """The visible elements of `role` inside `container`."""
    try:
        return visible_in(container.get_by_role(role), None)
    except PlaywrightError:     # the container went away
        return []


BARE_LABEL_JS = ("e => e.tagName === 'LABEL' && !e.querySelector("
                 "'input, select, textarea, button, [role=combobox], [role=textbox], [role=radio], [role=checkbox]')")


SECTION_CONTROLS = "input,textarea,select,[role=combobox],[role=radiogroup],[role=spinbutton],[role=switch]"

# The controls between the heading of `section` and the next heading of its level whose name is the
# label, or ends with it ('Remote peering link name' for 'Peering link name'): indexes into
# SECTION_CONTROLS' matches (#730). Radios and check boxes give way when one other control matches.
SECTION_JS = """([section, label, controls]) => {
  const norm = s => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
  const want = norm(section), name = norm(label);
  const heads = [...document.querySelectorAll('h1,h2,h3,h4,h5,h6,[role=heading]')];
  const all = [...document.querySelectorAll(controls)];
  const hits = [];
  heads.forEach((h, i) => {
    if (!norm(h.textContent).startsWith(want)) return;
    const next = heads.slice(i + 1).find(x => x.tagName === h.tagName);
    all.forEach((c, j) => {
      if (!(h.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_FOLLOWING)) return;
      if (next && !(c.compareDocumentPosition(next) & Node.DOCUMENT_POSITION_FOLLOWING)) return;
      const n = norm(c.getAttribute('aria-label') || (c.labels && c.labels[0] ? c.labels[0].textContent : ''));
      if (n === name || n.endsWith(' ' + name)) hits.push([j, c.getAttribute('type') || c.getAttribute('role') || '']);
    });
  });
  const plain = hits.filter(([, kind]) => !['radio', 'checkbox', 'switch'].includes(kind));
  return (plain.length === 1 ? plain : hits).map(([j]) => j);
}"""


def find_in_section(page: Page, label: str, section: str) -> Locator | None:
    """The one control named `label` (or ending with it) under the heading that starts with
    `section`, in any frame (parse.py's 'section', #730); None when no heading or no such control
    is there, or when several are."""
    found: list[Locator] = []
    for frame in all_frames(page):
        try:
            indexes = frame.evaluate(SECTION_JS, [section, label, SECTION_CONTROLS])
            controls = frame.locator(SECTION_CONTROLS)
            found += [controls.nth(index) for index in indexes if controls.nth(index).is_visible()]
        except PlaywrightError:     # the frame detached or navigated
            continue
    return found[0] if len(found) == 1 else None


def find_field(page: Page, label: str, section: str | None = None, prefer_frame: str | None = None) -> Locator | None:
    """The element the label belongs to, or a textbox, combobox, checkbox or radio of that name,
    and nothing else. A labelled container that is not a control itself gives way to a control
    of the label (another labelled element, or a text box of that name), unless it holds a combo
    box: the Portal's 'User principal name' is a <div aria-label> around a text box, an '@' and
    a domain combo box, and fill_field splits the value over those parts. Only elements that can
    be a field count (FIELD_CANDIDATES_JS, part of the lookup): a list's column header or a plain button of the label's
    name is never taken for the field, so the field is not found and the person decides. Of
    several matches, the one that takes a value wins, else the one button that opens a list, else
    the one radio group holding radios (one_field, #342: 1.3.5's 'Policy enforcement' is a <label>,
    a wrapper <div> and the radiogroup). An ambiguous match raises Ambiguous. A field whose label is
    plain text beside an unnamed control is not looked for here: find_exact asks find_by_text_label
    for it, after the decorated names (find_decorated), so a field of the label's own name, plain
    or decorated, always wins. With a `section` (the table's caption, #730), the control
    of that name under the heading of the section is taken first (find_in_section); the frame
    `prefer_frame` is the blade the previous field was filled in (one_field)."""
    def fields(make_locator: Callable[[Frame], Locator]) -> list[Locator]:
        return visible_across_frames(page, make_locator, keep_js=FIELD_CANDIDATES_JS)

    if section:
        in_section = find_in_section(page, label, section)
        if in_section is not None:
            return in_section

    labelled = fields(lambda f: f.get_by_label(label, exact=True))
    if labelled:
        controls = [element for element in labelled if is_control(element)]
        containers = [element for element in labelled if not any(element is c for c in controls)]
        composite = [element for element in containers if parts_of(element, "combobox")]
        if composite or controls:
            return one_field(composite or controls, prefer_frame)
        textbox = one_field(fields(lambda f: f.get_by_role("textbox", name=label, exact=True)), prefer_frame)
        # A bare <label aria-label> beside an unnamed control (#692) gives way to find_by_text_label.
        containers = [element for element in containers if not element.evaluate(BARE_LABEL_JS)]
        return textbox or one_field(containers)
    # A radiogroup named as the field but not reached through its label is one too (#657).
    for role in (*FIELD_ROLES, "radiogroup"):
        element = one_field(fields(lambda f, role=role: f.get_by_role(role, name=label, exact=True)))
        if element is not None:
            return element
    return None


def editable(element: Locator, value: str = "") -> bool:
    """Whether a field find_field found can be filled in with `value`, so a form is open (#207),
    judged as fill_field acts on it. A check box, radio, switch, select, combo box or button is
    picked or ticked, not typed into, so it counts whatever its aria-readonly says. A text field
    counts unless it is read-only (a user's Overview shows 'User principal name' as a read-only
    text box), or when it already shows `value`, which fill_field leaves as it is. A labelled
    container counts when it holds any control that takes a value (VALUE_ROLES: the Portal's
    'User principal name' on the New user form, a group of radios). One that cannot be inspected
    counts, as for is_control."""
    if not is_control(element):
        return any(parts_of(element, role) for role in VALUE_ROLES)
    try:
        tag, role, input_type, _, _ = element.evaluate(FIELD_KIND_JS, timeout=1000)
    except PlaywrightError:
        return True
    if (role in ("checkbox", "radio", "switch", "combobox", "button") or tag in ("select", "button")
            or (tag == "input" and input_type in ("checkbox", "radio"))):
        return True
    if not is_read_only(element):
        return True
    try:
        return current_text(element, tag) == value
    except PlaywrightError:
        return False


def starts_anywhere(item: dict) -> bool:
    """Whether a step whose first item is `item` may start on any blade (#207): a search in the
    Portal's global search (a 'search' item without scope 'blade'), or a chain that opens with a
    resource name, which is looked up there when it is not on screen (#199). A resource that
    opens a picker's chain (#250) is looked for in the picker only, so that step does not. A
    'Navigate to **X**' chain (parse.py's "fromAnywhere", #689) opens X by the search too."""
    if item["kind"] == "search":
        return item.get("scope") != "blade"
    return (0 in item.get("resources", ()) or item.get("fromAnywhere", False)) and not item.get("field")


def find_decorated(page: Page, label: str, field: bool = False) -> Locator | None:
    """The visible element whose accessible name is `label` plus one of the Portal's decorations
    (decide.DECORATIONS, #244), on a role that decoration is found on and the lookup looks in
    (FIELD_ROLES for a field, ACTION_ROLES otherwise): the check box 'Select row Khadgar Archmage'
    for a member the guide selects, the text box 'Email information *' for the field 'Email'.
    A row's check box is never a field (Decoration.fields). Every decoration counts at
    once, so two elements decorated differently are as ambiguous as two of one name: Ambiguous,
    or for a field the one that takes a value (one_field). Unlike the other lookups it keeps
    only_one, not newest_blade, on purpose: a decorated name is a looser match than the plain one,
    so one in the list's blade and one in the pane's stay ambiguous, and the person decides."""
    found: list[Locator] = []
    for role in FIELD_ROLES if field else ACTION_ROLES:
        names = [d.of(label) for d in DECORATIONS
                 if role in d.roles and (d.fields or not field) and not d.search]
        if names:
            pattern = re.compile("^(?:" + "|".join(map(literal_pattern, names)) + ")$")
            found += visible_across_frames(page, lambda f, role=role, pattern=pattern:
                                           f.get_by_role(role, name=pattern),
                                           keep_js=FIELD_CANDIDATES_JS if field else None)
    return one_field(found) if field else only_one(found)


# Set on the control find_row_control returns, so act_on_label selects it (set_state) rather than click it.
ROW_CONTROL_MARK = "skycraft_row_control"


def find_row_control(page: Page, label: str) -> Locator | None:
    """The selection control of the picker row that names `label` (#342): a policy picker's row
    holds a radio named 'Select' beside the cell that carries the policy's name (1.3.5, 1.3.9).
    The rows are the visible `row` elements that are no header row (they hold no column header)
    and hold a `gridcell` or `cell` whose accessible name is exactly `label`, so 'Allowed
    locations' is not the row 'Azure Cosmos DB allowed locations' or 'Allowed locations for
    resource groups'. Two such rows raise Ambiguous. The row's control is its one radio, or else
    its one check box whose name is no decoration of the label (decide.DECORATIONS: that one is
    find_decorated's); None when the row holds neither or several. The control is marked
    (ROW_CONTROL_MARK) for act_on_label."""
    rows = []
    for row in visible_across_frames(page, lambda f: f.get_by_role("row")):
        try:
            if row.get_by_role("columnheader").count():
                continue
            if any(row.get_by_role(role, name=label, exact=True).count() for role in ("gridcell", "cell")):
                rows.append(row)
        except PlaywrightError:     # the row went away while the Portal re-rendered the list
            continue
    if len(rows) > 1:
        raise Ambiguous(f"{len(rows)} visible rows have a cell named exactly '{label}'")
    if not rows:
        return None
    viewport = page.viewport_size
    radios = visible_in(rows[0].get_by_role("radio"), viewport)
    boxes = [] if radios else [box for box in visible_in(rows[0].get_by_role("checkbox"), viewport)
                               if decoration_of(accessible_name(box), label, "checkbox") is None]
    control = (radios if radios else boxes)
    if len(control) != 1:
        return None
    setattr(control[0], ROW_CONTROL_MARK, True)
    return control[0]


# Set on the cell find_entry_cell returns: act_on_label leaves a row that is already selected alone.
ENTRY_CELL_MARK = "skycraft_entry_cell"
ENTRY_SELECTED_JS = "e => (e.closest('[role=row]') || e).getAttribute('aria-selected') === 'true'"
# The members pane's name cell: the name on its first line, a guest's marked '(Guest)', then a
# second line (a user's address, a group's description) that the accessible name runs on with.
ENTRY_TITLE_JS = ("(e, label) => e.innerText.split(/\\r?\\n/)[0].trim().replace(/\\s*\\(Guest\\)$/, '') === label")


def find_entry_cell(page: Page, label: str) -> Locator | None:
    """The name cell of the list entry the guide's 'Click **Owner**' names (#745): the Add role
    assignment blade lists roles in a grid of rows and cells with no control in them, and the
    Select members pane lists users and groups the same way; a click on the row's name cell
    selects it. The rows are the visible `row` elements that are no header row and hold no radio
    or check box (those are find_row_control's), and hold a `gridcell` or `cell` named exactly
    `label`; only when no row does, a cell whose first line is `label` (ENTRY_TITLE_JS: the
    members pane names a user 'Malfurion Stormrage <address>', a group 'SkyCraft-Developers
    <description>' and a guest 'Illidan Stormrage(Guest) <address>'). Of several, the newest
    blade's one is taken (newest_blade); otherwise they raise Ambiguous. Last, a row whose own
    accessible name is exactly `label` (the 'Check access' pane's 'Search results' grid: row
    'Khadgar Archmage', one cell 'guid KA Khadgar Archmage address', 1.2.10): its first cell, or
    the row. The cell is marked (ENTRY_CELL_MARK)."""
    viewport = page.viewport_size
    for name in (label, re.compile("^" + re.escape(label) + r"\s*(?:\(Guest\))?\s")):
        cells = []
        for row in visible_across_frames(page, lambda f: f.get_by_role("row")):
            try:
                if any(row.get_by_role(role).count() for role in ("columnheader", "radio", "checkbox")):
                    continue
                for role in ("gridcell", "cell"):
                    found = visible_in(row.get_by_role(role, name=name, exact=isinstance(name, str)), viewport)
                    cells += found if isinstance(name, str) else [c for c in found if c.evaluate(ENTRY_TITLE_JS, label,
                                                                                                 timeout=1000)]
            except PlaywrightError:     # the row went away while the Portal re-rendered the list
                continue
        cell = newest_blade(cells)
        if cell is not None:
            setattr(cell, ENTRY_CELL_MARK, True)
            return cell
    targets = []
    for row in visible_across_frames(page, lambda f: f.get_by_role("row", name=label, exact=True)):
        try:
            if any(row.get_by_role(role).count() for role in ("columnheader", "radio", "checkbox")):
                continue
            cells = visible_in(row.get_by_role("gridcell"), viewport) or visible_in(row.get_by_role("cell"), viewport)
            targets.append(cells[0] if cells else row)
        except PlaywrightError:     # the row went away while the Portal re-rendered the list
            continue
    cell = newest_blade(targets)
    if cell is not None:
        setattr(cell, ENTRY_CELL_MARK, True)
    return cell


def entry_selected(cell: Locator) -> bool:
    """Whether the row of a find_entry_cell's cell is selected (aria-selected): clicking a row of
    the members pane that is picked already would clear it."""
    try:
        return bool(cell.evaluate(ENTRY_SELECTED_JS, timeout=1000))
    except PlaywrightError:
        return False


def tab_missing(page: Page, name: str) -> bool:
    """Whether a wizard's tab strip is on screen and has no tab named `name` (parse.py's "onlyIf",
    #745: 'Only if the wizard shows an Assignment type tab'). The strip counts as shown only with
    TAB_STRIP_MIN visible tabs, so a blade that has not rendered yet is no evidence; a tab whose
    name only starts with `name` (any case) is the tab. A screen that cannot be read says False:
    the item is performed as any other."""
    try:
        tabs = visible_across_frames(page, lambda f: f.get_by_role("tab"))
        if len(tabs) < TAB_STRIP_MIN:
            return False
        named = re.compile("^" + re.escape(name), re.I)
        return not visible_across_frames(page, lambda f: f.get_by_role("tab", name=named))
    except PlaywrightError:
        return False


TAB_STRIP_MIN = 2


def resource_listed(page: Page, name: str) -> bool:
    """Whether a visible link, button (the containers list's name is a button in a row header),
    grid cell, row header or row of the current view is named exactly `name`: the resource a 'Only if `X` is not in the list' item (parse.py's "onlyIf",
    #745) looks for in the list on the blade."""
    try:
        return any(visible_across_frames(page, lambda f, role=role: f.get_by_role(role, name=name, exact=True))
                   for role in RESOURCE_ROLES + ("button", "rowheader"))
    except PlaywrightError:
        return False


def opens_a_list(element: Locator) -> bool:
    """Whether the control opens a list: a combo box, or an element with aria-haspopup listbox.
    One that cannot be inspected does not. act_on_label asks before it clicks the control, which
    may be gone or re-rendered after the click."""
    try:
        _, role, _, popup, _ = element.evaluate(FIELD_KIND_JS, timeout=1000)
    except PlaywrightError:
        return False
    return role == "combobox" or popup == "listbox"


def opens_a_menu(element: Locator, name: str) -> bool:
    """Whether the control opens a menu: a row's '...' (ROW_MENU_NAMES), or an element with
    aria-haspopup menu. One that cannot be inspected does not (read before the click)."""
    if name in ROW_MENU_NAMES:
        return True
    try:
        return element.evaluate(FIELD_KIND_JS, timeout=1000)[3] == "menu"
    except PlaywrightError:
        return False


MENU_ENTRY_ROLES = ("menuitem", "menuitemcheckbox", "menuitemradio", "button", "link")


def find_in_menu(page: Page, label: str) -> Locator | None:
    """The entry called `label` in the menu a click just opened: the newest visible element of role
    menu (a popup is added after the page's own controls), so the toolbar's 'Delete' behind a pane
    is not taken for the row menu's (4.4.4 item 10, #745). None when no menu is open or it holds
    none (the caller then leaves the item unresolved: the page's same-named controls are not the menu's)."""
    menus = visible_across_frames(page, lambda f: f.get_by_role("menu"))
    if not menus:
        return None
    return find_in_roles(page, label, MENU_ENTRY_ROLES, root=menus[-1])


def find_blade_close(page: Page) -> Locator | None:
    """The close button of the newest blade or pane (BLADE_CLOSE: "Close content 'Generate SAS'"),
    which the guide calls **Close**; one of a blade still loading ('undefined') is not counted
    (#745). Raises Ambiguous as newest_blade does."""
    buttons = visible_across_frames(page, lambda f: f.get_by_role("button", name=BLADE_CLOSE_LOADED))
    return newest_blade(buttons)


def text_label(label: str) -> re.Pattern:
    """Text that is `label`, or `label` followed by a Fluent UI icon glyph and whatever that icon's
    hidden tooltip holds: Create Advisor Alerts' 'Select existing resource group' (#672)."""
    return re.compile("^" + re.escape(label) + "(?:[-].*)?$", re.S)


def find_by_text_label(page: Page, label: str, opens_list: bool = False) -> Locator | None:
    """The control whose label is plain text beside it (#342): the Portal's Create Advisor Alerts
    form has three combo boxes without a name under the texts 'Category', 'Sub-category' and
    'Impact level', and a budget's 'Name' is a text box named by its placeholder 'Enter a unique
    name'. Text whose whole text is `label`, that is no interactive element and sits in none
    (get_by_text, exact), gives the first control after it in document order (NEXT_CONTROL_JS:
    input, select, textarea, or role combobox, textbox, listbox, spinbutton, radiogroup) when no
    other text comes between; the control's own accessible name does not matter (empty, or not
    the label). Of several, the newest blade's is taken (newest_blade); otherwise they raise
    Ambiguous. `opens_list`: only a control that opens a list counts (opens_a_list), which is
    all a guide's action names this way. The guide's element: a match with nothing recorded."""
    controls: list[Locator] = []
    viewport = page.viewport_size
    for frame in all_frames(page):
        try:
            for text in visible_in(frame.get_by_text(text_label(label)), viewport):
                token = str(next(NEXT_CONTROL_TOKENS))
                try:
                    if not text.evaluate(NEXT_CONTROL_JS, token, timeout=1000):
                        continue
                except PlaywrightError:     # the text went away while the Portal re-rendered
                    continue
                # A second text of the same control re-marks it: only the last token finds it.
                controls += visible_in(frame.locator(f'[{NEXT_CONTROL_ATTR}="{token}"]'), viewport)
        except PlaywrightError:     # the frame detached or navigated: nothing to find there
            continue
    if opens_list:
        controls = [control for control in controls if opens_a_list(control)]
    return newest_blade(controls)


def find_exact(page: Page, label: str, field: bool = False, decorated: bool = True,
               within: str | None = None, section: str | None = None,
               prefer_frame: str | None = None, row: str | None = None,
               tab: bool = False, near: str | None = None, role: str | None = None) -> Locator | None:
    """The visible element whose accessible name is exactly `label`: for a field, find_field;
    otherwise the interactive roles, then plain text (find_in_roles). When nothing has the name
    and the label starts with '+' ('+ New user'), it is looked up again without the '+': the
    Portal draws the '+' as an icon, so the toolbar item is named 'New user'. That is still the
    element the guide names, not drift. Only when neither name is on screen is an element looked
    for whose name is one of them plus a decoration of the Portal's (find_decorated, #244), which
    is the guide's element as well, so the plain name always wins; not at all when `decorated`
    is False (looking_for, while a blade may still render the plain one). A plain name on screen
    as interactive text more than once is not found, as before, and is no reason to take a
    decorated one: the person decides. After the decorated names, for an action, the control of
    the picker row whose cell names the label (find_row_control, #342) or else the name cell of a
    list entry with no control (find_entry_cell, #745); then, for a field, and
    for an action when the control opens a list, the control after the plain text of that label
    (find_by_text_label, #342). The text-label lookup sits here, last, and not in find_field, so
    every name a control carries itself, plain or decorated, is tried before a text beside one.
    `within`: the place the guide says the control is under (parse.py's "within", #703); a
    heading's section holds the control, and no other section does (find_under_heading, #745); a
    place that is no heading (a field's label), or a heading whose section holds no such
    control (a menu group named like a page heading): of several controls of the name, the
    one closest below it is taken (below_place), and one past the heading's section is not
    taken (past_section). Without `within`, a control found by its name is
    refused (Ambiguous) when another button shows the same text (same_name_buttons).
    `row`: the list row the guide says the control is in (parse.py's "row", #745): only its control
    counts (find_in_named_row), None when no row names it; no other row's control is taken.
    `near`: the text the guide says the control is next to (parse.py's "nextTo", #745): only the
    control in the smallest container that also holds it counts (find_next_to), None when no
    container tells the controls apart or holds the text; no other control is taken.
    `role`: the role word after the label in the sentence (parse.py's "roles", #745: 'Click the
    **Check access** tab', then 'Click the **Check access** button'): the one element of that role
    and name comes first, the lookups above when there is none or several.
    `tab`: the sentence calls the label a tab (parse.py's "tabs", #745): only a tab of that name
    counts, so the wizard's 'Review + assign' button is not taken for the tab named the same."""
    if tab:
        found = visible_across_frames(page, lambda f: f.get_by_role("tab", name=label, exact=True))
        return newest_blade(found, False)       # no plain-text fallback: that text may be a button's
    if row is not None and not field:
        return find_in_named_row(page, row, label)      # the guide's row is a must: no row, no control
    if near is not None and not field:
        return find_next_to(page, label, near)          # likewise 'next to X': never another X's control
    if role and not field and not within:
        try:
            element = newest_blade(visible_across_frames(page, lambda f: f.get_by_role(role, name=label, exact=True)), False)
        except Ambiguous:
            element = None
        if element is not None:
            return element
    bare = LEADING_PLUS.sub("", label, count=1)
    names = [label] + ([bare] if bare and bare != label else [])
    if within and not field:
        element = find_under_heading(page, label, within)
        if element is not None:     # the control in that heading's section, whatever its name
            return element
    for name in names:
        element = (find_field(page, name, section, prefer_frame) if field else
                   find_in_roles(page, name, ACTION_LOOKUP_ROLES, reachable=True,
                                 **({"choose": below_place(page, within)} if within else {})))
        if element is not None:
            if within and past_section(element, within):
                return None     # that heading's section holds none: this is another section's control
            if not field and not within:
                same_name_buttons(page, bare or label)      # a second button of that text: Ambiguous
            return element
    if label == "Close" and not field:      # no button of that name: the pane's 'Close content ...'
        element = find_blade_close(page)
        if element is not None:
            return element
    if not decorated or (not field and any(visible_across_frames(page, lambda f, name=name: interactive_text(f, name))
                                           for name in names)):
        return None
    for name in names:
        element = find_decorated(page, name, field)
        if element is not None:
            return element
    if field:
        return find_by_text_label(page, label)
    return (find_row_control(page, label) or find_entry_cell(page, label)
            or find_by_text_label(page, label, opens_list=True))


ALERT_GRID = "Alert conditions"


def fill_alert_row(page: Page, kind: str, percent: str) -> str:
    """Enter one alert condition (parse.py's 'alert' item, #680) in the first empty row of the
    budget form's 'Alert conditions' grid: its Type and its % of budget. The Portal adds an empty
    row after each one that is filled. What was entered, for the record; LookupError when the grid
    or an empty row is not found."""
    grid = next((g for g in (f.get_by_role("grid", name=ALERT_GRID) for f in all_frames(page)) if g.count()), None)
    if grid is None:
        raise LookupError(f"the {ALERT_GRID} grid is not found")
    for row in grid.first.get_by_role("row").all()[1:]:      # the first row is the column headers
        box = row.get_by_role("textbox")
        if box.count() == 1 and not box.input_value():
            fill_field(page, row.get_by_role("combobox", name="Type"), kind)
            fill_field(page, box, percent)
            return f"{kind} {percent}"
    raise LookupError("no empty row in the alert conditions")


def shown_as_text(page: Page, label: str, value: str) -> bool:
    """Whether the field `label` shows `value` as plain text in some frame (SHOWN_TEXT_JS)."""
    for frame in all_frames(page):
        try:
            if frame.evaluate(SHOWN_TEXT_JS, [label, value]):
                return True
        except PlaywrightError:
            continue
    return False


def find_resource(page: Page, name: str) -> Locator | None:
    """The visible link, grid cell or row (RESOURCE_ROLES) whose accessible name is exactly
    `name`, then plain text of that name that is, or sits inside, an interactive element
    (find_in_roles): a resource a navigation chain names (#199). No '+' is dropped and no menu
    group is opened: a resource is listed, it is not a toolbar or menu entry."""
    return find_in_roles(page, name, RESOURCE_ROLES)


def in_time(page: Page, look: Callable[[], Found | None], ms: int = FIND_TIMEOUT_MS) -> Found | None:
    """What `look()` finds, asked every 250 ms until it finds something or `ms` (FIND_TIMEOUT_MS)
    has passed; None then. A blade renders its controls a moment after its heading (step 1.1.9:
    the New Group form showed only its title when 'Group type' was looked up), so one look before
    the person is asked is not enough. An Ambiguous look is retried too, and raised only when it
    lasts to the deadline. Raises PageClosed when the window is gone."""
    deadline = time.monotonic() + ms / 1000
    while True:
        ambiguous: Ambiguous | None = None
        try:
            found = look()
        except Ambiguous as error:
            found, ambiguous = None, error
        if found is not None:
            return found
        if time.monotonic() >= deadline:
            if ambiguous is not None:
                raise ambiguous
            return None
        if page.is_closed():
            raise PageClosed("the browser window was closed")
        page.wait_for_timeout(250)


def by_id(element_id: str) -> str:
    """A CSS selector for the element with this id, whatever characters the id holds."""
    return '[id="' + element_id.replace("\\", "\\\\").replace('"', '\\"') + '"]'


def owned_ids(element: Locator) -> list[str]:
    """The ids the element names in aria-controls, or else in aria-owns."""
    owned = (element.get_attribute("aria-controls", timeout=1000)
             or element.get_attribute("aria-owns", timeout=1000) or "")
    return owned.split()


def search_box(page: Page) -> tuple[Frame, Locator] | None:
    """The Portal's global search box and the frame it is in; None when it is not on screen.
    Raises Ambiguous when there are several."""
    found: list[tuple[Frame, Locator]] = []
    for frame in all_frames(page):
        try:
            found += [(frame, box) for box in visible_in(frame.get_by_role("combobox", name=SEARCH_BOX),
                                                         page.viewport_size)]
        except PlaywrightError:     # the frame detached or navigated
            continue
    if len(found) > 1:
        raise Ambiguous(f"{len(found)} visible search boxes")
    return found[0] if found else None


def search_dropdown(page: Page, frame: Frame, box: Locator) -> Locator | None:
    """The list of results under the search box; None while there is none (the results are
    still loading). When the box names it in aria-controls or aria-owns, that element and nothing
    else. Otherwise the nearest visible popup (POPUP_ROLES) below the box and overlapping it
    horizontally that was not visible before typing (search_portal records the visible popups
    before it types), so a list or grid already on the page is never taken for the results; only
    when that record could not be made, one that starts within POPUP_GAP_PX of the box's bottom
    edge."""
    try:
        owned = owned_ids(box)
        if owned:
            for owned_id in owned:
                found = visible_in(frame.locator(by_id(owned_id)), None)
                if len(found) == 1:
                    return found[0]
            return None
        under = box.bounding_box(timeout=1000)
        if under is None:
            return None
        nearest: tuple[float, Locator] | None = None
        for popup in visible_in(frame.locator(POPUP_ROLES), page.viewport_size):
            rect = popup.bounding_box(timeout=1000)
            if (rect is None or rect["y"] < under["y"] or rect["x"] >= under["x"] + under["width"]
                    or rect["x"] + rect["width"] <= under["x"]):
                continue
            distance = rect["y"] - (under["y"] + under["height"])
            new = popup.evaluate(NEW_POPUP_JS, timeout=1000)     # None: there is no record
            if new is False or (new is None and abs(distance) > POPUP_GAP_PX):
                continue
            if nearest is None or distance < nearest[0]:     # a tie keeps the outer popup
                nearest = (distance, popup)
        return nearest[1] if nearest else None
    except PlaywrightError:     # the box or the popup went away mid-check
        return None


def search_result(label: str, root: object, category: bool = False, resource: bool = False,
                  services_only: bool = False) -> Choose:
    """find_in_roles' choice among exact results in the search dropdown `root` (an element
    handle). The Portal lists a service under 'Services' and again under 'Marketplace' (an offer
    to buy) and in 'Documentation' links; the section is the result's group name, or the nearest
    heading before it, either only when it is inside the dropdown. Results in Marketplace or
    Documentation never count. One result in Services wins; several there are Ambiguous. A
    result with no identifiable section never counts when another result has one (it cannot be
    told apart from a Marketplace entry), and otherwise only when it is the only one left;
    several are Ambiguous. Plain text counts only when the whole result it sits in reads `label`,
    not when it is the highlighted part of a longer result ('Microsoft Entra ID Protection'). A
    result that changes while it is read raises Ambiguous, so the caller looks again. "Another
    result" means any match of any role pass or of the text (survey), not only of the pass at
    hand. `category` (#342): `label` is a service category's result name
    (decide.Decoration.search): only a result under Services counts, whatever else has no section
    or another, and never plain text.
    `resource` (open_resource): text under Resources also counts when its result reads the
    name and then the resource's type ('dev-skycraft-swc-vnetVirtual network', #650).
    `services_only` (#689): only a result under Services counts, so a menu label never opens a
    same-named resource or document."""
    reads: dict[int, tuple[str, str]] = {}      # id(element) -> (section, whole)
    seen: list[Locator] = []                    # keeps the ids valid
    sectioned = False

    def read_of(element: Locator) -> tuple[str, str]:
        if id(element) not in reads:
            try:
                group, heading, whole = element.evaluate(
                    RESULT_SECTION_JS, {"interactive": INTERACTIVE, "root": root}, timeout=1000)
            except PlaywrightError as error:
                raise Ambiguous(f"a result changed while it was read ({type(error).__name__})") from error
            reads[id(element)] = (group if SEARCH_SECTION.match(group) else heading, whole)
            seen.append(element)
        return reads[id(element)]

    def survey(everything: list[Locator]) -> None:
        nonlocal sectioned
        sectioned = any(read_of(element)[0] for element in everything)

    def choose(found: list[Locator], by_text: bool) -> Locator | None:
        if category and by_text:
            return None
        read = [(element, *read_of(element)) for element in found]
        services: list[Locator] = []
        others: list[Locator] = []
        for element, section, whole in read:
            # The type follows the name with no space in the text ('...-vnetVirtual network'); a
            # longer name ('...-vnet-pip') continues in lower case, a digit or punctuation.
            named = whole == label or (resource and SEARCH_RESOURCES.match(section) is not None
                                       and re.match(re.escape(label) + r"(?:\s|[A-Z])", whole) is not None)
            if (SEARCH_EXCLUDED.match(section) or (by_text and not named)
                    or (sectioned and not section) or (category and not SEARCH_PREFERRED.match(section))):
                continue
            (services if SEARCH_PREFERRED.match(section) else others).append(element)
        if len(services) > 1:
            raise Ambiguous(f"{len(services)} visible results in Services match")
        if services:
            return services[0]
        if len(others) > 1:
            raise Ambiguous(f"{len(others)} visible results match, none of them under Services")
        return others[0] if others and not services_only else None
    choose.survey = survey      # type: ignore[attr-defined]
    return choose


def tree_of(dropdown: Locator | None, frame: Frame) -> str:
    """The accessibility tree of the search results, or of the whole frame when no results list
    was identified: what the next run's fix needs to see."""
    target, what = ((dropdown, "the search results") if dropdown is not None
                    else (frame.locator("body"), "no results list identified; the whole frame"))
    try:
        return f"# {what}\n{target.aria_snapshot(timeout=2000)}"
    except PlaywrightError as error:
        return f"# {what}: no snapshot ({error_text(error)})"


def search_portal(page: Page, label: str, diagnose: Callable[[str], None] | None = None,
                  resource: bool = False, services_only: bool = False) -> Locator | None:
    """Type `label` into the Portal's global search and return its result in the dropdown
    (search_dropdown, search_results): the result named exactly `label` (search_result: an
    option, link, button or menu item, then plain text), or, when there is none, the Services
    entry named `label` plus its service group (decide.Decoration.search, #342: 'Resource groups
    Resource Manager' for 'Resource groups'), never under Marketplace or Documentation. Nothing
    outside the dropdown counts, so a same-named link already on the page (a favourite in the
    portal menu, a tile on Home) is never clicked. The results load as the Portal answers, so
    they are looked for until FIND_TIMEOUT_MS has passed; an ambiguous look is retried too. When
    no results list shows up by then, the box is emptied and closed and `label` typed once more
    with a new deadline (#342). When there is no result after that, or the last look was
    ambiguous, `diagnose` is given the dropdown's accessibility tree (the whole frame's when no
    list was identified); then None is returned (the person picks from the list still open on
    screen) or the last Ambiguous raised. Raises LookupError when the search box is not on
    screen, PageClosed when the window is gone. `resource`: a resource's result may read its
    name and then its type (search_result, #650). `services_only`: only a Services result counts (#689)."""
    found = in_time(page, lambda: search_box(page))
    if found is None:
        if page.is_closed():
            raise PageClosed("the browser window was closed")
        raise LookupError("the Portal's search box is not on screen")
    frame, box = found
    try:
        frame.evaluate(MARK_POPUPS_JS, POPUP_ROLES)
    except PlaywrightError:         # then only a popup right under the box counts
        pass
    try:
        return search_results(page, frame, box, label, diagnose, resource, services_only)
    finally:
        try:
            frame.evaluate(UNMARK_POPUPS_JS)
        except PlaywrightError:     # the page navigated or closed: the record went with it
            pass


def search_results(page: Page, frame: Frame, box: Locator, label: str,
                   diagnose: Callable[[str], None] | None, resource: bool = False,
                   services_only: bool = False) -> Locator | None:
    """search_portal once the popups on the page are recorded: type, then look for the result.
    The result is the one named exactly `label` (search_result); when there is none, the one a
    search decoration makes of it (decide.Decoration.search, #342: 'Resource groups Resource
    Manager' for 'Resource groups'), under Services only. When the results are not loading at
    all (no results list is identified before the deadline), the box is emptied and closed
    (close_search) and the label is typed once more with a new deadline; the tree is kept only
    after that second try."""
    dropdown = None
    ambiguous: Ambiguous | None = None
    for attempt in range(2):
        if attempt:
            close_search(page)
        try:
            box.fill(label, timeout=FIND_TIMEOUT_MS)
        except PlaywrightError:
            if page.is_closed():
                raise PageClosed("the browser window was closed") from None
            raise
        page.wait_for_timeout(SETTLE_MS)
        deadline = time.monotonic() + FIND_TIMEOUT_MS / 1000
        while True:
            dropdown = search_dropdown(page, frame, box)
            ambiguous = None
            if dropdown is not None:
                result = None
                try:
                    root = dropdown.element_handle(timeout=1000)
                    try:
                        result = find_in_roles(page, label, RESULT_ROLES, root=dropdown,
                                               choose=search_result(label, root, resource=resource, services_only=services_only))
                        for decoration in (d for d in DECORATIONS if d.search):
                            if result is None:
                                named = decoration.of(label)
                                result = find_in_roles(page, named, decoration.roles, root=dropdown,
                                                       choose=search_result(named, root, category=True))
                    finally:
                        root.dispose()
                except Ambiguous as error:
                    ambiguous = error
                except PlaywrightError:     # the dropdown went away while the Portal reloaded it
                    pass
                if result is not None:
                    return result
            if time.monotonic() >= deadline:
                break
            page.wait_for_timeout(500)
        if dropdown is not None:
            break
    if diagnose is not None:
        diagnose(tree_of(dropdown, frame))
    if ambiguous is not None:
        raise ambiguous
    return None


def close_search(page: Page) -> None:
    """Empty the Portal's global search box and press Escape, so a lookup that found nothing
    leaves no dropdown open over the next step. Nothing happens when the box is gone, there are
    several, or it cannot be typed in: the step has failed already."""
    try:
        found = search_box(page)
        if found is not None:
            found[1].fill("", timeout=FIND_TIMEOUT_MS)
            found[1].press("Escape", timeout=FIND_TIMEOUT_MS)
    except (PlaywrightError, Ambiguous):
        pass


def choose_search_box(boxes: list[dict]) -> tuple[int | None, str | None]:
    """Which of `boxes` is the open blade's or pane's own search box. Each box is a descriptor:
    'role' ('searchbox' or 'textbox'), 'name' (accessible name), 'placeholder' and 'global' (it
    sits in the Portal's top bar, [role=banner]). A search box counts, and a text box whose name
    or placeholder says search or filter; the Portal's top search box never does, whatever its
    role: it is in the top bar, or named like it (SEARCH_BOX).
    Returns (index, None), or (None, why): 'no search box on the open blade', or 'ambiguous: N
    search boxes (names)'. The Portal offers no marker the runner could rely on for the blade or
    pane opened last. Several boxes are narrowed down only by what the page shows: the ones inside
    a pane or dialog ('pane'), then the ones in the right-most blade ('left', the left edge of the
    region), then the ones whose name or placeholder says name or e-mail, each step only when it
    keeps some and not all (1.2.10: two 'Search box' behind the 'Check access' pane, whose own box
    is 'Search by name or email address'); else it is ambiguous, never a guess. Blades parked off
    to the left are already left out (visible_in)."""
    candidates = [index for index, box in enumerate(boxes)
                  if not box["global"] and not SEARCH_BOX.match(box["name"]) and (box["role"] == "searchbox" or (
                      box["role"] == "textbox"
                      and BLADE_SEARCH_NAME.search(f"{box['name']} {box['placeholder']}")))]
    if not candidates:
        return None, "no search box on the open blade"
    if len(candidates) > 1:
        panes = [i for i in candidates if boxes[i].get("pane")]
        candidates = panes or candidates
    if len(candidates) > 1:
        lefts = [boxes[i]["left"] for i in candidates if boxes[i].get("left") is not None]
        if lefts and len(set(lefts)) > 1:
            candidates = [i for i in candidates if boxes[i].get("left") == max(lefts)]
    if len(candidates) > 1:
        named = [i for i in candidates if BOX_BY_NAME.search(f"{boxes[i]['name']} {boxes[i]['placeholder']}")]
        candidates = named or candidates
    if len(candidates) > 1:
        names = ", ".join(f"'{boxes[i]['name'] or boxes[i]['placeholder'] or '(no name)'}'" for i in candidates)
        return None, f"ambiguous: {len(candidates)} search boxes ({names})"
    return candidates[0], None


def accessible_name(element: Locator) -> str:
    """The element's accessible name, as the first line of its aria_snapshot() gives it
    (snapshot_key)."""
    key = snapshot_key(element.aria_snapshot(timeout=1000).split("\n", 1)[0])
    return key[1] if key else ""


def blade_search_boxes(page: Page) -> list[tuple[Locator, dict]]:
    """Every visible search box and text box in the window's columns, in every frame, with its
    descriptor for choose_search_box; 'global' marks one in the Portal's top bar ([role=banner]).
    An element that cannot be read raises Ambiguous, so in_time looks again rather than choose
    among the rest."""
    found: list[tuple[Locator, dict]] = []
    for frame in all_frames(page):
        try:
            for role in ("searchbox", "textbox"):
                for element in visible_in(frame.get_by_role(role), page.viewport_size):
                    try:
                        blade = blade_of(element)
                    except PlaywrightError:
                        blade = None
                    found.append((element, {
                        "role": role, "name": accessible_name(element),
                        "placeholder": element.get_attribute("placeholder", timeout=1000) or "",
                        "global": bool(element.evaluate(IN_TOP_BAR_JS, timeout=1000)),
                        "pane": bool(element.evaluate(IN_PANE_JS, timeout=1000)),
                        "left": blade[1] if blade else None}))
        except PlaywrightError as error:
            raise Ambiguous(f"a search box changed while it was read ({type(error).__name__})") from error
    return found


def results_of(page: Page, box: Locator) -> Locator | None:
    """The visible element the search box names in aria-controls or aria-owns (its results
    list), or None when it names none or that element is not on screen."""
    try:
        owned = owned_ids(box)
    except PlaywrightError:
        return None
    for owned_id in owned:
        try:
            area = unique_visible(page, lambda f, owned_id=owned_id: f.locator(by_id(owned_id)))
        except Ambiguous:
            continue
        if area is not None:
            return area
    return None


def listed_text(label: str) -> re.Pattern[str]:
    """The text of a result row's name: `label`, with the '(Guest)' the members pane appends to a
    guest's name in the same text node ('Illidan Stormrage(Guest)', #745, 1.2.9)."""
    return re.compile("^" + re.escape(label) + r"\s*(?:\(Guest\))?$")


def listed(page: Page, box: Locator, label: str) -> bool:
    """Whether a visible element's text is exactly `label` (listed_text): inside the box's results
    list when it names one (results_of), else anywhere in the window. The box's own value is not a
    text node, so typing `label` does not list it."""
    area = results_of(page, box)
    if area is None:
        return bool(visible_across_frames(page, lambda f: f.get_by_text(listed_text(label))))
    try:
        return bool(visible_in(area.get_by_text(listed_text(label)), page.viewport_size))
    except PlaywrightError:     # the list went away while the blade reloaded it
        return False


# The end of a blade search's observation when the label was listed before it too; finish()
# lists such matches under "unconfirmed searches".
UNCONFIRMED = "the search's effect is not confirmed"


def search_outcome(label: str, before: bool, after: bool) -> tuple[str, str]:
    """(outcome, observed) of a blade search from whether `label` was listed before and after
    it. Listed only after: match. Listed before too: match, but the observation says the
    search's effect is not confirmed, since an unfiltered list, a breadcrumb or a title already
    showed it. Not listed after: unknown."""
    if not after:
        return "unknown", f"no result for '{label}' after the search"
    if before:
        return "match", f"'{label}' was listed before the search too; {UNCONFIRMED}"
    return "match", label


# What a Review + create tab shows while the Portal validates the template; its Create stays greyed
# out meanwhile (#660), at most this long.
VALIDATING_TEXT = re.compile(r"^\s*(?:validating template|running final validation)", re.IGNORECASE)
VALIDATION_TIMEOUT_MS = 120000


def stays_disabled(page: Page, element: Locator) -> bool:
    """Whether the element is still disabled after FIND_TIMEOUT_MS. The Portal greys controls out
    for a moment while a blade loads ('Create new user' under '+ New user'), so one look is not
    enough; is_disabled() itself returns at once, so it is asked again every 250 ms. While the
    page shows VALIDATING_TEXT the wait goes on, up to VALIDATION_TIMEOUT_MS (#660)."""
    start = time.monotonic()
    while element.is_disabled(timeout=FIND_TIMEOUT_MS):
        waited = time.monotonic() - start
        if waited >= FIND_TIMEOUT_MS / 1000 and (
                waited >= VALIDATION_TIMEOUT_MS / 1000
                or not visible_across_frames(page, lambda f: f.get_by_text(VALIDATING_TEXT), anywhere=True)):
            return True
        page.wait_for_timeout(250)
    return False


# Buttons that commit a form or a blade; one that stays disabled after every value of its step was
# already in place has nothing to save (#209).
COMMIT_BUTTON = re.compile(r"^(save|create|apply|update|submit|ok|done|confirm|add|select)\b", re.IGNORECASE)
# Buttons that submit a form, after which the same blade may show a validation error (#680).
# An Expected Result that says the submit is refused (1.3.6: 'Creation is **denied**', #698).
EXPECTS_REFUSAL = re.compile(r"\b(?:denied|refused|rejected|blocked|disallowed|not allowed|fails|failed)\b", re.I)
SUBMIT_LABEL = re.compile(r"^(?:create|review \+ create|save|ok|apply|add|remediate)$", re.IGNORECASE)


def blade_errors(element: Locator) -> tuple[ElementHandle, list[str]] | None:
    """The blade `element` sits in (BLADE_ROOT_JS) and the errors it shows before a click
    (BLADE_ERRORS_JS); None when no one blade can be told or read."""
    try:
        before = element.evaluate(BLADE_ERRORS_JS, timeout=1000)
        if not isinstance(before, list):
            return None
        return element.evaluate_handle(BLADE_ROOT_JS, timeout=1000), before
    except PlaywrightError:
        return None


def submit_error(page: Page, blade: tuple[ElementHandle, list[str]], ms: int = CHECK_TIMEOUT_MS) -> str | None:
    """The error the blade of blade_errors shows after a submit, read every 250 ms for up to `ms`:
    the first one it did not show before, at once; else, when the blade is still open at the end,
    one it showed before and still shows (the budget form names a missing alert row as soon as a
    recipient is typed, before Create is clicked, 1.3.16). None when there is none, or the blade
    closed or the page moved on."""
    root, before = blade
    deadline = time.monotonic() + ms / 1000
    try:
        while True:
            try:
                texts = root.evaluate(BLADE_ERRORS_JS)
            except PlaywrightError:      # the page navigated: the handle's context is gone
                return None
            if texts is None:
                return None
            new = [text for text in texts if text not in before]
            if new:
                return new[0]
            if time.monotonic() >= deadline:
                return texts[0] if texts else None
            page.wait_for_timeout(250)
    finally:
        try:
            root.dispose()
        except PlaywrightError:
            pass


def option_selected(element: Locator) -> bool:
    """Whether `element`, an option of a choice group (a toggle, a radio or a pivot button), shows
    it is already selected: aria-pressed, aria-checked or aria-selected is 'true' (#209). Clicking
    such an option changes nothing, so the runner records 'already set' instead."""
    try:
        return any(element.get_attribute(name, timeout=1000) == "true"
                   for name in ("aria-pressed", "aria-checked", "aria-selected"))
    except PlaywrightError:
        return False


def is_menu_entry(element: Locator) -> bool:
    """Whether `element` is a link or menu entry (a blade's left menu: role menuitem, treeitem or
    link, or an <a>), whose click opens a view. Such an entry the Portal marks selected while its
    view is shown is clicked all the same: a learner's click reloads the blade and closes any pane
    open on top of it (4.4.4 item 1, #745)."""
    try:
        role = element.get_attribute("role", timeout=1000) or ""
        return role in ("menuitem", "treeitem", "link") or (not role and element.evaluate(TAG_TYPE_JS)[0] == "a")
    except PlaywrightError:
        return False


def find_in_row(page: Page, role: str, name: str | re.Pattern[str],
                label: str | re.Pattern[str]) -> Locator | None:
    """The one visible `role`/`name` element inside the visible list rows that have a cell named
    exactly `label` (#633): a picker gives every row its own radio 'Select', and the row's cell
    says which entry it is. None when no row gives one; raises Ambiguous when several do."""
    viewport = page.viewport_size
    found: list[Locator] = []
    for row in visible_across_frames(page, lambda f: f.get_by_role("row")):
        try:
            if any(row.get_by_role(cell, name=label, exact=True).count() for cell in ("gridcell", "cell")):
                found += visible_in(row.get_by_role(role, name=name, exact=True), viewport)
        except PlaywrightError:     # the row went away while the list re-rendered
            continue
    return only_one(found)


def find_by_name(page: Page, role: str | None, name: str | re.Pattern[str]) -> Locator | None:
    """The element a decision chose, by role and name: a string matches exactly and case-
    sensitively, a pattern (Redactor.matcher) as written. Raises Ambiguous rather than guess."""
    if role:
        return unique_visible(page, lambda f: f.get_by_role(role, name=name, exact=True))
    return unique_visible(page, lambda f: f.get_by_text(name, exact=True))


def candidates_on_screen(page: Page) -> list[Candidate]:
    return [Candidate(role=role, name=name, count=count, in_entry=in_entry, names_entry=names_entry)
            for role, name, count, in_entry, names_entry in aria_lines(page)]


def current_text(element: Locator, tag: str) -> str:
    if tag in ("input", "textarea"):
        return element.input_value(timeout=FIND_TIMEOUT_MS)
    return element.inner_text(timeout=FIND_TIMEOUT_MS).strip()


def holds_value(element: Locator, value: str | None) -> bool:
    """Whether the text field shows `value`, or the radio group has the radio of that name
    selected; False for an element that cannot be read."""
    try:
        radio = element.get_by_role("radio", name=value, exact=True)
        if radio.count() == 1:
            return radio.is_checked(timeout=1000)
        return current_text(element, element.evaluate(TAG_TYPE_JS, timeout=1000)[0]) == value
    except PlaywrightError:
        return False


def open_list(page: Page, element: Locator) -> Locator | None:
    """The listbox, tree or dialog the combo box `element` names in aria-controls or aria-owns,
    when it is on screen (and only one is); None otherwise."""
    try:
        owned = owned_ids(element)
    except PlaywrightError:
        return None
    for owned_id in owned:
        try:
            found = unique_visible(page, lambda f, owned_id=owned_id: f.locator(by_id(owned_id)))
        except Ambiguous:
            continue
        if found is not None:
            return found
    return None


def close_if_open(page: Page, element: Locator) -> None:
    """Close the list of the combo box `element` when it is still open (it names a popup that is
    on screen, or says aria-expanded), with Escape on the combo box (Runner.close_list, #342)."""
    try:
        if open_list(page, element) is None and element.get_attribute("aria-expanded", timeout=1000) != "true":
            return
        element.press("Escape", timeout=FIND_TIMEOUT_MS)
    except (PlaywrightError, Ambiguous):    # it closed itself, or the page moved on
        return


def option_names(name: str | re.Pattern[str]) -> list[str | re.Pattern[str]]:
    """What an option may be called, in the order it is looked for: `name` itself, then `name`
    after a region prefix (REGION_PREFIX), then after a group's heading (GROUP_PREFIX) and an
    optional region prefix, in the same case rule; last, for a plain name, `name` followed by a
    remark in parentheses ('dev-skycraft-swc-lb-pip (172.130.76.70)', the load balancer form's
    list of public IP addresses, #703), or followed by the period it stands for ('Last 30 days
    Nov 11-Dec 10', the Cost analysis date picker, #716), or by ', can be associated to ...' (the
    subnet list of the NSG Associate pane, #680)."""
    body, flags = ((literal_pattern(name) + "$", 0) if isinstance(name, str)
                   else (name.pattern.removeprefix("^"), name.flags))
    region = REGION_PREFIX.pattern.removeprefix("^")
    names = [name, re.compile("^" + region + body, flags),
             re.compile("^" + GROUP_PREFIX.pattern.removeprefix("^") + "(?:" + region + ")?" + body, flags)]
    if isinstance(name, str):
        names.append(re.compile("^" + literal_pattern(name) + r"\s+\([^()]*\)$"))
        names.append(re.compile("^" + literal_pattern(name) + r"\s+(?:[A-Z][a-z]{2}\b[^()]*|\d{4})$"))
        # The NSG Associate pane: 'AuthSubnet, can be associated to network security group' (#680).
        names.append(re.compile("^" + literal_pattern(name) + r",\s+can be associated to [^,]+$"))
    return names


def options_named(page: Page, container: Locator | None, name: str | re.Pattern[str]) -> list[Locator]:
    """The visible entries (PICK_ROLES) called `name`: inside `container` when there is one,
    else anywhere on screen."""
    found: list[Locator] = []
    for role in PICK_ROLES:
        if container is not None:
            found += visible_in(container.get_by_role(role, name=name, exact=True), page.viewport_size)
        else:
            found += visible_across_frames(page, lambda f, role=role: f.get_by_role(role, name=name, exact=True))
    return found


def find_option(page: Page, element: Locator, name: str | re.Pattern[str]) -> Locator | None:
    """The option called `name` of the open combo box `element`: an entry of role option or
    treeitem, inside the listbox, tree or dialog it names in aria-controls or aria-owns, when that
    is on screen; otherwise anywhere on screen. The name matches whole; when no entry has it, after
    removing a region prefix from the entry's name ('Sweden Central' finds '(Europe) Sweden
    Central'). Raises Ambiguous when several entries match by the rule that matched."""
    container = open_list(page, element)
    try:
        for candidate in option_names(name):
            found = options_named(page, container, candidate)
            if found:
                return only_one(found)
    except PlaywrightError:     # the list closed or reloaded: look again
        return None
    return None


def filter_box(page: Page, element: Locator, tag: str, container: Locator | None) -> Locator | None:
    """The text box that narrows the open list: the one search box or text box the list (the popup
    `container`) holds, else the combo box itself when it is an editable input; None otherwise."""
    if container is not None:
        boxes = parts_of(container, "searchbox") + parts_of(container, "textbox")
        if boxes:
            return boxes[0] if len(boxes) == 1 else None
    if tag == "input" and not is_read_only(element):
        return element
    return None


def scroll_list(page: Page, element: Locator) -> bool:
    """Scroll the open list of `element` by a page; whether it moved. The list is the one the combo
    box names, else the page of the first entry on screen."""
    target = open_list(page, element)
    if target is None:
        entries = [found for role in PICK_ROLES
                   for found in visible_across_frames(page, lambda f, role=role: f.get_by_role(role))]
        target = entries[0] if entries else None
    if target is None:
        return False
    try:
        return bool(target.evaluate(LIST_SCROLL_JS, timeout=1000))
    except PlaywrightError:
        return False


def list_tree(page: Page, element: Locator) -> str:
    """The accessibility tree of the open list, for a run's diagnosis (list-<step>-<line>.aria.txt):
    the list the combo box names; else the popups on screen; else the frames' bodies."""
    container = open_list(page, element) if element is not None else None
    if container is not None:
        targets, what = [container], "the open list"
    else:
        targets = [popup for frame in all_frames(page) for popup in safe_visible(frame, POPUP_ROLES)]
        what = "the popups on screen"
        if not targets:
            targets, what = [frame.locator("body") for frame in all_frames(page)], "no list identified; the whole page"
    lines = [f"# {what}"]
    for target in targets:
        try:
            lines.append(target.aria_snapshot(timeout=2000))
        except PlaywrightError as error:
            lines.append(f"# no snapshot ({error_text(error)})")
    return "\n".join(lines)


def safe_visible(frame: Frame, selector: str) -> list[Locator]:
    """The visible elements `selector` matches in the frame; none when it went away."""
    try:
        return visible_in(frame.locator(selector), None)
    except PlaywrightError:
        return []


def find_in_list(page: Page, element: Locator, label: str) -> Locator | None:
    """The option called `label` in the list the combo box `element` opened (find_option: its
    popup, else on screen; the region prefix counts), for a label that follows the label which
    opened the list. Looked at once; then, when the list has a filter box (filter_box), `label`
    (without its region prefix) is typed into it and the list is looked at for SETTLE_MS; then
    scrolled, a page at a time, LIST_SCROLL_PAGES at most (scroll_list). None when the list does
    not hold it: the label is looked for on screen then. Raises Ambiguous as find_option does."""
    found = find_option(page, element, label)
    if found is not None:
        return found
    try:
        tag = element.evaluate(TAG_TYPE_JS, timeout=1000)[0]
        box = filter_box(page, element, tag, open_list(page, element))
        if box is not None:
            box.fill(REGION_PREFIX.sub("", label), timeout=FIND_TIMEOUT_MS)
            page.wait_for_timeout(SETTLE_MS // 5)
    except PlaywrightError:     # the list closed or reloaded: look on screen
        return None
    found = in_time(page, lambda: find_option(page, element, label), SETTLE_MS)
    for _ in range(LIST_SCROLL_PAGES):
        if found is not None or not scroll_list(page, element):
            break
        page.wait_for_timeout(250)
        found = find_option(page, element, label)
    return found


def pick_option(page: Page, element: Locator, tag: str, value: str, ignore_case: bool = False,
                diagnose: Callable[[str], None] | None = None) -> str | None:
    """Open the combo box or drop-down button `element` and pick the option named `value`;
    'already set' when it shows `value` already (also the name with a region prefix: 'Sweden
    Central' for '(Europe) Sweden Central'). With `ignore_case`, names are compared regardless
    of case (a domain). The options load as the Portal answers, so they are looked for until
    FIND_TIMEOUT_MS has passed (find_option), and so is the field's text after the click, which
    the Portal may update late. When the open list holds one search box or text box, or the combo
    box is an editable input, `value` (without its region prefix) is typed into it before the
    options are looked at (filter_box). An option still missing when the time has passed is looked
    for in a list that scrolls, a page at a time, LIST_SCROLL_PAGES at most. Raises LookupError when
    no option has the name, or when the element does not show `value` by then; Ambiguous when
    several options have the name. When no option is found, `diagnose` is given the open list's
    accessibility tree (list_tree)."""
    def shows(text: str) -> bool:
        # The whole text, or one of its lines: a Region field shows the region on its first line
        # and more text under it (run 20261017-123546, 1.3.6).
        texts = [text.strip()] + [line.strip() for line in text.splitlines() if line.strip()]
        names = [n for t in texts for n in (t, REGION_PREFIX.sub("", t), REGION_PREFIX.sub("", GROUP_PREFIX.sub("", t)),
                                            TRAILING_REMARK.sub("", t))]
        return any(n == value or (ignore_case and n.casefold() == value.casefold()) for n in names)

    if shows(current_text(element, tag)):
        return "already set"
    click_target(element).click(timeout=FIND_TIMEOUT_MS)
    page.wait_for_timeout(SETTLE_MS // 2)
    name = re.compile("^" + literal_pattern(value) + "$", re.IGNORECASE) if ignore_case else value
    filtered = False

    def look() -> Locator | None:
        nonlocal filtered
        if not filtered:
            box = filter_box(page, element, tag, open_list(page, element))
            if box is not None:
                try:
                    box.fill(REGION_PREFIX.sub("", value), timeout=FIND_TIMEOUT_MS)
                    filtered = True
                    page.wait_for_timeout(SETTLE_MS // 5)
                except PlaywrightError:     # the list closed: try again with the next look
                    pass
        return find_option(page, element, name)

    deadline = time.monotonic() + FIND_TIMEOUT_MS / 1000
    option = look()
    while option is None and time.monotonic() < deadline:
        page.wait_for_timeout(250)
        option = look()
    for _ in range(LIST_SCROLL_PAGES):
        if option is not None or not scroll_list(page, element):
            break
        page.wait_for_timeout(250)
        option = find_option(page, element, name)
    if option is None:
        if diagnose is not None:
            diagnose(list_tree(page, element))
        raise LookupError(f"option '{value}' not found")
    option.click(timeout=FIND_TIMEOUT_MS)
    deadline = time.monotonic() + FIND_TIMEOUT_MS / 1000
    shown = current_text(element, tag)
    while not shows(shown) and time.monotonic() < deadline:
        page.wait_for_timeout(250)
        shown = current_text(element, tag)
    if not shows(shown):
        raise LookupError(f"option '{value}' was clicked, but the field shows '{shown}'")
    # A multi-select list (its options are check boxes) stays open for the next pick and covers the
    # field below it ('Virtual networks' above 'Subnets', 4.4.2): the click on that field timed out
    # (#745). A single-select list closes itself a moment after the click, so look again before Escape.
    page.wait_for_timeout(SETTLE_MS // 2)
    close_if_open(page, element)
    return None


def fill_parts(page: Page, container: Locator, value: str,
               diagnose: Callable[[str], None] | None = None) -> str | None:
    """Give `value` to a labelled container that is not a control itself (find_field). With one
    text box and nothing else, the text box gets the value. With one text box and one combo box
    and an '@' in the value (the Portal's user principal name: name, '@', domain), the combo box
    must show the part after the last '@', compared regardless of case (when it does not, the
    domain is picked from its options), and then the text box gets the part before it. With
    radios and no combo box (a radio group: a storage account's 'Performance', Standard or
    Premium; find_field takes the radiogroup when it, a <label> and a wrapper <div> share the
    name, 'Policy enforcement'), the radio the value names is selected (pick_radio: its whole
    name, else the part before its ':', else either without the value's remark), also when a
    text box is there (an 'Other' option's): the value names a radio, and nothing is typed.
    'already set' when every part held its value before. Raises LookupError for any other
    container, when the domain cannot be picked or when no radio is named so; Ambiguous when
    several options or radios are. With two text boxes and a value of two words, the first word
    goes into the first box and the rest into the second, each followed by Tab."""
    textboxes, comboboxes = parts_of(container, "textbox"), parts_of(container, "combobox")
    radios = parts_of(container, "radio")
    if radios and not comboboxes:
        return pick_radio(page, radios, value)
    if len(textboxes) == 1 and not comboboxes:
        return fill_field(page, textboxes[0], value, diagnose)
    if len(textboxes) == 1 and len(comboboxes) == 1 and not radios and "@" in value:
        local, domain = value.rsplit("@", 1)
        # A text box that cannot take the name is found out before the domain is picked: the combo box
        # is not changed on a form the run then reports as not filled (#213).
        box_tag = textboxes[0].evaluate(CONTROL_JS, timeout=FIND_TIMEOUT_MS)[0]
        if current_text(textboxes[0], box_tag) != local and is_read_only(textboxes[0]):
            raise ReadOnly("the field is read-only")
        try:
            tag = comboboxes[0].evaluate(CONTROL_JS, timeout=FIND_TIMEOUT_MS)[0]
            picked = pick_option(page, comboboxes[0], tag, domain, ignore_case=True, diagnose=diagnose)
        except Ambiguous:
            raise
        except LookupError as error:
            raise LookupError(f"the domain combo box: {error}") from error
        typed = fill_field(page, textboxes[0], local, diagnose)
        return "already set" if typed and picked else None
    if len(textboxes) == 2 and not radios and len(value.split(None, 1)) == 2:
        # A date and a time box, with a time zone combo box left as it is: a stored access policy's
        # 'Expiry time' (4.4.3, #745). The value is '12/24/2026 3:07:09 PM': the date, then the time.
        parts = value.split(None, 1)
        typed = [fill_field(page, box, part, diagnose) for box, part in zip(textboxes, parts)]
        for box in textboxes:
            box.press("Tab", timeout=FIND_TIMEOUT_MS)       # the Portal validates a box when it loses focus
        return "already set" if all(typed) else None
    raise LookupError(f"the labelled element is not a field: it holds {len(textboxes)} text box(es), "
                      f"{len(comboboxes)} combo box(es) and {len(radios)} radio(s)")


def radio_matches(names: list[str], value: str) -> list[int]:
    """The indexes of the radio names `value` names, each compared regardless of case and of
    surrounding whitespace: the names equal to the value; when none is, the names whose part
    before the first ':' is (the Portal's 'Standard: Recommended for most scenarios
    (general-purpose v2 account)' is 'Standard'); when none is either, the same two again with
    the value's remarks in parentheses removed (REMARK, as checkbox_state reads a value: 'None
    (NSG already on subnet)' names 'None'). Last, a name that is the value followed by a
    description starting with a capital letter (#657). The first rule that matches decides; []
    when none does."""
    def same(a: str, b: str) -> bool:
        return a.strip().casefold() == b.strip().casefold()

    values = [value]
    bare = " ".join(REMARK.sub(" ", value).split())
    if bare and not same(bare, value):
        values.append(bare)
    for wanted in values:
        for part in (lambda name: name, lambda name: name.split(":", 1)[0]):
            found = [index for index, name in enumerate(names) if same(part(name), wanted)]
            if found:
                return found
    # The React form names a radio after its description with no colon (#657): 'Standard
    # Recommended for most scenarios (general-purpose v2 account)'.
    for wanted in values:
        if wanted.strip():
            # A description in parentheses names the option as well ('Standard (Distribute
            # traffic to backend resources)', the load balancer's SKU in Step 2.3.8).
            described = re.compile("(?i:" + re.escape(wanted.strip()) + r")(?:\s+[A-Z]|\s*\()")
            found = [index for index, name in enumerate(names) if described.match(name.strip())]
            if found:
                return found
    return []


def select_radio(page: Page, radio: Locator) -> str | None:
    """Select `radio` as a check box is ticked (set_check_state), so an intercepted click goes
    through its label once; 'already set' when it was selected before, read with is_checked(),
    which also reads aria-checked."""
    if radio.is_checked(timeout=FIND_TIMEOUT_MS):
        return "already set"
    set_check_state(page, radio, True)
    page.wait_for_timeout(SETTLE_MS // 2)
    return None


def pick_radio(page: Page, radios: list[Locator], value: str) -> str | None:
    """Select, of a radio group's `radios`, the one `value` names (radio_matches) by its
    accessible name (accessible_name: its <label for>, aria-label or text, as the browser
    computes it), with select_radio. fill_parts finds the radios by role (get_by_role('radio')),
    which covers both shapes a Portal radio group takes: Fluent UI's ChoiceGroup (a
    [role=radiogroup] holding <input type=radio> elements, each named by its <label for>) and
    [role=radio] elements carrying aria-checked. 'already set' when it was selected before.
    Raises LookupError listing every radio's name when the value names none, so the summary
    shows the name the guide should use; Ambiguous when it names several by the rule that
    matched."""
    names = [accessible_name(radio) for radio in radios]
    found = radio_matches(names, value)
    if not found:
        options = ", ".join(f"'{name}'" for name in names)
        raise LookupError(f"no radio is named '{value.strip()}'; the options are {options}")
    if len(found) > 1:
        raise Ambiguous(f"{len(found)} radios match '{value.strip()}'")
    return select_radio(page, radios[found[0]])


def label_of(element: Locator) -> Locator:
    """The one label to click for a check box or radio: the closest <label> around it, or the
    <label for=its id> anywhere in its document. It must be the only one on screen, belong to
    this input (label.control) and hold no link, which a click could follow. Raises LookupError
    saying which of these failed."""
    paths = ["ancestor::label[1]"]
    element_id = element.get_attribute("id", timeout=1000) or ""
    if element_id and "'" not in element_id:
        paths.append(f"ancestor::*[last()]//label[@for='{element_id}']")
    labels = visible_in(element.locator("xpath=" + " | ".join(paths)), None)
    if not labels:
        raise LookupError("it has no label to click")
    if len(labels) > 1:
        raise LookupError(f"it has {len(labels)} labels on screen, not one")
    handle = element.element_handle(timeout=1000)
    try:
        belongs, has_link = labels[0].evaluate(LABEL_CHECK_JS, handle, timeout=1000)
    finally:
        handle.dispose()
    if not belongs:
        raise LookupError("its label belongs to another control")
    if has_link:
        raise LookupError("its label holds a link, which a click could follow")
    return labels[0]


def set_check_state(page: Page, element: Locator, checked: bool) -> None:
    """Tick or clear the check box, radio or switch `element`. Fluent UI draws the tick mark
    over the input ('ms-Checkbox-checkmark' inside its label), so set_checked() can time out on
    an intercepted click. Then the state is read for LATE_CLICK_MS, in case the click went
    through late, and only if it is still wrong is the input's label (label_of) clicked once,
    which toggles it as a person's click does. Either way the state is then read until
    CHECK_TIMEOUT_MS has passed, so a set_checked() that returned without changing it is caught
    too (#296). The label is never clicked twice: a second click would toggle it back. Raises
    LookupError when the state cannot be set, PlaywrightError for any other failure."""
    wanted, other = ("checked", "unchecked") if checked else ("unchecked", "checked")
    try:
        element.set_checked(checked, timeout=CHECK_TIMEOUT_MS)
    except PlaywrightError as error:
        reason = str(error)
        if "intercepts pointer events" not in reason and "timeout" not in reason.lower():
            raise
    else:
        if not state_within(page, element, checked, CHECK_TIMEOUT_MS):
            raise LookupError(f"it was set to {wanted}, but it is still {other}")
        return
    if state_within(page, element, checked, LATE_CLICK_MS):     # the click went through late
        return
    try:
        label = label_of(element)
    except LookupError as error:
        raise LookupError(f"the click to make it {wanted} was intercepted ({reason.splitlines()[0]}), "
                          f"and {error}") from None
    label.click(timeout=FIND_TIMEOUT_MS)
    if not state_within(page, element, checked, CHECK_TIMEOUT_MS):
        raise LookupError(f"its label was clicked to make it {wanted}, but it is still {other}")


def state_within(page: Page, element: Locator, checked: bool, ms: int, kind: str = "check") -> bool:
    """Whether the toggle (toggle_state) shows `checked` within `ms`, read every 250 ms."""
    deadline = time.monotonic() + ms / 1000
    while toggle_state(element, kind) != checked:
        if time.monotonic() >= deadline:
            return False
        page.wait_for_timeout(250)
    return True


def toggle_kind(element: Locator) -> tuple[str | None, str, str]:
    """(what the element is as a toggle, its role attribute, its tag): 'radio' for a radio (role
    radio, or an <input type=radio> without a role), 'check' for a check box or switch (role
    checkbox or switch, or an <input type=checkbox>, or one of type radio with another role),
    'option' for an entry of a multi-select list (role option, treeitem, menuitemcheckbox or
    menuitemradio) that carries aria-selected or aria-checked, whose state is that attribute
    (toggle_state), and 'check' for such an entry without one that holds exactly one check box,
    which option_box finds and set_state sets; None for any other element (#296)."""
    role = element.get_attribute("role", timeout=FIND_TIMEOUT_MS) or ""
    tag, input_type = element.evaluate(TAG_TYPE_JS)
    if role in OPTION_ROLES:
        if option_state(element) is not None:
            return "option", role, tag
        if option_box(element) is not None:
            return "check", role, tag
    if role == "radio" or (not role and tag == "input" and input_type == "radio"):
        return "radio", role, tag
    if role in ("checkbox", "switch") or (tag == "input" and input_type in ("checkbox", "radio")):
        return "check", role, tag
    return None, role, tag


def option_state(element: Locator) -> str | None:
    """The 'true' or 'false' that an option carries as aria-selected or aria-checked, else None."""
    for name in ("aria-selected", "aria-checked"):
        value = (element.get_attribute(name, timeout=FIND_TIMEOUT_MS) or "").lower()
        if value in ("true", "false"):
            return value
    return None


def option_box(element: Locator) -> Locator | None:
    """The one check box inside the option `element`, None when it holds none or several."""
    boxes = element.get_by_role("checkbox")
    return boxes.nth(0) if boxes.count() == 1 else None


def toggle_state(element: Locator, kind: str) -> bool:
    """Whether the toggle `element` of `kind` (toggle_kind) is checked: is_checked() for a check
    box, switch or radio, aria-selected or aria-checked for an 'option'."""
    if kind == "option":
        return option_state(element) == "true"
    return element.is_checked(timeout=FIND_TIMEOUT_MS)


def set_state(page: Page, element: Locator, checked: bool, kind: str) -> str | None:
    """Put the toggle `element` of `kind` (toggle_kind) in the state `checked`: 'already set',
    and no click, when it is in it already; otherwise tick or clear it (set_check_state, which
    reads the state back) and let the form settle. A radio is selected (select_radio);
    'unchecked' leaves one not selected as it is and raises LookupError for a selected one, as a
    radio is cleared only by selecting another. Used for a field's state (fill_field) and for a
    label the guide gives a state ('Check **X**', #296). An 'option' of a list is clicked once when
    its state differs, then read for CHECK_TIMEOUT_MS: LookupError when it did not change."""
    if kind == "option":
        if toggle_state(element, kind) == checked:
            return "already set"
        element.click(timeout=FIND_TIMEOUT_MS)
        if not state_within(page, element, checked, CHECK_TIMEOUT_MS, kind):
            wanted, other = ("checked", "unchecked") if checked else ("unchecked", "checked")
            raise LookupError(f"it was clicked to make it {wanted}, but it is still {other}")
        page.wait_for_timeout(SETTLE_MS // 2)
        return None
    if kind == "radio":
        if checked:
            return select_radio(page, element)
        if element.is_checked(timeout=FIND_TIMEOUT_MS):
            raise LookupError("a radio cannot be cleared; pick another option")
        return "already set"
    if toggle_state(element, kind) == checked:
        return "already set"
    set_check_state(page, element, checked)
    page.wait_for_timeout(SETTLE_MS // 2)
    return None


# Marks the check boxes and options in the list that holds the element: its closest listbox, menu,
# tree, group or dialog, else its parent. [attr=token]; answers how many it marked.
LIST_CONTROLS_JS = (
    "(e, [attr, token]) => { "
    "const box = e.closest('[role=listbox],[role=menu],[role=tree],[role=group],[role=radiogroup],[role=dialog]') "
    "|| e.parentElement; let n = 0; "
    "for (const c of box.querySelectorAll('[role=checkbox],[role=option],[role=menuitemcheckbox],input[type=checkbox]')) "
    "{ c.setAttribute(attr, token); n++; } return n; }")
# A grid's selectors ('Select row dev-assets', 'Select all rows'), no option of any list.
GRID_SELECTOR = re.compile(r"^Select (?:all|row)\b", re.IGNORECASE)


def ticked_others(page: Page, wanted: list[str]) -> list[str]:
    """The names of the visible check boxes and options in the list that holds the option `wanted`[0]
    (LIST_CONTROLS_JS), not the whole page, that are ticked and are none of `wanted`: what 'Select
    **Read** and **List** only' forbids (#745). A grid's row selectors (GRID_SELECTOR) and an
    element whose state cannot be read are not counted."""
    token = str(next(NEXT_CONTROL_TOKENS))
    for role in CHECK_ROLES:
        for element in visible_across_frames(page, lambda f, role=role: f.get_by_role(role, name=wanted[0], exact=True)):
            try:
                element.evaluate(LIST_CONTROLS_JS, [NEXT_CONTROL_ATTR, token], timeout=1000)
            except PlaywrightError:
                continue
    others: list[str] = []
    for element in visible_across_frames(page, lambda f: f.locator(f'[{NEXT_CONTROL_ATTR}="{token}"]')):
        try:
            name = (element.get_attribute("aria-label", timeout=1000)
                    or " ".join(element.inner_text(timeout=1000).split()))
            kind, role, _ = toggle_kind(element)
            if kind == "check" and role in OPTION_ROLES:
                element = option_box(element)        # an option holding one check box
            if (name and not GRID_SELECTOR.match(name) and name.lower() not in {w.lower() for w in wanted}
                    and kind and toggle_state(element, kind)):
                others.append(name)
        except PlaywrightError:
            continue
    return others


def fill_field(page: Page, element: Locator, value: str,
               diagnose: Callable[[str], None] | None = None) -> str | None:
    """Give the field `value`: tick or clear a checkbox, select a radio, pick an option, or type;
    a labelled container that is not a control itself is filled through its parts (fill_parts).
    A radio (found by its own name, or picked by the person) is selected when the value names it
    (radio_matches) or states 'checked'; a value stating 'unchecked' leaves one not selected as
    it is and is refused for a selected one, as a radio is only cleared by selecting another.
    Returns 'already set' when the field held the value before, and does nothing then. Raises
    LookupError when the value cannot be applied (not a checkbox state, no such option; `diagnose`
    then gets the open list's tree, pick_option)."""
    if not is_control(element):
        return fill_parts(page, element, value, diagnose)
    kind, role, tag = toggle_kind(element)
    if kind == "radio":
        name = accessible_name(element)
        checked = True if radio_matches([name], value) else checkbox_state(value)
        if checked is None:
            raise LookupError(f"'{value}' is neither a checkbox state nor this radio's name, '{name}'")
        return set_state(page, element, checked, kind)
    if kind == "check":
        checked = checkbox_state(value)
        if checked is None:
            raise LookupError(f"'{value}' is not a checkbox state")
        return set_state(page, element, checked, kind)
    if tag == "select":
        selected = element.evaluate("e => e.selectedIndex >= 0 ? e.options[e.selectedIndex].text.trim() : ''")
        if selected == value:
            return "already set"
        element.select_option(value, timeout=FIND_TIMEOUT_MS)   # an option whose value or label is `value`
    elif role in ("combobox", "button") or tag == "button":
        if pick_option(page, element, tag, value, diagnose=diagnose):
            return "already set"
    else:
        if current_text(element, tag) == value:
            return "already set"
        if is_read_only(element):
            raise ReadOnly("the field is read-only")
        element.fill(value, timeout=FIND_TIMEOUT_MS)
        element.blur(timeout=FIND_TIMEOUT_MS)   # some boxes take a value only when left (#733, Instance count)
    page.wait_for_timeout(SETTLE_MS // 2)
    return None


def fill_tag(page: Page, name: str, value: str) -> str | None:
    """The Portal's Tags grid lists the tags a resource has as rows of plain cells, name, ':' and
    value ('row "CostCenter : MSDN"'), and ends with an empty row whose combo boxes are named
    'Name' and 'Value'; typing into it adds the next empty row (run 20261017-123546). A tag the
    grid lists already (its name case aside, as Azure compares tag names) is not typed again: with
    the value, ALREADY_SET is returned; with another value, LookupError, as no run has seen how
    the Portal edits a listed value. Lab 1.2's Bicep path creates the resource groups with Lab
    1.3's tags, so a replay finds them, and a second row of the same name would only keep 'Apply'
    greyed out. Otherwise the last row's combo boxes (or inputs labelled so) are filled."""
    def boxes(frame: Frame, label: str):
        found = frame.get_by_role("combobox", name=label, exact=True)
        return found if found.count() else frame.get_by_label(label, exact=True)

    for frame in all_frames(page):
        try:
            names, values = boxes(frame, "Name"), boxes(frame, "Value")
            grid = names.count() > 0 and values.count() > 0
            listed = listed_tags(frame) if grid else {}
        except PlaywrightError:     # the frame went away: look in the others
            continue
        if grid:
            if name.casefold() in listed:
                shown = listed[name.casefold()]
                if shown == value:
                    return ALREADY_SET
                raise LookupError(f"tag '{name}' is listed with the value '{shown}', not '{value}'")
            # The row is taken by its place before typing: the Portal adds the next empty row as
            # soon as a name is typed, and '.last' would then be that new row (run 20261017-123546,
            # 1.3.6: 'Test' went into the row after 'Environment').
            row = min(names.count(), values.count()) - 1
            names.nth(row).fill(name, timeout=FIND_TIMEOUT_MS)
            page.wait_for_timeout(SETTLE_MS // 2)
            # Typing also turns the row edited before into plain cells (Create action group, run
            # 20261208-124832, 1.3.7), so the row is found again by the name it now holds.
            names, values = boxes(frame, "Name"), boxes(frame, "Value")
            row = next((i for i in reversed(range(min(names.count(), values.count())))
                        if names.nth(i).input_value(timeout=FIND_TIMEOUT_MS) == name), row)
            values.nth(row).fill(value, timeout=FIND_TIMEOUT_MS)
            page.wait_for_timeout(SETTLE_MS // 2)
            return None
        try:
            rows = unnamed_tag_rows(frame)
            if rows:
                return fill_unnamed_tag(page, frame, rows, name, value)
        except PlaywrightError:
            continue
    raise LookupError("Tags grid not found (no inputs named 'Name' and 'Value')")


def unnamed_tag_rows(frame: Frame) -> list[tuple[Locator, Locator]]:
    """The (name, value) text boxes of a Tags grid whose inputs carry no accessible name: the
    Bastion form's Tags tab shows 'Name', 'Value' and 'Resource' as plain text over rows of an
    unnamed text box, another and a combo box (2.2.10, #703). The visible text boxes without a
    name, taken two by two; [] when there are none or an odd number."""
    boxes = [box for box in frame.get_by_role("textbox").all() if accessible_name(box) == ""]
    return list(zip(boxes[::2], boxes[1::2])) if len(boxes) >= 2 and len(boxes) % 2 == 0 else []


def fill_unnamed_tag(page: Page, frame: Frame, rows: list[tuple[Locator, Locator]], name: str, value: str) -> str | None:
    """fill_tag for the grid of unnamed text boxes (unnamed_tag_rows): a tag a row holds already is
    not typed again (the value the same: ALREADY_SET; another: LookupError), otherwise the last
    row, which must be empty, gets the name and then the value. The row is found again by the
    name it holds once typing has added the next one."""
    for box, other in rows:
        if box.input_value(timeout=FIND_TIMEOUT_MS).casefold() == name.casefold():
            shown = other.input_value(timeout=FIND_TIMEOUT_MS)
            if shown == value:
                return ALREADY_SET
            raise LookupError(f"tag '{name}' is listed with the value '{shown}', not '{value}'")
    names, values = rows[-1]
    if names.input_value(timeout=FIND_TIMEOUT_MS):
        raise LookupError("Tags grid has no empty row to type into")
    names.fill(name, timeout=FIND_TIMEOUT_MS)
    page.wait_for_timeout(SETTLE_MS // 2)
    rows = unnamed_tag_rows(frame) or rows
    values = next((other for box, other in reversed(rows) if box.input_value(timeout=FIND_TIMEOUT_MS) == name), values)
    values.fill(value, timeout=FIND_TIMEOUT_MS)
    page.wait_for_timeout(SETTLE_MS // 2)
    return None


def listed_tags(frame: Frame) -> dict[str, str]:
    """The tags the Tags grid lists in `frame` (fill_tag): {name, case-folded: value} from every
    row of three or more cells whose second cell reads ':' and whose first holds no control."""
    tags: dict[str, str] = {}
    for row in frame.get_by_role("row").all():
        cells = row.get_by_role("gridcell")
        if cells.count() < 3 or cells.nth(1).inner_text(timeout=1000).strip() != ":":
            continue
        if cells.nth(0).locator("input, [role=combobox], [role=textbox]").count():
            continue        # the empty row to type into
        tags[cells.nth(0).inner_text(timeout=1000).strip().casefold()] = cells.nth(2).inner_text(timeout=1000).strip()
    return tags


# --- signing in and the guards -------------------------------------------------------------

def wait_for_sign_in(page: Page, tenant_id: str, say: Callable[[str], None] = print) -> None:
    """Signed in = the Microsoft Entra ID overview shows its 'Tenant ID' field. No timeout:
    multi-factor authentication takes as long as it takes, and nobody is served by a run that
    gives up. If the Portal lands elsewhere after sign-in (the home page), it is sent back to the
    overview, at most every 10 seconds so a sign-in in progress is not interrupted."""
    say("Sign in to the Portal in the browser window. Waiting (no timeout) for the "
        "Microsoft Entra ID overview to show the Tenant ID...")
    overview = f"{PORTAL}/#@{tenant_id}{ENTRA_OVERVIEW}"
    last_goto = last_note = time.monotonic()
    while True:
        on_portal = page.url.startswith(PORTAL) and "#" in page.url
        if on_portal and visible_across_frames(page, lambda f: f.get_by_text("Tenant ID", exact=True)):
            return
        if on_portal and "ActiveDirectoryMenuBlade" not in page.url and time.monotonic() - last_goto > 10:
            page.goto(overview, wait_until="domcontentloaded")
            last_goto = time.monotonic()
        if time.monotonic() - last_note >= 60:
            say("Still waiting for sign-in; press Ctrl+C if the browser shows an error.")
            last_note = time.monotonic()
        page.wait_for_timeout(2000)


def guard_language(page: Page) -> str | None:
    lang = page.evaluate("document.documentElement.lang || ''")
    if not lang.lower().startswith("en"):
        return f"Portal language is '{lang or 'unset'}', not English. Set the account's Portal language to English and re-run."
    return None


TREE_VALUE = re.compile(r'^\s*-\s+(?:text|textbox(?:\s+"[^"]*")?(?:\s+\[[^\]]*\])*):\s*(?P<value>.+)$')


def tree_text(snapshot: str) -> str:
    """The text and text box values of an accessibility snapshot, in lower case, one per line.
    Nothing else: a link's '/url' line can carry the '#@<tenant>' pin of any tenant, and a
    name is not what the page says the tenant is."""
    values = []
    for line in snapshot.splitlines():
        m = TREE_VALUE.match(line)
        if m:
            values.append(m.group("value").strip().strip('"'))
    return "\n".join(values).lower()


def guard_tenant(page: Page, tenant_domain: str, tenant_id: str) -> str | None:
    """The Entra overview open since sign-in shows the directory's tenant id; it must be the
    expected one. Only the id counts: the domain is no proof, because the signed-in account's
    address in the Portal header carries its home domain while another directory is shown.
    `tenant_domain` only names the tenant in the message. The id may sit in a read-only text box,
    which plain text search misses, so the text and text box values of every frame's
    accessibility tree are read as well."""
    deadline = time.monotonic() + 10
    while True:
        if text_on_screen(page, tenant_id):
            return None
        tree = ""
        for frame in all_frames(page):
            try:
                tree += tree_text(frame.locator("body").aria_snapshot(timeout=2000)) + "\n"
            except PlaywrightError:
                continue
        if tenant_id.lower() in tree:
            return None
        if time.monotonic() >= deadline:
            return (f"The Microsoft Entra ID overview does not show tenant ID {tenant_id} "
                    f"(expected directory {tenant_domain}). Switch directory and re-run.")
        page.wait_for_timeout(1000)


def open_portal(pw, args: argparse.Namespace, recording: dict) -> tuple[Browser, Page]:
    width, height = recording.get("viewport", [1440, 900])
    browser = pw.chromium.launch(headless=False)
    try:
        context_kwargs = {"viewport": {"width": width, "height": height}, "device_scale_factor": 1,
                          "locale": "en-US"}
        if args.auth_state.is_file():
            context_kwargs["storage_state"] = str(args.auth_state)
        context = browser.new_context(**context_kwargs)
        page = context.new_page()
        page.goto(f"{PORTAL}/#@{args.tenant_id}{ENTRA_OVERVIEW}", wait_until="domcontentloaded")
        wait_for_sign_in(page, args.tenant_id)
        for guard in (lambda: guard_language(page),
                      lambda: guard_tenant(page, args.tenant_domain, args.tenant_id)):
            failure = guard()
            if failure:
                raise SystemExit(f"GUARD FAILED: {failure}")
        # Saved only now: a session in the wrong tenant or language must not be reused next time.
        context.storage_state(path=str(args.auth_state))
    except BaseException:
        try:
            browser.close()
        except PlaywrightError:
            pass
        raise
    return browser, page


# Exit codes above the 250 cap of finish(), which Invoke-GuideDrift.ps1 reads as "not a count".
NOT_STARTED = 254   # a precondition, a guard or the state stopped the run before the first step
ABORTED = 255       # interrupted (Ctrl+C), stopped at the person's request ('q') or crashed mid-run;
                    # the state is kept for -Resume, so the entry point must not clean up


class StateError(Exception):
    """The state file cannot be resumed from. main() reports it before the browser opens."""


def load_state(path: Path, lab: str) -> dict:
    """The state of an earlier, unfinished run of `lab`, for -Resume."""
    if not path.is_file():
        raise StateError(f"There is no state to resume from at {path}")
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise StateError(f"The state at {path} cannot be read ({error})") from error
    if not isinstance(state, dict) or not isinstance(state.get("completed"), list):
        raise StateError(f"The state at {path} is not a guide drift state")
    if state.get("lab") != lab:
        raise StateError(f"The state at {path} belongs to lab {state.get('lab')}, not {lab}")
    if state.get("finished"):
        raise StateError(f"The run in {path} finished; there is nothing to resume")
    return state


def start_point(portal_ids: list[str], state: dict, from_step: str | None, resume: bool) -> tuple[int, bool]:
    """(index into portal_ids where the run starts, whether that step was in flight when the last
    run stopped). Raises ValueError when there is nowhere to start."""
    if from_step is not None:
        if from_step not in portal_ids:
            raise ValueError(f"--from-step {from_step} is not a portal step of this lab "
                             f"({', '.join(portal_ids)})")
        return portal_ids.index(from_step), False
    if not resume:
        return 0, False
    in_flight = state.get("inFlight")
    if in_flight is not None:
        if in_flight not in portal_ids:
            raise ValueError(f"The step in flight, {in_flight}, is not a portal step of this lab")
        return portal_ids.index(in_flight), True
    for index, step_id in enumerate(portal_ids):
        if step_id not in state["completed"]:
            return index, False
    raise ValueError("Every step in the state is completed; there is nothing to resume")


class Runner:
    # A letter means the same in both prompts: 's' skips one step and the run goes on.
    FAILURE_PROMPT = (
        "  c  I did it by hand: mark the step done and continue\n"
        "  s  skip this step and continue with the next step (you give the reason)\n"
        "  e  end the lab: skip the rest of the lab and finish (the entry point then cleans up)\n"
        "  q  stop here and keep the state for -Resume (no clean-up)\n> "
    )
    REASON_PROMPT = "Why is the step skipped? (goes into the summary)\n> "
    # The browser of a resumed run is new, on the Microsoft Entra ID overview: whatever the answer,
    # the Portal is brought to the view the next step starts from before it runs (#206).
    RESUME_PROMPT = (
        "  y  it finished: mark it done, then bring the Portal to the view it ended on\n"
        "  n  it did not: bring the Portal to the view the step before it ended on, then redo it\n"
        "  s  skip it and continue with the next step\n> "
    )

    def __init__(self, page: Page, steps: dict, recording: dict, args: argparse.Namespace,
                 ask: Callable[[str], str] = input, state: dict | None = None) -> None:
        self.page = page
        self.steps = steps
        self.recording = recording
        self.args = args
        self.ask = ask
        if args.resume and state and state.get("runId"):
            # A resumed run is the same run: its folder, its results and one summary for both parts.
            args.run_id = state["runId"]
        self.run_dir = args.log_dir / args.run_id
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.results_path = self.run_dir / "results.jsonl"
        # The person picks a candidate by its number, so the list is shown scrubbed (#212): the
        # console is pasted too, and a candidate may carry an id or another directory's address.
        # A field's value is the one the runner types, scrubbed with the rest (#210).
        self.deciders = [ReplayDecider(recording),
                         HumanDecider(ask=lambda text: self.ask(text),
                                      say=lambda text: print(scrub(text, self.redactor, self.secrets, whole=True)),
                                      value_to_type=lambda step, item: prompt_value(self.recording, step, item))]
        self.redactor = Redactor(args.tenant_domain, args.tenant_id, env_secrets(recording),
                                 getattr(args, "tenant_name", ""), getattr(args, "subscription_name", ""),
                                 account_display_name())
        # What the runner types into a password or secret field, never written to a run log (#212).
        self.secrets = typed_secrets(recording, steps)
        self.records: list[dict] = self.earlier_results() if args.resume else []
        self.first_failure: str | None = None   # the step every later step is skipped because of
        self.expanded = False                   # whether the current item opened the menu groups
        self.overflow_opened = False            # whether the current item opened a toolbar's overflow
        self.expand_tries = 0                   # clicks of 'Expand all headers' for the current item
        self.filtered: set[str] = set()         # labels the current item typed into a list's filter
        self.reloaded = False                   # whether the current item reloaded the page (#614)
        self.refreshes: list[float] = []        # when the current item clicked Refresh (#677)
        self.listed_before: dict[tuple[str, int], bool] = {}    # (step, lead line) -> the resource was listed (#745)
        self.step_changed = False               # whether the current step set a value a reload would lose
        # The blade the current step started on, to record once its first item went through; None
        # when there is none to record (one is recorded already, or the view has none), and after
        # the first item (#207).
        self.start_seen: str | None = None
        self.first_item = False         # the current item is the step's first (find_form)
        self.start_accounted = False    # check_start reported or excused the step's start
        # Steps whose start is not the guide's doing, with the reason (check_start): the first
        # step after a resume, the first after a step the recording skips or the person skipped
        # with 's'. The latter two are in `unrecorded` too: their blade is not recorded either.
        self.excused: dict[str, str] = {}
        self.unrecorded: set[str] = set()
        # The longest a lookup waits for a deployment still running, and the deployments' failures
        # this run has reported, which are not reported again (#328).
        self.deployment_minutes: int = getattr(args, "deployment_timeout_minutes", DEPLOYMENT_TIMEOUT_MIN)
        self.reported_failures: set[str] = set()
        # Display names a recorded view or result text must not hold (#320): the signed-in
        # account's, and the list entries seen on screen during the run.
        self.names: list[str] = list(getattr(args, "account_name", None) or [])
        self.named: EntryNames | None = None
        # The current label was looked up past a failure already reported (wait_for_deployment): the
        # person's answer is used in this run only, never written to the recording (#328).
        self.failure_on_screen = False
        # The control that opened a list for the current item (a label of an action or navigation
        # item that opens one), and whether a later label was looked up in it; reset per item (#342).
        self.open_list: Locator | None = None
        self.menu_opened = False       # the item's last click opened a menu (opens_a_menu): later labels are its entries
        self.list_consulted = False
        self.field_frame: str | None = None     # the frame the last field was filled in (one_field, #730)
        # The control whose list an item left open for the next one to pick from, kept for the
        # rest of the step so each following pick opens it again (#714); reset per step.
        self.listed: Locator | None = None

    def earlier_results(self) -> list[dict]:
        """The records the stopped parts of this run wrote, scrubbed as write() scrubs them: that
        changes nothing in a record written so, and cleans one a run wrote before #212 for the
        summary (results.jsonl keeps it as it is). A line that is not valid JSON (the last one,
        cut short by a crash, or any other) is skipped. So is a line that is JSON but no record
        of a step (not an object, a step id that is not a string, or a field of RECORD_FIELDS
        missing, which finish() and the prompts read), with a warning that gives its number,
        never its content (it was never scrubbed). Of a step redone in an earlier part only
        what comes after its last REDO marker is kept (drop_attempt, #222), and the markers
        themselves are left out; a file written before #222 has none, and every record in it
        counts, as it did."""
        if not self.results_path.is_file():
            return []
        lines = []
        for number, line in enumerate(self.results_path.read_text(encoding="utf-8").splitlines(), start=1):
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if (not isinstance(record, dict) or not isinstance(record.get("step"), str)
                    or any(field not in record for field in RECORD_FIELDS)):
                print(f"results.jsonl line {number}: no record of a step; skipped.")
                continue
            lines.append(record)
        redone = {r["step"]: i for i, r in enumerate(lines) if r.get("kind") == REDO}
        return [self.scrubbed(r) for i, r in enumerate(lines)
                if r.get("kind") != REDO and i > redone.get(r["step"], -1)]

    def prompt(self, text: str) -> str | None:
        """One line from the person, stripped; None when input is closed."""
        try:
            return self.ask(text).strip()
        except EOFError:
            return None

    # -- recording -------------------------------------------------------------------------

    def step_entry(self, step: dict) -> dict:
        entry = self.recording["steps"].setdefault(step["id"], {})
        entry.setdefault("valueOverrides", {})
        entry.setdefault("viewUrl", None)
        entry.setdefault("result", None)
        entry.setdefault("labels", {})
        return entry

    def save_recording(self) -> None:
        write_json(self.args.recording, self.recording)

    def recordable(self, text: str) -> bool:
        """Whether the recording, which is public, can keep `text` (#212, #315): scrubbing it changes
        nothing the Redactor does not. Tenant data becomes tokens that restore() gives back, but an
        id, an address outside the tenant or a secret would be kept as '<id>', '<email>' or
        '[secret]', which is never on screen, and kept as it is it would be published."""
        return scrub(text, self.redactor, self.secrets) == self.redactor.redact(text)

    def learn_names(self) -> None:
        """Add the list entries on screen to the names the recording must not hold (#320)."""
        try:
            seen = entry_names_on_screen(self.page)
        except PlaywrightError:
            return
        known = set(self.names)
        fresh = [name for name in dict.fromkeys(seen) if name not in known]
        if fresh or self.named is None:
            self.names += fresh
            self.named = EntryNames(self.names)

    def holds_name(self, text: str | None) -> bool:
        """Whether `text` holds, as whole words, a display name this run has seen (#320): a
        directory object's, or the signed-in account's. Looks at the screen first, so a name
        shown right now counts before the run has moved on."""
        return self.held_words(text) is not None

    def held_words(self, text: str | None) -> tuple[str, ...] | None:
        """The words of `text` that make up the seen display name it holds (holds_name), or None."""
        if not text:
            return None
        self.learn_names()
        return self.named.held_words(text)

    def remember(self, step: dict, item: dict, label: str, entry: dict | None) -> None:
        if entry is not None:
            self.step_entry(step)["labels"][label_key(step, item, label)] = entry
            self.save_recording()

    def recorded(self, step: dict, item: dict, label: str) -> bool:
        return label_key(step, item, label) in self.recording["steps"].get(step["id"], {}).get("labels", {})

    # -- one label -------------------------------------------------------------------------

    def same_after_restore(self, candidates: list[Candidate], label: str) -> Candidate | None:
        """The one candidate that is the label once tokens are restored, ignoring case: the
        guide's '[yourtenant]' and the screen's 'Contoso' are the same thing, and the deciders,
        which compare redacted names, would report it as drift. Only names with a token count;
        a plain difference in case is still for the deciders to judge."""
        wanted = self.redactor.restore(label)
        matches = [c for c in candidates
                   if (self.redactor.restore(c.name) != c.name or wanted != label)
                   and self.redactor.restore(c.name).casefold() == wanted.casefold()]
        return matches[0] if len(matches) == 1 and matches[0].count == 1 else None

    def looking_for(self, label: str, kind: str, within: str | None = None,
                    section: str | None = None, row: str | None = None,
                    tab: bool = False, near: str | None = None,
                    role: str | None = None) -> Callable[[], Locator | None]:
        """One look for `label` (find_exact), for in_time to repeat. For a navigation or action
        item, once looks have found nothing for SETTLE_MS, the blade menu's collapsed groups are
        opened (expand_menu_groups) and the looks go on to the same deadline, so a label that
        only an open group shows costs a moment, not the whole FIND_TIMEOUT_MS. A decorated name
        (find_decorated, #244) counts only from SETTLE_MS on as well: a blade still rendering may
        show the plain one a moment later, and the plain one wins. A label that holds a Redactor
        token ('[yoursubscription]', the guide's placeholder) is looked up by the name the token
        stands for (redactor.restore, the name matcher() matches), so the run's own subscription
        link is a match. A control that only an older blade shows (in_older_blade) is not taken
        in the first BLADE_HOLD_MS: the newest blade may not have rendered its own yet. `row`: the
        list row the label's control is in (row_of, find_exact); `tab`: the label is a tab (find_exact);
        `near`: the text the control is next to (next_to_of, find_exact);
        `role`: the role word after the label (role_of, find_exact)."""
        started = time.monotonic()
        label = self.redactor.restore(label)

        def look() -> Locator | None:
            settled = time.monotonic() - started >= SETTLE_MS / 1000
            element = find_exact(self.page, label, field=(kind == "field"), decorated=settled, within=within,
                                 section=section, prefer_frame=self.field_frame,
                                 **({"row": row} if row else {}), **({"tab": True} if tab else {}),
                                 **({"near": near} if near else {}), **({"role": role} if role else {}))
            if (element is not None and kind in ("navigation", "action")
                    and time.monotonic() - started < BLADE_HOLD_MS / 1000 and in_older_blade(self.page, element)):
                return None
            if element is None and kind in ("navigation", "action") and settled:
                self.expand_menu_groups(label)
                self.open_overflow(label)
                if kind == "action":
                    self.filter_open_list(label)
                self.refresh_again(label)
            return element
        return look

    def refresh_again(self, label: str) -> None:
        """Click Refresh again, at most REFRESH_TRIES times REFRESH_EVERY_S apart, while the label the
        current item names after its Refresh is missing: the Portal lists a resource created a
        moment ago only a few seconds later (run 20261208-143037, 1.3.6's rg-test-with-tag, #677)."""
        if not self.refreshes or len(self.refreshes) >= REFRESH_TRIES:
            return
        if time.monotonic() - self.refreshes[-1] < REFRESH_EVERY_S:
            return
        self.refreshes.append(time.monotonic())
        button = find_exact(self.page, REFRESH)
        if button is not None:
            try:
                button.click(timeout=FIND_TIMEOUT_MS)
                print(f"Clicked '{REFRESH}' again to look for '{self.redactor.redact(label)}'.")
            except PlaywrightError:
                pass

    def filter_open_list(self, label: str) -> None:
        """Type `label` into the filter box of an open list, once per label and item: the Portal's
        region list renders only some of its options (run 20261207-180328: 'Sweden Central' was not
        on screen until the list was filtered). Only when exactly one searchbox named LIST_FILTER
        is visible while exactly one combo box is expanded (an open drop-down, not a grid's filter);
        a label counts as filtered only once it was typed, so a box that renders late is still used.
        The looks go on to the same deadline."""
        if label in self.filtered:
            return
        try:
            if unique_visible(self.page, lambda f: f.get_by_role("combobox", expanded=True)) is None:
                return
            box = (unique_visible(self.page, lambda f: f.get_by_role("searchbox", name=LIST_FILTER, exact=True))
                   or unique_visible(self.page, lambda f: f.get_by_role("textbox", name=LIST_FILTER_ITEMS)))
            if box is not None:
                box.fill(label, timeout=FIND_TIMEOUT_MS)
                self.filtered.add(label)
                print(f"Typed '{self.redactor.redact(label)}' into the open list's {LIST_FILTER} box to look for it.")
        except (Ambiguous, PlaywrightError):
            pass

    def wait_for_deployment(self, what: str, look: Callable[[], Found | None],
                            snapshots: list[str | None] | None = None) -> tuple[float | None, Found | None]:
        """After `look` found nothing in its usual time, from `snapshots` (frame_snapshots, read
        afresh when not given): when the screen shows a Portal deployment still running
        (deployment_state, #328), say so once, naming `what` it looks for, and look again every
        DEPLOYMENT_POLL_MS until it finds something or the deployment has ended, for up to the
        run's longest wait (--deployment-timeout-minutes), saying every DEPLOYMENT_SAY_S how long it
        has waited. Returns (the seconds it waited, what it found); (None, None) at once when no
        deployment is running, so a step without one waits no longer. An Ambiguous look counts as
        none while the deployment runs, and so does a read of the screen that says nothing
        (texts_of: the main frame unreadable or empty): the wait goes on. While the last readable
        screen shows the overview's running title (DEPLOYMENT_OVERVIEW_RUNNING), it is refreshed
        every DEPLOYMENT_REFRESH_S between polls (refresh_overview), saying so once.

        A failure (DEPLOYMENT_FAILED_TEXT) raises DeploymentStopped with the Portal's text, which
        write() scrubs as any observed text, but only a failure that is new. The failures on screen
        when a wait starts are an earlier deployment's: once the running one is gone, they mean it
        has ended, and the label is looked for again. With nothing running, a failure is reported
        once per run (reported_failures, which also takes the failures a wait passed over); one
        already reported says only that it is still on screen, and the lookup goes on as without a
        deployment (the blade check, the recording's decision, the global search, the person), as a
        step after a failed one does. It sets failure_on_screen then: act_on_label uses what the
        person answers in this run only, as the Portal may not be where the guide leads. One still
        running after the longest wait raises DeploymentStopped too, and a closed window
        PageClosed."""
        texts = texts_of(frame_snapshots(self.page) if snapshots is None else snapshots)
        if texts is None:
            return None, None
        running, failures = deployment_state(texts)
        if running is None:
            new = [failure for failure in failures if failure not in self.reported_failures]
            if new:
                self.reported_failures.update(new)
                print("The Portal's deployment failed.")
                raise DeploymentStopped(f"the Portal's deployment failed: {new[0]}")
            if failures:
                self.failure_on_screen = True
                print(f"A deployment failure is still on screen, reported already: looking for {what} as usual.")
            return None, None
        earlier = set(failures)
        self.reported_failures.update(earlier)      # an earlier deployment's: never reported later
        limit = self.deployment_minutes
        print(f"A Portal deployment is still running: waiting up to {limit} min for it to end "
              f"before giving up on {what}.")
        started = said = refreshed = time.monotonic()
        overview = any(DEPLOYMENT_OVERVIEW_RUNNING.match(text.strip()) for text in texts)
        told = False
        while True:
            try:
                found = look()
            except Ambiguous:
                found = None
            waited = time.monotonic() - started
            if found is not None:
                print(f"Found {what} after waiting {duration(waited)} for the deployment.")
                return waited, found
            texts = screen_texts(self.page)
            if texts is not None:
                overview = any(DEPLOYMENT_OVERVIEW_RUNNING.match(text.strip()) for text in texts)
                running, failures = deployment_state(texts)
                if running is None:
                    new = [failure for failure in failures if failure not in earlier]
                    if new:
                        self.reported_failures.update(new)
                        print(f"The Portal's deployment failed after {duration(waited)}.")
                        raise DeploymentStopped(f"the Portal's deployment failed: {new[0]}")
                    print(f"The deployment has ended after {duration(waited)}: looking for {what} again.")
                    return waited, None
            if waited >= limit * 60:
                raise DeploymentStopped(f"the Portal's deployment was still running after {limit} min, "
                                        "the longest the run waits (-DeploymentTimeoutMinutes)")
            if time.monotonic() - said >= DEPLOYMENT_SAY_S:
                said = time.monotonic()
                print(f"  still waiting for the deployment: {duration(waited)} of up to {limit} min")
            if self.page.is_closed():
                raise PageClosed("the browser window was closed")
            if overview and time.monotonic() - refreshed >= DEPLOYMENT_REFRESH_S:
                refreshed = time.monotonic()
                how = self.refresh_overview()
                if how and not told:
                    told = True
                    print(f"The overview still says the deployment is in progress: {how}, "
                          f"and again every {DEPLOYMENT_REFRESH_S} s while it does.")
            self.page.wait_for_timeout(DEPLOYMENT_POLL_MS)

    def open_date_range(self) -> None:
        """Click the date range button, which the guide names only by what it shows (#716, 1.3.18
        item 5): the one button on screen whose name is a period (PERIOD_BUTTON). With none or
        several the item is looked for as before, so the person is asked about its label."""
        try:
            buttons = visible_across_frames(self.page, lambda f: f.get_by_role("button", name=PERIOD_BUTTON))
            if len(buttons) == 1:
                buttons[0].click(timeout=FIND_TIMEOUT_MS)
                self.page.wait_for_timeout(SETTLE_MS)
                self.open_list = buttons[0]      # its options are looked for first: 'Last 30 days Nov 11-Dec 10'
        except PlaywrightError:
            return      # it moved or closed: the item's own lookup tells

    def refresh_overview(self) -> str | None:
        """Refresh a deployment overview that may lag ARM (#328): click the last visible Refresh
        button of the frame that holds the 'Deployment is in progress' heading (the newest blade's;
        another frame's Refresh belongs to another blade), or reload the page when that frame shows
        none. What it did, or None when the click or reload failed (the next poll reads the screen
        as it is)."""
        try:
            buttons: list[Locator] = []
            for frame in all_frames(self.page):
                try:
                    snapshot = frame.locator("body").aria_snapshot(timeout=2000)
                    if not any(DEPLOYMENT_OVERVIEW_RUNNING.match(snapshot_text(line).strip())
                               for line in snapshot.splitlines()):
                        continue
                    buttons = visible_in(frame.get_by_role("button", name=REFRESH, exact=True),
                                         self.page.viewport_size)
                except PlaywrightError:     # the frame detached or navigated: not the overview's
                    continue
                break
            if buttons:
                buttons[-1].click(timeout=FIND_TIMEOUT_MS)
                return f"clicked its {REFRESH}"
            self.page.reload(wait_until="domcontentloaded")
            return "reloaded the page"
        except PlaywrightError:
            return None

    def wait_for_late_view(self, step: dict, item: dict, label: str,
                           look: Callable[[], Locator | None]) -> Locator | None:
        """After the lookup (wait_for_blade) found nothing: when the recording lets step `step` wait
        for a view that lists `label` only later (recording.late_minutes, "lateLabels", #342),
        say once how long, then every LATE_POLL_S refresh the view (refresh_view: the newest
        blade's one visible 'Refresh', else a reload of the page) and look for FIND_TIMEOUT_MS,
        saying every DEPLOYMENT_SAY_S how long it has waited. The refresh comes before the limit
        is checked, so N minutes give N refreshes, the last one at the limit and looked at too
        (one minute: one refresh, one look, then the deciders). Returns what `look` found; None
        once the last look after the limit has found nothing, and at once without an entry for the
        label, so the deciders and the person come as before. A window that closes raises
        PageClosed."""
        minutes = late_minutes(self.recording, step["id"], label)
        if minutes is None:
            return None
        print(f"'{label}' may be listed only later: refreshing the view every {duration(LATE_POLL_S)} "
              f"for up to {minutes} min before asking about it.")
        started = said = time.monotonic()
        refreshes = 0
        while True:
            due = started + (refreshes + 1) * LATE_POLL_S
            while time.monotonic() < due:
                if self.page.is_closed():
                    raise PageClosed("the browser window was closed")
                if time.monotonic() - said >= DEPLOYMENT_SAY_S:
                    said = time.monotonic()
                    print(f"  still waiting for '{label}': {duration(said - started)} of up to {minutes} min")
                self.page.wait_for_timeout(min(DEPLOYMENT_POLL_MS, max(1, int((due - time.monotonic()) * 1000))))
            self.refresh_view()
            refreshes += 1
            found = in_time(self.page, look)
            if found is not None:
                print(f"Found '{label}' after refreshing for {duration(time.monotonic() - started)}.")
                return found
            if refreshes * LATE_POLL_S >= minutes * 60:
                print(f"'{label}' is still not listed after {duration(time.monotonic() - started)} "
                      f"(the recording's {minutes} min): asking about it.")
                return None

    def refresh_view(self) -> None:
        """Refresh the view: click the newest blade's one visible 'Refresh', a button or a menu
        item alike (the Compliance blade's is a menu item, and a blade parked left of it may show a
        button), chosen among both roles together by newest_blade, so the newest blade's wins
        whatever its role. When the screen shows none, or several that newest_blade cannot tell
        apart, or the click fails, the page is reloaded instead. A reload that fails (it timed out)
        is reported on the console, scrubbed, and the wait goes on; a closed window raises
        PageClosed, as anywhere else."""
        found = [element for role in ("button", "menuitem")
                 for element in visible_across_frames(
                     self.page, lambda f, role=role: f.get_by_role(role, name=REFRESH, exact=True))]
        try:
            button = newest_blade(found)
        except Ambiguous:
            button = None
        if button is not None:
            try:
                button.click(timeout=FIND_TIMEOUT_MS)
                return
            except PlaywrightError:
                if self.page.is_closed():
                    raise PageClosed("the browser window was closed") from None
        try:
            self.page.reload()
        except PlaywrightError as error:
            if self.page.is_closed():
                raise PageClosed("the browser window was closed") from None
            print(f"The page did not reload ({scrub(error_text(error), self.redactor, self.secrets)}): "
                  "looking again all the same.")

    def wait_for_blade(self, step: dict, item: dict, label: str, look: Callable[[], Locator | None],
                       renew: Callable[[], Callable[[], Locator | None]] | None = None) -> Locator | None:
        """After `look` found nothing for FIND_TIMEOUT_MS: when a blade is still loading
        (blade_still_loading), say so once and go on looking until it has rendered or its limit
        has passed (BLADE_LOAD_TIMEOUT_MS while a title reads 'undefined', BLADE_EMPTY_TIMEOUT_MS
        for a titled blade without content, or when no frame could be read); once it has rendered, look for FIND_TIMEOUT_MS again,
        as its controls come a moment after it, with a fresh look from `renew` when it is given
        (looking_for: a decorated name, #244, counts again only after SETTLE_MS on the rendered
        blade). None at once when no blade is loading, so a label missing from a rendered blade is
        asked about after the normal time (issue #233). Whenever the label is still not found, the
        outline is kept (save_blade_outline).

        Before all that, a deployment still running is waited for (wait_for_deployment, #328); once
        it has ended, `look` (or a fresh one from `renew`) gets FIND_TIMEOUT_MS again before the
        blade is checked. A new failure, or a deployment past the longest wait, raises
        DeploymentStopped once the outline is kept. Without a deployment the screen is read once
        for both checks (frame_snapshots). A callout over the blade is closed first
        (dismiss_callout, #656), and `look` gets FIND_TIMEOUT_MS again."""
        snapshots = frame_snapshots(self.page)
        try:
            waited, found = self.wait_for_deployment(f"'{label}'", look, snapshots)
        except DeploymentStopped:
            self.save_blade_outline(step, item, label)
            raise
        if found is not None:
            return found
        if waited is not None:
            found = in_time(self.page, renew() if renew else look)
            if found is not None:
                return found
            snapshots = frame_snapshots(self.page)
        if dismiss_callout(self.page):
            print(f"A callout covered the blade: closed it with its 'dismiss' button before looking for '{label}' again.")
            found = in_time(self.page, renew() if renew else look)
            if found is not None:
                return found
            snapshots = frame_snapshots(self.page)
        outline = outline_of(snapshots)
        if blade_shows_error(outline):
            return self.refresh_error_screen(step, item, label, renew() if renew else look)
        loading = blade_still_loading(outline)
        if loading is None:
            self.save_blade_outline(step, item, label, outline)
            return None
        limit = BLADE_LOAD_TIMEOUT_MS if loading == BLADE_UNTITLED else BLADE_EMPTY_TIMEOUT_MS
        print(f"The blade is still loading: waiting up to {limit // 1000} s for it "
              f"before asking about '{label}'.")
        rendered = object()     # what the look below returns once the blade has rendered

        def look_while_loading() -> Locator | object | None:
            try:
                element = look()
            except Ambiguous:
                # Several matches on a rendered blade are the normal lookup's to report, after
                # FIND_TIMEOUT_MS, not after the whole limit.
                if blade_still_loading(aria_outline(self.page)) is not None:
                    raise
                return rendered
            if element is not None:
                return element
            return None if blade_still_loading(aria_outline(self.page)) is not None else rendered

        found = in_time(self.page, look_while_loading, ms=limit)
        if found is rendered:
            found = in_time(self.page, renew() if renew else look)
        if found is None:
            outline = aria_outline(self.page)
            if blade_shows_error(outline):
                return self.refresh_error_screen(step, item, label, renew() if renew else look)
            if not self.reloaded and not self.step_changed and blade_frame_out_of_reach(outline, self.page):
                return self.reload_for_frame(step, item, label, renew() if renew else look)
            self.save_blade_outline(step, item, label, outline)
        return found

    def reload_for_frame(self, step: dict, item: dict, label: str,
                         look: Callable[[], Locator | None]) -> Locator | None:
        """The newest blade's iframe is on screen but no child frame the runner can read is in the
        window (#614, run 20261207-121258: the Portal showed the Assign policy form, Playwright's frame
        list held only the parked frames). Reload the page once per item: the Portal reopens the blade
        from its address in a frame that is read again, and anything typed into the lost frame was
        never reachable. Then look for BLADE_EMPTY_TIMEOUT_MS; still missing, keep the outline and
        return None, so the person is asked as before."""
        self.reloaded = True
        print(f"The blade's frame is on screen but out of the runner's reach: reloading the page once "
              f"before looking for '{label}' again.")
        try:
            self.page.reload(wait_until="domcontentloaded")
        except PlaywrightError:
            pass
        found = in_time(self.page, look, ms=BLADE_EMPTY_TIMEOUT_MS)
        if found is None:
            self.save_blade_outline(step, item, label)
        return found

    def refresh_error_screen(self, step: dict, item: dict, label: str,
                             look: Callable[[], Locator | None]) -> Locator:
        """The blade shows the Portal's error screen (#614): click its Refresh once, the Portal's
        own retry, and look for BLADE_EMPTY_TIMEOUT_MS. Still missing, or no single Refresh on
        screen to click: keep the outline and the screen's text (blade-<step>-<line>.error.txt)
        and raise BladeError, so the person is not asked about a label the Portal never showed."""
        print(f"The blade shows the Portal's error screen: clicking its Refresh once before "
              f"looking for '{label}' again.")
        try:
            refresh = unique_visible(self.page, lambda f: f.get_by_role("button", name="Refresh", exact=True))
        except Ambiguous:
            refresh = None
        if refresh is not None:
            try:
                refresh.click(timeout=FIND_TIMEOUT_MS)
            except PlaywrightError:
                refresh = None
        if refresh is not None:
            found = in_time(self.page, look, ms=BLADE_EMPTY_TIMEOUT_MS)
            if found is not None:
                return found
        snapshots = frame_snapshots(self.page)
        self.save_blade_outline(step, item, label, outline_of(snapshots))
        texts = texts_of(snapshots) or []
        if not self.page.is_closed():
            path = self.run_dir / f"blade-{step['id']}-{item.get('line')}.error.txt"
            path.write_text(scrub("\n".join(t for t in texts if t.strip()), self.redactor, self.secrets,
                                  whole=True) + "\n", encoding="utf-8")
            print(f"The error screen's text is in {path}")
        why = "still after one Refresh" if refresh is not None else "with no single Refresh to retry"
        detail = blade_error_text(texts)
        raise BladeError(f"the Portal showed its error screen in the blade, {why}" + (f": {detail}" if detail else ""))

    def save_blade_outline(self, step: dict, item: dict, label: str,
                           outline: list[tuple[str, str]] | None = None) -> None:
        """Keep what blade_still_loading() read (`outline`, or a fresh aria_outline()), redacted,
        as blade-<step>-<guide line>.aria.txt in the run folder, one '<role> "<name>"' per line: a
        label that was not found shows there whether the blade was taken for loaded, so the check
        can be tuned without another live run. Not for a label the recording already holds a
        decision for: replay settles it, and the person is not asked."""
        if self.page.is_closed() or self.recorded(step, item, label):
            return
        if outline is None:
            outline = aria_outline(self.page)
        lines = ([f'{role} "{name}"' if name else role for role, name in outline] or [UNREAD_OUTLINE]) + frame_facts(self.page)
        path = self.run_dir / f"blade-{step['id']}-{item.get('line')}.aria.txt"
        # Every line kept, scrubbed as a record is (ids, secrets, tenant data; #212).
        path.write_text(scrub("\n".join(lines), self.redactor, self.secrets, whole=True) + "\n", encoding="utf-8")
        print(f"The blade's outline is in {path}")

    def expand_menu_groups(self, label: str) -> None:
        """Open every collapsed group of the blade's menu with its 'Expand all headers' button.
        Entra ID blades fold menu entries into groups ('Manage', 'Monitoring'), so a link such as
        'Users' is not on screen until its group opens. Several blades may show the button (a list
        and the pane opened from it): the newest blade's is clicked (newest_blade), and no button is
        clicked when that cannot be told. The groups count as open once that blade shows 'Collapse
        all headers' within SETTLE_MS; a click while the menu still reads 'Loading...' changes
        nothing, so the button may be clicked again on a later look, at most EXPAND_TRIES times per
        item (run_step resets both)."""
        if self.expanded or self.expand_tries >= EXPAND_TRIES:
            return
        try:
            button = newest_blade(visible_across_frames(
                self.page, lambda f: f.get_by_role("button", name=EXPAND_ALL, exact=True)))
        except Ambiguous:
            return
        if button is None:
            return
        self.expand_tries += 1
        try:
            blade = button.evaluate(BLADE_OF_JS, timeout=1000)
        except PlaywrightError:
            blade = None
        try:
            button.click(timeout=FIND_TIMEOUT_MS)
        except PlaywrightError as error:
            print(f"Could not click '{EXPAND_ALL}' ({scrub(error_text(error), self.redactor, self.secrets)}).")
            return
        print(f"Opened the menu groups ('{EXPAND_ALL}') to look for '{self.redactor.redact(label)}' again.")
        for _ in range(5):      # five reads over SETTLE_MS
            if self.groups_open(blade):
                self.expanded = True
                return
            self.page.wait_for_timeout(SETTLE_MS // 5)

    def open_overflow(self, label: str) -> None:
        """Open the newest blade's toolbar overflow ('More commands', MORE_COMMANDS) once per item,
        when the label is not on screen after SETTLE_MS: a narrow pane moves the commands that do
        not fit there ('Delete resource group' in a resource group's pane beside the list, run
        20261017-123546). The newest blade's button is clicked (newest_blade, blade_of); none when
        that cannot be told. The looks then go on to the same deadline."""
        if self.overflow_opened:
            return
        found: list[Locator] = []
        for role in OVERFLOW_ROLES:
            found += visible_across_frames(self.page, lambda f, role=role: f.get_by_role(role, name=OVERFLOW_NAME))
        try:
            button = newest_blade(found)
        except Ambiguous:
            return
        if button is None:
            return
        self.overflow_opened = True
        try:
            button.click(timeout=FIND_TIMEOUT_MS)
        except PlaywrightError as error:
            print(f"Could not click '{MORE_COMMANDS}' ({scrub(error_text(error), self.redactor, self.secrets)}).")
            return
        print(f"Opened the toolbar's '{MORE_COMMANDS}' to look for '{self.redactor.redact(label)}' again.")

    def groups_open(self, blade: list | None) -> bool:
        """Whether 'Collapse all headers' is shown in the blade `blade` (BLADE_OF_JS) names."""
        for found in visible_across_frames(self.page, lambda f: f.get_by_role("button", name=COLLAPSE_ALL, exact=True)):
            try:
                if found.evaluate(BLADE_OF_JS, timeout=1000) == blade:
                    return True
            except PlaywrightError:
                continue
        return False

    def save_list_tree(self, step: dict, item: dict, tree: str) -> None:
        """Keep the open list's accessibility tree, scrubbed as the blade outlines are (every line
        kept), as list-<step>-<guide line>.aria.txt in the run folder: an option that was not found
        shows there what the list offered (a prefix, a filter box, a list that scrolls), so the
        lookup can be fixed without another live run."""
        path = self.run_dir / f"list-{step['id']}-{item.get('line')}.aria.txt"
        path.write_text(scrub(tree, self.redactor, self.secrets, whole=True) + "\n", encoding="utf-8")
        print(f"The open list's structure is in {path}")

    def save_search_tree(self, step: dict, tree: str) -> None:
        """Keep the search dropdown's accessibility tree, scrubbed (recording.scrub, every line
        kept: object ids, typed secrets, a password field's value and tenant data as tokens,
        #212), as search-<step>.aria.txt in the run folder: a search that found no single result
        shows there what the Portal offered, so the lookup can be fixed without another live run."""
        path = self.run_dir / f"search-{step['id']}.aria.txt"
        path.write_text(scrub(tree, self.redactor, self.secrets, whole=True) + "\n", encoding="utf-8")
        print(f"The search results' structure is in {path}")

    def search_in_blade(self, label: str, record: dict) -> dict:
        """A search item of scope 'blade' ('Search for **"Owner"**' in a role assignment): type
        `label` into the open blade's or pane's own search box (choose_search_box) and wait up to
        RESULT_TIMEOUT_S for a visible element whose text is `label` (listed). Whether it was
        listed before the search is read first, so a search that changed nothing is not taken
        for a result (search_outcome). The result is not clicked: the guide's next item does
        that. Returns `record` with outcome match, or unknown with the reason (no search box,
        several, no result)."""
        def look() -> Locator | None:
            boxes = blade_search_boxes(self.page)
            index, why = choose_search_box([descriptor for _, descriptor in boxes])
            if why and why.startswith("ambiguous"):
                raise Ambiguous(why)
            return boxes[index][0] if index is not None else None

        try:
            box = in_time(self.page, look)
            if box is None:
                record.update(outcome="unknown", observed="no search box on the open blade")
                return record
            self.page.wait_for_timeout(SETTLE_MS)       # a list still rendering is not 'not listed'
            typed = self.redactor.restore(label)        # '[youraccount]' is typed as the name it stands for
            before = listed(self.page, box, typed)
            box.fill(typed, timeout=FIND_TIMEOUT_MS)
            after = bool(in_time(self.page, lambda: listed(self.page, box, typed) or None,
                                 ms=RESULT_TIMEOUT_S * 1000))
        except Ambiguous as error:
            record.update(outcome="unknown", observed=str(error))
            return record
        except (PlaywrightError, LookupError) as error:
            record.update(outcome="unknown", observed=error_text(error))
            return record
        outcome, observed = search_outcome(label, before, after)
        record.update(outcome=outcome, observed=observed)
        return record

    def find_form(self, step: dict, item: dict, label: str, value: str, look: Callable[[], Locator | None],
                  renew: Callable[[], Callable[[], Locator | None]] | None = None) -> Locator | None:
        """The first field of a form (#207), found by `look` only once it can be filled in with
        `value` (editable), as long as any label is looked for (in_time, then wait_for_blade).
        When it cannot, no form is open: a list or a read-only summary is, and a lookup there
        would land on a column or a caption (step 1.1.4's 'User principal name' on the Users
        list). That is misleading drift in category WRONG_BLADE (the guide does not say how to get
        to the form), written at once, except at the step's first item when check_start has
        already accounted for the step's start (start_accounted): one cause, one record. The
        person is asked to open the form and press Enter, and the field is then looked up as any
        other, the person being asked about it as usual when it is still not there. Closed input
        at that prompt goes on the same way. `renew` gives a fresh look (looking_for) for a form
        that has just opened, rendered or at the person's Enter: a decorated name (#244) counts
        again only after SETTLE_MS there."""
        def editable_only(look: Callable[[], Locator | None]) -> Callable[[], Locator | None]:
            def form_field() -> Locator | None:
                element = look()
                return element if element is not None and editable(element, value) else None
            return form_field

        form_field = editable_only(look)
        element = in_time(self.page, form_field)
        if element is None:
            element = self.wait_for_blade(step, item, label, form_field,
                                          renew=(lambda: editable_only(renew())) if renew else None)
        if element is not None:
            return element
        where = (f"no form with a field '{label}' is open; the Portal is on "
                 f"{self.open_blade() or 'a view the run does not name'}")
        if self.first_item and self.start_accounted:
            print(f"\nStep {step['id']}: {where}.\nOpen the form, then press Enter.")
        else:
            message = f"{where}; the guide does not say how to get there"
            record = self.new_record(step, "field", label)
            record.update(outcome="drift", severity="misleading", category=WRONG_BLADE, observed=message)
            self.write(record)
            print(f"\nStep {step['id']}: {message}.\nOpen the form, then press Enter.")
        self.prompt("> ")
        if self.start_seen is not None:     # set during the step's first item only: it starts on the form
            self.start_seen = self.open_blade()
        look = renew() if renew else look       # the form has just opened
        element = in_time(self.page, look)
        if element is None:
            element = self.wait_for_blade(step, item, label, look, renew)
        return element

    def act_on_label(self, step: dict, item: dict, label: str, value: str | None = None,
                     form_start: bool = False, open_field: bool = False, state: bool | None = None,
                     state_only: bool = False, looked_again: bool = False, from_anywhere: bool = False,
                     as_tab: bool = False) -> dict:
        """Find the element the guide calls `label`, act on it, return the result record.
        `from_anywhere`: the label opens a 'Navigate to **X**' chain (parse.py's "fromAnywhere",
        #689); when it is not on screen it is looked up in the Portal's search before anyone is asked.
        `form_start`: the label is the first field of a form, which must be open (find_form)
        unless the recording holds a decision for the label (replay finds the field).

        `open_field`: `label` is the field whose picker a navigation item's chain picks from
        (parse.py's "field", #250): it is looked up as a field is (find_field) and clicked, which
        opens its picker, never filled.

        `state`: the guide gives the label a state ('Check **X**', 'Uncheck **X**'; parse.py's
        "checked" and "unchecked", #296). When the element found is a check box, switch or radio
        (toggle_kind), it is put in that state (set_state): 'already set' without a click when it
        is in it, so a box the Portal or an earlier run ticked is not toggled off, and also when
        it is disabled in that state. Any other element (a button named 'Enable ...') is clicked
        as without a state, unless `state_only` (parse.py's "stateOnly": a switch's value, 'Leave
        **X** unchecked', 'Make sure **X** is checked', whose words are no click): then it is
        unknown, as the guide sets a state the element cannot hold. An entry of a multi-select list
        (OPTION_ROLES: option, treeitem, menuitemcheckbox, menuitemradio) is set by its
        aria-selected or aria-checked (toggle_kind, set_state; #342, 1.3.9's North Europe): one
        already in the state is 'already set' and not clicked, so it is never cleared; one that
        holds exactly one check box is set through the box (option_box).

        A picker row's control (find_row_control, #342: its 'Select' radio, marked with
        ROW_CONTROL_MARK) is selected as a stated 'Check' is, even when the guide states no state:
        a row already selected is 'already set'.

        A label of an action or navigation item whose control opens a list (opens_a_list, read
        before the click) keeps that control as Runner.open_list for the rest of the item; a later
        label of the item is looked for in that list first (find_in_list), and on screen as before
        when the list does not hold it (Runner.list_consulted then lets close_list close the list
        when the item ends).

        When the lookup and the blade check found nothing, a label the recording lists under the
        step's "lateLabels" is waited for (wait_for_late_view: the view refreshed every
        LATE_POLL_S, for up to its minutes) before the recording's decision or the person is
        asked.

        `as_tab`: the sentence names the label a tab (parse.py's "tabs", #745: 'Click the **Review
        + assign** tab, then click **Review + assign**'): only a tab is looked for, and one already
        selected is 'already set', not clicked."""
        kind, line = item["kind"], item["line"]
        self.failure_on_screen = False
        record = self.new_record(step, kind, label)
        searched = kind == "search"     # a result of the Portal's search: highlighted, never selected
        scoped = False                  # the guide names a row, a neighbour or the menu just opened (below)
        if kind == "search" and item.get("scope") == "blade":
            return self.search_in_blade(label, record)
        try:
            if kind == "search":
                element = search_portal(self.page, label, diagnose=lambda tree: self.save_search_tree(step, tree))
            else:
                lookup = "field" if open_field else kind
                if item.get("opens") == "date range" and label == item["labels"][0]:
                    self.open_date_range()

                def renew() -> Callable[[], Locator | None]:     # a fresh SETTLE_MS for a view just rendered
                    return self.looking_for(label, lookup, within_of(item, label),
                                            item.get("section") if kind == "field" else None,
                                            row_of(item, label), as_tab, next_to_of(item, label),
                                            role_of(item, label))

                element = None
                in_menu = self.menu_opened and kind in ("navigation", "action") and not open_field
                scoped = bool(in_menu or row_of(item, label) or next_to_of(item, label))
                if in_menu:
                    # Its entries, not the page's same-named controls: the menu may open late, so the
                    # lookup waits; a menu or entry that never shows leaves the item unresolved.
                    element = in_time(self.page, lambda: find_in_menu(self.page, label))
                if element is not None or in_menu:
                    pass
                elif self.open_list is not None and kind in ("navigation", "action") and not open_field:
                    self.list_consulted = True
                    element = find_in_list(self.page, self.open_list, label)
                elif self.listed is not None and kind in ("navigation", "action") and not open_field:
                    element = self.find_in_reopened(self.listed, label)
                if element is None and not in_menu:
                    look = renew()
                    if form_start and not self.recorded(step, item, label):
                        element = self.find_form(step, item, label, value or "", look, renew)
                    else:
                        element = in_time(self.page, look)
                        if element is None:
                            element = self.wait_for_blade(step, item, label, look, renew)
                    if element is None and from_anywhere:
                        element = self.search_from_anywhere(step, label)
                        searched = element is not None
                    if element is None:
                        element = self.wait_for_late_view(step, item, label, renew())
        except Ambiguous as error:
            record.update(outcome="unknown", observed=f"ambiguous: {error} named '{label}'")
            return record
        except DeploymentStopped as error:       # failed or past the longest wait: nobody is asked (#328)
            record.update(outcome="unknown", observed=str(error))
            return record
        except (PlaywrightError, LookupError) as error:     # the search box is missing or cannot be typed in
            record.update(outcome="unknown", observed=error_text(error))
            return record
        if element is None and kind == "field" and value and shown_as_text(self.page, label, value):
            record.update(outcome="match", observed=ALREADY_SET)
            return record
        decision = Decision(kind="use", name=label, decided_by="exact") if element is not None else None
        pending = None     # a person's use/drift decision, recorded only once the action succeeded
        if decision is None:
            # Names are redacted before anyone sees them, so the person, the recording and replay
            # all work with '[tenantdomain]' and the element is found by the restored name.
            if self.page.is_closed():
                raise PageClosed("the browser window was closed")
            candidates = [Candidate(role=c.role, name=self.redactor.redact(c.name), count=c.count,
                                    in_entry=c.in_entry, names_entry=c.names_entry)
                          for c in candidates_on_screen(self.page)]
            same = None if scoped else self.same_after_restore(candidates, label)
            if same is not None:
                decision = Decision(kind="use", name=same.name, role=same.role, decided_by="exact")
            else:
                # A control the guide scoped (row, neighbour, menu) that is not there is the person's call:
                # no recording or model may pick another one's.
                decision = decide(step, item, label, candidates,
                                  [d for d in self.deciders if isinstance(d, HumanDecider)] if scoped else self.deciders)
            if decision.decided_by == "human":
                if decision.name and not decision.workaround and not self.recordable(decision.name):
                    # The rule a typed result text follows (#212, #315): a name the recording
                    # cannot keep is acted on as a workaround, never recorded: the next run asks again.
                    print(UNRECORDABLE_NAME)
                    decision = decision.as_workaround()
                if self.failure_on_screen:
                    # A deployment failed before this lookup (#328): the Portal may not be where the
                    # guide leads, so the answer is used in this run only; the next run asks again.
                    print(PAST_FAILURE)
                    if decision.name and not decision.workaround:
                        decision = decision.as_workaround()
                entry = (None if self.failure_on_screen
                         else decision.to_recording(rejected_candidates(candidates, label, decision.name), now()))
                if decision.kind == "ignore" or decision.severity == "blocking":
                    self.remember(step, item, label, entry)     # nothing to act on: record at once
                else:
                    pending = entry
            if decision.name and decision.severity != "blocking":
                try:
                    element = find_by_name(self.page, decision.role, self.redactor.matcher(decision.name))
                except Ambiguous as error:
                    try:    # several rows each hold the control: take the one in the row the guide names (#633)
                        element = (find_in_row(self.page, decision.role, self.redactor.matcher(decision.name),
                                               self.redactor.matcher(label)) if decision.role else None)
                    except Ambiguous:
                        element = None
                    if element is None:
                        record.update(outcome="unknown", observed=f"ambiguous: {error} named '{decision.name}'")
                        return record
        if decision.kind == "ignore":
            record.update(outcome="match", observed=None)
            return record
        if decision.kind == "unknown":
            record.update(outcome="unknown", observed=decision.reason)
            return record
        if decision.severity == "blocking":
            record.update(outcome="drift", severity="blocking", observed=None)
            return record
        if element is None:
            record.update(outcome="unknown", observed=f"'{decision.name}' chosen but not found on screen")
            return record
        acted_on = decision.name or label
        if DESTRUCTIVE.search(acted_on) and not DESTRUCTIVE.search(label):
            record.update(outcome="unknown", observed=f"refused: destructive element '{acted_on}'")
            return record
        near = next_to_of(item, label)
        if near and DESTRUCTIVE.search(acted_on):
            element = self.confirmed_next_to(element, acted_on, near)
            if element is None:
                record.update(outcome="unknown", observed=f"refused: '{acted_on}' next to '{near}' was not confirmed")
                return record
        note = None
        submitted = None    # the blade of a submit button and the errors it showed before the click
        acted = False       # whether the element was clicked, filled or set: then it is never looked for again
        try:
            # Found anywhere in the window's columns, maybe below the fold: bring it into view first.
            element.scroll_into_view_if_needed(timeout=FIND_TIMEOUT_MS)
            if state is None and getattr(element, ROW_CONTROL_MARK, False):
                state = True       # a picker row is selected (#342), so a row already selected is left as it is
            # A field row may state a box's state too ('| Enable SFTP | unchecked |', #658).
            want = checkbox_state(value or "") if kind == "field" else state
            toggle, role, _ = toggle_kind(element) if want is not None else (None, "", "")
            if kind == "field" and toggle == "radio":
                toggle = None       # a radio's name may be the value ('Disabled'): fill_field decides
            if toggle == "check" and role in OPTION_ROLES:
                element = option_box(element)      # an option holding one check box: set through the box
            if toggle and toggle_state(element, toggle) == want:
                note = "already set"      # nothing to do, also on a box greyed out in that state (#296)
            elif state_only and not toggle:
                record.update(outcome="unknown",
                              observed=f"the guide sets '{acted_on}' to {'checked' if state else 'unchecked'}, "
                                       "but it is no switch, check box or radio")
                return record
            elif (kind != "field" and not toggle and not searched
                  and not (kind in ("navigation", "action") and is_menu_entry(element))
                  and (option_selected(element)
                       or (getattr(element, ENTRY_CELL_MARK, False) and entry_selected(element)))):
                note = "already set"      # an option of a choice group that is already selected (#209)
            elif stays_disabled(self.page, element):     # never click() into a 30 s Playwright wait
                if kind == "field" and holds_value(element, value):
                    note = "already set"    # the Portal filled it and greyed it out (Service SSH fills port 22)
                elif self.nothing_to_save(step, acted_on):
                    # Every value of the step was in place and its commit button is greyed out for
                    # that reason: the step's outcome is already true (#209).
                    record.update(outcome="match", observed=NOTHING_TO_SAVE)
                    return record
                else:
                    record.update(outcome="unknown", observed=f"disabled: '{acted_on}'")
                    return record
            elif kind == "field":
                acted = True
                note = fill_field(self.page, element, value or "",
                                  diagnose=lambda tree: self.save_list_tree(step, item, tree))
                try:
                    self.field_frame = element.evaluate(FRAME_URL_JS, timeout=1000)
                except PlaywrightError:
                    self.field_frame = None
            elif toggle:
                acted = True
                note = set_state(self.page, element, state, toggle)
            else:
                # Read before the click: a click may close a form or open a blade, and the control
                # may be gone or re-rendered after it.
                opens = kind in ("navigation", "action") and opens_a_list(element)
                menu = kind in ("navigation", "action") and opens_a_menu(element, acted_on)
                if SUBMIT_LABEL.match(acted_on.strip()):
                    submitted = blade_errors(element)
                acted = True
                upload = self.file_to_upload(line) if label == BROWSE_FILES else None
                if upload:
                    self.choose_file(element, upload)
                    note = f"chose {upload['name']}"
                else:
                    click_target(element).click(timeout=FIND_TIMEOUT_MS)
                self.page.wait_for_timeout(SETTLE_MS)
                if opens:
                    self.open_list = element      # the item's later labels are looked for in it first
                self.menu_opened = menu
        except ReadOnly:
            record.update(outcome="unknown", observed=f"read-only: '{acted_on}'")
            return record
        except (PlaywrightError, LookupError) as error:
            if (kind in ("search", "action", "navigation") and isinstance(error, PlaywrightError) and not acted
                    and not looked_again and not self.page.is_closed()):
                # The view re-rendered between finding the element and acting on it, and the element
                # went away (run 20261017-123546, 1.3.6: a search result's is_disabled() and the
                # list's Refresh's scroll_into_view_if_needed() timed out): look for it once more.
                print(f"'{acted_on}' went away before it was acted on: looking for it once more.")
                if searched:
                    close_search(self.page)
                return self.act_on_label(step, item, label, value, form_start, open_field, state, state_only,
                                         looked_again=True, from_anywhere=from_anywhere, as_tab=as_tab)
            record.update(outcome="unknown", observed=error_text(error))
            return record
        # Replay must never inherit a choice the runner could not act on.
        self.remember(step, item, label, pending)
        # shortcut: a plain click on an option or radio found by its own name is not seen, only fields,
        # stated items and decisions for such roles; enough for the reload guard (#614 review).
        if kind == "field" or state is not None or decision.role in VALUE_CHOICE_ROLES:
            self.step_changed = True
        error = submit_error(self.page, submitted) if submitted else None
        if error and EXPECTS_REFUSAL.search(step.get("expected") or ""):     # the refusal the step tests
            record.update(outcome="match", observed=f"refused as expected: {error}")
            return record
        if error:      # the form did not go through: the same blade shows why (#680)
            record.update(outcome="unknown", observed=f"after '{acted_on}' the blade shows: {error}")
            return record
        if decision.kind == "drift":     # misleading or cosmetic: acted on, under a different name
            why = self.not_proposed(step, decision, label)     # #211: the edit, or why there is none
            record.update(outcome="drift", severity=decision.severity, observed=decision.name, notProposed=why,
                          proposedEdit=None if why else self.proposed_edit(line, label, decision.name),
                          workaround=decision.workaround)
        else:
            record.update(outcome="match", observed=note or decision.name)
        return record

    def file_to_upload(self, line: int) -> dict | None:
        """The text file the guide line names, as Playwright's in-memory file: nothing is written to
        disk. None when the line names no single .txt file: 'Browse for files' is then only clicked.
        The run id in the text makes each run's blob a new version."""
        guide_lines = (Path(self.args.repo_root) / self.steps["guide"]).read_text(encoding="utf-8-sig").splitlines()
        names = TEXT_FILE.findall(guide_lines[line - 1]) if 1 <= line <= len(guide_lines) else []
        if len(names) != 1:
            return None
        return {"name": names[0], "mimeType": "text/plain",
                "buffer": f"Hello from SkyCraft, run {self.args.run_id}\n".encode()}

    def choose_file(self, element: Locator, upload: dict) -> None:
        """Click `element` and answer the file dialog it opens with `upload`."""
        with self.page.expect_file_chooser(timeout=FIND_TIMEOUT_MS) as chooser:
            click_target(element).click(timeout=FIND_TIMEOUT_MS)
        chooser.value.set_files(upload)

    def search_from_anywhere(self, step: dict, label: str) -> Locator | None:
        """The result named `label` in the Portal's global search (search_portal), or None with the
        search closed again (close_search) when there is none or no search box (#689). A plural
        label with no result is searched once more in the singular, as the Portal names most
        services ('Load balancers' is the service 'Load balancer', 2.3.20)."""
        print(f"'{label}' is not on screen: looking it up in the Portal's search.")
        page_name = label.rsplit(" | ", 1)[-1]     # 'Network foundation | Virtual networks' is the service's page (#730)
        for name in (page_name, page_name[:-1]) if page_name.endswith("s") else (page_name,):
            try:
                element = search_portal(self.page, name, services_only=True,
                                        diagnose=lambda tree: self.save_search_tree(step, tree))
            except Ambiguous:
                close_search(self.page)
                raise
            except LookupError:
                return None
            if element is not None:
                return element
            close_search(self.page)
        return None

    def open_resource(self, step: dict, item: dict, name: str, at_start: bool = False) -> dict:
        """Open the resource `name` that a navigation chain names in a code span (#199): fill the
        recording's placeholders (resource_name), look for it as long as for a label (in_time,
        then wait_for_blade) with find_resource, and click it.

        `at_start`: the name opens the chain, before any label of the item. Such a chain may
        start from anywhere ('Navigate to `prodskycraftswcsa` -> ...'), so when the name is not on
        screen it is typed into the Portal's global search and the result named exactly `name` is
        opened (search_portal, as for a search item of scope 'global'); a search without one is
        closed again (close_search). Later in a chain the label before the name set where it is
        listed (an endpoint picker in a Connection Monitor wizard, 5.3.6; a vault's backup items,
        5.2.3), and a search would leave that view or open a same-named resource elsewhere, so it
        is looked for on screen only.

        Returns the result record: match; unknown for a placeholder left in the name, several
        matches on screen or in the search, no search box or a failed click; or, when it is not
        found, blocking drift in category MISSING_RESOURCE with no proposed edit. The deciders
        are never asked and nothing is recorded: another element is no stand-in for a resource,
        and an earlier step or lab that did not create it is no fault of the guide."""
        record = self.new_record(step, item["kind"], name)
        wanted = resource_name(self.recording, name)
        if wanted is None:
            record.update(outcome="unknown", observed=f"resource name '{name}' has an unresolved placeholder; "
                                                      "add a placeholder to the recording")
            return record

        def look() -> Locator | None:
            return find_resource(self.page, wanted)

        try:
            element = in_time(self.page, look)
            if element is None:
                element = self.wait_for_blade(step, item, name, look)
            searched = element is None and at_start
            if searched:
                print(f"'{name}' is not on screen: looking it up in the Portal's search.")
                try:
                    element = search_portal(self.page, wanted, resource=True,
                                            diagnose=lambda tree: self.save_search_tree(step, tree))
                except Ambiguous:
                    close_search(self.page)
                    raise
                if element is None:
                    close_search(self.page)
            if element is None:
                where = ", and no result of that name in the Portal's search" if searched else ""
                record.update(outcome="drift", severity="blocking", category=MISSING_RESOURCE,
                              observed=f"no link, cell or row named '{name}' on screen{where}")
                return record
            element.scroll_into_view_if_needed(timeout=FIND_TIMEOUT_MS)
            if stays_disabled(self.page, element):
                record.update(outcome="unknown", observed=f"disabled: '{name}'")
                return record
            element.click(timeout=FIND_TIMEOUT_MS)
            self.page.wait_for_timeout(SETTLE_MS)
        except Ambiguous as error:
            record.update(outcome="unknown", observed=f"ambiguous: {error} named '{name}'")
            return record
        except DeploymentStopped as error:       # failed or past the longest wait (#328)
            record.update(outcome="unknown", observed=str(error))
            return record
        except (PlaywrightError, LookupError) as error:
            record.update(outcome="unknown", observed=error_text(error))
            return record
        record.update(outcome="match", observed="opened from the Portal's search" if searched else None)
        return record

    def proposed_edit(self, line: int, old_label: str, new_label: str) -> dict | None:
        """The guide line with the bold label replaced; None when the line is out of range or does
        not carry the label in bold, so there is nothing to change. The new label is scrubbed as
        a record's 'observed' is (scrubbed, #212); the rest of the line is the guide's own text and
        is never redacted, so that no token stands where the guide's words are (a tenant named
        like a word of the guide). None too when the scrubbed new label holds a redaction token
        (recording.redaction_tokens, #211): tenant or personal data never goes into a guide.
        act_on_label asks not_proposed first, which says why. None as well when the new label is the
        old one plus a decoration of the Portal's (decide.DECORATIONS, #244): the learner sees the
        guide's label on screen, not the accessible name."""
        if decoration_of(new_label, old_label) is not None:
            return None
        new_label = scrub(new_label, self.redactor, self.secrets)
        guide_lines = (Path(self.args.repo_root) / self.steps["guide"]).read_text(encoding="utf-8-sig").splitlines()
        if redaction_tokens(new_label) or not (1 <= line <= len(guide_lines)):
            return None
        old = guide_lines[line - 1]
        new = old.replace(f"**{old_label}**", f"**{new_label}**")
        return None if new == old else {"line": line, "old": old, "new": new}

    def nothing_to_save(self, step: dict, acted_on: str) -> bool:
        """Whether a disabled commit button (COMMIT_BUTTON) has nothing to save (#209): the step has
        earlier items, and every one of them matched as 'already set', or the form it fills holds
        the guide's values already (form_unchanged, #342: 1.3.1 searches first). A disabled button
        after any real change stays unknown."""
        if not COMMIT_BUTTON.match(acted_on.strip()):
            return False
        earlier = [r for r in self.records if r["step"] == step["id"] and r["kind"] != "screenshot"]
        return ((bool(earlier) and all(r["outcome"] == "match" and r["observed"] == "already set" for r in earlier))
                or self.form_unchanged(step))

    def not_proposed(self, step: dict, decision: Decision, label: str) -> str | None:
        """Why a misleading or cosmetic drift of the guide's `label` proposes no guide edit, for
        the record's 'notProposed' and the summary's 'not proposed' (#211); None when it proposes
        one (proposed_edit). The first that applies, in this order:

          - the person used the element as a workaround ('w <number>', decide.py), not as the
            guide's element: WORKAROUND_REASON
          - the step has a record in category WRONG_BLADE (#207) written before this drift: it
            started on another blade than its recorded one, or no form was open for a form's
            first field; what the Portal showed there says nothing about the guide's labels
          - the step is excused (check_start: the first one after a resume or --from-step, after
            a step the recording skips, or after one skipped with 's'), whether or not a blade is
            recorded to compare with: the blades the guide opened before it are not open
          - the Portal's name, scrubbed, holds a redaction token: the element carries the
            tenant's name, an id or an address, which never goes into a guide: TOKEN_REASON
          - the Portal's name is the guide's label plus a decoration (decide.DECORATIONS, #244),
            which the screen does not show: DECORATION_REASON. The lookup and the deciders take
            such a name for the guide's element, so no drift of one reaches here but a workaround;
            this keeps a decoration out of the guide whatever decided the drift"""
        if decision.workaround:
            return WORKAROUND_REASON
        if any(r["step"] == step["id"] and r.get("category") == WRONG_BLADE for r in self.records):
            return f"the Portal was not where the guide leads in this step ({WRONG_BLADE})"
        excuse = self.excused.get(step["id"])
        if excuse is not None:
            return f"the step started where the run, not the guide, left the Portal ({excuse})"
        tokens = redaction_tokens(scrub(decision.name, self.redactor, self.secrets))
        if tokens:
            return TOKEN_REASON.format(token=tokens[0])
        decoration = decoration_of(decision.name or "", label)
        if decoration is not None:
            return DECORATION_REASON.format(what=decoration.what)
        return None

    # -- one step --------------------------------------------------------------------------

    def open_blade(self) -> str | None:
        """The blade the Portal shows (view_blade of the redacted view, Redactor.view_url); None
        for a closed window, a page off the Portal, and a view that cannot be kept without tenant
        or personal data."""
        if self.page.is_closed():
            return None
        address = urlsplit(self.page.url)
        if f"{address.scheme}://{address.netloc}" != PORTAL:
            return None
        return view_blade(self.redactor.view_url(self.page.url))

    def settled_blade(self) -> str | None:
        """The blade the Portal shows once two readings SETTLE_MS apart agree: after a Create or
        Save the address changes a moment after the click (#207). None when it does not settle
        within FIND_TIMEOUT_MS, or the view cannot be named."""
        blade = self.open_blade()
        for _ in range(FIND_TIMEOUT_MS // SETTLE_MS):
            self.page.wait_for_timeout(SETTLE_MS)
            again = self.open_blade()
            if again == blade:
                return blade
            blade = again
        return None

    def check_start(self, step: dict) -> str | None:
        """Before the step's first item (#207): compare the blade the Portal shows (open_blade)
        with the one the recording says the step starts on (start_blade, same_blade), for up to
        FIND_TIMEOUT_MS, as the address changes a moment after the previous step's last click.
        When it never matches, write misleading drift in category WRONG_BLADE ('the step starts
        on X, the Portal is on Y; the guide does not say how to get there') and ask the person to
        bring the Portal to X and press Enter; the recorded blade stays. A step in `excused` (the
        first one after a resume, after a step the recording skips, or after one the person
        skipped with 's') is asked about the same way, with the reason and without a record: the
        guide is not at fault there.

        Sets start_accounted only when it asked about a mismatch (with a record, or excused), so
        that find_form does not report the same cause again at the first item; a matching or
        unrecorded blade leaves a missing form there to be reported. Returns the blade to record
        once the first item has gone through: the settled one (settled_blade) when the recording
        has none yet; None when it has one, the open blade cannot be named, the step follows a
        skipped step (`unrecorded`: the blade would depend on the skip), or the step starts
        anywhere (starts_anywhere), in which case nothing is compared either."""
        excuse = self.excused.get(step["id"])
        self.start_accounted = False
        acting = [item for item in step["items"] if item["kind"] != "check"]
        if not acting or starts_anywhere(acting[0]):
            return None
        recorded = start_blade(self.recording, step["id"])
        if recorded is None:
            return None if step["id"] in self.unrecorded else self.settled_blade()
        current: str | None = None

        def on_recorded() -> bool | None:
            nonlocal current
            current = self.open_blade()
            return True if current is not None and same_blade(current, recorded) else None

        if in_time(self.page, on_recorded) or current is None:
            return None
        if excuse is None:
            message = (f"the step starts on {recorded}, the Portal is on {current}; "
                       "the guide does not say how to get there")
            record = self.new_record(step, "blade", recorded)
            record.update(outcome="drift", severity="misleading", category=WRONG_BLADE, observed=message)
            self.write(record)
            print(f"\nStep {step['id']}: {message}.\nBring the Portal to {recorded}, then press Enter.")
        else:
            print(f"\nStep {step['id']} starts on {recorded}, the Portal is on {current} ({excuse}).\n"
                  f"Bring the Portal to {recorded}, then press Enter.")
        self.start_accounted = True
        self.prompt("> ")
        return None

    def run_step(self, step: dict) -> bool:
        """Perform one step; True when every item went through. A failed step keeps the view
        URL of its last good run and is not checked for its expected result. Before the first
        item the open blade is checked (check_start); once that item has gone through, with or
        without the person's help, the blade it started on is recorded when none is (#207). The
        first field acted on after anything but a field starts a form (form table rows or
        '**Label**: value' items in a row), which must be open (act_on_label's form_start)."""
        print(f"\n=== Step {step['id']}: {step['title']} ===")
        if self.page.is_closed():
            raise PageClosed("the browser window was closed")
        entry = self.step_entry(step)
        self.step_changed = False
        self.listed = None
        self.start_seen = self.check_start(step)
        step_failed = False
        in_form = False     # a field of the item before was acted on: the form is open
        position = -1       # of the item among those acted on; a check item is looked at, not acted on
        checks = 0
        for item in step["items"]:
            if item["kind"] == "check":
                # A check list is looked for on the blade reached so far (#292).
                self.check_result(step, entry, item["text"], slot=checks)
                checks += 1
                continue
            position += 1
            self.expanded = False
            self.expand_tries = 0
            self.overflow_opened = False
            self.open_list, self.list_consulted = None, False
            self.menu_opened = False
            self.filtered = set()
            self.reloaded = False
            self.refreshes = []
            self.first_item = position == 0
            skip = self.conditional_skip(step, item) if item.get("onlyIf") else None
            if skip is not None:
                records = [skip]
            elif item["kind"] == "tag":
                # Decided as a field's value is (#210): a value that is no text to type is reported.
                action, value = tag_action(self.recording, step, item)
                if action == "type":
                    record = self.new_record(step, "tag", item["name"])
                    try:
                        note = fill_tag(self.page, item["name"], value)
                        # What was typed, not the guide's; or that the grid had it already.
                        record.update(outcome="match", observed=ALREADY_SET if note == ALREADY_SET else value)
                    except (PlaywrightError, LookupError) as error:
                        record.update(outcome="unknown", observed=error_text(error))
                        if isinstance(error, LookupError) and "Tags grid not found" in str(error):
                            self.save_blade_outline(step, item, item["name"])   # the grid's shape, for the next fix
                else:
                    record = self.not_typed(step, item, "tag", item["name"], action, value)
                records = [record]
            elif item["kind"] == "alert":
                record = self.new_record(step, "field", f"{item['type']} alert")
                try:
                    record.update(outcome="match", observed=fill_alert_row(self.page, item["type"], item["percent"]))
                except (PlaywrightError, LookupError, Ambiguous) as error:
                    record.update(outcome="unknown", observed=error_text(error))
                records = [record]
            elif item["kind"] == "unread":
                # Rows the parser cannot read (parse.py, #680), or an instruction that gives no item
                # ("byHand"): the step is not gone through.
                record = self.new_record(step, "unread", item["header"])
                record.update(outcome="unknown", observed="an instruction to carry out by hand" if item.get("byHand")
                              else f"the guide's table {item['header']} is not read")
                records = [record]
            elif item["kind"] == "field":
                action, value = field_action(self.recording, step, item)
                if action == "type":
                    record = self.act_on_label(step, item, item["label"], value, form_start=not in_form)
                    in_form = True
                else:
                    record = self.not_typed(step, item, "field", item["label"], action, value)
                records = [record]
            else:
                records = []
                resources = set(item.get("resources", ()))     # indices of resource names (#199)
                picker = item.get("field")                      # the chain picks this field's value (#250)
                # The labels the guide gives a state, by index: 'Check **X**' (#296).
                states = {**{index: False for index in item.get("unchecked", ())},
                          **{index: True for index in item.get("checked", ())}}
                state_only = set(item.get("stateOnly", ()))     # set and never clicked
                labels = ([None] if picker else []) + list(item["labels"])
                unmet = (self.condition_unmet(step, item, item["labels"][0])
                         if item.get("conditional") and not picker and 0 not in resources else None)
                if unmet is not None:
                    records.append(unmet)
                    labels = []
                for index, label in enumerate(labels):
                    if label is None:
                        records.append(self.act_on_label(step, item, picker, open_field=True))
                    else:
                        index -= bool(picker)
                        # A resource that opens a picker's chain is listed in the picker: no search.
                        records.append(self.open_resource(step, item, label, at_start=(index == 0 and not picker))
                                       if index in resources
                                       else self.act_on_label(step, item, label, state=states.get(index),
                                                              state_only=index in state_only,
                                                              **({"as_tab": True} if index in item.get("tabs", ()) else {}),
                                                              from_anywhere=index == 0 and (item.get("fromAnywhere", False)
                                                                                           or " | " in label)))
                    if records[-1]["outcome"] == "unknown" or records[-1].get("severity") == "blocking":
                        break
                    if label == REFRESH:
                        self.refreshes = [time.monotonic()]
                if (item.get("filter") and labels and records[-1]["outcome"] != "unknown"
                        and records[-1].get("severity") != "blocking"):
                    records.append(self.apply_filter(step, item))
                if (item.get("only") and labels and records[-1]["outcome"] != "unknown"
                        and records[-1].get("severity") != "blocking"):
                    records.append(self.check_only(step, item))
            self.close_list()
            if item["kind"] != "field":
                in_form = False
            for record in records:
                self.write(record)
                if record["outcome"] == "unknown" or record.get("severity") == "blocking":
                    step_failed = True
            self.learn_names()
            if position == 0:
                # A workaround reached the guide's place another way: the blade the step began on
                # may not be its own (#211).
                worked_around = any(record.get("workaround") for record in records)
                if not step_failed and self.start_seen is not None and not worked_around:
                    # It went through on the blade the step started on: later runs compare with it.
                    if self.holds_name(fully_decoded(self.start_seen) or self.start_seen):
                        print(f"Not recorded: step {step['id']} start blade holds a display name seen "
                              "in this run (#320).")
                    else:
                        self.step_entry(step)["startBlade"] = self.start_seen
                        self.save_recording()
                        print(f"Recorded: step {step['id']} starts on {self.start_seen}")
                self.start_seen = None      # a later item's find_form must not change it
            if step_failed:
                break
        self.first_item = False
        if not step_failed:
            self.check_result(step, entry)
            self.record_view(step)
        self.write(self.screenshot(step))
        return not step_failed

    def check_only(self, step: dict, item: dict) -> dict:
        """The end of a 'Select **A** and **B** only' item (parse.py's "only", #745): no other
        check box or option on screen is ticked (ticked_others). A tick that is not the guide's is
        reported, not cleared: it was there before the run, and the guide's 'only' is a warning
        (4.4.3: 'Select no other permission')."""
        record = self.new_record(step, "field", f"{item['field']} only")
        try:
            extra = ticked_others(self.page, item["labels"])
        except PlaywrightError as error:
            record.update(outcome="unknown", observed=error_text(error))
            return record
        if extra:
            record.update(outcome="unknown", observed=f"also ticked, the guide says only {', '.join(item['labels'])}: "
                                                      + ", ".join(extra))
        else:
            record.update(outcome="match", observed=f"no other option ticked than {', '.join(item['labels'])}")
        return record

    def apply_filter(self, step: dict, item: dict) -> dict:
        """The rest of Cost analysis's 'Add filter' item (parse.py's "filter", #718), after its
        property was chosen: the tag name from the 'Selection' list (when the guide names one), the
        value ticked in the 'Select a filter value' list, then the check mark that applies the
        filter. The Portal opens each list on its own once the choice before it is made, so a combo
        box that says it is expanded is not clicked (that would close it); each pick is an item
        label looked for in the list (act_on_label)."""
        wanted = item["filter"]
        record = self.new_record(step, "action", f"filter {wanted['value']}")
        try:
            for box, label in ((FILTER_NAME_BOX, wanted.get("name")), (FILTER_VALUE_BOX, wanted["value"])):
                if label is None:
                    continue
                def look(expanded: bool, box=box) -> Locator | None:
                    return unique_visible(self.page, lambda f: f.get_by_role("combobox", name=box, expanded=expanded))

                combo = in_time(self.page, lambda: look(True), SETTLE_MS)
                if combo is None:       # not opened by itself: the combo box is clicked open
                    combo = in_time(self.page, lambda: look(False))
                    if combo is not None:
                        click_target(combo).click(timeout=FIND_TIMEOUT_MS)
                        self.page.wait_for_timeout(SETTLE_MS // 2)
                if combo is None:
                    self.save_list_tree(step, item, list_tree(self.page, None))
                    record.update(outcome="unknown", observed=f"no combo box named '{box.pattern}' on screen")
                    return record
                self.open_list, self.list_consulted = combo, True
                # No state: a ticked option is renamed (' skycraft'), so reading its state back loses it.
                picked = self.act_on_label(step, item, label)
                if picked["outcome"] == "unknown":
                    return picked
                if box is FILTER_NAME_BOX:
                    self.close_list()
            # The list of ticked values stays open; the check mark beside the filter applies it.
            self.open_list, self.list_consulted = None, False
            apply = unique_visible(self.page, lambda f: f.locator(FILTER_APPLY))
            if apply is None:
                self.save_list_tree(step, item, list_tree(self.page, None))
                record.update(outcome="unknown", observed="the check mark that applies the filter is not on screen")
                return record
            # The first click may only close the list of values (the Portal answers late), so the
            # check mark is clicked until it is gone: the filter is applied when its pill closes.
            for _ in range(3):
                self.page.wait_for_timeout(SETTLE_MS // 2)
                apply = unique_visible(self.page, lambda f: f.locator(FILTER_APPLY))
                if apply is None:
                    break
                click_target(apply).click(timeout=FIND_TIMEOUT_MS)
                self.page.wait_for_timeout(SETTLE_MS // 2)
            else:
                record.update(outcome="unknown", observed="the filter was not applied: its check mark is still on screen")
                return record
            self.step_changed = True
            record.update(outcome="match", observed="applied")
        except (PlaywrightError, Ambiguous) as error:
            record.update(outcome="unknown", observed=error_text(error))
        return record

    def find_in_reopened(self, opener: Locator, label: str) -> Locator | None:
        """The option `label` of the list `opener` opened for the item before (Runner.listed, #714:
        1.3.18's 'Open the VIEW menu and explore: Cost by resource, Cost by service, Daily costs' is
        three picks from one list, which closes after each). The list is opened again when it is
        closed. None when it does not hold `label`: the picks have ended, the list is closed again
        and forgotten, and the label is looked for on screen as before. Whether the list is open is
        told by an option of that name on screen, as a control may name no popup, so an open list
        is never clicked shut."""
        reopened = False
        try:
            found = find_option(self.page, opener, label)
            if found is None:
                click_target(opener).click(timeout=FIND_TIMEOUT_MS)
                self.page.wait_for_timeout(SETTLE_MS)
                reopened = True
                found = find_in_list(self.page, opener, label)
            if found is None:
                self.listed = None
                if reopened:
                    opener.press("Escape", timeout=FIND_TIMEOUT_MS)
            return found
        except (PlaywrightError, Ambiguous):     # the list or the page moved on
            self.listed = None
            return None

    def close_list(self) -> None:
        """At the end of an item: close the list its first label opened (Runner.open_list) when it
        is still open (it names a popup that is on screen, or says aria-expanded), with Escape on
        its combo box, so the next tab click is not intercepted by it (#342). A list is left as it
        is when no later label of the item was looked for in it (list_consulted): the item's last
        label opened it, and the next item picks from it. The reset is the item's start."""
        element, consulted = self.open_list, self.list_consulted
        self.open_list, self.list_consulted = None, False
        if element is not None and not consulted:
            self.listed = element
        if element is None or not consulted:
            return
        close_if_open(self.page, element)

    def not_typed(self, step: dict, item: dict, kind: str, label: str, action: str, value: str) -> dict:
        """The record of a field or tag item whose value the runner does not type (field_action,
        tag_action: `action` is not 'type'): for 'skip' a match, a field 'left as is' and a tag
        'left out' (no tag is added); else unknown, with what the recording needs so that the value
        is typed."""
        record = self.new_record(step, kind, label)
        if action == "skip":
            record.update(outcome="match", observed=f"left {'out' if kind == 'tag' else 'as is'}: {value}")
        elif action == "instruction":     # the guide's own text: no tenant data
            record.update(outcome="unknown", observed=f"value '{item['value']}' is an instruction, not text to "
                                                     f"type; add a valueOverride for this {kind} to the recording")
        else:
            record.update(outcome="unknown", observed=f"value '{value}' has an unresolved [token]; add a "
                                                     "placeholder or a valueOverride to the recording")
        return record

    # -- results ---------------------------------------------------------------------------

    def record_view(self, step: dict) -> None:
        """Keep the view `step` ended on in the recording (redacted: Redactor.view_url), where a
        resume finds it for the step after it. Called when the step went through, and when the
        person finished it by hand ('c'), so that a step done by hand leaves a view too (#206).
        The recording is left as it is for a closed window (its address is the last one it
        showed) and for a page off the Portal (a sign-in page). A Portal view that cannot be kept
        without tenant or personal data (view_url gives None) is recorded as None, so that a
        resume does not open the view an older run ended on."""
        if self.page.is_closed():
            return
        address = urlsplit(self.page.url)
        if f"{address.scheme}://{address.netloc}" != PORTAL:
            return
        view = self.redactor.view_url(self.page.url)
        if view is not None and self.holds_name(fully_decoded(view) or view):
            print(f"Not recorded: the view step {step['id']} ended on holds a display name seen in this "
                  "run (#320).")
            view = None
        self.step_entry(step)["viewUrl"] = view
        self.save_recording()

    def new_record(self, step: dict, kind: str, label: str | None) -> dict:
        return {"runId": self.args.run_id, "at": now(), "lab": self.steps["lab"], "step": step["id"],
                "kind": kind, "label": label, "outcome": None, "severity": None, "category": None,
                "skippedBecause": None, "observed": None, "proposedEdit": None, "notProposed": None,
                "workaround": False, "screenshot": f"Step-{step['id']}.png"}

    def scrubbed(self, record: dict) -> dict:
        """`record`, changed in place, with its free text as a run log keeps it (#212): 'observed',
        the field that carries what an error, the Portal, a decider or the person said, becomes
        its first line without a Playwright call log, with typed secrets, tenant data and object
        ids replaced by tokens (recording.scrub), the text the failure prompt shows. Scrubbing
        twice changes nothing. The other fields are the run's own words, the guide's text, or
        text redacted when it was taken (a result's text, a blade); a proposed edit's new label is
        scrubbed when it is made (proposed_edit). A record carries no candidate list: the rejected
        candidates go to the recording, filtered (rejected_candidates)."""
        if record.get("observed") is not None:
            record["observed"] = scrub(record["observed"], self.redactor, self.secrets)
        return record

    def conditional_skip(self, step: dict, item: dict) -> dict | None:
        """The 'skipped' record of an item the guide makes conditional on a tab ('Only if the
        wizard shows an Assignment type tab', parse.py's "onlyIf", #745) when the wizard shows no
        such tab (tab_missing); None otherwise, and the item is performed as any other. The tab is
        absent in a tenant without the licence that adds it (Entra ID Free has no Assignment type
        tab), so the guide's case is not exercised there: the summary lists it under 'skipped'.
        No question is asked and nothing is a drift."""
        gate = item["onlyIf"]
        label = item.get("label") or item["labels"][0]
        if "absent" in gate:
            name = gate["absent"]
            if item["line"] == gate["lead"]:     # decided once, at the lead: the pane its click opens hides the list
                self.listed_before[step["id"], gate["lead"]] = in_time(
                    self.page, lambda: resource_listed(self.page, name) or None, ms=SETTLE_MS) is not None
            if not self.listed_before.get((step["id"], gate["lead"])):
                return None
            why = f"conditional, resource already exists: '{name}' is listed"
        else:
            tab = gate["tab"]
            if not tab_missing(self.page, tab):
                return None
            why = f"conditional, not present in this tenant: the wizard shows no '{tab}' tab"
        record = self.new_record(step, item["kind"], label)
        record.update(outcome="skipped", skippedBecause=step["id"], category=CONDITIONAL_SKIP, observed=why)
        print(f"The guide's condition for '{label}' does not hold ({why.split(': ', 1)[-1]}): going on.")
        return record

    def confirmed_next_to(self, element: Locator, name: str, near: str) -> Locator | None:
        """The destructive control `element` once a person confirms that it is the one next to `near`,
        else None; no answer is a no. No page structure proves it (a missing key1 button leaves key2's
        as the only one, #745), so the runner never clicks such a control on its own. The locator
        returned finds only the element that was shown, and None is returned when that element went
        away or its surroundings changed while the person was asked. A text shown without `near` names
        no resource, so nobody is asked and None is returned."""
        def masked(text: str) -> str:
            return mask_long_codes(scrub(mask_long_codes(text, self.secrets), self.redactor, self.secrets, whole=True))

        try:
            found = pinned(self.page, element)
            around = found.evaluate(AROUND_JS, timeout=FIND_TIMEOUT_MS) if found else None
        except PlaywrightError:
            return None
        if found is None:
            return None
        shown = masked(around)[:AROUND_SHOWN]
        if near.casefold() not in around.casefold() or masked(near).casefold() not in shown.casefold():
            print(scrub(f"The text beside '{name}' does not name '{near}': nothing is clicked. It says: {shown}",
                        self.redactor, self.secrets, whole=True))
            return None
        print(scrub(f"The guide says '{name}' next to '{near}'. The control found is in: {shown}",
                    self.redactor, self.secrets, whole=True))
        question = scrub(f"Is this the one next to '{near}'? y clicks it, anything else does not > ",
                         self.redactor, self.secrets, whole=True)
        if (self.prompt(question) or "").lower() != "y":
            return None
        try:
            if found.evaluate(AROUND_JS, timeout=FIND_TIMEOUT_MS) == around:
                return found
        except PlaywrightError:
            pass
        print("The page changed while you were asked: nothing is clicked.")
        return None

    def condition_unmet(self, step: dict, item: dict, label: str) -> dict | None:
        """For a conditional item ('If the review page opens without an error, click **Create**',
        1.3.6; parse.CONDITIONAL): the record of an item whose condition does not hold, a match
        nobody is asked about, only when its first label is on screen within FIND_TIMEOUT_MS and
        greyed out (stays_disabled). In run 20261017-123546 Review + create failed validation at
        once, as the guide says it may, and Create stayed greyed out. Otherwise None, and the item
        is performed as any other: a missing or renamed label, an ambiguous one or a browser
        error is no evidence about the condition, so the item's own lookup reports it."""
        try:
            element = in_time(self.page, self.looking_for(label, item["kind"], within_of(item, label),
                                                          row=row_of(item, label), near=next_to_of(item, label)))
            if element is None or not stays_disabled(self.page, element):
                return None
        except (PlaywrightError, LookupError):
            return None
        return self.unmet_record(step, item, label, f"'{label}' is greyed out")

    def unmet_record(self, step: dict, item: dict, label: str, why: str) -> dict:
        record = self.new_record(step, item["kind"], label)
        record.update(outcome="match", observed=f"{CONDITION_UNMET}: {why}")
        print(f"The guide's condition for '{label}' does not hold ({why}): going on.")
        return record

    def form_unchanged(self, step: dict) -> bool:
        """Whether the form `step` is filling holds the guide's values already: the step's records
        since its last one of another kind are tag or field records, at least one, every one of
        them ALREADY_SET. Its 'Apply' or 'Save' is then greyed out with nothing to save, which the
        guide says (1.3.1: the groups carry the tags already), so a disabled one is no failure."""
        form = []
        for record in reversed(self.records):
            if record["step"] != step["id"] or record["kind"] not in ("tag", "field"):
                break
            form.append(record)
        return bool(form) and all(record["observed"] == ALREADY_SET for record in form)

    def write(self, record: dict) -> None:
        """Scrub `record` (scrubbed), keep it for the summary and append it to results.jsonl."""
        self.records.append(self.scrubbed(record))
        self.append(record)

    def append(self, record: dict) -> None:
        """Append one line to results.jsonl, which is never rewritten."""
        with self.results_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    def drop_attempt(self, step: dict) -> None:
        """Forget what an earlier attempt of `step` found, before the step is redone or skipped
        in its place: a step redone after -Resume ('n'), or one in flight or completed that the
        recording skips since. Called only once the resume has its answers, so a run that does
        not start writes no marker. results.jsonl keeps every attempt, so when the earlier
        attempt left records, a marker (kind REDO) is appended first (#222): a later resume
        drops the step's records before its last marker (earlier_results) and does not count
        the old attempt again once the step is completed. The marker has no free text, so
        scrubbing leaves it as it is, and it never enters self.records: no prompt, check or
        summary sees it."""
        if not any(r["step"] == step["id"] for r in self.records):
            return
        marker = self.new_record(step, REDO, None)
        marker["screenshot"] = None
        self.append(marker)
        self.records = [r for r in self.records if r["step"] != step["id"]]

    def check_result(self, step: dict, entry: dict, text: str | None = None, slot: int | None = None) -> None:
        """Look for the step's Expected Result on screen; with `text` and `slot`, for the text of
        the check list that is the slot-th check item of the step (#292), on the blade the step
        has reached at that item. A slot keeps its recorded text under entry['checks'] and is asked
        about once, as the Expected Result is."""
        shown = text if slot is not None else step.get("expected")
        if not shown:
            return
        key = "result" if slot is None else f"check{slot}"
        held = entry["result"] if slot is None else entry.get("checks", {}).get(key)
        if held is None and key not in entry.get("asked", []):
            print(f'{"Expected Result" if slot is None else "Check list"}: "{shown}"')
            # The recording is public (#212): a text it cannot keep (recordable) is asked again.
            while True:
                answer = self.prompt("Text to look for on screen (Enter = not observable): ")
                if answer is None:          # input closed: ask again next time
                    return
                if not answer:
                    break
                if not self.recordable(answer):
                    print("That text holds an id, an address or a secret, which the recording cannot keep; "
                          "type a shorter text, or press Enter if it is not observable.")
                # Text the guide's own check list or Expected Result holds is public already (#654).
                elif (words := self.held_words(answer)) and answer.strip().casefold() not in shown.casefold():
                    print(f"That text holds a display name seen in this run (its words '{' '.join(words)}'), "
                          "which the recording cannot keep; type a shorter text, or press Enter if it is "
                          "not observable.")
                else:
                    break
            held = {"text": self.redactor.redact(answer)} if answer else None
            if slot is None:
                entry["result"] = held
            else:
                entry.setdefault("checks", {})[key] = held
            entry.setdefault("asked", []).append(key)
            self.save_recording()
        if not held:
            return
        record = self.new_record(step, "result" if slot is None else "check", held["text"])
        # Presence, not a unique element: a created group's name shows in the list and the
        # breadcrumb at once, and either proves the result. The Portal often shows the result a
        # few seconds after the last click (a notification, a refreshed list), so keep looking.
        text = self.redactor.restore(held["text"])

        def shown_within(seconds: float) -> bool:
            deadline = time.monotonic() + seconds
            found = text_on_screen(self.page, text)
            while not found and time.monotonic() < deadline:
                self.page.wait_for_timeout(500)
                found = text_on_screen(self.page, text)
            return found

        waited: float | None = None
        in_bell = False
        in_tab = None
        try:
            found = shown_within(RESULT_TIMEOUT_S)
            if not found:
                # A deployment still running is waited for, then the text looked for again (#328).
                waited, shown = self.wait_for_deployment(
                    "the Expected Result", lambda: True if text_on_screen(self.page, text) else None)
                found = bool(shown) or (waited is not None and shown_within(RESULT_TIMEOUT_S))
            if not found and BELL_IN_GUIDE.search(step.get("expected") or ""):
                found = in_bell = self.look_in_bell(text)
            if not found and slot is None and (named := TAB_IN_RESULT.match(step.get("expected") or "")):
                in_tab = named.group(1)
                found = self.open_tab(in_tab) and shown_within(RESULT_TIMEOUT_S)
        except PlaywrightError as error:
            record.update(outcome="unknown", observed=error_text(error))
            self.write(record)
            return
        except DeploymentStopped as error:
            record.update(outcome="unknown", observed=str(error))
            self.write(record)
            return
        missing = f"text not on screen within {RESULT_TIMEOUT_S} s"
        if waited is not None:
            missing += (f", {duration(waited)} of waiting for a deployment, "
                        f"and {RESULT_TIMEOUT_S} s after it ended")
        record.update(outcome="match" if found else "drift", severity=None if found else "misleading",
                      observed=("found in the notification bell" if in_bell else
                                f"found on the {in_tab} tab" if in_tab else None) if found else missing)
        self.write(record)

    def open_tab(self, name: str) -> bool:
        """Click the one visible tab named `name` that is not selected; False when there is none."""
        try:
            tab = unique_visible(self.page, lambda f: f.get_by_role("tab", name=name, exact=True))
        except Ambiguous:
            return False
        if tab is None or option_selected(tab):
            return False
        click_target(tab).click(timeout=FIND_TIMEOUT_MS)
        return True

    def look_in_bell(self, text: str) -> bool:
        """Open the Notifications pane, look for `text` in it for BELL_LOOK_S, and close the pane
        again (Escape); False when the top bar has no such button (#710)."""
        bell = find_exact(self.page, BELL_BUTTON)
        if bell is None:
            return False
        click_target(bell).click(timeout=FIND_TIMEOUT_MS)
        try:
            deadline = time.monotonic() + BELL_LOOK_S
            found = text_on_screen(self.page, text)
            while not found and time.monotonic() < deadline:
                self.page.wait_for_timeout(500)
                found = text_on_screen(self.page, text)
            return found
        finally:
            self.page.keyboard.press("Escape")

    def screenshot(self, step: dict) -> dict:
        path = self.run_dir / f"Step-{step['id']}.png"
        self.page.screenshot(path=str(path), full_page=False)
        record = self.new_record(step, "screenshot", None)
        # A missing resource is no drift of the guide, and a wrong blade is a navigation the guide
        # leaves out, not a blade it shows: neither makes the guide's images stale. Nor does a drift
        # that proposes no guide edit because the guide is not at fault (#318): a workaround, a step
        # that started on the wrong blade, an excused start, a decoration. A drift held back for its
        # token reason stays: the Portal really differs from the guide there.
        drifted = any(r["step"] == step["id"] and r["outcome"] == "drift"
                      and r.get("category") not in (MISSING_RESOURCE, WRONG_BLADE)
                      and guide_at_fault(r) for r in self.records)
        if step["images"] and drifted:
            record.update(outcome="drift", category="stale", observed=", ".join(step["images"]))
        else:
            record.update(outcome="match")
        return record

    def skip_step(self, step: dict, because: str, reason: str | None = None,
                  category: str | None = None) -> None:
        """A 'skipped' record. because: the step whose failure caused the skip, or the step
        itself when the person skipped it (on resume, or after it failed) or the recording does
        (category RECORDED_SKIP). reason: why the person or the recording skipped the step, kept
        as observed; on resume there is none."""
        record = self.new_record(step, "action", None)
        record.update(outcome="skipped", skippedBecause=because, observed=reason, category=category)
        self.write(record)

    # -- state and resume -------------------------------------------------------------------

    def save_state(self, completed: list[str], in_flight: str | None, finished: bool = False) -> None:
        """completed: steps done (or deliberately skipped) that a resume passes over. in_flight:
        the step a resume starts at: the step being performed, or the step that failed.
        finished: the run ended normally, so there is nothing to resume. logDir: the absolute
        --log-dir, so that Invoke-GuideDrift.ps1 -Resume finds this run's folder again whatever
        -LogDirectory it is given."""
        write_json(self.args.state, {"runId": self.args.run_id, "lab": self.steps["lab"],
                                     "completed": completed, "inFlight": in_flight,
                                     "finished": finished, "logDir": str(Path(self.args.log_dir).resolve())})

    def start_view(self, portal: list[dict], index: int, skipped: tuple[str, ...] = ()) -> tuple[str | None, str | None]:
        """The view portal[index] starts from: (the id of the last step performed before it, the
        view the recording keeps for that step or None). (None, None) when no step comes before
        it. A step the recording skips never moved the Portal, so the step before it is taken
        instead (#200). So is a step in `skipped` (skipped with 's' at the resume prompt) that has
        no view of its own: it failed, so it never recorded one, and the guide's next step most
        likely starts where it started."""
        while index > 0:
            before = portal[index - 1]["id"]
            if skip_reason(self.recording, before) is None and (
                    before not in skipped or self.recording["steps"].get(before, {}).get("viewUrl")):
                break
            index -= 1
        if index == 0:
            return None, None
        previous = portal[index - 1]["id"]
        return previous, self.recording["steps"].get(previous, {}).get("viewUrl")

    def view_problem(self, view: str) -> str | None:
        """Why a recorded view cannot be opened as an address in this run, for the person; None
        when it can. A recording is data, and the run only ever goes to the Portal."""
        restored = self.redactor.restore(view)
        parts = urlsplit(restored)
        if "<id>" in view:
            return "it names an object by id, which the recording leaves out"
        token = UNFILLED_TOKEN.search(parts.fragment)
        if token:
            return (f"it keeps {token.group(0)}, which this run cannot fill in "
                    f"(is the environment variable set?)")
        if (f"{parts.scheme}://{parts.netloc}" != PORTAL or parts.path not in ("", "/") or parts.query
                or not parts.fragment or parts.fragment.startswith("@")):
            return "it is no Portal view the run can open"
        return None

    def view_address(self, view: str) -> str | None:
        """The address that opens a recorded view in this run's tenant: the view with the tenant
        data restored and the tenant pinned, as open_portal() pins it. None when view_problem()
        names a reason it cannot be opened."""
        if self.view_problem(view) is not None:
            return None
        return f"{PORTAL}/#@{self.args.tenant_id}/{urlsplit(self.redactor.restore(view)).fragment}"

    def bring_to_view(self, portal: list[dict], index: int, passed: str = "",
                      skipped: tuple[str, ...] = ()) -> bool:
        """Before portal[index], the first step a resumed run (or one started with --from-step)
        performs: its browser is new and shows the Microsoft Entra ID overview, not the view the
        step starts from (#206; start_view, with the steps skipped at the resume prompt). Opens
        that view when the recording keeps one that can be opened (view_address); otherwise says
        what to bring the Portal to and why the run cannot. Then waits for Enter either way: the
        recording keeps no query string, and a view opened on its own has none of the blades the
        guide opened before it. False when input is closed.

        When the recording keeps the blade the step starts on (#207), the message names it too,
        and the step is excused (check_start): a blade that differs after this prompt is asked
        about again, but is no drift of the guide."""
        step = portal[index]
        previous, view = self.start_view(portal, index, skipped)
        head = f"\nStarting at step {step['id']} ({step['title']}){passed}."
        blade = start_blade(self.recording, step["id"])
        if blade is not None:
            head += f" It starts on {blade}."
        self.excused[step["id"]] = ("the browser of this run is new: the blades the guide opened before "
                                    "the step are not open")
        if previous is None:
            print(f"{head} No step of the lab comes before it, so it starts where a new run does, on "
                  f"the view the browser opened: check the Portal shows it, then press Enter.")
        elif view is None:
            print(f"{head} No view is recorded for step {previous}, the step before it, so the run cannot "
                  f"open it: bring the Portal to where step {previous} ends in the guide, then press Enter.")
        else:
            why = self.view_problem(view)
            if why is None:
                try:
                    self.page.goto(self.view_address(view), wait_until="domcontentloaded")
                except PlaywrightError as error:
                    why = f"opening it failed: {one_line(str(error)) or type(error).__name__}"
                else:
                    print(f"{head} Opened the view step {previous} ended on:\n  {view}\n"
                          f"Check the Portal shows it, then press Enter. The recording keeps no query "
                          f"string, and the blades the guide opened before it are not open: if the step "
                          f"needs them, bring the Portal there by hand first.")
                    return self.prompt("> ") is not None
            if blade is not None and self.open_start_blade(head, step, previous, why, blade):
                return self.prompt("> ") is not None
            print(f"{head} Bring the Portal to the view step {previous} ended on, then press Enter "
                  f"(the run cannot open it: {scrub(why, self.redactor, self.secrets)}):\n  {view}")
        return self.prompt("> ") is not None

    def open_start_blade(self, head: str, step: dict, previous: str, why: str, blade: str) -> bool:
        """Open the blade the recording says `step` starts on (#207) when the view `previous` ended
        on cannot be opened (#614: step 1.3.8's names the subscription by id, while 1.3.9's
        Assignments blade names nothing). False when that blade cannot be opened either."""
        view = f"{PORTAL}/#view/{blade}"
        address = self.view_address(view)
        if address is None:
            return False
        try:
            self.page.goto(address, wait_until="domcontentloaded")
        except PlaywrightError:
            return False
        print(f"{head} Opened the blade step {step['id']} starts on, as the view step {previous} ended on "
              f"cannot be opened ({scrub(why, self.redactor, self.secrets)}):\n  {view}\n"
              f"Check the Portal shows it, then press Enter.")
        return True

    # -- the run ---------------------------------------------------------------------------

    def run(self, state: dict | None = None) -> int:
        state = state or {"completed": [], "inFlight": None}
        completed = list(state.get("completed", []))
        portal = [step for step in self.steps["steps"] if step["portal"]]
        try:
            start, in_flight = start_point([s["id"] for s in portal], state, self.args.from_step, self.args.resume)
        except ValueError as error:
            print(error)
            return NOT_STARTED
        print(f"Run folder: {self.run_dir}")
        first = portal[start]
        if in_flight and skip_reason(self.recording, first["id"]) is not None:
            # Skipped in the recording since the run stopped (#200): whether it finished does not
            # matter any more. The loop below drops its stopped attempt, as a redo's is
            # (drop_attempt: results.jsonl keeps it, before a marker), and writes the recorded
            # skip; the person is asked for the view the first step that runs needs, as on any
            # other resume. Nothing is written before that answer: a run that does not start
            # leaves results.jsonl as it was.
            print(f"\nStep {first['id']} ({first['title']}) was in progress when the last run stopped; "
                  f"the recording now skips it.")
            in_flight = False
        answer = None
        if in_flight:
            print(f"\nStep {first['id']} ({first['title']}) was in progress when the last run stopped.\n"
                  f"Did step {first['id']} finish?")
            while answer not in ("y", "n", "s"):
                answer = self.prompt(self.RESUME_PROMPT)
                if answer is None:
                    print("No answer (input closed); nothing was run.")
                    return NOT_STARTED
            if answer in ("y", "s"):
                completed.append(first["id"])   # saved below, once the Portal is on the next view
        if start > 0 or self.args.resume:
            # The browser is new: the first step that runs needs the Portal brought to the view it
            # starts from (#206). Steps the recording skips are passed over (#200), and when every
            # step left is skipped or completed there is no view to bring the Portal to.
            runs = next((i for i in range(start, len(portal)) if portal[i]["id"] not in completed
                         and skip_reason(self.recording, portal[i]["id"]) is None), None)
            if runs is not None:
                skipped = [s["id"] for s in portal[start:runs] if skip_reason(self.recording, s["id"]) is not None]
                passed = ("" if not skipped else f" (the recording skips step {skipped[0]})" if len(skipped) == 1
                          else f" (the recording skips steps {', '.join(skipped)})")
                if not self.bring_to_view(portal, runs, passed, (first["id"],) if answer == "s" else ()):
                    print("No answer (input closed); nothing was run.")
                    return NOT_STARTED
        if answer in ("y", "s"):
            if answer == "s":
                self.skip_step(first, first["id"])
            self.save_state(completed, None)
        for step in portal:
            # Completed in an earlier part, and skipped in the recording since (#200): the skip
            # wins over what the step found, which is dropped as a redo's is (#222), and the step
            # is listed as skipped by the recording. One listed so already is left as it is.
            reason = skip_reason(self.recording, step["id"])
            mine = [r for r in self.records if r["step"] == step["id"]]
            if (step["id"] in completed and reason is not None
                    and not (mine and all(r["category"] == RECORDED_SKIP for r in mine))):
                self.drop_attempt(step)
                self.skip_step(step, step["id"], reason, category=RECORDED_SKIP)
        for step in portal[start:]:
            if step["id"] in completed:
                continue
            reason = skip_reason(self.recording, step["id"])
            if reason is not None:
                # Never performed (#200), so it comes before an ended lab's 'because step X
                # failed': the recording's reason is why the step is not checked either way. A
                # step in flight when the run stopped drops that attempt first (#222).
                self.drop_attempt(step)
                self.skip_step(step, step["id"], reason, category=RECORDED_SKIP)
                completed.append(step["id"])
                self.save_state(completed, self.first_failure)     # an ended lab keeps its step in flight
                continue
            if self.first_failure:
                self.skip_step(step, self.first_failure)
                continue
            before = portal.index(step) - 1
            if before >= 0 and skip_reason(self.recording, portal[before]["id"]) is not None:
                # Its blade depends on whether the step before it runs: neither compared as the
                # guide's fault nor recorded (#207).
                self.excused.setdefault(step["id"], f"the recording skips step {portal[before]['id']}, "
                                                    "the step before it")
                self.unrecorded.add(step["id"])
            self.save_state(completed, step["id"])
            # A step redone after -Resume replaces what its stopped attempt found (its screenshot
            # is overwritten too); results.jsonl keeps both attempts, with a marker between them
            # so that a later resume does not count the old one again (drop_attempt, #222).
            self.drop_attempt(step)
            if self.run_step(step):
                completed.append(step["id"])
                self.save_state(completed, None)
                continue
            answer = self.ask_after_failure(step)
            reason = self.ask_skip_reason() if answer == "s" else None
            if answer == "s" and reason is None:    # input closed: nobody is there to go on
                answer = "e"
            if answer == "c":
                self.record_view(step)          # where the person finished it, for a resume (#206)
                record = self.new_record(step, "action", None)
                record.update(outcome="match", observed="done by hand")
                self.write(record)
                completed.append(step["id"])
                self.save_state(completed, None)
            elif answer == "s":
                # Its findings stay counted; a resume passes over it, as over a step skipped there.
                self.skip_step(step, step["id"], self.redactor.redact(reason))
                completed.append(step["id"])
                self.save_state(completed, None)
                after = portal.index(step) + 1
                if after < len(portal):
                    # The Portal is wherever the failed step left it: the next step's start is no
                    # fault of the guide, and its blade is not recorded (#207).
                    self.excused.setdefault(portal[after]["id"], f"step {step['id']} was skipped after it failed")
                    self.unrecorded.add(portal[after]["id"])
            elif answer == "e":
                self.first_failure = step["id"]     # the state keeps it in flight
            else:
                self.finish()
                print(f"\nStopped at step {step['id']}. Progress is in {self.args.state}; re-run with -Resume.")
                return ABORTED
        self.save_state(completed, self.first_failure, finished=True)
        return self.finish()

    def ask_after_failure(self, step: dict) -> str:
        """'c' (done by hand), 's' (skip this step), 'e' (end the lab: skip the rest) or 'q'
        (stop, keep the state). Closed input means nobody is there to finish the lab by hand:
        'e'. The reasons are printed first, one line per record of the step that is not a
        match, redacted: results.jsonl is not where the person looks."""
        print(f"\nStep {step['id']} did not go through:")
        for r in self.records:
            if r["step"] == step["id"] and r["outcome"] != "match":
                outcome = f"{r['outcome']} ({r['severity']})" if r.get("severity") else r["outcome"]
                observed = (str(r["observed"]).strip().splitlines() or [""])[0] if r.get("observed") else "-"
                what = f"{r['kind']} '{r['label']}'" if r.get("label") else r["kind"]
                print(self.redactor.redact(f"  {what}: {outcome}: {observed}"))
        print("What now?")
        while True:
            answer = self.prompt(self.FAILURE_PROMPT)
            if answer is None:
                return "e"
            if answer in ("c", "s", "e", "q"):
                return answer
            print("Answer c, s, e or q.")

    def ask_skip_reason(self) -> str | None:
        """Why the person skips a step that failed ('no spare licences in this tenant'), for the
        summary; asked again while empty. None when input is closed."""
        while True:
            reason = self.prompt(self.REASON_PROMPT)
            if reason is None or reason:
                return reason
            print("A reason is needed: the summary says why the step was not checked.")

    def finish(self) -> int:
        """Write summary.md from the records and print it; returns the exit code. The records
        are scrubbed already (write, earlier_results); scrubbing them again changes nothing and
        keeps the summary as safe to share as results.jsonl whichever way a record came in."""
        by_severity: dict[str, list[dict]] = {"blocking": [], "misleading": [], "cosmetic": []}
        unknown, skipped, stale, edits = [], [], [], []
        held: list[tuple[dict, str]] = []     # drifts that propose no edit, and why (#211)
        for r in map(self.scrubbed, self.records):
            if r["outcome"] == "drift" and r["severity"]:
                by_severity[r["severity"]].append(r)
            elif r["outcome"] == "drift" and r["category"] == "stale":
                stale.append(r)
            elif r["outcome"] == "unknown":
                unknown.append(r)
            elif r["outcome"] == "skipped":
                skipped.append(r)
            if r.get("notProposed"):
                held.append((r, r["notProposed"]))
            elif r.get("proposedEdit"):
                # A record written before #211, reloaded on -Resume, may propose an edit that brings
                # a token into the guide, and one written before #244 an edit that only decorates
                # the label: held back here, as not_proposed would have.
                old = set(redaction_tokens(r["proposedEdit"]["old"]))
                added = [token for token in redaction_tokens(r["proposedEdit"]["new"]) if token not in old]
                decoration = decoration_of(r["observed"] or "", r["label"] or "")
                if added:
                    held.append((r, TOKEN_REASON.format(token=added[0])))
                elif decoration is not None:
                    held.append((r, DECORATION_REASON.format(what=decoration.what)))
                else:
                    edits.append(r)
        lines = [f"# Guide drift run {self.args.run_id} - lab {self.steps['lab']}", ""]
        for severity, items in by_severity.items():
            lines.append(f"## {severity} ({len(items)})")
            lines += [self.drift_line(r) for r in items] or ["- none"]
            lines.append("")
        lines.append(f"## unknown ({len(unknown)})")
        lines += [f"- step {r['step']} {r['kind']} **{r['label']}**: {r['observed']}" for r in unknown] or ["- none"]
        lines.append("")
        # Matches, so not counted in the exit code, but a reviewer must see them: the label was
        # on screen before the blade search too (search_outcome).
        unconfirmed = [r for r in self.records if r["outcome"] == "match" and UNCONFIRMED in (r["observed"] or "")]
        lines.append(f"## unconfirmed searches ({len(unconfirmed)})")
        lines += [f"- step {r['step']} **{r['label']}**: {r['observed']}" for r in unconfirmed] or ["- none"]
        lines.append("")
        lines.append(f"## skipped ({len(skipped)})")
        lines += [self.skipped_line(r) for r in skipped] or ["- none"]
        lines.append("")
        by_hand = [r for r in self.records if r["outcome"] == "match" and r["observed"] == "done by hand"]
        lines.append(f"## done by hand ({len(by_hand)})")
        lines += [f"- step {r['step']}" for r in by_hand] or ["- none"]
        lines.append("")
        no_portal = [s for s in self.steps["steps"] if not s["portal"]]
        lines.append(f"## no portal part ({len(no_portal)})")
        lines += [f"- step {s['id']}: {s['title']} (not checked: no UI element in the step)" for s in no_portal] or ["- none"]
        lines.append("")
        lines.append(f"## stale screenshots ({len(stale)})")
        lines += [f"- step {r['step']}: {r['observed']}" for r in stale] or ["- none"]
        lines.append("")
        review = self.screenshot_review()
        lines.append(f"## guide screenshots for review ({len(review)})")
        lines += review or ["- none"]
        lines.append("")
        lines.append(f"## proposed edits ({len(edits)})")
        for r in edits:
            e = r["proposedEdit"]
            lines += [f"- {self.steps['guide']}:{e['line']}", f"  - old: `{e['old']}`", f"  - new: `{e['new']}`"]
        if not edits:
            lines.append("- none")
        lines.append("")
        # Drifts acted on under another name that propose no edit, and why (#211): the reviewer
        # still sees what the Portal showed, and that it is not to be copied into the guide.
        lines.append(f"## not proposed ({len(held)})")
        lines += [f"- step {r['step']} {r['kind']} **{r['label']}**: observed {r['observed']!r}: {why}"
                  for r, why in held] or ["- none"]
        lines.append("")
        # Relative to the repository, or the folder's name: an absolute path names the Windows user.
        try:
            folder = self.run_dir.resolve().relative_to(Path(self.args.repo_root).resolve()).as_posix()
        except (AttributeError, TypeError, ValueError):
            folder = self.run_dir.name
        lines.append(f"Screenshots and results: {folder}")
        summary = "\n".join(lines)
        (self.run_dir / "summary.md").write_text(summary + "\n", encoding="utf-8")
        print("\n" + summary)
        return min(len(by_severity["blocking"]) + len(unknown), 250)

    def screenshot_review(self) -> list[str]:
        """One line per guide screenshot the steps reference, with its age and the run's own
        screenshot of the step next to it (#214): the reviewer compares the two. The drift flag
        of the step stays a hint; it is no verdict. An image referenced outside a step is listed
        under the step that follows it (sectionImages) or, after the last step, on its own."""
        guide_dir = Path(self.steps.get("guide", "")).parent
        stale = {r["step"] for r in self.records if r.get("category") == "stale"}
        lines: list[str] = []

        def line(where: str, image: str, hint: str) -> str:
            path = (guide_dir / image).as_posix()
            return f"- {where} `{image}`: last changed {image_age(self.args.repo_root, path)}{hint}"

        for step in self.steps["steps"]:
            taken = (self.run_dir / f"Step-{step['id']}.png").exists()
            run_shot = f"run screenshot `Step-{step['id']}.png`" if taken else "no run screenshot (step not run)"
            hint = f"; {run_shot}; drift hint: {'yes' if step['id'] in stale else 'no'}"
            for image in step.get("images", []):
                lines.append(line(f"step {step['id']}", image, hint))
            for image in step.get("sectionImages", []):
                lines.append(line(f"step {step['id']} (section image above the step)", image, hint))
        for image in self.steps.get("trailingImages", []):
            lines.append(line("after the last step", image, "; no step, no run screenshot"))
        return lines

    @staticmethod
    def drift_line(record: dict) -> str:
        """A drift record in the summary: what was observed instead of the label, or that the
        label is gone from the Portal, or for a missing resource (#199) where it was looked for,
        which is no fault of the guide, or for a wrong blade (#207) the message that names it."""
        what = f"- step {record['step']} {record['kind']}"
        if record.get("category") == WRONG_BLADE:
            return f"- step {record['step']}: {record['observed']}"
        if record.get("category") == MISSING_RESOURCE:
            return f"{what} `{record['label']}`: {record['observed']} (an earlier step or lab, or the view, not the guide)"
        if record["severity"] == "blocking":
            return f"{what} **{record['label']}**: gone from the Portal"
        return f"{what} **{record['label']}**: observed {record['observed']!r}"

    @staticmethod
    def skipped_line(record: dict) -> str:
        """A 'skipped' record in the summary (skip_step): skipped by the recording, with its
        reason; skipped by the person after it failed, with theirs; skipped on resume; or skipped
        because an earlier step failed and the person ended the lab there."""
        if record.get("category") == CONDITIONAL_SKIP:
            return f"- step {record['step']} **{record['label']}** skipped, conditional: {record['observed']}"
        if record.get("category") == RECORDED_SKIP:
            return f"- step {record['step']} skipped by the recording: {record['observed']}"
        if record["skippedBecause"] != record["step"]:
            return f"- step {record['step']} because step {record['skippedBecause']} failed"
        if record.get("observed"):
            return f"- step {record['step']} skipped after it failed: {record['observed']}"
        return f"- step {record['step']} skipped on resume"


def image_age(repo_root: Path | str, path: str) -> str:
    """The date of the last commit that touched `path` (a path inside the repository), as
    YYYY-MM-DD; 'not committed' for a file git has no history of, 'unknown' when git cannot say."""
    try:
        done = subprocess.run(["git", "log", "-1", "--format=%cs", "--", path], cwd=str(repo_root),
                              capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if done.returncode != 0:
        return "unknown"
    return done.stdout.strip() or "not committed"


def redacted_traceback(error: BaseException, redactor: Redactor, secrets: set[str]) -> str:
    """A crash as the console shows it (#212), in place of traceback.print_exc(), whose error
    text carries Playwright's call log (an element's HTML, a password field's value, the value
    typed) and tenant data. Python's layout, oldest exception of the chain first: for each, the
    frames as file, line and function, without the source text, and its type and first line,
    scrubbed (error_text, recording.scrub). Enough to find the fault, nothing to leak."""
    chain, seen = [], set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or (None if current.__suppress_context__ else current.__context__)
    parts = []
    for exception in reversed(chain):
        frames = [f'  File "{frame.filename}", line {frame.lineno}, in {frame.name}'
                  for frame in traceback.extract_tb(exception.__traceback__)]
        parts.append("\n".join(["Traceback (most recent call last):", *frames,
                                scrub(error_text(exception), redactor, secrets)]))
    return "\n\nThe exception above led to the one below:\n\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    # Accessible names and guide text reach the console; a redirected stdout on Windows would
    # otherwise use the ANSI code page and fail on the first arrow.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args(argv)
    ask: Callable[[str], str] = input
    if args.console_dir is not None:
        args.console_dir.mkdir(parents=True, exist_ok=True)
        answers = args.console_dir / "answers.txt"
        answers.write_text("", encoding="utf-8")     # an answer left from an earlier run is never used
        log = open(args.console_dir / "console.log", "w", encoding="utf-8")  # noqa: SIM115 - lives as long as the run
        sys.stdout, sys.stderr = Tee(sys.stdout, log), Tee(sys.stderr, log)
        ask = file_answers(answers)
        print(f"Console copied to {args.console_dir / 'console.log'}; answers are read from {answers}.")
    args.repo_root = Path(__file__).resolve().parents[2]
    steps = json.loads(args.steps.read_text(encoding="utf-8"))
    recording = json.loads(args.recording.read_text(encoding="utf-8"))
    if recording.get("lab") != steps.get("lab"):
        print(f"Recording is for lab {recording.get('lab')}, steps are for lab {steps.get('lab')}.")
        return NOT_STARTED
    missing = missing_env(recording)
    if missing:
        print("Set these environment variables first: " + ", ".join(missing))
        return NOT_STARTED
    # A malformed skip must not read as 'perform the step', nor a malformed startBlade as a blade
    # no Portal view has (#207).
    try:
        for step_id in recording.get("steps", {}):
            skip_reason(recording, step_id)
            start_blade(recording, step_id)
    except ValueError as error:
        print(f"The recording cannot be used: {error}.")
        return NOT_STARTED
    problems = late_label_problems(recording, steps)
    if problems:
        print(f"The recording cannot be used: {problems[0]}.")
        return NOT_STARTED
    # A label of the run's subscription is found, and redacted, only by its name (#342).
    needing = subscription_steps(steps, recording)
    if needing and len(args.subscription_name.strip()) < Redactor.PREFIX_MIN:
        print(f"step {needing[0]} names the run's subscription as [yoursubscription], but the run has no "
              f"--subscription-name of at least {Redactor.PREFIX_MIN} characters, so it could neither find "
              "the subscription nor keep its name out of the recording. Run it through Invoke-GuideDrift.ps1 "
              "-SubscriptionId <id>, or pass --subscription-name with the subscription's name.")
        return NOT_STARTED
    # The same for the signed-in account's display name: 'Search for your own account' (#745).
    needing = account_steps(steps, recording)
    if needing and len(account_display_name()) < Redactor.PREFIX_MIN:
        print(f"step {needing[0]} names the signed-in account as [youraccount], but the run has no account "
              f"display name of at least {Redactor.PREFIX_MIN} characters (the environment variable "
              f"{ACCOUNT_ENV}), so it could neither find the account nor keep its name out of the recording. "
              "Run it through Invoke-GuideDrift.ps1, which reads it from Azure, or set the variable.")
        return NOT_STARTED
    # Everything that can refuse the run is checked before the browser opens and the person signs in.
    state = {"completed": [], "inFlight": None}
    if args.resume:
        try:
            state = load_state(args.state, steps["lab"])
        except StateError as error:
            print(f"{error}. Delete {args.state} or run without -Resume.")
            return NOT_STARTED
    try:
        start_point([s["id"] for s in steps["steps"] if s["portal"]], state, args.from_step, args.resume)
    except ValueError as error:
        print(error)
        return NOT_STARTED
    # A new run never appends to another run's results: the summary and exit code would count
    # them, and a later -Resume of that run would count this one's. Nothing is moved either.
    results = args.log_dir / args.run_id / "results.jsonl"
    if not args.resume and results.exists():
        print(f"The run folder {results.parent} already holds results.jsonl of run {args.run_id}: "
              f"continue that run with --resume (-Resume), or start a new one with another --run-id.")
        return NOT_STARTED
    # The console is pasted into issues too: an error is shown as a record keeps it (#212).
    redactor = Redactor(args.tenant_domain, args.tenant_id, env_secrets(recording), args.tenant_name,
                        args.subscription_name, account_display_name())
    secrets = typed_secrets(recording, steps)

    def shown(error: BaseException) -> str:     # reads redactor and secrets as main() last set them
        return scrub(error_text(error), redactor, secrets)

    with sync_playwright() as pw:
        try:
            browser, page = open_portal(pw, args, recording)
        except (SystemExit, KeyboardInterrupt) as stop:   # a guard, or Ctrl+C while signing in
            print(scrub(str(stop), redactor, secrets) or "Interrupted before the first step.")
            return NOT_STARTED
        except PlaywrightError as error:    # Chromium missing, or the window closed while signing in
            print(f"The browser stopped before the first step: {shown(error)}")
            return NOT_STARTED
        except Exception as error:          # noqa: BLE001 - e.g. OSError saving --auth-state
            print(f"Could not open the Portal: {shown(error)}")
            return NOT_STARTED
        runner = Runner(page, steps, recording, args, ask=ask, state=state)
        redactor, secrets = runner.redactor, runner.secrets     # one redactor for the run from here
        try:
            return runner.run(state)
        except BaseException as stop:       # noqa: BLE001 - every way out must keep -Resume possible
            # Ctrl+C, a closed browser window (Playwright Error 'Target closed') or a bug: exit 1
            # would read as 'one finding' and the entry point would clean up what -Resume needs.
            # Print what happened, keep the state, and say so.
            if not isinstance(stop, (KeyboardInterrupt, SystemExit, PageClosed)):
                print(redacted_traceback(stop, redactor, secrets), file=sys.stderr)
            try:
                runner.finish()
            except Exception as error:      # noqa: BLE001 - the summary is best effort here
                print(redacted_traceback(error, redactor, secrets), file=sys.stderr)
            print(f"\nStopped ({shown(stop)}). Progress is in {args.state}; re-run with -Resume.")
            return ABORTED
        finally:
            try:
                browser.close()
            except Exception:               # noqa: BLE001 - the window may already be gone
                pass


if __name__ == "__main__":
    sys.exit(main())
