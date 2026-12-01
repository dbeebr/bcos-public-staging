#!/usr/bin/env python3
"""Tests for the light shape of scripts/cell-roles.py: alone or joint.

    python3 scripts/test-cell-roles.py

1. Runs every case of scripts/fixtures/rule-transitions.json: the Cell state
   before (role table text, participants, gate files), one command with its
   actor and fixed date, and the expected exit code, reason code, exact bytes
   of .bcos/CELL-GOVERNANCE.yaml afterwards and the decisive gate frontmatter.
   The same table is run by other implementations of these transitions, so it
   names no file outside itself and no "today".
2. Checks what the table cannot say: the `rules` view (waiting for you / for
   others, history newest first, notes for a solo Cell that gained a second
   person and for a joint rule nobody can satisfy), the validator rules for
   rule changes (two different entitled humans, a hand-edited four_eyes_classes
   line), one entitled person being enough to reject, and that the duo
   template equals the documented founding configuration byte for byte.

Every case works in a throwaway directory. Prints PASS:/FAIL: lines and a
SUMMARY; exit 1 on any failure. Standard library only.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True
KIT = Path(__file__).resolve().parents[1]
TOOL = Path(__file__).resolve().with_name("cell-roles.py")
TABLE = Path(__file__).resolve().parent / "fixtures" / "rule-transitions.json"
GOVERNANCE = ".bcos/CELL-GOVERNANCE.yaml"
RESULTS: List[bool] = []

# The founding configuration of a duo as documented for the light shape: the applied template must contain
# exactly these bytes.
DUO_BLOCK = """cell_owner_role: null
decision_owner_roles:
  routine_work: team
  material_scope_change: team
  priority_change: team
  budget_change: team
  customer_promise: team
  legal_privacy: team
  people_impacting: team
  irreversible_action: team
  security_change: team
  external_visibility: team
