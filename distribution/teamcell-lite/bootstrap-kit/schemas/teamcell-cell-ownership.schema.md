---
bcos_type: schema
id: TEAMCELL-KIT-SCHEMA-CELL-OWNERSHIP
title: "Teamcell Cell Ownership Schema (kit copy)"
status: active
created: 2026-09-22
created_by: claude-sonnet-5
created_by_type: agent
created_by_id: agent:claude-sonnet-5
created_by_display: "Claude Sonnet 5"
agent_id: agent:claude-sonnet-5
agent_model: claude-sonnet-5
agent_capability_class: local-worker
---

# Schema — Teamcell Cell Ownership

> Kit-local copy, shipped so `docs/teamcell-gate-matrix.md` and
> `.bcos/CELL-GOVERNANCE.yaml.template`'s own in-kit references resolve inside
> an installed Cell. Source of truth for edits is the public distribution's
> schemas/teamcell-cell-ownership.schema.md — update there first, then
> re-sync here.

A role-first model for who decides what in a Teamcell Cell. Schema 0.2
(team roles) lets a team run a Cell without a global approver; schema 0.1
(one human per role) stays readable and valid until a Cell is upgraded.
Every name or role in this document is an example, not a default.

## One leading place

Schema 0.2 keeps role staffing in exactly one place:
**`.bcos/CELL-GOVERNANCE.yaml`** (`schemas/teamcell-governance-profile.schema.md`).

`TEAM-PROFILE.md` lists who is on the Cell (`participants[]`) and points to
that file with `ownership_source: .bcos/CELL-GOVERNANCE.yaml`. It carries no
second copy of `cell_owner_role`, `decision_owner_roles` or roles. Its legacy
fields (`decision_owner`, `decision_owner_id`, `decision_owner_display`,
`participants[].decision_authority`) are optional and, when present, a
derived mirror of the default role that grants nothing:
`decision_authority: true` exactly for active members of `cell_owner_role`,
the flat fields set only when that role has exactly one active member,
otherwise `null`. `python3 scripts/cell-roles.py sync` re-derives them;
`./scripts/validate-cell.sh` fails on drift.

Three facts stay separate and imply nothing about each other: being a
participant (`TEAM-PROFILE.md`), repository access on the Git host (read,
write, admin; managed there), and a mandate to decide (a role here).

## Object shape (schema 0.2)

```yaml
cell_owner_role: <role-slug> | null          # optional default role; null = no global owner

decision_owner_roles:                         # all ten classes, always present
  routine_work: <role-slug> | team | unresolved
  material_scope_change: <role-slug> | team | unresolved
  priority_change: <role-slug> | team | unresolved
  budget_change: <role-slug> | team | unresolved
  customer_promise: <role-slug> | team | unresolved
  legal_privacy: <role-slug> | team | unresolved
  people_impacting: <role-slug> | team | unresolved
  irreversible_action: <role-slug> | team | unresolved
  security_change: <role-slug> | team | unresolved
  external_visibility: <role-slug> | team | unresolved

roles:
  <role-slug>:
    members:                                  # any number, [] = named but unstaffed
      - human_id: human:<id>                  # a TEAM-PROFILE.md participant
        display_name: <name>
        since: YYYY-MM-DD
        until: YYYY-MM-DD | null              # last day of the mandate
        assigned_by: human:<id>
        assigned_via: installation | migration | human-gates/<file>.md

four_eyes_classes: [<class>, ...]             # empty = one entitled person decides alone

delivery_targets:                             # established, approved release targets
  - id: <slug>
    release_path: <how delivery happens, e.g. "main -> existing Pages workflow">
    audience: <the existing readership>
    approved_by: human:<id>
    approved_via: installation | migration | human-gates/<file>.md
    approved_at: YYYY-MM-DD
```

## Who may decide

For a decision class on a date:

| `decision_owner_roles.<class>` | Entitled |
|---|---|
| `<role-slug>` | every member of that role whose `since` ≤ date ≤ `until` (open `until` = still active) and who is an active participant |
| `team` | every participant without a `left_at` before that date (the team mandate, typical for `routine_work`) |
| `unresolved` | nobody: actions of this class wait (state 1, class unresolved) |

A role that has no active member on that date is state 2 (role unstaffed):
again only actions of that class wait. **Neither state is ever routed to
someone else** — not to a repo owner, Cell founder, team lead, requester or
the person who commissioned the work — and neither is silently defaulted to
a name. An agent names the missing role and continues independent work.

Any single entitled person decides alone. A class listed in
`four_eyes_classes` needs two different entitled humans. Whether a class needs
a Human Gate at all is the gate matrix's question
(`docs/teamcell-gate-matrix.md`), not this schema's; `cell_owner_role` only
matters where a class names that role.

