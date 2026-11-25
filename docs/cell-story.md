# The Cell Story

## Why Cells Exist

Work today is scattered. A project lives across chat threads, document editors, issue trackers, code repositories, meeting notes, and agent sessions. Each tool holds a fragment. No single place holds the whole picture.

When a new person joins — or a new AI agent picks up a task — they face the same problem: where do I start? What has been decided? What is still open? What should I not touch?

A Cell is the answer to that problem. It is a bounded operating environment where context, people, agents, tools, and rules come together around a shared stream of work.

## What It Feels Like to Build a Cell

Building a Cell starts simply. You create a Context Index — a short file that says what to read first and what to skip. You write your first task as an executable contract: what to do, what not to do, what counts as done.

At first it feels like overhead. One more file to maintain.

Then you make your first decision and record it. The next time someone asks "why did we do it this way?", the answer is already written. You do not re-litigate. You do not search chat logs. The decision is there, with its rationale, its scope, and who made it.

Then work continues with another human, an AI agent, or you returning several weeks later. The handoff record lets the next participant pick it up without a thirty-minute briefing: it says where things stand, what is done, what is open, and what to watch out for.

That is when the Cell starts working. Not because you followed a process, but because the process started saving you time.

## What a Healthy Cell Looks Like

A Cell that is working well has a few recognizable qualities:

- **New participants can start working quickly.** The Context Index tells them what to read. The active tasks tell them what needs doing. The recorded decisions tell them what has already been settled.
- **Handoffs are smooth.** When work crosses sessions, people, or agents, the handoff record carries enough context to continue without starting over.
- **Decisions stick.** Choices are recorded and referenced, not re-debated from memory.
- **Evidence replaces trust.** Completion claims come with proof. You do not have to take someone's word for it.
- **The boundary is clear.** Everyone knows what is private, what is public, and what requires a Human Gate before acting.

A healthy Cell is not bureaucratic. It has the minimum structure needed for work to survive handoffs and for decisions to stay decided.

## The Cell Journey

### First file

You start with a Context Index. It is short — maybe ten lines. It says: "For this project, start by reading the README and the active task. Do not load the archive by default."

### First task

You write a task. It has a goal, allowed actions, forbidden actions, and a completion standard. It feels formal at first. Then an agent picks it up and executes it correctly on the first try because the contract was clear.

### First decision

Something comes up that could go either way. You pick a direction and record it: what you decided, why, and what it means for future work. The next time this question surfaces, you point to the decision instead of re-arguing.

### First handoff

You finish a session but the work continues. You write a handoff: here is what I did, here is what is still open, here are the risks. The next person — or the next agent — reads the handoff and picks up cleanly.

### First Library entry

After several months of operating, you notice that your task template has evolved. The version you use now is better than the one you started with. You extract it into your Library as a proven pattern. The next Cell you build starts from that template instead of from blank state.

This is where the surfaces start making sense as a system: work happens in `work/`, evidence lands in `history/`, analyses go to `reports/`, and the patterns worth keeping are curated into `library/`. For the reasoning behind each surface — why Library and History are separate, why Reports stays top-level, and why there is no code surface — see `docs/why-these-surfaces.md`.

### Mature Cell

A mature Cell has a growing Library, a history of recorded decisions, a set of proven templates, and a Context Index that routes attention efficiently. New participants can contribute on day one. Agents can execute tasks without ambiguity. The Cell's operating history is an asset, not a liability.

## How Distributed Work Benefits from Cell Boundaries

When humans and AI agents work together across sessions, tools, and time zones, the hardest problem is not capability — it is context.

An agent that can write code but does not know what has been decided will produce work that conflicts with prior choices. A person who joins mid-project but cannot find the current state will duplicate effort or miss constraints.

Cell boundaries solve this by making context explicit and durable:

- The Context Index says what to load.
- Tasks say what to do (and what not to do).
- Decisions say what has been settled.
- Handoffs say where things stand.
- Human Gates say where to pause for judgment.

The boundary is not a wall — it is a routing layer. It tells each participant, human or agent, how to enter the work productively.

## A Concrete Scenario

A small team is building a public documentation standard. They create a Cell.

**Week 1:** They write a Context Index and their first task: "Draft the core model definitions." An AI agent picks up the task, reads the required context, drafts the definitions, and produces a proof record showing the work is complete.

**Week 3:** A question comes up: should the documentation use a specific license? They record a Decision: CC BY 4.0, with the rationale written down. From this point on, no one re-asks the license question.

**Week 5:** The original author steps away. They write a Handoff: the core model is done, the README needs a quickstart section, and there is an open Human Gate on community posture. A new contributor reads the handoff and picks up exactly where the work left off.

**Week 8:** The team realizes their task template has been refined through five iterations. They extract the current version into their Library as a proven pattern. The next project they start uses that template from day one.

**Week 12:** The Cell's Library has three proven templates, two decision patterns, and a playbook for public documentation reviews. A new team member joins and is productive within an hour because the Context Index, the Library, and the recorded decisions give them everything they need.

The Cell did not require a special tool or platform. It required the discipline to write things down in a structure that survives handoffs — and the reward was compounding: each artifact made the next piece of work easier.

## Decision Ownership

Every Human Gate in a Cell names an accountable human decision owner. This is not a formality — it is the mechanism that keeps the Cell honest.

Agents can propose decisions, draft artifacts, run validations, and produce reports. But agents may not approve Human Gates, accept truth on behalf of the Cell, or make sensitive changes without explicit human authorization.

This boundary matters most when work moves fast. An agent that can execute twenty tasks in an afternoon still needs a human to decide whether to publish, change a license, or commit to a public interface. The Human Gate is where speed pauses for judgment.

A healthy Cell makes this authority explicit: who owns each gate, what they are deciding, and what evidence they need before approving. The shipped Teamcell Lite bootstrap kit already encodes this authority directly into the Cell's project configuration — `governance_profile`, `decision_owner_roles` and named roles with any number of members in `.bcos/CELL-GOVERNANCE.yaml`, resolved by the installer at install time — so that every participant, human or agent, knows the rules from the start, and a team needs no single approver.
