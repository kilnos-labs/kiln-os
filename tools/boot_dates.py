#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The dates written into the printers' boot files (docs/devices.md, "Boot
dates").

usage: tools/boot_dates.py check [--tree DIR]
       tools/boot_dates.py new FILE [--keep-date] [--tree DIR]

A boot loader or a boot image carries its build date, and a printer offers
or writes a new one when it differs from its own. So the date belongs to
the sources, not to the day of the build or to a git history: a file
boot-date next to them has it.

  date SECONDS     the date (SOURCE_DATE_EPOCH)
  content SHA256   the sources this date was given to
  path PATH        a file or folder of them, from the tree's top

check  every boot-date file fits its sources. It fails when they changed
       and the date didn't.
new    after a change of the sources: today's date and their new checksum
       in FILE. --keep-date: only the checksum, for a change that leaves
       the built files as they were (a comment); build before and after and
       compare them first. Printers then see no update.

--tree: this script's own tree by default; also the kiln-os/ folder of a
printer's own repository.
"""
import argparse
import hashlib
import os
import re
import sys
import time
from pathlib import Path

NAME = "boot-date"
# Not sources: the builds' own folders and what editors, patch and Python
# leave behind
SKIP_DIRS = re.compile(r"\.git|firmware|buildroot/(src|dl|output[^/]*)")
LEFT = re.compile(r".*(\.orig|\.rej|\.pyc|~)|__pycache__")


class Stop(Exception):
    """What is wrong"""


def find(tree):
    """Every boot-date file of the tree, as paths from its top"""
    out = []
    for top, dirs, names in os.walk(tree):
        rel = os.path.relpath(top, tree)
        dirs[:] = [d for d in dirs if not SKIP_DIRS.fullmatch(
            os.path.normpath(os.path.join(rel, d)))]
        if NAME in names:
            out.append(os.path.normpath(os.path.join(rel, NAME)))
    return sorted(out)


def read(tree, name):
    """(date, content, paths) of a boot-date file"""
    date, content, paths = None, None, []
    for line in (tree / name).read_text().splitlines():
        key, _, value = line.partition(" ")
        if key == "date" and re.fullmatch("[0-9]{10}", value):
            date = int(value)
        elif key == "content" and re.fullmatch("[0-9a-f]{64}", value):
            content = value
        elif key == "path" and value:
            paths.append(value)
        elif line.strip() and not line.startswith("#"):
            raise Stop(f"{name}: can't read the line {line!r}")
    if date is None or content is None or not paths:
        raise Stop(f"{name}: needs a date, a content and a path line")
    return date, content, paths


def sources(tree, name, paths):
    """The files below the path lines, sorted"""
    out = set()
    for path in paths:
        p = tree / path
        if p.is_file():
            out.add(path)
            continue
        below = {os.path.relpath(os.path.join(top, n), tree)
                 for top, _, names in os.walk(p) for n in names}
        below = {b for b in below
                 if not any(LEFT.fullmatch(x) for x in b.split("/"))}
        if not below:
            raise Stop(f"{name}: no {path}")
        out |= below
    if name in out:
        raise Stop(f"{name}: is below one of its own paths")
    return sorted(out)


def checksum(tree, name, paths):
    """One sha256 over the sources' names, modes and contents"""
    h = hashlib.sha256()
    for path in sources(tree, name, paths):
        p = tree / path
        if p.is_symlink():
            kind, data = "link", os.fsencode(os.readlink(p))
        else:
            kind = "run" if p.stat().st_mode & 0o100 else "file"
            data = p.read_bytes()
        h.update(f"{kind} {hashlib.sha256(data).hexdigest()} {path}\n"
                 .encode())
    return h.hexdigest()


def check(tree):
    bad = []
    for name in find(tree):
        try:
            date, content, paths = read(tree, name)
            if checksum(tree, name, paths) != content:
                bad.append(f"{name}: its sources changed, the date did not: "
                           f"tools/boot_dates.py new {name} (--keep-date "
                           "when the built files stay the same)")
                continue
        except Stop as e:
            bad.append(str(e))
            continue
        print(f"{name}: {date}, {time.strftime('%F %T', time.gmtime(date))} "
              "UTC")
    if bad:
        raise Stop("\n".join(bad))


def new(tree, name, keep_date):
    date, _, paths = read(tree, name)
    if not keep_date:
        # never back: printers compare which one is newer
        date = max(int(time.time()), date + 1)
    text = (tree / name).read_text()
    text = re.sub("^date .*$", f"date {date}", text, flags=re.M)
    text = re.sub("^content .*$", f"content {checksum(tree, name, paths)}",
                  text, flags=re.M)
    (tree / name).write_text(text)
    print(f"{name}: {date}")


def main(argv):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("what", choices=("check", "new"))
    ap.add_argument("file", nargs="?")
    ap.add_argument("--keep-date", action="store_true")
    ap.add_argument("--tree", type=Path,
                    default=Path(__file__).resolve().parent.parent)
    a = ap.parse_args(argv)
    tree = a.tree.resolve()
    if (a.what == "new") != bool(a.file):
        ap.error("new needs a FILE, check takes none")
    try:
        if a.what == "check":
            check(tree)
        elif not (tree / a.file).is_file():
            raise Stop(f"no {a.file} in {tree}")
        else:
            new(tree, os.path.normpath(a.file), a.keep_date)
    except Stop as e:
        for line in str(e).splitlines():
            print(f"boot_dates: {line}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
