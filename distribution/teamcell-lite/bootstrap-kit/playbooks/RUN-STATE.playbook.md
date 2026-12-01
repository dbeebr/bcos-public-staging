---
bcos_type: doc
kind: playbook
surface: playbooks
domain: operations
id: PLAYBOOK-RUN-STATE
title: "Run State: Project Status Across Runs"
status: active
procedure_kind: "playbook"
use_when: "Status, results or next step across runs; before handoff or merge"
not_when: "One work item only"
phase: "plan, execute, close"
created: 2026-11-30
created_by: claude-code
created_by_type: agent
created_by_id: agent:claude-code
created_by_display: "Claude Code"
created_by_github: null
on_behalf_of_human_id: "human:{{CELL_OWNER_ID}}"
agent_id: agent:claude-code
agent_model: claude-opus-5-5
agent_capability_class: local-worker
---

# Run State: Project Status Across Runs

Answer "where do we stand" from Git, the same way in every app, without
collecting chat reports. Contract: `schemas/teamcell-run-state.schema.md`.

## Trigger

- A person asks for the project status, what the runs delivered, what
  conflicts, which decisions are open or what to do next.
- You are about to hand off, integrate or close a work item while other
  runs may have touched the same area.

## Not A Trigger

- A question about the content of one file or one work item only.
- Routine work inside a single item that needs no view across branches.

## Read (any app)

1. **With a shell** (`local-worker`): run
   `python3 scripts/run-state.py --fetch`; for one item
   `python3 scripts/run-state.py --task <TASK-ID>`.
2. **Through a repository connector** (`git-only-worker`, e.g. ChatGPT):
   read `reports/state/RUN-STATE.md` (or `.json`) on `main`. State its
   anchor: "as of `<main_sha>`, generated `<time>`". Check freshness where
   you can read refs, by the rule in the contract ("Freshness"): a watched
   path changed on main, a listed branch head moved or is gone, or a branch
   exists that the snapshot does not list — then it is stale. If you cannot
   read main or the branches, say "freshness not verified"; never call it
   current. For an item
   the question is about, open the work item **at the listed ref** and its
   Completion Record before you answer about it.
3. **No snapshot or no access:** say "no run state available" or "cannot
   read `<what>`", name the gap and read the work items you can reach. Never
   fill a gap from chat history.

## Answer

- **Facts first, with references.** Per claim: work item ID, state, ref and
  short SHA, and the file it rests on (e.g.
  `task/TASK-…@b4b2d87f:work/TASK-….md`). "Done on its branch" is not
  "integrated"; a branch name is no evidence.
- **Separate the synthesis.** Insights, conflicts between results, options,
  effects and a proposed next step are your synthesis: label them
  "proposal", cite the facts they rest on, keep proposed (branch),
  accepted (main, decided gate) and unknown apart.
- **Decisions and mandates.** Open gates by ID and owner role. If the
  integration class is `unresolved`, say that integration waits for that
  role; do not route it to an owner, founder or requester.
- **Gaps stay visible.** Partial completeness, stale snapshot, unread pull
  requests: say it in the answer.

## Before a handoff or integration

1. `python3 scripts/run-state.py --fetch --task <TASK-ID>`: check siblings
   (overlapping paths, merge conflicts), dependencies (`depends_on`) and
   whether your branch conflicts with main.
2. Route what you find into the existing surfaces: a conflict or a needed
   decision into `human-gates/` or the work item's `Gates And Authority`,
   follow-up work into `work/`, evidence into the Completion Record. Name the
   other item and its owner role. No new report the human must collect.
3. Integrate only under a concrete commission by someone entitled for the
   class (AGENTS.md "Commissioned Delivery"), after the required checks; an
   open gate or an `unresolved` class means: hand over the ready result and
   the one missing decision.
4. After integrating on main (or as the last commit of the one integration
   branch), refresh the snapshot: `python3 scripts/run-state.py --fetch
   --write`, commit `reports/state/`. Never write it on a result branch.

## Keep the snapshot and the branches honest

- **Is the snapshot current?** `python3 scripts/run-state.py --check --fetch`
  compares it with the actual refs and names every reason: a watched path
  changed on main, a moved head, a listed branch that is gone, a branch the
  snapshot does not list. Exit 0 means current; exit 1 means stale or not
  verified (refs unreadable). Without `--fetch` it says "as last fetched".
- **Work without an updated work item** (`work_item_not_updated`): the
  branch has real commits, the work item still says `open`. Set
  `work_status: in-progress` on the branch; the report does not do it.
- **Integration under a decided gate** (`integrated_under_decided_gate`): an
  integration counts as carried by a gate only when the Completion Record or
  the merge commit names the gate ID, the gate is accepted by someone
  entitled for its class on that day, the gate names this work item, and it
  was decided on or before the day of the merge. Write the gate ID into the
  record or the merge message when you integrate under a gate. The gate
  covers what it names; the next item needs its own commission. A gate
  decided after the merge commissions nothing (`gate_decided_after_merge`):
  the integration stays `integrated_while_mandate_unresolved`.
- **Superseded plan branches** (`superseded_branch`): a branch whose plan was
  replaced keeps colliding with the ID it carries (`id_collision`) for as
  long as it exists. Lifecycle:
  1. Decide it: whoever may decide for that work says the branch is
     superseded. Record it on main as `supersedes: [<branch>]` (or the
     colliding file path) in the frontmatter of the work item that replaces
     it, or of the accepted gate that decided it.
  2. From then on the report lists the branch as `superseded_branch` instead
     of a conflict, and the work item is read from its remaining branches.
  3. Close its pull request and delete the branch (or rename it without the
     ID) once nothing on it is still needed; anything worth keeping moves to
     `history/` or a new work item first. Then refresh the snapshot.
  The report only reads. It never closes, deletes or merges a branch, and an
  open gate or a sentence in prose supersedes nothing.

## Record

`procedures_applied`: `PLAYBOOK-RUN-STATE: loaded playbooks/RUN-STATE.playbook.md@<sha>; applied: <run-state output or snapshot anchor used>`.
