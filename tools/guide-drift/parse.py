#!/usr/bin/env python3
"""Turn a SkyCraft lab guide into the steps JSON the guide drift runner performs.

Standard library only, so tests/Guide-Drift-Parser.Tests.ps1 can run it on the CI runner
without a browser. Rules (issue #189):

  * Only '### Step X.Y.N: Title' sections are read. Text before the first step and after the
    last step's section (the next '##' or '###' heading) is ignored, except images (#214): one
    outside every step is the step's 'sectionImages' when a step follows it (1.1's section
    banner, Step-1.1.10a.png), and 'trailingImages' of the guide when none does.
  * Fenced code blocks and HTML comments (<!-- ... -->, also across lines) are removed first, so a
    heading or a bold span quoted in a snippet or commented out never counts. As in CommonMark, a
    fence closes only on a run of its own character at least as long as the opener, followed by
    nothing but whitespace, so a 4-backtick fence can quote a 3-backtick one.
  * Where a step has '#### Option 1:' or '#### Option A:' headings, only one option's body is
    read: the first option whose body yields at least one item, or the first option when none
    does (#201: 3.2.1's Option A is CLI-only, its Option B is the Portal path). Lines outside
    every option's body, before the first Option heading or under another '####' heading
    ('#### Verify' after the options), belong to every path and are read too, in document
    order with the option's; only the option's own items count when it is chosen (#203). No
    guide has such lines today. The step's
    "option" is that option's name as its heading gives it ('1', 'A', 'B'); only a step with
    Option headings carries the key, so the steps.json of a run tells its reader, and the
    reviewer of a recording, which path was read. The Expected Result is the first one outside
    any option's body or in the option read; when there is none, the first one in a later
    option (the standard puts a single one after Option 3). An earlier option's Expected Result
    describes that option's path and is never taken: Option B read without one of its own
    has none, not Option A's.
  * '**Expected Result**' may be a list item and may carry a qualifier before the colon
    ('**Expected Result** (if ...):'). When nothing follows the colon, the list right after it
    is the result: its items joined with '; ', markup stripped, and never read as steps. When
    the text after the colon ends with a colon itself, the list is read the same way and
    joined to the text ('Navigate to the resource to verify: Name: platformskycraftswcsa;
    Location: ...', 4.1.2), so '**Contributor** (inherited ...)' after 'Shows the user has:'
    is not a click (1.2.10). The list ends at a blank line or any other line that is not a
    list item, at another Expected Result, at an item indented less than its first item
    (stricter than CommonMark, which keeps an item up to three columns less in the list), and
    at the first item's indent with the other marker kind (numbered or bullet), as the next
    numbered step after a nested list. The first
    Expected Result in a step is kept.
  * A line whose text, markup stripped, ends with the word 'verify:' introduces a check list
    (#224): '3. Verify:' (2.2.11), '1. In **Configuration**, verify:' (4.1.11). So does one
    that starts with 'Verify' or 'Confirm' and ends with a colon (#246): '16. Verify these
    values, which are the tab's defaults:' (4.1.2), '2. Confirm **Service endpoints**
    shows:' (2.2.21), '4. Verify both backend pools have VMs:' (3.2.13). A form table right after the line (blank
    lines between are allowed; table_form) is a check list of one 'Label: value' per row,
    whatever the line's indent: 4.1.2's Encryption table is checked, not filled in. An
    informational table is not read, as anywhere else ('Verify peering exists:' before a
    Peering Name | Status table, 2.1.11). Otherwise, after a list item, the check list is the
    list items indented deeper than it; blank lines among them are skipped, so it ends at the
    first non-blank line that is not a deeper item (the next numbered step) or is an Expected
    Result, which is read as usual. When no item is deeper, a numbered item takes the bullet
    list right after it at its own indent ('2. Verify:' then '- Status: **OK**' at column 0),
    read as after an Expected Result, so it ends at the next numbered step. After any other
    line it is the list right after it, read as after an Expected Result.
    The checks are not fields, so 'Status: **Succeeded**' is never a field to fill; each list
    is one 'check' item {kind, text, line} at its place in the step, after the navigation
    before it (#292): its entries are joined with '; ', markup stripped, and the runner looks
    for the text on the blade it has reached there. The step's own Expected Result is checked
    at the end as before. The introducing line is read as any other item
    (a click on **Configuration**, 4.1.11), except a list item
    'Verify **X** shows:' or 'Confirm **X** shows:' (SHOWN_LABEL), whose bold span names the
    setting to read, not a control to click (2.2.21). A check list is read where items are: one in
    the body of an option that is not read is dropped with it.
  * The list after an Expected Result that ends with a colon is joined to its text
    (join_checks) after a space when the text ends with '.', '!', '?' or ':', and after '; '
    otherwise, so the text and the first entry never meet as '.;' or ':;'. Entries are joined
    with '; ' whatever they end with ('... dev-skycraft-swc-vnet.; Production source ...',
    5.3.6).
  * Bold spans in list items are UI labels. A list item containing a chain (A → B, A -> B or
    A > B) is one 'navigation' item with several labels; otherwise it is an 'action' item.
    '\\*' inside bold is a literal asterisk; a leading '*' (the Portal's required-field marker)
    is dropped from a label.
  * A step of a chain (the text between two separators, or between a separator and the item's
    start or end) that is one code span names a resource to open (#199): '**Load balancers** →
    `dev-skycraft-swc-lb` → **Backend pools**' (3.2.13). It may follow 'Navigate to', 'Go to',
    'Browse to', 'Open', 'Select' or 'Pick' and an optional 'the', and be followed by a remark in
    parentheses and a full stop ('`scripts` (or any container).', 4.4.3); after a verb, also by
    the resource's kind in one or two words (#250): 'Open `skycraft-config` share',
    'pick the `platform-skycraft-swc-bv` Backup Vault'. Those words are dropped, and the
    name must hold more than spaces. The name, backticks stripped, is a label in its place among
    the bold ones, and the item's '"resources"' lists the indices of such labels; only an item
    with a resource name carries the key. A chain that starts 'Navigate to **X**' or 'Go to **X**'
    carries '"fromAnywhere": true' (#689): a learner opens X from any page by the Portal's search.
    So does an action item that is only 'Navigate to **X**'.
    After 'Browse to', a path is one resource name per
    segment, opened in turn: 'Browse to `common/config.txt`' (4.3.6) is 'common', then
    'config.txt'. Elsewhere a slash is part of the name ('10.0.0.0/16',
    'Microsoft.Storage/storageAccounts'), and a name with a colon or a space ('https://...',
    'C:/temp') is never a path. A chain of two or more steps counts as a
    navigation ('**Virtual machines** → `dev-skycraft-swc-world-vm`', 3.2.14); a resource name
    alone is no item. A code span with other words in its step is a value or prose, not a
    resource: 'Name: `common`' (4.3.4), 'select the modified `config.txt`' (4.3.6, a file on the
    learner's disk), 'Open `x` in VS Code' (a place, not a kind), '`x` share' (a kind without a
    verb). A separator inside a bold or code span ('`10.0.0.0/8 → None`') does not split a step.
  * A chain ends at the first full stop that ends a sentence after its first separator and is
    followed by a description (#250). Such a full stop is followed by a space, sits outside bold
    and code spans, and does not end 'e.g.', 'i.e.', 'etc.', 'vs.' or an ellipsis ('...'). The
    rest of the list item describes what the chain opened and is not read: '`public-demo` →
    **Change access level**. The **Anonymous access level** dropdown lists **Private ...**,
    **Blob ...** and **Container ...**' (4.2.12) is a chain of two. A full stop followed by an
    instruction (INSTRUCTION: '... → **B**. Click **Save**.') or by text that holds another
    separator ('Then **C** → **D**') ends nothing, and the next full stop is looked at. Text
    before the chain is read as before, and an item without a chain is read whole.
  * A list item 'Label: chain' whose label is a plain field label (as for a plain field below)
    and whose chain's first step after the label is one bold or code span alone is a 'navigation'
    item with '"field": "Label"' (#250): the chain is the way to pick the field's value, and the
    runner opens the field's picker, then the chain's labels and resource names in turn. 'Flow
    log type: **Virtual network** → **+ Select target resource** → **Virtual network** →
    `prod-skycraft-swc-vnet` → **Confirm selection**' (5.3.5) is the field Flow log type, then
    the chain. A label that is a lead-in (CHAIN_LEAD_IN: a place, 'In the portal:'; a check,
    'Check permissions:', 'Verify your own role:'; an instruction INSTRUCTION does not list,
    'Increase the quota:'; a sentence whose verb reports what happens, 'Azure creates:'), any
    other label that is no field label, and a first step with more than one span ('For each
    role above: select the role → ...') leave an ordinary navigation, its resource names
    read as in any other.
  * A list item 'Search for **X**' or 'In (the) Azure Portal, search for **X**', optionally followed
    by where to search ('in the search bar', 'in the Azure Portal search', 'in the portal') and
    a full stop, is one 'search' item with the label X. Its scope is 'global' (the runner types X
    into the Portal's top search and opens the result) when the item names the Portal: it starts
    with 'In Azure Portal,', says where in the Portal, or says 'search bar', 'top search' or
    'global search'. Otherwise the scope is 'blade': X is typed into the open blade's or pane's
    own search box ('Search for **"Owner"**' in a role assignment). When steps follow in the same
    item ('and click **+ Create**', '→ `a-kv` → ...'), it gives the 'global' search first and then
    the items of the rest (search_split); 'and pick **Y** from the results' makes Y the label, as
    the result is what the runner looks for. '→ search `X` → select it' in a chain is a 'blade'
    search between the steps around it. 'Search for and select **X**' stays an action.
  * A code name right after 'check', 'tick', 'select', 'choose', 'pick', 'click' or 'open' is a step
    of its item like a bold label ('→ check `a-vm` →', 5.1.5; 'tick `a` and click **Add**', 3.2.13):
    'check', 'tick' and 'select only' state it as checked, 'open' makes it a resource
    (NAMED_CHOICE). 'Open `x` and, under **Y**, click **Z**' is two items (5.2.6).
  * 'Under **X**, choose **Y**' is the field X with the value Y (4.2.8's 'Then' list).
  * A list item 'change **X** to `v`' or 'set **X** to `v`', and each ' and **Y** to ...' after
    it, gives a 'field' item per value, between the items of the text around it (#733). A value in
    words ('to the subnet of the table') carries '"literal": false' and '"prose": true', so the
    runner types it only from a recording's valueOverride and does not pass it without one; a bold value ('to **Off**') stays a click.
  * A list item '**Label**: value' is a 'field' item when Label is a UI label. When Label is a
    caption (NON_UI_BOLD, the guide's LAB_CAPTIONS, or ending with ':'), the text after it
    describes and the item gives none, so the bold values in it are not clicks (#203):
    '**Result**: `PublicAccessNotPermitted` ... were **on** and the container still **Private**'
    (4.2.12). The text is an instruction instead, read as any other item, when it starts with an
    INSTRUCTION word, at its start or after a leading clause that ends in a comma (CAPTION_INSTRUCTION):
    '**Bind**: Once validated, click **Validate** and **Add**.' (3.4.12) clicks both.
  * A field whose value is not text to type or pick as written carries '"literal": false'
    (value_is_literal, #202): the value starts with an instruction verb (VALUE_INSTRUCTION: 'Click
    the "..." button', 'Search for "Allowed locations"', 'Leave default'; also inside an opening
    parenthesis, '(leave blank for now)'), ends with a colon ('Select:' before a list), starts with
    'Your' (a placeholder without brackets: 'Your subscription') or holds a bracket token ('[IP of
    dev-skycraft-swc-lb-pip]', 'malfurion.stormrage@[yourtenant].onmicrosoft.com'). The runner
    types such a value only once the recording's valueOverrides gives the field a value, or its
    placeholders turn the value into a literal ('[yourtenant]'); otherwise it reports the field as
    unknown. tests/Guide-Drift-Recording.Tests.ps1 requires the same of every recorded lab. A check
    box state is a literal: 'checked', '✅ Checked', 'Uncheck'; the runner reads it
    (recording.checkbox_state) and ticks or clears the check box the label names rather than typing
    it. So is 'Leave checked' or 'Leave unchecked', a remark in parentheses after it dropped
    ('Leave unchecked (the default)'). 'leave empty' and 'leave blank' are given as '[leave empty]',
    which leaves the field as it is. Check and Uncheck are instructions only
    when a word follows them ('uncheck Use workspace created by connection monitor and select
    ...'), not a remark ('Uncheck (default)'). Words the Portal's own options start with in the
    guides are not instruction verbs: 'Allow', 'Apply rule to all blobs ...', 'Disable', 'Do not
    clone settings', 'Enable public access ...', 'Increase count by', 'Limit blobs with filters',
    'Scale based on a metric', 'Use existing public key' and 'Create new' ('Create a container
    named ...' is an instruction).
  * A list item 'Label: value' whose label is plain text is a 'field' item too (#198) when the
    value starts with one bold or code span: 'Lock type: **Delete**', 'Name: `x` (use
    existing)'. The value is that span, its markup stripped as for any value; a remark after it
    is dropped. The item is read as any other list item instead when the value is plain text
    (in the guides, a line of a list to check: 'Address space: 10.0.0.0/16'); when another bold
    span follows the span ('Logs: **A** and **B**' stays a click on each); when a chain does
    (the chain picks the field's value, above); when the label starts with an instruction
    (INSTRUCTION: 'Select your VM:', 'Add tag:', 'Enter:', 'Search for:'); and when the label
    is a caption (NON_UI_BOLD or LAB_CAPTIONS: 'Note:', 'Example:'), is longer than six words,
    does not start
    with a letter, or holds anything but letters (of any script), digits, spaces and '()/&-'.
    An underscore is excluded: it marks italics ('_Note_:') or an identifier, not a Portal
    label. A value after a verb ('Destination table: select **Resource specific**', 5.2.8) is
    no field: the bold span is a click.
  * A bold label of an action or a navigation item right after a verb that states a check box's
    state carries that state (#296): '"checked"' or '"unchecked"' lists the indices into
    '"labels"' of such labels, and only an item with one carries the key. 'check', 'tick' and
    'enable' state checked; 'uncheck', 'untick', 'clear', 'deselect' and 'disable' state
    unchecked, in any case (STATE_VERBS). The verb stands at the item's start, after a comma or
    a semicolon, after a full stop that ends a sentence, after 'and', 'then' or 'or', or at the
    start of a chain's step (STATE_POSITION), with an optional 'the' between it and the label;
    after the label only the control's kind ('checkbox', 'check box', 'box', 'switch',
    'toggle', 'option'), a remark in parentheses and a full stop may come before the item's
    end, a separator or the next clause (a comma, a semicolon, a colon, a dash before a space,
    'and', 'then', 'or'): 'Uncheck **Use quickstart image**.' (3.3.7), 'Under **Recovery**,
    enable **Enable soft delete for blobs**' (4.2.5), '... → check **Overwrite if files already
    exist** → **Upload**' (4.3.6). 'Leave', 'Make sure' and 'Ensure' (with an optional 'that')
    in the same place state the state a word after the label names (STATE_WORDS: checked,
    ticked, selected, enabled, on; unchecked, unticked, cleared, disabled, off), 'is' before it
    after 'Make sure' and 'Ensure', with one word naming the control and a remark in parentheses
    allowed between: 'Leave the **Health** metric (under **Metrics**) unchecked - Backup
    reports does not use it' (5.2.8), 'Ensure **X** is enabled'. 'Ensure the VM is
    **Running**' and 'leave it **Disabled**' state nothing: the label is not right after the
    verb. 'Toggle', 'Turn' and 'Switch' state a state with the way the switch is
    to go (TOGGLE_BEFORE): 'Turn on **X**', 'Switch off **X**', 'Turn **X** on', or a bold value
    of TOGGLE_VALUES (Enabled, Disabled, On, Off, in any case) right after the label, with an
    optional 'to': 'Toggle **Admin user** to **Enabled**.' (3.3.2 until #229). That value is the state,
    not a label, and is not clicked; the same rule applies to what may follow it. 'Switch Cloud
    Shell to **PowerShell**' (3.4.4) and 'Toggle **X**' state nothing. Labels listed after such
    a label with commas and 'and' take its state ('Uncheck **A**, **B** and **C**'). Other
    words after the label make the verb no instruction to set a box ('Check **Policy
    enforcement** is set to "Enabled"', 1.3), and so do other words between the verb and the
    label ('Check the box next to **X**'). 'Select' states nothing: in the guides it opens a
    blade, a tab, a row or an option far more often than it ticks a box, so a check box found
    for 'Select **X**' is clicked as before; a guide that needs a box ticked says 'Check'. The
    runner sets the state only on a check box, switch or radio; any other element it finds for
    the label ('Enable ...' naming a button) is clicked as before. A label whose state the
    switch verbs, 'Leave', 'Make sure' or 'Ensure' give is also listed in '"stateOnly"': those
    words are no click, so the runner reports any other element as unknown instead. A
    '**Label**: checked' field is read as before (checkbox_state).
  * An action or navigation item whose text starts with 'If' (CONDITIONAL) carries
    '"conditional": true': 'If the review page opens without an error, click **Create**, then
    ...' (1.3.6), 'If prompted, click **Use Bastion**' (3.2). The runner performs it only when its
    first label is on screen and not greyed out; otherwise the condition does not hold, and the
    item is passed as such, nobody asked (#342).
  * A list item 'Only if the wizard shows an Assignment type tab:' (ONLY_IF_TAB) governs the items
    nested under it: each carries '"onlyIf": {"tab": "Assignment type"}' (#745), and the runner
    performs it only when a tab of that name is on screen (Runner.conditional_skip). A numbered
    item 'Only if `dev-assets` is not in the containers list: click ... go on to item 6.'
    (ONLY_IF_ABSENT) governs itself and the items up to the numbered item 6: each carries
    '"onlyIf": {"absent": "dev-assets", "lead": <its line>}', and the runner skips them when the
    resource is listed. Any other 'Only if' item is read as before.
  * A bold span right after the word 'under' (and an optional 'the') names where the next
    label is, a blade menu's group or a section heading, and is no label (UNDER): 'Under
    **Settings**, select **Networking**.' (3.4.10), 'Under **Cost Management** click **Cost
    analysis**' (1.3.18), 'In the left menu, under **Settings**, select **Access keys**.'
    (3.3.2), 'Click **Containers** under **Data storage**' (4.2.2), and in a chain, where it is
    no step. Clicking a Portal menu group collapses it, and a section heading is no control. In
    every guide line of that shape today the place is open by default (a menu group, a form's
    section) or no control at all (Recovery and Tracking on Data protection, Instant restore in
    a backup policy), so nothing is lost; a collapsed menu group is opened by the runner
    ('Expand all headers'). An item that names only a place gives no item: 'Under **Blob access
    tier (default)**, select the desired tier' (4.2.4) names no tier. A span followed by 'tab'
    stays a label ('Under the **Advanced** tab, check **X**' clicks Advanced): a tab is
    clicked to show what is under it (UNDER_TAB). So is a bold span between 'in the' and a
    container's kind, dialog, blade, pane, panel or window (IN_PLACE, PLACE_KIND, #342): 'In the
    **Delete confirmation** dialog, click **Delete**' (1.3.6, 1.3.13) clicks Delete only; a
    dialog is no control.
  * Bold spans that are not UI elements are dropped by NON_UI_BOLD, by the guide's own entry
    in LAB_CAPTIONS and by the colon rule (bold text ending with ':' is a caption, not a label).
    NON_UI_BOLD holds the captions of every guide ('Note', 'Expected Result', 'Result');
    LAB_CAPTIONS holds those of one lab, keyed by the lab of the guide's file name, so a caption
    added for one lab ('Validation', 3.4) never hides a Portal label of the same name in another
    (#203). Once a lab is recorded, its captions can move to its recording as 'ignore' decisions.
  * Tables whose second header cell is 'Value' are forms. When the first header is Field,
    Property or Setting, each row becomes a 'field' item (label, value). When it is Name or Tag,
    each row becomes a 'tag' item (name, value), typed into the Portal's Tags grid by row rather
    than looked up as a labelled control. Backticks and bold are stripped from both cells.
    When it is Box (#680), each row whose label is bold is a stated check box, the 'action' item
    'Leave **X** checked' or 'Check **X**' gives (BOX_STATES, a remark in parentheses dropped):
    'Ticked (default)' and 'Ticked' keep it checked ('"stateOnly"'), 'Tick it' checks it,
    'Unticked' and 'Leave clear' keep it clear ('"stateOnly"'), 'Clear' clears it (2.1.9). A row
    whose label is not bold ('The gateway and route server boxes') or whose value is no such
    state is no item. Unlike other labels, its quotes are kept: "Allow 'a' to access 'b'".
  * A table that is no form, has two columns or more and follows a line that asks for its rows
    to be entered (TABLE_INTRO: 'fill in', 'add', 'create', 'enter' or 'with these values', the
    text ending with a colon, and no check list's introduction), once the step's first numbered
    item has come, is one 'unread' item {kind, header, line} at the header's line: the header's
    cells, markup stripped, joined with ' | ' (#680). The runner cannot enter such rows, so it
    records the item as unknown and the step does not pass.
  * A list item that starts with 'Open', 'Copy', 'Paste', 'Reload', 'Download' or 'Run' (BY_HAND), has no
    bold text and gives no item, after the step's first numbered item, is an 'unread' item with
    '"byHand": true' and its text as the header: the person carries it out (4.4.4 pastes a URL in
    a new tab), and the run does not pass the step silently. Not in a step with nothing else to
    do in the Portal. Other lines without an item, such as 'Repeat items 3 and 4' (2.1.13) or
    'Wait two minutes', give no mark: about 190 numbered lines are introductions or prose.
  * A '**Expected View**:' line with nothing after the colon introduces a list of what the blade
    shows, which gives no items (1.3.10).
  * A table whose header is 'Type | % of budget' (1.3.16, 1.3.17) is a form of alert conditions:
    each row with a number as its percentage is an 'alert' item {kind, type, percent, line}, and
    the table is not 'unread'.
    Every other table is informational and is not read. A table that asks for its rows before
    the step's first numbered item is 'unread' too, unless the numbered items name the first
    cell of every row and so enter the rows themselves (4.2.3).
  * A step whose read body holds no numbered list item (1.3.14 and 2.2.16 explain a concept in
    bullet lists) gives no action, navigation or search item from its lists; its fields and
    tags (form tables, 3.2.10, 3.2.11, and 'Label: **value**' list items) stay (#342).
  * A step with no item left is emitted with portal=false and is not checked by the runner.

Known gaps. Spec #189 records only lab 1.1; fix these before another lab is recorded
(#204 tracks labs 1.2-3.2):

  * Of the list items whose label is not bold, only 'Label: **value**', 'Label: `value`' and
    'Label: chain' are read as fields (#198, #250). An instruction before the colon is dropped
    ('Select your VM: `x`', 'Choose resource group: `x`'), and two values after a plain label
    stay clicks ('Frequency: **Daily** at **02:00 AM**').
  * A field whose value a chain picks is opened by its label, so the label must name a control;
    a chain after a heading's name ('Destination:' before a check box) would open nothing.
  * The run cannot choose a file on the learner's disk: 'select the modified `config.txt`' in
    4.3.6's upload pane and 'select a small local text file named `file.txt`' in 4.2.12's are no
    item, so the pane has no file to upload, and the person finishes the step by hand (c) or the
    recording skips it.
  * 'expand `dev-skycraft-swc-rg`' in a picker's tree (5.1.5) is no step: a click on the row's name
    may select the whole group. With the group collapsed, the VM after it is not found and the
    person picks it by hand (c).
  * 'Under **key1**, click **Show** next to _Connection string_' (4.1.14) keeps 'key1' only: the
    runner looks a label up under a place or next to a text, not both.
  * 5.2.5 chooses the Backup vault type in the Select managed identities pane in words only:
    Microsoft Learn does not name that list's option for a Backup vault, so the guide gives no
    label to pick, and the vault is listed only once the person picks the type by hand (c).
  * 5.3.6 renames its two endpoints in items of their own, in words only: Microsoft Learn says
    an endpoint's name is edited by selecting it in the test group view but does not name the
    field, and the lab has no screenshot of it, so the guide gives no label to fill. The
    person renames them by hand (c) until a supervised run shows the field.
  * The kind after a resource name is any one or two words after a verb that do not start with
    a preposition or a conjunction ('Open `x` share'), so other words there would be dropped as
    well ('Open `x` now'); the guides have no such step.
  * Other abbreviations ('approx.', 'no.', 'Fig.') end a sentence, so a chain followed by one and
    a description is cut there; an instruction is known only by INSTRUCTION's verbs ('Then
    click **Save**.' after a chain is a description and dropped), and the other way round, a
    description that starts with one of them is read as an instruction ('→ **B**. Open handles
    are listed in **Handles**.' clicks Handles, though 'Open handles' is a term of the
    Portal, 4.3); and CHAIN_LEAD_IN's verbs are a short list, so another verb phrase before a
    colon can still read as a field's label.
  * A resource name that opens a chain and is not on screen is looked up in the Portal's global
    search, which finds Azure resources but not what lives inside one: a blob container
    ('public-demo', 4.2.12); 4.3's chains therefore open their file share from the storage
    account. Later in a
    chain a name is looked for on screen only, where the label before it should have listed it:
    a container ('game-assets', 4.2.13; 'scripts', 4.4.3) or a file share's folder or file
    ('common', 'config.txt', 4.3.6). Either is reported as a missing resource whenever it is not
    on screen (#199).
  * 4.3.6 opens the snapshot by its Comment cell ('select `Pre-update backup`'): the Portal
    names a snapshot by the time it was taken, which the guide cannot know. Whether a click on
    that cell opens the snapshot is to be confirmed on the supervised run.
  * 4.3.7 and 4.3.8 look for **Connect** on the share's Overview: the share's Browse view has no
    Connect, and Learn only says it is on the share's page. To be confirmed on the supervised run.
  * The option read is fixed by the guide, not chosen per run. 3.2.1 reads Option B, which
    creates an SSH key resource, while the items of later 3.2 steps follow Option A (3.2.2
    pastes skycraft-dev.pub); option B appears there only in prose notes, so a run of 3.2
    needs 3.2.1 skipped in its recording (#200) or a per-step choice of option.
  * A caption's text is an instruction only when an INSTRUCTION word starts it or follows its
    first comma, so '**Note**: When it is ready, the Portal asks you to click **OK**' is read as a
    description and clicks nothing, and '**Note**: Open handles are listed in **Handles**'
    is read as an instruction and clicks Handles. No guide has either shape today.
  * Some values that are not text to type still read as literal; #202 does not cover them, and
    each is found when its lab is recorded (#204): 'empty' (3.3.7 until #229),
    'Default (30 GiB)' (3.2.3), relative times ('1 month from now', 'Current time'), a list of
    tag pairs in one field ('Tags: Project = SkyCraft, ...', 5.1-5.3) and an angle-bracket
    placeholder ('Owner = <your name>', 5.3). A table row with an empty value that captions the
    rows below it ('**Remote virtual network**', 2.1.9) is a field with an empty value.
  * Only field values are checked for instructions; a tag value is typed as written.
  * A state is read only from the verbs and shapes above (#296): 'Set to **On**.' (3.4.11, no label
    before the value) clicks On, 'Keep **X** checked' clicks X, and so does 'Leave **A** and **B**
    unchecked' (the state word follows the list, not each label). Check boxes named without a
    stating verb ('Logs: **A** and **B**') are clicked one by one, which toggles each; the guides
    say 'check' instead ('Under **Logs**, check **StorageRead** and **StorageWrite**.', 5.1.7; one
    'Check **X**' per item of 5.2.8's list of log categories), and no diagnostic setting step has
    that shape any more. A verb before a list does not reach the items under it. The other way
    round, 'Check **X**.' meant as 'look at X' is read as 'tick X'; the runner then clicks X as
    before when it is no check box, and ticks it when it is. No guide has that shape today.
  * A list row is selected by its check box, which run.py finds by the name the Portal gives it,
    'Select row X' (#244), and 'Search for and select **X**' states no state, so the box is
    clicked: a row already ticked (by the Portal, or by a run that stopped in the picker) is
    cleared. Lab 1.1's member pickers open with no row ticked.
  * A bold span after 'under' is always a place: 'open the failed job under **Backup jobs**'
    (5.2.9, in prose today) would drop Backup jobs, which there is the menu entry to open.
  * Only 'verify:', 'Verify ...:', 'Confirm ...:' and an Expected Result introduce a check
    list (#224, #246). A list or table after other wording is read as before, and an
    Expected Result ending in a colon takes a list, not a table.
  * 'Confirm' can also mean pressing OK in a dialog ('Confirm the rotation', 4.1; 'Confirm to
    overwrite', 4.3), so 'Confirm the deletion:' followed by '- Click **Delete**' would turn
    the click into a check, and so would 'Verify and set the following:' before a Setting |
    Value table turn its fields into checks. No guide has either shape today.
  * A fenced code block between an introduction and a form table is blanked out like any
    other, so the table after it is still read as checks. No guide has this shape today.

Usage: python parse.py <path/to/lab-guide-X.Y.md> [--out steps.json] [--repo-root <dir>]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Patterns that capture to the end of a line use '.*' and strip in code: a lazy '.+?' followed
# by '\s*$' is quadratic on a long line (a 100,000-character line took 72 seconds).
STEP_HEADING = re.compile(r"^###\s+Step\s+(?P<id>\d+\.\d+\.\d+):(?P<title>.*)$")
SECTION_END = re.compile(r"^#{1,3}\s")
OPTION_HEADING = re.compile(r"^####\s+Option\s+(?P<n>\d+|[A-Z])\b")
SUBHEADING = re.compile(r"^####\s")
FENCE = re.compile(r"^[ \t]*(?P<run>`{3,}|~{3,})(?P<info>.*)$")
LIST_ITEM = re.compile(r"^\s*(?:\d+\.|[-*])\s+(?P<text>.+)$")
BOLD = re.compile(r"\*\*(?P<text>(?:\\\*|[^*])+?)\*\*")   # '\*' inside bold is a literal '*'
# An item that holds only under a condition the guide states first (#342): 'If prompted, ...'.
CONDITIONAL = re.compile(r"^\s*If\b")
# A list item that governs the lines nested under it (#745): 'Only if the wizard shows an Assignment
# type tab (see above):'. The tab's name is what the runner looks for on screen.
# A numbered item that starts 'Only if `dev-assets` is not in the containers list: click ... If it is
# there already ... go on to item 6.' governs the items up to the numbered item 6 (#745).
ONLY_IF_ABSENT = re.compile(r"^\s*Only if\s+`(?P<name>[^`]+)`\s+is not in\b.*?\bgo on to item\s+(?P<target>\d+)\b", re.I)
ORDERED_NUMBER = re.compile(r"^\s*(?P<number>\d+)\.\s")
ONLY_IF_TAB = re.compile(r"^\s*Only if\b[^:]*?\bshows?\s+(?:an?|the)\s+(?P<tab>[^:()*`]+?)\s+tab\b[^:]*:\s*$", re.I)
# A chain a learner starts from anywhere through the Portal's search (#689): 'Navigate to **Private DNS zones** -> ...'.
FROM_ANYWHERE = re.compile(r"^\s*(?:Navigate|Go)\s+to\s+\*\*", re.I)
# The run's own subscription, opened from the Subscriptions list (#713): 'Click your subscription',
# 'Click your subscription's name'. No bold label, so the item names the token recording.Redactor
# restores to the run's subscription name; a bare 'your resource group' has no such token.
YOUR_SUBSCRIPTION = re.compile(r"^\s*(?:Click|Select|Open)\s+your\s+subscription(?:['’]s\s+name)?\s*\.?\s*$", re.I)
# A control the item names only by its role and what it shows (#716): 'Click the date range button
# (it shows the current period) and, under **Relative dates**, click **Last 30 days**' (1.3.18).
DATE_RANGE_BUTTON = re.compile(r"^\s*Click\s+the\s+date\s+range\s+button\b", re.I)
# 4.4.7: 'Search for your own account (the one you are signed in with)' and 'Click your account'
# name the signed-in account, which has no bold label; the runner finds it by its display name (#745).
YOUR_ACCOUNT_SEARCH = re.compile(r"^\s*Search\s+for\s+your\s+own\s+account\b", re.I)
YOUR_ACCOUNT_CLICK = re.compile(r"^\s*(?:Click|Select)\s+your\s+account\s*\.?\s*$", re.I)
ACCOUNT_TOKEN = "[youraccount]"               # recording.Redactor.ACCOUNT
SUBSCRIPTION_TOKEN = "[yoursubscription]"    # recording.Redactor.SUBSCRIPTION; parse.py imports nothing of the tool
FILTER_CHECK = re.compile(r"\bclick\s+the\s+green\s+check\s+mark\b", re.I)
LIST_FIELD = re.compile(r"^\*\*(?P<label>(?:\\\*|[^*])+?)\*\*\s*:\s*(?P<value>.+)$")
# 'Label: **value**' or 'Label: `value`' with a plain label (#198). The label starts with a
# letter and holds letters of any script, digits, spaces and '()/&-', never '_' ([^\W_] is a
# letter or digit). It is greedy, so a line with no colon fails in linear time. A space must
# follow the colon, so 'https://' never splits there.
PLAIN_LABEL = r"(?P<label>[^\W\d_](?:[^\W_]|[ ()/&-])*):\s+"
PLAIN_FIELD = re.compile("^" + PLAIN_LABEL + r"(?P<span>\*\*(?:\\\*|[^*])+?\*\*|`[^`]+`)(?P<rest>.*)$")
# 'Flow log type: **A** → `x`': a chain after such a label picks the field's value (#250). Only a
# colon with a space after it ends a label, so 'waiting for 02:00: **Protected items** → ...'
# (5.2.3) has none.
PLAIN_LABEL_START = re.compile("^" + PLAIN_LABEL)
# A label before a chain that is a lead-in, not a field: a place ('In the portal:'), a check
# ('Check permissions:', 'Verify your own role:'), an instruction INSTRUCTION does not list
# ('Increase the quota:', 'Request quota increase:') or a sentence whose verb reports what
# happens ('Azure creates:', 'Progress shows:'); troubleshooting and prose in 1.2-5.2. 'Assign'
# and 'Use' are not listed: 'Assign access to' and 'Use existing' are the Portal's own labels.
CHAIN_LEAD_IN = re.compile(
    r"^(?:At|For|From|In|Inside|On|Under|Within|Check|Confirm|Verify"
    r"|Change|Configure|Decrease|Ensure|Increase|Make|Request|Set|Try)\b"
    r"|\b(?:appears|creates|displays|lists|opens|reports|returns|shows)$", re.IGNORECASE)
VALUE_SPAN = re.compile(r"\*\*(?:\\\*|[^*])+?\*\*|`[^`]+`")    # a bold or code span, for fullmatch
CODE = re.compile(r"`(?P<text>[^`]+)`")
# A step of a chain that names a resource to open (#199, #250): one code span, after 'Navigate to',
# 'Go to', 'Browse to', 'Open', 'Select' or 'Pick' and an optional 'the' at most, and before
# nothing but the resource's kind (one or two words, and only after a verb: 'Open `x` share',
# 'pick the `x` Backup Vault'), a remark in parentheses and a full stop. 'select the modified
# `config.txt`' (4.3.6, a file on the learner's disk), 'Name: `common`' (4.3.4) and 'Open `x` in
# Portal' (a place, not a kind) are not. The name holds a character other than a space. No two
# quantifiers that can match the same character meet unless one of them must be followed by
# something the other cannot match, so a step that fails does so in linear time (two '\s*' around
# an optional group took 300 s on 100,000 spaces).
RESOURCE_STEP = re.compile(
    r"^(?:(?P<verb>(?:Navigate|Go|Browse)\s+to|Open|Select|Pick)\s+(?:the\s+)?)?"
    r"`(?P<name>\s*[^`\s][^`]*)`"
    r"(?(verb)(?:\s+(?!(?:and|as|at|below|by|for|from|in|into|next|on|or|over|then|to|under"
    r"|via|with)\b)"
    r"[^\W\d_][\w-]*(?:\s+[^\W\d_][\w-]*)?)?)"
    r"\s*(?:\([^()]*\)\s*)?\.?$",
    re.IGNORECASE)
# A resource name after 'Browse to' that is a path opens each segment in turn ('common/config.txt',
# 4.3.6). Elsewhere a slash is part of the name ('10.0.0.0/16', 'Microsoft.Storage/storageAccounts'),
# and a colon or a space keeps it whole: an address ('https://...') or a drive ('C:/temp') is no
# path.
RESOURCE_PATH = re.compile(r"[^/\s:]+(?:/[^/\s:]+)+")
# The full stop that ends a sentence: a space follows it, and it does not end an abbreviation
# ('e.g.', 'i.e.', 'etc.', 'vs.') or an ellipsis ('...'). Searched in masked text (mask_spans), so
# a full stop inside a bold or code span never counts.
SENTENCE_STOP = re.compile(r"(?<!\.[^\W\d_])(?<!\betc)(?<!\bvs)(?<!\.)\.(?=\s)", re.IGNORECASE)
# A sentence that only says the page shows a second control of the name the item just clicked
# ('The page has a second **Manage**, under ...; use the one next to ...', 4.4.2) describes the
# page: its bold is no step, or the run looks for the control again after it opened (#680).
SECOND_CONTROL = re.compile(r"(?<=[.!?])\s+The\s+(?:\w+\s+){1,3}?has\s+(?:a\s+)?(?:second|another)\b")
# The list row an item acts in ('On the `dev-assets` row, click **...** (More), then **Access
# policy**', 4.4): the row's own control is clicked, as every row has one named alike (#745).
ROW_OF = re.compile(r"\b(?:on|in)\s+the\s+`(?P<row>[^`]+)`\s+row\b", re.IGNORECASE)
# The text an item's control is next to ('Next to `key1`, click **Rotate key**', 4.4.5; 'next to
# `key2`, click ...' after a page, 4.4.6): the access keys page has one Rotate key per key, so the
# runner takes the control in the smallest container that also holds that text (#745). Code,
# italic or plain; a plain name only up to the comma, so a sentence stays no name.
NEXT_TO = re.compile(r"\bnext\s+to\s+(?:`(?P<code>[^`]+)`|\*(?P<star>[^*]+)\*|_(?P<under>[^_]+)_|(?P<plain>[\w.-]+)(?=,))",
                     re.IGNORECASE)
# The word right after a bold label that names what kind of control it is ('Click the **Check access**
# tab', then 'Click the **Check access** button', 1.2.10): the Portal's IAM blade has both, so the
# runner looks the label up by that role first (#745). Values are ARIA roles.
ROLE_WORD = re.compile(r"\s+(?P<word>tab|button|link|menu item)\b(?!\s+(?:of|in|on|at|for|from)\b)", re.IGNORECASE)
ROLE_OF_WORD = {"tab": "tab", "button": "button", "link": "link", "menu item": "menuitem"}
PLAIN_LABEL_MAX_WORDS = 6      # the longest plain label in the guides has five words
# A plain label that starts with one of these is an instruction ('Select your VM: `x`'), not a
# Portal label. 'Type' alone is the Portal's Type field (5.3), while 'Type the VMSS name to
# confirm: `x`' is an instruction (3.2). 'Check' is not listed: 'Check every' is a field (5.1).
INSTRUCTION_WORDS = (r"(?:Add|Choose|Click|Create|Delete|Download|Enter|Go|Link|Navigate|Open|Remove"
                     r"|Run|Search|Select|Wait|Type\s)\b")
INSTRUCTION = re.compile("^" + INSTRUCTION_WORDS, re.IGNORECASE)
# The same words after the spaces that follow a full stop, matched at the stop's end in a chain
# (chain_sentence) without slicing the rest of the text.
INSTRUCTION_NEXT = re.compile(r"\s*" + INSTRUCTION_WORDS, re.IGNORECASE)
# The text after a caption ('**Bind**: Once validated, click **Validate** and **Add**.', 3.4) is
# an instruction when it starts with one of the same words, at its start or after a leading clause
# that ends in a comma; otherwise it describes ('**Result**: `PublicAccessNotPermitted` ... the
# account switch were **on**', 4.2) and gives no item (#203). '[^,]*' stops at the first comma, so
# a text that fails does so in linear time.
CAPTION_INSTRUCTION = re.compile(r"^(?:[^,]*,\s*)?" + INSTRUCTION_WORDS, re.IGNORECASE)
# A field value that starts with one of these, after an optional '(', is an instruction, not
# text to type (value_is_literal). Check and Uncheck count only with a word after them, not a
# remark ('Uncheck (default)'): alone they are a check box state. So is a bare 'Leave checked'
# or 'Leave unchecked'; 'Leave default' is an instruction. 'Create new' is the Portal's own
# option (2.2.10).
VALUE_INSTRUCTION = re.compile(
    r"^\(?\s*(?:Browse|Choose|Click|Enter|Leave(?!\s+(?:un)?checked\s*$)|Paste|Search|Select|Type"
    r"|Create(?!\s+new\b)|(?:Un)?check(?=\s+[^\s(]))\b", re.IGNORECASE)
# Values that leave the field as it is: 'leave empty' and 'Leave unchecked (the default)'.
LEAVE_EMPTY = re.compile(r"^leave\s+(?:empty|blank)(?:\s*\(.*\))?$", re.IGNORECASE)
LEAVE_STATE = re.compile(r"^(?P<state>leave\s+(?:un)?checked)\s*\(.*\)$", re.IGNORECASE)
# An instruction for outside the Portal, or for a browser tab; with no item of its own it is 'unread'.
BY_HAND = re.compile(r"^(?:Open|Copy|Paste|Reload|Download|Run)\s", re.IGNORECASE)
YOUR = re.compile(r"^Your\s", re.IGNORECASE)     # 'Your subscription': a placeholder without brackets
BRACKET_TOKEN = re.compile(r"\[[^\]]+\]")        # '[yourtenant]', '[IP of dev-skycraft-swc-lb-pip]'
EXPECTED = re.compile(r"^\s*(?:(?:[-*]|\d+\.)\s+)?\*\*Expected Result\*\*[^:]*:(?P<text>.*)$")
# '**Expected View**:' alone introduces a list of what the blade shows, no steps (1.3.10).
EXPECTED_VIEW = re.compile(r"^\s*(?:(?:[-*]|\d+\.)\s+)?\*\*Expected View\*\*\s*:\s*$")
# A line whose text, markup stripped, ends with the word 'verify:' introduces a check list (#224),
# and so does one that starts with 'Verify' or 'Confirm' and ends with a colon (#246); the colon
# is tested in code, not by a '.*:' here.
VERIFY_INTRO = re.compile(r"(?<!\w)verify:\s*$", re.IGNORECASE)
CHECK_VERB = re.compile(r"^(?:Verify|Confirm)\b", re.IGNORECASE)
# 'Confirm **Service endpoints** shows:' (2.2.21): the bold span names what to read, not a
# control to click, so the line gives no item when it introduces checks (#246).
SHOWN_LABEL = re.compile(r"^(?:Verify|Confirm)\s+\*\*(?:\\\*|[^*])+?\*\*\s+shows?\s*:\s*$",
                         re.IGNORECASE)
ORDERED_ITEM = re.compile(r"^\s*\d+\.\s")    # a numbered list item, as against a bullet
SENTENCE_END = (".", "!", "?", ":")   # check items follow such a text after a space, not '; '
TABLE_ROW = re.compile(r"^\s*\|(?P<cells>.+)\|\s*$")
SEPARATOR_CELL = re.compile(r"^:?-+:?$")   # every non-empty cell of a separator row; not "--name"
IMAGE = re.compile(r"!\[[^\]]*\]\(\s*\.?/?(?P<path>images/[^)\s]+)\s*\)")
CHAIN = re.compile(r"→|->|\s>\s")   # navigation chain separators: arrow, ASCII arrow, " > "
# 'Search for **X**', or 'In (the) Azure Portal, search for **X**' (Azure Portal may be bold),
# and nothing after it but where to search and a full stop.
SEARCH_FOR = re.compile(
    r"^(?P<portal>In\s+(?:the\s+)?(?:\*\*)?Azure\s+Portal(?:\*\*)?,\s*)?"
    r"Search\s+for\s+\*\*(?P<label>(?:\\\*|[^*])+?)\*\*"
    r"(?P<where>\s+in\s+(?:the\s+)?(?:(?:top|global)\s+)?"
    r"(?:(?:Azure\s+)?Portal(?:\s+search(?:\s+(?:bar|box))?)?|search(?:\s+(?:bar|box))?))?"
    r"\s*\.?\s*$", re.IGNORECASE)
# What makes a search the Portal's global one rather than the open blade's own search box.
GLOBAL_SEARCH = re.compile(r"search\s+bar|top\s+search|global\s+search", re.IGNORECASE)
# 'In the search box at the top ..., type **X**. ... click **X** (service **Y**).' is one search (#730):
# the rest of the sentence says how to pick the result, which search_portal does.
SEARCH_BOX = re.compile(r"^in the search box at the top(?: of the [\w ]+?)?, type \*\*(?P<label>[^*]+)\*\*", re.IGNORECASE)
# Where a verb that states a state may stand (#296): at the item's start, after a comma or a
# semicolon, after a full stop that ends a sentence, after 'and', 'then' or 'or', or at the start
# of a chain's step.
STATE_POSITION = r"(?:^|[,;]\s*|\.\s+|\b(?:and|then|or)\s+|(?:→|->|\s>)\s*)"
# The same searches with more steps after them in one sentence: 'Search for **X** and click **+ Create**'.
SEARCH_THEN = re.compile(
    r"(?:^(?:In\s+(?:the\s+)?(?:\*\*)?Azure\s+Portal(?:\*\*)?,\s*)?Search\s+for\s+\*\*(?P<label>(?:\\\*|[^*])+?)\*\*"
    r"|(?<=\.\s)In the search box at the top, type \*\*(?P<typed>[^*]+)\*\*(?=,))"
    r"(?:\s+and\s+(?:pick|select)\s+\*\*(?P<pick>[^*]+)\*\*\s+from\s+the\s+results(?:\s*\([^()]*\))?\.?"
    r"(?:\s+It\s+opens\b[^.]*\.?)?"
    r"|,\s*select\s+it\s+in\s+the\s+results)?", re.IGNORECASE)
# 'search `X` → select it' in the middle of a chain types into the open pane's own search box (5.2.3).
CODE_SEARCH = re.compile(r"(?:→|->)\s*search\s+(?:for\s+)?(?P<span>`[^`]+`)", re.IGNORECASE)
SELECT_IT = re.compile(r"\bselect\s+it\b", re.IGNORECASE)
JOINER = re.compile(r"^\s*(?:→|->|[,.;]|>\s)?\s*(?:(?:and|then)\b)?\s*,?\s*", re.IGNORECASE)
# A verb that states the state a check box is to be in (#296), right before a bold label, with an
# optional 'the' after it ('Uncheck **X**', 'Under **Recovery**, enable **X**', '→ check **X** →').
# 'Select' is not one: it opens a blade, a tab, a row or an option far more often than it ticks a
# box. Searched in masked text (mask_spans) up to the label, so '$' is the label's start.
STATE_VERBS = {"check": True, "tick": True, "enable": True,
               "uncheck": False, "untick": False, "clear": False, "deselect": False, "disable": False}
STATE_BEFORE = re.compile(
    STATE_POSITION + r"(?P<verb>" + "|".join(STATE_VERBS) + r")\s+(?:the\s+)?$", re.IGNORECASE)
# What may follow such a label: the control's kind ('Enable **auto-registration** checkbox'), a
# remark in parentheses and a full stop, then the item's end, a chain's separator or the next
# clause (a comma, a semicolon, a colon, a dash before a space, 'and', 'then', 'or'). Anything
# else makes the verb no instruction to set a box: 'Check **Policy enforcement** is set to
# "Enabled"' (1.3) is a check. Matched in masked text at the label's end; each optional part
# starts with what only it matches, so a text that fails does so in linear time.
STATE_AFTER = re.compile(
    r"(?:\s+(?:check\s?box|box|switch|toggle|option)\b)?(?:\s*\([^()]*\))?(?:\s*\.)?"
    r"\s*(?:$|→|->|>\s|[,;:]|[-–—]\s|(?:and|then|or)\b)", re.IGNORECASE)
# 'Toggle', 'Turn' and 'Switch' state a switch's state with the way it is to go: before the label
# ('Turn on **X**', 'Switch off **X**'), after it ('Turn **X** on'), or as a value in a bold span
# after it, with an optional 'to' (TOGGLE_VALUES: 'Toggle **Admin user** to **Enabled**', 3.3.2 until #229).
# That value is the state, not a label to click. Where they start is as for STATE_BEFORE.
TOGGLE_BEFORE = re.compile(
    STATE_POSITION + r"(?:toggle|turn|switch)\s+(?:(?P<way>on|off)\s+)?(?:the\s+)?$", re.IGNORECASE)
TOGGLE_WAY = re.compile(r"\s+(?P<way>on|off)\b", re.IGNORECASE)        # 'Turn **X** on'
TOGGLE_TO = re.compile(r"\s+(?:to\s+)?(?=\*\*)", re.IGNORECASE)       # 'Toggle **X** to **Enabled**'
TOGGLE_VALUES = {"enabled": True, "on": True, "disabled": False, "off": False}
# 'Leave' and 'Make sure' or 'Ensure' state a state with a word of STATE_WORDS after the label:
# 'Leave the **Health** metric (under **Metrics**) unchecked' (5.2.8), 'Make sure **X** is
# checked'. Between the label and the word there may be one word naming the control ('metric',
# 'box') and a remark in parentheses; 'Make sure' and 'Ensure' take 'is' before the word, with an
# optional 'that' after them. Where they start is as for STATE_BEFORE. Each optional part starts
# with what only it matches, so a text that fails does so in linear time.
STATE_WORDS = {"checked": True, "ticked": True, "selected": True, "enabled": True, "on": True,
               "unchecked": False, "unticked": False, "cleared": False, "disabled": False, "off": False}
WORDED_BEFORE = re.compile(
    STATE_POSITION + r"(?:(?P<leave>leave)|make\s+sure|ensure)\s+(?:that\s+)?(?:the\s+)?$",
    re.IGNORECASE)
_STATE_WORD = "|".join(STATE_WORDS)
WORDED_KIND = (r"(?:\s+(?!(?:" + _STATE_WORD + r"|is)\b)[^\W\d_][\w-]*)?"   # 'metric', 'box'
               r"(?:\s*\([^()]*\))?")                                        # '(under **Metrics**)'
LEAVE_AFTER = re.compile(WORDED_KIND + r"\s+(?P<state>" + _STATE_WORD + r")\b", re.IGNORECASE)
SURE_AFTER = re.compile(WORDED_KIND + r"\s+is\s+(?P<state>" + _STATE_WORD + r")\b", re.IGNORECASE)
# A code name right after a verb is a step like a bold label: '→ check `x` →', 'choose `x`', 'Select the
# storage account: `x`'. STATE_AFTER says what may follow, so 'Open `x` in VS Code' is none. What is
# checked is set, not toggled; what is opened is a resource.
NAMED_CHOICE = re.compile(
    STATE_POSITION + r"(?P<verb>(?:check|tick|select\s+only)|select|choose|pick|click|open)\s+"
    r"(?:the\s+(?:[\w-]+\s+){0,3}[\w-]+:\s+|the\s+(?:rows?\s+of\s+)?)?(?=`)"
    r"|:\s+(?P<listed>check|tick)\s+(?=`)", re.IGNORECASE)
NAMED_SENTENCE_END = re.compile(r"(?:\s*\([^()]*\))?\.\s")     # STATE_AFTER knows no second sentence
# 'Open `x` and, under **Y**, click **Z**' (5.2.6): two items, so that 'under' stays with Z.
OPEN_THEN_UNDER = re.compile(r"^Open\s+`[^`]+`(?=\s+and,?\s+under\s)", re.IGNORECASE)
CHECKING_VERB = re.compile(r"check|tick|select\s+only", re.IGNORECASE)
# 'Under **Then**, choose **Y**' (4.2.5): X is the field that holds Y. A heading or a menu group takes
# another verb in the guides ('Under **Settings**, select **Networking**').
UNDER_FIELD = re.compile(r"^Under\s+(?P<field>\*\*[^*]+\*\*),\s*choose\s+(?P<value>\*\*[^*]+\*\*)\.?\s*$", re.IGNORECASE)
# A bold span right after 'under' names where the next label is, a menu group or a section heading
# ('Under **Settings**, select **Networking**', 3.4.10; 'Click **Containers** under **Data
# storage**', 4.2.2), not a control: clicking a Portal menu group collapses it. It is no label.
UNDER = re.compile(r"\bunder\s+(?:the\s+)?$", re.IGNORECASE)
# A bold span between 'in the' and the kind of a container names where the next label is, no label
# itself (#342): 'In the **Delete confirmation** dialog, click **Delete**' (1.3.6, 1.3.13), 'In the
# **Overview** blade, locate ...' (3.3).
IN_PLACE = re.compile(r"\bin\s+the\s+$", re.IGNORECASE)
PLACE_KIND = re.compile(r"\s+(?:dialog|blade|pane|panel|window)\b", re.IGNORECASE)
UNDER_TAB = re.compile(r"\s+tabs?\b", re.IGNORECASE)   # 'Under the **Advanced** tab': a tab to click
# '→ **Settings** (expand it if it is collapsed) →' names a blade menu's group, a place like UNDER;
# looked up as a label it matched the top bar's 'Settings' button (#651).
EXPAND_GROUP = re.compile(r"\s*\(expand it if it is collapsed\)", re.IGNORECASE)
# What may stand between two labels of one list after a stating verb: 'Check **A** and **B**',
# 'Uncheck **A**, **B** and **C**'. The later labels take the earlier one's state.
STATE_LIST = re.compile(r"\s*(?:,\s*(?:and\s+|or\s+)?|(?:and|or)\s+)", re.IGNORECASE)

# A table is a form when its header is '<one of these> | Value'.
# 'Parameter | Value' lists CLI flags and is not a form.
FIELD_FIRST_HEADERS = {"field", "property", "setting"}   # rows become 'field' items
TAG_FIRST_HEADERS = {"name", "tag"}                        # rows become 'tag' items
ALERT_HEADER = ("type", "% of budget")                      # rows become alert conditions (#680, 1.3.16)
BOX_FIRST_HEADER = "box"                                   # rows become stated check boxes (#680)
# A Box table's value, remark in parentheses dropped: (checked, stateOnly) as 'Leave **X** checked'
# (a state to keep, no click) or 'Check **X**' (a state to set) gives it.
BOX_STATES = {"ticked": (True, True), "tick it": (True, False),
              "unticked": (False, True), "leave clear": (False, True), "clear": (False, False)}
# A line that asks for a table's rows to be entered: 'Fill in three rows ...:', 'Add four subnets
# ...:', '... with these values:' (#680). Its text, markup stripped, ends with a colon.
TABLE_INTRO = re.compile(r"\b(?:fill in|add|create|enter|with these values)\b", re.IGNORECASE)
# 'there is no text box and no **Add** button' names a control that is absent, nothing to click (#730).
NEGATED = re.compile(r"\b(?:no|(?:do not|don't) (?:pick|select|choose))\s+$", re.IGNORECASE)
# A line that only captions the table after it: '**Remote virtual network summary** (the spoke):' (#730).
TABLE_CAPTION = re.compile(r"^\*\*(?P<caption>[^*]+?)\*\*\s*(?:\([^)]*\))?\s*:?\s*$")

# 'Change **Instance count** to `3`' gives a value to enter (#733). A bold value ('to **Off**') is a
# click and is left to list_item; words ('to the subnet of the table') count only when they run to
# the end of their clause, so 'to the **web** group' stays two clicks.
SET_VERB = re.compile(r"\b(?:change|set)\s+(?:the\s+)?(?=\*\*)", re.IGNORECASE)
_CLAUSE_END = r"(?:→|->|;|,\s*then\b|\.(?:\s|$))"
VALUE_CLAUSE = re.compile(
    r"\*\*(?P<label>(?:\\\*|[^*])+?)\*\*\s+to\s+(?!\*\*)"
    r"(?:`(?P<value>[^`]+)`|(?P<prose>(?:(?!\s*" + _CLAUSE_END + r")[^*])+)(?=\s*(?:" + _CLAUSE_END + r"|$)))")
NOT_BEFORE = re.compile(r"\b(?:not|never|don't)\s+$", re.IGNORECASE)
NEXT_CLAUSE = re.compile(r"\s*,?\s*and\s+(?:the\s+)?(?=\*\*)", re.IGNORECASE)

NON_UI_BOLD = {
    "Expected Result", "Note", "Tip", "Important", "Warning", "Why", "SkyCraft Choice",
    # Captions found in more than one guide, or generic enough for any; no Portal element the
    # guides name is called so. A supervised run answers the rest once.
    "Azure Portal",                            # 1.1-5.2: "Open **Azure Portal**", the site itself
    "Example",          # 2.3: "**Example** (our SkyCraft config):"; 3.3: plain "Example: `dev-skycraft-swc-aci-auth-...`"
    "Result",                                  # 2.2, 4.2: caption ("**Result**: PublicAccess...")
}

# Captions and prose emphasis that one lab's guide uses, by lab (#203). They are no UI label in
# that lab only, so a caption added for one lab never hides a Portal label of the same name in
# another ('Validation', 'Bind', 'group'). Only text that is clearly not a Portal element is
# listed. Once a lab is recorded, its entries can move to its recording as 'ignore' decisions;
# lab 1.1, the only lab recorded so far, has none.
LAB_CAPTIONS: dict[str, frozenset[str]] = {
    "1.3": frozenset({"WITHOUT",                           # emphasis
                      "resource"}),                        # "Locks at **resource** level"
    "2.2": frozenset({"fully private", "private IP"}),     # emphasis
    "3.1": frozenset({"Install Bicep CLI",                 # captions of local-tools steps
                      "Install VS Code Extension",
                      "Review generated Bicep file"}),
    "3.2": frozenset({"Simulating zone failure",           # captions in a conceptual step
                      "Verifying traffic routing",
                      "Restoring service"}),
    "3.4": frozenset({"Version: 2.0 (Staging)",            # text of the local index.html
                      "Blue",                              # colour of the local index.html
                      "Validation",                        # "**Validation**: Add the TXT ..."
                      "Bind"}),                            # "**Bind**: Once validated, ..."
    "4.1": frozenset({"always enabled"}),                  # emphasis
    "4.2": frozenset({"Find the account-level switch",     # captions of 4.2.12's list
                      "Create the `public-demo` container - Private",
                      "Prove the container is not anonymous",
                      "See the container-level switch"}),
    "5.2": frozenset({"backup instance"}),                 # emphasis
    "5.3": frozenset({"Fallback",                          # caption
                      "Dev fallback source",               # captions of an expected outcome
                      "Production source"}),
}
NO_CAPTIONS: frozenset[str] = frozenset()


# Stands in for a line that held nothing but an HTML comment. Unlike "" it does not end a table,
# so a commented-out row in the middle of a form table leaves the rest of the table readable.
HIDDEN = chr(0)


def strip_hidden(lines: list[str]) -> list[str]:
    """Blank out fenced code blocks and HTML comments, keeping line numbers stable.

    A fenced line becomes "". A line that held only comment text becomes HIDDEN; a line that
    is partly commented keeps the text outside the comment.
    """
    out: list[str] = []
    fence: str | None = None          # the opening run, e.g. "````"
    in_comment = False
    for line in lines:
        if not in_comment:
            m = FENCE.match(line)
            if fence is None and m:
                fence = m.group("run")
                out.append("")
                continue
            if fence is not None:
                if (m and m.group("run")[0] == fence[0] and len(m.group("run")) >= len(fence)
                        and not m.group("info").strip()):
                    fence = None
                out.append("")
                continue
        kept: list[str] = []
        position = 0
        touched = in_comment
        while position < len(line):
            if in_comment:
                close = line.find("-->", position)
                if close < 0:
                    position = len(line)
                else:
                    in_comment = False
                    position = close + 3
            else:
                open_at = line.find("<!--", position)
                if open_at < 0:
                    kept.append(line[position:])
                    position = len(line)
                else:
                    kept.append(line[position:open_at])
                    in_comment = True
                    touched = True
                    position = open_at + 4
                    # '<!-->' and '<!--->' are complete, empty comments (HTML spec)
                    for abrupt in (">", "->"):
                        if line.startswith(abrupt, position):
                            in_comment = False
                            position += len(abrupt)
                            break
        text = "".join(kept)
        out.append(HIDDEN if touched and not text.strip() else text)
    return out


def unescape(text: str) -> str:
    return text.replace("\\*", "*")


def clean_label(text: str) -> str:
    text = text.strip().lstrip("*").strip()      # a leading '*' is the Portal's required marker
    return text.strip("“”\"'").strip()


def is_ui_label(text: str, captions: frozenset[str] = NO_CAPTIONS) -> bool:
    """Whether bold text names a UI element: not empty, no caption of every guide (NON_UI_BOLD)
    or of the guide read (captions, from LAB_CAPTIONS), and not ending with a colon."""
    return bool(text) and text not in NON_UI_BOLD and text not in captions and not text.endswith(":")


def strip_value_markup(text: str) -> str:
    text = text.strip()
    text = BOLD.sub(lambda m: unescape(m.group("text")), text)
    return text.replace("`", "").strip()      # code spans anywhere, not only around the value


# '**Zone-redundant** (default)': a bold value is what the Portal shows, the remark after it is the guide's.
REMARKED = re.compile(r"(\*\*[^*]+\*\*)\s+\([^()]*\)")


def field_value(text: str) -> str:
    """The value of a field cell or line: its markup stripped, and a remark after a bold value left out."""
    m = REMARKED.fullmatch(text.strip())
    return strip_value_markup(m.group(1) if m else text)


def value_is_literal(value: str) -> bool:
    """Whether a field value is text to type or pick as written (#202). False when it starts with
    an instruction verb (VALUE_INSTRUCTION) or with 'Your', ends with a colon, or holds a bracket
    token; the rules are in the module docstring."""
    text = value.strip()
    return not (VALUE_INSTRUCTION.match(text) or YOUR.match(text) or text.endswith(":")
                or BRACKET_TOKEN.search(text))


def field_item(label: str, value: str, number: int) -> dict:
    """A 'field' item; '"literal": false' is added when the value is not text to type. 'leave empty'
    becomes '[leave empty]', which the runner skips (recording.value_action), and 'Leave unchecked
    (the default)' the state alone."""
    if LEAVE_EMPTY.match(value):
        return {"kind": "field", "label": label, "value": f"[{value}]", "line": number}
    stated = LEAVE_STATE.match(value)
    if stated:
        value = stated.group("state")
    item = {"kind": "field", "label": label, "value": value, "line": number}
    if not value_is_literal(value):
        item["literal"] = False
    return item


def split_steps(lines: list[str]) -> list[dict]:
    """Return raw step sections: id, title, heading line (1-based) and body lines with numbers."""
    steps: list[dict] = []
    current: dict | None = None
    for number, line in enumerate(lines, start=1):
        m = STEP_HEADING.match(line)
        if m:
            current = {"id": m.group("id"), "title": m.group("title").strip(), "line": number,
                       "body": []}
            steps.append(current)
            continue
        if current is not None and SECTION_END.match(line):
            current = None
            continue
        if current is not None:
            current["body"].append((number, line))
    return steps


def outside_images(lines: list[str]) -> tuple[dict[str, list[str]], list[str]]:
    """Image paths referenced outside every step section (#214): by the id of the step that
    follows them, and the ones after the last step. 1.1's section banner sits under a '##'
    heading, before the section's first step."""
    pending: list[str] = []
    before: dict[str, list[str]] = {}
    inside = False
    for line in lines:
        m = STEP_HEADING.match(line)
        if m:
            inside = True
            if pending:
                before[m.group("id")] = pending
                pending = []
        elif inside and SECTION_END.match(line):
            inside = False
        elif not inside and line != HIDDEN:
            pending.extend(img.group("path") for img in IMAGE.finditer(line))
    return before, pending


def option_regions(body: list[tuple[int, str]]) -> tuple[list[str | int], list[str]]:
    """Where each body line sits, and the name of each option ('1', 'A', 'B') in heading order.

    A line is 'step' when the step has no Option headings; otherwise it is the index of the
    option whose body holds it (0 for the first heading), 'outside' (before the first option,
    or under another '####' heading) or 'heading'."""
    if not any(OPTION_HEADING.match(line) for _, line in body):
        return ["step"] * len(body), []
    regions: list[str | int] = []
    options: list[str] = []
    region: str | int = "outside"
    for _, line in body:
        m = OPTION_HEADING.match(line)
        if m:
            region = len(options)
            options.append(m.group("n"))
            regions.append("heading")
        elif SUBHEADING.match(line):
            region = "outside"
            regions.append("heading")
        else:
            regions.append(region)
    return regions, options


def following_list(body: list[tuple[int, str]], start: int) -> tuple[list[str], int]:
    """The item texts of the list at body[start] (blank lines before it are skipped), markup
    stripped as for values, and the index of the first line after it; start when no list
    follows. The list ends at the first line that is not a list item, a blank line included,
    at an item indented less than the first one (stricter than CommonMark, which keeps an item
    up to three columns less in the list) and at the first one's indent with the other marker
    kind (numbered or bullet): the next numbered step after a nested list. An Expected Result
    line ends it too."""
    position = next_line(body, start)
    parts: list[str] = []
    after = start
    first: tuple[int, bool] | None = None       # indent and marker kind of the first item
    while position < len(body):
        line = body[position][1].expandtabs(4)
        if line != HIDDEN:
            li = LIST_ITEM.match(line)
            if not li or EXPECTED.match(line):
                break
            shape = (indent_of(line), bool(ORDERED_ITEM.match(line)))
            if first is None:
                first = shape
            elif shape[0] < first[0] or (shape[0] == first[0] and shape[1] != first[1]):
                break
            parts.append(strip_value_markup(li.group("text")))
            after = position + 1
        position += 1
    return parts, after


def expected_text(body: list[tuple[int, str]], index: int) -> tuple[str, int]:
    """The text of the Expected Result on body[index], and the index of the first line after it.

    The text is what follows the colon. When nothing does, it is the list right after the line
    (blank lines between are allowed): its items joined with '; ', markup stripped as for values.
    When the text itself ends with a colon, the list after it is read the same way and joined
    to the text by join_checks (#224): 'to verify: Name: x; Location: y'.
    """
    text = EXPECTED.match(body[index][1]).group("text").strip()
    if text and not text.endswith(":"):
        return text, index + 1
    parts, after = following_list(body, index + 1)
    if not parts:
        return text, index + 1
    return join_checks(text, parts), after


def join_checks(text: str | None, checks: list[str]) -> str | None:
    """An Expected Result text with check items joined to it (#224): the items with '; '
    between them, after a space when the text ends with sentence punctuation (SENTENCE_END) and
    after '; ' otherwise. The text alone when there are no checks, the checks alone when there
    is no text."""
    if not checks:
        return text
    joined = "; ".join(checks)
    if not text:
        return joined
    return f"{text} {joined}" if text.endswith(SENTENCE_END) else f"{text}; {joined}"


def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip())