roles: {}
four_eyes_classes: [budget_change, irreversible_action, legal_privacy, people_impacting]
delivery_targets: []
"""
MIRA = {"human_id": "human:mira", "display_name": "Mira Albers"}
TAREK = {"human_id": "human:tarek", "display_name": "Tarek Yilmaz"}
LENA = {"human_id": "human:lena", "display_name": "Lena Berg"}
# The role table before any founding: the kit's own template (every class unresolved), as a Cell without the
# installer copies it.
UNSET = (KIT / ".bcos" / "CELL-GOVERNANCE.yaml.template").read_text(encoding="utf-8")


def expect(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append(bool(cond))
    print(("PASS: " if cond else "FAIL: ") + name + ("" if cond or not detail else f" ({detail})"))


def team_profile(participants: List[Dict[str, Any]]) -> str:
    rows = ""
    for p in participants:
        rows += f"  - human_id: {p['human_id']}\n    display_name: {p['display_name']}\n    github: null\n    role: member\n"
        if p.get("left_at"):
            rows += f"    left_at: {p['left_at']}\n"
    return ("---\nbcos_type: state\nkind: team_profile\nsurface: project\nid: TEAM-PROFILE\ntitle: \"Team Profile\"\n"
            "status: draft\ncreated: 2026-01-01\ncreated_by: fixture\nagent_model: fixture\n"
            f"ownership_source: {GOVERNANCE}\nparticipants:\n{rows}---\n\n# Team Profile\n")


def new_cell(tmp: Path, name: str, participants: List[Dict[str, Any]], governance: Optional[str] = None,
             gates: Optional[Dict[str, str]] = None) -> Path:
    root = tmp / name
    (root / "human-gates").mkdir(parents=True)
    (root / ".bcos").mkdir()
    (root / "TEAM-PROFILE.md").write_text(team_profile(participants), encoding="utf-8")
    if governance is not None:
        (root / GOVERNANCE).write_text(governance, encoding="utf-8")
    for rel, text in (gates or {}).items():
        (root / rel).write_text(text, encoding="utf-8")
    return root


def tool(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOL), "--root", str(root), *args], capture_output=True, text=True)


def reason_of(proc: subprocess.CompletedProcess) -> Optional[str]:
    m = re.search(r"^REFUSED: ([a-z0-9_]+): ", proc.stderr, re.M)
    return m.group(1) if m else None


def command_line(case: Dict[str, Any]) -> List[str]:
    """The table's command, actor and args as this tool's command line."""
    a, cmd = case["args"], case["command"]
    if cmd == "propose-rule":
        line = [cmd, a["class"], a["to"], "--by", case["actor"]]
    elif cmd == "apply-template":
        line = [cmd, a["template"], "--confirmed-by", case["actor"]]
        if a.get("second"):
            line += ["--second", a["second"]]
        if a.get("confirm"):
            line.append("--confirm")
    else:
        line = [cmd, a["gate"], "--by", case["actor"]]
        if a.get("agent"):
            line += ["--agent", a["agent"]]
    if a.get("gate_id"):
        line += ["--gate-id", a["gate_id"]]
    return line + ["--on", a["on"]]


def frontmatter(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    lines = text.splitlines()
    for line in lines[1:]:
        if line.strip() == "---":
            break
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip().strip('"')
    return out


def gate_files(root: Path) -> Dict[str, str]:
    return {f"human-gates/{p.name}": p.read_text(encoding="utf-8") for p in sorted((root / "human-gates").glob("*.md"))}


def run_case(tmp: Path, index: int, case: Dict[str, Any]) -> Tuple[bool, str]:
    """One table case; (ok, what differed)."""
    root = new_cell(tmp, f"case-{index:03d}", case["participants"], case["governance_before"], case["gates_before"])
    before = gate_files(root)
    proc = tool(root, *command_line(case))
    e = case["expect"]
    gov_path = root / GOVERNANCE
    gov_after = gov_path.read_text(encoding="utf-8") if gov_path.is_file() else None
    after = gate_files(root)
    problems = []
    if proc.returncode != e["exit"]:
        problems.append(f"exit {proc.returncode}, expected {e['exit']}: {proc.stderr.strip() or proc.stdout.strip()}")
    if reason_of(proc) != e["reason"]:
        problems.append(f"reason {reason_of(proc)}, expected {e['reason']}")
    if gov_after != e["governance_after"]:
        problems.append("governance bytes differ")
    if e["gate"] is None:
        if after != before:
            problems.append("a gate file changed although none was expected to")
    else:
        text = after.get(e["gate"]["path"])
        if text is None:
            problems.append(f"gate {e['gate']['path']} missing")
        else:
            got = frontmatter(text)
            wrong = {k: got.get(k) for k, v in e["gate"]["frontmatter"].items() if got.get(k) != v}
            if wrong:
                problems.append(f"gate frontmatter differs: {wrong}")
        others = {k: v for k, v in after.items() if k != e["gate"]["path"]}
        if others != {k: v for k, v in before.items() if k != e["gate"]["path"]}:
            problems.append("another gate file changed")
    if e.get("rules_after") is not None:
        view = json.loads(tool(root, "rules", "--json", "--on", case["args"]["on"]).stdout)
        got_rules = {c["class"]: c["rule"] for c in view.get("classes", [])}
        if got_rules != e["rules_after"]:
            problems.append(f"rules after differ: {got_rules}")
    return not problems, "; ".join(problems)


def table_cases(tmp: Path) -> None:
    table = json.loads(TABLE.read_text(encoding="utf-8"))
    cases = table["cases"]
    spec = importlib.util.spec_from_file_location("cell_roles_tool", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    expect("transition table names its contract, the ten classes in canonical order and the tool's reason codes",
           table["contract"] == "teamcell-rule-transitions" and table["classes"] == list(module.CLASSES)
           and set(table["reason_codes"]) == set(module.REASONS))
    used = {c["expect"]["reason"] for c in cases if c["expect"]["reason"]}
    required = {"self_consent", "agent_cannot_consent", "not_entitled", "fixed_rule", "no_op", "gate_not_open",
                "needs_two_humans", "duplicate_proposal", "class_unresolved", "class_delegated", "not_proposer",
                "use_withdraw_rule", "use_approve_rule", "not_a_rule_change", "gate_not_found", "gate_exists",
                "needs_one_human", "not_a_participant", "unknown_class", "schema_not_0_2", "role_unstaffed"}
    expect("every refusal the rule commands can give has a case", required <= used and used <= set(table["reason_codes"]),
           f"missing {sorted(required - used)}, undocumented {sorted(used - set(table['reason_codes']))}")
    commands = {c["command"] for c in cases}
    expect("every rule command has a success case", all(
        any(c["command"] == cmd and c["expect"]["exit"] == 0 for c in cases)
        for cmd in ("propose-rule", "approve-rule", "reject-rule", "withdraw-rule", "consent", "apply-template"))
        and commands <= set(table["commands"]), str(sorted(commands)))
    expect("every case is self-contained and dated (no file reference, no 'today')", all(
        re.match(r"^\d{4}-\d{2}-\d{2}$", c["args"].get("on", "")) and isinstance(c["participants"], list)
        and isinstance(c["gates_before"], dict) and "governance_before" in c for c in cases)
        and len({c["name"] for c in cases}) == len(cases))
    for index, case in enumerate(cases):
        ok, why = run_case(tmp, index, case)
        expect(f"transition {case['name']} -> exit {case['expect']['exit']}"
               + (f" {case['expect']['reason']}" if case["expect"]["reason"] else ""), ok, why)


def rules_json(root: Path, *args: str) -> Dict[str, Any]:
    return json.loads(tool(root, "rules", "--json", *args).stdout)


def flow_cases(tmp: Path) -> None:
    # --- founding a duo, the view, a rule change, the validator
    root = new_cell(tmp, "duo", [MIRA, TAREK], UNSET)
    preview = tool(root, "apply-template", "duo", "--confirmed-by", "human:mira", "--second", "human:tarek", "--on", "2026-01-05")
    expect("apply-template without --confirm previews every class and writes nothing", preview.returncode == 0
           and (root / GOVERNANCE).read_text(encoding="utf-8") == UNSET and not gate_files(root)
           and preview.stdout.count("unresolved -> ") == 10
           and "Preview only" in preview.stdout, preview.stdout + preview.stderr)
    founded = tool(root, "apply-template", "duo", "--confirmed-by", "human:mira", "--second", "human:tarek", "--on", "2026-01-05", "--confirm")
    gov = (root / GOVERNANCE).read_text(encoding="utf-8") if (root / GOVERNANCE).exists() else ""
    template = (KIT / "templates" / "governance" / "duo.CELL-GOVERNANCE.yaml").read_text(encoding="utf-8")
    expect("the duo template file carries the documented founding configuration byte for byte", template.endswith(DUO_BLOCK))
    expect("a Cell founded with the duo template carries the same bytes, schema 0.2, no field added",
           founded.returncode == 0 and DUO_BLOCK in gov and 'schema_version: "0.2"' in gov
           and [l.split(":")[0] for l in gov.splitlines() if re.match(r"^[a-z_]+:", l)] ==
           ["schema_version", "governance_profile", "legacy_unresolved", "cell_owner_role", "decision_owner_roles", "roles",
            "four_eyes_classes", "delivery_targets", "selected_at", "selected_by", "profile_recommendation", "upgraded_from"],
           founded.stderr + gov)
    founding = frontmatter(next(iter(gate_files(root).values()), ""))
    expect("the founding is an accepted people_impacting gate with both names", founding.get("gate_status") == "accepted"
           and founding.get("decision_class") == "people_impacting" and founding.get("decided_by") == "human:mira"
           and founding.get("second_decided_by") == "human:tarek" and founding.get("rule_template") == "duo", json.dumps(founding))
    chk = tool(root, "check")
    expect("check passes on the founded Cell", chk.returncode == 0 and "0 failure(s)" in chk.stdout, chk.stdout)
    view = rules_json(root, "--on", "2026-01-05")
    rules = {c["class"]: c["rule"] for c in view["classes"]}
    expect("rules: six classes alone, four joint, nothing unresolved", sorted(rules.values()).count("alone") == 6
           and sorted(rules.values()).count("joint") == 4 and view["light_shape"] is True, json.dumps(rules))
    expect("rules: people_impacting is joint and fixed in the light shape", next(
        c for c in view["classes"] if c["class"] == "people_impacting") == {
        "class": "people_impacting", "rule": "joint", "fixed": True, "owner": "team", "entitled": ["human:mira", "human:tarek"]})
    tool(root, "propose-rule", "budget_change", "alone", "--by", "human:mira", "--gate-id", "GATE-20260106-001", "--on", "2026-01-06")
    for_tarek = rules_json(root, "--for", "human:tarek", "--on", "2026-01-06")["waiting"]
    for_mira = rules_json(root, "--for", "human:mira", "--on", "2026-01-06")["waiting"]
    expect("rules --for: the proposal waits for the other person, not for its proposer", len(for_tarek) == 1
           and for_tarek[0]["waits"] == "you" and for_tarek[0]["kind"] == "rule_proposal" and for_mira[0]["waits"] == "others"
           and for_tarek[0]["waiting_for"] == ["human:tarek"], json.dumps(for_tarek))
    text = tool(root, "rules", "--for", "human:tarek", "--on", "2026-01-06").stdout
    expect("rules text: a waiting block with the command to consent", "Waiting for you (Tarek Yilmaz):" in text
           and "approve-rule GATE-20260106-001" in text and "Waiting for others: nothing" in text, text)
    before = (root / GOVERNANCE).read_text(encoding="utf-8")
    expect("until the second consent the old rule stays", rules_json(root, "--on", "2026-01-06")["classes"][3]["rule"] == "joint")
    tool(root, "approve-rule", "GATE-20260106-001", "--by", "human:tarek", "--agent", "agent:helper", "--on", "2026-01-07")
    after = (root / GOVERNANCE).read_text(encoding="utf-8")
    changed = [(a, b) for a, b in zip(before.splitlines(), after.splitlines()) if a != b]
    expect("approve-rule changes exactly the four_eyes_classes line, in canonical class order",
           len(before.splitlines()) == len(after.splitlines()) and changed == [
               ("four_eyes_classes: [budget_change, irreversible_action, legal_privacy, people_impacting]",
                "four_eyes_classes: [legal_privacy, people_impacting, irreversible_action]")], str(changed))
    history = rules_json(root, "--on", "2026-01-08")["history"]
    expect("rules: history newest first, with both names and the acting agent", [h["gate_id"] for h in history] ==
           ["GATE-20260106-001", "GATE-20260105-001"] and history[0]["decided_by"] == "human:mira"
           and history[0]["second_decided_by"] == "human:tarek" and history[0]["acting_agent_id"] == "agent:helper"
           and history[0]["outcome"] == "accepted" and history[1]["kind"] == "template", json.dumps(history))
    chk = tool(root, "check")
    expect("check passes after the rule change", chk.returncode == 0, chk.stdout)
    (root / GOVERNANCE).write_text(after.replace("four_eyes_classes: [legal_privacy,", "four_eyes_classes: [budget_change, legal_privacy,"), encoding="utf-8")
    chk = tool(root, "check")
    expect("check reports a four_eyes_classes line edited by hand (no gate)", chk.returncode == 1
           and "lists budget_change" in chk.stdout and "changed without a gate" in chk.stdout, chk.stdout)
    (root / GOVERNANCE).write_text(after.replace("four_eyes_classes: [legal_privacy, people_impacting, irreversible_action]",
                                                 "four_eyes_classes: [people_impacting, irreversible_action]"), encoding="utf-8")
    chk = tool(root, "check")
    expect("check reports a joint class dropped by hand", chk.returncode == 1 and "does not list legal_privacy" in chk.stdout, chk.stdout)
    (root / GOVERNANCE).write_text(after, encoding="utf-8")
    gate_path = root / "human-gates" / "GATE-20260106-001-rule-budget-change-alone.md"
    accepted = gate_path.read_text(encoding="utf-8")
    gate_path.write_text(accepted.replace("second_decided_by: human:tarek", "second_decided_by: human:mira"), encoding="utf-8")
    chk = tool(root, "check")
    expect("check reports an accepted rule change with the same human twice", chk.returncode == 1
           and "needs two different entitled humans" in chk.stdout, chk.stdout)
    gate_path.write_text(accepted.replace("second_decided_by: human:tarek", "second_decided_by: human:lena"), encoding="utf-8")
    chk = tool(root, "check")
    expect("check reports an accepted rule change whose second human is not entitled", chk.returncode == 1
           and "human:lena is not entitled" in chk.stdout, chk.stdout)
    gate_path.write_text(accepted, encoding="utf-8")

    # --- one entitled person is enough to say no; accepting a joint class still needs two
    ordinary = accepted.replace("id: GATE-20260106-001", "id: GATE-20260108-001")
    ordinary = re.sub(r"^(rule_change_class|rule_change_to|first_consent_by|first_consent_at): .*\n", "", ordinary, flags=re.M)
    ordinary = ordinary.replace("decision_class: people_impacting", "decision_class: irreversible_action")
    rejected = ordinary.replace("gate_status: accepted", "gate_status: rejected").replace("second_decided_by: human:tarek", "second_decided_by: null")
    other = root / "human-gates" / "GATE-20260108-001-delete-archive.md"
    other.write_text(rejected, encoding="utf-8")
    chk = tool(root, "check")
    expect("a rejected gate of a joint class is valid with one entitled human", chk.returncode == 0, chk.stdout)
    other.write_text(rejected.replace("gate_status: rejected", "gate_status: accepted"), encoding="utf-8")
    chk = tool(root, "check")
    expect("an accepted gate of a joint class with one human still fails", chk.returncode == 1 and "needs four eyes" in chk.stdout, chk.stdout)
    other.unlink()

    # --- a joint rule nobody can satisfy is said, not silently relaxed
    lonely = new_cell(tmp, "lonely", [MIRA, dict(TAREK, left_at="2026-01-10")], after, gate_files(root))
    view = rules_json(lonely, "--on", "2026-02-01")
    expect("rules: one person left in a light Cell -> note joint_unsatisfiable, the rule stays joint",
           [n["code"] for n in view["notes"]] == ["joint_unsatisfiable"] and view["classes"][5]["rule"] == "joint"
           and view["classes"][5]["entitled"] == ["human:mira"], json.dumps(view["notes"]))
    text = tool(lonely, "rules", "--on", "2026-02-01").stdout
    expect("rules text says it plainly: one person, joint rules cannot be fulfilled, and the way forward",
           "Only one person is on the team." in text and "Joint decisions cannot be taken" in text
           and "Way forward: a second person joins the team" in text and "open decision for the humans" in text, text)
    stuck = tool(lonely, "apply-template", "solo", "--confirmed-by", "human:mira", "--on", "2026-02-01", "--confirm")
    expect("the one remaining person cannot drop the joint rules alone", stuck.returncode == 6 and reason_of(stuck) == "needs_two_humans"
           and (lonely / GOVERNANCE).read_text(encoding="utf-8") == after, stuck.stderr)

    # --- solo: all alone; a second person changes nothing by itself
    solo = new_cell(tmp, "solo", [MIRA], UNSET)
    made = tool(solo, "apply-template", "solo", "--confirmed-by", "human:mira", "--on", "2026-01-05", "--confirm")
    view = rules_json(solo, "--on", "2026-01-05")
    expect("solo template: every class alone, nothing joint, no note", made.returncode == 0
           and {c["rule"] for c in view["classes"]} == {"alone"} and view["notes"] == [] and view["light_shape"] is False
           and "four_eyes_classes: []" in (solo / GOVERNANCE).read_text(encoding="utf-8"), made.stderr + json.dumps(view["notes"]))
    expect("check passes on the solo Cell", tool(solo, "check").returncode == 0, tool(solo, "check").stdout)
    solo_gov = (solo / GOVERNANCE).read_text(encoding="utf-8")
    (solo / "TEAM-PROFILE.md").write_text(team_profile([MIRA, TAREK]), encoding="utf-8")
    view = rules_json(solo, "--on", "2026-01-20")
    text = tool(solo, "rules", "--on", "2026-01-20").stdout
    expect("a second person joined a solo Cell: rules says joint is possible now and names the path, nothing switched",
           [n["code"] for n in view["notes"]] == ["joint_now_possible"] and "propose-rule <class> joint" in text
           and "apply-template duo" in text and {c["rule"] for c in view["classes"]} == {"alone"}
           and (solo / GOVERNANCE).read_text(encoding="utf-8") == solo_gov, text)

    # --- delegated and unresolved classes are shown, not changed here
    mixed_gov = after.replace("  customer_promise: team", "  customer_promise: sales").replace(
        "  security_change: team", "  security_change: unresolved").replace(
        "roles: {}", "roles:\n  sales:\n    members: []")
    mixed = new_cell(tmp, "mixed", [MIRA, TAREK], mixed_gov)
    rules = {c["class"]: c["rule"] for c in rules_json(mixed, "--on", "2026-01-20")["classes"]}
    expect("rules: a class owned by a role is delegated, an unresolved class stays unresolved",
           rules["customer_promise"] == "delegated" and rules["security_change"] == "unresolved" and rules["routine_work"] == "alone", json.dumps(rules))
    none = new_cell(tmp, "unconfigured", [MIRA, TAREK])
    expect("rules on a Cell without a role table says so and decides nothing", tool(none, "rules").returncode == 0
           and json.loads(tool(none, "rules", "--json").stdout) == {"configured": False})


def ordinary_gate(gid: str, cls: str, status: str, created: str, body: str = "", decided: Tuple[str, str, str] = ("null", "null", "null"),
                  extra: str = "") -> str:
    """A gate in the kit's shape, written the way an agent prepares one (decided: by, at, second; extra: more
    frontmatter lines)."""
    return (f"---\nbcos_type: proposal\nkind: human_gate\nsurface: human-gates\nid: {gid}\ntitle: \"Fixture {gid}\"\n"
            f"status: {'accepted' if status == 'accepted' else 'draft'}\ngate_status: {status}\nrequires_human_decision: true\n"
            f"decision_class: {cls}\ndecision_owner_role: team\ndecided_by: {decided[0]}\ndecided_at: {decided[1]}\n"
            f"acting_agent_id: null\nsecond_decided_by: {decided[2]}\n{extra}created: {created}\ncreated_by: agent:helper\n"
            f"agent_model: fixture-model\n---\n\n# Fixture {gid}\n\n{body}\n")


def founded_duo(tmp: Path, name: str, people: List[Dict[str, Any]]) -> Path:
    root = new_cell(tmp, name, people, UNSET)
    made = tool(root, "apply-template", "duo", "--confirmed-by", people[0]["human_id"], "--second", people[1]["human_id"],
                "--gate-id", "GATE-20260105-001", "--on", "2026-01-05", "--confirm")
    assert made.returncode == 0, made.stderr
    return root


def check_out(root: Path) -> subprocess.CompletedProcess:
    return tool(root, "check")


def bypass_cases(tmp: Path) -> None:
    """Ways around the founding rule, the owner rule and the decision dates, each with its negative case."""
    # --- founding rule: a missing role table is no way around the founding rule
    lead_gov = UNSET.replace("  people_impacting: unresolved", "  people_impacting: lead").replace(
        "roles: {}", "roles:\n  lead:\n    members:\n      - human_id: human:mira\n        display_name: \"Mira Albers\"\n"
        "        since: \"2026-01-01\"\n        until: null\n        assigned_by: human:mira\n        assigned_via: installation")
    led = new_cell(tmp, "led", [MIRA, TAREK, LENA], lead_gov)
    found = ("apply-template", "duo", "--confirmed-by", "human:tarek", "--second", "human:lena", "--on", "2026-01-05", "--confirm")
    first = tool(led, *found)
    (led / GOVERNANCE).unlink()
    gone = tool(led, *found)
    expect("founding rule: apply-template by people not entitled is refused, and still refused once the role table is deleted (governance_missing)",
           reason_of(first) == "not_entitled" and gone.returncode == 6 and reason_of(gone) == "governance_missing"
           and not (led / GOVERNANCE).exists() and not gate_files(led), first.stderr + gone.stderr)
    (led / GOVERNANCE).write_text(UNSET, encoding="utf-8")
    (led / "human-gates" / "GATE-20260103-001-budget.md").write_text(ordinary_gate(
        "GATE-20260103-001", "budget_change", "rejected", "2026-01-03", decided=("human:mira", "2026-01-03", "null")), encoding="utf-8")
    reset = tool(led, *found)
    expect("founding rule: a role table reset to 'all unresolved' does not hide the decided gates: not_entitled",
           reset.returncode == 6 and reason_of(reset) == "not_entitled" and "decided gate" in reset.stderr
           and (led / GOVERNANCE).read_text(encoding="utf-8") == UNSET, reset.stderr)
    (led / "human-gates" / "GATE-20260103-001-budget.md").unlink()
    (led / ".installation").mkdir()
    (led / ".installation" / "TEAMCELL-INSTALLATION-RECEIPT.yaml").write_text(
        "schema_version: '0.1'\ninstalled_at: '2026-01-01T00:00:00Z'\ngovernance:\n  decision_owner_roles:\n"
        "    people_impacting: lead\n    routine_work: unresolved\n", encoding="utf-8")
    receipt = tool(led, *found)
    expect("founding rule: nor does it hide the installation receipt that records who decides: not_entitled",
           receipt.returncode == 6 and reason_of(receipt) == "not_entitled" and "installation receipt" in receipt.stderr, receipt.stderr)
    fresh = new_cell(tmp, "fresh-unset", [MIRA, TAREK, LENA], UNSET)
    made = tool(fresh, *found)
    expect("founding rule: on a role table with nothing decided anywhere, the humans on the team found the rules",
           made.returncode == 0 and check_out(fresh).returncode == 0, made.stderr + check_out(fresh).stdout)

    # --- solo founding: a solo founding gate written by hand in a team of three
    trio = founded_duo(tmp, "trio", [MIRA, TAREK, LENA])
    gov = (trio / GOVERNANCE).read_text(encoding="utf-8")
    (trio / GOVERNANCE).write_text(gov.replace(
        "four_eyes_classes: [budget_change, irreversible_action, legal_privacy, people_impacting]", "four_eyes_classes: []"), encoding="utf-8")
    emptied = check_out(trio)
    duo_gate = gate_files(trio)["human-gates/GATE-20260105-001-team-rules-duo.md"]
    forged = (duo_gate.replace("id: GATE-20260105-001", "id: GATE-20260110-001").replace("rule_template: duo", "rule_template: solo")
              .replace("rule_template_four_eyes: [budget_change, irreversible_action, legal_privacy, people_impacting]", "rule_template_four_eyes: []")
              .replace("second_decided_by: human:tarek", "second_decided_by: null").replace("2026-01-05", "2026-01-10"))
    (trio / "human-gates" / "GATE-20260110-001-team-rules-solo.md").write_text(forged, encoding="utf-8")
    chk = check_out(trio)
    expect("solo founding: a solo founding gate in a team of three fails check, and the emptied joint rules fail again",
           emptied.stdout.count("changed without a gate") == 4 and chk.returncode == 1 and "founds the solo rules" in chk.stdout
           and "human:tarek (decided human-gates/GATE-20260105-001-team-rules-duo.md on 2026-01-05)" in chk.stdout
           and chk.stdout.count("changed without a gate") == 4, chk.stdout)
    view = rules_json(trio, "--on", "2026-01-11")
    expect("solo founding: check is the judge; the rules view still reads the file as it is",
           {c["rule"] for c in view["classes"]} == {"alone"}, json.dumps(view["classes"][6]))
    solo = new_cell(tmp, "solo-check", [MIRA], UNSET)
    tool(solo, "apply-template", "solo", "--confirmed-by", "human:mira", "--on", "2026-01-05", "--confirm")
    (solo / "TEAM-PROFILE.md").write_text(team_profile([MIRA, TAREK]), encoding="utf-8")
    expect("solo founding: a solo founding stays valid when a second person joins later (no trace of them on its decision day)",
           check_out(solo).returncode == 0, check_out(solo).stdout)
    lone = new_cell(tmp, "lone-forged", [MIRA, TAREK], UNSET, {"human-gates/GATE-20260102-001-ops.md": ordinary_gate(
        "GATE-20260102-001", "routine_work", "rejected", "2026-01-02", decided=("human:tarek", "2026-01-02", "null"))})
    solo_gov = (solo / GOVERNANCE).read_text(encoding="utf-8")
    (lone / GOVERNANCE).write_text(solo_gov, encoding="utf-8")
    (lone / "human-gates" / "GATE-20260105-001-team-rules-solo.md").write_text(
        gate_files(solo)["human-gates/GATE-20260105-001-team-rules-solo.md"], encoding="utf-8")
    chk = check_out(lone)
    expect("solo founding: a solo founding fails when someone else was shown on the team before it (here: a decision on 2026-01-02)",
           chk.returncode == 1 and "human:tarek (decided human-gates/GATE-20260102-001-ops.md on 2026-01-02)" in chk.stdout, chk.stdout)
    trio_odd = founded_duo(tmp, "trio-odd", [MIRA, TAREK, LENA])
    duo_path = trio_odd / "human-gates" / "GATE-20260105-001-team-rules-duo.md"
    duo_path.write_text(duo_path.read_text(encoding="utf-8").replace("rule_template: duo", "rule_template: trio"), encoding="utf-8")
    chk = check_out(trio_odd)
    expect("founding rule: a founding gate with a template the kit does not have fails", chk.returncode == 1
           and "rule_template 'trio' is not one of duo, solo" in chk.stdout, chk.stdout)

    # --- owner change: who decides a class changes only through a gate after the founding
    team = founded_duo(tmp, "team", [MIRA, TAREK, LENA])
    base_gov = (team / GOVERNANCE).read_text(encoding="utf-8")
    (team / GOVERNANCE).write_text(base_gov.replace("  customer_promise: team", "  customer_promise: unresolved"), encoding="utf-8")
    chk = check_out(team)
    expect("owner change: a class set back to unresolved by hand after the founding fails check", chk.returncode == 1
           and "decision_owner_roles.customer_promise is 'unresolved'" in chk.stdout and "changed without a gate" in chk.stdout, chk.stdout)
    (team / GOVERNANCE).write_text(base_gov.replace("  routine_work: team", "  routine_work: ops").replace(
        "roles: {}", "roles:\n  ops:\n    members:\n      - human_id: human:tarek\n        display_name: \"Tarek Yilmaz\"\n"
        "        since: \"2026-01-20\"\n        until: null\n        assigned_by: human:tarek\n        assigned_via: installation"), encoding="utf-8")
    chk = check_out(team)
    expect("owner change: a class moved to a role staffed 'at installation' after the founding fails check, both the class and the member",
           chk.returncode == 1 and "decision_owner_roles.routine_work is 'ops'" in chk.stdout
           and "after the team rules were founded on 2026-01-05" in chk.stdout, chk.stdout)
    (team / GOVERNANCE).write_text(base_gov, encoding="utf-8")
    staff = ordinary_gate("GATE-20260120-001", "people_impacting", "accepted", "2026-01-20",
                          "Tarek joins the role ops.", ("human:mira", "2026-01-20", "human:lena"))
    (team / "human-gates" / "GATE-20260120-001-ops-staffing.md").write_text(staff, encoding="utf-8")
    added = tool(team, "add-member", "ops", "human:tarek", "--display", "Tarek Yilmaz", "--by", "human:mira",
                 "--via", "human-gates/GATE-20260120-001-ops-staffing.md", "--since", "2026-01-21")
    chk = check_out(team)
    expect("owner change: staffing a role through an accepted gate (add-member) keeps check green", added.returncode == 0
           and chk.returncode == 0, added.stderr + chk.stdout)
    staffed = (team / GOVERNANCE).read_text(encoding="utf-8")
    gates_dir = team / "human-gates"
    to_ops = "owner_change_class: routine_work\nowner_change_to: ops\n"
    # owner change lines: prose backs nothing, not even a gate that names the new line (before/after text, or a line it rejects)
    prose = ordinary_gate("GATE-20260122-001", "people_impacting", "accepted", "2026-01-22",
                          "Before: `routine_work: team`\nAfter: `routine_work: ops`\n\nWe also discussed `customer_promise: unresolved` "
                          "and rejected it.", ("human:mira", "2026-01-22", "human:lena"))
    (gates_dir / "GATE-20260122-001-routine-work-ops.md").write_text(prose, encoding="utf-8")
    for line, what in (("  routine_work: ops", "the before/after prose of an accepted gate backs no owner change"),
                       ("  customer_promise: unresolved", "a line a gate's prose mentions in order to reject it backs nothing")):
        (team / GOVERNANCE).write_text(staffed.replace(line.split(":")[0] + ": team", line), encoding="utf-8")
        chk = check_out(team)
        expect(f"owner change lines: {what}", chk.returncode == 1 and "changed without a gate" in chk.stdout
               and "owner_change_class: " + line.split(":")[0].strip() in chk.stdout, chk.stdout)
    (team / GOVERNANCE).write_text(staffed, encoding="utf-8")
    chk = check_out(team)
    expect("owner change lines: with the role table unchanged the prose gate is harmless (check green)", chk.returncode == 0, chk.stdout)
    # the frontmatter form backs exactly its class and its value
    (gates_dir / "GATE-20260122-001-routine-work-ops.md").write_text(ordinary_gate(
        "GATE-20260122-001", "people_impacting", "accepted", "2026-01-22", "The role ops decides routine work from now on.",
        ("human:mira", "2026-01-22", "human:lena"), to_ops), encoding="utf-8")
    (team / GOVERNANCE).write_text(staffed.replace("  routine_work: team", "  routine_work: ops"), encoding="utf-8")
    chk = check_out(team)
    expect("owner change lines: an accepted people_impacting gate with owner_change_class and owner_change_to backs exactly that change",
           chk.returncode == 0 and rules_json(team, "--on", "2026-01-23")["classes"][0]["rule"] == "delegated", chk.stdout)
    for old, new, what in (("  routine_work: team", "  routine_work: unresolved", "another value for the same class"),
                           ("  customer_promise: team", "  customer_promise: ops", "another class")):
        (team / GOVERNANCE).write_text(staffed.replace("  routine_work: team", "  routine_work: ops").replace(old, new)
                                       if old != "  routine_work: team" else staffed.replace(old, new), encoding="utf-8")
        chk = check_out(team)
        expect(f"owner change lines: the same gate backs nothing else ({what})", chk.returncode == 1 and "changed without a gate" in chk.stdout, chk.stdout)
    (team / GOVERNANCE).write_text(staffed.replace("  routine_work: team", "  routine_work: ops"), encoding="utf-8")
    end = ordinary_gate("GATE-20260125-001", "people_impacting", "accepted", "2026-01-25", "Tarek leaves the role ops.",
                        ("human:mira", "2026-01-25", "human:lena"))
    (gates_dir / "GATE-20260125-001-ops-end.md").write_text(end, encoding="utf-8")
    ended = tool(team, "end-member", "ops", "human:tarek", "--by", "human:mira", "--via", "human-gates/GATE-20260125-001-ops-end.md",
                 "--until", "2026-01-25")
    chk = check_out(team)
    expect("owner change: ending the membership (end-member) keeps check green", ended.returncode == 0 and chk.returncode == 0, ended.stderr + chk.stdout)
    delegated = (team / GOVERNANCE).read_text(encoding="utf-8")
    (team / GOVERNANCE).write_text(delegated.replace("  routine_work: ops", "  routine_work: team"), encoding="utf-8")
    chk = check_out(team)
    expect("owner change: taking the class back by hand, without a gate, fails check", chk.returncode == 1
           and "decision_owner_roles.routine_work is 'team', but the last accepted decision about it (human-gates/GATE-20260122-001" in chk.stdout, chk.stdout)
    # a later gate wins; a rejected one backs nothing
    back = ordinary_gate("GATE-20260126-001", "people_impacting", "accepted", "2026-01-26", "Routine work goes back to the team.",
                         ("human:mira", "2026-01-26", "human:lena"), "owner_change_class: routine_work\nowner_change_to: team\n")
    (gates_dir / "GATE-20260126-001-routine-work-team.md").write_text(back, encoding="utf-8")
    chk = check_out(team)
    expect("owner change lines: a later accepted owner change wins (routine_work back to the team is valid)", chk.returncode == 0, chk.stdout)
    (team / GOVERNANCE).write_text(delegated, encoding="utf-8")
    chk = check_out(team)
    expect("owner change lines: and the earlier one no longer backs the old value", chk.returncode == 1
           and "decision_owner_roles.routine_work is 'ops', but the last accepted decision about it (human-gates/GATE-20260126-001" in chk.stdout, chk.stdout)
    (gates_dir / "GATE-20260126-001-routine-work-team.md").write_text(back.replace("status: accepted\ngate_status: accepted",
                                                                                 "status: draft\ngate_status: rejected"), encoding="utf-8")
    chk = check_out(team)
    expect("owner change lines: a rejected owner change backs nothing (the accepted earlier one stands)", chk.returncode == 0, chk.stdout)
    (team / GOVERNANCE).write_text(delegated.replace("  routine_work: ops", "  routine_work: team"), encoding="utf-8")
    chk = check_out(team)
    expect("owner change lines: so taking the class back by hand still fails", chk.returncode == 1 and "changed without a gate" in chk.stdout, chk.stdout)
    (team / GOVERNANCE).write_text(delegated, encoding="utf-8")
    (gates_dir / "GATE-20260126-001-routine-work-team.md").unlink()
    odd = ordinary_gate("GATE-20260127-001", "budget_change", "accepted", "2026-01-27", "", ("human:mira", "2026-01-27", "human:lena"),
                        "owner_change_class: [routine_work, customer_promise]\nowner_change_to: Ops Team\n")
    (gates_dir / "GATE-20260127-001-odd.md").write_text(odd, encoding="utf-8")
    chk = check_out(team)
    expect("owner change lines: owner change lines on a gate of another class, with two classes or a value that is no owner, fail check",
           chk.returncode == 1 and "changes who decides a class but has decision_class 'budget_change'" in chk.stdout
           and "is not one decision class (one class per gate)" in chk.stdout and "is not team, unresolved or a role slug" in chk.stdout, chk.stdout)
    (gates_dir / "GATE-20260127-001-odd.md").unlink()

    # --- decision dates: a decision is not dated before its gate or after today
    left = new_cell(tmp, "left", [MIRA, dict(TAREK, left_at="2026-01-31")], (founded_duo(tmp, "left-base", [MIRA, TAREK]) / GOVERNANCE).read_text(encoding="utf-8"))
    (left / "human-gates" / "GATE-20260301-001-routine.md").write_text(ordinary_gate("GATE-20260301-001", "routine_work", "open", "2026-03-01"), encoding="utf-8")
    now = tool(left, "consent", "GATE-20260301-001", "--by", "human:tarek", "--on", "2026-03-02")
    back = tool(left, "consent", "GATE-20260301-001", "--by", "human:tarek", "--on", "2026-01-20")
    ahead = tool(left, "consent", "GATE-20260301-001", "--by", "human:mira", "--on", "2999-01-01")
    expect("decision dates: a person who has left is refused, and cannot get round it by back-dating before the gate was created",
           reason_of(now) == "not_entitled" and back.returncode == 6 and reason_of(back) == "invalid_date"
           and "before GATE-20260301-001 was created (2026-03-01)" in back.stderr, now.stderr + back.stderr)
    expect("decision dates: nor by dating a decision after today", ahead.returncode == 6 and reason_of(ahead) == "invalid_date"
           and "after today" in ahead.stderr and "gate_status: open" in gate_files(left)["human-gates/GATE-20260301-001-routine.md"], ahead.stderr)
    proposal = tool(left, "propose-rule", "budget_change", "alone", "--by", "human:mira", "--on", "2999-01-01")
    expect("decision dates: a proposal is not dated after today either", reason_of(proposal) == "invalid_date", proposal.stderr)
    (left / "human-gates" / "GATE-20260301-001-routine.md").write_text(ordinary_gate(
        "GATE-20260301-001", "routine_work", "accepted", "2026-03-01", decided=("human:tarek", "2026-01-20", "null")), encoding="utf-8")
    chk = check_out(left)
    expect("decision dates: check fails a decided gate whose decided_at lies before its created", chk.returncode == 1
           and "was decided on 2026-01-20, before it was created (2026-03-01)" in chk.stdout, chk.stdout)

    # --- decision dates: a gate without created has no lower bound for a decision
    undated = founded_duo(tmp, "undated", [MIRA, TAREK])
    tool(undated, "propose-rule", "budget_change", "alone", "--by", "human:mira", "--gate-id", "GATE-20260106-001", "--on", "2026-01-06")
    rule_gate = undated / "human-gates" / "GATE-20260106-001-rule-budget-change-alone.md"
    rule_gate.write_text(re.sub(r"^created: .*\n", "", rule_gate.read_text(encoding="utf-8"), flags=re.M), encoding="utf-8")
    approve = tool(undated, "approve-rule", "GATE-20260106-001", "--by", "human:tarek", "--on", "2026-01-07")
    expect("decision dates: approve-rule on a rule gate without a created date is refused (invalid_date), nothing written",
           approve.returncode == 6 and reason_of(approve) == "invalid_date" and "has no created date" in approve.stderr
           and "gate_status: open" in rule_gate.read_text(encoding="utf-8"), approve.stderr)
    rule_gate.unlink()
    old_gate = re.sub(r"^created: .*\n", "", ordinary_gate("GATE-20260110-001", "routine_work", "accepted", "2026-01-10",
                                                            decided=("human:mira", "2026-01-10", "null")), flags=re.M)
    (undated / "human-gates" / "GATE-20260110-001-older.md").write_text(old_gate, encoding="utf-8")
    chk = check_out(undated)
    expect("decision dates: check reports a decided gate without a created date as a warning, not a failure (older gates may lack it)",
           chk.returncode == 0 and "WARN: human-gates/GATE-20260110-001-older.md is decided but has no created date" in chk.stdout, chk.stdout)


def limit_cases(tmp: Path) -> None:
    """The two limits the ownership schema states, pinned as behaviour, and the schema stating them."""
    schema = (KIT / "schemas" / "teamcell-cell-ownership.schema.md").read_text(encoding="utf-8")
    flat = " ".join(schema.split())
    expect("stated limits: the schema promises no more than the code (no 'an edited, replaced or reset role table hides nothing')",
           "hides nothing" not in flat)
    expect("stated limits: the schema states that participants who have not acted leave no trace",
           "a participant who has not acted yet leaves no trace either" in flat and "is not detected by `check`" in flat)
    expect("stated limits: the schema states that without receipt and decided gate only the Git history counts",
           "A Cell without an installation receipt and without a decided gate has nothing beside the role table itself" in flat
           and "only the Git history shows who changed the role table" in flat)
    # first limit as behaviour: three people, nobody has acted, a hand-written solo founding passes check
    solo_gov = (KIT / "templates" / "governance" / "solo.CELL-GOVERNANCE.yaml").read_text(encoding="utf-8")
    fresh = new_cell(tmp, "limit-b1", [MIRA, TAREK, LENA], UNSET)
    made = new_cell(tmp, "limit-b1-solo", [MIRA], UNSET)
    tool(made, "apply-template", "solo", "--confirmed-by", "human:mira", "--on", "2026-01-05", "--confirm")
    (fresh / GOVERNANCE).write_text((made / GOVERNANCE).read_text(encoding="utf-8"), encoding="utf-8")
    for rel, text in gate_files(made).items():
        (fresh / rel).write_text(text, encoding="utf-8")
    chk = check_out(fresh)
    expect("stated limit, participants who have not acted: a hand-written solo founding in a fresh team of three where nobody has acted passes check",
           chk.returncode == 0 and "four_eyes_classes: []" in solo_gov, chk.stdout)
    # second limit as behaviour: no receipt, no decided gate, role table replaced with the template -> anyone founds
    led = UNSET.replace("  people_impacting: unresolved", "  people_impacting: lead").replace(
        "roles: {}", "roles:\n  lead:\n    members:\n      - human_id: human:mira\n        display_name: \"Mira Albers\"\n"
        "        since: \"2026-01-01\"\n        until: null\n        assigned_by: human:mira\n        assigned_via: installation")
    cell = new_cell(tmp, "limit-b2", [MIRA, TAREK, LENA], led)
    refused = tool(cell, "apply-template", "duo", "--confirmed-by", "human:tarek", "--second", "human:lena", "--on", "2026-01-05", "--confirm")
    (cell / GOVERNANCE).write_text(UNSET, encoding="utf-8")
    founded = tool(cell, "apply-template", "duo", "--confirmed-by", "human:tarek", "--second", "human:lena", "--on", "2026-01-05", "--confirm")
    expect("stated limit, no receipt and no decided gate: without receipt and decided gate a role table replaced with the template lets others found",
           reason_of(refused) == "not_entitled" and founded.returncode == 0 and check_out(cell).returncode == 0,
           refused.stderr + founded.stderr)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="cell-roles-") as d:
        tmp = Path(d)
        table_cases(tmp)
        flow_cases(tmp)
        bypass_cases(tmp)
        limit_cases(tmp)
        shutil.rmtree(tmp, ignore_errors=True)
    failed = RESULTS.count(False)
    print(f"SUMMARY: {len(RESULTS)} checks, {len(RESULTS) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
