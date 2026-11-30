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
check and the stale authority wording. Prints PASS:/FAIL: lines and a
SUMMARY; exit 1 on any failure. Needs only git and python3.
"""

from __future__ import annotations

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

    failed = RESULTS.count(False)
    print(f"SUMMARY: {len(RESULTS)} checks, {len(RESULTS) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
