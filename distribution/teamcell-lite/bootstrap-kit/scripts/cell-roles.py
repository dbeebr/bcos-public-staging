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


class Refused(Exception):
    pass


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
               strict_before: bool = False) -> Tuple[int, str]:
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
    if cls in cell.four_eyes():
        if not second or second == human:
            return EXIT_FOUR_EYES, f"{cls} needs four eyes: a second, different entitled person ({who})."
        if second not in humans:
            return EXIT_FOUR_EYES, f"{second} is not entitled to be the second decider for {cls} on {on}."
    return EXIT_OK, f"{human} may decide {cls} on {on} ({who}{'; four eyes satisfied' if cls in cell.four_eyes() else ''})."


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


def check_founding(cell: Cell, via: str, since: Optional[str], what: str, fails: List[str], warns: List[str]) -> None:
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
                check_founding(cell, via, since, what, fails, warns)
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
            check_founding(cell, via, norm_date(target.get("approved_at")), what, fails, warns)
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
        agent = gate.get("acting_agent_id")
        if agent is not None and not str(agent).startswith("agent:"):
            fails.append(f"{rel} acting_agent_id {agent!r} is not agent:<id>")
        code, reason = can_decide(cell, cls, str(decided_by), decided_at, gate.get("second_decided_by"))
        if code != EXIT_OK:
            fails.append(f"{rel}: {reason}")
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
    except Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
