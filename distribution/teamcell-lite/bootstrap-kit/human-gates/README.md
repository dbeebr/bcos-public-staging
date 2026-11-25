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
