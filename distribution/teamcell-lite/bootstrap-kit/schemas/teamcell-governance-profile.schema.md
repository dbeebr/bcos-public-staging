---
bcos_type: schema
id: TEAMCELL-KIT-SCHEMA-GOVERNANCE-PROFILE
title: "Teamcell Governance Profile Schema (kit copy)"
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

# Schema — Teamcell Governance Profile

> Kit-local copy, shipped so `docs/teamcell-gate-matrix.md`,
> `.bcos/CELL-GOVERNANCE.yaml.template` and `TEAM-PROFILE.md`'s own in-kit
> references resolve inside an installed Cell. Source of truth for edits is
> the public distribution's schemas/teamcell-governance-profile.schema.md —
> update there first, then re-sync here.

Defines `.bcos/CELL-GOVERNANCE.yaml`: the per-Cell, machine-readable record of
which governance profile the Cell has selected, its ownership configuration,
and who selected it and when. Values shown as examples are not defaults.

## File location and format

`.bcos/CELL-GOVERNANCE.yaml` at the Cell root. Plain YAML (not Markdown with
frontmatter) so shell or Python validators can parse it directly.

The template kit ships `.bcos/CELL-GOVERNANCE.yaml.template` with every field
unresolved. The installer writes `.bcos/CELL-GOVERNANCE.yaml` only if the
target does not already have one. Until the real file exists, its absence is a
valid pre-configuration state — never an error, and never licence to assume a
profile.

## Object shape (schema 0.2)

```yaml
schema_version: "0.2"

governance_profile: quick_build | operating_team | compliance_safety | null
legacy_unresolved: true | false

cell_owner_role: <role-slug> | null       # optional default role; null = no global owner
decision_owner_roles:                      # all ten classes: <role-slug> | team | unresolved
  routine_work: team
  # ... remaining nine classes ...
roles:                                     # the one place role staffing is kept
  <role-slug>:
    members:
      - human_id: human:<id>
        display_name: <name>
        since: <YYYY-MM-DD>
        until: <YYYY-MM-DD> | null
        assigned_by: human:<id>
        assigned_via: installation | migration | human-gates/<file>.md
four_eyes_classes: []                      # classes that need two different people
delivery_targets: []                       # approved release targets (see ownership schema)

selected_at: <YYYY-MM-DD> | null
selected_by: human:<id> | agent:<id> | null

profile_recommendation:                    # optional; may be null
  recommended_profile: quick_build | operating_team | compliance_safety | null
  status: recommended_pending_confirmation | confirmed | overridden | null
  rationale: <string> | null
  recorded_at: <YYYY-MM-DD> | null
  recorded_by: human:<id> | agent:<id> | null
  confirming_gate: <repo-relative path to human-gates/*.md> | null

upgraded_from:                             # set by scripts/cell-roles.py upgrade, else null
  schema_version: "0.1"
  at: <YYYY-MM-DD>
  by: human:<id> | agent:<id>
  notes: [<conflicts resolved to unresolved/empty>]
```

Schema 0.1 (still valid until upgraded) had `role_bindings` (one human per
role) instead of `roles`, no `team` value, no `four_eyes_classes`,
`delivery_targets` or `upgraded_from`, and kept the ownership block also in
`TEAM-PROFILE.md`.

## Fields

| Field | Required | Rule |
|---|---|---|
| `schema_version` | yes | `"0.2"` for team roles; `"0.1"` for an unchanged earlier Cell. |
| `governance_profile` | yes | One of the three profiles, or `null`. `null` only together with `legacy_unresolved: true`. |
| `legacy_unresolved` | yes | `true` while no profile has been explicitly selected; `false` once a profile, `selected_at` and `selected_by` are set. |
| `cell_owner_role`, `decision_owner_roles`, `roles`, `four_eyes_classes`, `delivery_targets` | yes | Shape and rules in `schemas/teamcell-cell-ownership.schema.md`. Before ownership is configured: `cell_owner_role: null`, every class `unresolved`, `roles: {}`, both lists empty. |
| `selected_at` | when profile set | Date a human explicitly selected the profile; else `null`. |
| `selected_by` | when profile set | Who made the selection; else `null`. `agent:<id>` only when acting on explicit human instruction for this selection. |
| `profile_recommendation` | no | See below. |
| `upgraded_from` | no | Written by the upgrade from schema 0.1; bounds the date of `migration` entries. |

### Profiles

| Profile | Intended use |
|---|---|
| `quick_build` | Early exploration and low-risk work. Commissioned routine work runs end-to-end, including merge and release into an established target (see "Delivery into an established target" in the matrix). |
| `operating_team` | Default recommendation for normal team work. |
| `compliance_safety` | Regulated or high-risk work. |

Which decision classes require a Human Gate under each profile is defined in
`docs/teamcell-gate-matrix.md`; this schema only defines how a profile is
selected.

### `legacy_unresolved` is a valid state

`legacy_unresolved: true` is a first-class, valid, permanent-if-unaddressed
state — not an error that forces an immediate choice. No tool may silently
pick a profile (including `operating_team` "because it is the recommended
default"). A tool may *recommend*; only a recorded human decision sets
`governance_profile` or flips `legacy_unresolved` to `false`.

### `profile_recommendation`

Used when a tool has a basis to recommend a profile for an unresolved Cell
without assigning it.

- `status: recommended_pending_confirmation` — awaiting a human decision.
- `status: confirmed` — a human accepted it. Updating `governance_profile` and
  `legacy_unresolved` is a separate, explicit, human-triggered write, not a
  side effect of setting the status.
- `status: overridden` — a human chose a different profile.
- `confirming_gate` — the Human Gate file tracking the open decision, or
  `null` if none is open yet.

Omit the block (or set it to `null`) for a fresh Cell where a human selects a
profile directly during setup.

## Relationship to the installation receipt

At install time the installer snapshots this file's governance block into the
receipt's `governance` section (`schemas/teamcell-installation-receipt.schema.md`).
The receipt is a point-in-time record; `.bcos/CELL-GOVERNANCE.yaml` remains the
live source of truth and may change later (e.g. a profile is selected) without
a new receipt.

## Validation expectations

Run by `python3 scripts/cell-roles.py check` (called from
`./scripts/validate-cell.sh`) for a schema 0.2 Cell:

- `governance_profile` is one of the three values or `null`.
- `governance_profile` is `null` if and only if `legacy_unresolved: true`.
- If `governance_profile` is non-null, `selected_at` and `selected_by` are
  both non-null.
- The ownership block passes the ownership schema's checks.
- `profile_recommendation.status: confirmed` never coexists with
  `legacy_unresolved: true` and `governance_profile: null`.

## Example (illustrative, not a default)

```yaml
schema_version: "0.2"
governance_profile: quick_build
legacy_unresolved: false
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
  security_change: unresolved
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
four_eyes_classes: []
delivery_targets: []
selected_at: "2026-11-25"
selected_by: human:example-a
profile_recommendation: null
upgraded_from: null
```

A team Cell without a global owner: routine work under the team mandate,
product decisions by any active member of `product`, budget, legal/privacy and
security visibly unresolved (only those actions wait).
