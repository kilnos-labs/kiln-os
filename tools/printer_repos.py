#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The printers' own repositories laid over this tree (docs/devices.md,
"Printer repositories").

usage: tools/printer_repos.py overlay [--tree DIR] [--repos DIR] [--fetch]
       tools/printer_repos.py check   [--tree DIR]
       tools/printer_repos.py clean   [--tree DIR] [--force]
       tools/printer_repos.py list    [--tree DIR]
       tools/printer_repos.py origin  [--tree DIR] PATH
       tools/printer_repos.py page    [--tree DIR] PAGE

tools/printer-repos.toml names the repositories, the commit of each and the
paths each may have. A repository's folder kiln-os/ has files at this
tree's own paths. Its folder docs/ has the printer's pages, which are read
there on GitHub: here they are in printer-docs/<repository>/, for the tools
that need one (an install kit, a release's links).

overlay  puts the pinned repositories' files in the tree. --repos DIR has
         a clone of each (DIR/meta-ad5x ...): only the pinned commit is
         read from it, never its working files. Everything is checked
         before the first file is written. It stops when a path is in this
         tree already, in two repositories, or outside its repository's
         paths. Run again after a pin moved: the old files go, the new
         ones come. --repos: default $KILN_PRINTER_REPOS. --fetch: clones
         and pinned commits that are missing there come from GitHub.
check    the tree has exactly the pinned repositories' files
clean    takes them out again. --force: changed ones too
list     "REPO PATH" of each file put in the tree
origin   where PATH (a file or folder) came from, "URL at COMMIT"; nothing
         for a path of this tree
page     the address of a printer's page (docs/creator5/install.md) in its
         repository at the pinned commit

Files someone changed by hand after an overlay are never overwritten or
removed: overlay and clean stop and name them. A file git has in its index
is the tree's own, whatever an earlier overlay did. git status stays clean: the
files are named in .git/info/exclude (kas leaves a checkout that has
untracked files at its old commit). --tree: default this script's own tree.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

PINS = "tools/printer-repos.toml"
FOLDER = "kiln-os/"
DOCS, PAGES = "docs/", "printer-docs/"
STATE = "kiln-printer-repos.json"
MODES = ("100644", "100755", "120000")
BEGIN = "# >>> tools/printer_repos.py overlay"
END = "# <<< tools/printer_repos.py overlay"


class Stop(Exception):
    """What is wrong, one problem a line"""


def git(top, *args, data=None):
    r = subprocess.run(["git", "-C", str(top), *args], input=data,
                       capture_output=True, check=False)
    if r.returncode:
        raise Stop(f"{top}: git {args[0]}: {r.stderr.decode().strip()}")
    return r.stdout


def path_re(pattern):
    """A paths entry: "dir/" everything below it, "*" part of one name"""
    rx = re.escape(pattern).replace(r"\*", "[^/]*")
    return re.compile(rx + (".+" if pattern.endswith("/") else ""))


def read_pins(tree):
    """{name: {"commit", "url", "paths" (compiled)}}, commit None: not used;
    {} without the file"""
    if not (tree / PINS).is_file():
        return {}
    with open(tree / PINS, "rb") as f:
        repos = tomllib.load(f)["repos"]
    bad, out = [], {}
    for name, r in repos.items():
        commit = r.get("commit")
        if commit is not None and not re.fullmatch("[0-9a-f]{40}", commit):
            bad.append(f"{PINS}: {name}: commit {commit!r}: not 40 hex digits")
        if not r.get("url") or not r.get("paths"):
            bad.append(f"{PINS}: {name}: needs url and paths")
            continue
        out[name] = {"commit": commit, "url": r["url"],
                     "paths": [path_re(p) for p in r["paths"]]}
    if bad:
        raise Stop("\n".join(bad))
    return out


def repo_files(name, pin, repos):
    """{path: [repo, mode, blob]} of a repository's kiln-os/ and docs/ at
    its pin"""
    clone = repos / name
    if not clone.is_dir():
        raise Stop(f"{name}: no clone in {repos} (git clone {pin['url']})")
    out, bad = {}, []
    ls = git(clone, "ls-tree", "-r", "-z", "--full-tree", pin["commit"], "--",
             FOLDER, DOCS)
    for line in ls.decode().split("\0")[:-1]:
        meta, path = line.split("\t", 1)
        mode, _, blob = meta.split()
        page = path.startswith(DOCS)
        path = (f"{PAGES}{name}/{path[len(DOCS):]}" if page
                else path[len(FOLDER):])
        if mode not in MODES:
            bad.append(f"{name}: {path}: mode {mode}, only files and links")
        elif not page and not any(p.fullmatch(path) for p in pin["paths"]):
            bad.append(f"{name}: {path}: not one of its paths in {PINS}")
        out[path] = [name, mode, blob]
    if all(p.startswith(PAGES) for p in out):
        bad.append(f"{name}: no {FOLDER} at {pin['commit'][:12]}")
    if bad:
        raise Stop("\n".join(bad))
    return out


def git_path(tree, name):
    """A file in the checkout's .git (a worktree has its own), or None"""
    if not (tree / ".git").exists():
        return None
    return tree / os.fsdecode(git(tree, "rev-parse", "--git-path",
                                  name)).strip()


def state_file(tree):
    return git_path(tree, STATE) or tree / ("." + STATE)


def read_state(tree):
    """The last overlay's pins and files. Without the files the tree has
    itself now: another branch was checked out over the overlay"""
    try:
        state = json.loads(state_file(tree).read_text())
    except FileNotFoundError:
        return {"pins": {}, "files": {}}
    if git_path(tree, STATE):
        own = tree_paths(tree)
        state["files"] = {p: f for p, f in state["files"].items()
                          if p not in own}
    return state


def other_files(tree):
    """The overlays of the checkout's other worktrees: one exclude file
    serves them all"""
    top = Path(os.fsdecode(git(tree, "rev-parse", "--path-format=absolute",
                               "--git-common-dir")).strip())
    mine = state_file(tree).resolve()
    out = set()
    for f in (top / STATE, *top.glob(f"worktrees/*/{STATE}")):
        if f.is_file() and f.resolve() != mine:
            out |= json.loads(f.read_text())["files"].keys()
    return out


def blob_id(path):
    """git's ids (sha1, sha256) of a file's or a link's content"""
    data = (os.fsencode(os.readlink(path)) if path.is_symlink()
            else path.read_bytes())
    data = b"blob %d\0" % len(data) + data
    return hashlib.sha1(data).hexdigest(), hashlib.sha256(data).hexdigest()


def mode_of(path):
    if path.is_symlink():
        return "120000"
    return "100755" if path.stat().st_mode & 0o100 else "100644"


def changed(tree, files):
    """Files of an overlay that aren't as it wrote them"""
    bad = []
    for path, (name, mode, blob) in files.items():
        p = tree / path
        if not p.is_symlink() and not p.is_file():
            bad.append(f"{path} ({name}): missing")
        elif mode_of(p) != mode or blob not in blob_id(p):
            bad.append(f"{path} ({name}): changed")
    return bad


def tree_paths(tree):
    """Every path of the tree itself: git's (a deleted file too), or what
    is there without git"""
    if (tree / ".git").exists():
        return set(git(tree, "ls-files", "-z").decode().split("\0")[:-1])
    return {os.path.relpath(os.path.join(d, n), tree)
            for d, dirs, names in os.walk(tree)
            for n in [*names, *(x for x in dirs
                                if os.path.islink(os.path.join(d, x)))]}


def clashes(tree, new, old):
    """Problems of putting the files NEW in the tree that has OLD's"""
    own = tree_paths(tree) - set(old)
    dirs = {str(q) for p in own for q in Path(p).parents}
    bad = []
    for path, (name, _, _) in new.items():
        p = tree / path
        ups = [str(q) for q in Path(path).parents][:-1]
        if path in own or path in dirs:
            bad.append(f"{path}: in this tree and in {name}")
        elif path not in old and (p.is_symlink() or p.exists()):
            bad.append(f"{path} ({name}): there is an untracked file here")
        for up in ups:
            if up in own or up in new:
                bad.append(f"{path} ({name}): {up} is a file")
            elif (tree / up).is_symlink() and up not in old:
                bad.append(f"{path} ({name}): {up} is a link")
    return bad


def write_exclude(tree, files):
    exclude = git_path(tree, "info/exclude")
    if exclude is None:
        return
    text = exclude.read_text() if exclude.exists() else ""
    text = re.sub(re.escape(BEGIN) + ".*?" + re.escape(END) + "\n", "", text,
                  flags=re.S)
    files = set(files) | other_files(tree)
    if files:
        if text and not text.endswith("\n"):
            text += "\n"
        names = ["/" + re.sub(r"([\\*?\[ ])", r"\\\1", p)
                 for p in sorted(files)]
        text += "\n".join([BEGIN, *names, END]) + "\n"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text(text)


def remove(tree, files):
    for path in files:
        p = tree / path
        p.unlink(missing_ok=True)
        for up in p.parents:
            if up == tree or any(up.iterdir()):
                break
            up.rmdir()


def write_file(tree, path, mode, data):
    p = tree / path
    p.parent.mkdir(parents=True, exist_ok=True)
    if mode == "120000":
        p.symlink_to(os.fsdecode(data))
    else:
        # new, so the umask counts, as in a git checkout
        x = 0o777 if mode == "100755" else 0o666
        with open(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, x),
                  "wb") as f:
            f.write(data)


