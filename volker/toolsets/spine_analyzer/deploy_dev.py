#!/usr/bin/env python3
# SPDX-FileCopyrightText: Copyright contributors to the Spine Analyzer project.
# SPDX-License-Identifier: MIT
"""
Deploy the Spine Analyzer tool as a development version using symlinks.

This script replicates the file placement performed by the official installer
(``mri-updater.py`` at ``volker/scripts/mri-updater.py`` of the
imagej_macros_and_scripts repository) but **creates symlinks** instead of
copying files. Edits in this folder are therefore immediately visible to the
installed tool (no need to re-install).

Placement rules (identical to the updater, based on file *content*):

* ``*.ijm`` containing ``macro "``      -> ``<fiji>/macros/toolsets/``
* ``*.py`` *without* ``def main():``    -> ``<fiji>/jars/Lib/fr/cnrs/mri/cialib/``
* everything else                       -> ``<fiji>/plugins/Spine-Analyzer/``

The script also replicates the updater's bookkeeping:

* empty ``__init__.py`` files are created in ``fr/``, ``fr/cnrs/``,
  ``fr/cnrs/mri/`` and ``fr/cnrs/mri/cialib/`` so that
  ``from fr.cnrs.mri.cialib.<module> import ...`` resolves at runtime;
* a ``version.txt`` is written into ``plugins/Spine-Analyzer/`` containing the
  current git revision of the source repository (``dev`` if not a git repo).

Notes:

* The deploy script itself (``deploy_dev.py``) is excluded from deployment.
* Symlinks are created as *relative* links so that the whole Fiji folder tree
  remains relocatable.
* Real files encountered at a destination are backed up to ``<name>.bak``
  before being replaced by a symlink (nothing is ever deleted).
* A symlink that already points to the correct source file is left untouched
  (the script is idempotent).

Usage examples::

    # inspect what would be done
    python deploy_dev.py --dry-run

    # deploy (moving real destination files into .bak backups if needed)
    python deploy_dev.py

    # revert the symlink deployment
    python deploy_dev.py --clean
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

#: Subfolder name the updater uses inside ``plugins/``.
PLUGIN_FOLDER = "Spine-Analyzer"
#: Module package path (relative to ``jars/Lib/``) for library modules.
MODULES_PATH = Path("fr/cnrs/mri/cialib")

#: Directories (relative to the Fiji root) where files are deployed to.
TOOLSETS_DIR = Path("macros/toolsets")
PLUGINS_DIR = Path("plugins") / PLUGIN_FOLDER
LIBS_DIR = Path("jars/Lib") / MODULES_PATH

#: Name of this script (excluded from deployment).
SELF_NAME = Path(__file__).name


def classify_file(path: Path) -> str:
    """Return the deployment category of *path* using the updater's rules.

    Returns ``"toolset"``, ``"module"`` or ``"plugin"``.
    """
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        content = ""
    if path.suffix.lower() == ".ijm" and 'macro "' in content:
        return "toolset"
    if path.suffix.lower() == ".py" and "def main():" not in content:
        return "module"
    return "plugin"


def destination_for(category: str, fiji_root: Path) -> Path:
    """Return the destination directory in the Fiji root for *category*."""
    if category == "toolset":
        return fiji_root / TOOLSETS_DIR
    if category == "module":
        return fiji_root / LIBS_DIR
    return fiji_root / PLUGINS_DIR


def detect_fiji_root(source_dir: Path) -> Path | None:
    """Return the ancestor of *source_dir* that has ``plugins/``, ``macros/``
    and ``jars/`` subdirectories (i.e. a Fiji root), or ``None``."""
    for ancestor in [source_dir] + list(source_dir.parents):
        if (
            (ancestor / "plugins").is_dir()
            and (ancestor / "macros").is_dir()
            and (ancestor / "jars").is_dir()
        ):
            return ancestor
    return None


def git_revision(source_dir: Path) -> str:
    """Return a short git revision of the repo containing *source_dir*.

    Appends ``-dirty`` when the working tree has uncommitted changes.
    """
    try:
        rev = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(source_dir),
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "dev"
    try:
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(source_dir),
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        status = ""
    return rev if not status else f"{rev}-dirty"


def ensure_init_files(dest_module_dir: Path, *, dry_run: bool, verbose: bool) -> list[Path]:
    """Create empty ``__init__.py`` files for every package folder of the module
    path: ``fr/``, ``fr/cnrs/``, ``fr/cnrs/mri/`` and ``fr/cnrs/mri/cialib/``.

    Returns the list of created files.
    """
    created: list[Path] = []
    # progressively walk from the top of the package down to cialib
    folder = dest_module_dir
    stack: list[Path] = []
    current = folder
    for _ in range(len(MODULES_PATH.parts)):
        stack.append(current)
        current = current.parent
    for pkg in reversed(stack):
        init = pkg / "__init__.py"
        if not init.exists():
            created.append(init)
            if not dry_run:
                init.parent.mkdir(parents=True, exist_ok=True)
                init.touch()
            if verbose:
                print(f"  create  {init}")
        elif verbose:
            print(f"  keep    {init}")
    return created


def is_link_into_source(link: Path, source_dir: Path) -> bool:
    """Return True when the symlink *link* resolves to a file under *source_dir*."""
    try:
        resolved = link.resolve()
    except OSError:
        return False
    try:
        resolved.relative_to(source_dir.resolve())
        return True
    except ValueError:
        return False


def create_symlink(source_file: Path, dest_dir: Path, *, dry_run: bool, force: bool, verbose: bool) -> None:
    """Symlink *source_file* into *dest_dir* using a relative link.

    If the destination already is a symlink pointing at the same source,
    it is left alone. Real files are moved to a ``.bak`` backup before the
    symlink is created (requires ``force=True``).
    """
    dest = dest_dir / source_file.name

    if dest.is_symlink() and is_link_into_source(dest, source_file.parent):
        if verbose:
            print(f"  keep    {dest}")
        return

    if dest.is_symlink() or dest.exists():
        if not dest.is_symlink() and not force:
            print(
                f"  SKIP    {dest}  (real file exists; use --force to replace with a symlink)",
                file=sys.stderr,
            )
            return
        backup = backup_path(dest)
        if not dry_run:
            if dest.is_symlink():
                dest.unlink()
            else:
                shutil.move(str(dest), str(backup))
        if verbose:
            print(f"  backup  {dest} -> {backup}")

    if not dry_run:
        dest_dir.mkdir(parents=True, exist_ok=True)
        rel = os.path.relpath(source_file.resolve(), dest_dir.resolve())
        dest.symlink_to(rel)
    if verbose:
        print(f"  link    {dest}  ->  {source_file}")


def backup_path(dest: Path) -> Path:
    """Return a unique ``.bak`` path next to *dest* for backing it up."""
    backup = dest.with_name(dest.name + ".bak")
    counter = 1
    while backup.exists():
        backup = dest.with_name(f"{dest.name}.bak.{counter}")
        counter += 1
    return backup


def clean_deployment(fiji_root: Path, source_dir: Path, *, dry_run: bool, verbose: bool) -> None:
    """Remove the symlinks (and markers) installed by this script.

    Real files, ``.bak`` backups and anything else are left untouched.
    """
    dest_dirs = [
        fiji_root / TOOLSETS_DIR,
        fiji_root / PLUGINS_DIR,
        fiji_root / LIBS_DIR,
    ]
    removed: list[Path] = []
    for dest_dir in dest_dirs:
        if not dest_dir.is_dir():
            continue
        for entry in sorted(dest_dir.iterdir()):
            if entry.is_symlink() and is_link_into_source(entry, source_dir):
                removed.append(entry)
                if not dry_run:
                    entry.unlink()
                if verbose:
                    print(f"  remove  {entry}")

    # Remove empty __init__.py files inside the module package tree that we created.
    module_root = fiji_root / LIBS_DIR
    if module_root.is_dir():
        for folder in [module_root] + [c for c in [module_root.parent, module_root.parent.parent, module_root.parent.parent.parent]]:
            if not folder:
                continue
            init = folder / "__init__.py"
            if init.is_file() and init.stat().st_size == 0:
                removed.append(init)
                if not dry_run:
                    init.unlink()
                if verbose:
                    print(f"  remove  {init}")

    version = fiji_root / PLUGINS_DIR / "version.txt"
    if version.exists() and looks_like_our_version(version):
        removed.append(version)
        if not dry_run:
            version.unlink()
        if verbose:
            print(f"  remove  {version}")

    print(f"Clean: removed {len(removed)} item(s).")


def looks_like_our_version(version: Path) -> bool:
    """Return True when *version* was written by this script."""
    try:
        content = version.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return False
    if content == "dev" or content.endswith("-dirty"):
        return True
    return len(content) in (7, 40)  # git short hash or full hash


def deploy(
    source_dir: Path,
    fiji_root: Path,
    *,
    dry_run: bool,
    force: bool,
    verbose: bool,
) -> int:
    """Perform the symlink deployment. Returns 0 on success."""
    source_dir = source_dir.resolve()
    fiji_root = fiji_root.resolve()

    if not source_dir.is_dir():
        print(f"ERROR: source directory not found: {source_dir}", file=sys.stderr)
        return 2
    if not fiji_root.is_dir():
        print(f"ERROR: Fiji root not found: {fiji_root}", file=sys.stderr)
        return 2

    print(f"Source : {source_dir}")
    print(f"Fiji   : {fiji_root}")

    src_files = sorted(
        p
        for p in source_dir.iterdir()
        if p.is_file() and p.name != SELF_NAME and not p.name.endswith(".bak")
    )

    total = 0
    for src_file in src_files:
        category = classify_file(src_file)
        dest_dir = destination_for(category, fiji_root)
        total += 1
        create_symlink(src_file, dest_dir, dry_run=dry_run, force=force, verbose=verbose)
        if verbose or dry_run:
            print(f"  [{category}] {src_file.name} -> {dest_dir.relative_to(fiji_root)}")

    module_dir = fiji_root / LIBS_DIR
    created_inits = ensure_init_files(module_dir, dry_run=dry_run, verbose=verbose)

    version = fiji_root / PLUGINS_DIR / "version.txt"
    revision = git_revision(source_dir)
    if not dry_run:
        version.parent.mkdir(parents=True, exist_ok=True)
        version.write_text(revision + "\n", encoding="utf-8")
    print(f"  version.txt = {revision}")

    print(f"Deploy: processed {total} file(s); created {len(created_inits)} __init__.py.")
    if dry_run:
        print("Dry run -- nothing was changed.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="deploy_dev.py",
        description="Deploy Spine Analyzer as symlinks into a Fiji installation "
        "(replicates the placement of the official mri-updater.py installer).",
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=Path(__file__).parent,
        help="Spine Analyzer source folder (default: the folder holding this script).",
    )
    parser.add_argument(
        "--fiji",
        type=Path,
        default=None,
        help="Fiji root folder (default: auto-detected as the ancestor of --source "
        "containing plugins/, macros/ and jars/).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be done without changing anything.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Replace real (copied) destination files with symlinks (backed up to .bak).",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Remove the symlinks (and markers) installed by this script.",
    )
    parser.add_argument("--verbose", action="store_true", help="Print every action.")
    args = parser.parse_args()

    source_dir = args.source
    if args.fiji is None:
        fiji_root = detect_fiji_root(source_dir)
        if fiji_root is None:
            print(
                "ERROR: could not auto-detect the Fiji root from the source folder; "
                "pass --fiji <fiji-root>.",
                file=sys.stderr,
            )
            return 2
    else:
        fiji_root = args.fiji

    if args.clean:
        clean_deployment(fiji_root, source_dir, dry_run=args.dry_run, verbose=args.verbose or args.dry_run)
        return 0

    return deploy(source_dir, fiji_root, dry_run=args.dry_run, force=args.force, verbose=args.verbose)


if __name__ == "__main__":
    sys.exit(main())
