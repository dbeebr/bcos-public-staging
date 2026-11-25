#!/usr/bin/env python3
"""Regression check for `validate-completion.py --ready` and open operating decisions.

    python3 scripts/test-validate-completion-ready.py

A readiness check that scans a named list of sections must not read as clearance
for a decision nobody has made: an "OPEN:" line in "## Gates And Authority"
blocks, in either spelling of the heading, and a task without the section stays
valid. An "OPEN:" line in another section does not block and does not change the
verdict, but is printed as a NOTE so a READY result does not hide it. The fixture
is a synthetic work item checked against this Cell's own task template, Procedure
Index and Cell profile, so a template change that breaks the contract shows up
here. Every case edits a throwaway copy in a temporary Cell; nothing in the
repository is touched.

Output: one `PASS: <case>` / `FAIL: <case>: <why>` line per case and a final
`SUMMARY:` line. Exit code 1 when any FAIL was printed. Standard library only.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = Path(__file__).resolve().with_name("validate-completion.py")
TEMPLATE = "work/TEMPLATE.task.md"
TASK = "work/TASK-20000101-001-synthetic-fixture.md"
CELL_FILES = (TEMPLATE, "CONTEXT_INDEX.md", ".bcos/CELL-PROFILE.yaml")
GATES_ITEM = "section '## Gates And Authority' has an open item:"
GATES_LINE_RE = re.compile(r"^- OPEN: ", re.M)
SECTION_RE = re.compile(r"^## Gates And Authority\n.*?(?=^## )", re.M | re.S)
CONTEXT_LINE = "- OPEN: Test device; the executor settles it at the start."
MENTIONS = "- Stop if a `OPEN:` marker remains.\n<!-- OPEN: planner note -->\n"
FENCED_LINE = "OPEN: quoted from a prompt"
FENCE = f"```text\n{FENCED_LINE}\n```\n"
FIX_CASE = "--fix that rewrites the file fills the field and prints the note once"

FIXTURE = f"""---
bcos_type: task
kind: work
surface: work
id: TASK-20000101-001
title: "Synthetic fixture"
status: draft
work_status: open
created: 2000-01-01
created_by: agent:fixture
created_by_type: agent
created_by_id: agent:fixture
created_by_display: "Fixture"
created_by_github: null
on_behalf_of_human_id: human:fixture
agent_id: agent:fixture
agent_model: fixture
agent_capability_class: local-worker
decision_owner_role: project-initiator
---

# Synthetic fixture

## Objective

A demo page shows one sample record.

## Context

- `PROJECT.md`

## Gates And Authority

- OPEN: Where the demo page is hosted — project-initiator
- OPEN: Spending limit for the demo page — project-initiator
- Routine work: no human gate required.

## Procedures

- none — no procedure applies to this fixture

## Handoff

- Planned by: agent:fixture, in the regression check (capability at planning:
  local-worker).
- Executor access needed: local-worker; not allowed: anything outside the demo.
- Return evidence: Completion Record with validation results.

## Start Prompt

```text
Repository example/fixture, work item {TASK}.
Follow AGENTS.md "Start Protocol", then close with the Completion Record.
Reasoning: low.
```

## Definition Of Done

- [ ] The demo page shows the sample record.

## Completion Record

