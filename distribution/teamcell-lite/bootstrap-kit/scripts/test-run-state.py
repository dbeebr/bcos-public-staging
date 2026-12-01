#!/usr/bin/env python3
"""Fixture tests for scripts/run-state.py (contract teamcell-run-state/1).

  python3 scripts/test-run-state.py

Builds throw-away Cell repositories with a bare `origin` in a temporary
directory and checks each parallel-run case: result on a branch, open on
main, merge commit, squash merge (with and without pull request data),
rebase, a branch that only carries the ID in its name, conflicts with main
and between siblings, integration while the routine_work mandate is
unresolved, a record that names an unknown commit, a branch changed after
its record, a pull request whose head is newer than the local ref, two
branches with different results, dependencies, a planning-only branch, a
proposed gate, no origin / no pull requests (access gaps), the snapshot
check and the stale authority wording. Then the findings from practice,
each with its negative cases: work on a branch whose work item was not
updated, snapshot freshness against the actual refs (the case table
schemas/teamcell-run-state.freshness-cases.json and --check on real
repositories), an integration under a decided gate, and a colliding branch
that main names as superseded. Prints PASS:/FAIL: lines and a SUMMARY; exit
1 on any failure. Needs only git and python3.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.dont_write_bytecode = True
TOOL = Path(__file__).resolve().parent / "run-state.py"
ENV = dict(os.environ, GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.invalid",
           GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.invalid",
           SOURCE_DATE_EPOCH="1767225600", PYTHONDONTWRITEBYTECODE="1")
RESULTS: List[bool] = []

GOV = """schema_version: "0.2"
governance_profile: quick_build
legacy_unresolved: false
cell_owner_role: null
decision_owner_roles:
  routine_work: {routine}
  material_scope_change: lead
  priority_change: unresolved
  budget_change: lead
  customer_promise: unresolved
  legal_privacy: lead
  people_impacting: unresolved
  irreversible_action: unresolved
  security_change: lead
  external_visibility: lead
roles:
  lead:
    members:
      - human_id: human:mira
        display_name: "Mira Example"
        since: "2026-01-01"
        until: null
        assigned_by: human:mira
        assigned_via: installation
four_eyes_classes: []
delivery_targets: []
"""


def git(repo: Path, *args: str, check: bool = True) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=ENV)
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {proc.stderr}")
    return proc.stdout.strip()


def task(tid: str, work_status: str = "open", record: Optional[Dict[str, str]] = None,
         depends: Optional[List[str]] = None, role: str = "lead", extra: str = "") -> str:  # noqa: E501
    fm = [f"bcos_type: task", f"id: {tid}", f'title: "Fixture {tid}"', "status: draft",
          f"work_status: {work_status}", f"decision_owner_role: {role}"]
    if depends:
        fm.append(f"depends_on: [{', '.join(depends)}]")
    body = f"---\n" + "\n".join(fm) + f"\n---\n\n# Fixture {tid}\n\n## Objective\n\nFixture.{extra}\n"
    if record:
        body += "\n## Completion Record\n\n```yaml\n" + "".join(f"- {k}: {v}\n" for k, v in record.items()) + "```\n"
    return body


def write(repo: Path, rel: str, text: str) -> None:
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def commit(repo: Path, msg: str) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


def new_cell(tmp: Path, name: str, routine: str = "unresolved", origin: bool = True) -> Path:
    repo = tmp / name
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    write(repo, ".bcos/CELL-GOVERNANCE.yaml", GOV.format(routine=routine))
    write(repo, "PROJECT.md", "# Project\n\n## Decision Authority\n\nWho decides what is kept once, in "
                              "`.bcos/CELL-GOVERNANCE.yaml`.\n")
    write(repo, "README.md", "fixture\n")
    commit(repo, "init")
    if origin:
        bare = tmp / f"{name}.git"
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True, env=ENV)
        git(repo, "remote", "add", "origin", str(bare))
        git(repo, "push", "-q", "origin", "main")
    return repo


def push(repo: Path, *refs: str) -> None:
    git(repo, "push", "-q", "-f", "origin", *refs)


def done_on_branch(repo: Path, tid: str, branch: str, path: str, payload: str, record_extra: Optional[Dict[str, str]] = None,
                   depends: Optional[List[str]] = None) -> Dict[str, str]:
    """A result branch the way a worker leaves it: work commit, then record commit."""
    git(repo, "checkout", "-q", "-b", branch, "main")
    write(repo, payload, f"result of {tid}\n")
    write(repo, path, task(tid, "in-progress", depends=depends))
    sub = commit(repo, f"work {tid}")
    rec = {"status": "done", "completed_by": "agent:fixture", "completed_date": "2026-01-01",
           "substantive_commit_sha": sub, "completion_record_commit_sha": "same",
           "remote_head_verified_at_completion": sub}
    rec.update(record_extra or {})
    write(repo, path, task(tid, "done", rec, depends=depends))
    head = commit(repo, f"record {tid}")
    git(repo, "checkout", "-q", "main")
    return {"sub": sub, "head": head}


def state(repo: Path, *extra: str) -> Dict[str, Any]:
    proc = subprocess.run([sys.executable, str(TOOL), "--root", str(repo), "--json", *extra],
                          capture_output=True, text=True, env=ENV)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr)
    return json.loads(proc.stdout)


def run_of(s: Dict[str, Any], tid: str) -> Dict[str, Any]:
    return next(r for r in s["runs"] if r["task_id"] == tid)


def codes(r: Dict[str, Any]) -> List[str]:
    return [f["code"] for f in r["findings"]] + [f["code"] for b in r["branches"] for f in b["findings"]]


def expect(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append(bool(cond))
    print(("PASS: " if cond else "FAIL: ") + name + ("" if cond or not detail else f" ({detail})"))


TEAM = """---
bcos_type: state
kind: team_profile
id: TEAM-PROFILE
title: "Team Profile"
participants:
  - human_id: human:mira
    display_name: Mira Albers
    github: null
    role: member
  - human_id: human:tarek
    display_name: Tarek Yilmaz
    github: null
    role: member
---

# Team Profile
"""
CASES = Path(__file__).resolve().parent.parent / "schemas" / "teamcell-run-state.freshness-cases.json"


def gate(gid: str, status: str, cls: str, by: str, at: str, body: str, extra: str = "") -> str:
    return (f"---\nbcos_type: proposal\nkind: human_gate\nid: {gid}\ntitle: \"Fixture {gid}\"\ngate_status: {status}\n"
            f"decision_class: {cls}\ndecided_by: {by}\ndecided_at: {at}\nsecond_decided_by: null\n{extra}---\n\n"
            f"# Fixture {gid}\n\n{body}\n")


def check_cli(repo: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOL), "--root", str(repo), "--check", *extra],
                          capture_output=True, text=True, env=ENV)


def snapshot(repo: Path) -> None:
    """Write the snapshot from freshly fetched refs, commit it on main and push it."""
    out = subprocess.run([sys.executable, str(TOOL), "--root", str(repo), "--fetch", "--write", "--prs", "none"],
                         capture_output=True, text=True, env=ENV)
    if out.returncode != 0:
        raise RuntimeError(out.stderr)
    commit(repo, "snapshot")
    git(repo, "push", "-q", "origin", "main")


def merged(repo: Path, tid: str, branch: str, path: str, payload: str, record_extra: Optional[Dict[str, str]] = None,
           message: Optional[str] = None, when: Optional[str] = None) -> None:
    """A result branch merged with a merge commit; `when` sets the merge commit's committer date."""
    done_on_branch(repo, tid, branch, path, payload, record_extra)
    env = dict(ENV, GIT_COMMITTER_DATE=when, GIT_AUTHOR_DATE=when) if when else ENV
    subprocess.run(["git", "-C", str(repo), "merge", "-q", "--no-ff", "-m", message or f"merge {tid}", branch],
                   check=True, capture_output=True, text=True, env=env)


