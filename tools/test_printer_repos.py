#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""tools/printer_repos.py on made-up trees and repositories: the files come
with their content, mode and links; a path two sides have, a path outside a
repository's own, a changed file and a bad pin stop it with nothing
written; a moved pin, check and clean. Then this tree's own
tools/printer-repos.toml: no path for two repositories.

usage: python3 tools/test_printer_repos.py
"""
import itertools
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "printer_repos.py"
sys.path.insert(0, str(ROOT / "tools"))
import printer_repos  # noqa: E402


def git(top, *args):
    return subprocess.run(
        ["git", "-C", str(top), "-c", "user.name=t", "-c", "user.email=t@t",
         "-c", "commit.gpgsign=false", *args],
        check=True, capture_output=True, text=True).stdout.strip()


def put(top, files):
    """files: {path: text, or ("link", target), or ("x", text)}"""
    for path, what in files.items():
        p = top / path
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(what, str):
            p.write_text(what)
        elif what[0] == "link":
            p.symlink_to(what[1])
        else:
            p.write_text(what[1])
            p.chmod(0o755)


def commit(top, files):
    if not (top / ".git").exists():
        top.mkdir(parents=True, exist_ok=True)
        git(top, "init", "-q")
    put(top, files)
    git(top, "add", "-Af")
    git(top, "commit", "-qm", "x")
    return git(top, "rev-parse", "HEAD")


class Overlay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repos = Path(tmp.name) / "repos"
        self.tree = Path(tmp.name) / "tree"
        self.pins = {
            "a": commit(self.repos / "a", {
                "README.md": "the repository's own",
                "kiln-os/klipper/a/a.cfg": "a\n",
                "kiln-os/board/a/run": ("x", "#!/bin/sh\n"),
                "kiln-os/board/a/.ssh": ("link", "/data/ssh")}),
            "b": commit(self.repos / "b", {"kiln-os/klipper/b/b.cfg": "b\n"})}
        self.paths = {"a": ["klipper/a/", "board/a/"],
                      "b": ["klipper/b/", "klipper/b_*"]}
        commit(self.tree, {"klipper/common/c.cfg": "c\n"})
        self.write_pins()

    def write_pins(self):
        t = "".join(
            f'[repos.{n}]\nurl = "https://example.org/{n}.git"\n'
            + (f'commit = "{self.pins[n]}"\n' if self.pins.get(n) else "")
            + f"paths = {self.paths[n]!r}\n" for n in self.paths)
        put(self.tree, {"tools/printer-repos.toml": t + "# \n"})
        # by name: commit()'s add -f would take an overlay's files too
        git(self.tree, "add", "tools/printer-repos.toml")
        git(self.tree, "commit", "-qm", "pins")

    def run_tool(self, what, *extra, ok=True):
        if what == "overlay" and not extra:
            extra = ["--repos", str(self.repos)]
        r = subprocess.run(
            [sys.executable, str(TOOL), what, "--tree", str(self.tree),
             *extra], capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def refused(self, *words):
        """overlay stops, says WORDS and writes nothing"""
        before = self.listing()
        out = self.run_tool("overlay", ok=False)
        for w in words:
            self.assertIn(w, out)
        self.assertEqual(self.listing(), before)

    def listing(self):
        return sorted(str(p.relative_to(self.tree))
                      for p in self.tree.rglob("*")
                      if ".git" not in p.relative_to(self.tree).parts)

    def test_files_come_as_they_are(self):
        self.run_tool("overlay")
        self.assertEqual((self.tree / "klipper/a/a.cfg").read_text(), "a\n")
        self.assertTrue(os.access(self.tree / "board/a/run", os.X_OK))
        self.assertEqual(os.readlink(self.tree / "board/a/.ssh"), "/data/ssh")
        self.assertFalse((self.tree / "README.md").exists())
        self.assertEqual(git(self.tree, "status", "--porcelain"), "")
        self.run_tool("check")
        self.assertIn("b klipper/b/b.cfg", self.run_tool("list"))

    def test_twice_then_clean(self):
        before = self.listing()
        self.run_tool("overlay")
        self.run_tool("overlay")
        self.run_tool("clean")
        self.assertEqual(self.listing(), before)
        self.assertNotIn("klipper", (
            self.tree / ".git/info/exclude").read_text())

    def test_only_the_pinned_commit_counts(self):
        put(self.repos / "a", {"kiln-os/klipper/a/a.cfg": "edited\n",
                               "kiln-os/klipper/a/new.cfg": "new\n"})
        self.run_tool("overlay")
        self.assertEqual((self.tree / "klipper/a/a.cfg").read_text(), "a\n")
        self.assertFalse((self.tree / "klipper/a/new.cfg").exists())

    def test_pin_moved(self):
        self.run_tool("overlay")
        git(self.repos / "a", "rm", "-q", "-r", "kiln-os/board")
        self.pins["a"] = commit(self.repos / "a",
                                {"kiln-os/klipper/a/a.cfg": "a2\n"})
        self.write_pins()
        self.assertIn("a: pinned", self.run_tool("check", ok=False))
        self.run_tool("overlay")
        self.assertEqual((self.tree / "klipper/a/a.cfg").read_text(), "a2\n")
        self.assertFalse((self.tree / "board").exists())
        self.run_tool("check")

    def test_no_commit_means_not_used(self):
        del self.pins["b"]
        self.write_pins()
        self.run_tool("overlay")
        self.assertFalse((self.tree / "klipper/b").exists())

    def test_no_pins_file(self):
        (self.tree / "tools/printer-repos.toml").unlink()
        self.run_tool("check")
        self.run_tool("overlay", "--fetch")

    def test_path_in_the_tree(self):
        commit(self.tree, {"klipper/a/a.cfg": "a\n"})
        self.refused("klipper/a/a.cfg: in this tree and in a")

    def test_path_in_the_tree_deleted_on_disk(self):
        commit(self.tree, {"klipper/a/a.cfg": "a\n"})
        (self.tree / "klipper/a/a.cfg").unlink()
        self.refused("klipper/a/a.cfg: in this tree and in a")

    def test_file_against_folder(self):
        commit(self.tree, {"klipper/a": ("link", "common")})
        self.refused("klipper/a is a file")

    def test_untracked_file(self):
        put(self.tree, {"klipper/a/a.cfg": "mine\n"})
        self.refused("klipper/a/a.cfg (a): there is an untracked file")

    def test_path_in_two_repositories(self):
        self.pins["b"] = commit(self.repos / "b",
                                {"kiln-os/klipper/a/a.cfg": "a\n"})
        self.paths["b"].append("klipper/a/")
        self.write_pins()
        self.refused("klipper/a/a.cfg: in a and in b")

    def test_path_of_another(self):
        self.pins["b"] = commit(self.repos / "b",
                                {"kiln-os/klipper/common/x.cfg": "x\n"})
        self.write_pins()
        self.refused("b: klipper/common/x.cfg: not one of its paths")

    def test_star_is_part_of_one_name(self):
        rx = printer_repos.path_re("klipper/b_*")
        self.assertTrue(rx.fullmatch("klipper/b_x.cfg"))
        self.assertFalse(rx.fullmatch("klipper/b_x/y.cfg"))

    def test_changed_by_hand(self):
        self.run_tool("overlay")
        (self.tree / "klipper/a/a.cfg").write_text("mine\n")
        self.run_tool("check", ok=False)
        self.refused("klipper/a/a.cfg (a): changed by hand")
        self.run_tool("clean", ok=False)
        self.assertEqual((self.tree / "klipper/a/a.cfg").read_text(),
                         "mine\n")
        self.run_tool("clean", "--force")
        self.assertFalse((self.tree / "klipper/a").exists())

    def test_another_branch_has_the_files(self):
        """an old branch checked out over the overlay: its files are its
        own, whatever the overlay before did"""
        commit(self.tree, {"klipper/a/a.cfg": "old\n"})
        old = git(self.tree, "rev-parse", "HEAD")
        git(self.tree, "rm", "-q", "klipper/a/a.cfg")
        git(self.tree, "commit", "-qm", "moved")
        new = git(self.tree, "rev-parse", "HEAD")
        self.run_tool("overlay")
        git(self.tree, "checkout", "-q", old)
        self.assertEqual((self.tree / "klipper/a/a.cfg").read_text(),
                         "old\n")
        self.assertNotIn("klipper/a/a.cfg", self.run_tool("list"))
        self.run_tool("clean")
        self.assertEqual(git(self.tree, "status", "--porcelain"), "")
        git(self.tree, "checkout", "-q", new)
        self.run_tool("overlay")
        self.run_tool("check")

    def test_two_worktrees(self):
        """they share one exclude file: clean in one leaves the other's"""
        self.run_tool("overlay")
        first, self.tree = self.tree, self.tree.with_name("second")
        git(first, "worktree", "add", "-q", "--detach", str(self.tree))
        self.run_tool("overlay")
        self.run_tool("clean")
        self.assertEqual(git(first, "status", "--porcelain"), "")
        self.assertFalse((self.tree / "klipper/a").exists())

    def test_fetch(self):
        """clones and pinned commits that are missing come from the url"""
        toml = self.tree / "tools/printer-repos.toml"
        toml.write_text(toml.read_text().replace(
            "https://example.org/", f"{self.repos}/").replace(".git", ""))
        got = str(self.tree.with_name("clones"))
        self.run_tool("overlay", "--repos", got, ok=False)
        self.run_tool("overlay", "--repos", got, "--fetch")
        old = self.pins["a"]
        new = commit(self.repos / "a", {"kiln-os/klipper/a/a.cfg": "a2\n"})
        toml.write_text(toml.read_text().replace(old, new))
        self.run_tool("overlay", "--repos", got, ok=False)
        self.run_tool("overlay", "--repos", got, "--fetch")
        self.assertEqual((self.tree / "klipper/a/a.cfg").read_text(), "a2\n")

    def test_builder(self):
        """tools/builder/printers.sh: what a builder run does around its
        checkout, also after a run that left changed files"""
        put(self.tree, {"tools/" + n: (ROOT / "tools" / n).read_text()
                        for n in ("printer_repos.py", "release_repos.py")})
        toml = self.tree / "tools/printer-repos.toml"
        toml.write_text(toml.read_text().replace(
            "https://example.org/", f"{self.repos}/").replace(".git", ""))
        git(self.tree, "add", "tools")
        git(self.tree, "commit", "-qm", "tools")
        sh = (f'set -e; . "{ROOT}/tools/builder/printers.sh"; '
              "printers_clean; git checkout -q --detach; printers_overlay")
        env = {**os.environ,
               "KILN_PRINTER_REPOS": str(self.tree.with_name("clones"))}
        for _ in range(2):
            subprocess.run(["bash", "-c", sh], cwd=self.tree, env=env,
                           check=True, capture_output=True)
            self.run_tool("check")
            (self.tree / "klipper/a/a.cfg").write_text("a run's\n")

    def test_origin(self):
        self.run_tool("overlay")
        for path in ("klipper/a/a.cfg", "klipper/a/", "klipper/a"):
            self.assertEqual(
                self.run_tool("origin", path),
                f"https://example.org/a at {self.pins['a']}\n")
        self.assertEqual(self.run_tool("origin", "klipper/common"), "")

    def test_pages(self):
        """docs/ of a repository: in printer-docs/, never over this tree's
        docs/, and no paths entry needed"""
        for name in self.pins:
            self.pins[name] = commit(self.repos / name, {
                "docs/README.md": f"{name}\n",
                f"docs/{name}/new.md": "new\n"})
        self.write_pins()
        self.run_tool("overlay")
        for name, pin in self.pins.items():
            page = self.tree / "printer-docs" / name / "README.md"
            self.assertEqual(page.read_text(), f"{name}\n")
            self.assertEqual(
                self.run_tool("page", f"docs/{name}/new.md").strip(),
                f"https://example.org/{name}/blob/{pin}/docs/{name}/new.md")
        self.run_tool("page", "docs/none.md", ok=False)
        self.assertEqual(git(self.tree, "status", "--short"), "")

    def test_pages_alone(self):
        """a repository that lost its kiln-os/"""
        self.pins["b"] = commit(self.repos / "b", {"docs/b.md": "b\n"})
        shutil.rmtree(self.repos / "b" / "kiln-os")
        self.pins["b"] = commit(self.repos / "b", {})
        self.write_pins()
        self.refused("b: no kiln-os/")

    def test_own_test_list(self):
        """tools/test_printer.sh runs the tests of a repository's list"""
        tools = self.tree / "tools"
        shutil.copy2(ROOT / "tools" / "test_printer.sh", tools)
        put(self.tree, {
            "tools/check_printers.py": "print('a')\nprint('b')\n",
            "tools/tests.list": "test_all.sh all",
            "tools/test_all.sh": "echo shared\n",
            "tools/tests.d/a.list": "# no end of line\ntest_a_x.sh a",
            "tools/tests.d/b.list": "test_b_x.sh b\n",
            "tools/test_a_x.sh": "echo one of a\n"})
        sh = ["sh", str(tools / "test_printer.sh")]
        r = subprocess.run([*sh, "--list", "a"], capture_output=True,
                           text=True, check=True)
        self.assertEqual(r.stdout.split(), ["test_all.sh", "test_a_x.sh"])
        r = subprocess.run([*sh, "a"], capture_output=True, text=True,
                           check=True)
        self.assertIn("shared", r.stdout)
        self.assertIn("one of a", r.stdout)

    def test_no_repos_named(self):
        env = os.environ.pop("KILN_PRINTER_REPOS", None)
        try:
            self.assertIn("KILN_PRINTER_REPOS", self.run_tool(
                "overlay", "--fetch", ok=False))
        finally:
            if env:
                os.environ["KILN_PRINTER_REPOS"] = env

    def test_missing_is_put_back(self):
        self.run_tool("overlay")
        (self.tree / "klipper/a/a.cfg").unlink()
        self.run_tool("check", ok=False)
        self.run_tool("overlay")
        self.run_tool("check")

    def test_bad_pins(self):
        self.pins["a"] = "main"
        self.write_pins()
        self.refused("not 40 hex digits")
        self.pins["a"] = "0" * 40
        self.write_pins()
        self.refused("ls-tree")

    def test_no_clone(self):
        (self.repos / "a").rename(self.repos / "gone")
        self.refused("a: no clone", "https://example.org/a.git")

    def test_without_git(self):
        """a source archive: no .git, the same rules"""
        subprocess.run(["rm", "-rf", str(self.tree / ".git")], check=True)
        self.run_tool("overlay")
        self.run_tool("overlay")
        self.run_tool("check")
        self.run_tool("clean")
        self.assertFalse((self.tree / "klipper/a").exists())