def introduces_checks(text: str) -> bool:
    """Whether a line's text, markup stripped, introduces checks: it ends with the word 'verify:'
    (#224), or starts with 'Verify' or 'Confirm' and ends with a colon (#246)."""
    return bool(VERIFY_INTRO.search(text)) or (bool(CHECK_VERB.match(text)) and text.endswith(":"))


def next_line(body: list[tuple[int, str]], start: int) -> int:
    """The index of the first line from body[start] on that is neither blank nor HIDDEN."""
    position = start
    while position < len(body) and (body[position][1] == HIDDEN or not body[position][1].strip()):
        position += 1
    return position


def table_checks(body: list[tuple[int, str]], start: int) -> tuple[list[str], int]:
    """The rows of the form table at body[start] (blank lines before it are skipped) as checks,
    'Label: value' with markup stripped as for values, and the index of the first line after
    it (#246); no checks and start when no table follows or the table is not a form
    (table_form). Like parse_items, a HIDDEN line neither ends nor joins the table."""
    position = next_line(body, start)
    if position >= len(body) or not TABLE_ROW.match(body[position][1]):
        return [], start
    parts: list[str] = []
    form: str | None = None
    header = True
    after = start
    while position < len(body):
        row = TABLE_ROW.match(body[position][1])
        if not row and body[position][1] != HIDDEN:
            break
        position += 1
        if not row:
            continue
        cells = [c.strip() for c in row.group("cells").split("|")]
        filled = [c for c in cells if c]
        if filled and all(SEPARATOR_CELL.match(c) for c in filled):
            continue
        if header:
            header, form = False, table_form(cells)
            if not form:
                return [], start                 # informational: not read, as in parse_items
            continue
        after = position
        if len(cells) < 2 or not cells[0]:
            continue
        label, value = clean_label(strip_value_markup(cells[0])), strip_value_markup(cells[1])
        parts.append(f"{label}: {value}" if value else label)
    return parts, after


