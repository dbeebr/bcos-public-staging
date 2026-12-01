#!/usr/bin/env python3
"""Mandatory preview-then-confirm gate for Teamcell Lite installation.

Implements the contract in
`docs/architecture/BCOS-TEAMCELL-INSTALL-SEMANTICS-V1-20260714.md`:

- resolves a target/instruction/flag combination to a candidate set of the
  three installation modes (`new_from_template`, `hydrate_existing_repo`,
  `clone_existing_cell`);
- refuses entirely (preview only, exit non-zero, `--confirm` never honored)
  when more than one mode is plausible and the caller has not disambiguated;
- otherwise renders the full mandatory preview (source, commit SHA, target,
  mode, governance profile, owners, packages, files, rollback) and refuses
  to mutate anything without an explicit, distinct `--confirm` flag;
- on a confirmed, unambiguous install, runs the preflight
  (`scripts/teamcell-install-preflight.sh`), performs the mutation for the
  resolved mode, and writes an install manifest that
  `scripts/generate-teamcell-installation-receipt.py` consumes to produce
  the durable receipt.

Personalization is part of the confirmed install, not an optional follow-up
(repair of a first-use finding: an installed Cell had no project instructions): after
the kit, packages and governance are written, the installed Cell's own
`scripts/personalize-cell.py` renders the ready-to-paste project instructions
(`instructions/`), fills the install-time slots of `ONBOARDING.md` and links the
instructions from the onboarding files, using only confirmed setup data and
facts read back from the Cell. The preview lists every generated file, the
manifest records them, the receipt declares them as required outputs, and an
install whose personalization or check fails is not reported as installed.
Unknown facts stay explicitly unresolved; no role is bound and nothing is invented.

This script never writes into the template or any other existing Cell — it
only reads from declared source repositories and writes into the
caller-specified TARGET directory.

Distribution mode: when this script runs from a checkout that carries
`distribution/teamcell-lite/SOURCE-MANIFEST.json` (the public Teamcell
distribution), the default source is that checkout itself — its `origin`
identity (or local path) at its local HEAD, with the manifest's
`version_label`. The vendored kit's content hash is compared with the
manifest; a mismatch is shown in the preview and recorded as
`<version_label>+local-modifications`. No private repository, GitHub CLI
login or network access is needed for a `new_from_template` install.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

# Never leave compiled bytecode (__pycache__/) in the distribution checkout
# this script runs from: a public clone must stay clean after an install.
sys.dont_write_bytecode = True

# Canonical repository/Cell/provenance resolution (BRIEF-20260717-004),
# shared with scripts/personalize-team-cell.sh. Loaded by path because the
# filename is not a valid Python module identifier.
_resolver_spec = importlib.util.spec_from_file_location(
    "resolve_cell_identity", Path(__file__).resolve().parent / "resolve-cell-identity.py"
)
resolve_cell_identity = importlib.util.module_from_spec(_resolver_spec)
sys.modules["resolve_cell_identity"] = resolve_cell_identity  # required before exec_module: py3.9
# dataclasses._is_type() looks the module up via sys.modules[cls.__module__].
assert _resolver_spec.loader is not None
_resolver_spec.loader.exec_module(resolve_cell_identity)

MODES = ("new_from_template", "hydrate_existing_repo", "clone_existing_cell")
GOVERNANCE_PROFILES = ("quick_build", "operating_team", "compliance_safety")
DECISION_CLASSES = (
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
DEFAULT_TEMPLATE_REPO = "dbeebr/bcos-teamcell-lite-template"
# scripts/bootstrap-team-cell.sh's "stable" variant kit (distribution/bootstrap-kit/ at the
# bcos repo root) is authored natively in dbeebr/bcos itself — it is not
# vendored from bcos-teamcell-lite-template (that template only backs the
# "teamcell-lite" variant, via the local distribution/teamcell-lite/bootstrap-kit/
# mirror). Defaulting "stable" installs to the template repo would record a
# false provenance in the receipt, so the two variants default to different
# source repositories.
DEFAULT_STABLE_SOURCE_REPO = "dbeebr/bcos"


def default_source_repo(variant: str) -> str:
    return DEFAULT_TEMPLATE_REPO if variant == "teamcell-lite" else DEFAULT_STABLE_SOURCE_REPO
MANIFEST_RELATIVE_PATH = Path(".installation") / "INSTALL-PREVIEW-MANIFEST.json"
# Distinct from reports/verification/FIRST-RUN-INSTALL-HANDOFF.md, which is
# a separate, pre-existing agent-authored first-real-usage proof contract
# (see personalize-team-cell.sh's FIRST_RUN_PROOF_PATH and templates/
# FIRST-RUN-AGENT-PROMPT.template.md) -- this installer-generated closeout
# proof runs mechanically at confirm time, before any agent session, and
# must never be mistaken for that later, richer proof.
CLOSEOUT_PROOF_RELATIVE_PATH = Path(".installation") / "INSTALL-CLOSEOUT-PROOF.md"
# Mandatory personalization step (see module docstring). Cell-side script,
# shipped in the kit; the installer never renders instructions itself.
PERSONALIZE_SCRIPT_RELATIVE = "scripts/personalize-cell.py"
PERSONALIZATION_MANIFEST_RELATIVE = "instructions/PERSONALIZATION-MANIFEST.json"
PERSONALIZATION_RECORD_RELATIVE = "reports/verification/POST-INSTALL-PERSONALIZATION.md"
APP_INSTRUCTION_SURFACES = ("copilot", "chatgpt", "claude", "gemini", "other")
PERSONALIZATION_KIT_FILES = (
    PERSONALIZE_SCRIPT_RELATIVE,
    ".bcos/CELL-PROFILE.yaml",
    "templates/PROJECT-INSTRUCTIONS.template.md",
)
PACKAGES_MANIFEST_RELATIVE_PATH = Path("packages") / "PACKAGES.yaml"
SOURCE_MANIFEST_RELATIVE_PATH = Path("distribution") / "teamcell-lite" / "SOURCE-MANIFEST.json"


# --------------------------------------------------------------------------
# Distribution mode (public Teamcell distribution checkout)
# --------------------------------------------------------------------------


def load_source_manifest(repo_root: Path) -> Optional[Dict[str, Any]]:
    path = repo_root / SOURCE_MANIFEST_RELATIVE_PATH
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def kit_tree_sha256(kit_root: Path) -> str:
    """Order-independent content hash of the vendored kit: sha256 over sorted
    `<relative-path>\0<sha256-of-file>\n` lines. Must match the algorithm
    recorded in SOURCE-MANIFEST.json (`kit.tree_sha256_algorithm`)."""
    digest = hashlib.sha256()
    for rel in list_files(kit_root):
        file_hash = hashlib.sha256((kit_root / rel).read_bytes()).hexdigest()
        digest.update(f"{Path(rel).as_posix()}\0{file_hash}\n".encode("utf-8"))
    return digest.hexdigest()


def normalize_github_remote(url: str) -> Optional[str]:
    match = re.match(r"^(?:git@github\.com:|ssh://git@github\.com/|https?://github\.com/)([^/]+/[^/]+?)(?:\.git)?/?$", url.strip())
    return match.group(1) if match else None


def distribution_source_identity(repo_root: Path) -> str:
    remote = run(["git", "-C", str(repo_root), "remote", "get-url", "origin"])
    if remote.returncode == 0 and remote.stdout.strip():
        return normalize_github_remote(remote.stdout) or remote.stdout.strip()
    return str(repo_root)


def require_pyyaml() -> Optional[str]:
    try:
        import yaml  # noqa: F401
    except ImportError:
        return (
            "Python package PyYAML is required to read packages/PACKAGES.yaml and "
            "TEAM-PROFILE.md frontmatter, but it is not installed for "
            f"{sys.executable}.\n"
            "Repair: python3 -m pip install --user pyyaml   (or install your "
            "platform's python3-yaml package), then re-run this exact command."
        )
    return None


# --------------------------------------------------------------------------
# Package manifest (packages/PACKAGES.yaml) — kernel/schemas/teamcell-package-
# manifest.schema.md. Selective installation for the teamcell-lite variant
# (TASK-20260717-007, FAIL-PATTERN-20260717-015).
# --------------------------------------------------------------------------


def load_package_manifest(kit_root: Path) -> List[Dict[str, Any]]:
    manifest_path = kit_root / PACKAGES_MANIFEST_RELATIVE_PATH
    if not manifest_path.exists():
        return []
    import yaml  # already a soft dependency of this script

    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
    return data.get("packages") or []


def find_package(packages: List[Dict[str, Any]], package_id: str) -> Optional[Dict[str, Any]]:
    for pkg in packages:
        if pkg.get("package_id") == package_id:
            return pkg
    return None


def resolve_selected_optional_packages(
    packages: List[Dict[str, Any]], requested: List[str]
) -> List[str]:
    """Validates requested optional package_ids against the manifest and
    auto-includes their depends_on (never refuses on a missing dependency —
    kernel/schemas/teamcell-package-manifest.schema.md rule #2)."""
    optional_ids = {p["package_id"] for p in packages if p.get("optional")}
    selected: List[str] = []

    def add(pid: str) -> None:
        if pid in selected:
            return
        pkg = find_package(packages, pid)
        if pkg is None:
            raise InstallRefused(
                f"--optional-package names an unknown package: {pid!r}\n"
                f"Known optional packages: {', '.join(sorted(optional_ids)) or '(none for this variant)'}"
            )
        for dep in pkg.get("depends_on") or []:
            add(dep)
        selected.append(pid)

    for pid in requested:
        if pid not in optional_ids:
            raise InstallRefused(
                f"--optional-package names an unknown or non-optional package: {pid!r}\n"
                f"Known optional packages: {', '.join(sorted(optional_ids)) or '(none for this variant)'}"
            )
        add(pid)
    return selected


def installer_declared_targets(installer: Path) -> List[str]:
    """A package with its own installer script is the source of truth for
    the files it creates: `<installer> --print-targets` lists them without
    writing anything. The preview shows exactly that list, so it never
    promises a file the installer does not write (or hides one it does)."""
    if not installer.exists():
        raise InstallRefused(f"package installer not found: {installer}")
    result = subprocess.run(["sh", str(installer), "--print-targets"], capture_output=True, text=True)
    if result.returncode != 0:
        raise InstallRefused(
            f"{installer} --print-targets failed (exit {result.returncode}): {result.stderr.strip()}\n"
            "Repair: the package installer must support --print-targets."
        )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def _is_under(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def package_target_mapping(kit_root: Path, pkg: Dict[str, Any]) -> Dict[str, Path]:
    """Returns {target-relative-path: absolute-source-path} for every file
    this package owns, honoring exclude_source_roots and (if present) the
    dedicated onboarding_source remap — kernel/schemas/teamcell-package-manifest.
    schema.md."""
    source_root = kit_root / pkg["source_root"]
    if not source_root.exists():
        return {}
    excludes = [kit_root / ex for ex in (pkg.get("exclude_source_roots") or [])]
    onboarding_source = pkg.get("onboarding_source")
    onboarding_source_abs = kit_root / onboarding_source if onboarding_source else None
    target_root = pkg["target_root"]
    mapping: Dict[str, Path] = {}
    for rel in list_files(source_root):
        abs_path = source_root / rel
        if any(_is_under(abs_path, ex) for ex in excludes):
            continue
        if onboarding_source_abs is not None and abs_path == onboarding_source_abs:
            continue
        target_rel = rel if target_root == "." else str(Path(target_root) / rel)
        mapping[target_rel] = abs_path
    if onboarding_source_abs is not None and onboarding_source_abs.exists():
        onboarding_entries = pkg.get("onboarding_entries") or []
        if onboarding_entries:
            mapping[onboarding_entries[0]] = onboarding_source_abs
    return mapping


def resolve_package_plan(
    kit_root: Path, packages: List[Dict[str, Any]], selected_optional_ids: List[str]
) -> Dict[str, Dict[str, Path]]:
    """Returns {package_id: {target-relative-path: absolute-source-path}}
    for the baseline plus every selected optional package."""
    plan: Dict[str, Dict[str, Path]] = {}
    for pkg in packages:
        if pkg.get("optional") and pkg["package_id"] not in selected_optional_ids:
            continue
        plan[pkg["package_id"]] = package_target_mapping(kit_root, pkg)
    return plan

# Exit codes are part of the contract this script implements — callers
# (agents, the NL-routing-guard skill, tests) depend on the distinction.
EXIT_INSTALLED = 0
EXIT_PREVIEW_ONLY_NOT_CONFIRMED = 2
EXIT_AMBIGUOUS_REFUSED = 3
EXIT_REFUSED_NO_CANDIDATE = 4
EXIT_PREFLIGHT_FAILED = 5
EXIT_MUTATION_FAILED = 6
EXIT_CLOSEOUT_FAILED = 7
EXIT_USAGE_ERROR = 64


class InstallRefused(RuntimeError):
    """Raised for any '0 candidates' / precondition-failed refusal."""


class InstallAmbiguous(RuntimeError):
    """Raised when more than one mode is plausible and undisambiguated."""

    def __init__(self, candidates: List[str], reason: str) -> None:
        super().__init__(reason)
        self.candidates = candidates
        self.reason = reason


class MutationFailed(RuntimeError):
    """Raised when a confirmed mutation step fails partway through."""


# --------------------------------------------------------------------------
# Target state
# --------------------------------------------------------------------------


@dataclass
class TargetState:
    path: Path
    exists: bool
    is_populated: bool  # has any tracked/untracked content beyond a bare .git
    is_already_cell: bool
    existing_files: List[str] = field(default_factory=list)
    already_cell_markers: List[str] = field(default_factory=list)

    @property
    def allows_new_from_template(self) -> bool:
        return not self.is_populated


def list_files(root: Path) -> List[str]:
    if not root.exists():
        return []
    out: List[str] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(root).parts
        if rel_parts and rel_parts[0] == ".git":
            continue
        # Bytecode is never kit content (bootstrap-team-cell.sh removes it from
        # the new Cell), so the preview must not promise it either.
        if "__pycache__" in rel_parts:
            continue
        out.append(str(p.relative_to(root)))
    return sorted(out)


CELL_MARKERS = (
    "TEAM-PROFILE.md",
    ".bcos/CELL-GOVERNANCE.yaml",
    ".installation/TEAMCELL-INSTALLATION-RECEIPT.yaml",
)


def compute_target_state(target: Path) -> TargetState:
    exists = target.exists()
    if exists and not target.is_dir():
        raise InstallRefused(
            f"Target path exists and is not a directory: {target}\n"
            "Repair: remove or rename the file, or choose a different target path."
        )
    if not exists:
        return TargetState(path=target, exists=False, is_populated=False, is_already_cell=False)

    entries = list(target.iterdir())
    non_git_entries = [e for e in entries if e.name != ".git"]
    is_populated = len(non_git_entries) > 0
    existing_files = list_files(target)
    markers = [m for m in CELL_MARKERS if (target / m).exists()]
    return TargetState(
        path=target,
        exists=True,
        is_populated=is_populated,
        is_already_cell=bool(markers),
        existing_files=existing_files,
        already_cell_markers=markers,
    )


# --------------------------------------------------------------------------
# Mode candidate resolution
# --------------------------------------------------------------------------


@dataclass
class CandidateResolution:
    candidates: List[str]
    disambiguated: bool
    reason: str


def resolve_candidates(
    explicit_mode: Optional[str],
    clone_source: Optional[str],
    instruction: Optional[str],
    target_state: TargetState,
) -> CandidateResolution:
    if explicit_mode:
        if explicit_mode == "new_from_template" and not target_state.allows_new_from_template:
            # Defect #1 (TASK-20260714-030): an explicit --mode must not
            # bypass new_from_template's own hard target-emptiness
            # precondition -- only the redundant confirm-time check in
            # bootstrap-team-cell.sh caught this before, meaning an
            # explicit-mode preview could render and (if --confirm was
            # supplied) attempt an unsafe install into a populated target.
            return CandidateResolution(
                [],
                False,
                "explicit --mode new_from_template requires an empty target (or bare "
                f".git only); target is populated and unsafe for a fresh-template "
                f"install: {target_state.path}",
            )
        return CandidateResolution([explicit_mode], True, "explicit --mode flag")

    if clone_source:
        # Decision criteria table: an explicit, concrete clone source is the
        # defining signal for clone_existing_cell regardless of target state
        # (target precondition for this mode is "either — source dictates").
        return CandidateResolution(
            ["clone_existing_cell"], True, "explicit --clone-source given"
        )

    instr = (instruction or "").lower()
    mentions_clone = bool(re.search(r"\bclon(e|ed|ing)\b", instr))
    mentions_hydrate = bool(
        re.search(r"\bhydrat(e|ed|ing)\b", instr)
        or re.search(r"\badd\b[^.]*\bexisting\b", instr)
        or re.search(r"\bwithout disturbing\b", instr)
    )

    candidates: List[str] = []
    if target_state.allows_new_from_template:
        candidates.append("new_from_template")
        if mentions_clone:
            # Contract's own worked example: empty target + a "clone"
            # mention with no concrete source is genuinely ambiguous
            # between a fresh template install and cloning a specific
            # (unnamed) existing Cell.
            candidates.append("clone_existing_cell")
    else:
        # Non-empty target rules out new_from_template but is consistent
        # with either of the other two — never narrowed to one by
        # elimination alone.
        candidates.append("hydrate_existing_repo")
        candidates.append("clone_existing_cell")

    if mentions_hydrate and "hydrate_existing_repo" in candidates and len(candidates) > 1:
        return CandidateResolution(
            ["hydrate_existing_repo"],
            True,
            "instruction explicitly names hydrate_existing_repo semantics",
        )

    if not candidates:
        return CandidateResolution([], False, "no candidate mode survives target-state preconditions")

    reason = (
        "narrowed to a single default candidate from target state"
        if len(candidates) == 1
        else "multiple modes remain plausible from target state and/or instruction"
    )
    return CandidateResolution(candidates, len(candidates) == 1, reason)


# --------------------------------------------------------------------------
# Source resolution (commit SHA / version label)
# --------------------------------------------------------------------------


def run(cmd: Sequence[str], **kwargs: Any) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kwargs)


def is_local_path(value: str) -> bool:
    return Path(value).expanduser().exists()


def resolve_remote_commit_sha(repo: str, ref: Optional[str]) -> Tuple[Optional[str], str]:
    """Returns (sha_or_None, diagnostic). Uses gh api; never guesses."""
    if ref is None:
        view = run(["gh", "repo", "view", repo, "--json", "defaultBranchRef"])
        if view.returncode != 0:
            return None, f"gh repo view {repo} failed: {view.stderr.strip()}"
        try:
            ref = json.loads(view.stdout)["defaultBranchRef"]["name"]
        except Exception:  # noqa: BLE001 - defensive, reported as diagnostic text
            return None, f"could not determine default branch for {repo}"
    api = run(["gh", "api", f"repos/{repo}/commits/{ref}", "--jq", ".sha"])
    if api.returncode != 0:
        return None, f"gh api repos/{repo}/commits/{ref} failed: {api.stderr.strip()}"
    sha = api.stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        return None, f"gh api returned a non-SHA value for {repo}@{ref}: {sha!r}"
    return sha, "resolved via gh api"


def resolve_local_commit_sha(path: Path, ref: Optional[str]) -> Tuple[Optional[str], str]:
    target_ref = ref or "HEAD"
    result = run(["git", "-C", str(path), "rev-parse", target_ref])
    if result.returncode != 0:
        return None, f"git rev-parse {target_ref} in {path} failed: {result.stderr.strip()}"
    sha = result.stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        return None, f"git rev-parse returned a non-SHA value: {sha!r}"
    return sha, "resolved via local git rev-parse"


def resolve_version_label(repo: str) -> str:
    result = run(["gh", "api", f"repos/{repo}/releases/latest", "--jq", ".tag_name"])
    if result.returncode == 0:
        label = result.stdout.strip()
        if label and label != "null":
            return label
    return "unversioned"


# --------------------------------------------------------------------------
# Governance / ownership block construction
# --------------------------------------------------------------------------


def parse_owner_role_flags(values: List[str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for item in values:
        if "=" not in item:
            raise InstallRefused(
                f"--owner-role expects CLASS=ROLE, got: {item!r}\n"
                f"Valid classes: {', '.join(DECISION_CLASSES)}"
            )
        cls, role = item.split("=", 1)
        cls = cls.strip()
        role = role.strip()
        if cls not in DECISION_CLASSES:
            raise InstallRefused(
                f"--owner-role names an unknown decision class: {cls!r}\n"
                f"Valid classes: {', '.join(DECISION_CLASSES)}"
            )
        out[cls] = role
    return out


def parse_bind_role_flags(values: List[str]) -> Dict[str, Dict[str, Optional[str]]]:
    out: Dict[str, Dict[str, Optional[str]]] = {}
    for item in values:
        if "=" not in item:
            raise InstallRefused(f"--bind-role expects ROLE=HUMAN_ID[:DISPLAY_NAME], got: {item!r}")
        role, rest = item.split("=", 1)
        role = role.strip()
        # HUMAN_ID is always itself "human:<id>" or "agent:<id>" (every schema
        # in this repo mandates that shape) — it always contains exactly one
        # colon. A naive split on the *first* colon of `rest` therefore cuts
        # HUMAN_ID's own prefix off instead of separating it from
        # DISPLAY_NAME (found live during TASK-20260714-007's proof testing:
        # --bind-role lead=human:jordan-rivera:"Jordan Rivera" parsed to
        # human_id="human", display_name="jordan-rivera:Jordan Rivera").
        # rsplit with maxsplit=1 splits off DISPLAY_NAME from the *last*
        # colon instead, which is correct as long as DISPLAY_NAME itself
        # never contains a colon (true for every display_name example in
        # kernel/schemas/teamcell-cell-ownership.schema.md).
        if rest.count(":") >= 2:
            human_id, display_name = rest.rsplit(":", 1)
        else:
            human_id, display_name = rest, None
        out[role] = {"human_id": human_id.strip() or None, "display_name": (display_name or None)}
    return out


GATED_BY_PROFILE = {
    # Transcription of the gate matrix (docs/teamcell-gate-matrix.md), used
    # only to show the resolution in the preview.
    "quick_build": {"budget_change", "legal_privacy", "people_impacting", "irreversible_action",
                    "security_change", "external_visibility"},
    "operating_team": {"material_scope_change", "priority_change", "budget_change", "customer_promise",
                       "legal_privacy", "people_impacting", "irreversible_action"},
    "compliance_safety": set(DECISION_CLASSES),
}
ROLE_SLUG_RE = re.compile(r"^[a-z][a-z0-9_]*$")
RESERVED_ROLE_VALUES = ("team", "unresolved")


def _split_member(item: str, flag: str) -> Tuple[str, Optional[str]]:
    """HUMAN_ID[:DISPLAY_NAME]; HUMAN_ID is itself human:<id> (one colon)."""
    rest = item.strip()
    if rest.count(":") >= 2:
        human_id, display_name = rest.rsplit(":", 1)
    else:
        human_id, display_name = rest, None
    human_id = human_id.strip()
    if not re.match(r"^human:[a-z0-9][a-z0-9._-]*$", human_id):
        raise InstallRefused(f"{flag} expects human:<id>[:Display Name], got: {item!r}")
    return human_id, (display_name.strip() if display_name else None)


def founding_human(args: argparse.Namespace) -> Optional[str]:
    """The human who founds the role table at install time: the confirming
    human, else the human who selected the profile. Never an agent."""
    for candidate in (getattr(args, "confirmed_by", None), getattr(args, "governance_selected_by", None)):
        if candidate and str(candidate).startswith("human:"):
            return str(candidate)
    return None


def build_governance_block(args: argparse.Namespace) -> Dict[str, Any]:
    """Schema 0.2 team roles (kernel/schemas/teamcell-cell-ownership.schema.md).

    Inputs: --owner-role CLASS=ROLE|team, --role-member ROLE=HUMAN[:NAME]
    (repeatable, several per role), the earlier --bind-role ROLE=HUMAN[:NAME]
    (one more member), --cell-owner-role (optional default role),
    --four-eyes CLASS, --delivery-target ID|RELEASE_PATH|AUDIENCE and
    --participant HUMAN[:NAME] (on the Cell without a role). Nothing is
    defaulted: a class without --owner-role stays unresolved, a role without a
    member stays empty."""
    owner_roles = parse_owner_role_flags(args.owner_role)
    for cls, role in owner_roles.items():
        if role != "team" and (not ROLE_SLUG_RE.match(role) or role in RESERVED_ROLE_VALUES):
            raise InstallRefused(f"--owner-role {cls}={role!r}: a role is a snake_case slug, or the literal team")
    founder = founding_human(args)
    when = today()

    members_in: Dict[str, List[Tuple[str, Optional[str]]]] = {}
    for item in list(args.role_member) + list(args.bind_role):
        if "=" not in item:
            raise InstallRefused(f"--role-member/--bind-role expects ROLE=HUMAN_ID[:DISPLAY_NAME], got: {item!r}")
        role, rest = item.split("=", 1)
        role = role.strip()
        if not ROLE_SLUG_RE.match(role) or role in RESERVED_ROLE_VALUES:
            raise InstallRefused(f"role name {role!r} is not a snake_case slug or is reserved (team, unresolved)")
        human_id, display = _split_member(rest, "--role-member")
        if any(h == human_id for h, _ in members_in.get(role, [])):
            continue
        members_in.setdefault(role, []).append((human_id, display))

    cell_owner_role = args.cell_owner_role
    if cell_owner_role and (not ROLE_SLUG_RE.match(cell_owner_role) or cell_owner_role in RESERVED_ROLE_VALUES):
        raise InstallRefused(f"--cell-owner-role {cell_owner_role!r} is not a role slug")
    decision_owner_roles = {cls: owner_roles.get(cls, "unresolved") for cls in DECISION_CLASSES}

    referenced = set(members_in)
    if cell_owner_role:
        referenced.add(cell_owner_role)
    referenced.update(v for v in decision_owner_roles.values() if v not in RESERVED_ROLE_VALUES)
    roles: Dict[str, Any] = {}
    for role in sorted(referenced):
        roles[role] = {"members": [
            {"human_id": human_id, "display_name": display or human_id, "since": when, "until": None,
             "assigned_by": founder, "assigned_via": "installation"}
            for human_id, display in members_in.get(role, [])
        ]}

    four_eyes: List[str] = []
    for cls in args.four_eyes:
        if cls not in DECISION_CLASSES:
            raise InstallRefused(f"--four-eyes names an unknown decision class: {cls!r}")
        if cls not in four_eyes:
            four_eyes.append(cls)

    targets: List[Dict[str, Any]] = []
    for item in args.delivery_target:
        parts = [part.strip() for part in item.split("|")]
        if len(parts) != 3 or not all(parts) or not ROLE_SLUG_RE.match(parts[0].replace("-", "_")):
            raise InstallRefused(f"--delivery-target expects ID|RELEASE_PATH|AUDIENCE, got: {item!r}")
        targets.append({"id": parts[0], "release_path": parts[1], "audience": parts[2],
                        "approved_by": founder, "approved_via": "installation", "approved_at": when})

    participants: List[Tuple[str, Optional[str]]] = []
    for item in args.participant:
        human_id, display = _split_member(item, "--participant")
        participants.append((human_id, display))

    governance_profile = args.governance_profile
    legacy_unresolved = governance_profile is None

    if governance_profile and not args.governance_selected_by:
        raise InstallRefused(
            "--governance-profile was supplied without --governance-selected-by.\n"
            "Repair: pass --governance-selected-by human:<id> or agent:<id> naming who "
            "explicitly selected this profile for this install."
        )
    if args.confirm and founder is None and (any(members_in.values()) or targets):
        raise InstallRefused(
            "Role members and delivery targets are founded by a human: pass --confirmed-by human:<id> "
            "(or --governance-selected-by human:<id>). An agent never assigns a role. Nothing was written."
        )

    return {
        "schema_version": "0.2",
        "governance_profile": governance_profile,
        "legacy_unresolved": legacy_unresolved,
        "cell_owner_role": cell_owner_role,
        "decision_owner_roles": decision_owner_roles,
        "roles": roles,
        "four_eyes_classes": four_eyes,
        "delivery_targets": targets,
        "selected_at": when if governance_profile else None,
        "selected_by": args.governance_selected_by if governance_profile else None,
        "profile_recommendation": None,
        "upgraded_from": None,
        # install input only (not written to .bcos/CELL-GOVERNANCE.yaml):
        "_participants": participants,
    }


def governance_file_payload(governance: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in governance.items() if not k.startswith("_")}


GOVERNANCE_TEMPLATES = ("duo", "solo")
FIXED_RULE_CLASS = "people_impacting"


def apply_governance_template(args: argparse.Namespace, governance: Dict[str, Any], mode: str, kit_root: Path) -> None:
    """--governance-template duo|solo: found a new Cell on the light shape (every decision alone or jointly),
    from the kit's own templates/governance/ file. Only on the explicit flag, never inferred from an instruction.
    The Cell is founded by the kit's `cell-roles.py apply-template`, so one implementation writes the rules and
    the founding gate; this function only resolves what the preview shows and what the result must equal."""
    name = getattr(args, "governance_template", None)
    if not name:
        return
    if mode != "new_from_template":
        raise InstallRefused(
            "--governance-template founds a new Cell and is only valid with --mode new_from_template.\n"
            "An existing Cell opts in itself: python3 scripts/cell-roles.py apply-template "
            f"{name} --confirmed-by human:<id> (preview first). Nothing was written."
        )
    if args.owner_role or args.role_member or args.bind_role or args.four_eyes or args.cell_owner_role:
        raise InstallRefused(
            f"--governance-template {name} sets who decides (every class belongs to the team, alone or jointly).\n"
            "Do not combine it with --owner-role, --role-member, --bind-role, --four-eyes or --cell-owner-role. "
            "Nothing was written."
        )
    path = kit_root / "templates" / "governance" / f"{name}.CELL-GOVERNANCE.yaml"
    if not path.is_file():
        raise InstallRefused(
            f"This kit carries no governance template '{name}' ({path}); it predates the light shape. Nothing was written."
        )
    template = load_kit_roles(kit_root).parse_yaml(path.read_text(encoding="utf-8"))
    owners = template.get("decision_owner_roles") or {}
    joint = [str(c) for c in (template.get("four_eyes_classes") or [])]
    if set(owners) != set(DECISION_CLASSES) or any(v != "team" for v in owners.values()) or any(c not in DECISION_CLASSES for c in joint):
        raise InstallRefused(f"{path} is not a light template (ten classes owned by team). Nothing was written.")
    humans: List[Tuple[str, str]] = []
    for human_id, display in governance.get("_participants") or []:
        if human_id not in [h for h, _ in humans]:
            humans.append((human_id, display or human_id))
    if name == "duo" and len(humans) < 2:
        raise InstallRefused(
            "--governance-template duo needs two named human participants as founders:\n"
            "pass --participant human:<id>:<Display Name> twice (the first two are the founders). Nothing was written."
        )
    if name == "solo" and len(humans) != 1:
        raise InstallRefused(
            f"--governance-template solo is for a Cell with exactly one named human participant ({len(humans)} given):\n"
            "pass --participant human:<id>:<Display Name> once; with two or more people use duo. Nothing was written."
        )
    founders = humans[:2] if name == "duo" else humans[:1]
    if args.confirm and args.confirmed_by not in [h for h, _ in founders]:
        raise InstallRefused(
            "The rules of a Cell are founded by its humans: --confirmed-by must be one of the founders ("
            + ", ".join(h for h, _ in founders) + "). An agent never founds rules. Nothing was written."
        )
    governance["_template"] = {
        "name": name,
        "founders": [{"human_id": h, "display_name": d} for h, d in founders],
        "four_eyes_classes": joint,
        "founding_gate": f"human-gates/GATE-{today().replace('-', '')}-001-team-rules-{name}.md",
    }
    governance["cell_owner_role"] = None
    governance["decision_owner_roles"] = {cls: "team" for cls in DECISION_CLASSES}
    governance["four_eyes_classes"] = joint


def governance_template_record(governance: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """What the manifest and the receipt record about a founding template (None: no template was asked for)."""
    template = governance.get("_template")
    return dict(template) if template else None


def load_kit_roles(kit_root: Path) -> Any:
    """The kit's own scripts/cell-roles.py renders .bcos/CELL-GOVERNANCE.yaml,
    so the installer writes exactly the format the Cell's validator reads."""
    path = kit_root / "scripts" / "cell-roles.py"
    if not path.is_file():
        raise InstallRefused(
            f"This kit ships no scripts/cell-roles.py ({path}); it predates team roles (schema 0.2). "
            "Use a distribution built from a kit that carries it. Nothing was written."
        )
    spec = importlib.util.spec_from_file_location("teamcell_kit_cell_roles", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["teamcell_kit_cell_roles"] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------
# Preview context and rendering
# --------------------------------------------------------------------------


@dataclass
class PreviewContext:
    args: argparse.Namespace
    repo_root: Path
    target: Path
    target_state: TargetState
    mode: str
    source_repo: str
    source_commit_sha: Optional[str]
    source_commit_diagnostic: str
    version_label: str
    clone_source_sha: Optional[str] = None
    clone_source_diagnostic: Optional[str] = None
    governance: Dict[str, Any] = field(default_factory=dict)
    installed_packages: List[Dict[str, Any]] = field(default_factory=list)
    package_plan: Dict[str, Dict[str, Path]] = field(default_factory=dict)
    package_installers: Dict[str, Optional[Path]] = field(default_factory=dict)
    files_created_preview: List[str] = field(default_factory=list)
    files_changed_preview: List[str] = field(default_factory=list)
    files_collision_preview: List[str] = field(default_factory=list)
    rollback_preview: Dict[str, Any] = field(default_factory=dict)
    distribution: Optional[Dict[str, Any]] = None
    personalization: Dict[str, Any] = field(default_factory=dict)


def resolve_kit_root(repo_root: Path, variant: str) -> Path:
    if variant == "teamcell-lite":
        return repo_root / "distribution" / "teamcell-lite" / "bootstrap-kit"
    return repo_root / "distribution" / "bootstrap-kit"


def compute_hydrate_preview(kit_root: Path, target_state: TargetState, include_existing: List[str]) -> Tuple[List[str], List[str], List[str]]:
    if not kit_root.exists():
        raise InstallRefused(f"Template kit not found: {kit_root}")
    created, changed, collisions = [], [], []
    existing = set(target_state.existing_files)
    for rel in list_files(kit_root):
        if rel in existing:
            if rel in include_existing:
                changed.append(rel)
            else:
                collisions.append(rel)
        else:
            created.append(rel)
    return sorted(created), sorted(changed), sorted(collisions)


def refuse_unvalidated_distribution_mode(repo_root: Path, mode: str, variant: str) -> None:
    """A public distribution checkout (it carries SOURCE-MANIFEST.json) offers
    only the install modes its manifest lists as validated, and refuses the
    others before any preview or mutation. The private operator path (no
    manifest) is unchanged."""
    if variant != "teamcell-lite":
        return
    manifest = load_source_manifest(repo_root)
    if manifest is None:
        return
    validated = manifest.get("validated_install_modes") or []
    if mode in validated:
        return
    reasons = {
        "hydrate_existing_repo": "it has a known defect in this release (its post-install closeout "
                                 "fails after files were written), so it is not offered here",
        "clone_existing_cell": "cloning an existing Cell is not validated in this release",
    }
    raise InstallRefused(
        f"Mode {mode} is not offered by this public Teamcell distribution "
        f"({manifest.get('version_label') or 'unversioned'}): {reasons.get(mode, 'it is not validated in this release')}.\n"
        f"Validated modes here: {', '.join(validated) or 'none'}.\n"
        "Repair: install a new Cell into an empty or absent directory with "
        "--mode new_from_template. Nothing was previewed or written."
    )


# --------------------------------------------------------------------------
# Mandatory personalization (project instructions and install-time slots)
# --------------------------------------------------------------------------


def title_from_repository_slug(repository: str) -> str:
    """Same derivation as scripts/personalize-cell.py (kit) and
    scripts/resolve-cell-identity.py: the repository name, title-cased. Used
    only to show the Cell name the preview will record."""
    return re.sub(r"[-_]+", " ", repository.split("/")[-1]).strip().title()


def resolve_instruction_surfaces(values: Sequence[str]) -> List[str]:
    if not values:
        return list(APP_INSTRUCTION_SURFACES)
    chosen: List[str] = []
    for value in values:
        for part in value.split(","):
            part = part.strip()
            if part == "all":
                chosen.extend(APP_INSTRUCTION_SURFACES)
            elif part in ("", "none"):
                continue
            elif part in APP_INSTRUCTION_SURFACES:
                chosen.append(part)
            else:
                raise InstallRefused(
                    f"--instruction-surface {part!r} is not one of {', '.join(APP_INSTRUCTION_SURFACES)}, all, none. "
                    "Nothing was previewed or written."
                )
    return [surface for surface in APP_INSTRUCTION_SURFACES if surface in chosen]


def unbound_roles(governance: Dict[str, Any]) -> List[str]:
    """Roles the ownership block names but no human is bound to. Read from the
    confirmed governance input; never guessed, never bound here."""
    roles = governance.get("roles") or {}
    referenced: List[str] = []
    if governance.get("cell_owner_role"):
        referenced.append(governance["cell_owner_role"])
    for role in (governance.get("decision_owner_roles") or {}).values():
        if role and role not in ("unresolved", "team") and role not in referenced:
            referenced.append(role)
    return [role for role in referenced if not ((roles.get(role) or {}).get("members"))]


def plan_personalization(ctx: "PreviewContext", kit_root: Path, plus_selected: bool) -> Dict[str, Any]:
    """What the mandatory personalization step will generate — shown in the
    preview and later reconciled with the tree, the manifest and the receipt."""
    args = ctx.args
    if ctx.mode != "new_from_template":
        return {
            "applicable": False,
            "reason": f"not run in mode {ctx.mode}: instruction files of an existing repository are never "
                      "generated or overwritten here; run python3 scripts/personalize-cell.py in the Cell "
                      "after reviewing it",
        }
    missing = [rel for rel in PERSONALIZATION_KIT_FILES if not (kit_root / rel).is_file()]
    if missing:
        if args.variant == "teamcell-lite":
            raise InstallRefused(
                "This Teamcell Lite kit ships no personalization step (missing: " + ", ".join(missing) + ").\n"
                "An install without ready project instructions is not a usable Cell. Repair: use a "
                "distribution built from a kit that carries scripts/personalize-cell.py. Nothing was previewed or written."
            )
        return {"applicable": False, "reason": f"variant {args.variant} has no instruction renderer"}
    surfaces = resolve_instruction_surfaces(args.instruction_surface)
    if args.cell_name:
        name, name_source = args.cell_name, "--cell-name"
    elif args.target_repo:
        name = title_from_repository_slug(args.target_repo)
        name_source = "derived from the repository name — pass --cell-name to set it"
    else:
        name, name_source = None, "unresolved — pass --cell-name (or --target-repo) to set it"
    outputs = ["instructions/PROJECT-INSTRUCTIONS.md"]
    outputs += [f"instructions/APP-INSTRUCTIONS-{surface}.md" for surface in surfaces]
    outputs += [PERSONALIZATION_MANIFEST_RELATIVE, PERSONALIZATION_RECORD_RELATIVE]
    filled_in_place = ["README.md (link to the ready instructions)"]
    open_items = [f"role '{role}' is named but has no member (left empty)" for role in unbound_roles(ctx.governance)]
    if plus_selected:
        filled_in_place.append("ONBOARDING.md (Cell name, Cell Update link, frontmatter; link to the ready instructions)")
        if not args.cell_purpose:
            open_items.append("Cell purpose in ONBOARDING.md (never guessed; pass --cell-purpose or edit PROJECT.md)")
    if not args.target_repo:
        open_items.append("repository (no --target-repo: instructions show it as unresolved)")
    if not ctx.governance.get("governance_profile"):
        open_items.append("governance profile (not selected)")
    return {
        "applicable": True,
        "script": PERSONALIZE_SCRIPT_RELATIVE,
        "surfaces": surfaces,
        "cell_name": name,
        "cell_name_source": name_source,
        "repository": args.target_repo,
        "generated_files": outputs,
        "filled_in_place": filled_in_place,
        "open_items": open_items,
        "chatgpt_budget": "checked when chatgpt is selected: target 7200, hard limit 8000 characters",
        "readiness": "the install is not reported as installed unless these outputs exist and pass the Cell's own check",
    }


def run_personalization(ctx: "PreviewContext") -> Dict[str, Any]:
    """Run the installed Cell's own personalization script (single rendering
    path). Any failure aborts the install as a mutation failure."""
    script = ctx.target / PERSONALIZE_SCRIPT_RELATIVE
    if not script.is_file():
        raise MutationFailed(f"personalization script missing in the installed Cell: {script}")
    plan = ctx.personalization
    cmd = [sys.executable, str(script), "--root", str(ctx.target), "apply", "--json",
           "--confirmed-by", str(ctx.args.confirmed_by), "--created-date", today(),
           "--surface", ",".join(plan["surfaces"]) if plan["surfaces"] else "none"]
    if ctx.args.cell_name:
        cmd += ["--cell-name", ctx.args.cell_name]
    if ctx.args.cell_purpose:
        cmd += ["--cell-purpose", ctx.args.cell_purpose]
    if ctx.args.target_repo:
        cmd += ["--repository", ctx.args.target_repo]
    for pkg in ctx.installed_packages:
        cmd += ["--installed-package", str(pkg["package_id"])]
    result = subprocess.run(cmd, capture_output=True, text=True)
    try:
        data = json.loads(result.stdout)
    except ValueError:
        data = None
    if result.returncode != 0 or not isinstance(data, dict):
        raise MutationFailed(
            f"personalization ({PERSONALIZE_SCRIPT_RELATIVE} apply) failed (exit {result.returncode}):\n"
            f"{result.stdout}\n{result.stderr}"
        )
    return data


def personalization_manifest_block(ctx: "PreviewContext", mutation: "MutationResult") -> Dict[str, Any]:
    if not ctx.personalization.get("applicable") or mutation.personalization is None:
        return {"status": "not_applicable", "reason": ctx.personalization.get("reason", "not applicable")}
    data = mutation.personalization
    return {
        "status": "generated",
        "generator": PERSONALIZE_SCRIPT_RELATIVE,
        "manifest": PERSONALIZATION_MANIFEST_RELATIVE,
        "required_outputs": data.get("required_outputs") or [],
        "surfaces": data.get("surfaces") or [],
        "cell_name": data.get("cell_name"),
        "cell_name_source": data.get("cell_name_source"),
        "repository": data.get("repository"),
        "unresolved": data.get("unresolved") or [],
    }


def build_context(args: argparse.Namespace, repo_root: Path) -> PreviewContext:
    target = Path(args.target).expanduser().resolve()
    target_state = compute_target_state(target)

    resolution = resolve_candidates(args.mode, args.clone_source, args.instruction, target_state)
    if not resolution.candidates:
        raise InstallRefused(
            "No installation mode's preconditions are satisfied by the given target/source.\n"
            f"Target: {target}\n"
            f"Target state: {'populated' if target_state.is_populated else 'empty-or-absent'}\n"
            f"Reason: {resolution.reason}\n"
            "Repair: pass --mode {new_from_template|hydrate_existing_repo|clone_existing_cell} "
            "explicitly with a target that satisfies that mode's own precondition, or "
            "--clone-source <owner/repo|path> to name a concrete Cell to clone."
        )
    if len(resolution.candidates) > 1:
        raise InstallAmbiguous(resolution.candidates, resolution.reason)

    mode = resolution.candidates[0]
    refuse_unvalidated_distribution_mode(repo_root, mode, args.variant)

    distribution_info: Optional[Dict[str, Any]] = None
    if mode == "clone_existing_cell":
        source_repo = args.clone_source
        if args.source_commit_sha:
            sha, diag = args.source_commit_sha, "explicit --source-commit-sha override"
        elif is_local_path(source_repo):
            sha, diag = resolve_local_commit_sha(Path(source_repo).expanduser().resolve(), args.clone_ref)
        else:
            sha, diag = resolve_remote_commit_sha(source_repo, args.clone_ref)
        version_label = "unversioned" if is_local_path(source_repo) else resolve_version_label(source_repo)
    else:
        source_manifest = load_source_manifest(repo_root) if args.variant == "teamcell-lite" else None
        if source_manifest is not None and not args.source_repo:
            kit_root_for_hash = resolve_kit_root(repo_root, args.variant)
            if not kit_root_for_hash.exists():
                raise InstallRefused(f"Template kit not found: {kit_root_for_hash}")
            expected_hash = (source_manifest.get("kit") or {}).get("tree_sha256")
            actual_hash = kit_tree_sha256(kit_root_for_hash)
            base_label = source_manifest.get("version_label") or "unversioned"
            distribution_info = {
                "manifest": str(SOURCE_MANIFEST_RELATIVE_PATH),
                "expected_kit_tree_sha256": expected_hash,
                "actual_kit_tree_sha256": actual_hash,
                "kit_integrity": "verified" if expected_hash == actual_hash else "MODIFIED",
            }
            source_repo = distribution_source_identity(repo_root)
            if args.source_commit_sha:
                sha, diag = args.source_commit_sha, "explicit --source-commit-sha override"
            else:
                sha, diag = resolve_local_commit_sha(repo_root, args.source_ref)
                diag = f"{diag} (distribution checkout {repo_root})"
            version_label = base_label if expected_hash == actual_hash else f"{base_label}+local-modifications"
        else:
            source_repo = args.source_repo or default_source_repo(args.variant)
    if mode != "clone_existing_cell" and distribution_info is None:
        if args.source_commit_sha:
            sha, diag = args.source_commit_sha, "explicit --source-commit-sha override"
        elif source_repo == DEFAULT_STABLE_SOURCE_REPO and not args.source_repo:
            # The "stable" kit lives natively in this checkout — resolve its
            # provenance from repo_root's own HEAD rather than a remote call.
            sha, diag = resolve_local_commit_sha(repo_root, args.source_ref)
        elif is_local_path(source_repo):
            sha, diag = resolve_local_commit_sha(Path(source_repo).expanduser().resolve(), args.source_ref)
        else:
            sha, diag = resolve_remote_commit_sha(source_repo, args.source_ref)
        version_label = (
            "unversioned"
            if (is_local_path(source_repo) or source_repo == DEFAULT_STABLE_SOURCE_REPO)
            else resolve_version_label(source_repo)
        )

    governance = build_governance_block(args)
    apply_governance_template(args, governance, mode, resolve_kit_root(repo_root, args.variant))

    installed_packages = [
        {
            "package_id": "teamcell-lite-baseline" if args.variant == "teamcell-lite" else "teamcell-stable-baseline",
            "source_repository": source_repo,
            "source_commit_sha": sha or "UNRESOLVED",
            "version_label": version_label,
        }
    ]
    for pkg in args.package:
        if "=" not in pkg or "@" not in pkg:
            raise InstallRefused(f"--package expects PACKAGE_ID=REPO@REF, got: {pkg!r}")
        pkg_id, rest = pkg.split("=", 1)
        pkg_repo, pkg_ref = rest.split("@", 1)
        pkg_sha, _ = (
            resolve_local_commit_sha(Path(pkg_repo).expanduser().resolve(), pkg_ref)
            if is_local_path(pkg_repo)
            else resolve_remote_commit_sha(pkg_repo, pkg_ref)
        )
        installed_packages.append(
            {
                "package_id": pkg_id,
                "source_repository": pkg_repo,
                "source_commit_sha": pkg_sha or "UNRESOLVED",
                "version_label": pkg_ref,
            }
        )

    ctx = PreviewContext(
        args=args,
        repo_root=repo_root,
        target=target,
        target_state=target_state,
        mode=mode,
        source_repo=source_repo,
        source_commit_sha=sha,
        source_commit_diagnostic=diag,
        version_label=version_label,
        governance=governance,
        installed_packages=installed_packages,
        distribution=distribution_info,
    )

    if mode == "new_from_template":
        kit_root = resolve_kit_root(repo_root, args.variant)
        if not kit_root.exists():
            raise InstallRefused(
                f"Template kit not found: {kit_root}\n"
                f"The '{args.variant}' variant is not shipped in this checkout. "
                "Repair: use --variant teamcell-lite (the default), or run from a "
                "checkout that contains this variant's kit."
            )
        packages = load_package_manifest(kit_root)
        selected_optional_ids = resolve_selected_optional_packages(packages, args.optional_package)
        if packages:
            package_plan = resolve_package_plan(kit_root, packages, selected_optional_ids)
            ctx.package_plan = package_plan
            ctx.package_installers = {
                pkg_id: (kit_root / find_package(packages, pkg_id)["installer"])
                if find_package(packages, pkg_id).get("installer")
                else None
                for pkg_id in package_plan
            }
            ctx.files_created_preview = sorted(
                {
                    rel
                    for pkg_id, mapping in package_plan.items()
                    for rel in (
                        installer_declared_targets(ctx.package_installers[pkg_id])
                        if ctx.package_installers.get(pkg_id) is not None
                        else mapping
                    )
                }
            )
            for pkg_id in selected_optional_ids:
                installed_packages.append(
                    {
                        "package_id": pkg_id,
                        "source_repository": source_repo,
                        "source_commit_sha": sha or "UNRESOLVED",
                        "version_label": version_label if distribution_info else "bundled-with-teamcell-lite-baseline",
                    }
                )
        else:
            ctx.files_created_preview = [] if not kit_root.exists() else list_files(kit_root)
        ctx.files_created_preview.append(".bcos/CELL-GOVERNANCE.yaml")
        if governance.get("_template"):
            ctx.files_created_preview.append(governance["_template"]["founding_gate"])
        ctx.personalization = plan_personalization(
            ctx, kit_root, any(pkg["package_id"] == "teamcell-plus-profile" for pkg in ctx.installed_packages)
        )
        if ctx.personalization.get("applicable"):
            ctx.files_created_preview = sorted(
                set(ctx.files_created_preview) | set(ctx.personalization["generated_files"])
            )
        ctx.rollback_preview = {
            "method": "manual",
            "ref": None,
            "notes": f"New target with no prior Git history — roll back by deleting the directory: rm -rf {target}",
        }
    elif mode == "hydrate_existing_repo":
        kit_root = resolve_kit_root(repo_root, args.variant)
        created, changed, collisions = compute_hydrate_preview(kit_root, target_state, args.include_existing)
        if ".bcos/CELL-GOVERNANCE.yaml" not in target_state.existing_files:
            created.append(".bcos/CELL-GOVERNANCE.yaml")
        ctx.files_created_preview = created
        ctx.files_changed_preview = changed
        ctx.files_collision_preview = collisions
        ctx.personalization = plan_personalization(ctx, kit_root, False)
        pre_head, _ = resolve_local_commit_sha(target, "HEAD") if (target / ".git").exists() else (None, "no local .git")
        ctx.rollback_preview = (
            {"method": "git_reset_to_ref", "ref": pre_head, "notes": "Reset the target to its pre-install HEAD."}
            if pre_head
            else {
                "method": "manual",
                "ref": None,
                "notes": "Target has no Git history yet — manually delete the newly created files listed above to roll back.",
            }
        )
    else:  # clone_existing_cell
        clone_paths = args.clone_paths or ["(full source tree)"]
        ctx.personalization = plan_personalization(ctx, resolve_kit_root(repo_root, args.variant), False)
        ctx.files_created_preview = clone_paths
        ctx.clone_source_sha = sha
        ctx.clone_source_diagnostic = diag
        pre_head, _ = resolve_local_commit_sha(target, "HEAD") if (target / ".git").exists() else (None, "no local .git")
        ctx.rollback_preview = (
            {"method": "git_reset_to_ref", "ref": pre_head, "notes": "Reset the target to its pre-install HEAD."}
            if pre_head
            else {
                "method": "manual",
                "ref": None,
                "notes": f"New target with no prior Git history — roll back by deleting the directory: rm -rf {target}",
            }
        )

    return ctx


def render_governance_lines(governance: Dict[str, Any]) -> List[str]:
    lines = []
    profile = governance["governance_profile"]
    if profile is None:
        lines.append("  governance_profile: null (legacy_unresolved: true — required and not yet supplied)")
        lines.append("    -> pass --governance-profile {quick_build|operating_team|compliance_safety} "
                      "and --governance-selected-by to set it explicitly.")
    else:
        lines.append(f"  governance_profile: {profile} (selected_by: {governance['selected_by']}, "
                      f"selected_at: {governance['selected_at']})")
    lines.append("  team roles: schema 0.2, kept once in .bcos/CELL-GOVERNANCE.yaml")
    owner_role = governance["cell_owner_role"] or "null (no global owner; each class names its decider)"
    lines.append(f"  cell_owner_role: {owner_role}")
    roles = governance.get("roles") or {}
    founder = None
    lines.append("  decision classes (gate under the profile / who may decide):")
    for cls in DECISION_CLASSES:
        owner = governance["decision_owner_roles"][cls]
        gate = "?" if profile not in GATED_BY_PROFILE else ("gate" if cls in GATED_BY_PROFILE[profile] else "no gate")
        if owner == "unresolved":
            who = "nobody yet — unresolved (only this action waits)"
        elif owner == "team":
            who = "whole team (every active participant)"
        else:
            humans = [m["human_id"] for m in (roles.get(owner) or {}).get("members") or []]
            who = f"role {owner}: " + (", ".join(humans) if humans else "no member yet (only this action waits)")
        if cls in (governance.get("four_eyes_classes") or []):
            who += " — four eyes"
        lines.append(f"    {cls}: {gate}; {who}")
    if roles:
        lines.append("  roles:")
        for role, entry in roles.items():
            members = entry.get("members") or []
            if members:
                for m in members:
                    founder = m.get("assigned_by")
                lines.append(f"    {role}: " + ", ".join(f"{m['human_id']} ({m['display_name']})" for m in members))
            else:
                lines.append(f"    {role}: no member (named, unstaffed)")
    else:
        lines.append("  roles: {} (no role named)")
    if governance.get("delivery_targets"):
        lines.append("  approved delivery targets:")
        for target in governance["delivery_targets"]:
            founder = target.get("approved_by")
            lines.append(f"    {target['id']}: {target['release_path']} -> {target['audience']}")
    if founder is not None or any((roles.get(r) or {}).get("members") for r in roles):
        lines.append(f"  founded by: {founder or 'the human passed as --confirmed-by (required with --confirm)'} "
                     "(assigned_via: installation)")
    extra = governance.get("_participants") or []
    if extra:
        lines.append("  participants without a role: " + ", ".join(h for h, _ in extra))
    template = governance.get("_template")
    if template:
        joint = template["four_eyes_classes"]
        alone = [cls for cls in DECISION_CLASSES if cls not in joint]
        lines.append(f"  governance template: {template['name']} (explicit --governance-template; the light shape: every "
                     "decision alone or jointly, role table schema 0.2 unchanged)")
        lines.append("    alone - one team member decides: " + (", ".join(alone) or "none"))
        lines.append("    joint - two different team members consent: " + (", ".join(joint) or "none"))
        if FIXED_RULE_CLASS in joint:
            lines.append(f"    {FIXED_RULE_CLASS} (team and rules) is joint and fixed: the rule commands never change it")
        lines.append("    founders: " + ", ".join(f"{f['human_id']} ({f['display_name']})" for f in template["founders"]))
        lines.append(f"    founding record: {template['founding_gate']} - an accepted {FIXED_RULE_CLASS} gate naming "
                     + ("both founders" if len(template["founders"]) == 2 else "the founder")
                     + ", written by the Cell's own scripts/cell-roles.py apply-template")
        lines.append("    later changes: scripts/cell-roles.py propose-rule, approved by a second, different team member")
    return lines


def render_personalization_lines(plan: Dict[str, Any]) -> List[str]:
    lines = ["personalization (mandatory part of --confirm; generated from confirmed setup data, nothing invented):"]
    if not plan.get("applicable"):
        lines.append(f"  not applicable — {plan.get('reason', 'no personalization plan')}")
        return lines
    lines.append(f"  script: {plan['script']} (the installed Cell's own; single rendering path)")
    lines.append(f"  cell_name: {plan['cell_name'] or 'unresolved'} ({plan['cell_name_source']})")
    lines.append(f"  repository: {plan['repository'] or 'unresolved'}")
    lines.append(f"  instruction_surfaces: {', '.join(plan['surfaces']) or 'none (shared project block only)'}")
    lines.append(f"  generated files ({len(plan['generated_files'])}, included in the file list below and in the receipt):")
    for rel in plan["generated_files"]:
        lines.append(f"    + {rel}")
    lines.append("  filled in place (exact known slots only; human text is never touched):")
    for item in plan["filled_in_place"]:
        lines.append(f"    ~ {item}")
    lines.append("  stays unresolved, never guessed:")
    for item in plan["open_items"] or ["nothing known"]:
        lines.append(f"    ! {item}")
    lines.append(f"  budget: {plan['chatgpt_budget']}")
    lines.append(f"  readiness: {plan['readiness']}")
    lines.append("  lifecycle: generated is not reviewed, not activated in any app, not team-ready")
    return lines


def render_preview_text(ctx: PreviewContext) -> str:
    lines: List[str] = []
    lines.append("=" * 78)
    lines.append("TEAMCELL INSTALLATION PREVIEW — no files have been written yet")
    lines.append("=" * 78)
    lines.append(f"installation_mode: {ctx.mode}")
    lines.append("")
    lines.append("source:")
    lines.append(f"  repository: {ctx.source_repo}")
    lines.append(f"  commit_sha: {ctx.source_commit_sha or 'UNRESOLVED (' + ctx.source_commit_diagnostic + ')'}")
    lines.append(f"  version_label: {ctx.version_label}")
    if ctx.distribution:
        lines.append(f"  distribution_manifest: {ctx.distribution['manifest']}")
        lines.append(f"  kit_integrity: {ctx.distribution['kit_integrity']} "
                     f"(kit tree sha256 {ctx.distribution['actual_kit_tree_sha256']}"
                     + ("" if ctx.distribution['kit_integrity'] == "verified"
                        else f", manifest expects {ctx.distribution['expected_kit_tree_sha256']}")
                     + ")")
    if ctx.mode == "clone_existing_cell":
        lines.append("  clone_source:")
        lines.append(f"    repository: {ctx.args.clone_source}")
        lines.append(f"    commit_sha: {ctx.clone_source_sha or 'UNRESOLVED (' + str(ctx.clone_source_diagnostic) + ')'}")
        lines.append("    installation_receipt_ref: (resolved at receipt-generation time if the source Cell has one)")
    lines.append("")
    lines.append("target:")
    lines.append(f"  repository: {ctx.args.target_repo or 'null (local-only for now)'}")
    lines.append(f"  path: {ctx.target}")
    lines.append(f"  state: {'already a Cell (' + ', '.join(ctx.target_state.already_cell_markers) + ')' if ctx.target_state.is_already_cell else ('populated' if ctx.target_state.is_populated else 'empty-or-absent')}")
    lines.append("")
    lines.append("governance:")
    lines.extend(render_governance_lines(ctx.governance))
    lines.append("")
    lines.append("installed_packages:")
    for pkg in ctx.installed_packages:
        lines.append(f"  - {pkg['package_id']}: {pkg['source_repository']}@{pkg['source_commit_sha']} ({pkg['version_label']})")
    lines.append("")
    lines.extend(render_personalization_lines(ctx.personalization))
    lines.append("")
    lines.append("files:")
    lines.append(f"  created ({len(ctx.files_created_preview)}):")
    for p in ctx.files_created_preview[:40]:
        lines.append(f"    + {p}")
    if len(ctx.files_created_preview) > 40:
        lines.append(f"    ... and {len(ctx.files_created_preview) - 40} more")
    if ctx.files_changed_preview:
        lines.append(f"  changed ({len(ctx.files_changed_preview)}):")
        for p in ctx.files_changed_preview:
            lines.append(f"    ~ {p}")
    if ctx.files_collision_preview:
        lines.append(f"  SKIPPED — collides with an existing target file, left untouched ({len(ctx.files_collision_preview)}):")
        for p in ctx.files_collision_preview:
            lines.append(f"    ! {p}  (pass --include-existing {p} to explicitly overwrite this one file)")
    lines.append("")
    lines.append("rollback:")
    lines.append(f"  method: {ctx.rollback_preview['method']}")
    lines.append(f"  ref: {ctx.rollback_preview['ref']}")
    lines.append(f"  notes: {ctx.rollback_preview['notes']}")
    lines.append("")
    lines.append("-" * 78)
    lines.append("No mutation has occurred. Re-run this exact command with --confirm and")
    lines.append("--confirmed-by human:<id>|agent:<id> to perform this install.")
    lines.append("-" * 78)
    return "\n".join(lines)


def render_preview_json(ctx: PreviewContext) -> Dict[str, Any]:
    return {
        "installation_mode": ctx.mode,
        "source": {
            "repository": ctx.source_repo,
            "commit_sha": ctx.source_commit_sha,
            "version_label": ctx.version_label,
            "distribution": ctx.distribution,
            "clone_source": (
                {
                    "repository": ctx.args.clone_source,
                    "commit_sha": ctx.clone_source_sha,
                }
                if ctx.mode == "clone_existing_cell"
                else None
            ),
        },
        "target": {
            "repository": ctx.args.target_repo,
            "path": str(ctx.target),
        },
        "governance": governance_file_payload(ctx.governance),
        "governance_template": governance_template_record(ctx.governance),
        "installed_packages": ctx.installed_packages,
        "personalization": ctx.personalization,
        "files": {
            "created": ctx.files_created_preview,
            "changed": ctx.files_changed_preview,
            "skipped_collisions": ctx.files_collision_preview,
        },
        "rollback": ctx.rollback_preview,
        "confirmed": False,
    }


# --------------------------------------------------------------------------
# Preflight invocation
# --------------------------------------------------------------------------


def run_preflight(repo_root: Path, ctx: PreviewContext) -> Tuple[bool, str]:
    preflight = repo_root / "scripts" / "teamcell-install-preflight.sh"
    if not preflight.exists():
        return False, f"preflight script missing: {preflight}"
    # In distribution mode the kit is read from this local checkout, so the
    # preflight checks local readability, not remote access to an identity.
    source_location = str(ctx.repo_root) if ctx.distribution else ctx.source_repo
    cmd = [str(preflight), str(ctx.target), "--mode", ctx.mode, "--source-repo", source_location]
    if ctx.mode == "clone_existing_cell" and ctx.args.clone_source and not is_local_path(ctx.args.clone_source):
        cmd += ["--package-repo", ctx.args.clone_source]
    for pkg in ctx.args.package:
        if "=" in pkg and "@" in pkg:
            _, rest = pkg.split("=", 1)
            pkg_repo = rest.split("@", 1)[0]
            if not is_local_path(pkg_repo):
                cmd += ["--package-repo", pkg_repo]
    result = subprocess.run(cmd)
    return result.returncode == 0, f"exit code {result.returncode}"


# --------------------------------------------------------------------------
# Mutation
# --------------------------------------------------------------------------


@dataclass
class MutationResult:
    created: List[str]
    changed: List[str]
    skipped_collisions: List[str] = field(default_factory=list)
    pre_install_head: Optional[str] = None
    notes: str = ""
    personalization: Optional[Dict[str, Any]] = None


def write_governance_file_if_absent(target: Path, governance: Dict[str, Any], kit_root: Path) -> Optional[str]:
    gov_path = target / ".bcos" / "CELL-GOVERNANCE.yaml"
    if gov_path.exists():
        return None
    gov_path.parent.mkdir(parents=True, exist_ok=True)
    roles_module = load_kit_roles(kit_root)
    gov_path.write_text(roles_module.dump_governance(governance_file_payload(governance)), encoding="utf-8")
    return ".bcos/CELL-GOVERNANCE.yaml"


def sync_team_profile(
    target: Path, governance: Dict[str, Any], confirmed_by: Optional[str] = None
) -> Optional[str]:
    """Write the install's people into TEAM-PROFILE.md in the schema 0.2 shape
    (kernel/schemas/teamcell-cell-ownership.schema.md, "One leading place"):
    participants[] = every role member and --participant, in input order;
    `ownership_source: .bcos/CELL-GOVERNANCE.yaml` instead of a second copy of
    the role table; legacy owner fields only as the derived mirror of the
    default role (set when exactly one member holds it, else null) and
    decision_authority only when a default role exists.

    Acts only when the install named people: an install without any person
    leaves the template's own fictional example team (already schema 0.2)
    untouched. `new_from_template` only -- an existing repository's
    TEAM-PROFILE.md is never overwritten here.
    """
    roles = governance.get("roles") or {}
    people: List[Tuple[str, str]] = []
    for role in roles:
        for member in (roles[role] or {}).get("members") or []:
            if member["human_id"] not in [h for h, _ in people]:
                people.append((member["human_id"], member.get("display_name") or member["human_id"]))
    for human_id, display in governance.get("_participants") or []:
        if human_id not in [h for h, _ in people]:
            people.append((human_id, display or human_id))
    if not people:
        return None
    profile_path = target / "TEAM-PROFILE.md"
    if not profile_path.exists():
        return None

    text = profile_path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return None
    end_idx = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break
    if end_idx is None:
        return None

    frontmatter_text = "".join(lines[1:end_idx])
    body_text = "".join(lines[end_idx + 1:])

    import yaml  # already a soft dependency of this script (see write_yaml)

    fm = yaml.safe_load(frontmatter_text) or {}
    for key in ("cell_owner_role", "decision_owner_roles", "role_bindings"):
        fm.pop(key, None)

    # Defect #1 (BRIEF-20260717-004): never keep the raw human:{{CELL_OWNER_ID}}
    # token; provenance only, set from a real confirmed_by identity or null.
    provenance = resolve_cell_identity.resolve_on_behalf_of_human_id(
        target, confirmed_by_override=confirmed_by
    )
    fm["on_behalf_of_human_id"] = provenance.value

    cell_owner_role = governance.get("cell_owner_role")
    owner_humans = [m["human_id"] for m in (roles.get(cell_owner_role) or {}).get("members") or []] if cell_owner_role else []
    single = owner_humans[0] if len(owner_humans) == 1 else None
    display_of = dict(people)
    for key in ("decision_owner", "decision_owner_id", "decision_owner_display"):
        fm.pop(key, None)
    if cell_owner_role:
        fm["decision_owner"] = display_of.get(single) if single else None
        fm["decision_owner_id"] = single
        fm["decision_owner_display"] = display_of.get(single) if single else None
    fm["ownership_source"] = ".bcos/CELL-GOVERNANCE.yaml"
    participants: List[Dict[str, Any]] = []
    for human_id, display in people:
        row: Dict[str, Any] = {"human_id": human_id, "display_name": display, "github": None, "role": "member"}
        if cell_owner_role:
            row["decision_authority"] = human_id in owner_humans
        participants.append(row)
    fm.pop("participants", None)
    fm["participants"] = participants

    new_frontmatter = yaml.safe_dump(fm, sort_keys=False, default_flow_style=False, allow_unicode=True, width=10**6)
    new_text = "---\n" + new_frontmatter + "---\n" + body_text
    new_text = _rewrite_participant_registry_table(new_text, participants)
    new_text = _rewrite_team_members_bullet(new_text, participants)

    profile_path.write_text(new_text, encoding="utf-8")
    return "TEAM-PROFILE.md"


def _rewrite_participant_registry_table(text: str, participants: List[Dict[str, Any]]) -> str:
    lines = text.splitlines(keepends=True)
    header_idx = None
    for i, line in enumerate(lines):
        if line.strip().startswith("| Human ID |"):
            header_idx = i
            break
    if header_idx is None:
        return text
    data_start = header_idx + 2  # header row, then the "|---|...|" separator row
    data_end = data_start
    while data_end < len(lines) and lines[data_end].lstrip().startswith("|"):
        data_end += 1
    with_authority = "Decision Authority" in lines[header_idx]
    new_rows = [
        f"| `{p['human_id']}` | {p['display_name']} | `{p['github'] or 'null'}` | {p['role']} |"
        + (f" {'yes' if p.get('decision_authority') else 'no'} |" if with_authority else "") + "\n"
        for p in participants
    ]
    return "".join(lines[:data_start] + new_rows + lines[data_end:])


def _rewrite_team_members_bullet(text: str, participants: List[Dict[str, Any]]) -> str:
    names = ", ".join(f"{p['display_name']} (`{p['human_id']}`)" for p in participants)
    lines = text.splitlines(keepends=True)
    out: List[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.lstrip()
        if stripped.startswith("- Example members:") or stripped.startswith("- Members:"):
            indent = line[: len(line) - len(stripped)]
            out.append(f"{indent}- Members: {names}.\n")
            i += 1
            # The template's own "Example members: ... and Contributor" bullet
            # wraps onto a following indented continuation line (no leading
            # "-") -- consume it too, or its fictional residue
            # ("(`human:example-contributor`) -- replace with your team.")
            # survives untouched next to the real synced owner above it.
            while (
                i < len(lines)
                and lines[i].strip()
                and not lines[i].lstrip().startswith("-")
                and not lines[i].lstrip().startswith("#")
            ):
                i += 1
            continue
        out.append(line)
        i += 1
    return "".join(out)


def write_yaml(path: Path, data: Dict[str, Any]) -> None:
    try:
        import yaml  # type: ignore

        with path.open("w", encoding="utf-8") as fh:
            yaml.safe_dump(data, fh, sort_keys=False, default_flow_style=False)
    except ImportError:
        path.write_text(_manual_yaml_dump(data), encoding="utf-8")


def _manual_yaml_dump(data: Any, indent: int = 0) -> str:
    """Minimal, dependency-free YAML dumper for the flat/nested dict shapes
    this script produces. Used only when PyYAML is unavailable."""
    pad = "  " * indent
    lines: List[str] = []
    if isinstance(data, dict):
        if not data:
            return "{}\n"
        for key, value in data.items():
            if isinstance(value, (dict, list)) and value:
                lines.append(f"{pad}{key}:")
                lines.append(_manual_yaml_dump(value, indent + 1).rstrip("\n"))
            else:
                lines.append(f"{pad}{key}: {_yaml_scalar(value)}")
    elif isinstance(data, list):
        if not data:
            return "[]\n"
        for item in data:
            if isinstance(item, dict):
                lines.append(f"{pad}-")
                lines.append(_manual_yaml_dump(item, indent + 1).rstrip("\n"))
            else:
                lines.append(f"{pad}- {_yaml_scalar(item)}")
    return "\n".join(lines) + "\n"


def _yaml_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        if value == "" or re.search(r"[:#\n]", value):
            return json.dumps(value)
        return value
    return str(value)


def capture_pre_install_head(target: Path) -> Optional[str]:
    if not (target / ".git").exists():
        return None
    sha, _ = resolve_local_commit_sha(target, "HEAD")
    return sha


def found_with_governance_template(ctx: PreviewContext) -> None:
    """Write the Cell as it is before its founding (every class unresolved, its people registered), then let the
    Cell's own scripts/cell-roles.py apply the template: it writes the rules and the founding gate. The result
    must equal what the preview showed, byte for byte."""
    template = ctx.governance["_template"]
    kit_root = resolve_kit_root(ctx.repo_root, ctx.args.variant)
    final = governance_file_payload(ctx.governance)
    before = dict(final)
    before["decision_owner_roles"] = {cls: "unresolved" for cls in DECISION_CLASSES}
    before["four_eyes_classes"] = []
    write_governance_file_if_absent(ctx.target, before, kit_root)
    sync_team_profile(ctx.target, ctx.governance, confirmed_by=ctx.args.confirmed_by)
    founders = [f["human_id"] for f in template["founders"]]
    second = [h for h in founders if h != ctx.args.confirmed_by]
    cmd = [sys.executable or "python3", str(ctx.target / "scripts" / "cell-roles.py"), "--root", str(ctx.target),
           "apply-template", template["name"], "--confirmed-by", str(ctx.args.confirmed_by)]
    if second:
        cmd += ["--second", second[0]]
    cmd += ["--on", today(), "--confirm"]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise MutationFailed(f"cell-roles.py apply-template {template['name']} failed (exit {result.returncode}):\n"
                             f"{result.stdout}\n{result.stderr}")
    written = (ctx.target / ".bcos" / "CELL-GOVERNANCE.yaml").read_text(encoding="utf-8")
    expected = load_kit_roles(kit_root).dump_governance(final)
    if written != expected:
        raise MutationFailed("the founded .bcos/CELL-GOVERNANCE.yaml differs from the confirmed preview")
    if not (ctx.target / template["founding_gate"]).is_file():
        raise MutationFailed(f"the founding gate {template['founding_gate']} was not written")


def mutate_new_from_template(ctx: PreviewContext) -> MutationResult:
    bootstrap = ctx.repo_root / "scripts" / "bootstrap-team-cell.sh"
    if not bootstrap.exists():
        raise MutationFailed(f"bootstrap-team-cell.sh not found: {bootstrap}")
    pre_files = set(ctx.target_state.existing_files)
    pre_head = capture_pre_install_head(ctx.target)
    result = subprocess.run(
        [str(bootstrap), "--variant", ctx.args.variant, str(ctx.target)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise MutationFailed(
            f"bootstrap-team-cell.sh --variant {ctx.args.variant} {ctx.target} failed "
            f"(exit {result.returncode}):\n{result.stdout}\n{result.stderr}"
        )
    # bootstrap-team-cell.sh already installed teamcell-lite-baseline (its own
    # exclusion of profiles/ matches that package's manifest entry exactly).
    # Install every OTHER selected package (packages/PACKAGES.yaml) on top —
    # TASK-20260717-007, FAIL-PATTERN-20260717-015. Prefer the package's own
    # installer script (it may have side effects a flat copy would miss,
    # e.g. a CONTEXT_INDEX.md routing append); fall back to the generic
    # path-mapped copy only when no installer is declared.
    for package_id, mapping in ctx.package_plan.items():
        if package_id == "teamcell-lite-baseline":
            continue
        installer = ctx.package_installers.get(package_id)
        if installer is not None:
            if not installer.exists():
                raise MutationFailed(f"package {package_id!r} installer not found: {installer}")
            pkg_result = subprocess.run(
                [str(installer), str(ctx.target)], capture_output=True, text=True
            )
            if pkg_result.returncode != 0:
                raise MutationFailed(
                    f"{installer} {ctx.target} failed (exit {pkg_result.returncode}):\n"
                    f"{pkg_result.stdout}\n{pkg_result.stderr}"
                )
        else:
            for target_rel, src in mapping.items():
                dest = ctx.target / target_rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
    if ctx.governance.get("_template"):
        found_with_governance_template(ctx)
    else:
        write_governance_file_if_absent(ctx.target, ctx.governance, resolve_kit_root(ctx.repo_root, ctx.args.variant))
        sync_team_profile(ctx.target, ctx.governance, confirmed_by=ctx.args.confirmed_by)
    # Mandatory personalization runs last: it reads the just-written governance
    # file and the installed procedures, so its facts are the Cell's own.
    personalization = run_personalization(ctx) if ctx.personalization.get("applicable") else None
    post_files = set(list_files(ctx.target))
    created = sorted(post_files - pre_files)
    return MutationResult(
        created=created, changed=[], pre_install_head=pre_head, notes=result.stdout,
        personalization=personalization,
    )


def mutate_hydrate_existing_repo(ctx: PreviewContext) -> MutationResult:
    kit_root = resolve_kit_root(ctx.repo_root, ctx.args.variant)
    if not kit_root.exists():
        raise MutationFailed(f"Template kit not found: {kit_root}")
    pre_head = capture_pre_install_head(ctx.target)
    created: List[str] = []
    changed: List[str] = []
    collisions: List[str] = []
    for rel in list_files(kit_root):
        src = kit_root / rel
        dest = ctx.target / rel
        if dest.exists():
            if rel in ctx.args.include_existing:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                changed.append(rel)
            else:
                collisions.append(rel)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        created.append(rel)
    gov_written = write_governance_file_if_absent(ctx.target, ctx.governance, kit_root)
    if gov_written:
        created.append(gov_written)
    return MutationResult(
        created=sorted(created),
        changed=sorted(changed),
        skipped_collisions=sorted(collisions),
        pre_install_head=pre_head,
    )


def mutate_clone_existing_cell(ctx: PreviewContext) -> MutationResult:
    source = ctx.args.clone_source
    pre_head = capture_pre_install_head(ctx.target)
    pre_files = set(ctx.target_state.existing_files)

    with tempfile.TemporaryDirectory(prefix="teamcell-clone-source-") as tmp:
        clone_dir = Path(tmp) / "source"
        if is_local_path(source):
            shutil.copytree(
                Path(source).expanduser().resolve(),
                clone_dir,
                ignore=shutil.ignore_patterns(".git"),
            )
        else:
            result = subprocess.run(
                ["gh", "repo", "clone", source, str(clone_dir), "--", "--quiet"],
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                raise MutationFailed(
                    f"gh repo clone {source} failed (exit {result.returncode}): {result.stderr}"
                )
            if ctx.args.clone_ref:
                checkout = subprocess.run(
                    ["git", "-C", str(clone_dir), "checkout", "--quiet", ctx.args.clone_ref],
                    capture_output=True,
                    text=True,
                )
                if checkout.returncode != 0:
                    raise MutationFailed(
                        f"git checkout {ctx.args.clone_ref} in cloned source failed: {checkout.stderr}"
                    )
            shutil.rmtree(clone_dir / ".git", ignore_errors=True)

        selected_paths = ctx.args.clone_paths or ["."]
        source_files: List[str] = []
        for sel in selected_paths:
            sel_path = clone_dir / sel
            if sel_path.is_dir():
                source_files.extend(
                    str((Path(sel) / f)) if sel != "." else f for f in list_files(sel_path)
                )
            elif sel_path.is_file():
                source_files.append(sel)

        ctx.target.mkdir(parents=True, exist_ok=True)
        created, changed = [], []
        for rel in sorted(set(source_files)):
            src = clone_dir / rel
            dest = ctx.target / rel
            existed = str(rel) in pre_files
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            (changed if existed else created).append(rel)

    if not ctx.args.carry_over_governance:
        gov_path = ctx.target / ".bcos" / "CELL-GOVERNANCE.yaml"
        was_copied = gov_path.exists() and str(Path(".bcos") / "CELL-GOVERNANCE.yaml") in (created + changed)
        gov_path.parent.mkdir(parents=True, exist_ok=True)
        roles_module = load_kit_roles(resolve_kit_root(ctx.repo_root, ctx.args.variant))
        gov_path.write_text(roles_module.dump_governance(governance_file_payload(ctx.governance)), encoding="utf-8")
        rel = str(Path(".bcos") / "CELL-GOVERNANCE.yaml")
        if was_copied and rel not in changed:
            changed.append(rel)
        elif rel not in created and rel not in changed:
            created.append(rel)

    if not (ctx.target / ".git").exists():
        subprocess.run(["git", "-C", str(ctx.target), "init", "-b", "main"], capture_output=True, text=True)

    return MutationResult(created=sorted(created), changed=sorted(changed), pre_install_head=pre_head)


MUTATORS = {
    "new_from_template": mutate_new_from_template,
    "hydrate_existing_repo": mutate_hydrate_existing_repo,
    "clone_existing_cell": mutate_clone_existing_cell,
}


# --------------------------------------------------------------------------
# Silent deterministic install closeout (TASK-20260717-007 W1,
# FAIL-PATTERN-20260717-014/015). A confirmed install is not complete until
# this pipeline passes -- a successful installer return must mean the Cell
# is locally ready, not merely that files were copied.
# --------------------------------------------------------------------------


def run_closeout(ctx: "PreviewContext", mutation: "MutationResult") -> Tuple[bool, List[Dict[str, Any]]]:
    target = ctx.target
    steps: List[Dict[str, Any]] = []
    ok = True

    def record(name: str, passed: bool, detail: str) -> None:
        nonlocal ok
        steps.append({"name": name, "passed": passed, "detail": detail.strip()})
        if not passed:
            ok = False

    validate_script = target / "scripts" / "validate-cell.sh"
    if validate_script.exists():
        r = run([str(validate_script), str(target)])
        record("scripts/validate-cell.sh", r.returncode == 0, r.stdout + r.stderr)
    else:
        record("scripts/validate-cell.sh", True, "not present in this Cell — skipped")

    if ctx.personalization.get("applicable"):
        required = (mutation.personalization or {}).get("required_outputs") or []
        missing = [rel for rel in required if not (target / rel).is_file()]
        record(
            "required personalized outputs exist",
            bool(required) and not missing,
            ("missing: " + ", ".join(missing)) if missing else
            ("no required outputs were reported by the personalization step" if not required
             else f"{len(required)} required output(s) present: " + ", ".join(required)),
        )
        r = subprocess.run(
            [sys.executable, str(target / PERSONALIZE_SCRIPT_RELATIVE), "--root", str(target), "check"],
            capture_output=True, text=True,
        )
        record("personalization check (scripts/personalize-cell.py check)", r.returncode == 0, r.stdout + r.stderr)
    else:
        record("personalization", True, "not applicable — " + str(ctx.personalization.get("reason", "")))

    start_script = target / "scripts" / "start-cell.sh"
    if start_script.exists():
        r = subprocess.run(
            [str(start_script)], capture_output=True, text=True, cwd=str(target)
        )
        record(
            "scripts/start-cell.sh (non-interactive smoke test; also refreshes START-HERE.html)",
            r.returncode == 0,
            r.stdout + r.stderr,
        )
    else:
        record("scripts/start-cell.sh", True, "not present in this Cell — skipped")

    if (target / ".git").exists():
        run(["git", "-C", str(target), "add", "-A"])
        r = run(["git", "-C", str(target), "diff", "--cached", "--check"])
        record("git diff --cached --check (whitespace)", r.returncode == 0, r.stdout + r.stderr)

        status = run(["git", "-C", str(target), "status", "--short", "--untracked-files=all"])
        allowed = (
            set(mutation.created)
            | set(mutation.changed)
            | {str(MANIFEST_RELATIVE_PATH), "playbooks/onboarding/START-HERE.html"}
        )
        unexpected = []
        for line in status.stdout.splitlines():
            path = line[3:].strip().strip('"')
            if not path:
                continue
            if path in allowed or str(CLOSEOUT_PROOF_RELATIVE_PATH) == path:
                continue
            unexpected.append(path)
        record(
            "working tree matches the created/changed file set",
            not unexpected,
            ("unexpected path(s) not accounted for by this install: " + ", ".join(unexpected))
            if unexpected
            else "clean — every reported path is accounted for by this install",
        )
    else:
        record("git working-tree reconciliation", True, "target has no .git yet — skipped")

    return ok, steps


def write_closeout_report(ctx: "PreviewContext", steps: List[Dict[str, Any]], ok: bool) -> Path:
    report_path = ctx.target / CLOSEOUT_PROOF_RELATIVE_PATH
    report_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "---",
        "bcos_type: report",
        "kind: install_closeout_proof",
        "surface: installation",
        "id: INSTALL-CLOSEOUT-PROOF",
        'title: "Installer closeout proof"',
        f"status: {'active' if ok else 'draft'}",
        f"created: {today()}",
        "created_by: system:teamcell-install-preview",
        "created_by_type: system",
        "created_by_id: system:teamcell-install-preview",
        'created_by_display: "Teamcell canonical installer"',
        "created_by_github: null",
        f"on_behalf_of_human_id: {ctx.args.confirmed_by or 'null'}",
        "agent_model: interactive-shell",
        "---",
        "",
        "# Installer closeout proof",
        "",
        "Generated automatically by the confirmed installer transaction "
        "(TASK-20260717-007 W1) — durable evidence that the canonical "
        "silent closeout pipeline (validator, start-cell.sh smoke test, "
        "whitespace/tree reconciliation) ran before the installer declared "
        "success. This is distinct from "
        "`reports/verification/FIRST-RUN-INSTALL-HANDOFF.md`, the separate "
        "agent-authored first-real-usage proof that "
        "`scripts/validate-cell.sh` checks for its first-use-pending "
        "signal.",
        "",
        f"Overall: {'PASS' if ok else 'FAIL'}",
        "",
        "| Step | Result |",
        "|---|---|",
    ]
    for step in steps:
        lines.append(f"| {step['name']} | {'PASS' if step['passed'] else 'FAIL'} |")
    lines.append("")
    lines.append("## Detail")
    lines.append("")
    for step in steps:
        lines.append(f"### {step['name']}")
        lines.append("")
        lines.append("```")
        lines.append(step["detail"] or "(no output)")
        lines.append("```")
        lines.append("")
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def write_manifest(ctx: PreviewContext, mutation: MutationResult) -> Path:
    manifest_path = ctx.target / MANIFEST_RELATIVE_PATH
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "0.1",
        "installation_id": ctx.args.installation_id or f"INSTALL-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{ctx.args.installation_seq or '001'}",
        "installed_at": now_iso(),
        "installation_mode": ctx.mode,
        "source": {
            "repository": ctx.source_repo,
            "commit_sha": ctx.source_commit_sha,
            "version_label": ctx.version_label,
            "clone_source": (
                {
                    "repository": ctx.args.clone_source,
                    "commit_sha": ctx.clone_source_sha,
                    "installation_receipt_ref": None,
                }
                if ctx.mode == "clone_existing_cell"
                else {"repository": None, "commit_sha": None, "installation_receipt_ref": None}
            ),
        },
        "target": {"repository": ctx.args.target_repo, "path": str(ctx.target)},
        "governance": governance_file_payload(ctx.governance),
        "governance_template": governance_template_record(ctx.governance),
        "installed_packages": ctx.installed_packages,
        "personalization": personalization_manifest_block(ctx, mutation),
        "files": {"created": mutation.created, "changed": mutation.changed},
        "rollback": ctx.rollback_preview,
        "preview_confirmed": {
            "confirmed_by": ctx.args.confirmed_by,
            "confirmed_at": now_iso(),
        },
    }
    manifest_path.write_text(json.dumps(payload, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return manifest_path


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=(
            "Mandatory preview-then-confirm gate for Teamcell Lite installation. "
            "Never mutates the target without --confirm; refuses entirely when more "
            "than one installation mode is plausible."
        )
    )
    p.add_argument("target", help="local target path (existing or to-be-created)")
    p.add_argument("--instruction", default=None, help="loose natural-language instruction, e.g. 'install Teamcell Lite'")
    p.add_argument("--mode", choices=MODES, default=None, help="explicit installation mode (disambiguates); a public distribution checkout (with distribution/teamcell-lite/SOURCE-MANIFEST.json) accepts only the modes its manifest lists under validated_install_modes and refuses the others before writing anything")
    p.add_argument("--source-repo", default=None, help="template/source repo; default: this distribution checkout when it carries distribution/teamcell-lite/SOURCE-MANIFEST.json, else " + DEFAULT_TEMPLATE_REPO)
    p.add_argument("--source-ref", default=None, help="branch/tag/ref to resolve to a commit SHA")
    p.add_argument("--source-commit-sha", default=None, help="explicit authoritative source commit SHA override")
    p.add_argument("--variant", choices=("stable", "teamcell-lite"), default="teamcell-lite")
    p.add_argument("--clone-source", default=None, help="owner/repo or local path of the concrete Cell to clone (disambiguates to clone_existing_cell)")
    p.add_argument("--clone-ref", default=None, help="branch/tag/commit within the clone source")
    p.add_argument("--clone-paths", nargs="*", default=None, help="restrict clone copy to these repo-relative paths (default: full tree)")
    p.add_argument("--carry-over-governance", action="store_true", help="clone_existing_cell only: carry over the source Cell's governance/ownership instead of resetting to unresolved")
    p.add_argument("--target-repo", default=None, help="owner/repo the target will have as its GitHub remote")
    p.add_argument("--cell-name", default=None, help="display name of the Cell, used in the generated project instructions (default: derived from --target-repo and shown as derived in the preview)")
    p.add_argument("--cell-purpose", default=None, help="one-sentence purpose for ONBOARDING.md (Teamcell Plus); never guessed, shown as open when omitted")
    p.add_argument("--instruction-surface", action="append", default=[], help="app surface to generate an activation note for (copilot, chatgpt, claude, gemini, other, all, none); repeatable; default: all. The shared project block is always generated")
    p.add_argument("--governance-profile", choices=GOVERNANCE_PROFILES, default=None)
    p.add_argument("--governance-selected-by", default=None, help="human:<id> or agent:<id> — required with --governance-profile")
    p.add_argument("--cell-owner-role", default=None)
    p.add_argument("--owner-role", action="append", default=[], help="CLASS=ROLE or CLASS=team (any active participant), may repeat; classes not named stay unresolved")
    p.add_argument("--bind-role", action="append", default=[], help="ROLE=HUMAN_ID[:DISPLAY_NAME], may repeat (same as --role-member)")
    p.add_argument("--role-member", action="append", default=[], help="ROLE=HUMAN_ID[:DISPLAY_NAME], may repeat; several members per role allowed (team roles, schema 0.2)")
    p.add_argument("--participant", action="append", default=[], help="HUMAN_ID[:DISPLAY_NAME] on the Cell without a role, may repeat")
    p.add_argument("--four-eyes", action="append", default=[], help="decision CLASS that needs two different entitled people, may repeat (default: none)")
    p.add_argument("--governance-template", choices=GOVERNANCE_TEMPLATES, default=None,
                   help="new_from_template only: a released install choice that founds the Cell on the light shape "
                        "of the team rules (every decision alone or jointly) from the kit's templates/governance/ "
                        "file - duo for two or more people, solo for one. duo needs two --participant humans (the "
                        "first two are the founders), solo exactly one; --confirmed-by must be a founder. Always "
                        "explicit: never inferred from --instruction, not combined with --owner-role, --role-member, "
                        "--bind-role, --four-eyes or --cell-owner-role; without this flag the install is unchanged "
                        "(classes stay unresolved unless --owner-role names them). Not supported yet: switching a duo "
                        "Cell back to solo after someone leaves")
    p.add_argument("--delivery-target", action="append", default=[], help="ID|RELEASE_PATH|AUDIENCE of an established, approved delivery target, may repeat")
    p.add_argument("--package", action="append", default=[], help="PACKAGE_ID=REPO@REF, may repeat")
    p.add_argument(
        "--optional-package",
        action="append",
        default=[],
        help="optional in-template package_id to select for new_from_template installs (e.g. "
        "team-capability-pack), may repeat; depends_on packages are auto-included "
        "(packages/PACKAGES.yaml, kernel/schemas/teamcell-package-manifest.schema.md)",
    )
    p.add_argument("--include-existing", action="append", default=[], help="hydrate_existing_repo only: explicit per-file decision to overwrite a colliding target file, may repeat")
    p.add_argument("--installation-id", default=None)
    p.add_argument("--installation-seq", default=None)
    p.add_argument("--confirm", action="store_true", help="perform the mutation (requires --confirmed-by)")
    p.add_argument("--confirmed-by", default=None, help="human:<id> or agent:<id> — required with --confirm")
    p.add_argument("--json", action="store_true", help="emit machine-readable JSON instead of human text")
    p.add_argument(
        "--verbose",
        "--debug",
        dest="verbose",
        action="store_true",
        help="show full closeout diagnostics on success (default: concise "
        "Teamcell installed: PASS block; full detail always available in "
        "reports/verification/FIRST-RUN-INSTALL-HANDOFF.md)",
    )
    p.add_argument("--repo-root", default=None, help="bcos repo root (default: this script's repo)")
    return p.parse_args(argv)


def find_repo_root(explicit: Optional[str]) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    return Path(__file__).resolve().parents[1]


def main(argv: Sequence[str]) -> int:
    args = parse_args(argv)
    repo_root = find_repo_root(args.repo_root)

    missing_dependency = require_pyyaml()
    if missing_dependency:
        print("REFUSED — no files were written.", file=sys.stderr)
        print(missing_dependency, file=sys.stderr)
        return EXIT_PREFLIGHT_FAILED

    if args.confirm and not args.confirmed_by:
        print(
            "REFUSED: --confirm was given without --confirmed-by.\n"
            "Repair: pass --confirmed-by human:<id> or agent:<id> naming who explicitly "
            "confirmed this specific install.",
            file=sys.stderr,
        )
        return EXIT_USAGE_ERROR

    target_state = compute_target_state(Path(args.target).expanduser().resolve())
    resolution = resolve_candidates(args.mode, args.clone_source, args.instruction, target_state)

    if len(resolution.candidates) > 1:
        print("=" * 78)
        print("AMBIGUOUS INSTALLATION REQUEST — refusing to proceed. No files were written.")
        print("=" * 78)
        print(f"Reason: {resolution.reason}")
        print(f"Target: {target_state.path}")
        print()
        print("More than one installation mode is plausible from the given input:")
        for mode in resolution.candidates:
            print(f"  - {mode}")
        print()
        print("Disambiguate by re-running with exactly one of:")
        print("  --mode {new_from_template|hydrate_existing_repo|clone_existing_cell}")
        print("  --clone-source <owner/repo|local-path>   (selects clone_existing_cell)")
        print()
        print("--confirm is never accepted while a request is ambiguous, even if supplied.")
        return EXIT_AMBIGUOUS_REFUSED

    try:
        ctx = build_context(args, repo_root)
    except InstallRefused as exc:
        print("=" * 78, file=sys.stderr)
        print("REFUSED — no files were written.", file=sys.stderr)
        print("=" * 78, file=sys.stderr)
        print(str(exc), file=sys.stderr)
        return EXIT_REFUSED_NO_CANDIDATE
    except InstallAmbiguous as exc:  # defensive: build_context can also detect ambiguity
        print("=" * 78)
        print("AMBIGUOUS INSTALLATION REQUEST — refusing to proceed. No files were written.")
        print("=" * 78)
        print(f"Reason: {exc.reason}")
        for mode in exc.candidates:
            print(f"  - {mode}")
        return EXIT_AMBIGUOUS_REFUSED

    if args.json:
        print(json.dumps(render_preview_json(ctx), indent=2))
    else:
        print(render_preview_text(ctx))

    if not args.confirm:
        return EXIT_PREVIEW_ONLY_NOT_CONFIRMED

    print()
    print("Confirmed. Running mandatory preflight before mutation...")
    preflight_ok, preflight_diag = run_preflight(repo_root, ctx)
    if not preflight_ok:
        print(f"REFUSED — preflight failed ({preflight_diag}). No files were written.", file=sys.stderr)
        return EXIT_PREFLIGHT_FAILED

    print(f"Preflight passed. Performing {ctx.mode} mutation...")
    try:
        mutation = MUTATORS[ctx.mode](ctx)
    except MutationFailed as exc:
        print(f"MUTATION FAILED: {exc}", file=sys.stderr)
        print("The target may be left in a partially-written state. Inspect before retrying.", file=sys.stderr)
        return EXIT_MUTATION_FAILED

    manifest_path = write_manifest(ctx, mutation)

    if args.verbose:
        print(
            "Running silent install closeout (validate-cell.sh, start-cell.sh "
            "smoke test, whitespace/tree reconciliation)..."
        )
    closeout_ok, closeout_steps = run_closeout(ctx, mutation)
    report_path = write_closeout_report(ctx, closeout_steps, closeout_ok)

    if args.verbose:
        print()
        print("INSTALL COMPLETE (mutation).")
        print(f"  created: {len(mutation.created)} files")
        print(f"  changed: {len(mutation.changed)} files")
        if mutation.skipped_collisions:
            print(f"  skipped (collisions, left untouched): {len(mutation.skipped_collisions)} files")
        print(f"  manifest written: {manifest_path}")
        print()
        print("Closeout steps:")
        for step in closeout_steps:
            print(f"  [{'PASS' if step['passed'] else 'FAIL'}] {step['name']}")
            if not step["passed"] or args.verbose:
                for line in step["detail"].splitlines():
                    print(f"      {line}")
        print()
        print(f"Closeout proof: {report_path}")

    if not closeout_ok:
        print(f"Teamcell installed: FAIL (closeout)", file=sys.stderr)
        print(f"Repository: {ctx.target}", file=sys.stderr)
        failed = [s["name"] for s in closeout_steps if not s["passed"]]
        print(f"Failed step(s): {', '.join(failed)}", file=sys.stderr)
        print(f"Detail: {report_path}", file=sys.stderr)
        print(
            "The installed Cell was preserved (not deleted). Repair the reported "
            "issue(s) and re-run this exact command to re-run closeout, or inspect "
            f"{report_path} for full diagnostics.",
            file=sys.stderr,
        )
        return EXIT_CLOSEOUT_FAILED

    needs_you = "none from this step."
    if ctx.governance.get("legacy_unresolved"):
        needs_you = "select a governance profile (--governance-profile / --governance-selected-by)."
    personalization = mutation.personalization or {}
    open_items = [item["fact"] for item in (personalization.get("unresolved") or [])]
    if open_items:
        note = "open, never guessed: " + ", ".join(open_items)
        needs_you = note if needs_you.startswith("none") else f"{needs_you} Also {note}."
    print("Teamcell installed: PASS")
    print(f"Repository: {ctx.args.target_repo or '(local-only; no --target-repo given)'}")
    print(f"Start: cd {ctx.target} && ./scripts/start-cell.sh")
    if ctx.personalization.get("applicable"):
        print(f"Ready-to-paste project instructions: {ctx.target / 'instructions' / 'PROJECT-INSTRUCTIONS.md'}")
        if "chatgpt" in ctx.personalization["surfaces"]:
            print(f"  ChatGPT activation note: {ctx.target / 'instructions' / 'APP-INSTRUCTIONS-chatgpt.md'}")
        if ctx.args.target_repo:
            print(f"  On GitHub after you commit and push: https://github.com/{ctx.args.target_repo}/blob/main/instructions/PROJECT-INSTRUCTIONS.md")
        print("  Generated from this Cell's own facts — not reviewed, not activated in any app, not team-ready.")
    print(f"Needs you: {needs_you}")
    if not args.verbose:
        print()
        print(f"Full diagnostics: {report_path}")
        print("Next step — generate the durable installation receipt:")
        print(f"  python3 {repo_root / 'scripts' / 'generate-teamcell-installation-receipt.py'} \\")
        print(f"    {ctx.target} --from-manifest {manifest_path}")
        if not ctx.personalization.get("applicable"):
            print("Project instructions were NOT generated in this mode; generate them after reviewing the Cell:")
            print(f"  python3 {ctx.target / PERSONALIZE_SCRIPT_RELATIVE} --root {ctx.target}")
    return EXIT_INSTALLED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
