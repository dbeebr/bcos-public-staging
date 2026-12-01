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
Accepting a class listed in `four_eyes_classes` needs both names; one
entitled person is enough to reject (`gate_status: rejected` with
`decided_by` only).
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

## The light shape: alone or joint

The simplest way to run a Cell needs no role at all and **no new field**: the
schema version stays 0.2, `.bcos/CELL-GOVERNANCE.yaml` keeps exactly the
shape above. Every decision is taken alone or jointly:

| Rule | In `.bcos/CELL-GOVERNANCE.yaml` | Who decides |
|---|---|---|
| `alone` | class owned by `team`, not in `four_eyes_classes` | one active participant |
| `joint` | class owned by `team`, listed in `four_eyes_classes` | two different active participants consent |
| `delegated` | class owned by a role | that role's members (shown by `rules`, not changed by the rule commands) |
| `unresolved` | class `unresolved` | nobody yet; only actions of this class wait |

Three sentences cover it: every decision is alone or joint; who is on the
team may decide, agents prepare and carry out and never consent; nobody
changes team or rules alone - one person proposes, another consents.

A Cell is **in the light shape** when `people_impacting` is owned by `team`
and listed in `four_eyes_classes`. That one rule is fixed: it is never the
target of a rule change (`fixed_rule`), because it protects all others.
`python3 scripts/cell-roles.py rules` reports it as joint and fixed.

### Rule changes are gates

A rule change is a Human Gate of class `people_impacting` in the shape of
`human-gates/TEMPLATE.human-gate.md`, with additive frontmatter lines that
earlier kit versions ignore:

```yaml
rule_change_class: <one of the nine classes other than people_impacting>
rule_change_to: alone | joint
first_consent_by: human:<id>      # the proposer; the proposal is the first consent
first_consent_at: YYYY-MM-DD
withdrawn_by: human:<id>          # only when the proposer took it back
```

| Step | Gate afterwards | Role table |
|---|---|---|
| proposal | `gate_status: open`, the four lines above | unchanged; the old rule holds |
| second consent | `gate_status: accepted`, `decided_by` = `first_consent_by`, `second_decided_by` = the approver, `decided_at`, `acting_agent_id` | only the `four_eyes_classes` line is rewritten: one flow line, classes in the canonical order of the ten classes; every other byte stays |
| rejection | `gate_status: rejected`, `decided_by` = the rejecting human, `decided_at` | unchanged |
| withdrawal | `gate_status: rejected`, `withdrawn_by` = `decided_by` = the proposer, `decided_at` | unchanged |

A rule change always needs two different humans who are entitled for
`people_impacting` on that day, also in a Cell where `people_impacting`
itself is decided alone. There is no new gate status.

A **joint decision** on an ordinary gate uses the same two lines: the first
entitled human's consent is recorded as `first_consent_by` /
`first_consent_at` while the gate stays `open`; a second, different entitled
human accepts it (`decided_by` = first consent, `second_decided_by`). For an
alone class one entitled human accepts directly.

"Waiting for you" is every open gate whose class the reader is entitled for
and whose first consent is not the reader's own. The history is the decided
rule-change gates, newest first.

### Founding templates

`templates/governance/duo.CELL-GOVERNANCE.yaml` (all ten classes `team`;
`budget_change`, `irreversible_action`, `legal_privacy` and
`people_impacting` joint) and `solo.CELL-GOVERNANCE.yaml` (all `team`, nothing
joint, for exactly one human). `apply-template` records the founding as an
accepted `people_impacting` gate - for `duo` with both founders - carrying

```yaml
rule_template: duo | solo
rule_template_four_eyes: [<class>, ...]   # the joint classes founded
```

Without `--confirm` it prints every class with its rule before and after and
writes nothing. It never gives an `unresolved` class a rule without listing
it, and keeps the governance profile, recorded roles and approved delivery
targets of an existing Cell. It needs the role table: the installer always
writes one (every class `unresolved`), a Cell without the installer copies
`.bcos/CELL-GOVERNANCE.yaml.template`; without the file it is refused
(`governance_missing`). On a Cell that already runs on rules it is refused
unless the confirming humans are entitled for `people_impacting` there. That
is read from three places, each on its own: a resolved class or a staffed
role in the role table, a decided gate under `human-gates/`, or an
installation receipt that records a founding template or who decides. A gate
carrying `rule_template` is never accepted by `consent`
(`use_apply_template`).

Limit: a role table that was edited, replaced or reset is caught only through
the other two places. A Cell without an installation receipt and without a
decided gate has nothing beside the role table itself; if that table is
overwritten with the all-unresolved template, people who are not entitled can
found rules and `check` reports nothing. There only the Git history shows who
changed the role table and when.

A `solo` founding holds only when its `decided_by` was the one person on the
team on `decided_at`. `TEAM-PROFILE.md` records when someone left, not when
someone joined, so another participant counts as on the team that day when
the Cell shows them there on or before it: a decision or consent on a gate, a
gate they wrote, a role membership or an approved delivery target. Someone
who joined later leaves no such trace, and a solo Cell that grew stays
valid.

Limit: a participant who has not acted yet leaves no trace either. A solo
founding written by hand in a fresh Cell of several people, before anyone
else has decided, consented, written a gate, held a role or approved a
delivery target, is not detected by `check`; the Git history (who committed
the founding gate and when, and who was registered in `TEAM-PROFILE.md` then)
is the only evidence. When a second person joins a solo
Cell nothing switches by itself: `rules` says that joint decisions are
possible now and names both paths (`propose-rule <class> joint`, or
`apply-template duo` by both, which also makes team and rules joint). One
remaining person cannot drop joint rules alone.

