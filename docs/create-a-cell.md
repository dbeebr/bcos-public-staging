# Create an Active Cell

This is the first-hour operational path: from cloning this starter to a
working Cell that a human and an agent can operate together. The concepts
behind each step live in `core-model.md`, `cell-story.md`, and
`why-these-surfaces.md`; this page is only about doing.

## 0. Decide what the Cell is for

One sentence. If you cannot write it, you do not need a Cell yet. Example:
"Run the shared work of our two-person events team and maintain our domain
knowledge."

## 1. Create the repository

A Cell is a Git repository. Private by default — publishing anything is a
separate, gated decision (`public-private-boundary.md`).

## Install path: a ready Teamcell Lite Cell

The fastest way to a working Cell is the Teamcell Lite kit in
`distribution/teamcell-lite/`. It ships the core tier, a validator, a daily
start command and optional packages, and it installs from a plain clone of
this repository — no account, token or private repository needed.

**Requirements:** Git with your name and e-mail configured
(`git config --global user.name ...` / `user.email ...`), Python 3 with
PyYAML (`python3 -m pip install --user pyyaml`), a POSIX shell. The GitHub CLI
is not needed; cloning this public repository and installing locally require
no GitHub account or token. External AI services may require their own
accounts or credentials if you paste the generated project instructions into them.
This release candidate was tested on macOS only (Python 3.12
with PyYAML 6; the Cell-side instruction renderer and validators also with
the macOS system Python 3.9 without PyYAML). Linux and WSL on Windows are
expected to behave the same but were not run for this release.

Run these commands exactly as written; only change the value of `MY_ID`:

<!-- quickstart:start -->
```sh
# Your stable participant id: lowercase letters, digits and hyphens.
MY_ID='your-name'

git clone https://github.com/dbeebr/bcos-public-staging.git bcos
cd bcos

# 1. Preview: writes nothing. --cell-name is the name your generated project
#    instructions carry. Optional packages: add
#    --optional-package teamcell-plus-profile, or
#    --optional-package team-capability-pack (selects Plus too).
python3 scripts/teamcell-install-preview.py ../my-cell --mode new_from_template \
  --cell-name "My Cell"

# 2. Read the preview (source, kit integrity, packages, generated files,
#    governance), then confirm exactly that target: the same command plus --confirm.
python3 scripts/teamcell-install-preview.py ../my-cell --mode new_from_template \
  --cell-name "My Cell" --confirm --confirmed-by "human:$MY_ID"

# 3. Write the durable installation receipt.
python3 scripts/generate-teamcell-installation-receipt.py ../my-cell

# 4. Commit the installed Cell, then start it.
cd ../my-cell
git add -A
git commit -m "Install Teamcell Lite"
./scripts/start-cell.sh
```
<!-- quickstart:end -->

The confirmed install has already generated your Cell's project instructions
(part of step 2, listed in the preview, recorded in the receipt). Open
`instructions/PROJECT-INSTRUCTIONS.md` and copy its fenced block into your
ChatGPT, Claude, Copilot or Gemini project; `instructions/APP-INSTRUCTIONS-<app>.md`
says where to paste it. The text is rendered from the Cell's one shared
instruction core with your Cell name, repository, governance profile, bound
human and the procedures actually installed, and is checked against the
ChatGPT size limit. Facts nobody has decided yet — the Cell's purpose, a role
without a bound human — stay marked open; nothing is guessed. Generated is not
activated: pasting the block into an app is your step and is only ever
self-reported. To change the apps or add personal preferences later, run
`python3 scripts/personalize-cell.py --surface <app> --fact tone=direct` inside
the Cell (it reports a conflict instead of overwriting a hand-edited generated
file). `scripts/personalize-team-cell.sh` remains as the interactive
alternative for Cells that predate this step; it stops on a Cell the installer
already personalized.

Then replace the fictional example team in `TEAM-PROFILE.md`, set who
decides what once in `.bcos/CELL-GOVERNANCE.yaml` (see "Team roles" below),
and give your agent its first work order or create it as `work/TASK-YYYYMMDD-NNN-<slug>.md` from
`work/TEMPLATE.task.md`. It is executable once
`python3 scripts/validate-completion.py --ready <path>` reports READY; what
nobody knows yet stays marked `OPEN: ...` instead of being guessed.

What each step guarantees:

- The preview never writes. A non-empty target, an unknown package or an
  ambiguous request is refused before anything is created.
- The preview shows `kit_integrity`: `verified` when the kit matches
  `distribution/teamcell-lite/SOURCE-MANIFEST.json`, otherwise the receipt
  records the version as `+local-modifications`.
- The receipt records source commit, version, packages and every installed
  file — including the generated project instructions, which it also declares
  as required outputs; it refuses when packages and files disagree with the tree.
