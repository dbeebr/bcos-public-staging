---
bcos_type: doc
kind: reference
surface: project
id: TEAMCELL-GATE-MATRIX
title: "Teamcell Gate Decision Matrix"
status: active
created: 2026-09-22
created_by: claude-sonnet-5
created_by_type: agent
created_by_id: agent:claude-sonnet-5
created_by_display: "Claude Sonnet 5"
agent_id: agent:claude-sonnet-5
agent_model: claude-sonnet-5
agent_capability_class: local-worker
related:
  - .bcos/CELL-GOVERNANCE.yaml.template
  - schemas/teamcell-cell-ownership.schema.md
  - schemas/teamcell-governance-profile.schema.md
---

# Teamcell Gate Decision Matrix

> Kit-local copy so every installed Cell has this table without depending on
> distribution-root access after install (TASK-20260911-001 R3 follow-up:
> "docs/teamcell-gate-matrix.md wird in installierten Zellen referenziert,
> aber nicht mitinstalliert"). Content is the rule text itself; source of
> truth for edits is the public distribution's docs/teamcell-gate-matrix.md —
> update there first, then re-sync here.

Maps the ten canonical decision classes × the three governance profiles to
whether a Human Gate is required and, when it is not, the minimum evidence the
profile still demands.

## Decision classes

These are exactly the `decision_owner_roles` keys in
`schemas/teamcell-cell-ownership.schema.md`. The two lists must stay identical.

| Decision class | Meaning |
|---|---|
| `routine_work` | Normal day-to-day work with no material scope, cost or risk change. |
| `material_scope_change` | The work's scope changes materially from what was agreed. |
| `priority_change` | The relative priority of work changes materially. |
| `budget_change` | Cost or budget changes materially. |
| `customer_promise` | A commitment is made to a customer (delivery, feature, SLA, pricing). |
| `legal_privacy` | Legal exposure or personal-data handling changes. |
| `people_impacting` | The decision materially affects a person's role, workload, standing or livelihood. |
| `irreversible_action` | The action cannot be cheaply undone (data deletion, irreversible external commitment). |
| `security_change` | Security posture, access control or credential handling changes. |
| `external_visibility` | Output becomes visible outside the Cell to a new audience, publication target or data recipient. Recurring delivery into an established, approved target is not this class (see "Delivery into an established target"). |

## Matrix

"Evidence" is the minimum required when the class is not gated. "Standard
Completion Record" refers to `schemas/completion-record.schema.md`.

| Decision class | `quick_build` gate | `quick_build` evidence | `operating_team` gate | `operating_team` evidence | `compliance_safety` gate |
|---|---|---|---|---|---|
| `routine_work` | No | Lightweight work item entry; Git provenance mandatory. | No | Standard Completion Record. | **Yes** |
| `material_scope_change` | No | Lightweight work item entry with an explicit scope note; Git provenance mandatory. | **Yes** | — | **Yes** |
| `priority_change` | No | Lightweight work item entry with an explicit priority note; Git provenance mandatory. | **Yes** | — | **Yes** |
| `budget_change` | **Yes** | — | **Yes** | — | **Yes** |
| `customer_promise` | No | Lightweight work item entry with an explicit customer note; Git provenance mandatory. | **Yes** | — | **Yes** |
| `legal_privacy` | **Yes** | — | **Yes** | — | **Yes** |
| `people_impacting` | **Yes** | — | **Yes** | — | **Yes** |
| `irreversible_action` | **Yes** | — | **Yes** | — | **Yes** |
| `security_change` | **Yes** | — | No | Standard Completion Record plus an explicit reviewer note naming the engineering-review or release process that substituted for a Human Gate. | **Yes** |
| `external_visibility` | **Yes** | — | No | Standard Completion Record plus an explicit reviewer note naming the release process that substituted for a Human Gate. | **Yes** |

`compliance_safety` gates every class, so it has no evidence column.

## The `security_change` / `external_visibility` asymmetry

`quick_build` gates these two classes; `operating_team` does not. This is
intentional:

- A `quick_build` Cell has not yet established routine engineering
  discipline, so catastrophic-risk classes get a hard safety net even though
  most work is ungated.
- An `operating_team` Cell is expected to have normal engineering process
  (code review, a real release process) that catches security and
  external-visibility risk. Its gates are reserved for business-impact
  classes that engineering process does not naturally catch: scope,
  priority, budget, customer, legal/privacy, people and irreversible actions.

A team that wants these two classes hard-gated on top of normal operation
selects `compliance_safety`. Tools must not reinterpret `operating_team`.

## Delivery into an established target

Class membership follows the effect of an action, not the verbs merge, deploy
or release. Merging a normal pull request and the deploy it triggers through a
release path that already exists and is already approved is `routine_work` (or
the class of the change's own content). It is not `external_visibility`.
`external_visibility` applies when output reaches a new audience, a new
publication target or a new data recipient, or when the release path itself
changes.

This reading applies to all three profiles and changes no matrix cell:
`compliance_safety` still gates `routine_work`, and the `operating_team` and
`quick_build` rows stay as listed. A commission can still exclude delivery
("no deploy"); that bound holds.

## `compliance_safety`

`compliance_safety` hard-gates all governed mutations with no implicit
authority, including `routine_work`. It has no ungated class. Any narrowing
of this set is a governance decision that must amend this document
explicitly; it may not be inferred by tooling.

## Consuming the matrix

To decide whether a decision needs a Human Gate:

1. Read `governance_profile` from `.bcos/CELL-GOVERNANCE.yaml`
   (`schemas/teamcell-governance-profile.schema.md`).
2. Classify the decision into exactly one of the ten classes.
3. Look up the cell in the matrix.

If `governance_profile` is `null` (`legacy_unresolved: true`), no column
applies. That absence is surfaced as a blocking, visible state — never
defaulted to any profile's column.

When a gate is required, it is routed to the role named in
`decision_owner_roles.<class>` (any active member decides alone), to the
whole team for `team`, or reported as blocked per the ownership schema's two
unresolved states (class unresolved, or role without an active member). A gate
is never routed to a hardcoded person.

## Who decides in a team Cell

Added by `TASK-20261125-001` (team roles, ownership schema 0.2). This changes
no matrix cell: the matrix says *whether* a gate is needed, the Cell's role
table says *who* may decide it.

| Case | Behavior |
|---|---|
| Work is commissioned and inside the existing mandate | The agent delivers to the agreed target (`delivery_targets`). No new yes for the merge or the regular deploy. |
| New effect the profile gates | A matching, already recorded decision still holds. Otherwise one active member of the role named for that class decides; two different people only where `four_eyes_classes` says so. |
| Responsible role unstaffed or `unresolved` | Only the affected action stays open. The agent names the missing role and continues independent work. No automatic routing to a repo owner, Cell founder, team lead or requester. |

A Cell needs no global owner (`cell_owner_role: null`). Legacy owner fields in
`TEAM-PROFILE.md` document a former single-person Cell; no installer, agent,
validator or view derives a blanket approval, a mandatory assignee or an
automatic escalation from them.

## Out of scope

- A machine-readable twin of this table or a routing script that reads it.
  This document is the canonical source either way.
- Adding, removing or redefining a decision class without the matching change
  to the ownership schema.