### Who decides a class after the founding

After the latest founding template every class is decided by the team.
Handing a class to a role, back to the team, or setting it to `unresolved`
is a `people_impacting` decision like a staffing change: an accepted gate of
that class, decided after the founding, that carries two additive
frontmatter lines for exactly one class:

```yaml
owner_change_class: <one of the ten classes>
owner_change_to: team | <role-slug> | unresolved
```

No command of the role tool writes such a gate in this version: it is
written by hand from `human-gates/TEMPLATE.human-gate.md`, decided the way
the Cell decides `people_impacting`, and then the one line under
`decision_owner_roles` is changed by hand. The text of a gate backs nothing:
a line such as `routine_work: ops` in its prose is no owner change. `check`
replays the accepted owner changes in order of decision (a later one wins; an
open or rejected gate backs nothing); the role table must say what the last
one says for every class, otherwise the line was changed without a gate.
Owner change lines on a gate of another class, together with a rule change or
founding, naming more than one class or no valid owner fail `check`. Role
staffing keeps its own rule (`add-member`, `end-member` through accepted
gates); an `installation` or `migration` entry dated after the founding fails.

This applies only to a Cell with an accepted founding template (the light
shape, new with this kit version); no earlier Cell is checked this way, so
none depends on another form.

### Commands (scripts/cell-roles.py)

```text
rules [--json] [--for human:<id>] [--on DATE]
propose-rule <class> alone|joint --by human:<id> [--gate-id GATE-...] [--on DATE]
approve-rule <gate> --by human:<id> [--agent agent:<id>] [--on DATE]
reject-rule <gate> --by human:<id> [--on DATE]
withdraw-rule <gate> --by human:<id> [--on DATE]
consent <gate> --by human:<id> [--agent agent:<id>] [--on DATE]
apply-template duo|solo --confirmed-by human:<id> [--second human:<id>] [--confirm] [--gate-id GATE-...] [--on DATE]
```

`--by` is always the human who consents. `--on` is the day the consent,
proposal or founding is recorded: never after today, and for a consent,
approval, rejection or withdrawal never before the gate's `created` or its
first consent. A gate without a `created` date is not decided by these
commands until it states that day. Success exits 0; a refusal exits 6 and prints
`REFUSED: <reason code>: <text>`; nothing is written on a refusal.

### Reason codes

| Code | Meaning |
|---|---|
| `agent_cannot_consent` | the actor is an agent; only a human consents |
| `invalid_human_id` | the actor is not `human:<id>` (or `--agent` not `agent:<id>`) |
| `unknown_class` | not one of the ten decision classes |
| `fixed_rule` | `people_impacting` is never the target of a rule change |
| `class_unresolved` | the class is unresolved: no rule to move, nobody to consent |
| `class_delegated` | the class is decided by a role |
| `not_entitled` | the human is not entitled for the class on that day (rule commands: `people_impacting`) |
| `needs_two_humans` | two different entitled humans are needed and are not there, or the first consent no longer counts |
| `needs_one_human` | the solo template is for exactly one human |
| `no_op` | the change would change nothing |
| `duplicate_proposal` | an open proposal for this class already exists |
| `gate_exists`, `invalid_gate_id`, `gate_not_found`, `gate_not_open` | the gate ID is taken, malformed, unknown, or the gate is not open |
| `not_a_rule_change`, `use_approve_rule` | the gate is an ordinary gate (use `consent`) / a rule change (use the rule commands) |
| `use_apply_template` | the gate founds rules (`rule_template`); founding is `apply-template`, never a consent |
| `self_consent` | the same human cannot give both consents |
| `use_withdraw_rule`, `not_proposer` | the proposer withdraws instead of rejecting; only the proposer withdraws |
| `role_unstaffed` | the deciding role has no active member on that day |
| `not_a_participant` | a founder is not an active participant |
| `governance_missing` | there is no `.bcos/CELL-GOVERNANCE.yaml`; a missing file is not read as "nothing decided yet" |
| `schema_not_0_2`, `governance_format`, `template_missing` | the role table is older, cannot be rewritten safely, the template is missing |
| `invalid_date` | the date is malformed, lies after today, or lies before the gate was created or first consented to; or the gate has no `created` date |

`scripts/fixtures/rule-transitions.json` holds one case per success and per
refusal: the Cell before (participants, role table text, gate files), the
command with actor and fixed date, and the expected exit, reason code, exact
role table bytes and decisive gate frontmatter afterwards. The table is
complete in itself; `scripts/test-cell-roles.py` runs it against
`scripts/cell-roles.py`, and any other implementation of these transitions
runs the same file.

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
- Every decided gate names an entitled `decided_by` (and, when accepted, a
  second decider for four-eyes classes), and its `decided_at` lies neither
  before its `created` nor after today (a decided gate without `created` is
  a warning: older gates may lack it); an open gate routes to the class's
  current owner.
- Every accepted rule-change gate carries two different humans entitled for
  `people_impacting` on `decided_at`, and `decided_by` is its
  `first_consent_by`.
- A founding gate names `duo` or `solo`; a `solo` founding was decided by
  the one person on the team (see "Founding templates"). A founding that
  does not hold founds nothing.
- `four_eyes_classes` equals what the accepted founding template and the
  accepted rule changes say, replayed in order of decision: a class whose
  last accepted rule says joint must be listed, one whose last says alone
  must not be. A line edited by hand without a gate fails.
- After a founding, `decision_owner_roles` equals what the founding and the
  later accepted `people_impacting` gates with `owner_change_class` /
  `owner_change_to` say (see "Who decides a class after the founding").
- `TEAM-PROFILE.md` has `ownership_source`, no second copy, no mirror drift.
