# Teamcell Install Semantics

Defines the Teamcell installation modes, how a target state narrows the
candidate modes, what each mode may and may not do, and the mandatory
preview-before-mutation contract every install satisfies.

## Supported installation flow

```text
1. Preview            scripts/teamcell-install-preview.py <target> [options]      (no writes)
2. Human confirmation the human reviews the preview and explicitly agrees
3. Confirmed install  ... same command ... --confirm --confirmed-by human:<id>
                      (includes the mandatory personalization step: the new Cell's own
                       scripts/personalize-cell.py generates instructions/ and fills the
                       install-time slots; the preview listed every file it writes)
4. Receipt            scripts/generate-teamcell-installation-receipt.py <target>
5. Daily start        cd <target> && ./scripts/start-cell.sh
```

`scripts/bootstrap-team-cell.sh` is the low-level copy primitive the installer
calls. Running it directly is not a supported user entry point: it skips the
preview, confirmation, governance file and receipt.

## Modes and release status

| Mode | Release status |
|---|---|
| `new_from_template` | Validated in this public release. |
| `hydrate_existing_repo` | Refused by this public distribution before any preview or write: it has a known defect in this release: its post-install closeout fails (exit 7) after files were written. |
| `clone_existing_cell` | Refused by this public distribution before any preview or write: not validated in this release. |

The refusal is data-driven: a distribution checkout accepts only the modes
listed under `validated_install_modes` in
`distribution/teamcell-lite/SOURCE-MANIFEST.json`. The contracts below still
describe all three modes, because a later release may validate them.

### `new_from_template`

Creates a new Cell from the vendored template kit
(`distribution/teamcell-lite/bootstrap-kit/`), plus any selected optional
packages (`schemas/teamcell-package-manifest.schema.md`).

- **Target precondition (hard):** does not exist, is empty, or contains only
  a bare `.git`. A populated target disqualifies this mode — the installer
  refuses, even when `--mode new_from_template` is given explicitly.
- **Permitted:** full scaffold write of the kit's baseline and selected
  packages, plus `.bcos/CELL-GOVERNANCE.yaml`.
- **Forbidden:** writing into a non-empty target, and falling back to another
  mode when the precondition fails.

### `hydrate_existing_repo` (refused in this public release)

Adds Teamcell scaffolding into an existing, populated repository without
disturbing its content.

- **Target precondition:** an existing repository the human explicitly named
  as the hydration target.
- **Permitted:** create files that do not already exist.
- **Forbidden:** overwriting, deleting or silently merging into existing
  files. Collisions are listed in the preview and left untouched unless the
  human makes an explicit per-file decision (`--include-existing <path>`).
- Never inferred from "target is non-empty" alone.

### `clone_existing_cell` (refused in this public release)

Creates a new Cell from another concrete, already-installed Cell.

- **Source:** an existing Cell (`--clone-source <owner/repo|path>`), resolved
  to an explicit commit SHA. It must be reachable.
- **Target precondition:** empty or populated; the source dictates behavior.
- **Permitted:** full copy, or a human-selected subset (`--clone-paths`).
- **Forbidden:** recording the source Cell as if it were the template. The
  receipt keeps the template-kit provenance in `source` and the source Cell in
  `source.clone_source`.

## Decision criteria

| Signal | `new_from_template` | `hydrate_existing_repo` | `clone_existing_cell` |
|---|---|---|---|
| Target has content beyond a bare `.git`? | No — disqualifying | Yes — defining signal, with explicit selection | Either |
| Source is the template kit? | Yes | Yes | No |
| Source is an existing Cell? | No | No | Yes — defining signal |
| May be inferred automatically? | Emptiness only fails to disqualify; it never confirms | Never | Never — requires an explicit source Cell |

No mode is auto-selected from target emptiness alone. Narrowing to one
candidate yields a *default shown in the preview*, not permission to skip
confirmation.

## Ambiguous instructions

A loose instruction (e.g. `--instruction "install Teamcell Lite"`) never
resolves directly to a mode, source or target.

1. Determine which modes are possible from the target state and explicit
   parameters.
2. Exactly one candidate: render the full preview and still require
   confirmation.
3. More than one candidate: refuse, list every candidate, and require
   disambiguation (`--mode` or `--clone-source`). `--confirm` is never honored
   while a request is ambiguous.
4. No candidate: refuse with an actionable message naming the failed
   precondition. Never fall through to a best guess.

## Mandatory preview contract

Before anything is created, changed or deleted, every install displays:

- source repository, authoritative commit SHA and version label;
- target path and repository;
- installation mode, named explicitly;
- the governance profile to be recorded — including `legacy_unresolved: true`
  when none is selected (the line is never omitted);
- owner and role configuration, including every class left `unresolved`;
- every package to be installed, with its own source commit;
- the personalization that will run — Cell name and how it was resolved,
  repository, app surfaces, every generated file, the slots filled in place and
  the facts that stay unresolved — or the explicit statement that it does not
  run in this mode;
- the exact files to be created or changed (for hydration, the real delta
  against the target, plus collisions);
- the rollback path available afterwards.

**No mutation without a distinct confirmation.** The installer refuses to
write without `--confirm`, and refuses `--confirm` without `--confirmed-by
human:<id>|agent:<id>`. An agent may confirm only on explicit human
instruction for that specific install. Showing the preview and proceeding
without a separate confirmation is non-compliant.

After confirmation, the installer writes an install manifest from which the
receipt is generated (`schemas/teamcell-installation-receipt.schema.md`). The
receipt must not record anything the preview did not show, and the preview
must not promise anything the receipt fails to record.

## Ownership and governance across modes