def check_list(body: list[tuple[int, str]], index: int) -> tuple[list[str], int] | None:
    """The checks that the line body[index] introduces (introduces_checks; #224, #246): their
    texts, markup stripped as for values, and the index of the first line after them. None when
    the line introduces none.

    A form table right after the line (blank lines between are allowed) gives one check per row
    (table_checks). Otherwise, after a list item, the checks are the list items indented deeper
    than it; blank lines among them are skipped, so the list ends at the first non-blank line
    that is not a deeper list item, or that is an Expected Result. When no item is deeper, a
    numbered item takes the bullet list right after it at its own indent (following_list), which
    Markdown starts as a new list, so the list ends where the next numbered step starts. After
    any other line, the checks are the list right after the line (following_list).
    """
    line = body[index][1].expandtabs(4)
    li = LIST_ITEM.match(line)
    if not introduces_checks(strip_value_markup(li.group("text") if li else line)):
        return None
    table = table_checks(body, index + 1)
    if table[0]:
        return table
    if not li:
        return following_list(body, index + 1)
    depth = indent_of(line)
    parts: list[str] = []
    after = position = index + 1
    while position < len(body):
        current = body[position][1].expandtabs(4)
        if current == HIDDEN or not current.strip():
            position += 1
            continue
        item = LIST_ITEM.match(current)
        if not item or indent_of(current) <= depth or EXPECTED.match(current):
            break                              # read_step reads an Expected Result as usual
        parts.append(strip_value_markup(item.group("text")))
        position += 1
        after = position
    if not parts and ORDERED_ITEM.match(line) and position < len(body):
        current = body[position][1].expandtabs(4)
        if (LIST_ITEM.match(current) and not ORDERED_ITEM.match(current)
                and indent_of(current) == depth):     # following_list stops at an Expected Result
            return following_list(body, index + 1)
    return parts, after


