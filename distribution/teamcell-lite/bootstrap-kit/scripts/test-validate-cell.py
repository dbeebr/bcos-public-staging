#!/usr/bin/env python3
"""Regression checks for what scripts/validate-cell.sh scans and how it reports the run state.

    python3 scripts/test-validate-cell.py

The validator reads the files Git tracks plus new files that are not ignored.
A git-ignored directory with installed dependencies or build output (files
without frontmatter, a credential-shaped line, key material) must not fail
the Cell, while the same files fail it once they are no longer ignored, a new
untracked work file is still checked, and so is a tracked file inside an
ignored directory. Outside a Git repository the whole tree is scanned as
before. A stale run state snapshot warns and prints no PASS line that reads
as if its freshness had passed. A Cell founded with the duo rules validates.

Every case works on a throwaway copy of this kit in a temporary directory;
nothing in the repository is touched. Prints PASS:/FAIL: lines and a
SUMMARY; exit 1 on any failure. Needs git, sh and python3.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Tuple

sys.dont_write_bytecode = True
KIT = Path(__file__).resolve().parents[1]
ENV = dict(os.environ, GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.invalid",
           GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.invalid", PYTHONDONTWRITEBYTECODE="1",
           SOURCE_DATE_EPOCH="1767225600")
RESULTS: List[bool] = []
# Built at run time, so this script itself never carries what the validator looks for.
KEY_LINE = "-----BEGIN " + "RSA PRIVATE KEY-----"
CREDENTIAL_LINE = "pass" + "word=" + "abcdefghijklmnop"


def expect(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append(bool(cond))
    print(("PASS: " if cond else "FAIL: ") + name + ("" if cond or not detail else f" ({detail[-900:]})"))


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=ENV)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {proc.stderr}")
    return proc.stdout


def kit_files() -> List[str]:
    """The kit's own files: what Git lists, or the whole tree when the kit is not a repository."""
    proc = subprocess.run(["git", "-C", str(KIT), "ls-files", "-co", "--exclude-standard", "-z"], capture_output=True, env=ENV)
    inside = subprocess.run(["git", "-C", str(KIT), "rev-parse", "--show-toplevel"], capture_output=True, text=True, env=ENV)
    if proc.returncode == 0 and inside.returncode == 0 and Path(inside.stdout.strip()).resolve() == KIT:
        return [p for p in proc.stdout.decode("utf-8").split("\0") if p and (KIT / p).is_file()]
    return [str(p.relative_to(KIT)) for p in sorted(KIT.rglob("*"))
            if p.is_file() and ".git" not in p.relative_to(KIT).parts and "__pycache__" not in p.parts]


def new_cell(tmp: Path, name: str, repository: bool = True) -> Path:
    root = tmp / name
    for rel in kit_files():
        if rel == ".bcos/lane-owner.json":
            continue
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(KIT / rel, root / rel)
    if repository:
        git(root, "init", "-q", "-b", "main")
        commit(root, "fresh cell")
    return root


def commit(root: Path, message: str) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


def validate(root: Path) -> Tuple[int, str]:
    proc = subprocess.run(["sh", str(root / "scripts" / "validate-cell.sh")], capture_output=True, text=True, env=ENV, cwd=str(root))
    return proc.returncode, proc.stdout + proc.stderr


def write(root: Path, rel: str, text: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text, encoding="utf-8")


