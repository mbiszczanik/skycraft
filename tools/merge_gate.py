"""Merge gate for a pull request: exit 0 only when checks are green at the head, the review line is clean and
names the head commit, only the author or the repository owner edited the body, and no protected path is in the diff.
Copy it into a repository and run it as the last CI job (needs: the test jobs).

    python tools/merge_gate.py --repo OWNER/NAME --pr N --require <test job name> [--require ...] [--head SHA]

At least one --require is mandatory: the names of the jobs that must have run and succeeded.
--head is the full commit the run was started for: a delayed run for an older commit then fails instead of judging the new head.

A push makes the review line stale; run the job on `pull_request: types: [..., edited]` too, so a corrected line is read.
The line stays the author's claim: the gate checks who wrote it and for which commit, not that a review ran.
Fails closed: any problem, missing input or unreadable answer exits 1. Reads through `gh`, nothing is changed.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys

GATE_NAME = "merge-gate"  # this check's own name; it is excluded from "all checks green"
# The maintainer edits this list per repository; the script is itself under .github/ or tools/ and so is protected.
PROTECTED = (".github/*", "CODEOWNERS", "AGENTS.md", "CLAUDE*.md", ".claude/*", ".codex/*", ".copilot/*",
             ".env*", "*.pem", "*.key", "docs/adr/*", "deploy/*", "infra/*", "tools/merge_gate.py",
             # Files that decide this repository's checks.
             "tools/Test-*.ps1", "tools/*-allowlist.psd1", "tools/bicep-security-baseline.psd1", "tools/Install-GalleryModule.ps1",
             "tools/LabCostEstimate.psm1", "tools/lab-prices.json", "tools/lab-cycle-manifest.psd1", "tools/BicepCli.psm1",
             "tests/*allowlist.psd1", "tests/Support/*",
             "tools/Invoke-BicepSecurityCheck.ps1", "tests/.pester-min-count", "PSScriptAnalyzerSettings.psd1",
             ".markdownlint*", ".gitleaks*", "ps-rule.yaml", "bicepconfig.json")
# One line, one clause of each kind: the reason may hold paired parentheses, but no second rounds, findings or commit clause.
# It is printable ASCII without Markdown or HTML markup or an entity, so what the gate reads is what a reader sees.
REASON = r"(?:[ !\"#$%'+-;=?@A-Z^a-z{|}]|&(?!#?\w+;))"
REVIEW_LINE = re.compile(
    r"^(?!(?i:[^\n]*findings\W+applied[^\n]*findings\W+applied|[^\n]*reviewed\W+at\b[^\n]*reviewed\W+at\b|[^\n]*\( *\d+ *rounds?[^\n]*\( *\d+ *rounds?))"
    r"(?:An independent review was run \([1-9]\d* rounds?(?:, (?:" + REASON + r"|\(" + REASON + r"*\))*)?\)"
    r"|A (?:low-risk|medium-risk) review was run \(1 round\)); accepted findings applied: \d+(?:; reviewed at ([0-9a-f]+))?\.\s*$",
    re.MULTILINE)
# Any line that starts like a review line, so a malformed one is seen too; only a Markdown heading with no other words is not one.
REVIEW_START = re.compile(r"^(?! {0,3}#{1,6}[ \t]+an? (?:independent|[a-z]+-risk) review[ \t]*$)[^a-z\n]*an?[^\S\n]+(?:independent|[a-z]+-risk)[^\S\n]+review\b", re.MULTILINE | re.IGNORECASE)
COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)  # GitHub does not show it, so a review line inside proves nothing
FAILED = re.compile(r"Round \d of \d failed\.|review was not run", re.IGNORECASE)
GOOD = {"SUCCESS", "NEUTRAL", "SKIPPED"}
EDITORS = ("query($o: String!, $n: String!, $p: Int!) { repository(owner: $o, name: $n) { pullRequest(number: $p) {"
           " author { login } lastEditedAt userContentEdits(first: 100) { totalCount nodes { editor { login } } } } } }")


def is_protected(path: str, protected=PROTECTED) -> bool:
    """A pattern with a slash matches the path from the root or under any folder, one without matches the file name; case ignored."""
    low = path.lower()
    base = low.rsplit("/", 1)[-1]
    # A link put in place of a protected folder, or of a folder above it, shows up as that bare name.
    # shortcut: a link at any other folder can still lead to a protected name; read file modes if that matters.
    return any(any(fnmatch.fnmatchcase("/" + low, "*/" + p) for p in (pat.lower(), *_parents(pat.lower()))) if "/" in pat
               else fnmatch.fnmatchcase(base, pat.lower()) for pat in protected)


def _parents(pat: str) -> list[str]:
    """`docs/adr/*` gives `docs` and `docs/adr`."""
    parts = pat.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts))]


def changed_paths(tsv: str) -> list[str]:
    """New and old name of every changed file (`filename<TAB>previous_filename`), so a rename out of a protected path counts."""
    paths = []
    for line in tsv.splitlines():
        parts = line.split("\t")
        if len(parts) != 2 or not parts[0]:
            raise ValueError(f"unreadable file list line: {line!r}")
        paths += [x for x in parts if x]
    return paths


def foreign_editors(pr: dict, owner: str) -> list[str]:
    """Accounts other than the author and the repository owner that ever edited the body; a deleted account counts as one."""
    edits = pr["userContentEdits"]
    if edits["totalCount"] != len(edits["nodes"]) or (pr["lastEditedAt"] and not edits["nodes"]):
        raise RuntimeError("the list of body edits is cut or hidden, so its editors are unchecked")
    trusted = {pr["author"]["login"].lower(), owner.lower()}
    names = {(n["editor"] or {"login": "(deleted account)"})["login"] for n in edits["nodes"]}
    return sorted(x for x in names if x.lower() not in trusted)


def evaluate(body: str, head: str, files: list[str], checks: list[dict], protected=PROTECTED, required=()) -> list[str]:
    """Problems that block the merge; an empty list means the gate passes."""
    problems = []
    for n in required:  # every run of a required name must succeed: a rerun or a same-named job cannot mask a skipped one
        seen = [c.get("state") for c in checks if c.get("name") == n]
        if not seen or any(s != "SUCCESS" for s in seen):
            problems.append(f"required check {n} is {', '.join(seen) or 'missing'}")
    # Counted with and without comments: a comment in front of a line hides its start from the first count.
    started = max(len(REVIEW_START.findall(b)) for b in (body or "", COMMENT.sub("", body or "")))
    hidden = [c.span() for c in COMMENT.finditer(body or "")]
    # The commit of each review line that stands outside every comment, "" when it names none.
    reviewed = [m[1] or "" for m in REVIEW_LINE.finditer(body or "") if not any(a < m.end() and m.start() < b for a, b in hidden)]
    if not started or FAILED.search(body or ""):
        problems.append("review line missing, not run or failed")
    elif started > 1:
        problems.append("more than one review line")
    elif not reviewed:
        problems.append("review line does not parse")
    elif not reviewed[0]:
        problems.append("review line names no reviewed commit")
    elif reviewed[0] != head:  # the full hash: a later commit can share a short one
        problems.append(f"review line is stale: reviewed at {reviewed[0]}, the head is {head}")
    hit = sorted(f for f in files if is_protected(f, protected))
    if hit:
        problems.append("protected path in the diff: " + ", ".join(hit))
    others = [c for c in checks if c.get("name") != GATE_NAME]
    if not others:
        problems.append("no other check ran at the head")
    problems += [f"check {c.get('name')} is {c.get('state')}" for c in others if c.get("state") not in GOOD]
    if not files:
        problems.append("diff is empty or unreadable")
    if len(files) >= 3000:  # the pull request files API stops at 3000 files; fail closed, merge by hand
        problems.append("3000 or more paths: the list may be cut, so the protected paths are unchecked")
    return problems


def gh_json(*args: str):
    done = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:2])} exit {done.returncode}: {done.stderr.strip()}")
    return json.loads(done.stdout)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--pr", required=True)
    ap.add_argument("--require", action="append", required=True, help="a check name that must be present and SUCCESS; repeat")
    ap.add_argument("--head", help="the full commit this run is for; blocks when the pull request head is another one")
    a = ap.parse_args()
    try:
        pr = gh_json("pr", "view", a.pr, "--repo", a.repo, "--json", "body,statusCheckRollup,headRefOid,baseRefName")
        if a.head is not None and a.head != pr["headRefOid"]:
            raise RuntimeError(f"this run is for {a.head or 'no commit'}, the head is {pr['headRefOid']}")
        owner, name = a.repo.split("/")
        # Read after the body, so every edit that led to that body is in the list.
        history = ("api", "graphql", "-f", f"query={EDITORS}", "-f", f"o={owner}", "-f", f"n={name}", "-F", f"p={a.pr}")
        edits = gh_json(*history)
        foreign = foreign_editors(edits["data"]["repository"]["pullRequest"], owner)
        listing = subprocess.run(["gh", "api", f"repos/{a.repo}/pulls/{a.pr}/files", "--paginate", "--jq",
                                  '.[] | [.filename, (.previous_filename // "")] | @tsv'],
                                 capture_output=True, text=True, timeout=120)
        if listing.returncode != 0:
            raise RuntimeError(f"file list exit {listing.returncode}: {listing.stderr.strip()}")
        files = changed_paths(listing.stdout)
        again = gh_json("pr", "view", a.pr, "--repo", a.repo, "--json", "body,headRefOid,baseRefName")
        # The edit list is read last: a body changed and restored in between reads the same, but adds edits.
        if any(again[k] != pr[k] for k in ("body", "headRefOid", "baseRefName")) or gh_json(*history) != edits:
            raise RuntimeError("the head, the base or the body changed while the gate was reading; rerun it")
    except (KeyError, TypeError) as exc:
        print(f"{GATE_NAME}: unreadable pull request answer: {exc!r}", file=sys.stderr)
        return 1
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"{GATE_NAME}: cannot read the pull request: {exc}", file=sys.stderr)
        return 1
    checks = [{"name": c.get("name") or c.get("context"), "state": (c.get("conclusion") or c.get("state") or "PENDING").upper()}
              for c in pr.get("statusCheckRollup") or []]
    problems = evaluate(pr.get("body") or "", pr["headRefOid"], files, checks, required=a.require)
    problems += [f"pull request body edited by {x}, neither the author nor the repository owner" for x in foreign]
    for p in problems:
        print(f"{GATE_NAME}: {p}", file=sys.stderr)
    print(f"{GATE_NAME}: {'blocked' if problems else 'pass'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
