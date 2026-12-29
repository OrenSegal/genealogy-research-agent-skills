#!/usr/bin/env python3
"""Update the bundled lookup scripts from their own repository.

  python3 tools/vendor.py            say what changed there since our copy. Changes nothing
  python3 tools/vendor.py --apply    copy it here, once a person or an agent has read the changes

It runs none of their code. It refuses if a script was added or removed, if the licence changed, or if a
script has a new way out to the network that lookup.py does not guard. Then run tools/catalog.py and the tests."""
import ast, datetime as dt, re, subprocess, sys, tempfile
from pathlib import Path

VENDOR = Path(__file__).resolve().parent.parent / "skills" / "family-lines" / "scripts" / "vendor"
README, OURS = VENDOR / "README.md", VENDOR / "genealogy-agent-skills"
URL = "https://github.com/ItIsCuthNotCup/genealogy-agent-skills"
LEFT_OUT = {"ulster_scots_cli.py", "genetic_genealogy_cli.py"}  # why: vendor/README.md
PIN = re.compile(r"Taken from commit `(\w+)` on [^.]+\.")
# lookup.py guards urllib only. subprocess is here because it could start curl.
UNGUARDED = set("socket http.client subprocess ctypes asyncio requests httpx aiohttp urllib3 ftplib importlib "
                "os.system os.popen __import__ eval exec".split())



def read(folder):
    """The files we would bundle, by name, from a copy of their repository."""
    files = {p.name: p.read_bytes() for p in folder.glob("*/scripts/*.py") if p.name not in LEFT_OUT}
    return files | {n: (folder / n).read_bytes() for n in ("LICENSE", "NOTICE")}


def ways_out(code):
    """Imports and calls in this script that lookup.py does not guard."""
    used = set()
    for n in ast.walk(ast.parse(code)):
        if isinstance(n, ast.Import):
            used |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            used |= {n.module or "", *(f"{n.module}.{a.name}" for a in n.names)}
        elif isinstance(n, ast.Name):
            used.add(n.id)
        elif isinstance(n, ast.Attribute):
            used.add(ast.unparse(n))
    return {w for w in UNGUARDED if any(u == w or u.startswith(w + ".") for u in used)}


def problems(old, new):
    found = [f"added there: {n}" for n in sorted(new.keys() - old.keys())]
    found += [f"gone there: {n}" for n in sorted(old.keys() - new.keys())]
    found += [f"{n} changed" for n in ("LICENSE", "NOTICE") if old.get(n) != new.get(n)]
    for n in sorted(old.keys() & new.keys()):
        if n.endswith(".py"):
            found += [f"{n} now uses {w}" for w in sorted(ways_out(new[n]) - ways_out(old[n]))]
    return found


def main(argv):
    if argv not in ([], ["--apply"]):
        print(__doc__)
        return 2
    readme = README.read_text(encoding="utf-8")
    pin = PIN.search(readme)[1]
    with tempfile.TemporaryDirectory() as d:
        def git(*a):
            return subprocess.run(["git", "-C", d, *a], check=True, stdout=subprocess.PIPE).stdout.decode().strip()
        git("clone", "-q", "-c", "core.autocrlf=false", URL, ".")
        head = git("rev-parse", "--short=7", "HEAD")
        old = {p.name: p.read_bytes() for p in OURS.iterdir() if p.is_file()}
        new = read(Path(d))
        changed = sorted(n for n in new if new[n] != old.get(n))
        if not changed and old.keys() == new.keys():
            print(f"Nothing new. Our copy is {pin}, theirs is {head}.")
            return 0
        print(f"{pin} -> {head}\n{git('log', '--format=%h %as %s', f'{pin}..{head}')}\n\nChanged: {', '.join(changed)}")
    stop = problems(old, new)
    if stop:
        print("\nNot copied. Decide on each first:\n  " + "\n  ".join(stop))
        return 1
    if not argv:
        print(f"\nRead it: {URL}/compare/{pin}...{head}\nThen: python3 tools/vendor.py --apply")
        return 0
    for n in changed:
        (OURS / n).write_bytes(new[n])
    today = dt.date.today()
    README.write_text(PIN.sub(f"Taken from commit `{head}` on {today.day} {today:%B %Y}.", readme), encoding="utf-8")
    print("\nCopied. Now run tools/catalog.py, read what changed in catalog.json, and run the tests.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
