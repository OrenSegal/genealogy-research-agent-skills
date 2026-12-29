#!/usr/bin/env python3
"""Bring old research into the project and lose nothing: notes, chats, scans, tables.

  moving.py add FOLDER SOURCE...              copies files or whole folders into FOLDER/originals and lists them. A SOURCE
                                              that is already inside FOLDER is listed where it is. Nothing is changed or deleted
  moving.py mark FOLDER FILE... --in "P4 S2"  all of it is in the project now, and where
  moving.py mark FOLDER FILE... --partly "pages 1 to 4 are in S2, the rest not read"
  moving.py mark FOLDER FILE... --out "a blank form"      it is left out on purpose, and why
  moving.py report FOLDER                     what still has to be read, what was left out, and whether a file changed

"report" exits 1 while a file waits, is missing or was changed. The list is FOLDER/docs/moving.json.
How to do the move: references/moving.md. Python 3.10+, no packages, no network.
"""
import argparse
import collections
import datetime as dt
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

import family

SKIP = {"node_modules", "__pycache__", "Thumbs.db", "desktop.ini"}  # and every name that starts with a dot: .git, .env


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() if sys.version_info >= (3, 11) else hashlib.sha256(f.read()).hexdigest()


def load(folder):
    path = Path(folder) / "docs" / "moving.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save(folder, rows):
    family.save(Path(folder) / "docs" / "moving.json", json.dumps(rows, ensure_ascii=False, indent=1) + "\n")


def walk(source):
    """The files to take, and what is passed over. A link is not followed: it can lead anywhere on the computer."""
    take, passed = [], []
    if source.is_symlink() or source.is_file():
        return ([], [source]) if source.is_symlink() else ([source], [])
    for home, folders, files in os.walk(source):
        home = Path(home)
        for name in [*folders, *files]:
            path = home / name
            if name.startswith(".") or name in SKIP or path.is_symlink():
                passed.append(path)
            elif path.is_file():
                take.append(path)
        folders[:] = [n for n in folders if home / n not in passed]
    return sorted(take), passed


def add(folder, sources):
    folder = Path(folder).resolve()
    if not (folder / "tree.json").exists():
        print(f"{folder} is not a project yet. Start it first: family.py init, or family.py import for a GEDCOM file.")
        return 1
    given = [Path(s).absolute() for s in sources]
    for s in given:
        if not s.exists():
            print(f"{s} is not there. Nothing was copied.")
            return 1
        if folder == s.resolve() or folder.is_relative_to(s.resolve()):
            print(f"{s} holds the project itself. Name the files or folders inside it. Nothing was copied.")
            return 1
    with family.alone(folder):
        rows, new, passed = load(folder), 0, []
        known = {r["sha256"]: name for name, r in reversed(rows.items())}
        for source in given:
            files, skipped = walk(source)
            passed += skipped
            for path in files:
                key, inside = digest(path), path.resolve().is_relative_to(folder)
                target = path.resolve() if inside else folder / "originals" / (path.relative_to(source.parent))
                if rows.get(target.relative_to(folder).as_posix(), {}).get("sha256") == key:
                    if target.exists():
                        continue
                    shutil.copy2(path, target)  # it was lost here, and this is the same file
                    continue
                if not inside and target.exists() and digest(target) != key:  # a newer version never replaces the older
                    target = target.with_name(f"{target.stem}~{key[:8]}{target.suffix}")
                name = target.relative_to(folder).as_posix()
                if name in rows and rows[name]["sha256"] == key:
                    continue
                if name in rows:
                    print(f"CHANGED {name}: it is not the file that was listed. Look at it: moving.py report")
                    continue
                if not inside:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, target)
                    if digest(target) != key:
                        save(folder, rows)
                        raise SystemExit(f"{path} did not copy whole. Is the disk full?")
                rows[name] = {"sha256": key, "added": str(dt.date.today()), "status": "waiting", "note": ""}
                if key in known:
                    rows[name].update(status="same", note=known[key])
                known.setdefault(key, name)
                new += 1
        save(folder, rows)
    print(f"{new} files listed, {len(rows)} in all. The files they came from were not touched.")
    if passed:
        print(f"Passed over, because the name starts with a dot, it is a link, or a program made it: {len(passed)}"
              + "".join(f"\n  {p}" for p in passed[:10]))
    print("Next: read them one by one, and mark each. references/moving.md")
    return 0


def mark(folder, names, status, note):
    folder = Path(folder)
    if not note.strip():
        print("Say where it went, or why it was left out.")
        return 1
    with family.alone(folder):
        rows = load(folder)
        lost = [n for n in names if n not in rows]
        if lost:
            print(f"Not in the list: {', '.join(lost)}. Write the name as moving.py report shows it.")
            return 1
        if status == "in":
            tree = family.load(folder / "tree.json")
            known = {p["id"] for p in tree["people"]} | set(tree["sources"]) | {e.get("id") for e in tree.get("events", [])} | {f"entry-{e['n']}" for e in family.searches(folder)}
            wrong = [w for w in note.replace(",", " ").split() if w not in known and not (folder / w).is_file()]
            if wrong:
                print(f"Not found in the project: {', '.join(wrong)}. Name people, sources and events by id, a log entry as entry-12, or a file.")
                return 1
        for n in names:
            rows[n].update(status=status, note=note)
        save(folder, rows)
    print(f"{len(names)} marked. Still to be read: {sum(r['status'] in ('waiting', 'partly') for r in rows.values())} of {len(rows)}")
    return 0


def report(folder):
    folder, rows = Path(folder), load(folder)
    if not rows:
        print("Nothing was brought in yet: moving.py add")
        return 0
    found = collections.defaultdict(list)
    for name, r in rows.items():
        path = folder / name
        found["missing" if not path.is_file() else "changed" if digest(path) != r["sha256"] else r["status"]].append((name, r["note"]))
    titles = {"missing": "MISSING. Bring them in again", "changed": "CHANGED since they were brought in", "waiting": "Not read yet",
              "partly": "Read in part", "out": "Left out on purpose", "same": "The same file under another name", "in": "In the project"}
    print(f"{len(rows)} files.")
    for k, title in titles.items():
        some = found[k] if k in ("missing", "changed", "partly", "out") else found[k][:20]
        print(f"\n{title}: {len(found[k])}" + "".join(f"\n  {n}" + (f": {note}" if note else "") for n, note in some)
              + (f"\n  and {len(found[k]) - len(some)} more" if len(found[k]) > len(some) else ""))
    print("\nThis counts files. It cannot tell whether all that a file says was taken over.")
    return 1 if any(found[k] for k in ("missing", "changed", "waiting", "partly")) else 0


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="do", required=True)
    s = sub.add_parser("add")
    s.add_argument("folder")
    s.add_argument("source", nargs="+")
    s = sub.add_parser("mark")
    s.add_argument("folder")
    s.add_argument("file", nargs="+")
    how = s.add_mutually_exclusive_group(required=True)
    how.add_argument("--in", dest="in_", metavar="IDS")
    how.add_argument("--partly", metavar="WHAT")
    how.add_argument("--out", metavar="WHY")
    sub.add_parser("report").add_argument("folder")
    a = p.parse_args()
    if a.do == "add":
        return add(a.folder, a.source)
    if a.do == "report":
        return report(a.folder)
    status = "in" if a.in_ is not None else "partly" if a.partly is not None else "out"
    return mark(a.folder, a.file, status, {"in": a.in_, "partly": a.partly, "out": a.out}[status])


if __name__ == "__main__":
    sys.exit(main())
