#!/usr/bin/env python3
"""Find and run the bundled lookup scripts, with this skill's site rules enforced.

  lookup.py find WORD...            commands that match every word ("hungarian names")
  lookup.py list                    every command
  lookup.py SCRIPT COMMAND [...]    run one ("--help" after either one works)
  lookup.py sites                   sites closed for this project, and why
  lookup.py reopen HOST             reopen one. Only when the owner said so

What it enforces, whatever the bundled script does by itself:
  - only published APIs are called. For any other page it prints the address, for the owner to open
  - a 403, a 429 or a bot check closes the site for every agent that works in this folder
  - a living person's full name is never sent. Living means what tree.json in this folder shows
  - one honest user agent, https only, and at least a second between requests

If the owner has ruled that a living person may be searched, put --living-ok before SCRIPT.

Closed sites are kept in closed-sites.json in the current folder (or the file named in
GENEALOGY_CLOSED_SITES). Run it from the folder of the family project. Python 3.10+, no packages.
Exit codes: 3 = the owner has to open this page, 4 = the site is closed,
5 = the search names a living person.
"""
import builtins
import datetime as dt
import json
import os
import runpy
import sys
import tempfile
import time
import types
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import family

VENDOR = Path(__file__).resolve().parent / "vendor" / "genealogy-agent-skills"
CATALOG = Path(__file__).resolve().parent / "catalog.json"
AGENT = "family-lines-skill/1.1"
LIVING_OK = False

# Published APIs: the site, or the maker of the software it runs, documents them for programs.
# Everything else is a page for people. To add one, read its terms first.
APIS = (
    "api.digitalnz.org/", "api.europeana.eu/", "api.nb.no/", "api.openarch.nl/", "api.pdok.nl/",
    "api.wellcomecollection.org/", "api3.geo.admin.ch/", "archive.org/advancedsearch.php",
    "archive.org/metadata/", "arquivo.pt/textsearch", "catalog.hathitrust.org/api/",
    "data.riksarkivet.se/api/", "de.wikisource.org/w/api.php", "deces.matchid.io/deces/api/",
    "en.wikipedia.org/w/api.php", "en.wikisource.org/w/api.php", "gaia.inegi.org.mx/wscatgeo/",
    "geo.api.gouv.fr/", "geo.api.vlaanderen.be/", "geocoding.geo.census.gov/geocoder/",
    "informationwanted.org/api/", "jpsearch.go.jp/api/", "json.geoapi.pt/", "jsru.kb.nl/sru/",
    "kramerius5.nkp.cz/search/api/", "kulturarvsdata.se/ksamsok/", "libris.kb.se/xsearch",
    "lobid.org/", "nominatim.openstreetmap.org/search", "openlibrary.org/search.json",
    "pleiades.stoa.org/", "query.wikidata.org/sparql", "raw.githubusercontent.com/HTR-United/",
    "services.dnb.de/sru/", "servicodados.ibge.gov.br/api/", "www.data.qld.gov.au/api/",
    "www.dhi.ac.uk/api/", "www.idref.fr/Sru/",
    "www.loc.gov/", "www.thegazette.co.uk/", "www.wikidata.org/w/api.php", "zenodo.org/api/",
)


class Stop(BaseException):
    """Not an Exception, so a script that retries on errors cannot swallow it."""

    def __init__(self, code, text):
        self.code, self.text = code, text


def is_api(url):
    p = urllib.parse.urlsplit(url)
    return p.scheme == "https" and f"{p.hostname}{p.path}".startswith(APIS)


def closed_file():
    return Path(os.environ.get("GENEALOGY_CLOSED_SITES", "closed-sites.json"))


