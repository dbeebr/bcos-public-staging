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
| `in_progress` | `work_status: in-progress`, or a branch with commits outside the planning surfaces; also a branch named for the item that has such commits while the item on main is still open (finding `work_item_not_updated`) |
| `result_on_branch` | a branch carries the done work item with a valid record; not integrated |
| `needs_review` | `work_status: needs-review` on main or on an unmerged branch |
| `integrated` | main carries the done work item with a valid record, or the result branch is integrated (ancestry, merged pull request incl. squash, patch-equivalent rebase) |
| `stale_head` | the branch changed after its record outside the work item, or a pull request head differs from the read ref |
| `missing_evidence` | a done claim whose record names no, unknown or uncontained commits |
| `conflicting_evidence` | main and an integrated branch disagree, several branches record different results, or one ID names two different work items (`id_collision`), unless main names the colliding branch as superseded (`superseded_branch`) |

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
before integrating), `work_item_not_updated`, `integrated_under_decided_gate`,
`superseded_branch`.

### `work_item_not_updated`

Work is visible, the work item does not say so. Two cases, both
`in_progress`:

- a branch carries the item's ID in its name, does not change the work item,
  has commits beyond its merge base with main that change paths outside the
  planning surfaces (`work/`, `human-gates/`), and main's work item is still
  `open` (or names no `work_status`);
- a branch changes the work item and such paths, but its copy of the item
  still says `open`.

The finding names the branch, its head and the number of such commits. A
name without such commits stays `planned` with `named_only`: the name alone
is never evidence. Not reported for a branch that is already integrated.

### `integrated_under_decided_gate`

Replaces `integrated_while_mandate_unresolved` for one integrated work item
when a decided gate carries exactly this integration. All of these must hold;
each missing one keeps `integrated_while_mandate_unresolved`, and its detail
names the gate and the reason:

1. The work item is `integrated` (a reference without an integration changes
   nothing: the result stays on its branch and waits for the mandate).
2. A gate ID stands in the Completion Record of the work item (on main or on
   the integrated branch), or in the message of the commit that integrated
   it: the merge commit on main's first-parent line, or the merge commit of
   a merged pull request (also a squash).
3. That gate is a file on the main ref with `gate_status: accepted`.
4. Its `decision_class` is staffed: the role table names a role (or `team`)
   for it, not `unresolved`.
5. Its `decided_by` was entitled for that class on `decided_at` — the rule of
   `scripts/cell-roles.py can-decide`, read from the role table and the
   participant list on the main ref: an active member of the role (`since` ≤
   day ≤ `until`) who is on the team that day; for a class in
   `four_eyes_classes` also a different, entitled `second_decided_by`.
   Without `decided_by` and `decided_at` this cannot be shown.
6. The gate's text names the work item's ID or the name of its integrated
   branch.
7. The gate was decided on or before the day of the merge: `decided_at` is
   not later than that day (the same day counts). The commit with which the
   done work item reached main is the merge commit, the squash commit, or
   for a fast-forward the branch commit that set it done. Its day is the
   `mergedAt` of the merged pull request whose merge commit it is, when
   pull request data was read (`--prs`, `--prs-json`); otherwise the
   committer date as the commit records it. Limit: whoever writes a commit
   sets its committer date, so without pull request data a commit dated
   forward can let a later gate cover it. The detail of
   `integrated_under_decided_gate` names the merge day and its source
   (`mergedAt of pull request #<n>` or `committer date`), and so does
   `gate_decided_after_merge`. A gate decided later commissions nothing after the fact:
   the detail names the gate and the reason `gate_decided_after_merge` with
   both days.

The gate carries what it names and nothing else. The integration class stays
`unresolved` in `governance`, other items keep waiting for the mandate
(`integration.waits_for_mandate`), and no role is derived from the gate.

### `superseded_branch`

A branch whose work item file collides with another file under the same ID
(`id_collision`) no longer counts for that ID when main says it is
superseded. Evidence is one optional frontmatter list, never prose:

```yaml
supersedes: [plan/TASK-20260101-001-earlier-plan]   # a branch name, or
supersedes: [work/TASK-20260101-001-earlier-plan.md] # the colliding file
```

read from main's work item with that ID, or from a gate on the main ref with
`gate_status: accepted`. An open, rejected or withdrawn gate supersedes
nothing; a list that names another branch does not cover this one. The
finding sits on the branch (`branches[].findings`); the work item is then
classified from its remaining branches, and the superseded branch is neither
a sibling nor a reason to wait for integration. A collision without this
evidence stays `conflicting_evidence`. The report only reads: closing or
deleting the branch is a person's step
(`playbooks/RUN-STATE.playbook.md`).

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
work-item frontmatter, list of IDs) orders the integration hint;
`supersedes` (optional frontmatter of a work item or an accepted gate, list
of branch names or work item paths) names a colliding branch as superseded
(`superseded_branch`). Merging
stays the entitled person's or commissioned agent's action; the report
merges nothing, decides nothing and changes no role.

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
freshness not verified".