- The confirmed install generates the project instructions itself. The preview
  lists every generated file; an install whose personalization fails, or whose
  generated files are missing or fail the Cell's own check, is not reported as
  installed, and `scripts/validate-cell.sh` fails later if a required generated
  file is removed.
- This distribution installs new Cells only (`new_from_template`). It
  refuses `hydrate_existing_repo` (known defect in this release: its
  post-install closeout fails after files were written) and
  `clone_existing_cell` (not validated) before anything is previewed or
  written; see `teamcell-install-semantics.md`.
- Running `scripts/bootstrap-team-cell.sh` directly is not a supported entry
  point — it skips preview, confirmation, governance file and receipt.

### Team roles: who decides, without a global owner

`.bcos/CELL-GOVERNANCE.yaml` is the one place a Cell keeps its roles
(schema 0.2). Per decision class it names a role (any active member decides
alone), `team` (any participant: the team mandate, typical for routine
work) or `unresolved` (nobody yet — only that action waits; nothing is
escalated to a repo owner, founder, lead or requester). Two people are needed
only for classes listed in `four_eyes_classes`. A team can set this at install
time, for example:

```sh
python3 scripts/teamcell-install-preview.py ../team-cell --mode new_from_template \
  --cell-name "Team Cell" --governance-profile quick_build --governance-selected-by "human:$MY_ID" \
  --owner-role routine_work=team --owner-role people_impacting=team --owner-role external_visibility=frontend \
  --role-member "frontend=human:$MY_ID:Me" --role-member "frontend=human:colleague:Colleague" \
  --delivery-target "team-display|main -> existing team display deploy|our team"
```

The preview lists all ten decision classes with their gate and who may
decide. Inside the Cell, `python3 scripts/cell-roles.py show` prints the same,
`can-decide <class> <human>` answers one case, and `add-member` /
`end-member` change staffing (a `people_impacting` decision by another
entitled person; nobody adds themselves; an ended membership keeps earlier
decisions attributable). Decided gates name `decided_by` (the human) and
`acting_agent_id` (the agent), checked by `./scripts/validate-cell.sh`.
`AGENTS.md`, the README, the generated project instructions and (Plus)
`ONBOARDING.md` carry the same "When does my agent ask?" answer.

A small team can use the simplest shape of these rules instead: every
decision is taken alone (one team member) or jointly (two different team
members agree). Choose it when you create the Cell: add
`--governance-template duo` (two or more people; the first two
`--participant` humans found the rules) or `--governance-template solo`
(exactly one person) to the preview, read which topics are decided alone and
which jointly, then confirm with `--confirm --confirmed-by "human:$MY_ID"`
as one of the founders. The choice is always explicit; without the flag the
install is unchanged. Not possible yet: when someone leaves a duo Cell, the
remaining person cannot switch it back to solo; that case is still open.

```sh
python3 scripts/teamcell-install-preview.py ../duo-cell --mode new_from_template \
  --cell-name "Duo Cell" --participant "human:$MY_ID:Me" --participant "human:colleague:Colleague" \
  --governance-template duo
```

Inside the Cell, `python3 scripts/cell-roles.py rules` shows who decides,
what waits for whom and the history of the rules. An existing Cell founds
such rules with `apply-template duo` (two to about four people) or
`apply-template solo` (one person) from `templates/governance/`, preview
first, confirmed by the Cell's own people. A rule changes only through a proposal
(`propose-rule`) and a second person's `approve-rule`; `reject-rule` and
`withdraw-rule` close a proposal. Every step is a gate file under
`human-gates/`, and an agent never casts a vote. In a team, decisions about
the team and its rules (`people_impacting`) always need two people; in a
one-person Cell nothing is joint until a second person joins.

### Upgrade an existing Cell

Cells installed from an earlier release keep working; their one-owner
configuration stays valid. To bring one to this release, from a clone of
this repository:

```sh
python3 scripts/teamcell-cell-upgrade.py ../my-cell            # preview, writes nothing
python3 scripts/teamcell-cell-upgrade.py ../my-cell --confirm --confirmed-by "human:$MY_ID"
```

The Cell must have a clean working tree. The upgrade replaces only kit files
the Cell still carries unchanged from an earlier release
(`distribution/teamcell-lite/KIT-FILE-HISTORY.json`), keeps files your team
changed and lists them, adds the shared answer block, migrates the roles to
schema 0.2 without granting any additional right (a bound owner keeps exactly
their classes; unresolved stays unresolved; contradicting old copies become
unresolved), re-renders the generated instructions, writes
`.installation/TEAMCELL-UPGRADE-<UTC>.yaml` and runs the Cell's validator. It
commits nothing: review `git diff` in the Cell and commit it there. The
preview ends with a digest; confirm exactly that preview with
`--confirm --confirmed-by "human:$MY_ID" --preview-digest <digest>`. The
digest covers every file the upgrade writes. The upgrade never applies a
governance template: classes that are unresolved stay unresolved, and the
preview names the light shape only where the Cell's own people could take it.

