#!/usr/bin/env python3
"""Run state of this Cell: where each work item's result is, read from Git
(contract teamcell-run-state/1, schemas/teamcell-run-state.schema.md).

  python3 scripts/run-state.py                  # Markdown summary from the local refs
  python3 scripts/run-state.py --fetch          # git fetch --prune origin first
  python3 scripts/run-state.py --json           # the contract JSON
  python3 scripts/run-state.py --task TASK-ID   # one work item: branches, siblings, dependencies
  python3 scripts/run-state.py --fetch --write  # reports/state/RUN-STATE.json and RUN-STATE.md
  python3 scripts/run-state.py --check          # committed snapshot + authority wording (validator)

What it reads: the work items (work/TASK-*.md, work/WORK-*.md) and gates
(human-gates/GATE-*.md) on the main ref, every remote branch that changes a
work item or carries its ID in its name, the Completion Record on each of
them, .bcos/CELL-GOVERNANCE.yaml and, when `gh` is available and allowed,
the pull requests. A branch name alone is never evidence: the work item file
at the branch head and the commits named in its Completion Record are.

Derived, never authoritative. Work items, gates, Completion Records and the
role table stay the source; the snapshot says which commit it was derived
from and when it is no longer current. It decides nothing and merges nothing.

Exit codes: 0 ok, 1 --check found a failure, 2 usage, 3 not a Git
repository or the main ref is missing.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True

CONTRACT = "teamcell-run-state"
CONTRACT_VERSION = "1"
SNAPSHOT_JSON = "reports/state/RUN-STATE.json"
SNAPSHOT_MD = "reports/state/RUN-STATE.md"
WATCHED = ["work/TASK-*.md", "work/WORK-*.md", "human-gates/GATE-*.md", ".bcos/CELL-GOVERNANCE.yaml"]
ITEM_RE = re.compile(r"^work/((?:TASK|WORK)-\d{8}-\d{3})[^/]*\.md$")
ID_RE = re.compile(r"((?:TASK|WORK)-\d{8}-\d{3})", re.IGNORECASE)
GATE_RE = re.compile(r"^human-gates/(GATE-[^/]+)\.md$")
SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")
RECORD_HEADING_RE = re.compile(r"^##+\s+Completion Record(?!.*[Tt]emplate)(?!.*<)[^\n]*$")
STATES = ["planned", "in_progress", "result_on_branch", "needs_review", "integrated",
          "missing_evidence", "stale_head", "conflicting_evidence"]
INTEGRATION_CLASS = "routine_work"
PLANNING_PREFIXES = ("work/", "human-gates/")
APPROVAL_KEY_RE = re.compile(r"(approval|confirmation|commission)", re.IGNORECASE)
STALE_AUTHORITY_RES = [
    re.compile(r"named in\s+`?TEAM-PROFILE\.md`?'?s?\s+`?cell_owner_role`?\s+binding", re.IGNORECASE),
    re.compile(r"[Aa]uthority comes only from the decision\s+owner"),
]


# --------------------------------------------------------------------------- git

class Git:
    def __init__(self, root: Path):
        self.root = root

    def run(self, *args: str, check: bool = False) -> subprocess.CompletedProcess:
        # Paths unquoted (non-ASCII names stay readable), bytes that are not UTF-8 never crash the run.
        proc = subprocess.run(["git", "-c", "core.quotePath=false", "-C", str(self.root), *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        if check and proc.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)}: {proc.stderr.strip()}")
        return proc

    def out(self, *args: str) -> str:
        return self.run(*args, check=True).stdout

    def ok(self, *args: str) -> bool:
        return self.run(*args).returncode == 0

    def sha(self, ref: str) -> Optional[str]:
        proc = self.run("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        return proc.stdout.strip() if proc.returncode == 0 else None

    def show(self, ref: str, path: str) -> Optional[str]:
        proc = self.run("show", f"{ref}:{path}")
        return proc.stdout if proc.returncode == 0 else None

    def blob(self, ref: str, path: str) -> Optional[str]:
        proc = self.run("rev-parse", "--verify", "--quiet", f"{ref}:{path}")
        return proc.stdout.strip() if proc.returncode == 0 else None

    def is_ancestor(self, a: str, b: str) -> bool:
        return self.ok("merge-base", "--is-ancestor", a, b)

    def commit_exists(self, sha: str) -> bool:
        return self.ok("cat-file", "-e", f"{sha}^{{commit}}")


# ------------------------------------------------------------------- parsing

def split_frontmatter(text: str) -> Tuple[Dict[str, str], List[str], List[str]]:
    """Flat frontmatter fields, the raw frontmatter lines and the body."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, [], lines
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            fields: Dict[str, str] = {}
            for line in lines[1:idx]:
                m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line)
                if m and m.group(1) not in fields:
                    fields[m.group(1)] = m.group(2).strip().strip('"').strip("'")
            return fields, lines[1:idx], lines[idx + 1:]
    return {}, [], lines


def frontmatter_list(fm_lines: List[str], key: str) -> List[str]:
    """`key: [a, b]` or a block list under `key:`."""
    out: List[str] = []
    for i, line in enumerate(fm_lines):
        m = re.match(rf"^{key}:\s*(.*)$", line)
        if not m:
            continue
        value = m.group(1).strip()
        if value.startswith("["):
            out = [v.strip().strip('"').strip("'") for v in value.strip("[]").split(",") if v.strip()]
        elif value in ("", "|", ">"):
            for nxt in fm_lines[i + 1:]:
                mm = re.match(r"^\s+-\s+(.*)$", nxt)
                if not mm:
                    break
                out.append(mm.group(1).strip().strip('"').strip("'"))
        elif value not in ("null", "~", "[]", "none"):
            out = [value]
        break
    return [v for v in out if v]


def record_section(body: List[str]) -> Optional[List[str]]:
    starts = [i for i, line in enumerate(body) if RECORD_HEADING_RE.match(line)]
    if not starts:
        return None
    start = starts[-1]
    level = len(body[start]) - len(body[start].lstrip("#"))
    out: List[str] = []
    for line in body[start + 1:]:
        stripped = line.lstrip("#")
        if line.startswith("#") and stripped.startswith(" ") and len(line) - len(stripped) <= level:
            break
        out.append(line)
    return out