def fetch(pins, repos):
    """The clones and the pinned commits that aren't there yet"""
    for name, pin in pins.items():
        clone = repos / name
        if not clone.is_dir():
            repos.mkdir(parents=True, exist_ok=True)
            git(repos, "clone", "-q", "--no-checkout", pin["url"], name)
        try:
            git(clone, "cat-file", "-e", pin["commit"] + "^{commit}")
        except Stop:
            git(clone, "fetch", "-q", "origin",
                "+refs/heads/*:refs/remotes/origin/*")


def overlay(tree, repos, get=False):
    pins = {n: p for n, p in read_pins(tree).items() if p["commit"]}
    if repos is None:
        if pins:
            raise Stop("overlay needs --repos DIR or KILN_PRINTER_REPOS, "
                       "the folder with the repositories' clones")
        repos = tree  # nothing is read from it
    if get:
        fetch(pins, repos)
    old = read_state(tree)["files"]
    new, bad = {}, []
    for name, pin in pins.items():
        try:
            files = repo_files(name, pin, repos)
        except Stop as e:
            bad.append(str(e))
            continue
        bad += [f"{p}: in {new[p][0]} and in {name}"
                for p in files if p in new]
        new = files | new
    # a file gone missing is put back; one changed by hand is kept
    bad += [f"{c} by hand, not overwritten" for c in changed(tree, old)
            if not c.endswith("missing")]
    bad += clashes(tree, new, old)
    if bad:
        raise Stop("\n".join(bad))
    data = {p: git(repos / n, "cat-file", "blob", b)
            for p, (n, _, b) in new.items()}
    # the state first: an overlay that was stopped can be run again
    both = {"pins": {}, "files": old | new}
    state_file(tree).write_text(json.dumps(both))
    write_exclude(tree, both["files"])
    remove(tree, old)
    for path, (_, mode, _) in new.items():
        write_file(tree, path, mode, data[path])
    state = {"pins": {n: p["commit"] for n, p in pins.items()}, "files": new}
    state_file(tree).write_text(json.dumps(state, indent=1) + "\n")
    write_exclude(tree, new)
    for name, pin in pins.items():
        n = sum(f[0] == name for f in new.values())
        print(f"{name} {pin['commit'][:12]}: {n} files")