`python3 scripts/cell-roles.py show` prints the resolution for all ten
classes; `can-decide <class> <human> [--second <human>] [--on <date>]`
answers one case.

## Decisions name people

A decided Human Gate (`gate_status: accepted | changes-requested | rejected`)
records:

```yaml
decided_by: human:<id>            # the human who actually decided
decided_at: YYYY-MM-DD
acting_agent_id: agent:<id> | null   # the agent that recorded or carried it out
second_decided_by: human:<id> | null # four-eyes classes only
```

The validator checks that `decided_by` (and `second_decided_by`) was entitled
for the gate's class on `decided_at`. Ending a membership (`until`) therefore
affects only later decisions; earlier ones stay valid and attributable.
`decision_owner_id` on a gate is set only when exactly one person holds the
deciding role; with several members it stays `null`.

## No self-empowerment

A change to role staffing (adding or ending a membership) is a
`people_impacting` decision:

- it needs an accepted gate of class `people_impacting` whose `decided_by` is
  the recorded `assigned_by`, entitled on `decided_at` by a membership that
  began **before** that date (founding entries count from their own date);
- nobody can assign themselves, decide the gate that grants their own role,
  or be the second decider of it;
- an agent never assigns a role; `assigned_by` is always a human.

Founding entries (`installation`, written by the confirmed installer; and
`migration`, written by the upgrade) must not be dated after the installation
receipt's `installed_at` or the recorded upgrade date. Approved delivery
targets follow the same rule with class `external_visibility`.

## Upgrade from schema 0.1

Schema 0.1 bound at most one human per role (`role_bindings`) and kept the
ownership block in both `TEAM-PROFILE.md` and `.bcos/CELL-GOVERNANCE.yaml`.
Such a Cell stays valid as it is. `python3 scripts/cell-roles.py upgrade`
(preview, then `--confirm --confirmed-by <id>`) migrates it without granting
any additional right:

- a bound role keeps exactly its one member (`assigned_via: migration`),
  an unbound role becomes `members: []`;
- `unresolved` stays `unresolved`; no class becomes `team` by migration;
- where the two copies disagree, the affected class becomes `unresolved` and
  the affected role stays empty; the conflict is recorded in
  `upgraded_from.notes`;
- a binding to someone who is not a registered participant is dropped;
- `four_eyes_classes` and `delivery_targets` start empty;
- the governance profile is carried over unchanged (never selected by the
  upgrade); `TEAM-PROFILE.md` loses its copy, gains `ownership_source`, and
  its mirror is re-derived (a solo Cell keeps its owner shown).

Real people are bound anew only when the team changes participants or policy,
through the staffing rule above.

## Example (marked, not a default)

```text
Example only, not schema default:
```

```yaml
cell_owner_role: null
decision_owner_roles:
  routine_work: team
  material_scope_change: team
  priority_change: team
  budget_change: unresolved
  customer_promise: product
  legal_privacy: unresolved
  people_impacting: team
  irreversible_action: product
  security_change: platform
  external_visibility: product
roles:
  product:
    members:
      - human_id: human:example-a
        display_name: "Example A"
        since: "2026-11-25"
        until: null
        assigned_by: human:example-a
        assigned_via: installation
      - human_id: human:example-b
        display_name: "Example B"
        since: "2026-11-25"
        until: null
        assigned_by: human:example-a
        assigned_via: installation
  platform:
    members: []
four_eyes_classes: [irreversible_action]
delivery_targets:
  - id: team-display
    release_path: "main -> existing team display deploy"
    audience: "the team in the access-controlled lab"
    approved_by: human:example-a
    approved_via: installation
    approved_at: "2026-11-25"
```

Example A and Example B each decide `external_visibility` alone; an
irreversible action needs both. Routine work by anyone on the team is
delivered to `team-display` without a further decision. `security_change` is
named but unstaffed and `budget_change` is unresolved: only those actions
wait.

## Validation (scripts/cell-roles.py check, run by validate-cell.sh)

- `decision_owner_roles` holds exactly the ten classes; every value is a role
  under `roles`, `team` or `unresolved`; `cell_owner_role` is null or a role.
- Role names are snake_case and not `team` / `unresolved`.
- Every member is a registered participant with `since`, a valid `until`,
  a human `assigned_by` and a valid `assigned_via` (staffing rule above).
- Every decided gate names an entitled `decided_by` (and second decider for
  four-eyes classes); an open gate routes to the class's current owner.
- `TEAM-PROFILE.md` has `ownership_source`, no second copy, no mirror drift.
