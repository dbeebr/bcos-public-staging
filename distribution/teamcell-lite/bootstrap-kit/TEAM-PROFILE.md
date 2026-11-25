---
bcos_type: state
kind: team_profile
surface: project
id: TEAM-PROFILE
title: "Team Profile"
status: draft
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
ownership_source: .bcos/CELL-GOVERNANCE.yaml
participants:
  - human_id: human:example-lead
    display_name: Team Lead
    github: null
    role: member
  - human_id: human:example-contributor
    display_name: Contributor
    github: null
    role: member
---

# Team Profile

> **The named people below are the template's example team, not defaults.**
> "Team Lead" and "Contributor" are clearly fictional, not real people's
> names. Replace every participant with your own team: stable `human:<id>`
> identifiers, a `display_name` each, optional `github`, and `left_at:
> YYYY-MM-DD` when someone leaves (the row stays, so earlier decisions remain
> attributable). Never replace the example with a fabricated name.

This file says **who is on the Cell**. **Who decides what** is kept once, in
`.bcos/CELL-GOVERNANCE.yaml` (`ownership_source` above): role staffing with
any number of members per role, the team mandate for routine work, the
classes that need four eyes and the approved delivery targets. Show it with
`python3 scripts/cell-roles.py show`. See `schemas/teamcell-cell-ownership.schema.md`.

Three things stay separate here and grant nothing to each other: being on
the Cell (this list), repository access on the Git host (read, write or admin,
managed there), and a mandate to decide (a role in
`.bcos/CELL-GOVERNANCE.yaml`).

## Team

- Team name: To be confirmed.
- Example members: Team Lead (`human:example-lead`) and Contributor
  (`human:example-contributor`) — replace with your team.
- Decisions: per decision class, as `.bcos/CELL-GOVERNANCE.yaml` names it —
  a role (any active member decides alone), the whole team, or `unresolved`
  (only that action waits). There is no global approver unless the team
  names a default role (`cell_owner_role`).

## Participant Registry

| Human ID | Display | GitHub | Role |
|---|---|---|---|
| `human:example-lead` | Team Lead | `null` | member |
| `human:example-contributor` | Contributor | `null` | member |

Use stable human IDs in work and gate frontmatter. Do not use email addresses
as IDs. Record GitHub usernames separately when known.

## Working Agreement

- Use `inbox/INBOX.md` for raw capture.
- Use `work/` for executable tasks.
- Use `human-gates/` when a human decision is required.
- Use `history/` for durable records, reviews, reports, and decisions.
- Use `playbooks/` for reusable ways of working.

## Access And Review

- Repository visibility: private.
- Default branch: `main`.
- Sensitive changes require human review.
- Agent-generated claims require Git evidence before they can be trusted.