def page(tree, path):
    """(the file, the address at the pinned commit) of a printer's page
    docs/..., or None: no printer's repository has it"""
    state = read_state(tree)
    for name, commit in state["pins"].items():
        rest = f"{PAGES}{name}/{path.removeprefix(DOCS)}"
        if path.startswith(DOCS) and rest in state["files"]:
            url = read_pins(tree)[name]["url"].removesuffix(".git")
            return tree / rest, f"{url}/blob/{commit}/{path}"
    return None


def pin_problems(tree, state):
    """Pins whose files aren't the ones in the tree"""
    pins = {n: p["commit"] for n, p in read_pins(tree).items() if p["commit"]}
    return [f"{n}: pinned {pins.get(n)}, in the tree {state['pins'].get(n)}"
            for n in sorted(pins.keys() | state["pins"].keys())
            if pins.get(n) != state["pins"].get(n)]


def overlaid(tree):
    """The overlay's files, for tools that go through git's list of files
    and need these too. A missing or old overlay stops them"""
    state = read_state(tree)
    bad = pin_problems(tree, state)
    if bad:
        raise Stop("\n".join([*bad, "run tools/printer_repos.py overlay"]))
    return set(state["files"])


def check(tree):
    state = read_state(tree)
    bad = changed(tree, state["files"]) + pin_problems(tree, state)
    if bad:
        raise Stop("\n".join(bad))
    print(f"{len(state['files'])} files of {len(state['pins'])} "
          "repositories, as pinned")


def origin(tree, path):
    """Where a file or folder came from; "" for the tree's own"""
    state, pins = read_state(tree), read_pins(tree)
    names = {f[0] for p, f in state["files"].items()
             if p == path or p.startswith(path.rstrip("/") + "/")}
    return ", ".join(f"{pins[n]['url'].removesuffix('.git')} at "
                     f"{state['pins'][n]}" for n in sorted(names))


def clean(tree, force=False):
    files = read_state(tree)["files"]
    bad = [f"{c} by hand, not removed" for c in changed(tree, files)
           if not c.endswith("missing")]
    if bad and not force:
        raise Stop("\n".join(bad))
    remove(tree, files)
    write_exclude(tree, {})
    state_file(tree).unlink(missing_ok=True)


def main(argv):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("what", choices=("overlay", "check", "clean", "list",
                                     "origin", "page"))
    ap.add_argument("path", nargs="?")
    ap.add_argument("--tree", type=Path,
                    default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--repos", type=Path,
                    default=os.environ.get("KILN_PRINTER_REPOS") or None)
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    tree = a.tree.resolve()
    if (a.what in ("origin", "page")) != bool(a.path):
        ap.error("origin and page need a PATH, the others take none")
    try:
        if a.what == "overlay":
            overlay(tree, a.repos and a.repos.resolve(), a.fetch)
        elif a.what == "check":
            check(tree)
        elif a.what == "clean":
            clean(tree, a.force)
        elif a.what == "origin":
            where = origin(tree, a.path)
            if where:
                print(where)
        elif a.what == "page":
            found = page(tree, a.path)
            if not found:
                raise Stop(f"{a.path}: in no printer's repository here")
            print(found[1])
        else:
            for path, f in sorted(read_state(tree)["files"].items()):
                print(f[0], path)
    except Stop as e:
        for line in str(e).splitlines():
            print(f"printer_repos: {line}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