def read_step(body: list[tuple[int, str]], captions: frozenset[str] = NO_CAPTIONS
              ) -> tuple[list[dict], str | None, list[str], str | None]:
    """Items, Expected Result and images of one step section, and the name of the option they
    were read from ('1', 'A', 'B'; None when the step has no Option headings).

    The option is the first one whose body yields at least one item, or the first one when none
    does (#201): 3.2.1's Option A is CLI-only and its Option B is the Portal path.
    """
    regions, options = option_regions(body)
    if not options:
        return (*read_option(body, regions, None, captions), None)
    for index, name in enumerate(options):
        read = read_option(body, regions, index, captions)
        own = {number for (number, _), region in zip(body, regions) if region == index}
        if any(item["line"] in own for item in read[0]):   # an item of the option itself
            return (*read, name)
    return (*read_option(body, regions, 0, captions), options[0])


def read_option(body: list[tuple[int, str]], regions: list[str | int], chosen: int | None,
                captions: frozenset[str] = NO_CAPTIONS) -> tuple[list[dict], str | None, list[str]]:
    """Items, Expected Result and images of one step section, read through the option at index
    `chosen` of option_regions (None for a step without Option headings).

    Items come from the whole body, or from the chosen option only. The Expected Result is the
    first one in the step that is not inside another option's body; when there is none, the
    first one in a later option (the standard puts a single one after Option 3), never one in
    an earlier option, which describes that option's path. The items of a check list are read
    where items are; each list becomes one 'check' item at its place in the step (#292).
    """
    item_lines: list[tuple[int, str]] = []
    expected: str | None = None
    fallback: str | None = None
    checks: list[dict] = []
    index = 0
    while index < len(body):
        if EXPECTED.match(body[index][1]):
            text, after = expected_text(body, index)
            in_other = isinstance(regions[index], int) and regions[index] != chosen
            earlier = in_other and chosen is not None and regions[index] < chosen
            if text and not in_other and expected is None:
                expected = text
            elif text and fallback is None and not earlier:
                fallback = text
            index = after
            continue
        if EXPECTED_VIEW.match(body[index][1]):
            index = max(following_list(body, index + 1)[1], index + 1)
            continue
        if regions[index] in ("step", "outside") or regions[index] == chosen:
            found = check_list(body, index)
            li = LIST_ITEM.match(body[index][1])
            if not (found and found[0] and li and SHOWN_LABEL.match(li.group("text").strip())):
                item_lines.append(body[index])  # the line that introduces checks is read too
            if found and found[0]:
                checks.append({"kind": "check", "text": "; ".join(found[0]), "line": body[index][0]})
                index = found[1]
                continue
        index += 1
    items, images = parse_items(item_lines, captions)
    if all(item.get("byHand") for item in items):
        items = []                            # nothing in the Portal: no step for the runner
    if not any(ORDERED_ITEM.match(line) for _, line in item_lines):
        # no numbered item: its lists describe and give no click; fields, tags and unread tables stay (#342)
        items = [item for item in items if item["kind"] in ("field", "tag", "unread")]
    items = sorted(items + checks, key=lambda item: item["line"])    # stable: a check follows its intro
    return items, expected if expected is not None else fallback, images


