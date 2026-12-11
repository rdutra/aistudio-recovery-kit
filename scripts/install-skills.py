#!/usr/bin/env python3
"""Register AIStudio's versioned skills without overwriting user-owned files."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def tree_hash(root: Path) -> str | None:
    """Compare all regular files and directories; refuse special files/symlinks."""
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        relative = str(path.relative_to(root)).encode()
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            return None
        digest.update(relative + b"\0" + (b"D" if path.is_dir() else b"F"))
        if path.is_file():
            digest.update(hashlib.sha256(path.read_bytes()).digest())
            digest.update(b"X" if path.stat().st_mode & 0o111 else b"-")
    return digest.hexdigest()


def plan(source_root: Path, dest: Path, names=None):
    sources = sorted(p for p in source_root.iterdir() if (p / "SKILL.md").is_file() and (names is None or p.name in names))
    if not sources:
        raise ValueError(f"No skills in {source_root}")
    for source in sources:
        if source.is_symlink() or tree_hash(source) is None:
            raise ValueError(f"Invalid canonical skill: {source}")
        target = dest / source.name
        if target == source or dest.resolve() == source_root.resolve():
            raise ValueError("Destination must be outside the canonical skill directory")
        if target.is_symlink():
            try:
                same = target.resolve(strict=True) == source.resolve()
            except (FileNotFoundError, RuntimeError, OSError):
                same = False
            state = "linked" if same else "conflict"
        elif not target.exists():
            state = "missing"
        elif target.is_dir() and tree_hash(target) == tree_hash(source):
            state = "identical-copy"
        else:
            state = "conflict"
        yield source, target, state


def install(source_root: Path, dest: Path, backup_root: Path, *,
            check=False, dry_run=False, backup_conflicts=False, names=None) -> int:
    entries = list(plan(source_root, dest, names))
    counts = {state: sum(e[2] == state for e in entries)
              for state in ("linked", "missing", "identical-copy", "conflict")}
    print(f"Skills: {len(entries)} | " + " | ".join(f"{k}: {v}" for k,v in counts.items()))
    for _, target, state in entries:
        if state != "linked":
            print(f"{state}: {target}")
    if check:
        return 0 if counts["linked"] == len(entries) else 1
    if counts["conflict"] and not backup_conflicts:
        print("Refusing to replace divergent entries. Inspect them or rerun with --backup-conflicts.", file=sys.stderr)
        return 1
    if dry_run or counts["linked"] == len(entries):
        return 0
    dest.mkdir(parents=True, exist_ok=True)
    backup = None
    changes = []
    try:
        for source, target, state in entries:
            if state == "linked":
                continue
            saved = None
            if state in ("identical-copy", "conflict"):
                if backup is None:
                    backup_root.mkdir(parents=True, exist_ok=True)
                    backup = Path(tempfile.mkdtemp(prefix="skills-", dir=backup_root))
                saved = backup / target.name
                shutil.move(str(target), str(saved))
            changes.append((target, saved, source))
            target.symlink_to(source.resolve(), target_is_directory=True)
    except Exception:
        for target, saved, source in reversed(changes):
            if target.is_symlink() and target.resolve() == source.resolve():
                target.unlink()
            if saved is not None and not os.path.lexists(target):
                shutil.move(str(saved), str(target))
        raise
    if backup:
        print(f"Original entries preserved in {backup}")
    print(f"Registered {len(entries)} repository-owned skills in {dest}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, default=Path(os.environ.get("AGENTS_SKILLS_DIR", str(Path.home() / ".agents/skills"))))
    parser.add_argument("--backup-dir", type=Path, default=ROOT / "backups")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    parser.add_argument("--backup-conflicts", action="store_true", help="Preserve divergent entries in backup before replacing them.")
    selection=parser.add_mutually_exclusive_group()
    selection.add_argument("--engine",help="Register recommended skill families for an engine")
    selection.add_argument("--pack",action="append",help="Register a named family (repeatable)")
    parser.add_argument("--list-packs",action="store_true",help="List skill families and engine recommendations")
    args = parser.parse_args()
    try:
        from skill_catalog import load, selected_names
        catalog=load(ROOT)
        if args.list_packs:
            for p in catalog["packs"]:print(f'{p["id"]}: {p["name"]} ({len(p["skills"])} skills)')
            for e in catalog["engines"]:print(f'{e["id"]}: '+', '.join(e["packs"]))
            return 0
        names=selected_names(catalog,args.engine,args.pack)
        return install(ROOT / ".agents/skills", args.dest.expanduser().absolute(),
                       args.backup_dir.expanduser().absolute(), check=args.check,
                       dry_run=args.dry_run, backup_conflicts=args.backup_conflicts,names=names)
    except (OSError, ValueError) as exc:
        print(f"Skill installation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