def closed():
    try:
        return json.loads(closed_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def save(sites):
    tmp = closed_file().with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(sites, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(closed_file())


def names_living(text):
    """True if the text holds the full name of someone in tree.json who is or may be alive."""
    path = Path(os.environ.get("GENEALOGY_TREE", "tree.json"))
    if not path.exists():
        return False
    try:
        tree = json.loads(path.read_text(encoding="utf-8"))
        alive = family.living(tree)
        names = {True: [], False: []}
        for p in tree["people"]:
            names[p["id"] in alive] += [family.words(n) for n in [p.get("name", ""), *p.get("names", [])]]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Stop(5, f"{path} cannot be read, so nobody can tell who is living. Nothing was sent. Run family.py check.")
    typed = family.words(text)
    return any(len(n) > 1 and n <= typed and n not in names[False] for n in names[True])


def check(url, data=None):
    """Stop unless this address is a published API on a site that is still open."""
    host = urllib.parse.urlsplit(url).hostname
    if not is_api(url):
        raise Stop(3, f"For the owner to open in their own browser, not a tool:\n  {url}")
    row = closed().get(host)
    if row and dt.date.today().isoformat() < row.get("until", "9999"):
        raise Stop(4, f"{host} is closed since {row['since']}: {row['why']}. For the owner to open:\n  {url}")
    sent = url + " " + (data.decode("utf-8", "replace") if isinstance(data, bytes) else str(data or ""))
    if not LIVING_OK and names_living(urllib.parse.unquote_plus(sent)):
        raise Stop(5, "This search holds the full name of a person who is or may be living. Nothing was sent.\n"
                      "With the owner's ruling in docs/method.md, run it again with --living-ok before the script name.")


def close(url, error):
    """Record a refusal. Too many requests: until tomorrow. A block: until the owner reopens it."""
    challenge = (error.headers or {}).get("cf-mitigated")
    if error.code not in (403, 429) and not challenge:
        return
    host, today = urllib.parse.urlsplit(url).hostname, dt.date.today()
    row = {"since": today.isoformat(), "why": f"HTTP {error.code}" + (" bot check" if challenge else "")}
    if error.code == 429 and not challenge:
        row["until"] = (today + dt.timedelta(days=1)).isoformat()
    save({**closed(), host: row})
    raise Stop(4, f"{host} refused ({row['why']}). Closed for every agent in this project "
                  f"{'until ' + row['until'] if 'until' in row else 'until the owner reopens it'}.\n"
                  f"This is not a zero. For the owner to open:\n  {url}")


def windows():
    """The bundled scripts lock a file in /tmp with fcntl. Windows has neither, so stand in for both."""
    try:
        import fcntl  # noqa: F401
        return
    except ImportError:
        sys.modules["fcntl"] = types.SimpleNamespace(LOCK_EX=2, LOCK_UN=8, LOCK_NB=4, LOCK_SH=1,
                                                     flock=lambda *a: None)
    real = builtins.open

    def opened(file, *args, **kwargs):
        if isinstance(file, str) and file.startswith("/tmp/"):
            file = os.path.join(tempfile.gettempdir(), file[5:])
        return real(file, *args, **kwargs)

    builtins.open = opened


def guard():
    """Put the rules under every request that urllib makes, redirects included."""
    real, last = urllib.request.OpenerDirector.open, [0.0]

    def opened(self, request, data=None, *args, **kwargs):
        if isinstance(request, str):
            request = urllib.request.Request(request, data)
            data = None
        check(request.full_url, request.data or data)
        request.add_header("User-Agent", AGENT)
        time.sleep(max(0, last[0] + 1 - time.monotonic()))
        last[0] = time.monotonic()
        try:
            return real(self, request, data, *args, **kwargs)
        except urllib.error.HTTPError as error:
            close(request.full_url, error)
            raise

    urllib.request.OpenerDirector.open = opened
    windows()


def show(rows):
    for r in rows:
        print(f"{r['script']} {r['command']}  [{r['access']}]  {r['about']}")
    print(f"\n{len(rows)} commands. [offline] no network. [api] calls a published API. "
          "[owner] prints the address for the owner to open.")


def main(argv):
    global LIVING_OK
    for stream in (sys.stdout, sys.stderr):  # a Windows console may not be UTF-8
        stream.reconfigure(encoding="utf-8")
    if argv[:1] == ["--living-ok"]:
        LIVING_OK, argv = True, argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] in ("list", "find"):
        rows = json.loads(CATALOG.read_text(encoding="utf-8"))
        words = [w.lower() for w in argv[1:]] if argv[0] == "find" else []
        rows = [r for r in rows if all(w in " ".join(r.values()).lower() for w in words)]
        show(rows)
        return 0 if rows else 1
    if argv[0] == "sites":
        for host, r in closed().items():
            print(f"{host}: {r['why']}, since {r['since']}, until {r.get('until', 'the owner reopens it')}")
        return 0
    if argv[0] == "reopen" and len(argv) == 2:
        sites = closed()
        if sites.pop(argv[1], None) is None:
            print(f"{argv[1]} is not closed")
            return 1
        save(sites)
        return 0
    script = VENDOR / f"{Path(argv[0]).stem}.py"
    if not script.is_file():
        print(f"No script named {argv[0]}. Try: lookup.py find WORD", file=sys.stderr)
        return 2
    guard()
    sys.argv = [str(script), *argv[1:]]
    try:
        runpy.run_path(str(script), run_name="__main__")
    except Stop as stop:
        print(stop.text, file=sys.stderr)
        return stop.code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