def table_form(header: list[str]) -> str | None:
    """'field', 'tag', 'box' or 'alert' when a table's header row makes it a form; None for any
    other table."""
    if len(header) >= 2 and tuple(strip_value_markup(c).lower() for c in header[:2]) == ALERT_HEADER:
        return "alert"
    if len(header) < 2 or strip_value_markup(header[1]).lower() != "value":
        return None
    first = strip_value_markup(header[0]).lower()
    if first in FIELD_FIRST_HEADERS:
        return "field"
    if first in TAG_FIRST_HEADERS:
        return "tag"
    if first == BOX_FIRST_HEADER:
        return "box"
    return None


def introduces_table(text: str) -> bool:
    """Whether a line's text asks for the rows of the table after it to be entered (TABLE_INTRO,
    #680); a line that introduces checks (introduces_checks) does not."""
    li = LIST_ITEM.match(text)
    plain = strip_value_markup(li.group("text") if li else text)
    return plain.endswith(":") and bool(TABLE_INTRO.search(plain)) and not introduces_checks(plain)


def box_item(cells: list[str], number: int) -> dict | None:
    """The stated check box of one '| **Label** | Ticked |' row of a Box table (#680), as
    list_item reads 'Leave **Label** checked' or 'Check **Label**'; None for a row whose label is
    not bold or whose value is no state of BOX_STATES."""
    bold = re.fullmatch(BOLD.pattern, cells[0])
    value = re.sub(r"\s*\([^)]*\)", "", strip_value_markup(cells[1])).strip().rstrip(".").lower()
    if not bold or value not in BOX_STATES:
        return None
    checked, only = BOX_STATES[value]
    # Not clean_label: it strips the closing quote of "Allow 'a' to access 'b'".
    item = {"kind": "action", "labels": [unescape(bold.group("text")).strip().lstrip("*").strip()],
            "checked" if checked else "unchecked": [0]}
    if only:
        item["stateOnly"] = [0]
    item["line"] = number
    return item


