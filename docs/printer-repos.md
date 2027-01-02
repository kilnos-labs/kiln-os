# A printer's own repository

For the people who keep a printer's port. Each printer has its own
repository under [kilnos-labs](https://github.com/kilnos-labs):
`meta-ad5x`, `meta-creator5`, `meta-ad5m`, `meta-snapmakeru1`,
`meta-neptune4max`, and `kiln-x2600` for what Flashforge's X2600 printers
share. It has the printer's Yocto layers and a folder `kiln-os/` with the
printer's files of this tree, at the same paths:
`kiln-os/klipper/creator5/print.cfg` there is `klipper/creator5/print.cfg`
here. The printer's pages are in the repository's folder `docs/`. [devices.md](devices.md) ("Printer repositories") has the layout and
the tool that lays the folders over a checkout.

A release is one version for all printers. `tools/printer-repos.toml` in
kiln-os names one commit of each repository (the pin). A release is built
from kiln-os and the repositories at their pins, nothing newer.

## How my change gets into a release

1. Open a pull request in the printer's repository and get it merged to
   `main`. You and the repository's other maintainers decide; nobody from
   kiln-os has to look.
2. If people using the printer will notice the change, add a line to the
   repository's `CHANGELOG.md` in the same pull request (below).
3. Move the pin: a pull request on kiln-os that changes the repository's
   `commit` line in `tools/printer-repos.toml` to the merged commit (all 40
   hex digits). Nothing else is needed in it. Or ask in the printer's
   channel for the pin to be moved.
4. The next release has the change. Its notes have your CHANGELOG lines
   under the printer's name, and its commit on kiln-os names you.

A change that is merged but not pinned is not in the release. A pin is
moved as often as you like between releases.

## What you change alone, and what needs kiln-os

Alone, in the printer's repository:

- every file under `kiln-os/` inside the paths that
  `tools/printer-repos.toml` lists for the repository: the printer's board
  folders, configs, packages, patches, Klipper files, MCU configs and
  firmware, its tools and its tests. New files too: the list has folders
  and name patterns (`tools/*_creator5_*`), not single files;
- its tests: `kiln-os/tools/test_<printer>_...`, each with a line in
  `kiln-os/tools/tests.d/<repository>.list` (`FILE PRINTER`, the format of
  `tools/tests.list` here). The tests before a release run them;
- the printer's pages in `docs/`: new ones, changed ones, `device.md`. A
  release links them at its pin. kiln-os has only a short page with a link
  at each old address, and a new page needs none there. An old page you
  rename or delete leaves that link dead: keep a short page at its old name;
- the Yocto layers;
- `CHANGELOG.md` and the rest of the repository.

With a pull request on kiln-os:

- the pin itself (step 3);
- a path the repository's list in `tools/printer-repos.toml` doesn't cover
  (another package name, a file in a shared folder). A file outside the
  list stops the release;
- anything printers share: `klipper/common/`, `moonraker/`, the `kiln-*`
  packages, the shared kernel patches, the release tools;
- the printer's row in kiln-os's `README.md`, and pages about more than one
  printer;
- the printer's state (experimental, community, official). The line is in
  your `device.toml`, but the project's owner decides it.

## What is checked

When the pin moves and again before every release
(`tools/release_repos.py check`):

- the pin is a commit on the repository's `main` branch. A commit of an
  open pull request or of another branch is refused: merge first;
- the pin does not go back to an older commit. To take a change out, revert
  it on `main` and pin the revert;
- `kiln-os/` has only files inside the repository's paths, and no file
  that kiln-os or another repository has too;
- `kiln-os/` and `docs/` have none of what the public tree must not have: home network
  addresses (write `<printer-ip>` or `192.0.2.x`), tokens and private keys,
  ELF programs, firmware images over 1 MB, a folder named `firmware/`.

Do not rewrite `main` (no force push): a pinned commit must stay on it, and
the source code of a release is the repository at its pin.

## CHANGELOG.md

The repository's `CHANGELOG.md` is where a printer's line goes. kiln-os's own
`CHANGELOG.md` needs no pull request: the release takes your lines over.
It is for people using the printer, in plain
words, like kiln-os's own. Its first line is the printer's name as a
heading (`# Flashforge Creator 5`); the release notes use it as the title
of your part. Add new lines at the top, one list item per change:

```
# Flashforge Creator 5

- **The fourth tool's fan**: it ran at full speed after a tool change. Now
  it follows the slicer's speed (issue #12).
- ...
```

A release takes every line the file got between the last release's pin and
this one's. Headings are not taken, so you may group lines under your own
headings. A line you edit counts as new and shows up again: correct old
lines only when that is what you want.

## Credit

The public commit of a release ("Kiln OS VERSION" on kiln-os) gets a
`Co-authored-by` line for everyone who wrote a commit, or is named in a
commit's `Co-authored-by` line, in the repository between the last
release's pin and this one's (for a repository's first release: since the
release before it). The name and e-mail are the ones on your
commit, so commit with the address you want to be public (GitHub's
`ID+name@users.noreply.github.com` works). No trailer or pull request
number is needed.