def practice_cases(tmp: Path, T: Dict[int, str], P: Dict[int, str], updated_run: Dict[str, Any]) -> None:
    """Findings from practice: work without an updated work item, snapshot freshness against the refs, an
    integration under a decided gate, a superseded branch. Each with its negative cases."""
    T = {**T, **{i: f"TASK-20260101-0{i}" for i in (10, 11, 12)}}
    P = {**P, **{i: f"work/{T[i]}-fixture.md" for i in (10, 11, 12)}}

    # --- work on a branch whose work item was not updated
    cell = new_cell(tmp, "cell5")
    for i in (1, 2, 3, 4):
        write(cell, P[i], task(T[i]))
    commit(cell, "items"); git(cell, "push", "-q", "origin", "main")
    git(cell, "checkout", "-q", "-b", "task/TASK-20260101-001-code", "main")
    write(cell, "src/app.txt", "one\n"); commit(cell, "code 1")
    write(cell, "src/app.txt", "two\n"); code_head = commit(cell, "code 2")
    git(cell, "branch", "task/TASK-20260101-002-pointer", "main")
    git(cell, "checkout", "-q", "-b", "task/TASK-20260101-003-notes", "main")
    write(cell, "work/notes-for-three.md", "planning note\n"); commit(cell, "planning note only")
    git(cell, "checkout", "-q", "-b", "task/TASK-20260101-004-code", "main")
    write(cell, "src/four.txt", "four\n"); write(cell, P[4], task(T[4], extra=" Note added, status untouched."))
    commit(cell, "code and a note, status still open")
    git(cell, "checkout", "-q", "main")
    push(cell, "task/TASK-20260101-001-code", "task/TASK-20260101-002-pointer", "task/TASK-20260101-003-notes",
         "task/TASK-20260101-004-code")
    git(cell, "fetch", "-q", "origin")
    s = state(cell, "--prs", "none")
    r = run_of(s, T[1])
    found = [f for f in r["findings"] if f["code"] == "work_item_not_updated"]
    expect("named branch with work commits, work item untouched -> in_progress with work_item_not_updated",
           r["state"] == "in_progress" and len(found) == 1, r["state"] + str(codes(r)))
    expect("work_item_not_updated names the number of commits and the head", bool(found) and "2 commit(s)" in found[0]["detail"]
           and code_head[:12] in found[0]["detail"] and "named_only" not in codes(r), json.dumps(found))
    expect("its next action asks for the work item update", "update the work item" in r["next_action"], r["next_action"])
    r = run_of(s, T[2])
    expect("a name that only resembles the ID, no commits -> planned, name is no evidence", r["state"] == "planned"
           and "named_only" in codes(r) and "work_item_not_updated" not in codes(r), r["state"] + str(codes(r)))
    r = run_of(s, T[3])
    expect("named branch with planning-only commits -> planned, name is no evidence", r["state"] == "planned"
           and "named_only" in codes(r) and "work_item_not_updated" not in codes(r), r["state"] + str(codes(r)))
    r = run_of(s, T[4])
    expect("branch changes real paths but leaves its work item open -> in_progress with work_item_not_updated",
           r["state"] == "in_progress" and "work_item_not_updated" in codes(r), r["state"] + str(codes(r)))
    expect("a branch whose work item says in-progress carries no work_item_not_updated",
           updated_run["state"] == "in_progress" and "work_item_not_updated" not in codes(updated_run), str(codes(updated_run)))

    # --- freshness: the rule as a table (the same cases a reader in another language runs)
    spec = importlib.util.spec_from_file_location("run_state_tool", TOOL)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    table = json.loads(CASES.read_text(encoding="utf-8"))
    expect("freshness case table names the contract and the watched paths", table["contract"] == "teamcell-run-state"
           and table["watched_path_patterns"] == [r.pattern for r in tool.WATCHED_RES] and len(table["cases"]) >= 20)
    for case in table["cases"]:
        v, e = tool.freshness_verdict(case["snapshot"], case["live"]), case["expect"]
        same = (v["status"] == e["status"] and v["main"] == e["main"] and sorted(v["changed_paths"]) == sorted(e["changed_paths"])
                and all(sorted(v["branches"][k]) == sorted(e["branches"][k]) for k in ("moved", "gone", "unlisted"))
                and set(v["reasons"]) == set(e["reasons"]))
        expect(f"freshness case {case['id']} -> {e['status']}", same, json.dumps(v))

    # --- the participant list and block lists as the installer writes them: items at the key's own indentation
    installer_style = TEAM.replace("\n  - human_id:", "\n- human_id:").replace("\n    ", "\n  ")
    installer_style = installer_style.replace("  role: member\n---", "  role: member\n  left_at: 2026-02-01\n---")
    expect("participants are read from an indented list and from the installer's list at the key's indentation",
           tool.read_participants(TEAM) == {"human:mira": None, "human:tarek": None}
           and tool.read_participants(installer_style) == {"human:mira": None, "human:tarek": "2026-02-01"},
           str(tool.read_participants(installer_style)))
    expect("a block list at the key's indentation is read and ends at the next key",
           tool.frontmatter_list(["supersedes:", "- plan/TASK-20260101-001-old", "- work/x.md", "title: t"], "supersedes")
           == ["plan/TASK-20260101-001-old", "work/x.md"])

    # --- freshness: --check against the actual refs
    cell = new_cell(tmp, "cell6", routine="lead")
    for i in (1, 2):
        write(cell, P[i], task(T[i]))
    commit(cell, "items"); git(cell, "push", "-q", "origin", "main")
    done_on_branch(cell, T[1], "task/TASK-20260101-001-result", P[1], "out/one.txt")
    push(cell, "task/TASK-20260101-001-result")
    snapshot(cell)
    chk = check_cli(cell, "--fetch")
    expect("--check --fetch: snapshot commit on main, nothing else moved -> current, exit 0", chk.returncode == 0
           and "freshness current (against freshly fetched refs)" in chk.stdout and "WARN" not in chk.stdout, chk.stdout)
    chk = check_cli(cell)
    expect("--check without --fetch says what it compared against", chk.returncode == 0
           and "freshness current (against the remote-tracking refs as last fetched)" in chk.stdout, chk.stdout)
    write(cell, "README.md", "fixture, edited\n"); commit(cell, "unwatched change"); git(cell, "push", "-q", "origin", "main")
    chk = check_cli(cell, "--fetch")
    expect("--check: an unwatched change on main keeps the snapshot current", chk.returncode == 0 and "freshness current" in chk.stdout, chk.stdout)
    git(cell, "checkout", "-q", "task/TASK-20260101-001-result")
    write(cell, "out/one.txt", "moved on\n"); commit(cell, "more work"); git(cell, "checkout", "-q", "main")
    push(cell, "task/TASK-20260101-001-result")
    chk = check_cli(cell, "--fetch")
    expect("--check fails on a moved branch head and names it", chk.returncode == 1 and "is stale: branch_moved" in chk.stdout
           and "task/TASK-20260101-001-result" in chk.stdout, chk.stdout)
    expect("a stale snapshot is a warning for the validator, not a malformed snapshot", "FAIL:" not in chk.stdout
           and "freshness stale" in chk.stdout, chk.stdout)
    snapshot(cell)
    git(cell, "branch", "task/TASK-20260101-002-new", "main"); push(cell, "task/TASK-20260101-002-new")
    chk = check_cli(cell, "--fetch")
    expect("--check fails on a new task-named branch missing from the snapshot", chk.returncode == 1
           and "branch_unlisted" in chk.stdout and "task/TASK-20260101-002-new" in chk.stdout and f"carries {T[2]}" in chk.stdout, chk.stdout)
    snapshot(cell)
    git(cell, "push", "-q", "origin", "--delete", "task/TASK-20260101-002-new")
    chk = check_cli(cell, "--fetch")
    expect("--check fails on a listed branch that no longer exists", chk.returncode == 1 and "branch_gone" in chk.stdout
           and "task/TASK-20260101-002-new" in chk.stdout, chk.stdout)
    snapshot(cell)
    write(cell, P[2], task(T[2], "in-progress")); commit(cell, "watched change on main"); git(cell, "push", "-q", "origin", "main")
    chk = check_cli(cell, "--fetch")
    expect("--check fails on a watched path changed on main and names it", chk.returncode == 1
           and "watched_path_changed" in chk.stdout and P[2] in chk.stdout, chk.stdout)
    # A rename out of the watched set (a work item archived, an open gate moved into an archive folder) changes
    # what the snapshot lists: the old name is a watched path (git diff --no-renames lists both names).
    open_gate = "human-gates/GATE-20260101-031-open.md"
    write(cell, open_gate, gate("GATE-20260101-031", "open", "material_scope_change", "null", "null", "Open question."))
    commit(cell, "an open gate"); git(cell, "push", "-q", "origin", "main")
    snapshot(cell)
    (cell / "work" / "archive").mkdir()
    git(cell, "mv", P[2], "work/archive/" + P[2].split("/")[1]); commit(cell, "archive a work item"); git(cell, "push", "-q", "origin", "main")
    chk = check_cli(cell, "--fetch")
    expect("--check: a work item moved out of the watched set (archived) on main makes the snapshot stale and names it",
           chk.returncode == 1 and "freshness stale" in chk.stdout and "watched_path_changed: 1 watched path(s)" in chk.stdout
           and P[2] in chk.stdout, chk.stdout)
    snapshot(cell)
    (cell / "human-gates" / "archive").mkdir()
    git(cell, "mv", open_gate, "human-gates/archive/GATE-20260101-031-open.md"); commit(cell, "move the open gate away")
    chk = check_cli(cell)
    expect("--check: the same rename on this checkout, not yet on main, is named as stale for this checkout",
           chk.returncode == 0 and "is stale for this checkout: 1 watched path(s)" in chk.stdout, chk.stdout)
    git(cell, "push", "-q", "origin", "main")
    chk = check_cli(cell, "--fetch")
    expect("--check: an open gate moved into an archive folder on main makes the snapshot stale and names it",
           chk.returncode == 1 and "watched_path_changed" in chk.stdout and open_gate in chk.stdout, chk.stdout)
    snapshot(cell)
    other = tmp / "cell6-elsewhere"
    subprocess.run(["git", "clone", "-q", "--branch", "main", str(tmp / "cell6.git"), str(other)], check=True, env=ENV)
    git(other, "checkout", "-q", "-b", "task/TASK-20260101-002-elsewhere")
    write(other, "out/elsewhere.txt", "pushed from another clone\n"); commit(other, "work elsewhere")
    git(other, "push", "-q", "origin", "task/TASK-20260101-002-elsewhere")
    chk = check_cli(cell)
    expect("without --fetch a branch pushed elsewhere is not seen, and the answer says 'as last fetched'", chk.returncode == 0
           and "as last fetched" in chk.stdout, chk.stdout)
    chk = check_cli(cell, "--fetch")
    expect("--check --fetch sees the branch pushed elsewhere", chk.returncode == 1 and "branch_unlisted" in chk.stdout
           and "task/TASK-20260101-002-elsewhere" in chk.stdout, chk.stdout)
    snapshot(cell)
    git(cell, "remote", "set-url", "origin", str(tmp / "missing.git"))
    chk = check_cli(cell, "--fetch")
    expect("refs unreadable (fetch fails) -> never 'current', exit 1 with the reason", chk.returncode == 1
           and "freshness not verified" in chk.stdout and "fetch failed (fatal:" in chk.stdout and "freshness current" not in chk.stdout, chk.stdout)
    git(cell, "remote", "remove", "origin")
    chk = check_cli(cell)
    expect("snapshot anchored to origin, no origin remote -> never 'current'", chk.returncode == 1
           and "freshness not verified" in chk.stdout and "no origin remote" in chk.stdout and "freshness current" not in chk.stdout, chk.stdout)

    # --- integration under a decided gate (the routine_work mandate is unresolved in this Cell)
    cell = new_cell(tmp, "cell7")
    write(cell, "TEAM-PROFILE.md", TEAM)
    for i in range(1, 13):
        write(cell, P[i], task(T[i]))
    G = {i: f"GATE-20260101-01{i}" for i in range(1, 8)}
    write(cell, f"human-gates/{G[1]}-integration.md", gate(G[1], "accepted", "material_scope_change", "human:mira", "2026-01-02",
          f"Integrate {T[1]}, {T[5]}, {T[6]} and {T[10]} into main."))
    write(cell, f"human-gates/{G[2]}-open.md", gate(G[2], "open", "material_scope_change", "null", "null", f"Integrate {T[2]}?"))
    write(cell, f"human-gates/{G[3]}-unresolved-class.md", gate(G[3], "accepted", "priority_change", "human:mira", "2026-01-02",
          f"Integrate {T[3]}."))
    write(cell, f"human-gates/{G[4]}-not-entitled.md", gate(G[4], "accepted", "material_scope_change", "human:tarek", "2026-01-02",
          f"Integrate {T[4]}."))
    write(cell, f"human-gates/{G[5]}-before-the-mandate.md", gate(G[5], "accepted", "material_scope_change", "human:mira", "2025-12-31",
          f"Integrate {T[9]}."))
    write(cell, f"human-gates/{G[6]}-same-day.md", gate(G[6], "accepted", "material_scope_change", "human:mira", "2026-01-05",
          f"Integrate {T[11]}."))
    write(cell, f"human-gates/{G[7]}-day-after.md", gate(G[7], "accepted", "material_scope_change", "human:mira", "2026-01-06",
          f"Integrate {T[12]}."))
    commit(cell, "items and gates"); git(cell, "push", "-q", "origin", "main")
    ref = lambda gid: {"decision_reference": gid}
    merged(cell, T[11], "task/TASK-20260101-011-same-day", P[11], "out/11.txt", ref(G[6]), when="2026-01-05T12:00:00+0000")
    merged(cell, T[12], "task/TASK-20260101-012-day-after", P[12], "out/12.txt", ref(G[7]), when="2026-01-05T12:00:00+0000")
    merged(cell, T[1], "task/TASK-20260101-001-gated", P[1], "out/1.txt", ref(G[1]))
    merged(cell, T[2], "task/TASK-20260101-002-open-gate", P[2], "out/2.txt", ref(G[2]))
    merged(cell, T[3], "task/TASK-20260101-003-class", P[3], "out/3.txt", ref(G[3]))
    merged(cell, T[4], "task/TASK-20260101-004-decider", P[4], "out/4.txt", ref(G[4]))
    done_on_branch(cell, T[5], "task/TASK-20260101-005-not-merged", P[5], "out/5.txt", ref(G[1]))
    merged(cell, T[6], "task/TASK-20260101-006-merge-message", P[6], "out/6.txt", message=f"merge 006 as decided in {G[1]}")
    merged(cell, T[7], "task/TASK-20260101-007-not-named", P[7], "out/7.txt", ref(G[1]))
    merged(cell, T[8], "task/TASK-20260101-008-no-reference", P[8], "out/8.txt")
    merged(cell, T[9], "task/TASK-20260101-009-too-early", P[9], "out/9.txt", ref(G[5]))
    done_on_branch(cell, T[10], "task/TASK-20260101-010-squash", P[10], "out/10.txt")
    git(cell, "merge", "-q", "--squash", "task/TASK-20260101-010-squash")
    squash = commit(cell, f"squash 010 as decided in {G[1]} (#10)")
    git(cell, "push", "-q", "origin", "main")
    names = ["001-gated", "002-open-gate", "003-class", "004-decider", "005-not-merged", "006-merge-message",
             "007-not-named", "008-no-reference", "009-too-early", "010-squash", "011-same-day", "012-day-after"]
    push(cell, *[f"task/TASK-20260101-{n}" for n in names])
    git(cell, "fetch", "-q", "origin")
    prs7 = tmp / "prs7.json"
    prs7.write_text(json.dumps([{"number": 10, "state": "MERGED", "title": "010", "url": "u", "baseRefName": "main",
                                 "headRefName": "task/TASK-20260101-010-squash", "mergedAt": "x", "mergeCommit": {"oid": squash},
                                 "headRefOid": git(cell, "rev-parse", "task/TASK-20260101-010-squash")}]), encoding="utf-8")
    s = state(cell, "--prs-json", str(prs7))
    under, unresolved = "integrated_under_decided_gate", "integrated_while_mandate_unresolved"
    r = run_of(s, T[1])
    expect("record references an accepted gate that names the item -> integrated_under_decided_gate",
           r["state"] == "integrated" and under in codes(r) and unresolved not in codes(r), r["state"] + str(codes(r)))
    detail = next((f["detail"] for f in r["findings"] if f["code"] == under), "")
    expect("the finding names gate, class, decider and day", all(x in detail for x in (G[1], "material_scope_change", "human:mira", "2026-01-02")), detail)
    r = run_of(s, T[6])
    expect("merge commit references the gate -> integrated_under_decided_gate", r["state"] == "integrated"
           and under in codes(r) and unresolved not in codes(r), r["state"] + str(codes(r)))
    r = run_of(s, T[10])
    expect("squash commit of a merged pull request references the gate -> integrated_under_decided_gate",
           r["state"] == "integrated" and under in codes(r) and unresolved not in codes(r), r["state"] + str(codes(r)))
    for i, what, why in ((2, "gate still open", "gate_status is open"), (3, "gate class unresolved", "priority_change is unresolved"),
                         (4, "decider not entitled for the class", "human:tarek was not entitled"),
                         (7, "gate does not name the item", f"does not name {T[7]}"),
                         (9, "decider not yet entitled on the decision day", "no entitled person on 2025-12-31")):
        r = run_of(s, T[i])
        detail = next((f["detail"] for f in r["findings"] if f["code"] == unresolved), "")
        expect(f"{what} -> stays integrated_while_mandate_unresolved, with the reason", r["state"] == "integrated"
               and unresolved in codes(r) and under not in codes(r) and why in detail, r["state"] + str(codes(r)) + detail)
    r = run_of(s, T[11])
    expect("gate decided on the day of the merge -> integrated_under_decided_gate", r["state"] == "integrated"
           and under in codes(r) and unresolved not in codes(r), r["state"] + str(codes(r)))
    r = run_of(s, T[12])
    detail = next((f["detail"] for f in r["findings"] if f["code"] == unresolved), "")
    expect("gate decided the day after the merge -> stays integrated_while_mandate_unresolved (gate_decided_after_merge)",
           r["state"] == "integrated" and unresolved in codes(r) and under not in codes(r) and G[7] in detail
           and "gate_decided_after_merge (decided on 2026-01-06, merged on 2026-01-05" in detail, r["state"] + str(codes(r)) + detail)
    r = run_of(s, T[8])
    expect("an accepted gate carries nothing that neither references it nor is named in it", r["state"] == "integrated"
           and unresolved in codes(r) and under not in codes(r), r["state"] + str(codes(r)))
    r = run_of(s, T[5])
    expect("gate reference without an actual merge -> result on its branch, no gate finding, still waits for the mandate",
           r["state"] == "result_on_branch" and under not in codes(r) and r["integration"]["waits_for_mandate"] is True,
           r["state"] + str(codes(r)))
    expect("the gate widens nothing: the class stays unresolved", s["governance"]["integration_owner"] == "unresolved"
           and s["governance"]["integration_entitled"] == [], json.dumps(s["governance"]))
    write(cell, "TEAM-PROFILE.md", TEAM.replace("\n  - human_id:", "\n- human_id:").replace("\n    ", "\n  "))
    commit(cell, "participant list as the installer writes it"); git(cell, "push", "-q", "origin", "main")
    r = run_of(state(cell, "--prs-json", str(prs7)), T[1])
    expect("the same integration under a decided gate is found with the installer's participant list",
           r["state"] == "integrated" and under in codes(r) and unresolved not in codes(r), r["state"] + str(codes(r)))

    # --- the merge day: the pull request's mergedAt when pull request data is read, else the committer date
    cell = new_cell(tmp, "cell9")
    write(cell, "TEAM-PROFILE.md", TEAM)
    write(cell, P[1], task(T[1]))
    write(cell, "human-gates/GATE-20260120-001-integration.md", gate("GATE-20260120-001", "accepted", "material_scope_change",
          "human:mira", "2026-01-20", f"Integrate {T[1]} into main."))
    commit(cell, "item and gate"); git(cell, "push", "-q", "origin", "main")
    merged(cell, T[1], "task/TASK-20260101-001-forward", P[1], "out/1.txt", {"decision_reference": "GATE-20260120-001"},
           when="2026-02-01T12:00:00+0000")
    merge_sha = git(cell, "rev-parse", "HEAD")
    git(cell, "push", "-q", "origin", "main", "task/TASK-20260101-001-forward"); git(cell, "fetch", "-q", "origin")
    prs9 = tmp / "prs9.json"
    prs9.write_text(json.dumps([{"number": 31, "state": "MERGED", "title": "001", "url": "u", "baseRefName": "main",
                                 "headRefName": "task/TASK-20260101-001-forward", "mergedAt": "2026-01-10T09:00:00Z",
                                 "mergeCommit": {"oid": merge_sha},
                                 "headRefOid": git(cell, "rev-parse", "task/TASK-20260101-001-forward")}]), encoding="utf-8")
    r = run_of(state(cell, "--prs-json", str(prs9)), T[1])
    detail = next((f["detail"] for f in r["findings"] if f["code"] == unresolved), "")
    expect("a merge commit dated forward does not let a later gate cover it when the pull request says it was merged earlier",
           r["state"] == "integrated" and under not in codes(r) and unresolved in codes(r)
           and "gate_decided_after_merge (decided on 2026-01-20, merged on 2026-01-10" in detail
           and "mergedAt of pull request #31" in detail, r["state"] + str(codes(r)) + detail)
    r = run_of(state(cell, "--prs", "none"), T[1])
    detail = next((f["detail"] for f in r["findings"] if f["code"] == under), "")
    expect("without pull request data the committer date is the merge day (the documented limit)",
           r["state"] == "integrated" and under in codes(r), r["state"] + str(codes(r)))
    expect("the covering detail names the merge day and its source (committer date)",
           "merge day 2026-02-01 (committer date)" in detail, detail)
    prs9b = tmp / "prs9b.json"
    prs9b.write_text(prs9.read_text(encoding="utf-8").replace("2026-01-10T09:00:00Z", "2026-01-25T09:00:00Z"), encoding="utf-8")
    r = run_of(state(cell, "--prs-json", str(prs9b)), T[1])
    detail = next((f["detail"] for f in r["findings"] if f["code"] == under), "")
    expect("merged after the gate by the pull request's mergedAt: covered, and the detail names that day and source",
           under in codes(r) and "merge day 2026-01-25 (mergedAt of pull request #31)" in detail, r["state"] + str(codes(r)) + detail)

    # --- a colliding branch that main names as superseded
    cell = new_cell(tmp, "cell8", routine="lead")
    write(cell, "TEAM-PROFILE.md", TEAM)
    old = {i: f"plan/TASK-20260101-00{i}-old" for i in range(1, 7)}
    other = {i: f"work/TASK-20260101-00{i}-another-item.md" for i in range(1, 7)}
    write(cell, P[1], task(T[1]).replace("work_status: open\n", f"work_status: open\nsupersedes: [{old[1]}]\n"))
    for i in (2, 3, 4, 6):
        write(cell, P[i], task(T[i]))
    write(cell, P[5], task(T[5]).replace("work_status: open\n", "work_status: open\nsupersedes: [plan/some-other-branch]\n"))
    write(cell, "human-gates/GATE-20260101-021-supersede.md", gate("GATE-20260101-021", "accepted", "material_scope_change",
          "human:mira", "2026-01-02", "The earlier plan is superseded.", f"supersedes:\n  - {other[2]}\n  - {old[6]}\n"))
    write(cell, "human-gates/GATE-20260101-022-supersede-open.md", gate("GATE-20260101-022", "open", "material_scope_change",
          "null", "null", "Supersede the earlier plan?", f"supersedes: [{old[4]}]\n"))
    commit(cell, "items and gates"); git(cell, "push", "-q", "origin", "main")
    for i in range(1, 7):
        git(cell, "checkout", "-q", "-b", old[i], "main")
        write(cell, other[i], task(T[i])); commit(cell, f"second item under the ID {T[i]}")
    git(cell, "checkout", "-q", "main")
    done_on_branch(cell, T[6], "task/TASK-20260101-006-result", P[6], "out/6.txt")
    push(cell, *old.values(), "task/TASK-20260101-006-result")
    git(cell, "fetch", "-q", "origin")
    s = state(cell, "--prs", "none")
    r = run_of(s, T[1])
    expect("main's work item names the colliding branch in supersedes -> superseded_branch, no lasting conflict",
           r["state"] == "planned" and "superseded_branch" in codes(r) and "id_collision" not in codes(r), r["state"] + str(codes(r)))
    r = run_of(s, T[2])
    expect("an accepted gate names the colliding file in supersedes -> superseded_branch", r["state"] == "planned"
           and "superseded_branch" in codes(r) and "id_collision" not in codes(r), r["state"] + str(codes(r)))
    r = run_of(s, T[3])
    expect("a genuine ID collision without such evidence stays conflicting_evidence", r["state"] == "conflicting_evidence"
           and "id_collision" in codes(r) and "superseded_branch" not in codes(r), r["state"] + str(codes(r)))
    r = run_of(s, T[4])
    expect("a gate that is still open supersedes nothing", r["state"] == "conflicting_evidence" and "id_collision" in codes(r)
           and "superseded_branch" not in codes(r), r["state"] + str(codes(r)))
    r = run_of(s, T[5])
    expect("supersedes naming another branch does not cover this one", r["state"] == "conflicting_evidence"
           and "id_collision" in codes(r) and "superseded_branch" not in codes(r), r["state"] + str(codes(r)))
    r = run_of(s, T[6])
    expect("with the superseded branch set aside, the real result branch is read normally", r["state"] == "result_on_branch"
           and "superseded_branch" in codes(r) and "task/TASK-20260101-006-result" in r["next_action"], r["state"] + str(codes(r)) + r["next_action"])
    task_view = subprocess.run([sys.executable, str(TOOL), "--root", str(cell), "--task", T[1], "--prs", "none"],
                               capture_output=True, text=True, env=ENV).stdout
    expect("--task shows the superseded branch and what to do with it", "superseded_branch" in task_view
           and "close or delete the branch" in task_view, task_view)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="run-state-") as d:
        tmp = Path(d)
        repo = new_cell(tmp, "cell")
        T = {i: f"TASK-20260101-00{i}" for i in range(1, 10)}
        P = {i: f"work/{T[i]}-fixture.md" for i in T}
        for i in (1, 2, 3, 4, 5, 6, 7, 8):
            write(repo, P[i], task(T[i]))
        write(repo, "shared.txt", "base\n")
        commit(repo, "plan items")
        git(repo, "push", "-q", "origin", "main")

        # 1 result on a branch, not integrated
        b1 = done_on_branch(repo, T[1], "task/TASK-20260101-001-result", P[1], "out/one.txt")
        # 3 merged with a merge commit (with an approval in its record)
        done_on_branch(repo, T[3], "task/TASK-20260101-003-merge", P[3], "out/three.txt",
                       {"closing_approval": "human:mira, merge approved"})
        git(repo, "merge", "-q", "--no-ff", "-m", "merge 003", "task/TASK-20260101-003-merge")
        # 4 squash-merged (PR data says merged)
        done_on_branch(repo, T[4], "task/TASK-20260101-004-squash", P[4], "out/four.txt",
                       {"closing_approval": "human:mira"})
        git(repo, "merge", "-q", "--squash", "task/TASK-20260101-004-squash")
        squash = commit(repo, "squash 004")
        # 5 rebased onto main (patch-equivalent), branch keeps the old commits
        done_on_branch(repo, T[5], "task/TASK-20260101-005-rebase", P[5], "out/five.txt")
        git(repo, "cherry-pick", "main..task/TASK-20260101-005-rebase")
        # 6 a branch that only carries the ID in its name
        git(repo, "branch", "task/TASK-20260101-006-empty", "main")
        # 7 two siblings that change the same file differently; one also conflicts with main
        git(repo, "checkout", "-q", "-b", "task/TASK-20260101-007-a", "main")
        write(repo, "shared.txt", "sibling a\n"); write(repo, P[7], task(T[7], "in-progress")); commit(repo, "a")
        git(repo, "checkout", "-q", "-b", "task/TASK-20260101-008-b", "main")
        write(repo, "shared.txt", "sibling b\n"); write(repo, P[8], task(T[8], "in-progress")); commit(repo, "b")
        git(repo, "checkout", "-q", "main")
        # 2 stays open on main without a branch
        main_sha = git(repo, "rev-parse", "HEAD")
        git(repo, "push", "-q", "origin", "main")
        push(repo, "task/TASK-20260101-001-result", "task/TASK-20260101-003-merge", "task/TASK-20260101-004-squash",
             "task/TASK-20260101-005-rebase", "task/TASK-20260101-006-empty", "task/TASK-20260101-007-a",
             "task/TASK-20260101-008-b")
        git(repo, "fetch", "-q", "origin")
        prs = [{"number": 4, "state": "MERGED", "title": "004", "url": "u4", "headRefName": "task/TASK-20260101-004-squash",
                "headRefOid": git(repo, "rev-parse", "task/TASK-20260101-004-squash"), "baseRefName": "main",
                "mergeCommit": {"oid": squash}, "mergedAt": "2026-01-01T00:00:00Z"},
               {"number": 1, "state": "OPEN", "title": "001", "url": "u1", "headRefName": "task/TASK-20260101-001-result",
                "headRefOid": b1["head"], "baseRefName": "main", "mergeCommit": None, "mergedAt": None}]
        prs_file = tmp / "prs.json"
        prs_file.write_text(json.dumps(prs), encoding="utf-8")
        s = state(repo, "--prs-json", str(prs_file))

        expect("contract and anchor", s["contract"] == "teamcell-run-state" and s["anchor"]["main_sha"] == main_sha
               and s["derived_not_authoritative"] is True)
        r1 = run_of(s, T[1])
        expect("done on branch, open on main -> result_on_branch", r1["state"] == "result_on_branch", r1["state"])
        expect("result names ref and sha", r1["branches"][0]["head_sha"] == b1["head"] and "PR #1" in r1["next_action"])
        expect("integration waits for unresolved routine_work", r1["integration"]["waits_for_mandate"] is True
               and r1["integration"]["owner"] == "unresolved")
        expect("open on main without branch -> planned", run_of(s, T[2])["state"] == "planned")
        r3 = run_of(s, T[3])
        expect("merge commit -> integrated via ancestry", r3["state"] == "integrated"
               and r3["branches"][0]["integrated_via"] == "ancestry", r3["state"])
        expect("integration with recorded approval has no mandate finding", "integrated_while_mandate_unresolved" not in codes(r3))
        r4 = run_of(s, T[4])
        expect("squash merge -> integrated", r4["state"] == "integrated", r4["state"])
        expect("squash detected through the merged pull request",
               (r4["branches"][0]["integrated_via"] or "").startswith("pull_request #4"), str(r4["branches"][0]["integrated_via"]))
        r5 = run_of(s, T[5])
        expect("rebase -> integrated (patch equivalent or same work item)", r5["state"] == "integrated", r5["state"])
        expect("rebase without merge has no mandate approval -> finding", "integrated_while_mandate_unresolved" in codes(r5))
        r6 = run_of(s, T[6])
        expect("branch name alone is no evidence", r6["state"] == "planned" and "named_only" in codes(r6), r6["state"])
        r7, r8 = run_of(s, T[7]), run_of(s, T[8])
        expect("siblings in progress", r7["state"] == "in_progress" and r8["state"] == "in_progress")
        expect("sibling overlap and conflict reported", r7["siblings"] and r7["siblings"][0]["conflict"] is True
               and "shared.txt" in r7["siblings"][0]["conflict_paths"], json.dumps(r7["siblings"]))
        expect("pull requests read -> complete", s["completeness"]["status"] == "complete", json.dumps(s["completeness"]))

        # squash without pull request data: main carries the done work item
        s_np = state(repo, "--prs", "none")
        expect("squash without PR data -> integrated (same work item on main)", run_of(s_np, T[4])["state"] == "integrated")
        expect("no pull request data -> access gap, partial", s_np["completeness"]["status"] == "partial"
               and any(g["what"] == "pull requests" for g in s_np["completeness"]["gaps"]))

        # stale head: the branch changed after its record; PR head newer than the local ref
        git(repo, "checkout", "-q", "task/TASK-20260101-001-result")
        write(repo, "out/one.txt", "changed after the record\n")
        commit(repo, "late change")
        git(repo, "checkout", "-q", "main")
        push(repo, "task/TASK-20260101-001-result")
        git(repo, "fetch", "-q", "origin")
        r1s = run_of(state(repo, "--prs", "none"), T[1])
        expect("changed after record -> stale_head", r1s["state"] == "stale_head" and "changed_after_record" in codes(r1s), r1s["state"])
        prs[1]["headRefOid"] = "f" * 40
        prs_file.write_text(json.dumps(prs), encoding="utf-8")
        git(repo, "checkout", "-q", "task/TASK-20260101-001-result")
        git(repo, "reset", "-q", "--hard", b1["head"])
        git(repo, "checkout", "-q", "main")
        push(repo, "task/TASK-20260101-001-result")
        git(repo, "fetch", "-q", "origin")
        r1p = run_of(state(repo, "--prs-json", str(prs_file)), T[1])
        expect("PR head differs from local ref -> stale_head", r1p["state"] == "stale_head" and "pr_head_mismatch" in codes(r1p), r1p["state"])

        # missing evidence and conflicting evidence
        repo2 = new_cell(tmp, "cell2", routine="lead")
        for i in (1, 2):
            write(repo2, P[i], task(T[i]))
        write(repo2, P[9], task(T[9], depends=[T[1]]))
        commit(repo2, "items")
        git(repo2, "push", "-q", "origin", "main")
        done_on_branch(repo2, T[1], "task/TASK-20260101-001-bad", P[1], "out/x.txt",
                       {"substantive_commit_sha": "0123456789abcdef0123456789abcdef01234567"})
        done_on_branch(repo2, T[2], "task/TASK-20260101-002-a", P[2], "out/a.txt")
        done_on_branch(repo2, T[2], "task/TASK-20260101-002-b", P[2], "out/b.txt")
        push(repo2, "task/TASK-20260101-001-bad", "task/TASK-20260101-002-a", "task/TASK-20260101-002-b")
        git(repo2, "fetch", "-q", "origin")
        s2 = state(repo2, "--prs", "none")
        r21 = run_of(s2, T[1])
        expect("unknown commit in record -> missing_evidence", r21["state"] == "missing_evidence" and "sha_unknown" in codes(r21), r21["state"])
        expect("two branches, two results -> conflicting_evidence", run_of(s2, T[2])["state"] == "conflicting_evidence")
        r29 = run_of(s2, T[9])
        expect("dependency not integrated is reported", "dependency_not_integrated" in codes(r29) and r29["depends_on"] == [T[1]])
        expect("entitled integration owner resolved from the role table", s2["governance"]["integration_owner"] == "lead"
               and s2["governance"]["integration_entitled"] == ["human:mira"])

        # planning-only branch with a proposed gate
        git(repo2, "checkout", "-q", "-b", "plan/TASK-20260101-007-next", "main")
        write(repo2, P[7], task(T[7]))
        write(repo2, "human-gates/GATE-20260101-001-proposal.md",
              "---\nid: GATE-20260101-001\ntitle: \"Proposed\"\ngate_status: open\ndecision_class: legal_privacy\n---\n# Proposed\n")
        commit(repo2, "plan 007")
        git(repo2, "checkout", "-q", "main")
        push(repo2, "plan/TASK-20260101-007-next")
        git(repo2, "fetch", "-q", "origin")
        s3 = state(repo2, "--prs", "none")
        expect("planning-only branch -> planned", run_of(s3, T[7])["state"] == "planned", run_of(s3, T[7])["state"])
        g = [x for x in s3["gates"] if x["id"] == "GATE-20260101-001"]
        expect("gate only on a branch is listed as proposed, not open", g and g[0]["on_main"] is False
               and s3["summary"]["open_gates"] == 0 and s3["summary"]["proposed_gates"] == 1)

        # the same ID on main and on a branch for two different work items (and a gate ID clash)
        git(repo2, "checkout", "-q", "-b", "plan/TASK-20260101-002-other", "main")
        write(repo2, "work/TASK-20260101-002-another-item.md", task(T[2]))
        write(repo2, "human-gates/GATE-20260101-001-clash.md",
              "---\nid: GATE-20260101-001\ntitle: \"Clash\"\ngate_status: open\n---\n# Clash\n")
        commit(repo2, "second item with the same ID")
        git(repo2, "checkout", "-q", "main")
        write(repo2, "human-gates/GATE-20260101-001-main.md",
              "---\nid: GATE-20260101-001\ntitle: \"Main\"\ngate_status: open\n---\n# Main\n")
        commit(repo2, "gate on main")
        push(repo2, "main", "plan/TASK-20260101-002-other")
        git(repo2, "fetch", "-q", "origin")
        s5 = state(repo2, "--prs", "none")
        r52 = run_of(s5, T[2])
        expect("same ID, two work items -> conflicting_evidence with id_collision", r52["state"] == "conflicting_evidence"
               and "id_collision" in codes(r52), r52["state"])
        expect("a proposed gate reusing a main gate ID is marked", any(g["id"] == "GATE-20260101-001" and not g["on_main"]
               and g["id_collision"] for g in s5["gates"]), json.dumps(s5["gates"]))

        # review findings (rc.11): squash with the branch deleted, reused branch name, encoding, record commit,
        # rename, malformed pull request data
        repo4 = new_cell(tmp, "cell4", routine="lead")
        for i in (1, 2, 3, 4):
            write(repo4, P[i], task(T[i]))
        commit(repo4, "items"); git(repo4, "push", "-q", "origin", "main")
        b = done_on_branch(repo4, T[1], "task/TASK-20260101-001-sq", P[1], "out/sq.txt")
        git(repo4, "merge", "-q", "--squash", "task/TASK-20260101-001-sq"); sq = commit(repo4, "squash 001 (#7)")
        git(repo4, "branch", "-q", "-D", "task/TASK-20260101-001-sq")
        git(repo4, "push", "-q", "origin", "main")
        prs4 = [{"number": 7, "state": "MERGED", "title": "001", "url": "u", "headRefName": "task/TASK-20260101-001-sq",
                 "headRefOid": b["head"], "baseRefName": "main", "mergeCommit": {"oid": sq}, "mergedAt": "x"}]
        f4 = tmp / "prs4.json"; f4.write_text(json.dumps(prs4), encoding="utf-8")
        r = run_of(state(repo4, "--prs-json", str(f4)), T[1])
        expect("squash merge, branch deleted, merged PR -> integrated", r["state"] == "integrated", r["state"] + str(codes(r)))
        r = run_of(state(repo4, "--prs", "none"), T[1])
        expect("squash merge, branch deleted, no PR data -> integrated with a soft finding, not a broken record",
               r["state"] == "integrated" and "record_commits_unreadable" in codes(r), r["state"] + str(codes(r)))
        # a branch name reused after a merged (planning) PR
        git(repo4, "checkout", "-q", "-b", "task/TASK-20260101-002-reuse", "main")
        write(repo4, P[2], task(T[2], "open", extra=" planned")); plan_head = commit(repo4, "plan 002")
        git(repo4, "checkout", "-q", "main"); git(repo4, "merge", "-q", "--no-ff", "-m", "merge plan (#8)", "task/TASK-20260101-002-reuse")
        merge8 = git(repo4, "rev-parse", "HEAD")
        git(repo4, "checkout", "-q", "task/TASK-20260101-002-reuse")
        write(repo4, "out/two.txt", "work\n"); write(repo4, P[2], task(T[2], "in-progress")); s2 = commit(repo4, "work 002")
        write(repo4, P[2], task(T[2], "done", {"status": "done", "completed_by": "agent:f", "completed_date": "2026-01-01",
              "substantive_commit_sha": s2, "completion_record_commit_sha": "same", "remote_head_verified_at_completion": s2}))
        commit(repo4, "record 002"); git(repo4, "checkout", "-q", "main")
        prs4.append({"number": 8, "state": "MERGED", "title": "plan 002", "url": "u", "headRefName": "task/TASK-20260101-002-reuse",
                     "headRefOid": plan_head, "baseRefName": "main", "mergeCommit": {"oid": merge8}, "mergedAt": "x"})
        f4.write_text(json.dumps(prs4), encoding="utf-8")
        # record commit that also touches another file is not "changed after the record"
        git(repo4, "checkout", "-q", "-b", "task/TASK-20260101-003-note", "main")
        write(repo4, "out/three.txt", "work\n"); write(repo4, P[3], task(T[3], "in-progress")); s3 = commit(repo4, "work 003")
        write(repo4, "history/note.md", "note\n")
        write(repo4, P[3], task(T[3], "done", {"status": "done", "completed_by": "agent:f", "completed_date": "2026-01-01",
              "substantive_commit_sha": s3, "completion_record_commit_sha": "same", "remote_head_verified_at_completion": s3}))
        commit(repo4, "record 003 with a note"); git(repo4, "checkout", "-q", "main")
        # rename of the work item on its branch, non-ASCII name and non-UTF-8 bytes
        git(repo4, "checkout", "-q", "-b", "task/TASK-20260101-004-rename", "main")
        git(repo4, "mv", P[4], "work/TASK-20260101-004-übersicht.md")
        write(repo4, "work/TASK-20260101-004-übersicht.md", task(T[4], "in-progress"))
        (repo4 / "out").mkdir(exist_ok=True); (repo4 / "out" / "bytes.bin").write_bytes(b"\xff\xfe not utf-8 \x80")
        commit(repo4, "rename 004"); git(repo4, "checkout", "-q", "main")
        push(repo4, "main", "task/TASK-20260101-002-reuse", "task/TASK-20260101-003-note", "task/TASK-20260101-004-rename")
        git(repo4, "fetch", "-q", "origin")
        s6 = state(repo4, "--prs-json", str(f4))
        r = run_of(s6, T[2])
        expect("a merged PR with an older head does not integrate the reused branch", r["state"] == "result_on_branch", r["state"])
        r = run_of(s6, T[3])
        expect("a record commit that also writes a note is not stale", r["state"] == "result_on_branch", r["state"] + str(codes(r)))
        r = run_of(s6, T[4])
        expect("a renamed (non-ASCII) work item on its branch is no ID collision", r["state"] == "in_progress"
               and "id_collision" not in codes(r) and any("übersicht" in (b["work_item_path"] or "") for b in r["branches"]), r["state"] + str(codes(r)))
        bad = tmp / "bad.json"; bad.write_text('{"not": "a list"}', encoding="utf-8")
        s7 = state(repo4, "--prs-json", str(bad))
        expect("malformed pull request data is a named gap, not a crash", any(g["what"] == "pull requests" for g in s7["completeness"]["gaps"]))
        prs4[0]["headRefOid"] = None; f4.write_text(json.dumps(prs4), encoding="utf-8")
        expect("a pull request without head SHA does not crash", run_of(state(repo4, "--prs-json", str(f4)), T[1])["state"] == "integrated")
        # a planning branch that added an open work item and was merged with a merge commit carries it (no named_only)
        git(repo4, "checkout", "-q", "-b", "plan/TASK-20260101-009-merged-plan", "main")
        write(repo4, P[9], task(T[9])); commit(repo4, "plan 009")
        git(repo4, "checkout", "-q", "main"); git(repo4, "merge", "-q", "--no-ff", "-m", "merge plan 009", "plan/TASK-20260101-009-merged-plan")
        push(repo4, "main", "plan/TASK-20260101-009-merged-plan"); git(repo4, "fetch", "-q", "origin")
        r9 = run_of(state(repo4, "--prs", "none"), T[9])
        expect("a merged planning branch that added the item is not 'named_only'", r9["state"] == "planned"
               and "named_only" not in codes(r9) and r9["branches"] and r9["branches"][0]["changes_work_item"], str(codes(r9)))
        expect("the snapshot lists every branch head for freshness", set(s6["anchor"]["branch_heads"]) >= {"task/TASK-20260101-002-reuse", "task/TASK-20260101-004-rename"})

        # no origin at all
        repo3 = new_cell(tmp, "cell3", origin=False)
        write(repo3, P[1], task(T[1])); commit(repo3, "item")
        s4 = state(repo3)
        expect("no origin -> access gap, local main", s4["anchor"]["ref"] == "main" and s4["completeness"]["status"] == "partial")

        # snapshot write/check and authority wording
        out = subprocess.run([sys.executable, str(TOOL), "--root", str(repo2), "--write", "--prs", "none"],
                             capture_output=True, text=True, env=ENV)
        expect("--write creates JSON and Markdown", out.returncode == 0 and (repo2 / "reports/state/RUN-STATE.json").is_file()
               and (repo2 / "reports/state/RUN-STATE.md").is_file(), out.stderr)
        commit(repo2, "snapshot")
        chk = subprocess.run([sys.executable, str(TOOL), "--root", str(repo2), "--check"], capture_output=True, text=True, env=ENV)
        expect("--check passes on a current snapshot", chk.returncode == 0 and "WARN" not in chk.stdout, chk.stdout)
        write(repo2, P[2], task(T[2], "in-progress")); commit(repo2, "watched change")
        chk = subprocess.run([sys.executable, str(TOOL), "--root", str(repo2), "--check"], capture_output=True, text=True, env=ENV)
        expect("--check warns when a watched path changed", chk.returncode == 0 and "is stale" in chk.stdout, chk.stdout)
        write(repo2, "reports/state/RUN-STATE.json", "{}\n"); commit(repo2, "broken snapshot")
        chk = subprocess.run([sys.executable, str(TOOL), "--root", str(repo2), "--check"], capture_output=True, text=True, env=ENV)
        expect("--check fails a malformed snapshot", chk.returncode == 1 and "FAIL:" in chk.stdout, chk.stdout)
        write(repo3, "PROJECT.md", "## Decision Authority\n\nThe decision owner named in `TEAM-PROFILE.md`'s `cell_owner_role` "
                                   "binding holds decision authority.\n")
        chk = subprocess.run([sys.executable, str(TOOL), "--root", str(repo3), "--check"], capture_output=True, text=True, env=ENV)
        expect("stale authority wording -> warning", "stale authority text" in chk.stdout, chk.stdout)
        md = (repo2 / "reports/state/RUN-STATE.md").read_text(encoding="utf-8")
        expect("Markdown states anchor and non-authority", "Not authoritative" in md and "Anchor:" in md)
        task_view = subprocess.run([sys.executable, str(TOOL), "--root", str(repo2), "--task", T[9], "--prs", "none"],
                                   capture_output=True, text=True, env=ENV).stdout
        expect("--task shows dependency status", f"depends on {T[1]}" in task_view, task_view)

        practice_cases(tmp, T, P, r7)

    failed = RESULTS.count(False)
    print(f"SUMMARY: {len(RESULTS)} checks, {len(RESULTS) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
