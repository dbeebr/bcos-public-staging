---
bcos_type: proposal
kind: human_gate
surface: human-gates
id: GATE-YYYYMMDD-NNN
title: "Decision Needed"
status: draft
gate_status: open
requires_human_decision: true
decision_class: <one of the ten canonical decision classes listed in .bcos/CELL-GOVERNANCE.yaml.template (see this Cell's own docs/teamcell-gate-matrix.md for which classes need a gate under the selected profile); example: budget_change>
decision_owner_role: <role-slug named in .bcos/CELL-GOVERNANCE.yaml's decision_owner_roles for decision_class above> | team | unresolved
decision_owner_id: <human:id only when exactly one person holds that role — else null>
decision_owner_display: "<display name, mirrors decision_owner_id>" | null
reviewer_ids:
  - <human:id>
decided_by: null
decided_at: null
acting_agent_id: null
second_decided_by: null
created: YYYY-MM-DD
created_by: human-or-agent
created_by_type: human | agent | system
created_by_id: human:<participant-id> | agent:codex | agent:copilot | agent:<id> | system:<id>
created_by_display: "<Participant Display Name>"
created_by_github: <github-username> | null
on_behalf_of_human_id: human:<participant-id> | null
agent_id: agent:codex | agent:copilot | agent:<id> | null
agent_model: human-or-model
agent_capability_class: local-worker | git-only-worker | chat-reviewer | read-only-observer | automation | null
---

<!-- Consent lines are not part of this template and are never typed in:
     first_consent_by, first_consent_at, rule_change_class, rule_change_to,
     withdrawn_by, rule_template and rule_template_four_eyes are added by
     `python3 scripts/cell-roles.py` (propose-rule, approve-rule, reject-rule,
     withdraw-rule, consent, apply-template) when a decision is taken alone or
     jointly. See human-gates/README.md, "Lines the role tool writes".
     owner_change_class and owner_change_to are the exception: a
     people_impacting gate that hands one class to a role, the team or
     unresolved carries them, written by hand (README, "Lines written by
     hand"). -->

# Decision Needed

## TL;DR For Human Review

State the smallest decision needed.

## Context

What evidence should the decision owner inspect?

## Options

- Option A:
- Option B:

## Recommendation

State a recommendation only if the evidence supports it.

## Unresolved Owner

If `decision_owner_role: unresolved` above, this decision is blocked pending
role assignment in `.bcos/CELL-GOVERNANCE.yaml` — do not proceed as though
any default owner applies, including a prior Cell's or the template's
example owner. If a role is named but `decision_owner_id` is `null`, this
decision is blocked pending appointment of a human to that role. Both are
first-class, visible states — never silently default to a name.

## Open Decisions For The Decision Owner

- [ ] Choose the path.