# A field value that names options of a multi-select list: 'Select **Read** and **List** only',
# 'Select **A**, **B** and **C**' (4.4.3's Permissions, #745).
SELECT_OPTIONS = re.compile(r"Select\s+(?P<names>\*\*[^*]+\*\*(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+)\*\*[^*]+\*\*)*)"
                            r"(?P<only>\s+only)?\s*\.?")


def select_options_item(label: str, cell: str, number: int) -> dict | None:
    """The navigation item for a field row whose value picks options of a multi-select list: the
    field opens the list and every bold name is set checked and never clicked as a button
    ('stateOnly'); 'only' adds '"only": true', the names are all the list may have ticked."""
    m = SELECT_OPTIONS.fullmatch(cell.strip())
    if not m:
        return None
    names = [clean_label(unescape(b.group("text"))) for b in BOLD.finditer(m.group("names"))]
    item = {"kind": "navigation", "field": label, "labels": names, "checked": list(range(len(names))),
            "stateOnly": list(range(len(names))), "line": number}
    if m.group("only"):
        item["only"] = True
    return item


def table_row_item(cells: list[str], form: str | None, number: int) -> dict | None:
    """The field, tag or check box item for one data row of a form table; None for any other row."""
    if not form or len(cells) < 2 or not cells[0]:
        return None
    if form == "box":
        return box_item(cells, number)
    if form == "alert":
        percent = strip_value_markup(cells[1])
        return ({"kind": "alert", "type": strip_value_markup(cells[0]), "percent": percent, "line": number}
                if re.fullmatch(r"\d+(?:\.\d+)?", percent) else None)
    key, value = clean_label(strip_value_markup(cells[0])), strip_value_markup(cells[1])
    if form == "field":
        return select_options_item(key, cells[1], number) or field_item(key, field_value(cells[1]), number)
    return {"kind": "tag", "name": key, "value": value, "line": number}


def plain_field(text: str, number: int, captions: frozenset[str] = NO_CAPTIONS) -> dict | None:
    """The field item for 'Label: **value**' or 'Label: `value`' whose label is plain text
    (#198); None for any other item. The rules are in the module docstring."""
    m = PLAIN_FIELD.match(text)
    if not m:
        return None
    label = m.group("label").strip()
    if not is_plain_field_label(label, captions):
        return None
    if BOLD.search(m.group("rest")) or CHAIN.search(m.group("rest")):
        return None                                # two values (actions) or a chain (picker_field)
    return field_item(label, strip_value_markup(m.group("span")), number)


def is_plain_field_label(label: str, captions: frozenset[str] = NO_CAPTIONS) -> bool:
    """Whether the plain text before a colon can be a Portal field's label (#198): a UI label,
    not an instruction and at most PLAIN_LABEL_MAX_WORDS words."""
    return (is_ui_label(label, captions) and not INSTRUCTION.match(label)
            and len(label.split()) <= PLAIN_LABEL_MAX_WORDS)


def mask_spans(text: str) -> str:
    """`text` with the inside of every bold and code span masked, offsets kept, so that a chain
    separator or a full stop inside a span is not found."""
    masked = BOLD.sub(lambda m: "*" * len(m.group(0)), text)
    return CODE.sub(lambda m: "`" + "x" * len(m.group("text")) + "`", masked)


