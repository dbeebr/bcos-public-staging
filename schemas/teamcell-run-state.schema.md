---
bcos_type: schema
kind: contract
surface: schemas
domain: operations
id: SCHEMA-TEAMCELL-RUN-STATE-v1.0
title: "Teamcell Run State (teamcell-run-state/1)"
status: active
created: 2026-11-30
created_by: claude-code
created_by_type: agent
created_by_id: agent:claude-code
created_by_display: "Claude Code"
agent_id: agent:claude-code
agent_model: claude-opus-5-5
agent_capability_class: local-worker
---

# Teamcell Run State — contract `teamcell-run-state/1`

> Published copy. Every Cell carries the same contract as
> `schemas/teamcell-run-state.schema.md` next to `scripts/run-state.py`
> (`distribution/teamcell-lite/bootstrap-kit/`).

One compact, reproducible answer to "what came back from the runs, what is
on main, what conflicts, what is open, what comes next" — derived from Git,
the same for every reader (a local agent, ChatGPT through a repository
connector, a web reader). It adds no new work object: the work item and its
Completion Record on the result branch stay the return channel.

## Sources and authority

| Layer | What | Authority |
|---|---|---|
| Source | work items `work/TASK-*.md` / `work/WORK-*.md`, their Completion Records, gates `human-gates/GATE-*.md`, `.bcos/CELL-GOVERNANCE.yaml`, branch heads, pull requests | authoritative (as today) |
| Facts | `scripts/run-state.py` output; committed snapshot `reports/state/RUN-STATE.json` + `RUN-STATE.md` | derived, reproducible, never authoritative |
| Synthesis | insights, conflicts, options, effects, next step written by an agent or reader from the facts and the evidence they cite | proposal only; labelled as such; never written into the snapshot |

The snapshot never overrides a work item, gate or record. When they
disagree, the snapshot is stale or wrong; regenerate it.

## When a run counts as returned

A run has returned when its work item **at the branch head** says
`work_status: done` with a complete Completion Record whose commits exist
and are contained in that head. A branch name is never evidence. "Returned"
is not "integrated" and not "accepted": the result is a proposal on its
branch until it is on main.

## States (per work item)

Precedence: `conflicting_evidence`, `missing_evidence` and `stale_head` win
over `integrated` and `result_on_branch`; then `needs_review`,
`in_progress`, `planned`.

| State | Meaning |
|---|---|
| `planned` | open on main (or only a planning change on a branch: `work/`, `human-gates/` only), no result branch |
| `in_progress` | `work_status: in-progress`, or a branch with commits outside the planning surfaces |
| `result_on_branch` | a branch carries the done work item with a valid record; not integrated |
| `needs_review` | `work_status: needs-review` on main or on an unmerged branch |
| `integrated` | main carries the done work item with a valid record, or the result branch is integrated (ancestry, merged pull request incl. squash, patch-equivalent rebase) |
| `stale_head` | the branch changed after its record outside the work item, or a pull request head differs from the read ref |
| `missing_evidence` | a done claim whose record names no, unknown or uncontained commits |
| `conflicting_evidence` | main and an integrated branch disagree, several branches record different results, or one ID names two different work items (`id_collision`) |

After a squash or rebase merge, main's record names branch commits that
main does not contain; they count when an integrated branch contains them
or a merged pull request that names the work item has a head containing
them (fetched from `refs/pull/N/head` when the branch is deleted). When the
pull request cannot be read, the item stays `integrated` with the finding
`record_commits_unreadable` and the gap is named.

Report-wide `completeness.gaps` name what could not be read: `access_gap`
(no origin, failed fetch, unreadable pull requests) and `not_refreshed`
(remote-tracking refs as last fetched). A gap is never hidden by a state.

## Findings (codes)

`named_only`, `sha_unknown`, `sha_not_in_ref`, `record_without_substantive_sha`,
`conflicting_head`, `changed_after_record`, `pr_head_mismatch`,
`done_without_record`, `done_twice`, `done_on_several_branches`,
`integrated_but_main_not_done`, `integrated_while_mandate_unresolved`
(the integration class has no entitled role and the record names no approval:
check the commission — a finding, not a verdict), `unknown_role_slug`,
`dependency_not_integrated`, `dependency_unknown`, `record_commits_unreadable`,
`id_collision` (one ID, two
different work item files on main and a branch or on two branches: resolve
before integrating).

## Integration and siblings

For every open result the report names the integration class
(`routine_work`, gate matrix "Delivery into an established target"), the
role that holds it in `.bcos/CELL-GOVERNANCE.yaml`, the entitled people and
whether it waits for that mandate. `unresolved` waits; nothing is routed to
an owner, founder, lead or requester. Open result branches that change the
same paths are listed as siblings, with `git merge-tree` conflict paths;
each branch also reports conflicts with main (`null` = unknown, e.g. git
older than 2.38, named as a gap). A branch that removes main's work item
file and adds another one renamed it; that is not an ID collision. Changes
"after the record" count from the last commit that changed the work item
itself. `depends_on` (optional
work-item frontmatter, list of IDs) orders the integration hint. Merging
stays the entitled person's or commissioned agent's action; the report
merges nothing.

## Snapshot fields

```text
contract, contract_version ("1"), derived_not_authoritative (true)
generator   {tool, tool_sha256}
anchor      {repository, ref, main_sha, generated_at, refs_fetched, pull_requests_read,
             branch_heads{branch: sha}}
freshness_rule {watched_paths, rule}
completeness {status: complete | partial, gaps[] {kind, what, reason}}
governance  {present, schema_version, profile, unresolved_classes[], integration_class,
             integration_owner, integration_entitled[], authority_text_drift[]}
summary     {counts{state: n}, open_gates, proposed_gates, integration_order[]}
runs[]      {task_id, title, path, on_main{work_status, status, record_status, blob} | null,
             state, evidence[], next_action, depends_on[], decision_owner_role, findings[],
             integration{class, owner, entitled[], waits_for_mandate} | null, siblings[],
             branches[] {ref, head_sha, merge_base, ahead, behind, contained_in_main, pr | null,
                         changes_work_item, work_item_path, work_status, record_status, record,
                         record_next_action, findings[], after_record, integrated_via,
                         merge_conflict_with_main}}
gates[]     {id, path, id_collision, title, gate_status, open, on_main, ref, sha, decision_class,
             decision_owner_role, decided_by}
```

Gates found only on an unmerged branch are listed with `on_main: false`:
proposed, not in force, not counted as open; `id_collision: true` marks a
proposed gate that reuses the ID of another gate.

## Freshness

A snapshot is current while main changes none of the watched paths
(`work/TASK-*.md`, `work/WORK-*.md`, `human-gates/GATE-*.md`,
`.bcos/CELL-GOVERNANCE.yaml`) after `anchor.main_sha` and every branch keeps
the head listed in `anchor.branch_heads`. A branch not listed there is new
since the snapshot. A reader that cannot check this says "as of `<main_sha>`,
freshness not verified". `scripts/run-state.py --check` (run by the
validator) warns when the committed snapshot is stale and fails when it is
malformed.

## Writing the snapshot

`python3 scripts/run-state.py --fetch --write`, committed on main or on the
one integration branch about to be merged — never on a work item's own
result branch, where siblings would conflict. Regenerate after an
integration, a gate decision or when the validator warns.

## Non-goals

No new task tracker, graph, dashboard or service; no default context (the
snapshot is read only for a matching question); no merge, decision or role
change; no claim about activation in an external app.
