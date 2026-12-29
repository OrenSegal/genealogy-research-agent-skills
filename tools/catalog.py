#!/usr/bin/env python3
"""Rebuild skills/family-lines/scripts/catalog.json by running every bundled command with the
network cut off and noting which address it would have called. Run it after changing the vendored
scripts or the list of APIs in lookup.py. Opens no site.  python3 tools/catalog.py"""
import argparse, contextlib, io, json, os, re, runpy, subprocess, sys, tempfile, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "family-lines" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True
import lookup  # noqa: E402

# Commands whose options need more than a plain word before they reach the network.
ARGS = {"open_archives_cli hathitrust-oclc": ["--oclc", "424023", "--output", "x"],
        "open_archives_cli wikidata": ["--entity", "Q42", "--limit", "1", "--output", "x"],
        "iberian_cli pt-geo": ["--municipio", "Braga", "--output", "x"],
        "place_resolver_cli pleiades-place": ["--id", "423025"],
        "land_probate_cli sanborn-s3": ["--state", "Ohio", "--refresh-cache"]}


class Cut(BaseException):
    pass


def sample(a):
    if a.choices:
        return str(list(a.choices)[0])
    if a.type in (int, float):
        return "1880"
    return "1880" if "year" in a.dest else "1880-05-03" if "date" in a.dest else "Test"


def trace(script):
    """One line of JSON per command. Runs in its own process, in an empty folder."""
    urls, parser = [], []

    def cut(self, request, *a, **k):
        urls.append(request if isinstance(request, str) else request.full_url)
        raise Cut

    def grab(self, *a, **k):
        parser.append(self)
        raise Cut

    urllib.request.OpenerDirector.open, time.sleep = cut, lambda s: None
    lookup.windows()
    path, real = str(lookup.VENDOR / script), argparse.ArgumentParser.parse_args

    def run(argv):
        sys.argv = [path, *argv]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                runpy.run_path(path, run_name="__main__")
            except (Cut, SystemExit, Exception):
                pass

    argparse.ArgumentParser.parse_args = grab
    run([])
    argparse.ArgumentParser.parse_args = real
    subs = next(a for a in parser[0]._actions if isinstance(a, argparse._SubParsersAction))
    about = {a.dest: a.help for a in subs._choices_actions}
    for name, p in subs.choices.items():
        argv = [name]
        for a in p._actions:
            if isinstance(a, (argparse._HelpAction, argparse._StoreTrueAction)):
                continue
            n = a.nargs if isinstance(a.nargs, int) else 1
            if a.option_strings and (a.required or re.search("query|name|place|town", a.dest)):
                argv += [a.option_strings[-1]] + [sample(a)] * n
            elif not a.option_strings and a.nargs not in ("?", "*"):
                argv += [sample(a)] * n
        extra = ARGS.get(f"{script[:-3]} {name}")
        urls.clear()
        run([name, *extra] if extra else argv)
        access = "offline" if not urls else "api" if lookup.is_api(urls[0]) else "owner"
        text = " ".join((about.get(name) or p.description or "").replace("%%", "%").split())
        print(json.dumps({"script": script[:-3], "command": name, "access": access, "about": text},
                         ensure_ascii=False))


def one(script):
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run([sys.executable, __file__, script], cwd=d, env={**os.environ, "HOME": d, "PYTHONUTF8": "1"},
                           capture_output=True, encoding="utf-8", timeout=120)
    if r.returncode or not r.stdout:
        raise SystemExit(f"{script}: {r.stderr[-300:]}")
    return [json.loads(line) for line in r.stdout.splitlines()]


def build():
    names = sorted(p.name for p in lookup.VENDOR.iterdir() if p.suffix == ".py")
    with ThreadPoolExecutor(5) as pool:
        return [row for rows in pool.map(one, names) for row in rows]


if __name__ == "__main__":
    if len(sys.argv) > 1:
        trace(sys.argv[1])
    else:
        rows = build()
        lookup.CATALOG.write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n",
                                  encoding="utf-8")
        for kind in ("offline", "api", "owner"):
            print(kind, sum(r["access"] == kind for r in rows))
