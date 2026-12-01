#!/usr/bin/env python3
"""Team roles of this Cell: who may decide what, kept in one place.

The one leading place for role staffing is `.bcos/CELL-GOVERNANCE.yaml`
(schema 0.2, `schemas/teamcell-governance-profile.schema.md` and
`schemas/teamcell-cell-ownership.schema.md`). `TEAM-PROFILE.md` lists who is
on the Cell (`participants[]`) and points here with
`ownership_source: .bcos/CELL-GOVERNANCE.yaml`; its legacy owner fields are a
derived mirror this tool keeps in sync and that grants nothing.

Commands (plain python3, no PyYAML):

  show [--json] [--on DATE]
      the ten decision classes: gate under the selected profile, who may
      decide (a role's active members, the whole team, or nobody yet),
      four-eyes classes and the approved delivery targets.
  can-decide CLASS HUMAN [--second HUMAN] [--on DATE]
      exit 0 may decide; 3 not entitled; 4 nobody can decide yet (class
      unresolved or role without active member); 5 four eyes required and
      the second person is missing or not entitled.
  add-member ROLE HUMAN --display NAME --by HUMAN --via GATE [--since DATE]
  end-member ROLE HUMAN --by HUMAN --via GATE [--until DATE]
      change role staffing. A change is a people_impacting decision: it
      needs an accepted gate of that class decided by an entitled member,
      and nobody can add themselves. Ending a membership is effective for
      later decisions; earlier decisions stay attributable to that person.
  sync
      re-derive the TEAM-PROFILE.md mirror (legacy owner fields,
      decision_authority flags and the participant table).
  check
      validator rules for a schema 0.2 Cell (called by validate-cell.sh);
      prints FAIL:/WARN: lines and a SUMMARY line.
  upgrade [--confirm --confirmed-by ID]
      migrate a schema 0.1 Cell (one human per role, ownership kept twice)
      to schema 0.2 without granting any additional right: bound roles keep
      their one member, unbound roles stay empty, unresolved classes stay
      unresolved, and where TEAM-PROFILE.md and .bcos/CELL-GOVERNANCE.yaml
      disagree the affected class or role becomes unresolved / empty.
      Without --confirm it only prints the plan.

The light shape: alone or joint (same schema 0.2, no field added). A class
owned by `team` is decided alone (one team member) or, when it is listed in
`four_eyes_classes`, jointly (two different humans consent). Rules change
only by proposal and second consent, recorded as a people_impacting gate:

  rules [--json] [--for HUMAN] [--on DATE]
      per class alone / joint / delegated / unresolved, who is entitled,
      open rule proposals and open decisions (with --for: waiting for this
      person or for others) and the history of rule changes, newest first.
  propose-rule CLASS alone|joint --by HUMAN [--gate-id GATE-...] [--on DATE]
      first consent: writes the open gate human-gates/GATE-...-rule-....md.
  approve-rule GATE --by HUMAN [--agent AGENT] [--on DATE]
      second consent by a different entitled human: accepts the gate and
      rewrites only the four_eyes_classes line of .bcos/CELL-GOVERNANCE.yaml.
  reject-rule GATE --by HUMAN [--on DATE]
  withdraw-rule GATE --by HUMAN [--on DATE]      (the proposer only)
      the rule stays as it was.
  consent GATE --by HUMAN [--agent AGENT] [--on DATE]
      an ordinary open gate: for a joint class the first call records the
      first consent, a second, different entitled human accepts; for an
      alone class one entitled human accepts.
  apply-template duo|solo --confirmed-by HUMAN [--second HUMAN] [--confirm]
                          [--gate-id GATE-...] [--on DATE]
      the founding rules from templates/governance/. Without --confirm it
      prints every class that would change and writes nothing. It needs the
      role table (the installer writes it; otherwise copy
      .bcos/CELL-GOVERNANCE.yaml.template), and on a Cell that already runs
      on rules only humans entitled for people_impacting found anew.

--on is the day a consent, proposal or founding is recorded: never after
today, and never before the gate was created.

Agents prepare and carry out; only humans consent (--by is always
human:<id>). A refusal prints `REFUSED: <reason code>: <text>`.

Exit codes: 0 ok, 1 check failed, 2 usage, 3/4/5 see can-decide, 6 refused.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True

SCHEMA_VERSION = "0.2"
GOVERNANCE_REL = ".bcos/CELL-GOVERNANCE.yaml"
TEAM_PROFILE_REL = "TEAM-PROFILE.md"
RECEIPT_REL = ".installation/TEAMCELL-INSTALLATION-RECEIPT.yaml"
CLASSES = (
    "routine_work",
    "material_scope_change",
    "priority_change",
    "budget_change",
    "customer_promise",
    "legal_privacy",
    "people_impacting",
    "irreversible_action",
    "security_change",
    "external_visibility",
)
PROFILES = ("quick_build", "operating_team", "compliance_safety")
# Transcription of docs/teamcell-gate-matrix.md ("Matrix"): classes that need a
# Human Gate under each profile. The matrix document stays the canonical source.
GATED = {
    "quick_build": {"budget_change", "legal_privacy", "people_impacting", "irreversible_action",
                    "security_change", "external_visibility"},
    "operating_team": {"material_scope_change", "priority_change", "budget_change", "customer_promise",
                       "legal_privacy", "people_impacting", "irreversible_action"},
    "compliance_safety": set(CLASSES),
}
TEAM = "team"
UNRESOLVED = "unresolved"
RESERVED = {TEAM, UNRESOLVED, "null", "none"}
FOUNDING = ("installation", "migration")
DECIDED_GATE_STATES = ("accepted", "changes-requested", "rejected")
ROLE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
HUMAN_RE = re.compile(r"^human:[a-z0-9][a-z0-9._-]*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
EXIT_OK, EXIT_FAIL, EXIT_USAGE, EXIT_NOT_ENTITLED, EXIT_BLOCKED, EXIT_FOUR_EYES, EXIT_REFUSED = 0, 1, 2, 3, 4, 5, 6
# The light shape (alone or joint): one class is fixed, rules live in four_eyes_classes.
RULE_ALONE, RULE_JOINT, RULE_DELEGATED = "alone", "joint", "delegated"
FIXED_CLASS = "people_impacting"
GATE_ID_RE = re.compile(r"^GATE-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$")
TEMPLATES_REL = "templates/governance"
TEMPLATE_NAMES = ("duo", "solo")
# Stable reason codes of a refusal (schemas/teamcell-cell-ownership.schema.md "Reason codes";
# scripts/fixtures/rule-transitions.json holds one case per code).
REASONS = (
    "agent_cannot_consent", "invalid_human_id", "unknown_class", "fixed_rule", "class_unresolved", "class_delegated",
    "not_entitled", "needs_two_humans", "needs_one_human", "no_op", "duplicate_proposal", "gate_exists",
    "invalid_gate_id", "gate_not_found", "gate_not_open", "not_a_rule_change", "use_approve_rule", "self_consent",
    "use_withdraw_rule", "not_proposer", "role_unstaffed", "not_a_participant", "schema_not_0_2",
    "governance_format", "template_missing", "invalid_date", "use_apply_template", "governance_missing",
)


class Refused(Exception):
    """A refused change. `code` is one of REASONS for the rule commands; the earlier commands carry text only."""

    def __init__(self, message: str, code: Optional[str] = None):
        super().__init__(message)
        self.code = code


def refuse(code: str, message: str) -> None:
    raise Refused(message, code)


# --------------------------------------------------------------------------
# Small YAML subset (nested mappings, lists of scalars / mappings, flow [] {})
# --------------------------------------------------------------------------


def _split_flow(text: str) -> List[str]:
    parts, depth, quote, current = [], 0, "", ""
    for ch in text:
        if quote:
            current += ch
            if ch == quote:
                quote = ""
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(current.strip())
            current = ""
            continue
        current += ch
    if current.strip():
        parts.append(current.strip())
    return parts


def _scalar(raw: str) -> Any:
    value = raw.strip()
    if not value:
        return None
    if value[0] in "\"'" and value[-1] == value[0] and len(value) >= 2:
        inner = value[1:-1]
        return inner.replace('\\"', '"') if value[0] == '"' else inner.replace("''", "'")
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        return [_scalar(part) for part in _split_flow(inner)] if inner else []
    if value.startswith("{") and value.endswith("}"):
        inner = value[1:-1].strip()
        out: Dict[str, Any] = {}
        for part in _split_flow(inner):
            key, _, val = part.partition(":")
            out[key.strip()] = _scalar(val)
        return out
    if value in ("null", "~"):
        return None
    if value in ("true", "false"):
        return value == "true"
    return value


def _strip_comment(line: str) -> str:
    quote = ""
    for idx, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (idx == 0 or line[idx - 1] in " \t"):
            return line[:idx].rstrip()
    return line.rstrip()


def parse_yaml(text: str) -> Dict[str, Any]:
    lines: List[Tuple[int, str]] = []
    for raw in text.splitlines():
        stripped = _strip_comment(raw)
        if not stripped.strip() or stripped.strip() == "---":
            continue
        indent, body = len(stripped) - len(stripped.lstrip(" ")), stripped.strip()
        if lines:
            prev_indent, prev = lines[-1]
            prev_value = re.match(r"^(?:-\s+)?[^:]+?:\s+(\S.*)$", prev)
            # A folded plain scalar (as PyYAML writes long values): a deeper
            # line that is neither a key nor a list item continues the value.
            if (indent > prev_indent and prev_value and not prev_value.group(1).startswith(("[", "{", "|", ">"))
                    and not re.match(r"^[A-Za-z_][\w.-]*:(\s|$)", body) and not body.startswith("- ")):
                lines[-1] = (prev_indent, prev + " " + body)
                continue
        lines.append((indent, body))

    def is_item(s: str) -> bool:
        return s == "-" or s.startswith("- ")

    def block(i: int, indent: int) -> Tuple[Any, int]:
        if i >= len(lines):
            return {}, i
        if is_item(lines[i][1]):
            out: List[Any] = []
            while i < len(lines) and lines[i][0] == indent and is_item(lines[i][1]):
                body = lines[i][1][1:].strip()
                if not body:
                    i += 1
                    if i < len(lines) and lines[i][0] > indent:
                        value, i = block(i, lines[i][0])
                        out.append(value)
                    else:
                        out.append(None)
                elif re.match(r"^[A-Za-z_][\w.-]*:(\s|$)", body):
                    lines[i] = (indent + 2, body)
                    value, i = block(i, indent + 2)
                    out.append(value)
                else:
                    out.append(_scalar(body))
                    i += 1
            return out, i
        mapping: Dict[str, Any] = {}
        while i < len(lines) and lines[i][0] == indent and not is_item(lines[i][1]):
            match = re.match(r"^([^:]+?):(?:\s+(.*))?$", lines[i][1])
            if not match:
                i += 1
                continue
            key, rest = match.group(1).strip().strip("\"'"), match.group(2)
            i += 1
            if rest is not None and rest.strip():
                mapping[key] = _scalar(rest)
            elif i < len(lines) and lines[i][0] > indent:
                mapping[key], i = block(i, lines[i][0])
            elif i < len(lines) and lines[i][0] == indent and is_item(lines[i][1]):
                mapping[key], i = block(i, indent)
            else:
                mapping[key] = None
        return mapping, i

    value, _ = block(0, lines[0][0] if lines else 0)
    return value if isinstance(value, dict) else {}


def split_frontmatter(text: str) -> Tuple[Optional[str], str]:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return None, text
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            return "".join(lines[1:idx]), "".join(lines[idx + 1:])
    return None, text


def _q(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value)
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _plain(value: Any) -> str:
    """Identifiers (role slugs, human:/agent: ids, enum values, paths) unquoted."""
    if value is None:
        return "null"
    text = str(value)
    if re.match(r"^[A-Za-z0-9_][A-Za-z0-9_.:/@+-]*$", text) and text not in ("true", "false", "null", "yes", "no"):
        return text
    return _q(text)


# --------------------------------------------------------------------------
# Model
# --------------------------------------------------------------------------


def today() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")


def norm_date(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text[:10] if DATE_RE.match(text[:10]) else None


class Cell:
    def __init__(self, root: Path):
        self.root = root
        gov_path = root / GOVERNANCE_REL
        self.gov_exists = gov_path.is_file()
        self.gov: Dict[str, Any] = parse_yaml(gov_path.read_text(encoding="utf-8")) if self.gov_exists else {}
        tp_path = root / TEAM_PROFILE_REL
        self.tp_text = tp_path.read_text(encoding="utf-8") if tp_path.is_file() else ""
        fm, _ = split_frontmatter(self.tp_text)
        self.tp: Dict[str, Any] = parse_yaml(fm) if fm else {}
        receipt = root / RECEIPT_REL
        self.receipt: Dict[str, Any] = parse_yaml(receipt.read_text(encoding="utf-8")) if receipt.is_file() else {}

    @property
    def schema(self) -> Optional[str]:
        value = self.gov.get("schema_version")
        return str(value) if value is not None else None

    def participants(self) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for row in self.tp.get("participants") or []:
            if isinstance(row, dict) and row.get("human_id"):
                out[str(row["human_id"])] = row
        return out

    def participant_active(self, human: str, on: str) -> bool:
        row = self.participants().get(human)
        if row is None:
            return False
        left = norm_date(row.get("left_at"))
        return left is None or on <= left

    def roles(self) -> Dict[str, Dict[str, Any]]:
        roles = self.gov.get("roles")
        return roles if isinstance(roles, dict) else {}

    def members(self, role: str) -> List[Dict[str, Any]]:
        entry = self.roles().get(role)
        if not isinstance(entry, dict):
            return []
        return [m for m in (entry.get("members") or []) if isinstance(m, dict)]

    def owner_of(self, cls: str) -> str:
        value = (self.gov.get("decision_owner_roles") or {}).get(cls)
        return str(value) if value else UNRESOLVED

    def four_eyes(self) -> List[str]:
        value = self.gov.get("four_eyes_classes") or []
        return [str(v) for v in value] if isinstance(value, list) else []

    def profile(self) -> Optional[str]:
        value = self.gov.get("governance_profile")
        return str(value) if value else None


def member_active(member: Dict[str, Any], on: str, strict_before: bool = False) -> bool:
    since = norm_date(member.get("since"))
    until = norm_date(member.get("until"))
    if since is None:
        return False
    if strict_before and str(member.get("assigned_via")) not in FOUNDING:
        if not since < on:
            return False
    elif since > on:
        return False
    return until is None or on <= until


def deciders(cell: Cell, cls: str, on: str, strict_before: bool = False) -> Tuple[str, List[str]]:
    """(state, entitled humans) for a decision class on a date.
    state: team | role:<slug> | unresolved | unbound:<slug>"""
    owner = cell.owner_of(cls)
    if owner == UNRESOLVED:
        return UNRESOLVED, []
    if owner == TEAM:
        return TEAM, sorted(h for h in cell.participants() if cell.participant_active(h, on))
    humans = sorted({str(m.get("human_id")) for m in cell.members(owner)
                     if m.get("human_id") and member_active(m, on, strict_before)
                     and cell.participant_active(str(m.get("human_id")), on)})
    return (f"role:{owner}" if humans else f"unbound:{owner}"), humans


def can_decide(cell: Cell, cls: str, human: str, on: str, second: Optional[str] = None,
               strict_before: bool = False, need_second: bool = True) -> Tuple[int, str]:
    if cls not in CLASSES:
        return EXIT_USAGE, f"unknown decision class {cls!r}"
    state, humans = deciders(cell, cls, on, strict_before)
    if state == UNRESOLVED:
        return EXIT_BLOCKED, (f"{cls}: no role is chosen for this class (unresolved). Only this action waits; "
                              "nobody else decides in its place.")
    if state.startswith("unbound:"):
        return EXIT_BLOCKED, (f"{cls}: role '{state.split(':', 1)[1]}' has no active member on {on}. Only this "
                              "action waits; nobody else decides in its place.")
    who = "every active team member" if state == TEAM else f"active members of role '{state.split(':', 1)[1]}'"
    if human not in humans:
        return EXIT_NOT_ENTITLED, f"{human} is not entitled to decide {cls} on {on} (entitled: {who})."
    if cls in cell.four_eyes() and need_second:
        if not second or second == human:
            return EXIT_FOUR_EYES, f"{cls} needs four eyes: a second, different entitled person ({who})."
        if second not in humans:
            return EXIT_FOUR_EYES, f"{second} is not entitled to be the second decider for {cls} on {on}."
    return EXIT_OK, f"{human} may decide {cls} on {on} ({who}{'; four eyes satisfied' if cls in cell.four_eyes() and need_second else ''})."


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------


def dump_governance(gov: Dict[str, Any], header: bool = True) -> str:
    out: List[str] = []
    if header:
        out += [
            "# .bcos/CELL-GOVERNANCE.yaml - the one place this Cell keeps its team roles.",
            "# Contract: schemas/teamcell-governance-profile.schema.md (schema 0.2) and",
            "# schemas/teamcell-cell-ownership.schema.md. Who may decide what:",
            "#   python3 scripts/cell-roles.py show",
            "# Change role staffing with scripts/cell-roles.py add-member / end-member",
            "# (a people_impacting decision; nobody can add themselves).",
        ]
    out.append(f'schema_version: "{SCHEMA_VERSION}"')
    out.append(f"governance_profile: {_plain(gov.get('governance_profile'))}")
    out.append(f"legacy_unresolved: {_q(bool(gov.get('legacy_unresolved')))}")
    out.append(f"cell_owner_role: {_plain(gov.get('cell_owner_role'))}")
    out.append("decision_owner_roles:")
    dor = gov.get("decision_owner_roles") or {}
    for cls in CLASSES:
        out.append(f"  {cls}: {_plain(dor.get(cls) or UNRESOLVED)}")
    roles = gov.get("roles") or {}
    if not roles:
        out.append("roles: {}")
    else:
        out.append("roles:")
        for role in sorted(roles):
            members = (roles[role] or {}).get("members") or []
            if not members:
                out.append(f"  {role}:")
                out.append("    members: []")
                continue
            out.append(f"  {role}:")
            out.append("    members:")
            for m in members:
                out.append(f"      - human_id: {_plain(m.get('human_id'))}")
                out.append(f"        display_name: {_q(m.get('display_name'))}")
                out.append(f"        since: {_q(norm_date(m.get('since')))}")
                out.append(f"        until: {_q(norm_date(m.get('until')))}")
                out.append(f"        assigned_by: {_plain(m.get('assigned_by'))}")
                out.append(f"        assigned_via: {_plain(m.get('assigned_via'))}")
    fe = gov.get("four_eyes_classes") or []
    out.append("four_eyes_classes: [" + ", ".join(str(c) for c in fe) + "]")
    targets = gov.get("delivery_targets") or []
    if not targets:
        out.append("delivery_targets: []")
    else:
        out.append("delivery_targets:")
        for t in targets:
            out.append(f"  - id: {_plain(t.get('id'))}")
            for key in ("release_path", "audience"):
                out.append(f"    {key}: {_q(t.get(key))}")
            out.append(f"    approved_by: {_plain(t.get('approved_by'))}")
            out.append(f"    approved_via: {_plain(t.get('approved_via'))}")
            out.append(f"    approved_at: {_q(norm_date(t.get('approved_at')))}")
    out.append(f"selected_at: {_q(norm_date(gov.get('selected_at')))}")
    out.append(f"selected_by: {_plain(gov.get('selected_by'))}")
    rec = gov.get("profile_recommendation")
    if isinstance(rec, dict) and rec:
        out.append("profile_recommendation:")
        for key in ("recommended_profile", "status", "rationale", "recorded_at", "recorded_by", "confirming_gate"):
            value = rec.get(key)
            out.append(f"  {key}: {_q(value) if key in ('rationale', 'recorded_at') else _plain(value)}")
    else:
        out.append("profile_recommendation: null")
    up = gov.get("upgraded_from")
    if isinstance(up, dict) and up:
        out.append("upgraded_from:")
        out.append(f"  schema_version: {_q(up.get('schema_version'))}")
        out.append(f"  at: {_q(norm_date(up.get('at')))}")
        out.append(f"  by: {_plain(up.get('by'))}")
        notes = up.get("notes") or []
        if notes:
            out.append("  notes:")
            for note in notes:
                out.append(f"    - {_q(note)}")
        else:
            out.append("  notes: []")
    else:
        out.append("upgraded_from: null")
    return "\n".join(out) + "\n"


def resolution(cell: Cell, on: str) -> Dict[str, Any]:
    profile = cell.profile()
    rows = []
    for cls in CLASSES:
        state, humans = deciders(cell, cls, on)
        gated = None if profile not in GATED else cls in GATED[profile]
        rows.append({"class": cls, "owner": cell.owner_of(cls), "state": state.split(":", 1)[0],
                     "entitled": humans, "gate_required": gated, "four_eyes": cls in cell.four_eyes()})
    return {
        "schema_version": cell.schema,
        "governance_profile": profile,
        "cell_owner_role": cell.gov.get("cell_owner_role"),
        "date": on,
        "classes": rows,
        "roles": {role: [{"human_id": m.get("human_id"), "display_name": m.get("display_name"),
                          "since": norm_date(m.get("since")), "until": norm_date(m.get("until")),
                          "active": member_active(m, on)} for m in cell.members(role)]
                  for role in sorted(cell.roles())},
        "delivery_targets": [{k: t.get(k) for k in ("id", "release_path", "audience")}
                             for t in (cell.gov.get("delivery_targets") or []) if isinstance(t, dict)],
    }


def render_show(cell: Cell, on: str) -> str:
    data = resolution(cell, on)
    names = {h: (row.get("display_name") or h) for h, row in cell.participants().items()}
    lines = [f"Team roles ({GOVERNANCE_REL}, schema {data['schema_version']}) on {on}",
             f"Governance profile: {data['governance_profile'] or 'not selected (legacy_unresolved)'}"]
    lines.append(f"Default role: {data['cell_owner_role'] or 'none - no global owner; each class names its own'}")
    lines.append("")
    lines.append(f"{'decision class':<22} {'gate':<5} {'decided by':<26} entitled now")
    for row in data["classes"]:
        gate = "?" if row["gate_required"] is None else ("yes" if row["gate_required"] else "no")
        owner = row["owner"]
        who = ", ".join(names.get(h, h) for h in row["entitled"])
        if row["state"] == UNRESOLVED:
            who = "nobody yet - unresolved (only this action waits)"
        elif row["state"] == "unbound":
            who = f"nobody yet - role '{owner}' has no active member"
        decided = "whole team" if owner == TEAM else (f"role {owner}" if owner != UNRESOLVED else "-")
        if row["four_eyes"]:
            decided += " (4 eyes)"
        lines.append(f"{row['class']:<22} {gate:<5} {decided:<26} {who}")
    lines.append("")
    if data["delivery_targets"]:
        lines.append("Approved delivery targets (routine delivery there needs no new decision):")
        for t in data["delivery_targets"]:
            lines.append(f"  - {t['id']}: {t['release_path']} -> {t['audience']}")
    else:
        lines.append("Approved delivery targets: none recorded yet.")
    lines.append("")
    lines.append(f"Change who decides: once, in {GOVERNANCE_REL} (roles, decision_owner_roles);")
    lines.append("staffing changes via scripts/cell-roles.py add-member / end-member.")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------
# TEAM-PROFILE.md mirror
# --------------------------------------------------------------------------

OWNERSHIP_KEYS = ("cell_owner_role", "decision_owner_roles", "role_bindings")


def mirror(cell: Cell, on: str) -> Dict[str, Any]:
    owner_role = cell.gov.get("cell_owner_role")
    active = []
    if owner_role:
        active = sorted({str(m["human_id"]) for m in cell.members(str(owner_role))
                         if m.get("human_id") and member_active(m, on)})
    single = active[0] if len(active) == 1 else None
    display = None
    if single:
        display = (cell.participants().get(single) or {}).get("display_name") or single
    return {"owner_humans": set(active), "decision_owner_id": single, "decision_owner_display": display}


def rewrite_team_profile(text: str, cell: Cell, on: str, drop_ownership: bool) -> str:
    fm, body = split_frontmatter(text)
    if fm is None:
        raise Refused("TEAM-PROFILE.md has no frontmatter")
    m = mirror(cell, on)
    out: List[str] = []
    skipping = False
    current_human: Optional[str] = None
    has_source = False
    for line in fm.splitlines():
        top = re.match(r"^([A-Za-z_][\w]*):", line)
        if top:
            skipping = False
            current_human = None
            key = top.group(1)
            if drop_ownership and key in OWNERSHIP_KEYS:
                skipping = True
                continue
            if key == "ownership_source":
                has_source = True
                out.append(f"ownership_source: {GOVERNANCE_REL}")
                continue
            if key == "participants" and not has_source:
                out.append(f"ownership_source: {GOVERNANCE_REL}")
                has_source = True
            if key == "decision_owner":
                out.append(f"decision_owner: {_q(m['decision_owner_display'])}")
                continue
            if key == "decision_owner_id":
                out.append(f"decision_owner_id: {_plain(m['decision_owner_id'])}")
                continue
            if key == "decision_owner_display":
                out.append(f"decision_owner_display: {_q(m['decision_owner_display'])}")
                continue
            out.append(line)
            continue
        if skipping:
            continue
        hm = re.match(r"^(\s*-?\s*)human_id:\s*(\S+)", line)
        if hm:
            current_human = hm.group(2).strip("\"'")
        da = re.match(r"^(\s*-?\s*)decision_authority:", line)
        if da and current_human:
            out.append(f"{da.group(1)}decision_authority: {'true' if current_human in m['owner_humans'] else 'false'}")
            continue
        out.append(line)
    if not has_source:
        out.append(f"ownership_source: {GOVERNANCE_REL}")
    new_body_lines = []
    for line in body.splitlines(keepends=True):
        row = re.match(r"^\|\s*`(human:[^`]+)`\s*\|(.*)\|\s*(yes|no)\s*\|\s*$", line.rstrip("\n"))
        if row:
            flag = "yes" if row.group(1) in m["owner_humans"] else "no"
            line = f"| `{row.group(1)}` |{row.group(2)}| {flag} |\n"
        new_body_lines.append(line)
    return "---\n" + "\n".join(out) + "\n---\n" + "".join(new_body_lines)


# --------------------------------------------------------------------------
# Check (schema 0.2)
# --------------------------------------------------------------------------


def gate_frontmatter(path: Path) -> Dict[str, Any]:
    fm, _ = split_frontmatter(path.read_text(encoding="utf-8"))
    return parse_yaml(fm) if fm else {}


def check_founding(cell: Cell, via: str, since: Optional[str], what: str, fails: List[str], warns: List[str],
                   founded_at: Optional[str] = None) -> None:
    if founded_at and since is not None and since > founded_at:
        # After a founding template, nothing is founded again: a later entry needs a gate.
        fails.append(f"{what}: provenance '{via}' but dated {since}, after the team rules were founded on {founded_at} "
                     "(a later change needs an accepted gate)")
    if via == "installation":
        installed = norm_date(cell.receipt.get("installed_at"))
        if installed is None:
            warns.append(f"{what}: provenance 'installation' cannot be verified (no installation receipt)")
        elif since is not None and since > installed:
            fails.append(f"{what}: provenance 'installation' but dated {since}, after the install on {installed}")
    elif via == "migration":
        up = cell.gov.get("upgraded_from") or {}
        at = norm_date(up.get("at")) if isinstance(up, dict) else None
        if at is None:
            fails.append(f"{what}: provenance 'migration' but {GOVERNANCE_REL} records no upgraded_from")
        elif since is not None and since > at:
            fails.append(f"{what}: provenance 'migration' but dated {since}, after the upgrade on {at}")


def check_gate_backed(cell: Cell, via: str, by: str, cls: str, subject: Optional[str], what: str,
                      fails: List[str]) -> None:
    gate_path = cell.root / via
    if not (via.startswith("human-gates/") and gate_path.is_file()):
        fails.append(f"{what}: assigned_via/approved_via '{via}' is neither installation, migration nor an existing human-gates/ file")
        return
    gate = gate_frontmatter(gate_path)
    if str(gate.get("decision_class")) != cls:
        fails.append(f"{what}: gate {via} has decision_class {gate.get('decision_class')!r}, expected {cls}")
    if str(gate.get("gate_status")) != "accepted":
        fails.append(f"{what}: gate {via} is not accepted (gate_status {gate.get('gate_status')!r})")
    decided_by = gate.get("decided_by")
    decided_at = norm_date(gate.get("decided_at"))
    if str(decided_by) != by:
        fails.append(f"{what}: gate {via} was decided by {decided_by!r}, not by {by}")
    if subject and (str(decided_by) == subject or str(gate.get("second_decided_by")) == subject):
        fails.append(f"{what}: self-assignment - {subject} decided the gate that grants their own role")
    if decided_at:
        code, reason = can_decide(cell, cls, str(decided_by), decided_at, gate.get("second_decided_by"),
                                  strict_before=True)
        if code != EXIT_OK:
            fails.append(f"{what}: gate {via}: {reason}")
    else:
        fails.append(f"{what}: gate {via} lacks decided_at")


def run_check(cell: Cell) -> Tuple[List[str], List[str]]:
    fails: List[str] = []
    warns: List[str] = []
    gov = cell.gov
    g = GOVERNANCE_REL
    if cell.schema != SCHEMA_VERSION:
        fails.append(f"{g} schema_version {cell.schema!r} is not {SCHEMA_VERSION} (run python3 scripts/cell-roles.py upgrade)")
        return fails, warns
    profile = gov.get("governance_profile")
    legacy = gov.get("legacy_unresolved")
    if profile is not None and profile not in PROFILES:
        fails.append(f"{g} governance_profile {profile!r} is outside quick_build | operating_team | compliance_safety")
    if (profile is None) != (legacy is True):
        fails.append(f"{g} governance_profile null must pair with legacy_unresolved: true (and a profile with false)")
    if profile is not None and not (gov.get("selected_at") and gov.get("selected_by")):
        fails.append(f"{g} governance_profile is selected but selected_at/selected_by are missing")

    participants = cell.participants()
    roles = cell.roles()
    founded_at = latest_founding_day(cell)
    for role in roles:
        if not ROLE_RE.match(role) or role in RESERVED:
            fails.append(f"{g} role name '{role}' is not a snake_case slug or is reserved (team, unresolved)")
    owner_role = gov.get("cell_owner_role")
    if owner_role is not None and str(owner_role) not in roles:
        fails.append(f"{g} cell_owner_role '{owner_role}' has no entry under roles")

    dor = gov.get("decision_owner_roles")
    if not isinstance(dor, dict) or set(dor) != set(CLASSES):
        fails.append(f"{g} decision_owner_roles must hold exactly the ten decision classes")
        dor = dor if isinstance(dor, dict) else {}
    for cls, value in dor.items():
        if value not in (TEAM, UNRESOLVED) and str(value) not in roles:
            fails.append(f"{g} decision_owner_roles.{cls} names role '{value}' with no entry under roles")

    fe = gov.get("four_eyes_classes")
    if fe is None or not isinstance(fe, list):
        fails.append(f"{g} four_eyes_classes must be a list (empty when no class needs two people)")
    else:
        for cls in fe:
            if cls not in CLASSES:
                fails.append(f"{g} four_eyes_classes names unknown class '{cls}'")

    for role, entry in roles.items():
        members = (entry or {}).get("members") if isinstance(entry, dict) else None
        if members is None or not isinstance(members, list):
            fails.append(f"{g} roles.{role} lacks a members list (use members: [] for an empty role)")
            continue
        seen = set()
        for idx, member in enumerate(members):
            what = f"{g} roles.{role}.members[{idx}]"
            if not isinstance(member, dict):
                fails.append(f"{what} is not a mapping")
                continue
            human = str(member.get("human_id") or "")
            if not HUMAN_RE.match(human):
                fails.append(f"{what} human_id {human!r} is not human:<id>")
                continue
            if human not in participants:
                fails.append(f"{what} {human} is not registered in TEAM-PROFILE.md participants")
            since = norm_date(member.get("since"))
            until = norm_date(member.get("until"))
            if since is None:
                fails.append(f"{what} lacks a since date")
            if member.get("until") is not None and until is None:
                fails.append(f"{what} until {member.get('until')!r} is not a date")
            if since and until and until < since:
                fails.append(f"{what} until {until} lies before since {since}")
            key = (human, since)
            if key in seen:
                fails.append(f"{what} duplicates an earlier membership of {human}")
            seen.add(key)
            by = str(member.get("assigned_by") or "")
            via = str(member.get("assigned_via") or "")
            if not HUMAN_RE.match(by):
                fails.append(f"{what} assigned_by {by!r} is not human:<id> (an agent never assigns roles on its own)")
            if via in FOUNDING:
                check_founding(cell, via, since, what, fails, warns, founded_at)
            else:
                if by == human:
                    fails.append(f"{what} self-assignment: {human} assigned their own role")
                check_gate_backed(cell, via, by, "people_impacting", human, what, fails)

    for idx, target in enumerate(gov.get("delivery_targets") or []):
        what = f"{g} delivery_targets[{idx}]"
        if not isinstance(target, dict):
            fails.append(f"{what} is not a mapping")
            continue
        for key in ("id", "release_path", "audience", "approved_by", "approved_via", "approved_at"):
            if not target.get(key):
                fails.append(f"{what} lacks {key}")
        by = str(target.get("approved_by") or "")
        via = str(target.get("approved_via") or "")
        if by and by not in participants:
            fails.append(f"{what} approved_by {by} is not a registered participant")
        if via in FOUNDING:
            check_founding(cell, via, norm_date(target.get("approved_at")), what, fails, warns, founded_at)
        elif via:
            check_gate_backed(cell, via, by, "external_visibility", None, what, fails)

    # TEAM-PROFILE.md: one leading place, mirror only
    tp = cell.tp
    if str(tp.get("ownership_source") or "") != GOVERNANCE_REL:
        fails.append(f"TEAM-PROFILE.md lacks ownership_source: {GOVERNANCE_REL} (a schema 0.2 Cell keeps roles in one place)")
    for key in OWNERSHIP_KEYS:
        if key in tp:
            fails.append(f"TEAM-PROFILE.md still carries a second copy of {key}; roles live only in {g} (python3 scripts/cell-roles.py upgrade)")
    m = mirror(cell, today())
    if "decision_owner_id" in tp and tp.get("decision_owner_id") != m["decision_owner_id"]:
        fails.append("TEAM-PROFILE.md decision_owner_id drifts from the mirror of cell_owner_role (python3 scripts/cell-roles.py sync)")
    for human, row in participants.items():
        if "decision_authority" in row and bool(row.get("decision_authority")) != (human in m["owner_humans"]):
            fails.append(f"TEAM-PROFILE.md decision_authority of {human} drifts from the mirror of cell_owner_role (python3 scripts/cell-roles.py sync)")
        left = row.get("left_at")
        if left is not None and norm_date(left) is None:
            fails.append(f"TEAM-PROFILE.md left_at of {human} is not a date")

    # Human gates: the decision names the real human (and the acting agent)
    up = gov.get("upgraded_from")
    cutoff = norm_date(up.get("at")) if isinstance(up, dict) else None
    gates_dir = cell.root / "human-gates"
    for path in sorted(gates_dir.glob("*.md")) if gates_dir.is_dir() else []:
        if path.name.upper().startswith(("TEMPLATE", "README")):
            continue
        gate = gate_frontmatter(path)
        if str(gate.get("kind")) != "human_gate":
            continue
        rel = f"human-gates/{path.name}"
        cls = str(gate.get("decision_class") or "")
        status = str(gate.get("gate_status") or "")
        if cls not in CLASSES:
            continue
        if status == "open":
            owner = cell.owner_of(cls)
            role = str(gate.get("decision_owner_role") or "")
            if role and role != owner:
                fails.append(f"{rel} routes to decision_owner_role '{role}' but {g} names '{owner}' for {cls}")
            continue
        if status not in DECIDED_GATE_STATES:
            continue
        created = norm_date(gate.get("created"))
        required = cutoff is None or (created is not None and created >= cutoff)
        decided_by = gate.get("decided_by")
        decided_at = norm_date(gate.get("decided_at"))
        if not decided_by:
            (fails if required else warns).append(f"{rel} is decided ({status}) but names no decided_by human")
            continue
        if not decided_at:
            fails.append(f"{rel} names decided_by but no decided_at date")
            continue
        if created is None:
            warns.append(f"{rel} is decided but has no created date; its decided_at cannot be checked against it")
        elif decided_at < created:
            fails.append(f"{rel} was decided on {decided_at}, before it was created ({created}); a gate is decided on or after that day")
        if decided_at > today():
            fails.append(f"{rel} was decided on {decided_at}, after today ({today()}); a decision is recorded on the day it is taken")
        agent = gate.get("acting_agent_id")
        if agent is not None and not str(agent).startswith("agent:"):
            fails.append(f"{rel} acting_agent_id {agent!r} is not agent:<id>")
        # Accepting a joint class needs two people; one entitled person is enough to say no.
        code, reason = can_decide(cell, cls, str(decided_by), decided_at, gate.get("second_decided_by"),
                                  need_second=status == "accepted")
        if code != EXIT_OK:
            fails.append(f"{rel}: {reason}")
    check_rule_changes(cell, fails)
    check_owners_since_founding(cell, fails)
    return fails, warns


# --------------------------------------------------------------------------
# Upgrade 0.1 -> 0.2
# --------------------------------------------------------------------------


def plan_upgrade(cell: Cell, by: Optional[str], on: str) -> Tuple[Dict[str, Any], List[str]]:
    notes: List[str] = []
    gov_v01 = cell.gov if cell.gov_exists else {}
    tp_has = any(k in cell.tp for k in OWNERSHIP_KEYS)
    sources = []
    if cell.gov_exists:
        sources.append(("governance", gov_v01))
    if tp_has:
        sources.append(("team_profile", cell.tp))
    if not sources:
        notes.append("no ownership recorded anywhere: every class stays unresolved, no role is staffed")

    def pick(key: str) -> Any:
        values = [src.get(key) for _, src in sources if key in src]
        return values

    owner_values = [v for v in pick("cell_owner_role")]
    owner_role = owner_values[0] if owner_values else None
    if len({str(v) for v in owner_values}) > 1:
        notes.append(f"cell_owner_role differs between the two copies ({owner_values}); left null")
        owner_role = None

    dor: Dict[str, str] = {}
    for cls in CLASSES:
        values = [str((src.get("decision_owner_roles") or {}).get(cls) or UNRESOLVED) for _, src in sources
                  if isinstance(src.get("decision_owner_roles"), dict)]
        if not values:
            dor[cls] = UNRESOLVED
        elif len(set(values)) > 1:
            dor[cls] = UNRESOLVED
            notes.append(f"decision_owner_roles.{cls} differs between the two copies ({values}); now unresolved")
        else:
            value = values[0]
            if value in (TEAM,):
                notes.append(f"decision_owner_roles.{cls} named '{value}' in schema 0.1; now unresolved")
                value = UNRESOLVED
            dor[cls] = value

    participants = cell.participants()
    roles: Dict[str, Dict[str, Any]] = {}
    referenced = {v for v in dor.values() if v != UNRESOLVED}
    if owner_role:
        referenced.add(str(owner_role))
    binding_sets = [src.get("role_bindings") or {} for _, src in sources]
    all_roles = sorted(referenced | {r for b in binding_sets if isinstance(b, dict) for r in b})
    for role in all_roles:
        if not ROLE_RE.match(role) or role in RESERVED:
            notes.append(f"role '{role}' is not a valid slug; dropped (classes naming it become unresolved)")
            for cls, value in list(dor.items()):
                if value == role:
                    dor[cls] = UNRESOLVED
            continue
        found = [(b.get(role) or {}) for b in binding_sets if isinstance(b, dict) and role in b]
        humans = {str(f.get("human_id")) if f.get("human_id") else None for f in found}
        members: List[Dict[str, Any]] = []
        if len(humans) > 1:
            notes.append(f"role '{role}' is bound differently in the two copies ({sorted(h or 'null' for h in humans)}); left empty")
        elif found and found[0].get("human_id"):
            binding = found[0]
            human = str(binding["human_id"])
            if human not in participants:
                notes.append(f"role '{role}' was bound to {human}, who is not a registered participant; left empty")
            else:
                assigned_by = str(binding.get("bound_by") or "")
                if not HUMAN_RE.match(assigned_by):
                    assigned_by = by if by and HUMAN_RE.match(by) else human
                members.append({
                    "human_id": human,
                    "display_name": binding.get("display_name") or (participants[human].get("display_name")),
                    "since": norm_date(binding.get("bound_at")) or on,
                    "until": None,
                    "assigned_by": assigned_by,
                    "assigned_via": "migration",
                })
        roles[role] = {"members": members}
    if owner_role and str(owner_role) not in roles:
        owner_role = None

    profile = gov_v01.get("governance_profile")
    new = {
        "governance_profile": profile if profile in PROFILES else None,
        "legacy_unresolved": profile not in PROFILES,
        "cell_owner_role": owner_role,
        "decision_owner_roles": dor,
        "roles": roles,
        "four_eyes_classes": [],
        "delivery_targets": [],
        "selected_at": gov_v01.get("selected_at") if profile in PROFILES else None,
        "selected_by": gov_v01.get("selected_by") if profile in PROFILES else None,
        "profile_recommendation": gov_v01.get("profile_recommendation"),
        "upgraded_from": {"schema_version": str(gov_v01.get("schema_version") or "none"), "at": on, "by": by,
                          "notes": notes},
    }
    return new, notes


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".cell-roles-tmp")
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(tmp, path)


def cmd_upgrade(cell: Cell, args: argparse.Namespace) -> int:
    on = args.on or today()
    if cell.schema == SCHEMA_VERSION:
        print(f"{GOVERNANCE_REL} is already schema {SCHEMA_VERSION}; nothing to upgrade.")
        return EXIT_OK
    if not cell.tp_text:
        raise Refused("TEAM-PROFILE.md is missing; nothing can be upgraded")
    if args.confirm and not (args.confirmed_by and re.match(r"^(human|agent):", args.confirmed_by)):
        raise Refused("--confirm needs --confirmed-by human:<id> or agent:<id>")
    new, notes = plan_upgrade(cell, args.confirmed_by, on)
    print(f"Upgrade plan: schema {cell.schema or 'none'} -> {SCHEMA_VERSION} on {on}")
    print("No additional right is granted: bound roles keep their one member, unbound roles stay empty,")
    print("unresolved classes stay unresolved, conflicting copies resolve to unresolved/empty.")
    for cls in CLASSES:
        print(f"  {cls}: {new['decision_owner_roles'][cls]}")
    for role, entry in new["roles"].items():
        humans = ", ".join(m["human_id"] for m in entry["members"]) or "no member"
        print(f"  role {role}: {humans}")
    for note in notes:
        print(f"  note: {note}")
    print(f"  TEAM-PROFILE.md: ownership copy removed, ownership_source: {GOVERNANCE_REL}, mirror re-derived")
    if not args.confirm:
        print("Preview only - nothing written. Re-run with --confirm --confirmed-by <id>.")
        return EXIT_OK
    write_atomic(cell.root / GOVERNANCE_REL, dump_governance(new))
    upgraded = Cell(cell.root)
    write_atomic(cell.root / TEAM_PROFILE_REL, rewrite_team_profile(cell.tp_text, upgraded, on, drop_ownership=True))
    print(f"Written: {GOVERNANCE_REL}, {TEAM_PROFILE_REL}")
    return EXIT_OK


# --------------------------------------------------------------------------
# Staffing changes
# --------------------------------------------------------------------------


def require_v02(cell: Cell) -> None:
    if cell.schema != SCHEMA_VERSION:
        raise Refused(f"{GOVERNANCE_REL} is schema {cell.schema!r}; run python3 scripts/cell-roles.py upgrade first")


def cmd_add_member(cell: Cell, args: argparse.Namespace) -> int:
    require_v02(cell)
    on = args.since or today()
    if args.role in RESERVED or not ROLE_RE.match(args.role):
        raise Refused(f"role name {args.role!r} is not a snake_case slug or is reserved")
    if args.human == args.by:
        raise Refused("nobody can add themselves to a role (self-assignment)")
    if args.human not in cell.participants():
        raise Refused(f"{args.human} is not registered in TEAM-PROFILE.md participants; add the person there first")
    fails: List[str] = []
    check_gate_backed(cell, args.via, args.by, "people_impacting", args.human, "add-member", fails)
    if fails:
        raise Refused("; ".join(fails))
    gov = dict(cell.gov)
    roles = {k: {"members": list((v or {}).get("members") or [])} for k, v in cell.roles().items()}
    roles.setdefault(args.role, {"members": []})
    if any(str(m.get("human_id")) == args.human and member_active(m, on) for m in roles[args.role]["members"]):
        raise Refused(f"{args.human} is already an active member of {args.role}")
    roles[args.role]["members"].append({"human_id": args.human, "display_name": args.display, "since": on,
                                        "until": None, "assigned_by": args.by, "assigned_via": args.via})
    gov["roles"] = roles
    write_atomic(cell.root / GOVERNANCE_REL, dump_governance(gov))
    after = Cell(cell.root)
    write_atomic(cell.root / TEAM_PROFILE_REL, rewrite_team_profile(after.tp_text, after, today(), drop_ownership=False))
    print(f"{args.human} is a member of role {args.role} from {on} (decided by {args.by} in {args.via}).")
    return EXIT_OK


def cmd_end_member(cell: Cell, args: argparse.Namespace) -> int:
    require_v02(cell)
    until = args.until or today()
    if args.human == args.by:
        raise Refused("a change to one's own role is decided by someone else")
    fails: List[str] = []
    check_gate_backed(cell, args.via, args.by, "people_impacting", args.human, "end-member", fails)
    if fails:
        raise Refused("; ".join(fails))
    gov = dict(cell.gov)
    roles = {k: {"members": [dict(m) for m in ((v or {}).get("members") or [])]} for k, v in cell.roles().items()}
    hit = False
    for m in roles.get(args.role, {}).get("members", []):
        if str(m.get("human_id")) == args.human and member_active(m, until):
            m["until"] = until
            hit = True
    if not hit:
        raise Refused(f"{args.human} has no active membership in {args.role} on {until}")
    gov["roles"] = roles
    write_atomic(cell.root / GOVERNANCE_REL, dump_governance(gov))
    after = Cell(cell.root)
    write_atomic(cell.root / TEAM_PROFILE_REL, rewrite_team_profile(after.tp_text, after, today(), drop_ownership=False))
    print(f"{args.human}'s membership in {args.role} ends on {until}; earlier decisions stay attributable.")
    return EXIT_OK


# --------------------------------------------------------------------------
# The light shape: alone or joint
# --------------------------------------------------------------------------
# No field is added to .bcos/CELL-GOVERNANCE.yaml: "alone" is a class owned by
# `team`, "joint" is such a class listed in four_eyes_classes. A rule changes
# only through a people_impacting gate with two different humans; the gate
# carries a few additive frontmatter lines (rule_change_class, rule_change_to,
# first_consent_by, first_consent_at, withdrawn_by, rule_template,
# rule_template_four_eyes) that earlier kit versions ignore. After a founding,
# who decides a class changes through a people_impacting gate written by hand
# with owner_change_class / owner_change_to (check replays them).


def canonical_classes(classes: Any) -> List[str]:
    wanted = {str(c) for c in (classes or [])}
    return [c for c in CLASSES if c in wanted]


def rule_of(cell: Cell, cls: str) -> str:
    owner = cell.owner_of(cls)
    if owner == UNRESOLVED:
        return UNRESOLVED
    if owner != TEAM:
        return RULE_DELEGATED
    return RULE_JOINT if cls in cell.four_eyes() else RULE_ALONE


def light_shape(cell: Cell) -> bool:
    """The anchor is in place: team and rules are decided jointly by the team."""
    return cell.owner_of(FIXED_CLASS) == TEAM and FIXED_CLASS in cell.four_eyes()


def require_human(value: Optional[str], what: str) -> str:
    text = str(value or "")
    if text.startswith("agent:"):
        refuse("agent_cannot_consent", f"{what} {text} is an agent; agents prepare and carry out, only a human consents")
    if not HUMAN_RE.match(text):
        refuse("invalid_human_id", f"{what} {text!r} is not human:<id>")
    return text


def require_agent(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    if not re.match(r"^agent:[A-Za-z0-9][A-Za-z0-9._-]*$", str(value)):
        refuse("invalid_human_id", f"--agent {value!r} is not agent:<id>")
    return str(value)


def require_date(value: Optional[str]) -> str:
    on = value or today()
    if not DATE_RE.match(on):
        refuse("invalid_date", f"{on!r} is not a YYYY-MM-DD date")
    return on


def decision_date(value: Optional[str]) -> str:
    """The day a consent, proposal or founding is recorded: a date, and never after today."""
    on = require_date(value)
    if on > today():
        refuse("invalid_date", f"{on} lies after today ({today()}); a decision is recorded on the day it is taken, never ahead")
    return on


def not_before_created(gate: "Gate", on: str) -> None:
    created = norm_date(gate.get("created"))
    if created is None:
        refuse("invalid_date", f"{gate.id} has no created date (YYYY-MM-DD), so the day of a decision cannot be checked "
                               "against it; the gate states the day it was written before anyone decides it")
    if on < created:
        refuse("invalid_date", f"{on} lies before {gate.id} was created ({created}); a gate is decided on or after that day")


class Gate:
    """One human gate file, read as it is on disk."""

    def __init__(self, path: Path):
        self.path = path
        self.rel = f"human-gates/{path.name}"
        self.text = path.read_text(encoding="utf-8")
        fm, _ = split_frontmatter(self.text)
        self.fm: Dict[str, Any] = parse_yaml(fm) if fm else {}

    def get(self, key: str) -> Optional[str]:
        value = self.fm.get(key)
        return None if value is None or isinstance(value, (list, dict)) else str(value)

    @property
    def id(self) -> str:
        return self.get("id") or self.path.stem

    @property
    def status(self) -> str:
        return self.get("gate_status") or ""

    @property
    def cls(self) -> str:
        return self.get("decision_class") or ""

    @property
    def is_rule_change(self) -> bool:
        return self.get("rule_change_class") is not None


def all_gates(cell: Cell) -> List[Gate]:
    gates_dir = cell.root / "human-gates"
    out = []
    for path in sorted(gates_dir.glob("*.md")) if gates_dir.is_dir() else []:
        if path.name.upper().startswith(("TEMPLATE", "README")):
            continue
        gate = Gate(path)
        if gate.get("kind") == "human_gate":
            out.append(gate)
    return out


def find_gate(cell: Cell, gate_id: str) -> Gate:
    hits = [g for g in all_gates(cell) if gate_id in (g.id, g.path.stem) or g.path.stem.startswith(gate_id + "-")]
    if not hits:
        refuse("gate_not_found", f"no gate {gate_id} under human-gates/")
    if len(hits) > 1:
        refuse("gate_not_found", f"{gate_id} names {len(hits)} gates: {', '.join(g.rel for g in hits)}")
    return hits[0]


def next_gate_id(cell: Cell, on: str) -> str:
    prefix = f"GATE-{on.replace('-', '')}-"
    numbers = [0]
    for gate in all_gates(cell):
        for name in (gate.id, gate.path.stem):
            m = re.match(rf"^{re.escape(prefix)}(\d{{3}})(?:-|$)", name)
            if m:
                numbers.append(int(m.group(1)))
    return f"{prefix}{max(numbers) + 1:03d}"


def new_gate_id(cell: Cell, wanted: Optional[str], on: str) -> str:
    if wanted is None:
        return next_gate_id(cell, on)
    if not GATE_ID_RE.match(wanted):
        refuse("invalid_gate_id", f"{wanted!r} is not a gate ID (GATE-<date>-<number>)")
    if any(wanted in (g.id, g.path.stem) or g.path.stem.startswith(wanted + "-") for g in all_gates(cell)):
        refuse("gate_exists", f"a gate {wanted} already exists under human-gates/")
    return wanted


DECISION_LINES = ("decided_by", "decided_at", "acting_agent_id", "second_decided_by", "rule_change_class",
                  "rule_change_to", "first_consent_by", "first_consent_at", "withdrawn_by")


def set_frontmatter_lines(text: str, updates: List[Tuple[str, str]]) -> str:
    """Replace single-line frontmatter values, or add them after the gate's decision lines. Every other
    byte of the file stays as it is."""
    lines = text.splitlines(keepends=True)
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if not lines or lines[0].strip() != "---" or end is None:
        refuse("governance_format", "the gate file has no frontmatter")
    for key, value in updates:
        new = f"{key}: {value}\n"
        idx = next((i for i in range(1, end) if re.match(rf"^{re.escape(key)}:(\s|$)", lines[i])), None)
        if idx is not None:
            lines[idx] = new
            continue
        anchors = [i for i in range(1, end) if lines[i].split(":", 1)[0] in DECISION_LINES]
        at = (max(anchors) + 1) if anchors else end
        lines.insert(at, new)
        end += 1
    return "".join(lines)


def rewrite_four_eyes(text: str, classes: List[str]) -> str:
    """Rewrite only the four_eyes_classes entry (one flow line, canonical class order)."""
    lines = text.splitlines(keepends=True)
    idx = next((i for i, line in enumerate(lines) if re.match(r"^four_eyes_classes:", line)), None)
    if idx is None:
        refuse("governance_format", f"{GOVERNANCE_REL} has no four_eyes_classes line")
    end = idx + 1
    if not lines[idx].split(":", 1)[1].strip():
        while end < len(lines) and re.match(r"^\s*-\s", lines[end]):
            end += 1
    newline = "\r\n" if lines[idx].endswith("\r\n") else "\n"
    lines[idx:end] = ["four_eyes_classes: [" + ", ".join(classes) + "]" + newline]
    out = "".join(lines)
    if (parse_yaml(out).get("four_eyes_classes") or []) != classes:
        refuse("governance_format", f"{GOVERNANCE_REL} cannot be rewritten safely; fix the four_eyes_classes line by hand")
    return out


def display_of(cell: Cell, human: Optional[str]) -> str:
    row = cell.participants().get(str(human)) or {}
    return str(row.get("display_name") or human)


def render_gate(cell: Cell, gid: str, title: str, on: str, by: str, status: str, decision: List[Tuple[str, str]],
                additive: List[Tuple[str, str]], reviewers: List[str], body: str) -> str:
    """A gate file in the shape of human-gates/TEMPLATE.human-gate.md, written for the human who consents."""
    owner = cell.owner_of(FIXED_CLASS)
    _, humans = deciders(cell, FIXED_CLASS, on)
    single = humans[0] if len(humans) == 1 else None
    github = (cell.participants().get(by) or {}).get("github")
    out = ["---", "bcos_type: proposal", "kind: human_gate", "surface: human-gates", f"id: {gid}", f"title: {_q(title)}",
           f"status: {'accepted' if status == 'accepted' else 'draft'}", f"gate_status: {status}",
           "requires_human_decision: true", f"decision_class: {FIXED_CLASS}", f"decision_owner_role: {_plain(owner)}",
           f"decision_owner_id: {_plain(single)}", f"decision_owner_display: {_q(display_of(cell, single)) if single else 'null'}"]
    if reviewers:
        out.append("reviewer_ids:")
        out += [f"  - {h}" for h in reviewers]
    else:
        out.append("reviewer_ids: []")
    out += [f"{key}: {value}" for key, value in decision + additive]
    out += [f"created: {on}", f"created_by: {by}", "created_by_type: human", f"created_by_id: {by}",
            f"created_by_display: {_q(display_of(cell, by))}", f"created_by_github: {_plain(github)}",
            "on_behalf_of_human_id: null", "agent_id: null", "agent_model: human", "agent_capability_class: null", "---", ""]
    return "\n".join(out) + body


def rule_words(rule: str) -> str:
    return {RULE_ALONE: "alone (one team member decides)", RULE_JOINT: "jointly (two different team members consent)",
            RULE_DELEGATED: "by a role", UNRESOLVED: "by nobody yet (unresolved)"}[rule]


def open_rule_gates(cell: Cell) -> List[Gate]:
    return [g for g in all_gates(cell) if g.is_rule_change and g.status == "open"]


def rule_entitled(cell: Cell, on: str) -> List[str]:
    """The humans who may change rules on that day (the people_impacting mandate)."""
    return deciders(cell, FIXED_CLASS, on)[1]


def cmd_propose_rule(cell: Cell, args: argparse.Namespace) -> int:
    require_v02(cell)
    on = decision_date(args.on)
    by = require_human(args.by, "--by")
    cls, to = args.decision_class, args.rule
    if cls not in CLASSES:
        refuse("unknown_class", f"{cls!r} is not one of the ten decision classes")
    if cls == FIXED_CLASS:
        refuse("fixed_rule", f"{FIXED_CLASS} (team and rules) is the one rule that is not changed here; it protects all others")
    current = rule_of(cell, cls)
    if current == UNRESOLVED:
        refuse("class_unresolved", f"{cls} is unresolved: nobody decides it yet, so there is no rule to move")
    if current == RULE_DELEGATED:
        refuse("class_delegated", f"{cls} is decided by role '{cell.owner_of(cls)}'; alone or joint applies to classes the team decides")
    humans = rule_entitled(cell, on)
    if by not in humans:
        refuse("not_entitled", f"{by} is not entitled to change team rules ({FIXED_CLASS}) on {on}")
    if len(humans) < 2:
        refuse("needs_two_humans", "a rule changes by proposal and a second consent; only one entitled human is on the team")
    if current == to:
        refuse("no_op", f"{cls} is already decided {rule_words(to)}")
    for gate in open_rule_gates(cell):
        if gate.get("rule_change_class") == cls:
            refuse("duplicate_proposal", f"{gate.id} already proposes a rule change for {cls}; approve, reject or withdraw it first")
    gid = new_gate_id(cell, args.gate_id, on)
    title = f"Rule change: {cls} decided {'alone' if to == RULE_ALONE else 'jointly'}"
    body = (f"\n# {title}\n\n## TL;DR For Human Review\n\n"
            f"Proposal: from now on `{cls}` is decided **{rule_words(to)}**\ninstead of {rule_words(current)}.\n\n"
            f"## Context\n\n- Proposed by {display_of(cell, by)} (`{by}`) on {on}. The proposal is the first consent.\n"
            "- It takes effect only when a second, different team member approves. Until then the\n"
            "  current rule stays in force.\n"
            f"- The rule lives in `{GOVERNANCE_REL}` (`four_eyes_classes`); approving changes that one line.\n\n"
            f"## Options\n\n- Approve: `python3 scripts/cell-roles.py approve-rule {gid} --by human:<id>`\n"
            f"- Reject: `python3 scripts/cell-roles.py reject-rule {gid} --by human:<id>`\n"
            f"- Withdraw (the proposer): `python3 scripts/cell-roles.py withdraw-rule {gid} --by {by}`\n\n"
            "## Open Decisions For The Decision Owner\n\n- [ ] Approve or reject this rule change.\n")
    text = render_gate(cell, gid, title, on, by, "open",
                       [("decided_by", "null"), ("decided_at", "null"), ("acting_agent_id", "null"), ("second_decided_by", "null")],
                       [("rule_change_class", cls), ("rule_change_to", to), ("first_consent_by", by), ("first_consent_at", on)],
                       [h for h in humans if h != by], body)
    rel = f"human-gates/{gid}-rule-{cls.replace('_', '-')}-{to}.md"
    write_atomic(cell.root / rel, text)
    print(f"Proposed: {cls} decided {rule_words(to)} ({rel}). The current rule stays until a second, "
          f"different team member approves: python3 scripts/cell-roles.py approve-rule {gid} --by human:<id>")
    return EXIT_OK


def not_before_first_consent(gate: Gate, on: str) -> None:
    first_at = norm_date(gate.get("first_consent_at"))
    if first_at and on < first_at:
        refuse("invalid_date", f"{on} lies before the first consent to {gate.id} ({first_at})")


def open_rule_gate(cell: Cell, gate_id: str, on: str) -> Gate:
    gate = find_gate(cell, gate_id)
    if not gate.is_rule_change:
        refuse("not_a_rule_change", f"{gate.id} is not a rule change; use `consent` for an ordinary gate")
    if gate.status != "open":
        refuse("gate_not_open", f"{gate.id} is {gate.status or 'not open'}, not open")
    not_before_created(gate, on)
    not_before_first_consent(gate, on)
    return gate


def cmd_approve_rule(cell: Cell, args: argparse.Namespace) -> int:
    require_v02(cell)
    on = decision_date(args.on)
    by = require_human(args.by, "--by")
    agent = require_agent(args.agent)
    gate = open_rule_gate(cell, args.gate, on)
    first = gate.get("first_consent_by")
    cls, to = gate.get("rule_change_class") or "", gate.get("rule_change_to") or ""
    if by == first:
        refuse("self_consent", f"{by} proposed {gate.id}; the second consent comes from a different human")
    humans = rule_entitled(cell, on)
    if by not in humans:
        refuse("not_entitled", f"{by} is not entitled to change team rules ({FIXED_CLASS}) on {on}")
    if len(humans) < 2 or first not in humans:
        refuse("needs_two_humans", f"{gate.id} needs two entitled humans on {on}; the first consent ({first}) no longer counts "
                                   "or only one entitled human is on the team")
    if cls not in CLASSES or cls == FIXED_CLASS or to not in (RULE_ALONE, RULE_JOINT):
        refuse("fixed_rule", f"{gate.id} does not name a changeable class and rule ({cls!r} -> {to!r})")
    current = rule_of(cell, cls)
    if current == UNRESOLVED:
        refuse("class_unresolved", f"{cls} is unresolved now; {gate.id} cannot take effect (withdraw it)")
    if current == RULE_DELEGATED:
        refuse("class_delegated", f"{cls} is decided by a role now; {gate.id} cannot take effect (withdraw it)")
    if current == to:
        refuse("no_op", f"{cls} is already decided {rule_words(to)}; withdraw {gate.id}")
    joint = set(cell.four_eyes())
    joint = (joint | {cls}) if to == RULE_JOINT else (joint - {cls})
    gov_path = cell.root / GOVERNANCE_REL
    new_gov = rewrite_four_eyes(gov_path.read_text(encoding="utf-8"), canonical_classes(joint))
    new_gate = set_frontmatter_lines(gate.text, [("gate_status", "accepted"), ("decided_by", str(first)),
                                                 ("decided_at", on), ("acting_agent_id", agent or "null"),
                                                 ("second_decided_by", by)])
    write_atomic(gov_path, new_gov)
    write_atomic(gate.path, new_gate)
    print(f"Accepted: {cls} is decided {rule_words(to)} from {on} ({gate.rel}; consent of {first} and {by}).")
    return EXIT_OK


def cmd_reject_rule(cell: Cell, args: argparse.Namespace) -> int:
    require_v02(cell)
    on = decision_date(args.on)
    by = require_human(args.by, "--by")
    gate = open_rule_gate(cell, args.gate, on)
    if by == gate.get("first_consent_by"):
        refuse("use_withdraw_rule", f"{by} proposed {gate.id}; take it back with withdraw-rule")
    if by not in rule_entitled(cell, on):
        refuse("not_entitled", f"{by} is not entitled to change team rules ({FIXED_CLASS}) on {on}")
    write_atomic(gate.path, set_frontmatter_lines(gate.text, [("gate_status", "rejected"), ("decided_by", by), ("decided_at", on)]))
    print(f"Rejected: {gate.id}. The rule for {gate.get('rule_change_class')} stays as it was.")
    return EXIT_OK


def cmd_withdraw_rule(cell: Cell, args: argparse.Namespace) -> int:
    require_v02(cell)
    on = decision_date(args.on)
    by = require_human(args.by, "--by")
    gate = open_rule_gate(cell, args.gate, on)
    if by != gate.get("first_consent_by"):
        refuse("not_proposer", f"only the proposer ({gate.get('first_consent_by')}) withdraws {gate.id}; others reject it")
    write_atomic(gate.path, set_frontmatter_lines(gate.text, [("gate_status", "rejected"), ("decided_by", by), ("decided_at", on),
                                                              ("withdrawn_by", by)]))
    print(f"Withdrawn: {gate.id}. The rule for {gate.get('rule_change_class')} stays as it was.")
    return EXIT_OK


def cmd_consent(cell: Cell, args: argparse.Namespace) -> int:
    require_v02(cell)
    on = decision_date(args.on)
    by = require_human(args.by, "--by")
    agent = require_agent(args.agent)
    gate = find_gate(cell, args.gate)
    if gate.is_rule_change:
        refuse("use_approve_rule", f"{gate.id} is a rule change; use approve-rule, reject-rule or withdraw-rule")
    if gate.get("rule_template") is not None:
        refuse("use_apply_template", f"{gate.id} founds team rules (rule_template: {gate.get('rule_template')}); rules are "
                                     "founded by apply-template, never accepted by consents")
    if gate.status != "open":
        refuse("gate_not_open", f"{gate.id} is {gate.status or 'not open'}, not open")
    not_before_created(gate, on)
    cls = gate.cls
    if cls not in CLASSES:
        refuse("unknown_class", f"{gate.id} names decision_class {cls!r}, which is not one of the ten classes")
    state, humans = deciders(cell, cls, on)
    if state == UNRESOLVED:
        refuse("class_unresolved", f"{cls} is unresolved: only this decision waits, nobody decides in its place")
    if state.startswith("unbound:"):
        refuse("role_unstaffed", f"role '{state.split(':', 1)[1]}' has no active member on {on}: only this decision waits")
    if by not in humans:
        refuse("not_entitled", f"{by} is not entitled to decide {cls} on {on}")
    if cls not in cell.four_eyes():
        write_atomic(gate.path, set_frontmatter_lines(gate.text, [("gate_status", "accepted"), ("decided_by", by),
                                                                  ("decided_at", on), ("acting_agent_id", agent or "null")]))
        print(f"Accepted: {gate.id} ({cls} is decided alone; decided by {by} on {on}).")
        return EXIT_OK
    if len(humans) < 2:
        refuse("needs_two_humans", f"{cls} is decided jointly and only one entitled human is there on {on}: this decision waits")
    first = gate.get("first_consent_by")
    if first is None:
        write_atomic(gate.path, set_frontmatter_lines(gate.text, [("first_consent_by", by), ("first_consent_at", on)]))
        print(f"First consent recorded: {gate.id} ({cls} is decided jointly). It waits for a second, different entitled human.")
        return EXIT_OK
    not_before_first_consent(gate, on)
    if first == by:
        refuse("self_consent", f"{by} already gave the first consent to {gate.id}; the second comes from a different human")
    if first not in humans:
        refuse("needs_two_humans", f"the first consent to {gate.id} ({first}) no longer counts on {on}; it needs two entitled humans")
    write_atomic(gate.path, set_frontmatter_lines(gate.text, [("gate_status", "accepted"), ("decided_by", str(first)),
                                                              ("decided_at", on), ("acting_agent_id", agent or "null"),
                                                              ("second_decided_by", by)]))
    print(f"Accepted: {gate.id} ({cls}; consent of {first} and {by} on {on}).")
    return EXIT_OK


# -- the light view

def rules_view(cell: Cell, on: str, person: Optional[str] = None) -> Dict[str, Any]:
    active = sorted(h for h in cell.participants() if cell.participant_active(h, on))
    light = light_shape(cell)
    classes = []
    for cls in CLASSES:
        rule = rule_of(cell, cls)
        classes.append({"class": cls, "rule": rule, "fixed": bool(light and cls == FIXED_CLASS),
                        "owner": cell.owner_of(cls), "entitled": deciders(cell, cls, on)[1]})
    waiting: List[Dict[str, Any]] = []
    history: List[Dict[str, Any]] = []
    for gate in all_gates(cell):
        template = gate.get("rule_template")
        if gate.status == "open" and gate.cls in CLASSES:
            entitled = rule_entitled(cell, on) if gate.is_rule_change else deciders(cell, gate.cls, on)[1]
            first = gate.get("first_consent_by")
            waiting_for = [h for h in entitled if h != first]
            waiting.append({"kind": "rule_proposal" if gate.is_rule_change else "decision", "gate_id": gate.id,
                            "path": gate.rel, "title": gate.get("title"), "decision_class": gate.cls,
                            "rule_change_class": gate.get("rule_change_class"), "rule_change_to": gate.get("rule_change_to"),
                            "needs": 2 if gate.is_rule_change or gate.cls in cell.four_eyes() else 1,
                            "first_consent_by": first, "first_consent_at": norm_date(gate.get("first_consent_at")),
                            "waiting_for": waiting_for,
                            "waits": None if person is None else ("you" if person in waiting_for else "others")})
        elif gate.status in DECIDED_GATE_STATES and (gate.is_rule_change or template):
            history.append({"kind": "template" if template else "rule_change", "gate_id": gate.id, "path": gate.rel,
                            "class": gate.get("rule_change_class"), "to": gate.get("rule_change_to"), "template": template,
                            "outcome": "withdrawn" if gate.get("withdrawn_by") else gate.status,
                            "decided_by": gate.get("decided_by"), "second_decided_by": gate.get("second_decided_by"),
                            "decided_at": norm_date(gate.get("decided_at")), "acting_agent_id": gate.get("acting_agent_id")})
    history.sort(key=lambda h: (h["decided_at"] or "", h["gate_id"]), reverse=True)
    notes = []
    owner = cell.owner_of(FIXED_CLASS)
    if owner == UNRESOLVED:
        notes.append({"code": "rules_unresolved",
                      "text": f"{FIXED_CLASS} is unresolved: nobody can change team rules yet. A founding template "
                              "(apply-template) or a role decides who can."})
    elif light and len(active) < 2:
        notes.append({"code": "joint_unsatisfiable",
                      "text": "Only one person is on the team. Joint decisions cannot be taken and the rules cannot be "
                              "changed: both need two different humans, and nothing is decided alone in their place. "
                              "Way forward: a second person joins the team (TEAM-PROFILE.md participants); then joint "
                              "decisions and rule changes work again. This tool does not drop the joint rules for one "
                              "person; whether that should happen is an open decision for the humans responsible for the Cell."})
    elif not light and owner == TEAM and not cell.four_eyes() and len(active) >= 2:
        notes.append({"code": "joint_now_possible",
                      "text": "Two or more people are on the team: joint decisions are possible now. Nothing switched by "
                              "itself. Propose a class as joint (propose-rule <class> joint --by human:<id>; another person "
                              "approves), or take the duo rules for the whole team (apply-template duo --confirmed-by "
                              "human:<id> --second human:<id>), which also makes team and rules joint."})
    return {"schema_version": cell.schema, "date": on, "light_shape": light, "for": person,
            "team": [{"human_id": h, "display_name": display_of(cell, h)} for h in active],
            "classes": classes, "waiting": waiting, "history": history, "notes": notes}


def render_rules(cell: Cell, view: Dict[str, Any]) -> str:
    name = lambda h: display_of(cell, h)
    out = [f"Team rules ({GOVERNANCE_REL}, schema {view['schema_version']}) on {view['date']}",
           "Every decision is taken alone (one team member) or jointly (two different team members consent).",
           "Agents prepare and carry out; only a human on the team consents.",
           "Team: " + (", ".join(f"{t['display_name']} ({t['human_id']})" for t in view["team"]) or "nobody registered"), ""]
    groups = [(RULE_ALONE, "Alone - one team member decides"), (RULE_JOINT, "Joint - two different team members consent"),
              (RULE_DELEGATED, "Delegated - a role decides (shown, not changed here)"),
              (UNRESOLVED, "Unresolved - nobody decides yet; only these actions wait")]
    for rule, title in groups:
        rows = [c for c in view["classes"] if c["rule"] == rule]
        if not rows:
            continue
        out.append(f"{title}:")
        for c in rows:
            extra = " (fixed: this one rule protects all others)" if c["fixed"] else ""
            if rule == RULE_DELEGATED:
                extra = f" (role {c['owner']}: {', '.join(name(h) for h in c['entitled']) or 'no active member'})"
            out.append(f"  {c['class']}{extra}")
        out.append("")
    for note in view["notes"]:
        out += [f"Note: {note['text']}", ""]

    def line(w: Dict[str, Any]) -> str:
        if w["kind"] == "rule_proposal":
            what = f"rule change: {w['rule_change_class']} -> {w['rule_change_to']}, proposed by {name(w['first_consent_by'])}"
            how = f"approve-rule {w['gate_id']} --by human:<id>   (or reject-rule)"
        else:
            consent = f"first consent by {name(w['first_consent_by'])}" if w["first_consent_by"] else "no consent yet"
            what = f"{w['title'] or w['decision_class']} ({w['decision_class']}, needs {w['needs']}; {consent})"
            how = f"consent {w['gate_id']} --by human:<id>"
        who = ", ".join(name(h) for h in w["waiting_for"]) or "nobody entitled"
        return f"  {w['gate_id']}: {what}\n      waits for: {who}\n      python3 scripts/cell-roles.py {how}"

    if view["for"]:
        for key, title in (("you", f"Waiting for you ({name(view['for'])})"), ("others", "Waiting for others")):
            rows = [w for w in view["waiting"] if w["waits"] == key]
            out.append(f"{title}:" + ("" if rows else " nothing"))
            out += [line(w) for w in rows]
            out.append("")
    else:
        out.append("Waiting for a consent:" + ("" if view["waiting"] else " nothing"))
        out += [line(w) for w in view["waiting"]]
        out.append("")
    out.append("History of rule changes (newest first):" + ("" if view["history"] else " none"))
    for h in view["history"]:
        people = " and ".join(name(x) for x in (h["decided_by"], h["second_decided_by"]) if x)
        what = f"template {h['template']}" if h["kind"] == "template" else f"{h['class']} -> {h['to']}"
        agent = f"; carried out by {h['acting_agent_id']}" if h["acting_agent_id"] else ""
        out.append(f"  {h['decided_at']} {h['gate_id']}: {what} - {h['outcome']} ({people}{agent})")
    return "\n".join(out) + "\n"


# -- check: rule changes are backed by gates

def on_team_by(cell: Cell, human: str, day: str, skip: Optional[Gate] = None) -> Optional[str]:
    """Evidence in this Cell that `human` was on the team on or before `day`, or None. TEAM-PROFILE.md records
    when someone left, not when someone joined, so presence is read from what the person did: a consent or a
    decision on a gate, a gate they wrote, a role membership, an approved delivery target."""
    for gate in all_gates(cell):
        if skip is not None and gate.path == skip.path:
            continue
        decided_at = norm_date(gate.get("decided_at"))
        if decided_at and decided_at <= day and human in (gate.get("decided_by"), gate.get("second_decided_by")):
            return f"decided {gate.rel} on {decided_at}"
        first_at = norm_date(gate.get("first_consent_at"))
        if first_at and first_at <= day and gate.get("first_consent_by") == human:
            return f"consented to {gate.rel} on {first_at}"
        created = norm_date(gate.get("created"))
        if created and created <= day and gate.get("created_by") == human:
            return f"wrote {gate.rel} on {created}"
    for role in cell.roles():
        for m in cell.members(role):
            since = norm_date(m.get("since"))
            if str(m.get("human_id")) == human and since and since <= day:
                return f"member of role {role} since {since}"
    for target in cell.gov.get("delivery_targets") or []:
        at = norm_date(target.get("approved_at")) if isinstance(target, dict) else None
        if at and at <= day and isinstance(target, dict) and str(target.get("approved_by")) == human:
            return f"approved delivery target {target.get('id')} on {at}"
    return None


def solo_founder_problem(cell: Cell, gate: Gate) -> Optional[str]:
    """Why an accepted solo founding gate does not hold, or None: the solo rules are founded by the one human on
    the team, and only while there is exactly one, on decided_at. A participant counts as on the team that day
    when they had not left and the Cell shows them there on or before it (on_team_by); someone who joined later
    leaves no such trace, so a solo Cell that grew later stays valid. Limit: nor does someone who has not acted
    yet, so a hand-written solo founding in a fresh team of several people is not detected here."""
    at = norm_date(gate.get("decided_at"))
    first = gate.get("decided_by")
    if not at or not first:
        return None  # reported by the general gate rules
    if not cell.participant_active(first, at):
        return f"{gate.rel} founds the solo rules, but its decider {first} was not an active participant on {at}"
    others = []
    for human in sorted(cell.participants()):
        if human != first and cell.participant_active(human, at):
            trace = on_team_by(cell, human, at, skip=gate)
            if trace:
                others.append(f"{human} ({trace})")
    if others:
        return (f"{gate.rel} founds the solo rules, decided by {first} on {at}, but the team then had more than one "
                f"person: {'; '.join(others)}. The solo rules are founded by the one person on a team of one")
    return None


def founding_gates(cell: Cell) -> List[Tuple[str, str, Gate]]:
    """(decided_at, gate id, gate) of every accepted founding template that holds, in order of decision."""
    out = []
    for gate in all_gates(cell):
        template = gate.get("rule_template")
        if gate.status != "accepted" or template not in TEMPLATE_NAMES:
            continue
        if template == "solo" and solo_founder_problem(cell, gate):
            continue
        out.append((norm_date(gate.get("decided_at")) or "", gate.id, gate))
    return sorted(out, key=lambda d: (d[0], d[1]))


def rule_determinations(cell: Cell) -> List[Tuple[str, str, str, Dict[str, bool]]]:
    """(decided_at, gate id, gate path, {class: joint?}) for every accepted template that holds and every accepted
    rule change, in order."""
    out = []
    for at, gid, gate in founding_gates(cell):
        joint = set(canonical_classes(gate.fm.get("rule_template_four_eyes")))
        out.append((at, gid, gate.rel, {cls: cls in joint for cls in CLASSES}))
    for gate in all_gates(cell):
        if gate.status != "accepted" or gate.get("rule_template"):
            continue
        at = norm_date(gate.get("decided_at")) or ""
        if gate.is_rule_change and gate.get("rule_change_class") in CLASSES and gate.get("rule_change_to") in (RULE_ALONE, RULE_JOINT):
            out.append((at, gate.id, gate.rel, {str(gate.get("rule_change_class")): gate.get("rule_change_to") == RULE_JOINT}))
    return sorted(out, key=lambda d: (d[0], d[1]))


OWNER_CHANGE_KEYS = ("owner_change_class", "owner_change_to")


def owner_change_problems(gate: Gate) -> List[str]:
    """What is wrong with the owner change lines of a gate (empty: none, or the lines are absent). An owner change
    is a people_impacting gate with exactly the two additive frontmatter lines owner_change_class: <one class> and
    owner_change_to: team | <role-slug> | unresolved, written by hand under human-gates/TEMPLATE.human-gate.md."""
    present = [k for k in OWNER_CHANGE_KEYS if k in gate.fm]
    if not present:
        return []
    out = []
    if len(present) != len(OWNER_CHANGE_KEYS):
        out.append(f"{gate.rel} carries {present[0]} without {[k for k in OWNER_CHANGE_KEYS if k not in present][0]}; an owner "
                   "change names both")
    if gate.cls != FIXED_CLASS:
        out.append(f"{gate.rel} changes who decides a class but has decision_class {gate.cls!r}, not {FIXED_CLASS}")
    if gate.is_rule_change or gate.get("rule_template"):
        out.append(f"{gate.rel} mixes an owner change with a rule change or a founding; one kind of change per gate")
    cls, to = gate.fm.get("owner_change_class"), gate.fm.get("owner_change_to")
    if "owner_change_class" in gate.fm and not (isinstance(cls, str) and cls in CLASSES):
        out.append(f"{gate.rel} owner_change_class {cls!r} is not one decision class (one class per gate)")
    if "owner_change_to" in gate.fm and not (isinstance(to, str) and (to in (TEAM, UNRESOLVED) or (ROLE_RE.match(to) and to not in RESERVED))):
        out.append(f"{gate.rel} owner_change_to {to!r} is not team, unresolved or a role slug")
    return out


def check_owners_since_founding(cell: Cell, fails: List[str]) -> None:
    """After the latest founding template every class is decided by the team. Who decides a class changes after
    that only through an accepted people_impacting gate, decided later, whose frontmatter carries
    owner_change_class and owner_change_to (one class per gate); prose in a gate backs nothing. Replayed in order
    of decision, the role table must say what the last of them says. Only Cells with an accepted founding
    template (the light shape) are checked this way."""
    for gate in all_gates(cell):
        fails.extend(owner_change_problems(gate))
    founded = founding_gates(cell)
    if not founded:
        return
    t_at, t_id, t_gate = founded[-1]
    expected: Dict[str, Tuple[str, str]] = {cls: (TEAM, t_gate.rel) for cls in CLASSES}
    changes = []
    for gate in all_gates(cell):
        at = norm_date(gate.get("decided_at"))
        if (gate.status != "accepted" or not at or (at, gate.id) <= (t_at, t_id)
                or not all(k in gate.fm for k in OWNER_CHANGE_KEYS) or owner_change_problems(gate)):
            continue
        changes.append((at, gate.id, gate.rel, str(gate.fm["owner_change_class"]), str(gate.fm["owner_change_to"])))
    for _, _, rel, cls, owner in sorted(changes):
        expected[cls] = (owner, rel)
    for cls in CLASSES:
        owner, (want, rel) = cell.owner_of(cls), expected[cls]
        if owner != want:
            fails.append(f"{GOVERNANCE_REL} decision_owner_roles.{cls} is '{owner}', but the last accepted decision about "
                         f"it ({rel}) says '{want}': who decides {cls} was changed without a gate (it changes through an "
                         f"accepted {FIXED_CLASS} gate, decided after {t_gate.rel}, with the frontmatter lines "
                         f"owner_change_class: {cls} and owner_change_to: {owner})")


def latest_founding_day(cell: Cell) -> Optional[str]:
    founded = founding_gates(cell)
    return (founded[-1][0] or None) if founded else None


def check_rule_changes(cell: Cell, fails: List[str]) -> None:
    g = GOVERNANCE_REL
    for gate in all_gates(cell):
        template = gate.get("rule_template")
        if not (gate.is_rule_change or template):
            continue
        if gate.cls != FIXED_CLASS:
            fails.append(f"{gate.rel} changes team rules but has decision_class {gate.cls!r}, not {FIXED_CLASS}")
            continue
        if template is not None and template not in TEMPLATE_NAMES:
            fails.append(f"{gate.rel} rule_template {template!r} is not one of {', '.join(TEMPLATE_NAMES)}")
            continue
        if gate.is_rule_change:
            cls, to = gate.get("rule_change_class"), gate.get("rule_change_to")
            if cls not in CLASSES or cls == FIXED_CLASS:
                fails.append(f"{gate.rel} rule_change_class {cls!r} is not one of the nine changeable classes")
            if to not in (RULE_ALONE, RULE_JOINT):
                fails.append(f"{gate.rel} rule_change_to {to!r} is not alone | joint")
            first = gate.get("first_consent_by")
            if not HUMAN_RE.match(str(first or "")):
                fails.append(f"{gate.rel} first_consent_by {first!r} is not human:<id> (a proposal is a human's first consent)")
        if gate.status != "accepted":
            continue
        at = norm_date(gate.get("decided_at"))
        first, second = gate.get("decided_by"), gate.get("second_decided_by")
        if not at or not first:
            continue  # reported by the general gate rules
        if template == "solo":
            problem = solo_founder_problem(cell, gate)
            if problem:
                fails.append(problem)
            continue
        # A rule changes by two different entitled humans, whether or not people_impacting is itself joint.
        if gate.is_rule_change and gate.get("first_consent_by") != first:
            fails.append(f"{gate.rel} decided_by {first} is not its first_consent_by {gate.get('first_consent_by')}")
        if not second or second == first:
            fails.append(f"{gate.rel} changes team rules with one human ({first}); it needs two different entitled humans")
            continue
        for human in (first, second):
            code, reason = can_decide(cell, FIXED_CLASS, str(human), at, need_second=False)
            if code != EXIT_OK:
                fails.append(f"{gate.rel}: {reason}")
    expected: Dict[str, Tuple[bool, str]] = {}
    for _, _, rel, values in rule_determinations(cell):
        for cls, joint in values.items():
            expected[cls] = (joint, rel)
    current = set(cell.four_eyes())
    for cls in CLASSES:
        if cls not in expected or expected[cls][0] == (cls in current):
            continue
        joint, rel = expected[cls]
        fails.append(f"{g} four_eyes_classes {'does not list' if joint else 'lists'} {cls}, but the last accepted rule for it "
                     f"({rel}) says {RULE_JOINT if joint else RULE_ALONE}: the line was changed without a gate "
                     "(python3 scripts/cell-roles.py propose-rule)")


# -- founding templates

def founding_evidence(cell: Cell) -> List[str]:
    """What shows that this Cell already runs on rules. The role table, the decided gates and the installation
    receipt are read each on its own. Limit: a Cell without receipt and without a decided gate has only the role
    table itself; a table replaced with the all-unresolved template is then caught by the Git history alone."""
    out: List[str] = []
    resolved = [cls for cls in CLASSES if cell.owner_of(cls) != UNRESOLVED]
    if resolved:
        out.append(f"{GOVERNANCE_REL} names who decides {len(resolved)} class(es)")
    staffed = sorted(role for role in cell.roles() if cell.members(role))
    if staffed:
        out.append(f"{GOVERNANCE_REL} staffs role(s) {', '.join(staffed)}")
    decided = [g for g in all_gates(cell) if g.status in DECIDED_GATE_STATES]
    if decided:
        out.append(f"{len(decided)} decided gate(s) under human-gates/")
    receipt_gov = cell.receipt.get("governance") if isinstance(cell.receipt.get("governance"), dict) else {}
    owners = receipt_gov.get("decision_owner_roles") if isinstance(receipt_gov.get("decision_owner_roles"), dict) else {}
    roles = receipt_gov.get("roles") if isinstance(receipt_gov.get("roles"), dict) else {}
    if cell.receipt.get("governance_template"):
        out.append(f"the installation receipt ({RECEIPT_REL}) records a founding template")
    elif any(v not in (None, UNRESOLVED) for v in owners.values()) or any(
            isinstance(r, dict) and r.get("members") for r in roles.values()):
        out.append(f"the installation receipt ({RECEIPT_REL}) records who decides")
    return out


def template_adoption(cell: Cell, on: str) -> Dict[str, Any]:
    """Can this Cell take a founding template on that day, and who confirms it? (Used by the upgrade preview.)
    Without founding evidence the humans on the team found it; otherwise only humans entitled for
    people_impacting there (apply-template refuses everyone else with not_entitled)."""
    evidence = founding_evidence(cell)
    active = sorted(h for h in cell.participants() if cell.participant_active(h, on))
    if not evidence:
        return {"possible": bool(active), "evidence": [], "confirm_by": active, "owner": cell.owner_of(FIXED_CLASS)}
    state, humans = deciders(cell, FIXED_CLASS, on)
    return {"possible": bool(humans), "evidence": evidence, "confirm_by": humans, "owner": cell.owner_of(FIXED_CLASS),
            "state": state}


def load_template(cell: Cell, name: str) -> Dict[str, Any]:
    for base in (cell.root, Path(__file__).resolve().parents[1]):
        path = base / TEMPLATES_REL / f"{name}.CELL-GOVERNANCE.yaml"
        if path.is_file():
            data = parse_yaml(path.read_text(encoding="utf-8"))
            dor = data.get("decision_owner_roles")
            if not isinstance(dor, dict) or set(dor) != set(CLASSES) or any(v != TEAM for v in dor.values()) \
                    or not isinstance(data.get("four_eyes_classes"), list) \
                    or any(c not in CLASSES for c in data["four_eyes_classes"]):
                refuse("template_missing", f"{TEMPLATES_REL}/{path.name} is not a light template (ten classes owned by team)")
            return data
    refuse("template_missing", f"{TEMPLATES_REL}/{name}.CELL-GOVERNANCE.yaml not found")
    return {}


def cmd_apply_template(cell: Cell, args: argparse.Namespace) -> int:
    on = decision_date(args.on)
    name = args.template
    by = require_human(args.confirmed_by, "--confirmed-by")
    second = require_human(args.second, "--second") if args.second is not None else None
    if not cell.gov_exists:
        # The installer always writes the role table first (every class unresolved); a missing file is never
        # read as "nothing decided yet".
        refuse("governance_missing", f"{GOVERNANCE_REL} does not exist. Rules are founded on the role table the installer "
                                     f"writes, or on a copy of {GOVERNANCE_REL}.template; a missing file is not read as "
                                     "'nothing decided yet'")
    if cell.schema != SCHEMA_VERSION:
        refuse("schema_not_0_2", f"{GOVERNANCE_REL} is schema {cell.schema!r}; run python3 scripts/cell-roles.py upgrade first")
    template = load_template(cell, name)
    active = sorted(h for h in cell.participants() if cell.participant_active(h, on))
    if name == "duo":
        if second is None:
            refuse("needs_two_humans", "the duo rules are founded by two different people on the team: add --second human:<id>")
        if second == by:
            refuse("self_consent", f"{by} cannot be both founders; the second consent comes from a different human")
    elif second is not None or len(active) != 1:
        refuse("needs_one_human", f"the solo rules are for a Cell with exactly one human ({len(active)} registered, "
                                  f"{'a second founder named' if second is not None else 'no second founder'}); "
                                  "with two or more use duo")
    for human in (by, second):
        if human is not None and human not in active:
            refuse("not_a_participant", f"{human} is not an active participant in {TEAM_PROFILE_REL}; register the person there first")
    evidence = founding_evidence(cell)
    if evidence:
        # A Cell that already runs on rules changes them only by people entitled for team and rules there.
        code, reason = can_decide(cell, FIXED_CLASS, by, on, second)
        if code == EXIT_OK and second is not None:
            code, reason = can_decide(cell, FIXED_CLASS, second, on, need_second=False)
        if code == EXIT_FOUR_EYES:
            refuse("needs_two_humans", reason)
        if code != EXIT_OK:
            refuse("not_entitled", f"this Cell already runs on rules ({'; '.join(evidence)}): {reason}")
    new = dict(cell.gov)
    new["cell_owner_role"] = None
    new["decision_owner_roles"] = {cls: TEAM for cls in CLASSES}
    new["four_eyes_classes"] = [str(c) for c in template["four_eyes_classes"]]
    joint = set(new["four_eyes_classes"])
    rows = []
    for cls in CLASSES:
        before = rule_of(cell, cls)
        after = RULE_JOINT if cls in joint else RULE_ALONE
        rows.append((cls, before, after, before != after or cell.owner_of(cls) != TEAM))
    owner_changes = cell.gov.get("cell_owner_role") is not None
    if not any(r[3] for r in rows) and not owner_changes:
        refuse("no_op", f"this Cell already runs on the {name} rules")
    gid = new_gate_id(cell, args.gate_id, on)
    rel = f"human-gates/{gid}-team-rules-{name}.md"
    print(f"Founding rules '{name}' on {on}, confirmed by {by}" + (f" and {second}" if second else "") + ":")
    for cls, before, after, changed in rows:
        mark = "" if changed else "   (unchanged)"
        if before == UNRESOLVED:
            mark = "   (was unresolved: this class gets a rule)"
        elif before == RULE_DELEGATED:
            mark = f"   (was decided by role '{cell.owner_of(cls)}')"
        fixed = ", fixed" if cls == FIXED_CLASS and after == RULE_JOINT else ""
        print(f"  {cls}: {before} -> {after}{fixed}{mark}")
    if owner_changes:
        print(f"  cell_owner_role: {cell.gov.get('cell_owner_role')} -> null (no global owner)")
    roles = [r for r in cell.roles()]
    if roles:
        print(f"  roles: {', '.join(sorted(roles))} stay recorded with their members; no class is decided by a role afterwards")
    print(f"  files: {GOVERNANCE_REL}, {rel} (the founding decision, accepted by "
          f"{'both founders' if second else 'the founder'}), {TEAM_PROFILE_REL} (mirror)")
    if not args.confirm:
        print("Preview only - nothing written. Re-run with --confirm.")
        return EXIT_OK
    title = f"Team rules: {name} template"
    lines = "".join(f"- `{cls}`: {rule_words(after)}{' - fixed' if cls == FIXED_CLASS and after == RULE_JOINT else ''}\n"
                    for cls, _, after, _ in rows)
    body = (f"\n# {title}\n\n## TL;DR For Human Review\n\n"
            f"Founding decision: this Cell runs on the `{name}` rules from {on}. Every decision is taken\n"
            "alone (one team member) or jointly (two different team members consent).\n\n"
            f"## Rules\n\n{lines}\n## Context\n\n"
            f"- Confirmed by {display_of(cell, by)} (`{by}`)" + (f" and {display_of(cell, second)} (`{second}`)" if second else "")
            + f" on {on}.\n- Rules change by proposal and a second consent: `python3 scripts/cell-roles.py propose-rule`.\n"
            "- Agents prepare and carry out; only a human on the team consents.\n")
    additive = [("rule_template", name), ("rule_template_four_eyes", "[" + ", ".join(new["four_eyes_classes"]) + "]")]
    if second:
        additive += [("first_consent_by", by), ("first_consent_at", on)]
    write_atomic(cell.root / GOVERNANCE_REL, dump_governance(new))
    after_cell = Cell(cell.root)
    gate_text = render_gate(after_cell, gid, title, on, by, "accepted",
                            [("decided_by", by), ("decided_at", on), ("acting_agent_id", "null"),
                             ("second_decided_by", second or "null")], additive, [], body)
    write_atomic(cell.root / rel, gate_text)
    if after_cell.tp_text:
        mirrored = rewrite_team_profile(after_cell.tp_text, after_cell, on, drop_ownership=False)
        if mirrored != after_cell.tp_text:
            write_atomic(cell.root / TEAM_PROFILE_REL, mirrored)
    print(f"Written: {GOVERNANCE_REL}, {rel}")
    return EXIT_OK


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Team roles of this Cell (.bcos/CELL-GOVERNANCE.yaml schema 0.2).")
    p.add_argument("--root", default=None, help="Cell root (default: this script's Cell)")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("show")
    s.add_argument("--json", action="store_true")
    s.add_argument("--on", default=None)
    c = sub.add_parser("can-decide")
    c.add_argument("decision_class")
    c.add_argument("human")
    c.add_argument("--second", default=None)
    c.add_argument("--on", default=None)
    a = sub.add_parser("add-member")
    a.add_argument("role")
    a.add_argument("human")
    a.add_argument("--display", required=True)
    a.add_argument("--by", required=True)
    a.add_argument("--via", required=True)
    a.add_argument("--since", default=None)
    e = sub.add_parser("end-member")
    e.add_argument("role")
    e.add_argument("human")
    e.add_argument("--by", required=True)
    e.add_argument("--via", required=True)
    e.add_argument("--until", default=None)
    sub.add_parser("sync")
    sub.add_parser("check")
    u = sub.add_parser("upgrade")
    u.add_argument("--confirm", action="store_true")
    u.add_argument("--confirmed-by", default=None)
    u.add_argument("--on", default=None)
    r = sub.add_parser("rules")
    r.add_argument("--json", action="store_true")
    r.add_argument("--for", dest="person", default=None)
    r.add_argument("--on", default=None)
    pr = sub.add_parser("propose-rule")
    pr.add_argument("decision_class")
    pr.add_argument("rule", choices=[RULE_ALONE, RULE_JOINT])
    pr.add_argument("--by", required=True)
    pr.add_argument("--gate-id", default=None)
    pr.add_argument("--on", default=None)
    for name, with_agent in (("approve-rule", True), ("reject-rule", False), ("withdraw-rule", False), ("consent", True)):
        g = sub.add_parser(name)
        g.add_argument("gate")
        g.add_argument("--by", required=True)
        g.add_argument("--on", default=None)
        if with_agent:
            g.add_argument("--agent", default=None)
    t = sub.add_parser("apply-template")
    t.add_argument("template", choices=list(TEMPLATE_NAMES))
    t.add_argument("--confirmed-by", required=True)
    t.add_argument("--second", default=None)
    t.add_argument("--confirm", action="store_true")
    t.add_argument("--gate-id", default=None)
    t.add_argument("--on", default=None)
    return p


def main(argv: List[str]) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[1]
    cell = Cell(root)
    try:
        if args.cmd == "show":
            on = args.on or today()
            if args.json:
                print(json.dumps(resolution(cell, on), indent=2))
            else:
                sys.stdout.write(render_show(cell, on))
            return EXIT_OK
        if args.cmd == "can-decide":
            code, reason = can_decide(cell, args.decision_class, args.human, args.on or today(), args.second)
            print(reason)
            return code
        if args.cmd == "add-member":
            return cmd_add_member(cell, args)
        if args.cmd == "end-member":
            return cmd_end_member(cell, args)
        if args.cmd == "sync":
            require_v02(cell)
            write_atomic(root / TEAM_PROFILE_REL, rewrite_team_profile(cell.tp_text, cell, today(), drop_ownership=False))
            print("TEAM-PROFILE.md mirror re-derived from " + GOVERNANCE_REL)
            return EXIT_OK
        if args.cmd == "check":
            if not cell.gov_exists:
                print("SUMMARY: no .bcos/CELL-GOVERNANCE.yaml yet (pre-configuration)")
                return EXIT_OK
            fails, warns = run_check(cell)
            for line in fails:
                print(f"FAIL: {line}")
            for line in warns:
                print(f"WARN: {line}")
            print(f"SUMMARY: team roles schema {cell.schema}: {len(fails)} failure(s), {len(warns)} warning(s)")
            return EXIT_FAIL if fails else EXIT_OK
        if args.cmd == "upgrade":
            return cmd_upgrade(cell, args)
        if args.cmd == "rules":
            if not cell.gov_exists:
                print(json.dumps({"configured": False}) if args.json else
                      f"No {GOVERNANCE_REL} yet (pre-configuration): no rules to show. Copy {GOVERNANCE_REL}.template "
                      f"to {GOVERNANCE_REL}, then found the rules with apply-template.")
                return EXIT_OK
            require_v02(cell)
            person = require_human(args.person, "--for") if args.person is not None else None
            view = rules_view(cell, require_date(args.on), person)
            sys.stdout.write(json.dumps(view, indent=2) + "\n" if args.json else render_rules(cell, view))
            return EXIT_OK
        commands = {"propose-rule": cmd_propose_rule, "approve-rule": cmd_approve_rule, "reject-rule": cmd_reject_rule,
                    "withdraw-rule": cmd_withdraw_rule, "consent": cmd_consent, "apply-template": cmd_apply_template}
        if args.cmd in commands:
            return commands[args.cmd](cell, args)
    except Refused as exc:
        print(f"REFUSED: {exc.code}: {exc}" if exc.code else f"REFUSED: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