- `new_from_template`: ownership starts fully unresolved unless the human
  supplies values in the preview step: `--owner-role CLASS=ROLE|team`,
  `--role-member ROLE=HUMAN_ID[:DISPLAY]` (repeatable, several members per
  role; `--bind-role` is the earlier spelling), `--participant`,
  `--four-eyes CLASS`, `--delivery-target ID|RELEASE_PATH|AUDIENCE` and the
  optional `--cell-owner-role`. The file is written in schema 0.2 (team
  roles); the preview resolves all ten decision classes. Founding members and
  targets are recorded as `assigned_via: installation` by the confirming
  human — an agent alone cannot found them. A profile is recorded only with
  `--governance-profile` plus `--governance-selected-by`; otherwise
  `legacy_unresolved: true`. The template ships no named owner.
- `hydrate_existing_repo`: existing governance/ownership state is never
  overwritten; if none exists, it starts unresolved.
- `clone_existing_cell`: the source Cell's `TEAM-PROFILE.md` and
  `.bcos/CELL-GOVERNANCE.yaml` do not automatically apply. They are reset to
  unresolved unless the human explicitly opts to carry them over
  (`--carry-over-governance`).

## Upgrading an existing Cell

An existing Cell is never re-installed. `scripts/teamcell-cell-upgrade.py
<cell>` previews (exit 2, writes nothing); `--confirm --confirmed-by <id>`
replaces only kit files the Cell carries unchanged from an earlier release
(`distribution/teamcell-lite/KIT-FILE-HISTORY.json`), keeps team-changed files
and lists them, writes the shared "When does my agent ask?" block, migrates
ownership from schema 0.1 to 0.2 without granting any additional right,
re-renders the generated instructions, writes
`.installation/TEAMCELL-UPGRADE-<UTC>.yaml` and runs the Cell's validator.
It refuses a Cell with uncommitted changes and commits nothing. Exit codes:
0 upgraded, 1 upgraded but the Cell's validator fails, 2 preview, 3 refused,
64 usage.

Since release candidate 11 the upgrade preview carries the mandatory preview
items for this mode (`in_place_upgrade`): source repository and commit, kit
version, target path and HEAD, governance profile and the full role table
(also when the ownership schema stays 0.2), packages from the installation
receipt, every file and section it adds or replaces, the refreshed Procedure
Index and the rollback path. It ends with a preview digest;
`--confirm --preview-digest <digest>` refuses when the plan no longer renders
exactly that preview, and the upgrade record states whether the digest was
pinned. Kit-owned sections inside a team file (`PROJECT.md` "Decision
Authority", "Governance Profile") are replaced only when they equal an earlier
kit version of that section; a team-changed section that still derives
authority from `TEAM-PROFILE.md` is kept and listed for review, and the Cell's
validator warns about it. Procedure files a Cell lacks
(`playbooks/*.playbook.md`) are added and the Procedure Index is refreshed.

Since release candidate 12 the preview names its source from the
distribution itself (`distribution/teamcell-lite/SOURCE-MANIFEST.json`:
version label and upstream commits); a checkout without that manifest must
pass `--source-label`, and a different source gives a different digest. The
digest covers every path the upgrade writes, including the refreshed
Procedure Index and regenerated instructions. The upgrade never applies a
governance template: unresolved classes stay unresolved, and the preview
mentions the light shape only where the Cell's own people could found it with
`scripts/cell-roles.py apply-template`.

A new Cell can be founded on the light shape of the team rules (every
decision alone or jointly) at install time: `--governance-template duo` (two
or more people; the first two `--participant` humans are the founders) or
`--governance-template solo` (exactly one person), with `new_from_template`
only. The preview names the template, the topics decided alone and jointly,
the founders and the founding gate; the confirmed install founds the Cell
through the kit's own `cell-roles.py apply-template`, and the receipt records
the template. `--confirmed-by` must be one of the founders, never an agent.
The choice is always explicit: it is never inferred from `--instruction`, it
cannot be combined with `--owner-role`, `--role-member`, `--bind-role`,
`--four-eyes` or `--cell-owner-role`, and without the flag the install is
unchanged. Not supported yet: switching a duo Cell back to solo after someone
leaves.

## Preflight

After confirmation and before mutation, `scripts/teamcell-install-preflight.sh`
checks: Git availability, Python 3 with PyYAML, target state, and read access
to every declared source. The GitHub CLI (installed and authenticated) is
required only when a declared source or package is a remote `owner/repo`;
installing from a clone of this distribution needs no GitHub login. VS Code
is reported as optional — any editor works. Each failed check exits non-zero
with actionable repair text, never a stack trace. The installer also refuses
up front, with a repair hint and exit code 5, when PyYAML is missing. A manual fallback (`--manual`) prints the
equivalent checklist for environments that cannot run a check live; the check
is still reported, never silently skipped.

## Closeout

After a confirmed mutation the installer runs the Cell's
`scripts/validate-cell.sh`, a non-interactive `scripts/start-cell.sh` smoke
test, a whitespace check, and a reconciliation that every working-tree path is
accounted for by the install. Results are written to
`.installation/INSTALL-CLOSEOUT-PROOF.md`. On failure the Cell is preserved,
not deleted.

## Installer exit codes

| Code | Meaning |
|---|---|
| 0 | Installed and closeout passed |
| 2 | Preview only — not confirmed |
| 3 | Ambiguous request refused |
| 4 | Refused — no valid candidate or failed precondition |
| 5 | Preflight failed |
| 6 | Mutation failed (target may be partially written) |
| 7 | Closeout failed (Cell preserved) |
| 64 | Usage error (e.g. `--confirm` without `--confirmed-by`) |
