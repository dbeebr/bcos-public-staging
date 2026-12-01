---
bcos_type: doc
kind: human_gate_guide
surface: human-gates
domain: operations
id: HUMAN-GATES-README
title: "Human Gates Guide"
status: active
created: 2026-06-24
created_by: codex
created_by_type: agent
created_by_id: agent:codex
created_by_display: "Codex"
created_by_github: null
on_behalf_of_human_id: "human:{{CELL_OWNER_ID}}"
agent_id: agent:codex
agent_model: gpt-5
agent_capability_class: local-worker
---

# Human Gates Guide

Human gates are proposals, reviews, or decisions that require human judgment.
They are not a separate `bcos_type`.

Use `human-gates/TEMPLATE.human-gate.md` when a change is costly, sensitive,
hard to reverse, or changes trusted team state.

Each human gate names the deciding role (`decision_owner_role`: the role
`.bcos/CELL-GOVERNANCE.yaml` names for the gate's `decision_class`, `team`,
or `unresolved`) and the expected reviewers. `decision_owner_id` is set only
when exactly one person holds that role; otherwise it stays `null` and any
active member of the role may decide. An unassigned class (`unresolved`) or
a role without an active member blocks only this gate: never route it to
someone else and never default to any name.

When the gate is decided, record who actually decided: `decided_by` (the
human), `decided_at`, `acting_agent_id` when an agent recorded or executed
the decision, and `second_decided_by` for a class listed in
`four_eyes_classes`. `./scripts/validate-cell.sh` checks that each person was
entitled for that class on that date (`python3 scripts/cell-roles.py
can-decide <class> <human>`).

`gate_status` lifecycle: `draft` while the question is still being written,
`open` while the decision is pending, then exactly one of `accepted`,
`changes-requested`, `rejected` (set by an entitled member of the deciding
role) or `withdrawn` (the question no longer applies). Only an entitled human
moves a gate out of `open`; agents may draft, propose and record the decision
(`acting_agent_id`), never decide.

## Lines the role tool writes

A Cell that decides alone or jointly (`schemas/teamcell-cell-ownership.schema.md`,
"The light shape") records consents in the gate itself. These frontmatter
lines are additive, absent from the template, and written by
`python3 scripts/cell-roles.py`, never by hand:

| Line | Appears when | Written by |
|---|---|---|
| `first_consent_by`, `first_consent_at` | the first of two humans has consented: on a rule proposal from the start, on an ordinary gate of a joint class after the first `consent` | `propose-rule`, `consent` |
| `rule_change_class`, `rule_change_to` | the gate proposes to decide one class `alone` or `joint` (class `people_impacting`) | `propose-rule` |
| `withdrawn_by` | the proposer took a rule proposal back (`gate_status: rejected`) | `withdraw-rule` |
| `rule_template`, `rule_template_four_eyes` | the gate records the founding rules of the Cell (`duo` or `solo`) and the classes founded as joint | `apply-template` |

The second consent sets `gate_status: accepted`, `decided_by` (the first
consent), `second_decided_by`, `decided_at` and `acting_agent_id`
(`approve-rule`, `consent`). `./scripts/validate-cell.sh` checks these lines
against the role table; a rule line changed without such a gate fails. To see
what waits for whom: `python3 scripts/cell-roles.py rules --for human:<id>`.

## Lines written by hand: who decides a class

After the founding rules, handing one class to a role, back to the team or to
`unresolved` is a `people_impacting` gate written by hand from
`TEMPLATE.human-gate.md` with two more frontmatter lines (no command writes
them in this kit version):

```yaml
owner_change_class: routine_work         # exactly one of the ten classes
owner_change_to: ops                     # team | <role-slug> | unresolved
```

Once the gate is accepted, change that one line under `decision_owner_roles`
in `.bcos/CELL-GOVERNANCE.yaml`. The validator replays these gates; the gate's
prose backs nothing, and a line changed without such a gate fails.