def chain_sentence(text: str) -> str:
    """`text` up to the first full stop that ends a sentence after the chain's first separator
    (SENTENCE_STOP, #250) and is followed by a description: '`public-demo` → **Change access
    level**. The **Anonymous access level** dropdown lists ...' (4.2.12) describes the dialog
    the chain opened. A full stop followed by an instruction (INSTRUCTION: '... → **B**. Click
    **Save**.') or by text that holds another separator ('Then **C** → **D**') goes on to the
    next one. The whole text when it has no separator outside a span, or no such full stop."""
    masked = mask_spans(text)
    separators = [m.start() for m in CHAIN.finditer(masked)]
    if not separators:
        return text
    last = separators[-1]            # a stop before it has another separator after it
    for stop in SENTENCE_STOP.finditer(masked, CHAIN.search(masked).end()):
        if not (stop.end() <= last or INSTRUCTION_NEXT.match(masked, stop.end())):
            return text[:stop.end()]
    return text


def picker_field(text: str, captions: frozenset[str] = NO_CAPTIONS) -> tuple[str, int] | None:
    """(label, offset of the chain) when the chain in `text` picks the value of a field with a
    plain label (#250): 'Flow log type: **Virtual network** → ... → `prod-skycraft-swc-vnet`'
    (5.3.5). The label must be a field label (is_plain_field_label) and no lead-in
    (CHAIN_LEAD_IN: 'In the portal:', 'Increase the quota:', 'Azure creates:'), and the chain's
    first step after it one bold or code span alone, the value as the picker lists it. None for
    any other text."""
    m = PLAIN_LABEL_START.match(text)
    if not m:
        return None
    label = m.group("label").strip()
    if not is_plain_field_label(label, captions) or CHAIN_LEAD_IN.search(label):
        return None
    rest = text[m.end():]
    first = CHAIN.search(mask_spans(rest))
    if not first or not VALUE_SPAN.fullmatch(rest[:first.start()].strip()):
        return None
    return label, m.end()


def chain_resources(text: str) -> list[tuple[int, str]]:
    """(offset, name) of each resource name the chain in `text` gives (#199, #250): a step that
    is a code span, maybe with a verb and the resource's kind around it (RESOURCE_STEP). A path
    gives one name per segment, in order (RESOURCE_PATH). A separator inside a bold or code span
    does not end a step."""
    masked = mask_spans(text)
    bounds = [0] + [at for m in CHAIN.finditer(masked) for at in m.span()] + [len(text)]
    found = []
    for start, end in zip(bounds[::2], bounds[1::2]):
        step = RESOURCE_STEP.match(text[start:end].strip())
        if step:
            name = step.group("name").strip()
            at = text.index("`", start)
            browse = (step.group("verb") or "").lower().startswith("browse")
            segments = name.split("/") if browse and RESOURCE_PATH.fullmatch(name) else [name]
            found.extend((at + index, segment) for index, segment in enumerate(segments))
    return found


def named_choices(text: str, start: int = 0) -> list[tuple[int, int, str, str]]:
    """(start, end, name, kind) of each code name of `text` from `start` on that a verb right before it
    makes a step (NAMED_CHOICE); kind is 'checked', 'resource' or 'label'. 'check `a` and `b`' gives both."""
    if FILTER_CHECK.search(text):
        return []                         # the value of a filter (#718), list_item's "filter"
    masked = mask_spans(text)
    found = []
    for verb in NAMED_CHOICE.finditer(masked, start):
        word = verb.group("verb") or verb.group("listed")
        kind = ("checked" if CHECKING_VERB.fullmatch(word) else "resource" if word.lower() == "open" else "label")
        at = verb.end()
        while (span := CODE.match(masked, at)) and (STATE_AFTER.match(masked, span.end())
                                                    or NAMED_SENTENCE_END.match(masked, span.end())):
            following = STATE_LIST.match(masked, span.end())
            listed = following and CODE.match(masked, following.end())
            if kind == "resource" and listed:
                break                     # 'Open `a` and `b`' names no one page
            found.append((at, span.end(), text[at + 1:span.end() - 1].strip(), kind))
            if not listed:
                break
            at = following.end()
    return found


def toggled_state(masked: str, spans: list[tuple[int, int, str]], index: int,
                  since: int = 0) -> tuple[bool, int, int | None] | None:
    """(state, where the instruction ends, start of the value span or None) when a switch verb
    (TOGGLE_BEFORE) stands right before the label spans[index] and states the way it is to go:
    'Turn on **X**', 'Turn **X** on' (TOGGLE_WAY), or 'Toggle **X** to **Enabled**', the next
    span holding one of TOGGLE_VALUES right after the label (TOGGLE_TO). None otherwise. The
    verb is looked for from `since` on, the end of the span before the label."""
    start, end, _ = spans[index]
    toggle = TOGGLE_BEFORE.search(masked, since, start)
    if not toggle:
        return None
    if toggle.group("way"):
        return toggle.group("way").lower() == "on", end, None
    way = TOGGLE_WAY.match(masked, end)
    if way:
        return way.group("way").lower() == "on", way.end(), None
    to = TOGGLE_TO.match(masked, end)
    if to and index + 1 < len(spans) and spans[index + 1][0] == to.end():
        value = spans[index + 1][2].casefold()
        if value in TOGGLE_VALUES:
            return TOGGLE_VALUES[value], spans[index + 1][1], spans[index + 1][0]
    return None


def worded_state(masked: str, start: int, end: int, since: int = 0) -> tuple[bool, int, None] | None:
    """(state, where the instruction ends, None) when 'Leave', 'Make sure' or 'Ensure' stands
    right before the label at masked[start:end] (WORDED_BEFORE, looked for from `since` on) and
    a word of STATE_WORDS follows it (LEAVE_AFTER, SURE_AFTER): 'Leave **X** unchecked', 'Ensure
    **X** is enabled'. None otherwise."""
    before = WORDED_BEFORE.search(masked, since, start)
    if not before:
        return None
    after = (LEAVE_AFTER if before.group("leave") else SURE_AFTER).match(masked, end)
    return (STATE_WORDS[after.group("state").lower()], after.end(), None) if after else None


def stated_states(text: str, spans: list[tuple[int, int, str]]
                  ) -> tuple[dict[int, tuple[bool, bool]], set[int]]:
    """The state each bold label of `text` is to be in (#296), by the label's start, and the
    starts of the bold spans that are no label. `spans` are the labels' (start, end, label), in
    order; a label without a state is left out of the first. A state is (checked, only): `only`
    when the words that state it are no click (a switch's value, 'Leave', 'Make sure'), so the
    label is to be set and never clicked; a verb of STATE_VERBS may name a button too ('Enable
    ...'), which is clicked.

    A label has a state when a verb of STATE_VERBS stands right before it (STATE_BEFORE), a
    switch verb with the way it is to go around it (toggled_state), or 'Leave', 'Make sure' or
    'Ensure' with a state word after it (worded_state), and only what STATE_AFTER
    allows follows the instruction; a label that follows a label with a state and only a list's
    comma or 'and' (STATE_LIST) takes the same state: 'Uncheck **A**, **B** and **C**'. No label
    is the value of a switch ('**Enabled**' in 'Toggle **X** to **Enabled**') and a place right
    after 'under' (UNDER: 'Under **Settings**, select ...'), unless 'tab' follows the place ('Under
    the **Advanced** tab, ...'): a tab is clicked. Nor is a menu group the guide says to expand
    ('→ **Settings** (expand it if it is collapsed) →', EXPAND_GROUP)."""
    masked = mask_spans(text)
    states: dict[int, tuple[bool, bool]] = {}
    dropped: set[int] = set()
    previous: tuple[int, tuple[bool, bool]] | None = None   # (end, state) of the last label with one
    for index, (start, end, _) in enumerate(spans):
        if start in dropped or start in states:
            continue                  # a switch's value read with its label, or a label of a 'Leave' list
        # What stands before the label is looked for from the end of the span before it on, so
        # an item of n spans is read in linear time, not in time n squared.
        since = spans[index - 1][1] if index else 0
        if ((UNDER.search(masked, since, start) and not UNDER_TAB.match(masked, end))
                or (IN_PLACE.search(masked, since, start) and PLACE_KIND.match(masked, end))
                or EXPAND_GROUP.match(masked, end)
                or NEGATED.search(masked, since, start)):
            dropped.add(start)
            previous = None
            continue
        leave = WORDED_BEFORE.search(masked, since, start)
        if leave and leave.group("leave"):
            # 'Leave **A**, **B** and **C** unticked': one state word after the list is every label's (#730).
            last = index
            while last + 1 < len(spans) and STATE_LIST.fullmatch(masked, spans[last][1], spans[last + 1][0]):
                last += 1
            word = LEAVE_AFTER.match(masked, spans[last][1]) if last > index else None
            if word:
                state = (STATE_WORDS[word.group("state").lower()], True)
                states.update({at: state for at, _, _ in spans[index:last + 1]})
                previous = (spans[last][1], state)
                continue
        toggled = toggled_state(masked, spans, index, since) or worded_state(masked, start, end, since)
        if toggled:
            checked, after, value = toggled
            state = (checked, True)
            if not STATE_AFTER.match(masked, after):
                previous = None
                continue
            if value is not None:
                dropped.add(value)
        elif not STATE_AFTER.match(masked, end):
            previous = None
            continue
        elif before := STATE_BEFORE.search(masked, since, start):
            state, after = (STATE_VERBS[before.group("verb").lower()], False), end
        elif previous and STATE_LIST.fullmatch(masked, previous[0], start):
            state, after = previous[1], end
        else:
            previous = None
            continue
        states[start] = state
        previous = (after, state)
    return states, dropped


def mark_states(item: dict, starts: list[int | None], states: dict[int, tuple[bool, bool]]) -> None:
    """Add '"checked"' and '"unchecked"', the indices into the item's labels of those whose start
    (`starts`, in label order; None for a resource name) has that state in `states` (#296), and
    '"stateOnly"', those of them that are to be set and never clicked. Only an item with such a
    label carries the key."""
    stated = [(index, states[at]) for index, at in enumerate(starts) if at is not None and at in states]
    for key, indices in (("checked", [index for index, (checked, _) in stated if checked]),
                         ("unchecked", [index for index, (checked, _) in stated if not checked]),
                         ("stateOnly", [index for index, (_, only) in stated if only])):
        if indices:
            item[key] = indices


