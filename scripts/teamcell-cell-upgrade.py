#!/usr/bin/env python3
"""Preview-then-confirm upgrade of an installed Teamcell Lite Cell to this
distribution's kit — the regular entry point for an existing Cell.

  python3 scripts/teamcell-cell-upgrade.py <CELL>                       # preview, writes nothing (exit 2)
  python3 scripts/teamcell-cell-upgrade.py <CELL> --confirm --confirmed-by human:<id>

What a confirmed upgrade does, in this order, and nothing else:

1. Kit files. Every kit file the Cell carries unchanged from any earlier kit
   version (sha256 listed in distribution/teamcell-lite/KIT-FILE-HISTORY.json)
   is replaced by this kit's version; files the new validator needs and the
   Cell lacks (scripts/, schemas/, templates/, the gate matrix, the governance
   template) are added. A file the team changed is kept as it is and listed.
   Team content is never touched: TEAM-PROFILE.md (migrated in step 3),
   CONTEXT_INDEX.md, inbox/, work items, gates, history/, reports/,
   .bcos/CELL-PROFILE.yaml.
   Procedure files (playbooks/*.playbook.md) the Cell lacks are added too.
2. Shared answer. AGENTS.md (when kept), README.md and ONBOARDING.md get the
   shared "When does my agent ask?" block (and AGENTS.md the "Team Roles"
   rules) between their markers, inserted or refreshed in place. Kit-owned
   sections of a team file (PROJECT.md "## Decision Authority" and
   "## Governance Profile") are replaced only when they are byte-identical to
   an earlier kit version of that section (KIT-FILE-HISTORY.json "sections");
   a section the team changed is kept and listed for review when it still
   carries the earlier authority wording.
3. Team roles. The Cell's new scripts/cell-roles.py migrates
   .bcos/CELL-GOVERNANCE.yaml from schema 0.1 to 0.2 without granting any
   additional right (see schemas/teamcell-cell-ownership.schema.md "Upgrade
   from schema 0.1"). The governance profile is never selected here.
4. Instructions. When procedure files changed, the generated Procedure Index
   section of CONTEXT_INDEX.md is refreshed (render-instructions.py index
   --write; nothing else in that file). The Cell's personalize-cell.py
   re-renders the generated project instructions so rules, instructions and
   onboarding agree.
5. Record and check. Writes .installation/TEAMCELL-UPGRADE-<UTC>.yaml and
   runs ./scripts/validate-cell.sh. Nothing is committed: review the diff and
   commit it through the Cell's normal Git path.

The preview shows what the install semantics' mandatory preview contract
lists for this mode (in_place_upgrade): source repository and commit, kit
version, target and its HEAD, governance profile and the full role table
(unchanged unless schema 0.1 is migrated), packages, files and sections,
rollback. It ends with a preview digest over the shown lines and the exact
bytes every added or replaced file, section and block would get;
`--confirm` requires `--preview-digest <digest>` and refuses when the plan no
longer matches the preview that was confirmed.

The Cell must be a Git repository with a clean working tree (the upgrade is
one reviewable diff). Exit codes: 0 upgraded (or nothing to do), 1 upgraded
but the Cell's validator fails, 2 preview only, 3 refused, 64 usage.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True

EXIT_OK, EXIT_INVALID, EXIT_PREVIEW, EXIT_REFUSED, EXIT_USAGE = 0, 1, 2, 3, 64
NEVER_TOUCH = ("TEAM-PROFILE.md", "CONTEXT_INDEX.md", "README.md", ".bcos/CELL-PROFILE.yaml", "LICENSE")
NEVER_TOUCH_PREFIXES = ("inbox/", "history/", "reports/", "profiles/", "instructions/", ".installation/")
ADD_IF_MISSING_PREFIXES = ("scripts/", "schemas/", "templates/")
ADD_IF_MISSING = ("docs/teamcell-gate-matrix.md", ".bcos/CELL-GOVERNANCE.yaml.template")
PROCEDURE_RE = re.compile(r"^playbooks/(?!TEMPLATE)[^/]+\.playbook\.md$")
STALE_AUTHORITY_RES = (
    re.compile(r"named in\s+`?TEAM-PROFILE\.md`?'?s?\s+`?cell_owner_role`?\s+binding", re.IGNORECASE),
    re.compile(r"[Aa]uthority comes only from the decision\s+owner"),
)
BLOCK_START = "<!-- teamcell:when-your-agent-asks:start -->"
BLOCK_END = "<!-- teamcell:when-your-agent-asks:end -->"
BLOCK_SOURCE = "templates/WHEN-YOUR-AGENT-ASKS.block.txt"


class Refused(Exception):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def list_files(root: Path) -> List[str]:
    out = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and ".git" not in path.relative_to(root).parts:
            out.append(path.relative_to(root).as_posix())
    return out


def git(target: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(target), *args], capture_output=True, text=True)


def distribution_version(repo_root: Path) -> str:
    manifest = repo_root / "distribution" / "teamcell-lite" / "SOURCE-MANIFEST.json"
    if manifest.is_file():
        try:
            return str(json.loads(manifest.read_text(encoding="utf-8")).get("version_label") or "unversioned")
        except ValueError:
            return "unversioned"
    marker = repo_root / "distribution" / "teamcell-lite" / "GENERATED-FROM-TEMPLATE.md"
    if marker.is_file():
        for line in marker.read_text(encoding="utf-8").splitlines():
            if "Generated from source commit:" in line:
                return "private-snapshot@" + line.split("`")[1][:12]
    return "unversioned"


def source_info(repo_root: Path) -> Dict[str, Optional[str]]:
    """Where the kit comes from: repository, commit and kit tree hash."""
    info: Dict[str, Optional[str]] = {"repository": str(repo_root), "commit_sha": None, "kit_tree_sha256": None,
                                      "dirty": None}
    url = git(repo_root, "remote", "get-url", "origin")
    if url.returncode == 0:
        m = re.search(r"github\.com[:/]+([^/]+/[^/]+?)(?:\.git)?/?$", url.stdout.strip())
        info["repository"] = m.group(1) if m else url.stdout.strip()
    head = git(repo_root, "rev-parse", "HEAD")
    if head.returncode == 0:
        info["commit_sha"] = head.stdout.strip()
        status = git(repo_root, "status", "--porcelain", "--", "distribution/teamcell-lite", "scripts/teamcell-cell-upgrade.py")
        info["dirty"] = "yes" if status.stdout.strip() else "no"
    manifest = repo_root / "distribution" / "teamcell-lite" / "SOURCE-MANIFEST.json"
    if manifest.is_file():
        try:
            info["kit_tree_sha256"] = json.loads(manifest.read_text(encoding="utf-8"))["kit"]["tree_sha256"]
        except (ValueError, KeyError, TypeError):
            pass
    return info


def receipt_packages(target: Path) -> List[str]:
    receipt = target / ".installation" / "TEAMCELL-INSTALLATION-RECEIPT.yaml"
    if not receipt.is_file():
        return []
    return re.findall(r"^\s*-\s+package_id:\s*(\S+)", receipt.read_text(encoding="utf-8"), re.M)


def section_sha(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def load_module(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def section(text: str, heading: str) -> Optional[str]:
    """The '## heading' section of a Markdown text up to the next '## '."""
    lines = text.splitlines(keepends=True)
    start = next((i for i, l in enumerate(lines) if l.rstrip("\n") == heading), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "".join(lines[start:end])


def place_block(text: str, managed: str, rel: str, extra: Optional[str]) -> str:
    """Refresh the managed block in place, or insert it at the documented
    spot for this file (end of file as the fallback)."""
    if BLOCK_START in text and BLOCK_END in text:
        before, rest = text.split(BLOCK_START, 1)
        _, after = rest.split(BLOCK_END, 1)
        return before + managed.rstrip("\n") + after
    insert = managed if extra is None else extra + managed
    lines = text.splitlines(keepends=True)
    idx: Optional[int] = None
    if rel == "AGENTS.md":
        idx = next((i for i, l in enumerate(lines) if l.startswith("## Fetch/Read Gate")), None)
    elif rel == "README.md":
        start = next((i for i, l in enumerate(lines) if l.startswith("## Start here")), None)
        if start is not None:
            idx = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    elif rel == "ONBOARDING.md":
        idx = next((i for i, l in enumerate(lines) if l.startswith("## 6.")), None)
    if idx is None:
        return text.rstrip("\n") + "\n\n" + insert
    return "".join(lines[:idx]) + insert + "\n" + "".join(lines[idx:])


def plan(repo_root: Path, target: Path) -> Dict[str, Any]:
    kit = repo_root / "distribution" / "teamcell-lite" / "bootstrap-kit"
    history_file = repo_root / "distribution" / "teamcell-lite" / "KIT-FILE-HISTORY.json"
    if not kit.is_dir() or not history_file.is_file():
        raise Refused(f"kit or kit file history missing under {repo_root / 'distribution' / 'teamcell-lite'}")
    history_doc = json.loads(history_file.read_text(encoding="utf-8"))
    history: Dict[str, List[str]] = history_doc["paths"]
    section_history: Dict[str, Dict[str, List[str]]] = history_doc.get("sections") or {}
    if not (target / "TEAM-PROFILE.md").is_file() or not (target / "AGENTS.md").is_file():
        raise Refused(f"{target} does not look like an installed Teamcell (TEAM-PROFILE.md / AGENTS.md missing)")
    if git(target, "rev-parse", "--show-toplevel").returncode != 0:
        raise Refused(f"{target} is not a Git repository; the upgrade must be one reviewable diff")
    dirty = git(target, "status", "--porcelain").stdout.strip()
    if dirty:
        raise Refused(f"{target} has uncommitted changes; commit or set them aside first:\n{dirty}")

    added, replaced, unchanged, kept = [], [], [], []
    for rel in list_files(kit):
        if rel in NEVER_TOUCH or rel.startswith(NEVER_TOUCH_PREFIXES):
            continue
        if rel.startswith(("work/", "human-gates/")) and Path(rel).name not in (
            "TEMPLATE.task.md", "README.md", "TEMPLATE.human-gate.md", "TEMPLATE.visual-human-gate.html"
        ):
            continue
        new_bytes = (kit / rel).read_bytes()
        dest = target / rel
        if not dest.exists():
            if rel.startswith(ADD_IF_MISSING_PREFIXES) or rel in ADD_IF_MISSING or PROCEDURE_RE.match(rel):
                added.append(rel)
            continue
        current = dest.read_bytes()
        if current == new_bytes:
            unchanged.append(rel)
        elif sha256_bytes(current) in set(history.get(rel, [])):
            replaced.append(rel)
        else:
            kept.append(rel)

    block = (kit / BLOCK_SOURCE).read_text(encoding="utf-8")
    managed = f"{BLOCK_START}\n{block}{BLOCK_END}\n"
    kit_agents = (kit / "AGENTS.md").read_text(encoding="utf-8")
    team_roles = section(kit_agents, "## Team Roles")
    if team_roles is not None and BLOCK_START in team_roles:
        team_roles = team_roles.split(BLOCK_START, 1)[0]
    blocks = []
    for rel in ("AGENTS.md", "README.md", "ONBOARDING.md"):
        if rel == "AGENTS.md" and rel in replaced + unchanged:
            continue
        path = target / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        extra = None
        if rel == "AGENTS.md" and "## Team Roles" not in text:
            extra = team_roles
        new_text = place_block(text, managed, rel, extra)
        if new_text != text:
            blocks.append({"path": rel, "text": new_text, "with_team_roles_rules": extra is not None})

    review = []
    sections = []
    for rel, headings in sorted(section_history.items()):
        if rel in replaced or rel in unchanged or not (target / rel).is_file() or not (kit / rel).is_file():
            continue
        cell_text = (target / rel).read_text(encoding="utf-8")
        kit_text = (kit / rel).read_text(encoding="utf-8")
        new_text = cell_text
        for heading, shas in sorted(headings.items()):
            old, new = section(new_text, heading), section(kit_text, heading)
            if old is None or new is None or old == new:
                continue
            if section_sha(old) in set(shas):
                new_text = new_text.replace(old, new if new.endswith("\n") else new + "\n", 1)
                sections.append({"path": rel, "heading": heading})
            elif any(r.search(old) for r in STALE_AUTHORITY_RES):
                review.append(f"{rel} '{heading}' was changed by the team and still derives authority from "
                              "TEAM-PROFILE.md's owner binding; the kit now points to the role table in "
                              ".bcos/CELL-GOVERNANCE.yaml - align it by hand")
        if new_text != cell_text:
            for b in sections:
                if b["path"] == rel:
                    b["text"] = new_text
    agents_text = (target / "AGENTS.md").read_text(encoding="utf-8") if "AGENTS.md" in kept else ""
    if re.search(r"[Aa]uthority comes only from the decision\s+owner", agents_text):
        review.append("AGENTS.md (kept, changed by the team) still derives authority from 'the decision owner'; "
                      "the kit now says 'a commission by someone entitled for that decision class in "
                      ".bcos/CELL-GOVERNANCE.yaml' - align that sentence by hand")

    roles = load_module(kit / "scripts" / "cell-roles.py", "teamcell_upgrade_kit_roles")
    cell = roles.Cell(target)
    if cell.schema == roles.SCHEMA_VERSION:
        governance = {"from": cell.schema, "to": cell.schema, "notes": ["already schema 0.2"], "classes": {}}
    else:
        new, notes = roles.plan_upgrade(cell, None, _dt.date.today().isoformat())
        governance = {
            "from": cell.schema or "none",
            "to": roles.SCHEMA_VERSION,
            "notes": notes,
            "classes": new["decision_owner_roles"],
            "roles": {r: [m["human_id"] for m in e["members"]] for r, e in new["roles"].items()},
            "governance_profile": new["governance_profile"],
        }
    governance["current_profile"] = (getattr(cell, "gov", None) or {}).get("governance_profile")
    personalized = (target / "instructions" / "PERSONALIZATION-MANIFEST.json").is_file()
    procedures = [r for r in added + replaced if PROCEDURE_RE.match(r)]
    head = git(target, "rev-parse", "HEAD").stdout.strip() or None
    branch = git(target, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() or None
    roles_show = subprocess.run([sys.executable or "python3", str(kit / "scripts" / "cell-roles.py"), "--root", str(target),
                                 "show"], capture_output=True, text=True)
    return {
        "kit": kit, "added": added, "replaced": replaced, "unchanged": unchanged, "kept": kept,
        "blocks": blocks, "sections": sections, "governance": governance, "review": review,
        "personalized": personalized, "procedures": procedures, "index_refresh": bool(procedures),
        "target_head": head, "target_branch": branch, "packages": receipt_packages(target),
        "roles_show": roles_show.stdout.strip() if roles_show.returncode == 0 else None,
    }


def render(p: Dict[str, Any], target: Path, version: str, src: Dict[str, Optional[str]]) -> str:
    out = ["=" * 78, "TEAMCELL UPGRADE PREVIEW — nothing is written without --confirm", "=" * 78,
           f"source repository: {src['repository']}",
           f"source commit: {src['commit_sha'] or 'not a Git checkout'}"
           + (" (uncommitted kit changes in the source!)" if src.get("dirty") == "yes" else ""),
           f"to kit: {version}" + (f" (kit tree sha256 {src['kit_tree_sha256']})" if src.get("kit_tree_sha256") else ""),
           f"target: {target}",
           f"target HEAD: {p['target_head'] or 'none'} on {p['target_branch'] or 'unknown branch'}",
           "mode: in_place_upgrade (existing Cell; no re-install, no new Cell, nothing committed)", ""]
    out.append(f"kit files added ({len(p['added'])}):")
    out += [f"  + {r}" for r in p["added"]] or ["  none"]
    out.append(f"kit files replaced, unchanged earlier kit versions ({len(p['replaced'])}):")
    out += [f"  ~ {r}" for r in p["replaced"]] or ["  none"]
    out.append(f"kept as the team changed them, not upgraded ({len(p['kept'])}):")
    out += [f"  = {r}" for r in p["kept"]] or ["  none"]
    out.append("kit sections in team files, replaced because unchanged from an earlier kit version:")
    out += [f"  ~ {s['path']} '{s['heading']}'" for s in p["sections"]] or ["  none"]
    out.append("shared 'When does my agent ask?' block:")
    out += [f"  * {b['path']}" + (" (+ Team Roles rules)" if b["with_team_roles_rules"] else "") for b in p["blocks"]] or ["  already current"]
    out.append("procedure index: " + ("refreshed for " + ", ".join(p["procedures"]) +
                                     " (generated section of CONTEXT_INDEX.md only)" if p["index_refresh"] else "unchanged"))
    g = p["governance"]
    if g["from"] == g["to"]:
        out.append(f"team roles: .bcos/CELL-GOVERNANCE.yaml schema {g['to']}, unchanged by this upgrade (no right added or removed)")
        out.append(f"    governance_profile: {g.get('current_profile') or 'null (stays unselected)'} (unchanged)")
        if p.get("roles_show"):
            out += [("    " + line).rstrip() for line in p["roles_show"].splitlines()]
        for note in g.get("notes") or []:
            out.append(f"    note: {note}")
    else:
        out.append(f"team roles: .bcos/CELL-GOVERNANCE.yaml schema {g['from']} -> {g['to']} (no additional right)")
        for cls, owner in (g.get("classes") or {}).items():
            out.append(f"    {cls}: {owner}")
        for role, humans in (g.get("roles") or {}).items():
            out.append(f"    role {role}: {', '.join(humans) or 'no member'}")
        for note in g.get("notes") or []:
            out.append(f"    note: {note}")
        if "governance_profile" in g:
            out.append(f"    governance_profile: {g['governance_profile'] or 'null (stays unselected)'} (unchanged)")
    out.append("packages: " + (", ".join(p["packages"]) + " (from the installation receipt; none added or removed)"
                               if p["packages"] else "no installation receipt; none added or removed"))
    out.append("instructions: " + ("re-rendered by scripts/personalize-cell.py apply" if p["personalized"]
                                   else "not generated in this Cell yet — run python3 scripts/personalize-cell.py apply after the upgrade"))
    for item in p["review"]:
        out.append(f"review by hand: {item}")
    out.append("rollback: before commit git -C <cell> checkout -- . && git -C <cell> clean -fd; after commit git revert <commit>")
    if src.get("kit_tree_sha256"):
        out.append("kit integrity: tree sha256 as recorded in SOURCE-MANIFEST.json; the digest below pins the actual bytes")
    digest = preview_digest(out, content_hashes(p))
    out.append(f"preview digest: {digest} (confirm this exact preview with --confirm --preview-digest {digest})")
    p["digest"] = digest
    return "\n".join(out) + "\n"


def content_hashes(p: Dict[str, Any]) -> List[str]:
    """The bytes the upgrade would write, so the digest pins content, not only names."""
    out = [f"file {r} {sha256_bytes((p['kit'] / r).read_bytes())}" for r in sorted(p["added"] + p["replaced"])]
    out += [f"section {s['path']} {s['heading']} {sha256_bytes(s.get('text', '').encode('utf-8'))}" for s in p["sections"]]
    out += [f"block {b['path']} {sha256_bytes(b['text'].encode('utf-8'))}" for b in p["blocks"]]
    return out


def preview_digest(lines: List[str], contents: List[str]) -> str:
    # The role table's "on <date>" header is left out: a preview confirmed after midnight UTC stays the same preview.
    shown = [re.sub(r" on \d{4}-\d{2}-\d{2}$", "", line) for line in lines]
    return sha256_bytes("\n".join(shown + contents).encode("utf-8"))[:16]


def apply(p: Dict[str, Any], target: Path, confirmed_by: str, version: str,
          src: Dict[str, Optional[str]]) -> Tuple[int, List[str]]:
    log: List[str] = []
    for rel in p["added"] + p["replaced"]:
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p["kit"] / rel, dest)
    for b in p["blocks"]:
        (target / b["path"]).write_text(b["text"], encoding="utf-8")
    written = set()
    for s in p["sections"]:
        if s["path"] not in written and "text" in s:
            (target / s["path"]).write_text(s["text"], encoding="utf-8")
            written.add(s["path"])
    py = sys.executable or "python3"
    up = subprocess.run([py, str(target / "scripts" / "cell-roles.py"), "--root", str(target), "upgrade",
                         "--confirm", "--confirmed-by", confirmed_by], capture_output=True, text=True)
    log.append(up.stdout + up.stderr)
    if up.returncode != 0:
        raise Refused("team roles migration failed:\n" + up.stdout + up.stderr)
    if p["index_refresh"] and (target / "scripts" / "render-instructions.py").is_file():
        idx = subprocess.run([py, str(target / "scripts" / "render-instructions.py"), "--root", str(target), "index",
                              "--write"], capture_output=True, text=True)
        log.append(idx.stdout + idx.stderr)
        if idx.returncode != 0:
            log.append(f"render-instructions.py index --write exited {idx.returncode}; the validator below reports the stale index")
    if p["personalized"]:
        pers = subprocess.run([py, str(target / "scripts" / "personalize-cell.py"), "--root", str(target), "apply"],
                              capture_output=True, text=True)
        log.append(pers.stdout + pers.stderr)
        if pers.returncode not in (0,):
            log.append(f"personalize-cell.py apply exited {pers.returncode} (a hand-edited generated file is "
                       "kept and reported; resolve it with --overwrite after review)")
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    record = target / ".installation" / f"TEAMCELL-UPGRADE-{stamp}.yaml"
    record.parent.mkdir(parents=True, exist_ok=True)
    g = p["governance"]
    lines = [
        "# Teamcell upgrade record (scripts/teamcell-cell-upgrade.py); review and commit with the diff.",
        f"upgraded_at: \"{_dt.datetime.now(_dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}\"",
        f"confirmed_by: {confirmed_by}",
        f"to_version: \"{version}\"",
        "mode: in_place_upgrade",
        f"source_repository: \"{src['repository']}\"",
        f"source_commit_sha: {src['commit_sha'] or 'null'}",
        f"kit_tree_sha256: {src.get('kit_tree_sha256') or 'null'}",
        f"target_head_before: {p['target_head'] or 'null'}",
        f"preview_digest: {p.get('digest')}",
        f"preview_digest_pinned: {'true' if p.get('digest_pinned') else 'false'}",
        f"team_roles_schema: \"{g['from']} -> {g['to']}\"",
        f"governance_profile: {g.get('current_profile') or g.get('governance_profile') or 'null'}",
        "packages:" + ("" if p["packages"] else " []"),
    ]
    lines += [f"  - {pkg}" for pkg in p["packages"]]
    for key in ("added", "replaced", "kept"):
        lines.append(f"files_{key}:" + ("" if p[key] else " []"))
        lines += [f"  - {r}" for r in p[key]]
    lines.append("sections_replaced:" + ("" if p["sections"] else " []"))
    lines += [f"  - {json.dumps(s['path'] + ' ' + s['heading'])}" for s in p["sections"]]
    lines.append("shared_block_written:" + ("" if p["blocks"] else " []"))
    lines += [f"  - {b['path']}" for b in p["blocks"]]
    lines.append(f"procedure_index_refreshed: {'true' if p['index_refresh'] else 'false'}")
    lines.append("review_by_hand:" + ("" if p["review"] else " []"))
    lines += [f"  - {json.dumps(r)}" for r in p["review"]]
    notes = g.get("notes") or []
    lines.append("team_roles_notes:" + ("" if notes else " []"))
    lines += [f"  - {json.dumps(n)}" for n in notes]
    record.write_text("\n".join(lines) + "\n", encoding="utf-8")
    validate = subprocess.run(["sh", "./scripts/validate-cell.sh"], cwd=str(target), capture_output=True, text=True)
    summary = [l for l in (validate.stdout + validate.stderr).splitlines()
               if l.startswith(("FAIL:", "WARN:")) or "validation passed" in l or "validation failed" in l]
    log.append("validate-cell.sh:\n" + "\n".join("  " + l for l in summary))
    return validate.returncode, log


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(description="Preview-then-confirm upgrade of an installed Teamcell Lite Cell.")
    ap.add_argument("target")
    ap.add_argument("--confirm", action="store_true")
    ap.add_argument("--confirmed-by", default=None, help="human:<id> or agent:<id> - required with --confirm")
    ap.add_argument("--repo-root", default=None, help="distribution checkout (default: this script's)")
    ap.add_argument("--preview-digest", default=None,
                    help="with --confirm: refuse unless the plan still renders this exact preview digest")
    args = ap.parse_args(argv)
    if args.confirm and not (args.confirmed_by and args.confirmed_by.split(":", 1)[0] in ("human", "agent")):
        print("REFUSED: --confirm needs --confirmed-by human:<id> or agent:<id>.", file=sys.stderr)
        return EXIT_USAGE
    if args.confirm and not args.preview_digest:
        print("REFUSED: --confirm needs --preview-digest <digest> from the preview the human confirmed "
              "(run without --confirm to see it).", file=sys.stderr)
        return EXIT_USAGE
    repo_root = Path(args.repo_root).resolve() if args.repo_root else Path(__file__).resolve().parents[1]
    target = Path(args.target).expanduser().resolve()
    version = distribution_version(repo_root)
    src = source_info(repo_root)
    try:
        p = plan(repo_root, target)
        sys.stdout.write(render(p, target, version, src))
        if not args.confirm:
            print("Preview only. Re-run with --confirm --confirmed-by <id> --preview-digest <digest> to upgrade.")
            return EXIT_PREVIEW
        if args.preview_digest is not None and args.preview_digest != p["digest"]:
            raise Refused(f"the plan no longer matches the confirmed preview (digest {args.preview_digest} confirmed, "
                          f"{p['digest']} now); show the new preview and confirm it again")
        p["digest_pinned"] = True
        rc, log = apply(p, target, args.confirmed_by, version, src)
    except Refused as exc:
        print(f"REFUSED — {exc}", file=sys.stderr)
        return EXIT_REFUSED
    for entry in log:
        if entry.strip():
            print(entry.rstrip())
    if rc != 0:
        print("Upgraded, but ./scripts/validate-cell.sh fails in the Cell (see above). Nothing was committed.")
        return EXIT_INVALID
    print("Teamcell upgraded: PASS. Nothing was committed - review `git -C <cell> diff` and commit it.")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