def dependencies(root: Path) -> None:
    """What an install and a build leave behind: nothing of it is Cell content."""
    write(root, "node_modules/pkg/README.md", "# A dependency\n\nNo frontmatter here.\n")
    write(root, "node_modules/pkg/setup.sh", CREDENTIAL_LINE + "\n")
    write(root, "node_modules/pkg/test/fixture.pem", KEY_LINE + "\n")
    write(root, "build/site/index.md", "generated\n")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="validate-cell-") as d:
        tmp = Path(d)
        cell = new_cell(tmp, "cell")
        rc, out = validate(cell)
        expect("a fresh Cell from this kit validates", rc == 0 and "validation passed" in out, out)

        # --- git-ignored dependencies and build output are not scanned
        write(cell, ".gitignore", (cell / ".gitignore").read_text(encoding="utf-8") + "node_modules/\nbuild/\n")
        commit(cell, "ignore dependencies and build output")
        dependencies(cell)
        rc, out = validate(cell)
        expect("git-ignored node_modules/ and build/ do not fail the Cell", rc == 0 and "node_modules" not in out
               and "build/site" not in out and "no private key material found" in out and "no credential-shaped assignments found" in out, out)
        git(cell, "add", "-f", "node_modules/pkg/README.md")
        rc, out = validate(cell)
        expect("a tracked file inside an ignored directory is still checked", rc == 1
               and "missing opening frontmatter marker in node_modules/pkg/README.md" in out
               and "FAIL: private key material found" not in out and "FAIL: credential-shaped assignment found" not in out, out)
        git(cell, "rm", "-q", "--cached", "node_modules/pkg/README.md")

        # --- the same files fail once they are not ignored (the fixture is real)
        plain = new_cell(tmp, "not-ignored")
        dependencies(plain)
        rc, out = validate(plain)
        expect("the same files fail a Cell that does not ignore them", rc == 1
               and "missing opening frontmatter marker in node_modules/pkg/README.md" in out
               and "missing opening frontmatter marker in build/site/index.md" in out
               and "FAIL: private key material found" in out and "FAIL: credential-shaped assignment found" in out, out)

        # --- new Cell content that is not committed yet is still checked
        write(cell, "work/TASK-20260101-001-new and untracked.md", "# No frontmatter\n")
        rc, out = validate(cell)
        expect("an untracked, not ignored work file is still checked (also with a space in its name)", rc == 1
               and "missing opening frontmatter marker in work/TASK-20260101-001-new and untracked.md" in out, out)
        (cell / "work" / "TASK-20260101-001-new and untracked.md").unlink()
        write(cell, "notes/key.txt", KEY_LINE + "\n")
        rc, out = validate(cell)
        expect("untracked key material outside ignored paths is still found", rc == 1 and "FAIL: private key material found" in out, out)
        (cell / "notes" / "key.txt").unlink()

        # --- file names Git would quote: '"', '\\', tab and newline reach every content scan (ls-files -z)
        for label, name in (("a double quote", 'docs/deploy"key.txt'), ("a backslash", "docs/deploy\\key.txt"),
                            ("a tab", "docs/deploy\tkey.txt"), ("a newline", "docs/deploy\nkey.txt")):
            write(cell, name, KEY_LINE + "\n")
            commit(cell, "a key under an unusual name")
            rc, out = validate(cell)
            expect(f"a tracked key file whose name holds {label} is found", rc == 1 and "FAIL: private key material found" in out, out)
            git(cell, "rm", "-q", "--", name)
            commit(cell, "key removed")
        write(cell, "work/TASK-20260101-002-odd\nname.md", "# No frontmatter\n")
        write(cell, "notes/new\tkey.txt", KEY_LINE + "\n")
        rc, out = validate(cell)
        expect("an untracked work file and key file with a tab or newline in the name are checked, the name shown on one line",
               rc == 1 and "missing opening frontmatter marker in work/TASK-20260101-002-odd\\nname.md" in out
               and "FAIL: private key material found" in out, out)
        (cell / "work" / "TASK-20260101-002-odd\nname.md").unlink()
        (cell / "notes" / "new\tkey.txt").unlink()
        rc, out = validate(cell)
        expect("with those files gone the Cell validates again", rc == 0, out)

        # --- outside a Git repository the whole tree is scanned, as before
        loose = new_cell(tmp, "no-repository", repository=False)
        write(loose, "node_modules/pkg/README.md", "# A dependency\n")
        rc, out = validate(loose)
        expect("without a Git repository every file is scanned (and the missing repository is named)", rc == 1
               and "target is not a Git repository" in out
               and "missing opening frontmatter marker in node_modules/pkg/README.md" in out, out)

        # --- run state: a stale snapshot warns and no PASS line reads as if freshness had passed
        state = subprocess.run([sys.executable, str(cell / "scripts" / "run-state.py"), "--root", str(cell), "--write"],
                               capture_output=True, text=True, env=ENV)
        commit(cell, "run state snapshot")
        rc, out = validate(cell)
        expect("a current run state snapshot passes with its freshness named", state.returncode == 0 and rc == 0
               and "PASS: run state (run state snapshot checked, freshness current" in out, out)
        git(cell, "branch", "task/TASK-20260101-001-started")
        rc, out = validate(cell)
        passes = [line for line in out.splitlines() if line.startswith("PASS: run state")]
        expect("a stale run state snapshot warns and prints no PASS line about its freshness", rc == 0
               and "WARN: reports/state/RUN-STATE.json is stale: branch_unlisted" in out
               and passes == ["PASS: run state snapshot is well-formed (its freshness did not pass: see the warning above)"], out)
        git(cell, "branch", "-D", "task/TASK-20260101-001-started")

        # --- a Cell founded with the duo rules validates
        duo = new_cell(tmp, "duo")
        # Without the installer the Cell copies the role table template first (every class unresolved).
        shutil.copy2(duo / ".bcos" / "CELL-GOVERNANCE.yaml.template", duo / ".bcos" / "CELL-GOVERNANCE.yaml")
        founded = subprocess.run([sys.executable, str(duo / "scripts" / "cell-roles.py"), "apply-template", "duo", "--confirmed-by",
                                  "human:example-lead", "--second", "human:example-contributor", "--on", "2026-01-05", "--confirm"],
                                 capture_output=True, text=True, env=ENV)
        commit(duo, "found the team rules")
        rc, out = validate(duo)
        check = subprocess.run([sys.executable, str(duo / "scripts" / "cell-roles.py"), "check"], capture_output=True, text=True, env=ENV)
        expect("a Cell founded with the duo rules validates, and its team roles check passes", founded.returncode == 0 and rc == 0
               and "PASS: team roles are consistent" in out and check.returncode == 0 and "0 failure(s)" in check.stdout,
               founded.stderr + out + check.stdout)
        roles = lambda *args: subprocess.run([sys.executable, str(duo / "scripts" / "cell-roles.py"), *args],
                                             capture_output=True, text=True, env=ENV)
        proposed = roles("propose-rule", "budget_change", "alone", "--by", "human:example-lead", "--on", "2026-01-06")
        rc_open, out_open = validate(duo)
        approved = roles("approve-rule", "GATE-20260106-001", "--by", "human:example-contributor", "--on", "2026-01-07")
        commit(duo, "budget_change is decided alone")
        rc, out = validate(duo)
        expect("the Cell validates with an open rule proposal and after its second consent", proposed.returncode == 0
               and rc_open == 0 and approved.returncode == 0 and rc == 0 and "PASS: team roles are consistent" in out,
               proposed.stderr + approved.stderr + out_open + out)
        governance = duo / ".bcos" / "CELL-GOVERNANCE.yaml"
        governance.write_text(governance.read_text(encoding="utf-8").replace(
            "four_eyes_classes: [legal_privacy,", "four_eyes_classes: [budget_change, legal_privacy,"), encoding="utf-8")
        rc, out = validate(duo)
        expect("a rule line edited by hand, without a gate, fails the Cell", rc == 1 and "changed without a gate" in out, out)

    failed = RESULTS.count(False)
    print(f"SUMMARY: {len(RESULTS)} checks, {len(RESULTS) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