### What came back from the runs

When several agents work on task branches in parallel, ask the Cell instead
of collecting chat reports: `python3 scripts/run-state.py --fetch` lists each
work item as planned, in progress, result on a branch, integrated or stale,
with ref and SHA, sibling conflicts, open gates and whether integration waits
for a mandate. A result that is done on its branch is not yet on main. After
integrating, `python3 scripts/run-state.py --fetch --write` refreshes
`reports/state/RUN-STATE.md`, which ChatGPT or another connector app reads
with the same facts (`playbooks/RUN-STATE.playbook.md` in the Cell).
`python3 scripts/run-state.py --check --fetch` tells you whether that
snapshot still matches the refs: it exits 1 with a reason when a watched file
on main changed or was renamed, a task branch moved or a new task branch
appeared, and it never calls a snapshot current that it could not verify.

The rest of this page describes the manual path: building the same core tier
by hand, which is also how to understand what the kit contains.

## 2. Lay down the core tier

Every Cell starts with five files and six folders:

```text
README.md          ← what this Cell is, in one screen
PROJECT.md         ← purpose, scope, trust model, data policy
AGENTS.md          ← how agents must operate here
CONTEXT_INDEX.md   ← what to read first, what to skip
TEAM.md            ← who participates, who decides
inbox/     work/     human-gates/     history/     playbooks/     scripts/
```

Install the Teamcell Lite kit (above), copy the templates from `templates/`
in this starter, or copy the whole `examples/setbrain-cell/` and replace its
fictional content. Put artifact
templates *in-surface* (`work/TEMPLATE.task.md`,
`human-gates/TEMPLATE.human-gate.md`) — that is where agents look.

Do not create more folders yet. Surfaces are added when they earn their place,
not upfront.

## 3. Write the three contracts

1. **`CONTEXT_INDEX.md`** — entry points, load-when rules, do-not-load rules.
   This is the routing layer; agents read it before anything else.
2. **`AGENTS.md`** — start protocol (confirm repo → `git status` → read
   PROJECT + CONTEXT_INDEX → read the assigned work item → load only what the
   task needs), routing table, and the completion contract. Keep it short;
   route details to playbooks.
3. **`TEAM.md`** — participants with stable IDs (`human:<name>`), exactly one
   decision owner. Agents act `on_behalf_of_human_id` — accountability always
   traces to a human.

## 4. Run the first loop

1. Append the first raw request to `inbox/INBOX.md`.
2. Create `work/TASK-YYYYMMDD-001-<slug>.md` from the template: goal, inputs,
   allowed/forbidden actions, deliverables, validation, Definition of Done.
3. If the task touches anything sensitive (publishing, spending, deleting,
   external commitments), create a human gate first and wait for the decision
   owner.
4. Execute. Commit.
5. Append the **Completion Record** to the task file: `status: done`, who
   completed it, changed files, validation results, commit SHA. Work without a
   Completion Record is not done — this is the single most important habit in
   BCOS.

## 5. Add surfaces when they earn their place

| Add | When |
|---|---|
| `decisions/` | resolved choices need to be findable apart from gates |
| `reports/` | analysis starts accumulating |
| `proofs/` | completion claims need standalone, auditable evidence |
| `handoffs/` | work crosses sessions, people, or agents |
| `library/` | a pattern has proven itself and will be reused |
| `apps/<app-id>/` | a domain knowledge area becomes an actively queried capability |

The `apps/` rule: **active capability → `apps/<app-id>/`; passive proven
pattern → `library/`.** An app package gets its own `README.md`,
`CONTEXT_INDEX.md`, `knowledge/`, `prompts/`, and its own proof loop. See
`examples/setbrain-cell/` for the full worked shape, including the promotion
decision record.

## 6. How agents start (the short version)

An agent entering a well-formed Cell needs no briefing:

```text
read the Cell entry (AGENTS.md → PROJECT.md → CONTEXT_INDEX.md)
→ read the assigned task → run its format check (validate-completion.py
--ready; stop on open items) → check the Procedure Index, load matching
procedures in full → do only what the task allows → append the Completion
Record (with the procedures actually applied) → commit
```

If your agent needs more than that to be safe, the fix is a better task file
or a better routing rule — not a longer chat prompt.

## 7. Prove, hand off, complete

- **Proof** closes a claim: strong enough that nobody has to take
  `status: done` on faith.
- **Handoff** carries continuation: where things stand, what is next, what to
  watch out for, anchored to a commit SHA and a Completion Record.
- **Completion** is a committed Completion Record plus verified push — never
  prose in a chat window.

The worked chain in `examples/setbrain-cell/README.md` shows all three in
eight files.