class Pins(unittest.TestCase):
    """This tree's tools/printer-repos.toml"""

    def setUp(self):
        with open(ROOT / "tools" / "printer-repos.toml", "rb") as f:
            self.repos = tomllib.load(f)["repos"]

    def test_format(self):
        pins = printer_repos.read_pins(ROOT)
        self.assertEqual(set(pins), set(self.repos))

    def test_no_path_for_two(self):
        """each file of the tree, and each paths entry, is one printer's at
        most. Not the tests, which every repository may add, and not
        kiln-x2600's tools, which have AD5X names: the overlay stops when
        two repositories have the same file"""
        pins = printer_repos.read_pins(ROOT)
        names = {os.path.relpath(os.path.join(d, n), ROOT)
                 for d, _, fs in os.walk(ROOT) if ".git" not in d
                 for n in fs}
        names |= {p.replace("*", "x") + ("x" if p.endswith("/") else "")
                  for r in self.repos.values() for p in r["paths"]}
        names = {n for n in names if not n.startswith("tools/test")}
        pins.pop("kiln-x2600", None)
        for a, b in itertools.combinations(pins, 2):
            both = [n for n in names if all(any(
                p.fullmatch(n) for p in pins[x]["paths"]) for x in (a, b))]
            self.assertEqual(both, [], f"{a} and {b}")


if __name__ == "__main__":
    unittest.main()