Add the final evidence here before setting `work_status: done`.
"""


def replace_once(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"fixture does not contain exactly one {old!r}")
    return text.replace(old, new)


def edit_gates(text: str, edit: Callable[[str], str]) -> str:
    return SECTION_RE.sub(lambda match: edit(match.group(0)), text, count=1)


def decided(section: str) -> str:
    return GATES_LINE_RE.sub("- Decided: ", section)


def lower_case_heading(text: str) -> str:
    return replace_once(text, "## Gates And Authority\n", "## Gates and Authority\n")


def only_mentions(section: str) -> str:
    return f"{section.rstrip()}\n{MENTIONS}\n"


def in_context(text: str, addition: str) -> str:
    return replace_once(text, "- `PROJECT.md`\n", f"- `PROJECT.md`\n{addition}")


def open_in_context(text: str) -> str:
    return in_context(text, f"{CONTEXT_LINE}\n")


def note_for(section: str, line: str) -> str:
    return f"section '## {section}' has a non-blocking open item (a decision the work depends on belongs in Gates And Authority): {line}"


def run_ready(cell: Path, *extra: str) -> Tuple[int, List[str]]:
    result = subprocess.run(
        [sys.executable, "-B", str(VALIDATOR), "--ready", TASK, "--root", str(cell), *extra],
        cwd=cell, capture_output=True, text=True,
    )
    return result.returncode, (result.stdout + result.stderr).splitlines()


def prefixed(lines: List[str], prefix: str) -> List[str]:
    return [line[len(prefix):] for line in lines if line.startswith(prefix)]


def verdict_problem(lines: List[str], start: str, *notes: str) -> str:
    # scripts/start-cell.sh reads the first RESULT: line; a note must neither add
    # one nor change what it says.
    results = prefixed(lines, "RESULT: ")
    if len(results) != 1 or not results[0].startswith(start):
        return f"expected one RESULT line starting {start!r}, got {results}"
    printed = prefixed(lines, "NOTE: ")
    return "" if printed == list(notes) else f"expected notes {list(notes)}, got {printed}"


def expect_gates_items(count: int, marker: str = GATES_ITEM, notes: Tuple[str, ...] = ()) -> Callable[[int, List[str]], str]:
    def check(code: int, lines: List[str]) -> str:
        items = prefixed(lines, "OPEN: ")
        if code != 1:
            return f"expected NOT READY (exit 1), got exit {code}"
        if len(items) != count or not all(item.startswith(marker) for item in items):
            return f"expected exactly {count} gates item(s), got {items}"
        problem = verdict_problem(lines, f"NOT READY {TASK}", *notes)
        if not problem and f"): {count} open item(s) " not in prefixed(lines, "RESULT: ")[0]:
            return f"expected the RESULT line to count {count} open item(s), got {prefixed(lines, 'RESULT: ')}"
        return problem
    return check


def expect_ready(*notes: str) -> Callable[[int, List[str]], str]:
    def check(code: int, lines: List[str]) -> str:
        items = prefixed(lines, "OPEN: ")
        if code != 0 or items:
            return f"expected READY (exit 0), got exit {code}: {items}"
        return verdict_problem(lines, f"READY {TASK}", *notes)
    return check


def main() -> int:
    cell_files = {}
    for rel in CELL_FILES:
        if not (ROOT / rel).is_file():
            print(f"FAIL: fixture {rel} not found under {ROOT}")
            return 1
        cell_files[rel] = (ROOT / rel).read_text(encoding="utf-8")
    template_section = SECTION_RE.search(cell_files[TEMPLATE])
    if template_section is None:
        print(f"FAIL: {TEMPLATE} has no '## Gates And Authority' section")
        return 1

    all_decided = edit_gates(FIXTURE, decided)
    lower_marker = GATES_ITEM.replace("And", "and")
    cases: List[Tuple[str, str, Tuple[str, ...], Callable[[int, List[str]], str]]] = [
        ("an otherwise complete task stays NOT READY on its two gates lines", FIXTURE, (), expect_gates_items(2)),
        ("--fix does not clear the gates lines", FIXTURE, ("--fix",), expect_gates_items(2)),
        ("lower-case heading is scanned too", lower_case_heading(FIXTURE), (), expect_gates_items(2, lower_marker)),
        ("the task template's section, copied unchanged, blocks",
         edit_gates(FIXTURE, lambda _: template_section.group(0)), (), expect_gates_items(1)),
        ("all decided is READY", all_decided, (), expect_ready()),
        ("section absent is READY (not required)", edit_gates(FIXTURE, lambda _: ""), (), expect_ready()),
        ("quoted marker and comment are not open items", edit_gates(all_decided, only_mentions), (), expect_ready()),
        ("an OPEN line in Context stays READY and is printed as a note", open_in_context(all_decided), (),
         expect_ready(note_for("Context", CONTEXT_LINE))),
        ("--fix leaves that note and verdict alone", open_in_context(all_decided), ("--fix",),
         expect_ready(note_for("Context", CONTEXT_LINE))),
        (FIX_CASE, replace_once(open_in_context(all_decided), "kind: work\n", "kind:\n"), ("--fix",),
         expect_ready(note_for("Context", CONTEXT_LINE))),
        ("a NOT READY task keeps its verdict and count and still prints the note", open_in_context(FIXTURE), (),
         expect_gates_items(2, notes=(note_for("Context", CONTEXT_LINE),))),
        ("any section outside the blocking list gets the note",
         replace_once(all_decided, "## Procedures\n", "## Authority and limits\n\n- OPEN: Budget\n\n## Procedures\n"), (),
         expect_ready(note_for("Authority and limits", "- OPEN: Budget"))),
        ("an OPEN line in a required section blocks and is no note",
         replace_once(all_decided, "A demo page shows one sample record.\n", "A demo page shows one sample record.\n- OPEN: Which record\n"), (),
         expect_gates_items(1, "section '## Objective' has an open item:")),
        ("quoted marker and comment in Context are no notes", in_context(all_decided, MENTIONS), (), expect_ready()),
        ("a fenced OPEN line blocks in the gates section", edit_gates(all_decided, lambda s: s.rstrip() + f"\n{FENCE}\n"), (), expect_gates_items(1)),
        ("a fenced OPEN line in Context is a note", in_context(all_decided, FENCE), (),
         expect_ready(note_for("Context", FENCED_LINE))),
        ("an OPEN line in the Completion Record is not reported",
         replace_once(all_decided, "before setting `work_status: done`.\n", "before setting `work_status: done`.\n\n- OPEN: Evidence to add\n"), (),
         expect_ready()),
    ]

    failures = 0
    for name, text, extra, check in cases:
        with tempfile.TemporaryDirectory() as tmp:
            cell = Path(tmp).resolve()
            for rel, content in cell_files.items():
                (cell / rel).parent.mkdir(parents=True, exist_ok=True)
                (cell / rel).write_text(content, encoding="utf-8")
            (cell / TASK).write_text(text, encoding="utf-8")
            problem = check(*run_ready(cell, *extra))
            expected = open_in_context(all_decided) if name == FIX_CASE else text
            if not problem and (cell / TASK).read_text(encoding="utf-8") != expected:
                problem = "the validator changed the work item" if name != FIX_CASE else "--fix did not restore the field"
        print(f"FAIL: {name}: {problem}" if problem else f"PASS: {name}")
        failures += bool(problem)
    print(f"SUMMARY: {len(cases) - failures}/{len(cases)} case(s) passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
