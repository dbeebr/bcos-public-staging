---
bcos_type: doc
kind: getting_started
surface: project
id: README
title: "BCOS Teamcell Lite v0.4"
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
version: "BCOS Teamcell Lite v0.4 - release candidate"
---

# BCOS Teamcell Lite v0.4

Version marker: **BCOS Teamcell Lite v0.4 — release candidate**

This repository is a small private Git workspace for a small team (two
people are enough) with a clear inbox, executable work files, human gates,
history, and playbooks. Humans and AI agents work in it under the same
contract: Git is the source of truth, and completion needs evidence.

v0.4 makes the contract, templates, validator and start command agree:
canonical types and `agent_capability_class` values, `work/TASK-*.md` work
items, an honest-completion check (`scripts/validate-completion.py`, whose
`--ready` mode is the format check a task passes before execution), and an
exact-identity validator baseline (`playbooks/VALIDATOR-BASELINE.playbook.md`).
v0.3 introduced role-based ownership and the three-tier governance profile
in `.bcos/CELL-GOVERNANCE.yaml.template`. Team roles (schema 0.2) let a team
run a Cell without a global approver: several members per role, a team
mandate for routine work, four eyes only where configured, and decisions
that name the real person. Cells with the earlier one-person-per-role
configuration stay valid and upgrade with `python3 scripts/cell-roles.py upgrade`.
Run state (rc.11) answers "what came back from the runs" from Git:
`python3 scripts/run-state.py` reads main, the task branches and pull requests
and says per work item whether its result is planned, on a branch, integrated
or stale, with ref and SHA; ChatGPT and other connector apps read the same facts
from `reports/state/RUN-STATE.md` (`playbooks/RUN-STATE.playbook.md`).

## Packages

| Package | Installed | Adds |
|---|---|---|
| `teamcell-lite-baseline` | always | everything in this README's surfaces, scripts and templates |
| `teamcell-plus-profile` | only when selected | `ONBOARDING.md`, `docs/CONTRACTS-V1.md`, `scripts/post-cell-update.sh`, `scripts/morning-pulse.sh`, `scripts/validate-cell-plus.sh`, `history/learning-candidates/` |
| `team-capability-pack` | only when selected (selects Plus too) | `apps/team-capability-pack/` with three bounded skills and `playbooks/onboarding/SKILL-PLAYGROUND.html` |

`packages/PACKAGES.yaml` is the machine-readable package contract. The
installation receipt (`.installation/TEAMCELL-INSTALLATION-RECEIPT.yaml`)
records which packages this Cell actually received.

## Start here

1. Run `./scripts/start-cell.sh` — it verifies identity and Git state,
   validates the Cell and prints the current active work item and next
   action (and refreshes `playbooks/onboarding/START-HERE.html`).
2. Read `PROJECT.md`, then `AGENTS.md` (agents follow its Start Protocol: the
   Cell entry in `.bcos/CELL-PROFILE.yaml`, the work item, then the matching
   procedures from the Procedure Index in `CONTEXT_INDEX.md`).
3. Replace the fictional example team in `TEAM-PROFILE.md` with your own.
4. Keep who decides what once, in `.bcos/CELL-GOVERNANCE.yaml`: a
   governance profile (`quick_build | operating_team | compliance_safety`),
   roles with any number of members, `team` for the team mandate, and
   `unresolved` where nobody is chosen yet. The installer writes that file;
   without the installer, copy it from `.bcos/CELL-GOVERNANCE.yaml.template`.
   `python3 scripts/cell-roles.py show` lists who may decide each class.
   A small team can run on the simplest rule instead: every decision is taken
   alone or jointly (`python3 scripts/cell-roles.py rules`; founding rules
   with `apply-template duo|solo`, changes with `propose-rule` and a second
   person's `approve-rule`).
5. Add raw input to `inbox/INBOX.md`.
6. Give your agent its first work order, or create it as
   `work/TASK-YYYYMMDD-NNN-<slug>.md` from `work/TEMPLATE.task.md`. It is
   executable once `python3 scripts/validate-completion.py --ready <path>`
   reports READY; facts, IDs or approvals nobody has yet stay `OPEN: ...`.

<!-- teamcell:when-your-agent-asks:start -->
### When does my agent ask?

Your first work order can go straight to your agent. It asks only where a
decision is really open:

| Situation | What the agent does |
|---|---|
| The work is commissioned and inside the team mandate | Under `quick_build` it builds, checks, commits, merges and delivers into an approved target (`delivery_targets`). No second yes for the merge or the regular deploy. |
| The work has a new effect the profile gates (new audience, budget, access, deletion ...) | A matching earlier decision still holds. Otherwise any active member of the role named for that class decides alone; two people only where `four_eyes_classes` says so. |
| That role is empty or `unresolved` | Only this one action waits. The agent names the missing role and carries on with the rest. Nothing is escalated to a repo owner, founder, lead or requester. |

When it does ask, it says what changes and what follows from it, in plain
words; for a tool or GitHub permission dialog it names the concrete action
and the target. It reads what the repository already answers, writes the
documentation itself and reuses a commission across hand-offs.

Example: Mira asks her agent to reorder the cards on the team display and to
show the team's latest decision there. The agent delivers to the existing
`team-display` target and reports the commit, without a further question. A
public link for guests would be a new audience: the agent names it, and an
active member of the `external_visibility` role decides.

Who decides what is kept once, in `.bcos/CELL-GOVERNANCE.yaml`; show it with
`python3 scripts/cell-roles.py show`.
<!-- teamcell:when-your-agent-asks:end -->

7. Run `./scripts/validate-cell.sh` before every completion claim.

## For Agents: Route Before Writing

Before creating a new file, decide which Teamcell Lite surface owns the work.
Use `CONTEXT_INDEX.md`, `AGENTS.md`, and `playbooks/AGENT-ROUTING.playbook.md`
as the routing layer.

- Raw unprocessed input goes to `inbox/INBOX.md`.
- Executable work goes to `work/`.
- Human decisions go to `human-gates/`.
- Durable evidence, reviews, reports, and accepted decisions go to `history/`.
- Reusable procedures go to `playbooks/`.

Domain knowledge concepts start as work items. For example, a brand brain must
first be captured in `work/`; its later surface requires the decision owner's
human gate before implementation. An actively queried domain capability is
promoted to `apps/<app-id>/`; passive proven patterns are distilled to
`library/`. See `docs/EXPANSION-PROFILE.md` for the optional expansion
surfaces.

Readiness is proof-based. A local install is not team-ready. Team-ready
requires first-use proof, hosted repository proof, and a multi-committer
two-person proof.

Named people in this template's worked example (Team Lead, Contributor) are
clearly fictional, not real people's names, and not defaults — replace them
via `TEAM-PROFILE.md` when creating your own cell. A role without members or
an unresolved decision class is the correct state until a real person is
chosen; never invent a name.

## License

This package (scripts, schemas, configuration, adapters, skills, playbooks
and their operative templates) is released under the MIT License — see
`LICENSE` in this directory. It ships with the baseline package (source root
`.`) into every installed Cell, so `LICENSE` is present at the root of each
Cell created from this template. The optional `teamcell-plus-profile` and
`team-capability-pack` packages are additive overlays on a Cell that already
carries this baseline `LICENSE` and are covered by it (see
`profiles/plus/README.md`).