def parse_record(lines: List[str]) -> Dict[str, str]:
    values: Dict[str, str] = {}
    for raw in lines:
        if raw.strip().startswith("```") or not raw.strip():
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        m = re.match(r"^\s*(?:-\s+)?([a-z_][a-z0-9_]*):\s*(.*)$", raw)
        if m and indent <= 2 and m.group(1) not in values:
            values[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return values


def first(values: Dict[str, str], *keys: str) -> Optional[str]:
    for key in keys:
        if values.get(key):
            return values[key]
    return None


def full_sha_token(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    token = value.split()[0].strip("`'\",")
    return token if SHA_RE.match(token) else None


class Item:
    """One work item file as read at one ref."""

    def __init__(self, ref: str, path: str, text: str):
        self.ref, self.path = ref, path
        self.fm, fm_lines, body = split_frontmatter(text)
        self.title = self.fm.get("title") or next((l[2:].strip() for l in body if l.startswith("# ")), path)
        self.work_status = self.fm.get("work_status") or None
        self.status = self.fm.get("status") or None
        self.depends_on = [d.upper() for d in frontmatter_list(fm_lines, "depends_on") if ID_RE.match(d)]
        self.decision_owner_role = self.fm.get("decision_owner_role") or None
        section = record_section(body)
        self.record = parse_record(section) if section is not None else {}
        self.record_done = (self.record.get("status") or "").split()[0:1] == ["done"] if self.record else False
        self.has_approval_evidence = any(APPROVAL_KEY_RE.search(k) for k in self.record)

    def record_shas(self) -> Dict[str, Optional[str]]:
        r = self.record
        rec = first(r, "completion_record_commit_sha")
        return {
            "substantive_commit_sha": full_sha_token(first(r, "substantive_commit_sha", "commit_sha")),
            "completion_record_commit_sha": "same" if (rec or "").startswith("same") else full_sha_token(rec),
            "remote_head_verified_at_completion": full_sha_token(
                first(r, "remote_head_verified_at_completion", "remote_head_verification_sha")),
        }


# ---------------------------------------------------------------- governance

def read_governance(text: Optional[str]) -> Dict[str, Any]:
    """The few fields of .bcos/CELL-GOVERNANCE.yaml this report needs (line
    parser for the generated format; no PyYAML needed in a Cell)."""
    gov: Dict[str, Any] = {"present": text is not None, "schema_version": None, "profile": None,
                           "classes": {}, "roles": {}}
    if text is None:
        return gov
    block = None
    role = None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        top = re.match(r"^([a-z_]+):\s*(.*)$", line)
        if top:
            key, value = top.group(1), top.group(2).strip().strip('"').strip("'")
            block = key
            if key == "schema_version":
                gov["schema_version"] = value
            elif key == "governance_profile":
                gov["profile"] = None if value in ("null", "~", "") else value
            continue
        if block == "decision_owner_roles":
            m = re.match(r"^\s{2}([a-z_]+):\s*(\S+)", line)
            if m:
                gov["classes"][m.group(1)] = m.group(2).strip('"').strip("'")
        elif block in ("roles", "role_bindings"):
            m = re.match(r"^\s{2}([a-z0-9_-]+):\s*(\S*)", line)
            if m:
                role = m.group(1)
                gov["roles"].setdefault(role, [])
                if block == "role_bindings" and m.group(2) and m.group(2) not in ("null", "~"):
                    gov["roles"][role].append({"human_id": m.group(2), "until": None})
                continue
            m = re.match(r"^\s+-\s+human_id:\s*(\S+)", line)
            if m and role is not None:
                gov["roles"][role].append({"human_id": m.group(1).strip('"'), "until": None})
                continue
            m = re.match(r"^\s+until:\s*(\S+)", line)
            if m and role is not None and gov["roles"][role]:
                value = m.group(1).strip('"').strip("'")
                gov["roles"][role][-1]["until"] = None if value in ("null", "~") else value
    return gov


def entitled(gov: Dict[str, Any], cls: str, today: str) -> Tuple[str, List[str]]:
    owner = gov["classes"].get(cls, "unresolved" if gov["present"] else "unknown")
    if owner in ("unresolved", "unknown"):
        return owner, []
    if owner == "team":
        return owner, ["team"]
    members = [m["human_id"] for m in gov["roles"].get(owner, []) if not m["until"] or m["until"] >= today]
    return owner, members


def authority_drift(project_md: Optional[str], gov: Dict[str, Any]) -> List[Dict[str, str]]:
    if project_md is None:
        return []
    out = []
    for pattern in STALE_AUTHORITY_RES:
        m = pattern.search(project_md)
        if m:
            out.append({"path": "PROJECT.md", "match": m.group(0),
                        "detail": "earlier kit wording derives decision authority from TEAM-PROFILE.md's owner "
                                  "binding; the role table in .bcos/CELL-GOVERNANCE.yaml is the only source "
                                  "(scripts/teamcell-cell-upgrade.py replaces an unchanged kit section, else align by hand)"})
    if out and gov.get("schema_version") not in ("0.2",):
        for item in out:
            item["detail"] += "; this Cell is not on schema 0.2 yet"
    return out


# ------------------------------------------------------------- pull requests

def read_pull_requests(git: Git, mode: str, prs_json: Optional[str]) -> Tuple[Optional[List[Dict[str, Any]]], Optional[str]]:
    if prs_json:
        try:
            data = json.loads(Path(prs_json).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return None, f"pull request file unreadable: {exc}"
        if not isinstance(data, list) or not all(isinstance(p, dict) for p in data):
            return None, "pull request file is not a list of pull requests"
        return data, None
    if mode == "none":
        return None, "pull requests not read (--prs none)"
    url = git.run("remote", "get-url", "origin").stdout.strip()
    if "github.com" not in url:
        return None, "pull requests not read: origin is not a GitHub repository"
    if shutil.which("gh") is None:
        return None, "pull requests not read: gh is not installed"
    proc = subprocess.run(["gh", "pr", "list", "--state", "all", "--limit", "200", "--json",
                           "number,state,title,url,headRefName,headRefOid,baseRefName,mergeCommit,mergedAt"],
                          cwd=str(git.root), capture_output=True, text=True)
    if proc.returncode != 0:
        reason = (proc.stderr.strip().splitlines() or ["unknown error"])[-1]
        return None, f"pull requests not readable with gh: {reason}"
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        return None, "pull requests not readable: gh returned no JSON"
    if not isinstance(data, list):
        return None, "pull requests not readable: unexpected gh answer"
    return data, ("pull requests truncated at 200 (older ones not read)" if len(data) >= 200 else None)


# ------------------------------------------------------------------ analysis

class Analyzer:
    def __init__(self, root: Path, main: Optional[str], fetch: bool, prs: str, prs_json: Optional[str], today: str):
        self.git = Git(root)
        self.root = root
        self.today = today
        self.gaps: List[Dict[str, str]] = []
        self.merge_tree_gap = False
        if not self.git.ok("rev-parse", "--show-toplevel"):
            raise SystemExit(f"run-state: {root} is not a Git repository")
        self.has_origin = self.git.ok("remote", "get-url", "origin")
        self.fetched = None
        self.fetch_error = None
        if fetch:
            if not self.has_origin:
                self.fetch_error = "no origin remote"
            else:
                proc = self.git.run("fetch", "--prune", "--quiet", "origin")
                self.fetched = proc.returncode == 0
                if not self.fetched:
                    self.fetch_error = (proc.stderr.strip().splitlines() or ["fetch failed"])[-1]
        if self.fetch_error:
            self.gaps.append({"kind": "access_gap", "what": "remote refs",
                              "reason": f"fetch failed: {self.fetch_error}; local remote-tracking refs used"})
        elif not fetch and self.has_origin:
            self.gaps.append({"kind": "not_refreshed", "what": "remote refs",
                              "reason": "remote-tracking refs as last fetched (run with --fetch to refresh)"})
        if not self.has_origin:
            self.gaps.append({"kind": "access_gap", "what": "remote",
                              "reason": "no origin remote: local branches are read, nothing is remote-verified"})
        if main is None:
            main = "origin/main" if self.has_origin and self.git.sha("origin/main") else "main"
        self.main_ref = main
        self.main_sha = self.git.sha(main)
        if self.main_sha is None:
            raise SystemExit(f"run-state: main ref '{main}' not found")
        self.prs, pr_gap = read_pull_requests(self.git, prs, prs_json) if (self.has_origin or prs_json) else (None, "pull requests not read: no origin remote")
        if pr_gap:
            self.gaps.append({"kind": "access_gap", "what": "pull requests", "reason": pr_gap})
        self.fetch_allowed = fetch
        self.gov = read_governance(self.git.show(self.main_sha, ".bcos/CELL-GOVERNANCE.yaml"))
        self.repository = self._repository()

    def _repository(self) -> Optional[str]:
        url = self.git.run("remote", "get-url", "origin").stdout.strip() if self.has_origin else ""
        m = re.search(r"github\.com[:/]+([^/]+/[^/]+?)(?:\.git)?/?$", url)
        return m.group(1) if m else None

    # -- refs
    def branches(self) -> List[Tuple[str, str]]:
        if self.has_origin:
            fmt = self.git.out("for-each-ref", "--format=%(refname:short) %(objectname)", "refs/remotes/origin")
        else:
            fmt = self.git.out("for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads")
        out = []
        main_names = {self.main_ref, self.main_ref.split("/", 1)[-1], "origin/HEAD", "origin"}
        for line in fmt.splitlines():
            name, sha = line.split()
            if name in main_names or name.endswith("/HEAD"):
                continue
            out.append((name, sha))
        return sorted(out)

    def items_at(self, ref: str) -> Dict[str, str]:
        names = self.git.out("ls-tree", "--name-only", ref, "work/").splitlines()
        out = {}
        for path in names:
            m = ITEM_RE.match(path)
            if m:
                out.setdefault(m.group(1).upper(), path)
        return out

    # -- per branch facts
    def branch_facts(self, name: str, head: str, main_items: Dict[str, str]) -> Dict[str, Any]:
        base = self.git.run("merge-base", self.main_sha, head).stdout.strip() or None
        changed = self.git.out("diff", "--name-only", base, head).splitlines() if base else []
        counts = self.git.run("rev-list", "--left-right", "--count", f"{self.main_sha}...{head}").stdout.split()
        behind, ahead = (int(counts[0]), int(counts[1])) if len(counts) == 2 else (0, 0)
        task_ids = set()
        for path in changed:
            m = ITEM_RE.match(path)
            if m:
                task_ids.add(m.group(1).upper())
        named = {m.upper() for m in ID_RE.findall(name)}
        contained = self.git.is_ancestor(head, self.main_sha)
        if contained:
            # Merged with a merge commit: the branch's own changes are those between the merge commit's first
            # parent and the branch head. (A fast-forward leaves no trace of its own; see below.)
            path = self.git.out("rev-list", "--first-parent", "--ancestry-path", f"{head}..{self.main_sha}").split()
            if path:
                first_parent = self.git.sha(f"{path[-1]}^1")
                fork = self.git.run("merge-base", first_parent, head).stdout.strip() if first_parent else ""
                if fork and fork != head:
                    for p in self.git.out("diff", "--name-only", fork, head).splitlines():
                        m = ITEM_RE.match(p)
                        if m:
                            task_ids.add(m.group(1).upper())
            # A merged branch has no own diff any more; it is associated through the
            # work item file it carries at its head (its name alone stays no evidence).
            # A pointer that merely sits in main's history (its copy of the item still
            # open) carries nothing of its own and stays name-only.
            for tid in named:
                text = self.git.show(head, main_items[tid]) if tid in main_items else None
                if text and Item(name, main_items[tid], text).work_status not in (None, "open"):
                    task_ids.add(tid)
        return {"ref": name, "head_sha": head, "merge_base": base, "ahead": ahead, "behind": behind,
                "changed_paths": changed, "item_ids": sorted(task_ids), "named_ids": sorted(named),
                "contained_in_main": contained}

    def pr_for(self, branch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if self.prs is None:
            return None
        short = branch["ref"].split("/", 1)[1] if self.has_origin else branch["ref"]
        matches = [p for p in self.prs if p.get("headRefName") == short]
        if not matches:
            return None
        pr = sorted(matches, key=lambda p: (p.get("headRefOid") != branch["head_sha"], p.get("state") != "OPEN",
                                            -int(p.get("number") or 0)))[0]
        merge = (pr.get("mergeCommit") or {}).get("oid") if isinstance(pr.get("mergeCommit"), dict) else pr.get("mergeCommit")
        return {"number": pr.get("number"), "state": pr.get("state"), "url": pr.get("url"),
                "head_sha": pr.get("headRefOid"), "merge_commit_sha": merge, "merged_at": pr.get("mergedAt"),
                "base": pr.get("baseRefName")}

    def integrated_via(self, branch: Dict[str, Any], item_path: Optional[str]) -> Optional[str]:
        if branch["contained_in_main"]:
            return "ancestry"
        pr = branch.get("pr")
        head_covered = bool(pr and pr.get("head_sha")) and (pr["head_sha"] == branch["head_sha"] or (
            self.git.commit_exists(pr["head_sha"]) and self.git.is_ancestor(branch["head_sha"], pr["head_sha"])))
        if pr and pr.get("state") == "MERGED" and head_covered and pr.get("merge_commit_sha") and \
                self.git.commit_exists(pr["merge_commit_sha"]) and self.git.is_ancestor(pr["merge_commit_sha"], self.main_sha):
            return f"pull_request #{pr['number']} merged ({pr['merge_commit_sha'][:12]} in main)"
        cherry = self.git.run("cherry", self.main_sha, branch["head_sha"]).stdout.split("\n")
        cherry = [c for c in cherry if c.strip()]
        if cherry and all(c.startswith("-") for c in cherry):
            return "patch_equivalent (every branch commit has an equivalent change in main)"
        if item_path:
            bb, mb = self.git.blob(branch["head_sha"], item_path), self.git.blob(self.main_sha, item_path)
            if bb and bb == mb:
                main_item = Item(self.main_ref, item_path, self.git.show(self.main_sha, item_path) or "")
                if main_item.work_status == "done":
                    return "same_work_item_on_main (main carries the branch's done work item)"
        return None

    def conflicts_with(self, a: str, b: str) -> Tuple[Optional[bool], List[str]]:
        """True/False from `git merge-tree --write-tree` (git 2.38+); None when it cannot tell."""
        proc = self.git.run("merge-tree", "--write-tree", "--name-only", "--no-messages", a, b)
        if proc.returncode == 0:
            return False, []
        if proc.returncode == 1:
            lines = proc.stdout.splitlines()[1:]
            return True, sorted({l.strip() for l in lines if l.strip()})
        if not self.merge_tree_gap:
            self.merge_tree_gap = True
            self.gaps.append({"kind": "access_gap", "what": "conflict check",
                              "reason": "git merge-tree --write-tree unavailable (needs git 2.38 or later); conflicts unknown"})
        return None, []

    def check_record(self, item: Item, head: str, item_path: str) -> Tuple[List[Dict[str, str]], Dict[str, Any]]:
        findings: List[Dict[str, str]] = []
        shas = item.record_shas()
        after: Dict[str, Any] = {"commits": 0, "paths_outside_item": []}
        sub = shas["substantive_commit_sha"]
        if not sub:
            findings.append({"code": "record_without_substantive_sha", "detail": "Completion Record names no substantive commit"})
        elif not self.git.commit_exists(sub):
            findings.append({"code": "sha_unknown", "detail": f"substantive commit {sub[:12]} does not exist"})
        elif not self.git.is_ancestor(sub, head):
            findings.append({"code": "sha_not_in_ref", "detail": f"substantive commit {sub[:12]} is not contained in {head[:12]}"})
        rec = shas["completion_record_commit_sha"]
        if rec and rec != "same":
            if not self.git.commit_exists(rec):
                findings.append({"code": "sha_unknown", "detail": f"record commit {rec[:12]} does not exist"})
            elif not self.git.is_ancestor(rec, head):
                findings.append({"code": "sha_not_in_ref", "detail": f"record commit {rec[:12]} is not contained in {head[:12]}"})
        remote = shas["remote_head_verified_at_completion"]
        # "After the record" starts at the last commit that changed the work item itself (the record commit or a
        # later record note), never before a commit the record names.
        named = [s for s in (rec if rec and rec != "same" else None, remote, sub) if s]
        base = next((s for s in named if self.git.commit_exists(s) and self.git.is_ancestor(s, head)), None)
        last_item = self.git.run("log", "-1", "--format=%H", head, "--", item_path).stdout.strip()
        if last_item and (base is None or self.git.is_ancestor(base, last_item)):
            base = last_item
        if remote:
            if not self.git.commit_exists(remote):
                findings.append({"code": "sha_unknown", "detail": f"verified remote head {remote[:12]} does not exist"})
            elif not self.git.is_ancestor(remote, head):
                findings.append({"code": "conflicting_head", "detail": f"verified remote head {remote[:12]} is not contained in {head[:12]} (history rewritten?)"})
        if base and not any(f["code"] == "conflicting_head" for f in findings):
            paths = self.git.out("diff", "--name-only", base, head).splitlines()
            after = {"commits": int(self.git.out("rev-list", "--count", f"{base}..{head}").strip() or 0),
                     "paths_outside_item": sorted(p for p in paths if p != item_path), "from": base}
        return findings, after

    # -- the whole picture
    def analyze(self) -> Dict[str, Any]:
        main_items = self.items_at(self.main_sha)
        facts = []
        for name, head in self.branches():
            f = self.branch_facts(name, head, main_items)
            if not (f["item_ids"] or f["named_ids"]):
                continue
            f["pr"] = self.pr_for(f)
            facts.append(f)
        ids = set(main_items)
        for f in facts:
            ids.update(f["item_ids"])
        runs = {tid: self.run_for(tid, main_items, facts) for tid in sorted(ids)}
        self.relate(runs, facts)
        gates = self.gates(facts)
        counts = {s: 0 for s in STATES}
        for r in runs.values():
            counts[r["state"]] += 1
        owner, members = entitled(self.gov, INTEGRATION_CLASS, self.today)
        unresolved = sorted(c for c, v in self.gov["classes"].items() if v == "unresolved")
        project_md = self.git.show(self.main_sha, "PROJECT.md")
        state = {
            "contract": CONTRACT,
            "contract_version": CONTRACT_VERSION,
            "derived_not_authoritative": True,
            "generator": {"tool": "scripts/run-state.py",
                          "tool_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},
            "anchor": {"repository": self.repository, "ref": self.main_ref, "main_sha": self.main_sha,
                       "generated_at": now_iso(), "refs_fetched": self.fetched,
                       "pull_requests_read": self.prs is not None,
                       "branch_heads": {n.split("/", 1)[1] if self.has_origin else n: s for n, s in self.branches()}},
            "freshness_rule": {"watched_paths": WATCHED,
                               "rule": "current while main changes none of watched_paths after anchor.main_sha "
                                       "and every branch keeps the head listed in anchor.branch_heads; "
                                       "a branch not listed there is new since this snapshot"},
            "completeness": {"status": "complete" if not [g for g in self.gaps if g["kind"] == "access_gap"] else "partial",
                             "gaps": self.gaps},
            "governance": {"present": self.gov["present"], "schema_version": self.gov["schema_version"],
                           "profile": self.gov["profile"], "unresolved_classes": unresolved,
                           "integration_class": INTEGRATION_CLASS, "integration_owner": owner,
                           "integration_entitled": members,
                           "authority_text_drift": authority_drift(project_md, self.gov)},
            "summary": {"counts": counts, "open_gates": len([g for g in gates if g["open"] and g["on_main"]]),
                        "proposed_gates": len([g for g in gates if not g["on_main"]]),
                        "integration_order": integration_order(runs)},
            "runs": list(runs.values()),
            "gates": gates,
        }
        return state

    def run_for(self, tid: str, main_items: Dict[str, str], facts: List[Dict[str, Any]]) -> Dict[str, Any]:
        path = main_items.get(tid)
        main_item = Item(self.main_ref, path, self.git.show(self.main_sha, path) or "") if path else None
        branches = []
        findings: List[Dict[str, str]] = []
        for f in facts:
            if tid not in f["item_ids"] and tid not in f["named_ids"]:
                continue
            item_path = path
            if tid in f["item_ids"]:
                item_path = next((p for p in f["changed_paths"] if (ITEM_RE.match(p) and ITEM_RE.match(p).group(1).upper() == tid)), path)
            b = {k: f[k] for k in ("ref", "head_sha", "merge_base", "ahead", "behind", "contained_in_main", "pr")}
            b["changes_work_item"] = tid in f["item_ids"]
            b["changed_paths_count"] = len(f["changed_paths"])
            text = self.git.show(f["head_sha"], item_path) if item_path else None
            bitem = Item(f["ref"], item_path, text) if text else None
            b["work_item_path"] = item_path
            b["work_status"] = bitem.work_status if bitem else None
            b["record_status"] = (bitem.record.get("status") or None) if bitem and bitem.record else None
            b["record"] = bitem.record_shas() if bitem and bitem.record_done else None
            b["record_next_action"] = (bitem.record.get("next_action") if bitem and bitem.record else None)
            b["findings"] = []
            b["after_record"] = None
            if not b["changes_work_item"]:
                b["findings"].append({"code": "named_only", "detail": f"{f['ref']} carries the ID in its name but does not change the work item; a branch name is no evidence"})
            if bitem and bitem.record_done and b["changes_work_item"]:
                rf, after = self.check_record(bitem, f["head_sha"], item_path)
                b["findings"] += rf
                b["after_record"] = after
            pr = f.get("pr")
            if pr and pr.get("state") == "OPEN" and pr.get("head_sha") and pr["head_sha"] != f["head_sha"]:
                b["findings"].append({"code": "pr_head_mismatch", "detail": f"PR #{pr['number']} head {pr['head_sha'][:12]} differs from {f['ref']} {f['head_sha'][:12]} (fetch the branch)"})
            b["integrated_via"] = self.integrated_via(f, item_path)
            if b["ahead"] and not b["integrated_via"]:
                conflict, cpaths = self.conflicts_with(self.main_sha, f["head_sha"])
                b["merge_conflict_with_main"] = {"conflict": conflict, "paths": cpaths}
            else:
                b["merge_conflict_with_main"] = None
            b["_item"] = bitem
            branches.append(b)
        state, evidence, next_action = self.classify(tid, path, main_item, branches, findings)
        owner, members = entitled(self.gov, INTEGRATION_CLASS, self.today)
        known_roles = set(self.gov["roles"]) | {"team", "unresolved"}
        role = (main_item.decision_owner_role if main_item else None) or next(
            (b["_item"].decision_owner_role for b in branches if b["_item"] and b["_item"].decision_owner_role), None)
        if role and self.gov["present"] and self.gov["roles"] and role not in known_roles:
            findings.append({"code": "unknown_role_slug", "detail": f"decision_owner_role '{role}' is not a role in .bcos/CELL-GOVERNANCE.yaml (renamed?)"})
        if state == "integrated" and owner in ("unresolved", "unknown"):
            approval = (main_item and main_item.has_approval_evidence) or any(
                b["_item"] and b["_item"].has_approval_evidence for b in branches if b["integrated_via"])
            if not approval:
                findings.append({"code": "integrated_while_mandate_unresolved",
                                 "detail": f"{INTEGRATION_CLASS} has no entitled role; the Completion Record names no approval for this integration — check the commission"})
        depends = sorted(set((main_item.depends_on if main_item else []) +
                             [d for b in branches if b["_item"] for d in b["_item"].depends_on]))
        title = main_item.title if main_item else next((b["_item"].title for b in branches if b["_item"]), tid)
        for b in branches:
            b.pop("_item", None)
        run = {
            "task_id": tid, "title": title, "path": path or next((b["work_item_path"] for b in branches if b["work_item_path"]), None),
            "on_main": ({"work_status": main_item.work_status, "status": main_item.status,
                         "record_status": main_item.record.get("status") if main_item.record else None,
                         "blob": self.git.blob(self.main_sha, path)} if main_item else None),
            "state": state, "evidence": evidence, "branches": branches, "depends_on": depends,
            "decision_owner_role": role, "findings": findings, "next_action": next_action,
            "integration": None, "siblings": [],
        }
        if state in ("result_on_branch", "needs_review", "stale_head", "in_progress") and any(not b["integrated_via"] for b in branches if b["ahead"]):
            run["integration"] = {"class": INTEGRATION_CLASS, "owner": owner, "entitled": members,
                                  "waits_for_mandate": owner in ("unresolved", "unknown") or not members}
        return run

    def classify(self, tid: str, path: Optional[str], main_item: Optional[Item], branches: List[Dict[str, Any]],
                 findings: List[Dict[str, str]]) -> Tuple[str, List[str], str]:
        evidence: List[str] = []
        live = [b for b in branches if b["changes_work_item"]]
        # A branch that removes main's file (present at its merge base) and adds another one renamed the work item.
        renamed = [b for b in live if path and b["work_item_path"] != path and b.get("merge_base")
                   and self.git.blob(b["merge_base"], path) and not self.git.blob(b["head_sha"], path)]
        for b in renamed:
            evidence.append(f"{b['ref']} renames {path} to {b['work_item_path']}")
        paths = {p for p in [path] + [b["work_item_path"] for b in live if b not in renamed] if p}
        if len(paths) > 1:
            where = sorted({(b["ref"], b["work_item_path"]) for b in live if b["work_item_path"] != path and b not in renamed})
            for ref, other in where:
                evidence.append(f"{ref} carries {other}" + (f", main carries {path}" if path else ""))
            findings.append({"code": "id_collision",
                             "detail": f"{tid} names {len(paths)} different work items: {', '.join(sorted(paths))}"})
            return "conflicting_evidence", evidence, ("resolve the duplicate ID before integrating "
                                                      + ", ".join(sorted({r for r, _ in where})))
        integrated = [b for b in live if b["integrated_via"]]
        open_branches = [b for b in live if not b["integrated_via"] and b["ahead"]]
        done_open = [b for b in open_branches if b["record"] is not None and b["work_status"] == "done"]
        main_short = self.main_sha[:12]

        if main_item and main_item.work_status == "done":
            mf = []
            if main_item.record_done:
                mf, _ = self.check_record(main_item, self.main_sha, path)
                mf = self.squash_or_rebase_ok(tid, main_item, mf, integrated, evidence)
            else:
                mf = [{"code": "done_without_record", "detail": "work_status done on main without a done Completion Record"}]
            evidence.append(f"{self.main_ref}@{main_short}:{path} work_status done")
            for b in integrated:
                evidence.append(f"{b['ref']}@{b['head_sha'][:12]} integrated via {b['integrated_via']}")
            other = [b for b in done_open if b["record"]["substantive_commit_sha"] !=
                     main_item.record_shas()["substantive_commit_sha"]]
            soft = [f for f in mf if f["code"] == "record_commits_unreadable"]
            mf = [f for f in mf if f not in soft]
            findings += soft
            if mf:
                findings += mf
                return "missing_evidence", evidence, f"repair the Completion Record on {self.main_ref} ({', '.join(x['code'] for x in mf)})"
            if other:
                findings.append({"code": "done_twice", "detail": f"{other[0]['ref']} claims a different done result than main"})
                return "conflicting_evidence", evidence, f"resolve: main and {other[0]['ref']} record different results"
            return "integrated", evidence, "none"

        for b in integrated:
            if b["work_status"] == "done":
                evidence.append(f"{b['ref']}@{b['head_sha'][:12]} done, integrated via {b['integrated_via']}")
                findings.append({"code": "integrated_but_main_not_done",
                                 "detail": f"main says work_status {main_item.work_status if main_item else 'absent'} although {b['ref']} with a done record is integrated"})
                return "conflicting_evidence", evidence, f"resolve: main's work item disagrees with integrated {b['ref']}"

        distinct = {b["record"]["substantive_commit_sha"] for b in done_open}
        if len(distinct) > 1:
            for b in done_open:
                evidence.append(f"{b['ref']}@{b['head_sha'][:12]} done (substantive {str(b['record']['substantive_commit_sha'])[:12]})")
            findings.append({"code": "done_on_several_branches", "detail": "several branches record different done results"})
            return "conflicting_evidence", evidence, "resolve: choose one result branch"

        if done_open:
            b = done_open[0]
            pr = b.get("pr")
            where = f"{b['ref']}@{b['head_sha'][:12]}"
            evidence.append(f"{where}:{b['work_item_path']} work_status done, Completion Record substantive "
                            f"{str(b['record']['substantive_commit_sha'])[:12]}")
            if pr:
                evidence.append(f"PR #{pr['number']} {pr['state']}")
            bad = [x for x in b["findings"] if x["code"] in ("sha_unknown", "sha_not_in_ref", "record_without_substantive_sha")]
            if bad:
                findings += bad
                return "missing_evidence", evidence, f"repair the Completion Record on {b['ref']} ({', '.join(x['code'] for x in bad)})"
            conflict = [x for x in b["findings"] if x["code"] == "conflicting_head"]
            if conflict:
                findings += conflict
                return "conflicting_evidence", evidence, f"resolve: {conflict[0]['detail']}"
            after = b.get("after_record") or {}
            if after.get("paths_outside_item"):
                findings.append({"code": "changed_after_record",
                                 "detail": f"{after['commits']} commit(s) after the verified head change {', '.join(after['paths_outside_item'][:5])}"})
                return "stale_head", evidence, f"re-check {b['ref']}: it changed after its Completion Record"
            mism = [x for x in b["findings"] if x["code"] == "pr_head_mismatch"]
            if mism:
                findings += mism
                return "stale_head", evidence, f"fetch and re-read {b['ref']} (PR head differs)"
            action = f"review {where} and integrate it " + (f"via PR #{pr['number']}" if pr and pr.get("state") == "OPEN" else "through a pull request")
            if b.get("merge_conflict_with_main") and b["merge_conflict_with_main"]["conflict"]:
                action += f" (conflicts with main in {', '.join(b['merge_conflict_with_main']['paths'][:3])})"
            return "result_on_branch", evidence, action

        review = [b for b in open_branches if b["work_status"] == "needs-review"]
        if review or (main_item and main_item.work_status == "needs-review"):
            where = f"{review[0]['ref']}@{review[0]['head_sha'][:12]}" if review else f"{self.main_ref}@{main_short}"
            evidence.append(f"{where} work_status needs-review")
            return "needs_review", evidence, f"review {where}"

        working = [b for b in open_branches if b["work_status"] == "in-progress" or
                   any(not p.startswith(PLANNING_PREFIXES) for p in self._changed(b))]
        planning = [b for b in open_branches if b not in working]
        if working or (main_item and main_item.work_status == "in-progress"):
            if working:
                b = working[0]
                evidence.append(f"{b['ref']}@{b['head_sha'][:12]} {b['ahead']} commit(s) ahead, work_status {b['work_status'] or 'unknown'}")
                return "in_progress", evidence, f"continue on {b['ref']}"
            evidence.append(f"{self.main_ref}@{main_short}:{path} work_status in-progress, no result branch found")
            return "in_progress", evidence, "continue; no result branch is visible yet"

        if main_item:
            evidence.append(f"{self.main_ref}@{main_short}:{path} work_status {main_item.work_status or 'unknown'}, no result branch")
        for b in planning:
            evidence.append(f"{b['ref']}@{b['head_sha'][:12]} changes only planning surfaces (work/, human-gates/; work_status {b['work_status'] or 'unknown'}): a planning change, not yet on main")
        if planning and not main_item:
            return "planned", evidence, f"review the planning change on {planning[0]['ref']} and bring the work item to main"
        for b in branches:
            if not b["changes_work_item"]:
                evidence.append(f"{b['ref']}@{b['head_sha'][:12]} named for the item, no change to it")
        return "planned", evidence, (f"start the work item (python3 scripts/validate-completion.py --ready {path})" if path else "none")

    def squash_or_rebase_ok(self, tid: str, item: Item, findings: List[Dict[str, str]],
                            integrated: List[Dict[str, Any]], evidence: List[str]) -> List[Dict[str, str]]:
        """After a squash or rebase merge, main's record names the branch's commits,
        which main does not contain. They count when the integration itself is
        evidenced: an integrated branch that contains them, or a merged pull request
        that names the work item and whose head contains them (its head is fetched
        from refs/pull/N/head when the branch is deleted). A merged pull request whose
        head cannot be read leaves a soft finding, not a broken record."""
        if not findings or any(f["code"] not in ("sha_not_in_ref", "sha_unknown", "conflicting_head") for f in findings):
            return findings
        shas = [s for s in item.record_shas().values() if s and s != "same"]
        contained = lambda head: all(self.git.commit_exists(s) and self.git.is_ancestor(s, head) for s in shas)
        for b in integrated:
            if contained(b["head_sha"]):
                evidence.append(f"recorded commits live on {b['ref']}@{b['head_sha'][:12]}, integrated via {b['integrated_via']}")
                return []
        for pr in self.prs or []:
            merge = (pr.get("mergeCommit") or {}).get("oid") if isinstance(pr.get("mergeCommit"), dict) else pr.get("mergeCommit")
            names = f"{pr.get('headRefName') or ''} {pr.get('title') or ''}".upper()
            if pr.get("state") != "MERGED" or not merge or tid not in names or not self.git.commit_exists(merge) \
                    or not self.git.is_ancestor(merge, self.main_sha):
                continue
            head = pr.get("headRefOid") or ""
            if head and not self.git.commit_exists(head) and self.fetch_allowed and self.has_origin:
                self.git.run("fetch", "--quiet", "origin", f"refs/pull/{pr.get('number')}/head")
            if head and self.git.commit_exists(head) and contained(head):
                evidence.append(f"recorded commits are contained in the head of PR #{pr.get('number')} ({head[:12]}), "
                                f"merged as {merge[:12]} in main")
                return []
            evidence.append(f"PR #{pr.get('number')} names {tid} and is merged ({merge[:12]} in main)")
            return [{"code": "record_commits_unreadable",
                     "detail": f"the commits named in the record are not readable here (branch deleted after PR #{pr.get('number')}?); "
                               "integration is evidenced by the merged pull request"}]
        if self.prs is None:
            return [{"code": "record_commits_unreadable",
                     "detail": "main carries the done work item, but the commits its record names are not in main and "
                               "pull requests could not be read (squash or rebase merge with a deleted branch?)"}]
        return findings

    def _changed(self, b: Dict[str, Any]) -> List[str]:
        if not b.get("merge_base"):
            return []
        return self.git.out("diff", "--name-only", b["merge_base"], b["head_sha"]).splitlines()

    def relate(self, runs: Dict[str, Dict[str, Any]], facts: List[Dict[str, Any]]) -> None:
        """Sibling overlaps and conflicts between open result branches, and dependency status."""
        open_heads = {}
        for tid, r in runs.items():
            for b in r["branches"]:
                if b["changes_work_item"] and b["ahead"] and not b["integrated_via"]:
                    f = next(x for x in facts if x["ref"] == b["ref"])
                    own = b["work_item_path"]
                    open_heads[(tid, b["ref"])] = (b["head_sha"], {p for p in f["changed_paths"] if p != own})
        keys = sorted(open_heads)
        for i, ka in enumerate(keys):
            for kb in keys[i + 1:]:
                if ka[0] == kb[0]:
                    continue
                (ha, pa), (hb, pb) = open_heads[ka], open_heads[kb]
                overlap = sorted(pa & pb)
                conflict, cpaths = self.conflicts_with(ha, hb) if overlap else (False, [])
                if overlap:
                    for (me, other, mine_ref, other_ref) in ((ka[0], kb[0], ka[1], kb[1]), (kb[0], ka[0], kb[1], ka[1])):
                        runs[me]["siblings"].append({"task_id": other, "ref": other_ref, "overlap_paths": overlap[:20],
                                                     "conflict": conflict, "conflict_paths": cpaths[:20]})
        for tid, r in runs.items():
            for dep in r["depends_on"]:
                d = runs.get(dep)
                if d is None:
                    r["findings"].append({"code": "dependency_unknown", "detail": f"depends on {dep}, which is not a work item here"})
                elif d["state"] != "integrated":
                    r["findings"].append({"code": "dependency_not_integrated", "detail": f"depends on {dep} ({d['state']})"})

    def gates(self, facts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Gates on main, plus gates that exist only on an unmerged branch (proposed, not in force)."""
        seen = set()
        sources = [(self.main_ref, self.main_sha, p) for p in
                   self.git.out("ls-tree", "--name-only", self.main_sha, "human-gates/").splitlines()]
        for name, head in self.branches():
            if self.git.is_ancestor(head, self.main_sha):
                continue
            base = self.git.run("merge-base", self.main_sha, head).stdout.strip()
            if not base:
                continue
            added = self.git.out("diff", "--name-only", "--diff-filter=A", base, head, "--", "human-gates/").splitlines()
            sources += [(name, head, p) for p in added]
        out = []
        for ref, sha, path in sources:
            m = GATE_RE.match(path)
            if not m or (ref != self.main_ref and path in seen):
                continue
            seen.add(path)
            fm, _, body = split_frontmatter(self.git.show(sha, path) or "")
            gid = fm.get("id") or m.group(1)
            clash = ref != self.main_ref and any(g["id"] == gid and g["path"] != path for g in out)
            status = fm.get("gate_status") or "unknown"
            out.append({"id": gid, "path": path, "id_collision": clash,
                        "on_main": ref == self.main_ref, "ref": ref, "sha": sha,
                        "title": fm.get("title") or next((l[2:].strip() for l in body if l.startswith("# ")), m.group(1)),
                        "gate_status": status, "open": status in ("open", "pending", "draft", "unknown"),
                        "decision_class": fm.get("decision_class") or None,
                        "decision_owner_role": fm.get("decision_owner_role") or None,
                        "decided_by": fm.get("decided_by") if fm.get("decided_by") not in (None, "", "null") else None})
        return out


def integration_order(runs: Dict[str, Dict[str, Any]]) -> List[str]:
    """Open results in dependency order, then by ID (a hint, not a decision)."""
    pending = {tid: [d for d in r["depends_on"] if d in runs and runs[d]["state"] != "integrated"]
               for tid, r in runs.items() if r["state"] in ("result_on_branch", "needs_review", "stale_head")}
    order: List[str] = []
    while pending:
        ready = sorted(t for t, deps in pending.items() if all(d not in pending for d in deps))
        if not ready:
            order += sorted(pending)
            break
        for t in ready:
            order.append(t)
            pending.pop(t)
    return order


def now_iso() -> str:
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    moment = _dt.datetime.fromtimestamp(int(epoch), _dt.timezone.utc) if epoch else _dt.datetime.now(_dt.timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ rendering

def render_md(s: Dict[str, Any]) -> str:
    a, g = s["anchor"], s["governance"]
    # Frontmatter like every Markdown file of a Cell (validate-cell.sh); generated by a system actor.
    out = ["---", "bcos_type: report", "kind: run_state", "surface: reports", "id: RUN-STATE",
           'title: "Run State (derived from Git)"', "created_by: run-state", "created_by_type: system",
           "created_by_id: system:run-state", 'created_by_display: "scripts/run-state.py (derived, not authoritative)"',
           "created_by_github: null", "on_behalf_of_human_id: null", "agent_model: run-state",
           f"created: {a['generated_at'][:10]}", "status: draft", f"contract: {s['contract']}/{s['contract_version']}",
           f"anchor_main_sha: {a['main_sha']}", "---", "",
           "# Run State" + (f" — {a['repository']}" if a["repository"] else ""), "",
           "Derived from Git by `scripts/run-state.py` (contract `teamcell-run-state/1`). Not authoritative: the",
           "work items, gates and Completion Records named below are. Facts only; any synthesis is separate.", "",
           f"- Anchor: `{a['ref']}` @ `{a['main_sha']}`, generated {a['generated_at']}",
           f"- Remote refs refreshed: {'yes' if a['refs_fetched'] else 'no'}; pull requests read: {'yes' if a['pull_requests_read'] else 'no'}",
           f"- Completeness: {s['completeness']['status']}"]
    for gap in s["completeness"]["gaps"]:
        out.append(f"  - {gap['kind']}: {gap['what']} — {gap['reason']}")
    owner = g["integration_owner"]
    out.append(f"- Governance: profile {g['profile'] or 'not selected'}; unresolved classes: "
               f"{', '.join(g['unresolved_classes']) or 'none'}; integration ({g['integration_class']}): "
               f"{owner}{' — ' + ', '.join(g['integration_entitled']) if g['integration_entitled'] else ''}")
    for d in g["authority_text_drift"]:
        out.append(f"- Authority text drift: {d['path']}: \"{d['match']}\" — {d['detail']}")
    c = s["summary"]["counts"]
    out += ["", "## Runs", "",
            "Counts: " + ", ".join(f"{k} {v}" for k, v in c.items() if v) + f"; open gates {s['summary']['open_gates']}", "",
            "| Work item | State | Where (ref @ sha) | Next action |", "|---|---|---|---|"]
    for r in s["runs"]:
        where = "; ".join(f"`{b['ref']}` @ `{b['head_sha'][:12]}`" + (f" (PR #{b['pr']['number']} {b['pr']['state']})" if b.get("pr") else "")
                          for b in r["branches"]) or f"`{a['ref']}` only"
        out.append(f"| {r['task_id']} {r['title']} | {r['state']} | {where} | {r['next_action']} |")
    notes = [(r["task_id"], f) for r in s["runs"] for f in r["findings"]] + \
            [(r["task_id"], {"code": "branch:" + x["code"], "detail": x["detail"]}) for r in s["runs"] for b in r["branches"] for x in b["findings"]]
    sib = [(r["task_id"], x) for r in s["runs"] for x in r["siblings"]]
    if notes or sib:
        out += ["", "## Findings", ""]
        grouped: Dict[Tuple[str, str], List[str]] = {}
        for tid, f in notes:
            grouped.setdefault((f["code"], f["detail"]), []).append(tid)
        for (code, detail), tids in grouped.items():
            out.append(f"- {', '.join(tids)}: `{code}` — {detail}")
        for tid, x in sib:
            out.append(f"- {tid}: overlaps {x['task_id']} (`{x['ref']}`) in {len(x['overlap_paths'])} path(s)"
                       + (f", conflict in {', '.join(x['conflict_paths'][:3])}" if x["conflict"]
                          else ", conflict unknown" if x["conflict"] is None else ", merges cleanly"))
    waits = [r for r in s["runs"] if r.get("integration") and r["integration"]["waits_for_mandate"]]
    if waits:
        out += ["", f"Integration of {', '.join(r['task_id'] for r in waits)} waits for the `{g['integration_class']}` mandate "
                f"({owner}). Name the missing role; nothing is escalated to an owner, founder or requester."]
    if s["summary"]["integration_order"]:
        out += ["", "Integration order hint (dependencies first, a hint, not a decision): " + " → ".join(s["summary"]["integration_order"])]
    out += ["", "## Gates", "", "| Gate | Status | Class | Owner role | Where |", "|---|---|---|---|---|"]
    for gt in s["gates"]:
        where = "main" if gt["on_main"] else f"proposed on `{gt['ref']}` @ `{gt['sha'][:12]}` (not in force)"
        out.append(f"| {gt['id']} {gt['title']} | {gt['gate_status']} | {gt['decision_class'] or '-'} | {gt['decision_owner_role'] or '-'} | {where} |")
    out += ["", "## Evidence", ""]
    for r in s["runs"]:
        for e in r["evidence"]:
            out.append(f"- {r['task_id']}: {e}")
    out += ["", "## Freshness", "", s["freshness_rule"]["rule"] + ". Watched paths: " +
            ", ".join(f"`{p}`" for p in s["freshness_rule"]["watched_paths"]) + "."]
    return "\n".join(out).rstrip("\n") + "\n"


def render_task(s: Dict[str, Any], tid: str) -> str:
    r = next((x for x in s["runs"] if x["task_id"] == tid.upper()), None)
    if r is None:
        return f"{tid}: not found on {s['anchor']['ref']} or any read branch\n"
    out = [f"{r['task_id']} — {r['title']}", f"state: {r['state']}", f"next action: {r['next_action']}"]
    out += [f"evidence: {e}" for e in r["evidence"]]
    for b in r["branches"]:
        out.append(f"branch {b['ref']} @ {b['head_sha']}: ahead {b['ahead']}, behind {b['behind']}, work_status "
                   f"{b['work_status']}, integrated: {b['integrated_via'] or 'no'}"
                   + (f", conflicts with main in {', '.join(b['merge_conflict_with_main']['paths'])}" if b.get("merge_conflict_with_main") and b["merge_conflict_with_main"]["conflict"] else ""))
    for x in r["siblings"]:
        out.append(f"sibling {x['task_id']} ({x['ref']}): overlap {', '.join(x['overlap_paths'][:5])}; "
                   + ("conflict" if x["conflict"] else "conflict unknown" if x["conflict"] is None else "merges cleanly"))
    for d in r["depends_on"]:
        dr = next((x for x in s["runs"] if x["task_id"] == d), None)
        out.append(f"depends on {d}: {dr['state'] if dr else 'unknown'}")
    for f in r["findings"]:
        out.append(f"finding {f['code']}: {f['detail']}")
    if r.get("integration"):
        i = r["integration"]
        out.append(f"integration: class {i['class']}, owner {i['owner']}, entitled {', '.join(i['entitled']) or 'nobody'}"
                   + (" — waits for the mandate" if i["waits_for_mandate"] else ""))
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------- check

REQUIRED_KEYS = ["contract", "contract_version", "derived_not_authoritative", "anchor", "freshness_rule",
                 "completeness", "governance", "summary", "runs", "gates"]


def check(root: Path) -> int:
    git = Git(root)
    fails, warns = [], []
    snap = root / SNAPSHOT_JSON
    if snap.is_file():
        try:
            data = json.loads(snap.read_text(encoding="utf-8"))
        except ValueError as exc:
            data = None
            fails.append(f"{SNAPSHOT_JSON} is not valid JSON ({exc})")
        if data is not None:
            missing = [k for k in REQUIRED_KEYS if k not in data]
            if missing:
                fails.append(f"{SNAPSHOT_JSON} lacks {', '.join(missing)}")
            elif data["contract"] != CONTRACT:
                fails.append(f"{SNAPSHOT_JSON} contract is '{data['contract']}', not {CONTRACT}")
            else:
                sha = data["anchor"].get("main_sha") or ""
                bad = [r["task_id"] for r in data["runs"] if r.get("state") not in STATES]
                if bad:
                    fails.append(f"{SNAPSHOT_JSON} has unknown states for {', '.join(bad)}")
                if not (SHA_RE.match(sha) and git.commit_exists(sha)):
                    fails.append(f"{SNAPSHOT_JSON} anchor {sha[:12] or '(none)'} is not a commit of this repository")
                elif not git.is_ancestor(sha, "HEAD"):
                    warns.append(f"{SNAPSHOT_JSON} anchor {sha[:12]} is not contained in HEAD (snapshot from another line of history)")
                else:
                    changed = git.out("diff", "--name-only", sha, "HEAD", "--", *WATCHED).split()
                    if changed:
                        warns.append(f"{SNAPSHOT_JSON} is stale: {len(changed)} watched path(s) changed since {sha[:12]} "
                                     f"(refresh with python3 scripts/run-state.py --fetch --write)")
        if not (root / SNAPSHOT_MD).is_file():
            warns.append(f"{SNAPSHOT_MD} missing next to {SNAPSHOT_JSON}")
    project = root / "PROJECT.md"
    gov_text = (root / ".bcos" / "CELL-GOVERNANCE.yaml").read_text(encoding="utf-8") if (root / ".bcos" / "CELL-GOVERNANCE.yaml").is_file() else None
    for d in authority_drift(project.read_text(encoding="utf-8") if project.is_file() else None, read_governance(gov_text)):
        warns.append(f"stale authority text in {d['path']} (\"{d['match']}\"): {d['detail']}")
    for f in fails:
        print(f"FAIL: {f}")
    for w in warns:
        print(f"WARN: {w}")
    print(f"SUMMARY: run state {'snapshot checked' if snap.is_file() else 'no snapshot committed'}, "
          f"{len(fails)} failure(s), {len(warns)} warning(s)")
    return 1 if fails else 0


# ---------------------------------------------------------------------- main

def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(description="Run state of this Cell from Git (teamcell-run-state/1).")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--main", default=None, help="main ref (default origin/main, else main)")
    ap.add_argument("--fetch", action="store_true", help="git fetch --prune origin first")
    ap.add_argument("--prs", choices=["auto", "none"], default="auto", help="read pull requests with gh (auto)")
    ap.add_argument("--prs-json", default=None, help="pull requests from a file (gh pr list --json format)")
    ap.add_argument("--json", action="store_true", help="print the contract JSON")
    ap.add_argument("--task", default=None, help="one work item in detail (handoff check)")
    ap.add_argument("--write", action="store_true", help=f"write {SNAPSHOT_JSON} and {SNAPSHOT_MD}")
    ap.add_argument("--check", action="store_true", help="check the committed snapshot and authority wording")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    if args.check:
        return check(root)
    today = now_iso()[:10]
    try:
        state = Analyzer(root, args.main, args.fetch, args.prs, args.prs_json, today).analyze()
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        return 3
    if args.write:
        (root / "reports" / "state").mkdir(parents=True, exist_ok=True)
        (root / SNAPSHOT_JSON).write_text(json.dumps(state, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        (root / SNAPSHOT_MD).write_text(render_md(state), encoding="utf-8")
        branch = Git(root).run("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        print(f"wrote {SNAPSHOT_JSON} and {SNAPSHOT_MD} (anchor {state['anchor']['ref']} @ {state['anchor']['main_sha'][:12]})")
        if branch not in ("main", "HEAD"):
            print(f"note: you are on '{branch}'. Commit the snapshot on main or on the one integration branch about to be "
                  "merged, never on a work item's own result branch (siblings would conflict).")
        return 0
    if args.task:
        sys.stdout.write(render_task(state, args.task))
    elif args.json:
        sys.stdout.write(json.dumps(state, indent=1, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(render_md(state))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