def list_item(text: str, number: int, captions: frozenset[str] = NO_CAPTIONS) -> dict | None:
    """The field, search, navigation or action item for the text of one list item; None for
    none. `captions` are the guide's own captions (LAB_CAPTIONS), no UI label in it."""
    if YOUR_SUBSCRIPTION.match(text):
        return {"kind": "action", "labels": [SUBSCRIPTION_TOKEN], "line": number}
    if YOUR_ACCOUNT_SEARCH.match(text):
        return {"kind": "search", "labels": [ACCOUNT_TOKEN], "scope": "blade", "line": number}
    if YOUR_ACCOUNT_CLICK.match(text):
        return {"kind": "action", "labels": [ACCOUNT_TOKEN], "line": number}
    second = SECOND_CONTROL.search(mask_spans(text))
    if second:
        text = text[:second.start()]
    box = SEARCH_BOX.match(text.strip())
    if box:
        return {"kind": "search", "labels": [clean_label(unescape(box.group("label")))], "scope": "global",
                "line": number}
    s = SEARCH_FOR.match(text.strip())
    if s:
        label = clean_label(unescape(s.group("label")))
        if is_ui_label(label, captions):
            names_portal = bool(s.group("portal")) or "portal" in (s.group("where") or "").lower()
            scope = "global" if names_portal or GLOBAL_SEARCH.search(text) else "blade"
            return {"kind": "search", "labels": [label], "scope": scope, "line": number}
    f = LIST_FIELD.match(text)
    if f:
        label = clean_label(unescape(f.group("label")))
        if is_ui_label(label, captions):
            value = f.group("value").strip()
            if value.endswith("."):
                value = value[:-1]                 # before the markup, so "`staging`." works
            return field_item(label, strip_value_markup(value), number)
        if label and not CAPTION_INSTRUCTION.match(f.group("value").strip()):
            return None                            # a caption before a description (#203)
    field = plain_field(text.strip(), number, captions)
    if field:
        return field
    under = UNDER_FIELD.match(text.strip())
    if under:
        return field_item(clean_label(strip_value_markup(under.group("field"))),
                          strip_value_markup(under.group("value")), number)
    chain = bool(CHAIN.search(text))
    if chain:
        text = chain_sentence(text)            # the sentence after a chain describes, it is no step
    picker = picker_field(text, captions) if chain else None
    start = picker[1] if picker else 0          # a picker's chain starts after its label
    spans = [(b.start(), b.end(), clean_label(unescape(b.group("text")))) for b in BOLD.finditer(text, start)]
    spans = [(at, end, label) for at, end, label in spans if is_ui_label(label, captions)]
    # The check boxes to set, and the switch values and places that are no label (#296).
    states, dropped = stated_states(text, spans)
    bold = [(at, label) for at, _, label in spans if at not in dropped]
    chained = [(start + at, name) for at, name in (chain_resources(text[start:]) if chain else [])]
    taken = {at for at, _ in chained}
    named = [choice for choice in named_choices(text, start) if choice[0] not in taken]
    spans += [(at, end, name) for at, end, name, _ in named]
    bold = sorted(bold + [(at, name) for at, _, name, _ in named])
    opened = {at for at, _, _, kind in named if kind == "resource"}
    states.update({at: (True, False) for at, _, _, kind in named if kind == "checked"})
    # A chain's bold labels and resource names, in the order they appear (#199).
    steps = sorted([(at, label, at in opened) for at, label in bold] + [(at, name, True) for at, name in chained])
    if (picker and steps) or (chain and len(steps) > 1):
        item = {"kind": "navigation"}
        if CONDITIONAL.match(text):
            item["conditional"] = True
        if not picker and not steps[0][2] and FROM_ANYWHERE.match(text):
            item["fromAnywhere"] = True        # the first label may be opened by the search (#689)
        if picker:
            item["field"] = picker[0]          # open the field's picker, then the chain (#250)
        item["labels"] = [label for _, label, _ in steps]
        resources = [index for index, (_, _, resource) in enumerate(steps) if resource]
        if resources:
            item["resources"] = resources
        mark_states(item, [None if resource else at for at, _, resource in steps], states)
        item["line"] = number
        return item
    if not bold:
        return None
    item = {"kind": "action", "labels": [label for _, label in bold]}
    if opened:
        item["resources"] = [index for index, (at, _) in enumerate(bold) if at in opened]
    if CONDITIONAL.match(text):
        item["conditional"] = True
    if len(bold) == 1 and FROM_ANYWHERE.match(text):
        item["fromAnywhere"] = True            # 'Navigate to **Virtual networks**' alone (#689)
    mark_states(item, [at for at, _ in bold], states)
    # The same label twice, one of them named a tab ('Click the **Review + assign** tab, then click
    # **Review + assign**', 1.2.4): the runner takes the tab for that label, the button for the
    # other (#745). Only the first of a repeated label can be the tab ('this section works with the
    # **ARM template** tab', 3.1.1, repeats a label that was only listed before).
    labels = [label for _, label in bold]
    ends = {a: e for a, e, _ in spans}      # linear: an item may hold thousands of labels
    roles = [ROLE_WORD.match(text, ends[at]) for at, _ in bold]
    if any(roles):
        item["roles"] = [ROLE_OF_WORD[m.group("word").lower()] if m else None for m in roles]
    tabs = [index for index, (at, label) in enumerate(bold)
            if labels.count(label) > 1 and labels.index(label) == index and UNDER_TAB.match(text, next(e for a, e, _ in spans if a == at))]
    if tabs:
        item["tabs"] = tabs
    # The place 'Under **X**, click **Y**' names: two controls may be called Y ('Create new' under
    # the resource group and under the public IP address, 2.2.10), so the runner takes the one
    # below X (#703); the key belongs to the first label.
    within = [label for at, _, label in spans if at in dropped and UNDER.search(text[:at])]
    if len(within) == 1:
        item["within"] = within[0]
    row = ROW_OF.search(text[:bold[0][0]])
    if row:
        item["row"] = row.group("row").strip()     # before the first label: the row it is in
    near = NEXT_TO.search(text[:bold[0][0]])
    if near and "within" not in item:
        item["nextTo"] = next(g for g in near.groups() if g).strip()   # first label's neighbour text
    if DATE_RANGE_BUTTON.match(text):
        item["opens"] = "date range"       # the runner opens the toolbar's period button first (#716)
    if FILTER_CHECK.search(text):
        codes = [c.group("text").strip() for c in CODE.finditer(text)]
        if codes[-2:]:     # `tag` with the value `value`, or the one value of 'Resource group name' (#718)
            item["filter"] = {"value": codes[-1], **({"name": codes[-2]} if len(codes) > 1 else {})}
    item["line"] = number
    return item


def value_clauses(text: str) -> list[re.Match]:
    """The VALUE_CLAUSE matches of each 'change|set **X** to ...' in `text`, with those of the
    ' and **Y** to ...' that follow it (#733)."""
    found = []
    for verb in SET_VERB.finditer(text):
        if NOT_BEFORE.search(text, 0, verb.start()):
            continue                          # 'Do not change **X** to `v`'
        at = verb.end()
        while clause := VALUE_CLAUSE.match(text, at):
            found.append(clause)
            following = NEXT_CLAUSE.match(text, clause.end())
            if not following:
                break
            at = following.end()
    return found


def search_split(text: str, number: int, captions: frozenset[str]) -> list[dict] | None:
    """The items of a text that searches, or opens a resource (OPEN_THEN_UNDER), and then goes on.
    For a search (SEARCH_THEN, CODE_SEARCH): those before the
    search, the search, and those after it; None when no step follows the search. The search is for
    the result the guide picks when it names one ('search for **Xs** and pick **X** from the results').
    shortcut: SEARCH_THEN is always the Portal's search; read the scope as SEARCH_FOR does once a guide
    searches an open blade's own box and goes on in the same sentence."""
    opened = OPEN_THEN_UNDER.match(text)
    if opened:
        return (list_items(opened.group(0), number, captions)
                + list_items(JOINER.sub("", text[opened.end():], count=1), number, captions))
    then = SEARCH_THEN.search(text)
    code = None if then else CODE_SEARCH.search(text)
    if then:
        label = clean_label(unescape(then.group("pick") or then.group("label") or then.group("typed")))
        at, end, scope, rest = then.start(), then.end(), "global", text[then.end():]
    elif code:
        label = strip_value_markup(code.group("span"))
        at, end, scope = code.start(), code.end(), "blade"
        rest = SELECT_IT.sub(lambda _: f"select **{label}**", text[end:], count=1)
    else:
        return None
    after = list_items(JOINER.sub("", rest, count=1), number, captions)
    if not is_ui_label(label, captions) or not (after or (then and then.group("pick"))):
        return None
    return (list_items(text[:at].strip(), number, captions)
            + [{"kind": "search", "labels": [label], "scope": scope, "line": number}] + after)


def list_items(text: str, number: int, captions: frozenset[str] = NO_CAPTIONS) -> list[dict]:
    """The items of one list item: list_item's, unless it gives a value in prose (value_clauses):
    then a 'field' item per value, and list_item's reading of the text around it (#733). A search
    with more steps after it gives the search first, then the items of the rest (search_split)."""
    split = search_split(text, number, captions)
    if split is not None:
        return split
    whole = list_item(text, number, captions)
    if whole is None:
        return []                             # a caption before a description (#203): no value either
    items: list[dict | None] = []
    at = 0
    for clause in value_clauses(text):
        label = clean_label(unescape(clause.group("label")))
        if not is_ui_label(label, captions):
            continue
        items.append(list_item(text[at:clause.start()].strip(), number, captions))
        value = clause.group("value")
        field = field_item(label, value if value is not None else strip_value_markup(clause.group("prose")), number)
        if value is None:
            field.update(literal=False, prose=True)    # words about the value: never typed
        items.append(field)
        at = clause.end()
    if not at:
        return [whole]
    # shortcut: 'If ..., set **X** to `v`' loses its condition; test_parse.py fails a guide that has one.
    items.append(list_item(text[at:].strip(), number, captions))
    return [item for item in items if item]


def parse_items(lines: list[tuple[int, str]], captions: frozenset[str] = NO_CAPTIONS
                ) -> tuple[list[dict], list[str]]:
    """Items and image paths of the lines a step is read from, in document order. `captions`
    are the guide's own captions (LAB_CAPTIONS)."""
    items: list[dict] = []
    images: list[str] = []
    in_table = False
    form: str | None = None               # "field", "tag", "box" or None (informational) for this table
    caption: str | None = None            # the bold caption line right before this table (#730)
    before = ""                           # the last line with text before a table
    numbered = False                      # a numbered item came before: the step's lists have begun
    leading: list[tuple[dict, list[str]]] = []            # tables of rows to enter before the first one
    first_cells: list[str] | None = None               # the rows of the leading table being read
    only_if: tuple[int, dict] | None = None    # (indent of the lead, its condition) while its lines go on (#745)
    absent: tuple[int, dict] | None = None     # (target item number, condition) of an ONLY_IF_ABSENT lead
    for number, line in lines:
        if line == HIDDEN:
            continue                      # a commented-out line neither ends nor extends a table
        if only_if and line.strip() and len(line) - len(line.lstrip()) <= only_if[0]:
            only_if = None                # a line at the lead's own depth ends what it governs
        numbered_line = ORDERED_NUMBER.match(line)
        if absent and numbered_line and int(numbered_line.group("number")) == absent[0]:
            absent = None                 # the item the guide says to go on to
        images.extend(img.group("path") for img in IMAGE.finditer(line))
        row = TABLE_ROW.match(line)
        if row:
            cells = [c.strip() for c in row.group("cells").split("|")]
            filled = [c for c in cells if c]
            if filled and all(SEPARATOR_CELL.match(c) for c in filled):
                continue
            if not in_table:
                in_table, form = True, table_form(cells)   # the header row
                caption_match = TABLE_CAPTION.match(before.strip())
                caption = strip_value_markup(caption_match.group("caption")) if caption_match else None
                first_cells = None
                if form is None and len(filled) >= 2 and introduces_table(before):
                    # Rows to enter that no rule reads: the runner must not pass the step (#680).
                    unread = {"kind": "unread", "header": " | ".join(strip_value_markup(c) for c in cells),
                              "line": number}
                    if numbered:
                        items.append(unread)
                    else:
                        first_cells = []
                        leading.append((unread, first_cells))
                continue
            if first_cells is not None:
                first_cells.append(strip_value_markup(cells[0]))
            item = table_row_item(cells, form, number)
            if item and item["kind"] == "field" and caption:
                item["caption"] = caption          # kept as 'section' only where it tells equal labels apart
            batch = [item] if item else []
        else:
            in_table = False
            if line.strip():
                before = line
                numbered = numbered or bool(ORDERED_ITEM.match(line))
            li = LIST_ITEM.match(line)
            batch = list_items(li.group("text"), number, captions) if li else []
            if (li and numbered and not batch and BY_HAND.match(li.group("text"))
                    and not BOLD.search(li.group("text"))):
                batch = [{"kind": "unread", "header": strip_value_markup(li.group("text")), "byHand": True,
                          "line": number}]
            lead = ONLY_IF_TAB.match(li.group("text")) if li else None
            listed = ONLY_IF_ABSENT.match(li.group("text")) if li else None
            if listed and numbered_line:
                absent = (int(listed.group("target")), {"absent": listed.group("name"), "lead": number})
            if lead:
                only_if = (len(line) - len(line.lstrip()), {"tab": lead.group("tab").strip()})
                items.extend(batch)       # the lead's own items are not conditional
                continue
        for item in batch:
            if only_if:
                item["onlyIf"] = dict(only_if[1])
            if absent:
                item["onlyIf"] = dict(absent[1])
            items.append(item)
    # A leading table is read by the numbered items only when they name every row (4.2.3).
    # shortcut: a row counts as entered when an item names its first cell as a bold or code value; the
    # other columns are not checked, so compare them too if a guide ever splits a row that way.
    named = {strip_value_markup(span) for _, line in lines if ORDERED_ITEM.match(line)
             for span in VALUE_SPAN.findall(line)}
    items += [unread for unread, cells in leading if not named.issuperset(cells)]
    return name_sections(items), images


def name_sections(items: list[dict]) -> list[dict]:
    """A field that comes more than once under different table captions gets the caption as its
    'section' (#730: 2.1.9's 'Peering link name' under 'Remote virtual network summary' and under
    'Local virtual network summary'): the runner looks it up under the heading of that name. The
    caption of any other field is dropped."""
    captions: dict[str, set[str]] = {}
    for item in items:
        if "caption" in item:
            captions.setdefault(item["label"], set()).add(item["caption"])
    for item in items:
        caption = item.pop("caption", None)
        if caption and len(captions[item["label"]]) > 1:
            item["section"] = caption
    return items


def parse_guide(guide: Path, repo_root: Path | None = None) -> dict:
    text = guide.read_text(encoding="utf-8-sig")
    lines = strip_hidden(text.splitlines())
    lab_match = re.search(r"lab-guide-(\d+\.\d+)\.md$", guide.name)
    lab = lab_match.group(1) if lab_match else ""
    captions = LAB_CAPTIONS.get(lab, NO_CAPTIONS)
    steps = []
    before, trailing = outside_images(lines)
    for raw in split_steps(lines):
        items, expected, images, option = read_step(raw["body"], captions)
        step = {"id": raw["id"], "title": raw["title"], "line": raw["line"]}
        if option is not None:
            step["option"] = option          # only a step with Option headings carries it
        step.update(portal=any(i["kind"] != "check" for i in items), items=items, expected=expected, images=images)
        if raw["id"] in before:
            step["sectionImages"] = before[raw["id"]]      # referenced above it, outside any step (#214)
        steps.append(step)
    guide_rel = guide.relative_to(repo_root).as_posix() if repo_root else guide.as_posix()
    result = {"lab": lab, "guide": guide_rel, "steps": steps}
    if trailing:
        result["trailingImages"] = trailing      # after the last step, listed apart (#214)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("guide", type=Path)
    parser.add_argument("--out", type=Path, help="write JSON here instead of stdout")
    parser.add_argument("--repo-root", type=Path, help="make the guide path relative to this")
    args = parser.parse_args(argv)
    if not args.guide.is_file():
        print(f"guide not found: {args.guide}", file=sys.stderr)
        return 2
    result = parse_guide(args.guide.resolve(), args.repo_root.resolve() if args.repo_root else None)
    payload = json.dumps(result, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload + "\n")
    else:
        # A piped stdout on Windows defaults to the locale code page; the JSON is always UTF-8.
        sys.stdout.reconfigure(encoding="utf-8")
        print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