### The rule, step by step

Every reader, in any language, follows these steps in this order and reaches
one of three verdicts: `current`, `stale`, `unknown` (not verified; shown as
such, never as current). Evidence of a change makes a snapshot stale even
when something else could not be read; `current` needs everything read.

Watched paths, as anchored patterns on the repository-relative path:

```text
^work/(?:TASK|WORK)-[^/]+\.md$
^human-gates/GATE-[^/]+\.md$
^\.bcos/CELL-GOVERNANCE\.yaml$
```

1. **Main.** Read the head of the main ref the snapshot is anchored to
   (`anchor.ref`).
   - Head equals `anchor.main_sha`: main is `same`.
   - Head or its relation to the anchor cannot be read: verdict `unknown`.
     Stop.
   - Head does not contain the anchor (behind it, or diverged): main is
     `diverged`, verdict `stale`. Stop.
   - Otherwise list every path that differs between the anchor and the head.
     A renamed or moved file counts with both names, the old and the new
     (git: `diff --no-renames`; a compare answer that reports renames: its
     `filename` and `previous_filename`), so a work item archived or an open
     gate moved into another folder changes a watched path.
     A watched path among them: main is `moved_watched`. None, and the list
     is complete: `moved_unwatched`. None, but the list was cut off by the
     source: main is `unknown`.
2. **Branches.** Read the head of every branch (names without a remote
   prefix). The main branch itself (`anchor.ref` without a leading
   `origin/`) is not compared.
   - Not readable: verdict `stale` if main is `moved_watched`, else
     `unknown`. Stop.
   - A branch in `anchor.branch_heads` with another head: **moved**.
   - A branch in `anchor.branch_heads` that is not among the heads:
     **gone** — only when the list of heads is complete.
   - A head whose branch is not in `anchor.branch_heads`: **unlisted** — only
     when the list is complete. Every name counts, not only names that carry
     a work item ID: any branch may change a work item.
3. **Verdict.** `stale` if main is `moved_watched` or any branch is moved,
   gone or unlisted. Otherwise `unknown` if main is `unknown` or the list of
   heads was incomplete. Otherwise `current`.

A snapshot without `anchor.branch_heads` (written before the field existed)
is compared with the branches its `runs[].branches[]` name (`ref` without a
leading `origin/`, `head_sha`); a branch outside that list is unlisted only
when its name carries a work item ID.

The cases every reader must agree on — input (the snapshot's anchor and what
was read of the refs) and expected verdict — are in
`schemas/teamcell-run-state.freshness-cases.json`. `scripts/test-run-state.py`
runs them against `scripts/run-state.py`; a reader in another language runs
the same file. A differing verdict is a defect of that reader or of this
rule, never a matter of taste.

### `scripts/run-state.py --check`

Reads the refs from the local repository: the remote-tracking refs of
`origin` (as last fetched; `--check --fetch` fetches first), or the local
branches when there is no `origin`. The summary line says which.

| Result | Output | Exit |
|---|---|---|
| malformed snapshot (shape, contract, unknown state, anchor not a commit) | `FAIL:` | 1 |
| `stale` | one `WARN: … is stale: <reason>: <what>` per reason: `watched_path_changed`, `anchor_not_in_main`, `branch_moved`, `branch_gone`, `branch_unlisted` | 1 |
| `unknown` | `WARN: … freshness not verified …: <reason>` (`main_unreadable`: failed fetch, no `origin` for a snapshot anchored to it, main ref not found; `branches_unreadable`) | 1 |
| `current` | summary only | 0 |
| no snapshot committed | summary only | 0 |

Exit 0 therefore means: current against the refs that were read, or no
snapshot. The validator (`scripts/validate-cell.sh`) reads the lines, not the
exit code: a malformed snapshot fails the Cell, a stale or unverified one
warns — a result branch necessarily moves its own head after the snapshot
was written. Separately, `--check` warns (exit unchanged) when the checkout
itself carries commits that change watched paths and are not on main yet.

## Writing the snapshot

`python3 scripts/run-state.py --fetch --write`, committed on main or on the
one integration branch about to be merged — never on a work item's own
result branch, where siblings would conflict. Regenerate after an
integration, a gate decision or when `--check` or the validator reports it
stale. A snapshot lists every branch head it saw: write it before the branch
that carries it is pushed, and delete that branch after the merge, or the
snapshot is stale through its own branch (`branch_moved`, `branch_gone`).

## Non-goals

No new task tracker, graph, dashboard or service; no default context (the
snapshot is read only for a matching question); no merge, decision or role
change; no claim about activation in an external app.
