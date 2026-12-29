#!/usr/bin/env python3
"""Search public archives that give free keys, and the open fire insurance maps of US towns.

  archives.py keys                                    which keys you have, what each opens, how to ask
  archives.py maps --state Illinois --city Springfield   US fire insurance maps (Sanborn). No key
  archives.py maps --state Illinois --sheets ID       the addresses of the sheets of one map
  archives.py nara WORDS...                           US National Archives catalogue
  archives.py govinfo WORDS... [--in SERIALSET]       reports and laws of the US Congress
  archives.py dpla WORDS...                           US libraries and museums, together
  archives.py nypl WORDS...                           New York Public Library, digital collections

Run it from the folder of the family project. Keys are read from .env there, and never printed.
Every request goes through the site rules of lookup.py: closed sites, waiting time, honest name.
What it finds is a list, not a record. Open the image. Python 3.10+, no packages.
Exit codes: 1 = nothing found, 2 = no key or no usable answer, 3, 4 and 5 = as in lookup.py.
"""
import argparse
import csv
import json
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import lookup

MAPS = "https://loc-sanborn-maps.s3.us-west-2.amazonaws.com/"
LIST = Path(".cache/sanborn.csv")
ABOUT = {
    "LOC_USER_AGENT": ("Library of Congress: newspapers, maps, photos", "by email: compdataservices@ask.loc.gov"),
    "DPLA_API_KEY": ("DPLA: US libraries and museums, together", "at once: https://pro.dp.la/developers"),
    "NARA_API_KEY": ("US National Archives catalogue", "by email: Catalog_API@nara.gov"),
    "GOVINFO_API_KEY": ("Reports and laws of the US Congress", "at once: https://api.data.gov/signup/"),
    "NYPL_API_TOKEN": ("New York Public Library: directories, maps, photos", "sign up: https://api.repo.nypl.org/sign_up"),
    "EUROPEANA_API_KEY": ("European archives, museums and newspapers",
                          "account first, then https://www.europeana.eu/en/account/api-keys"),
}


class Bad(Exception):
    pass


def keys():
    have = lookup.keys()
    for name, (what, how) in ABOUT.items():
        print(f"{'have   ' if name in have else 'missing'}  {name}: {what}" + ("" if name in have else f"\n         {how}"))
    env = lookup.env_file()
    if env.is_file():
        try:
            state = subprocess.run(["git", "check-ignore", "-q", env.name], cwd=env.parent, capture_output=True).returncode
        except FileNotFoundError:
            state = 128  # no git here
        if state == 1:
            print(f"\nWARNING: git does not ignore {env}. Add .env to .gitignore before the next commit.")
    return 0


def fetch(url, body=None):
    request = urllib.request.Request(url, json.dumps(body).encode() if body else None, {"Accept": "application/json"})
    if body:
        request.add_header("Content-Type", "application/json")
    try:
        return urllib.request.urlopen(request, timeout=60)
    except urllib.error.HTTPError as error:
        hint = " The key may be wrong." if error.code == 401 else ""
        raise Bad(f"The site answered HTTP {error.code}.{hint} This is not a zero.") from None
    except OSError as error:
        raise Bad(f"No answer: {error}. This is not a zero.") from None


def data(url, body=None):
    with fetch(url, body) as answer:
        text = answer.read()
    try:
        return json.loads(text)
    except ValueError:
        # The National Archives answers a wrong key with its own web page and "200 OK".
        raise Bad("The site sent a page, not data. A wrong key is the usual cause. This is not a zero.") from None


def show(total, rows):
    """rows: (title, date, address)"""
    for title, date, link in rows:
        title = " ".join(map(str, title)) if isinstance(title, list) else title
        print(f"{title or '(no title)'}{f' ({date})' if date else ''}\n  {link}")
    print(f"\nShown: {len(rows)} of {total}. Write that in the log." if rows else
          "Nothing found. It counts only if the same kind of search finds something you know is there.")
    return 0 if rows else 1


def nara(words, n, _):
    found = data("https://catalog.archives.gov/api/v2/records/search?" + urllib.parse.urlencode({"q": words, "limit": n}))
    try:
        hits = found["body"]["hits"]
        rows = [(h["_source"]["record"].get("title"), "", f"https://catalog.archives.gov/id/{h['_source']['record']['naId']}")
                for h in hits["hits"]]
        total = hits["total"]["value"]
    except (KeyError, TypeError):
        raise Bad("The answer has a shape this script does not know. This is not a zero.") from None
    print("This product uses the National Archives Catalog API but is not endorsed or certified by the "
          "National Archives and Records Administration.\n")
    return total, rows


def govinfo(words, n, collection):
    query = f"collection:{collection} {words}" if collection else words
    found = data("https://api.govinfo.gov/search", {"query": query, "pageSize": n, "offsetMark": "*"})
    if "results" not in found:
        raise Bad("The answer has a shape this script does not know. This is not a zero.")
    return found.get("count"), [(r.get("title"), r.get("dateIssued"), "https://www.govinfo.gov/app/details/" + "/".join(
        filter(None, (r.get("packageId"), r.get("granuleId"))))) for r in found["results"]]


def dpla(words, n, _):
    found = data("https://api.dp.la/v2/items?" + urllib.parse.urlencode({"q": words, "page_size": n}))
    if "docs" not in found:
        raise Bad("The answer has a shape this script does not know. This is not a zero.")
    rows = []
    for d in found["docs"]:
        about = d.get("sourceResource") or {}
        dates = about.get("date") or []
        first = dates[0] if isinstance(dates, list) and dates else dates
        rows.append((about.get("title"), first.get("displayDate") if isinstance(first, dict) else "", d.get("isShownAt")))
    return found.get("count"), rows


def nypl(words, n, _):
    found = data("https://api.repo.nypl.org/api/v2/items/search?" + urllib.parse.urlencode({"q": words, "per_page": n}))
    try:
        answer = found["nyplAPI"]["response"]
        total = int(answer["numResults"])
    except (KeyError, TypeError, ValueError):
        raise Bad("The answer has a shape this script does not know. This is not a zero.") from None
    items = answer.get("result") or []
    return total, [(r.get("title"), "", r.get("itemLink")) for r in (items if isinstance(items, list) else [items])]


SEARCH = {"nara": (nara, "NARA_API_KEY"), "govinfo": (govinfo, "GOVINFO_API_KEY"),
          "dpla": (dpla, "DPLA_API_KEY"), "nypl": (nypl, "NYPL_API_TOKEN")}


def sheets(state, map_id):
    """One list from the library's open storage. More than 1000 sheets in one map does not happen."""
    query = urllib.parse.urlencode({"list-type": 2, "prefix": f"maps-by-state/{state}/data/{map_id}_"})
    with fetch(f"{MAPS}?{query}") as answer:
        names = [e.text for e in ET.fromstring(answer.read()).iter() if e.tag.endswith("}Key")]
    number = lambda name: [int(x) for x in re.findall(r"\d+", name)]
    for name in sorted(names, key=number):
        print(MAPS + urllib.parse.quote(name))
    print(f"\n{len(names)} sheets. The first is usually the key to the others." if names else
          "No sheets under that state and ID. Copy both from the search.")
    return 0 if names else 1


def maps(a):
    if a.sheets:
        return sheets(a.state, a.sheets)
    if not a.city:
        raise Bad("Give --city, or --sheets with the ID of one map.")
    if not LIST.is_file():
        print("Getting the list of all maps once, about 70 MB...", file=sys.stderr)
        LIST.parent.mkdir(parents=True, exist_ok=True)
        part = LIST.with_suffix(".part")
        with fetch(MAPS + "metadata.csv") as answer, part.open("wb") as f:
            shutil.copyfileobj(answer, f)
        part.replace(LIST)
    rows = []
    with LIST.open(encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f)
        if not {"Id", "Title", "Date"} <= set(reader.fieldnames or ()):
            raise Bad(f"{LIST} is not the list this script knows. Delete it and try again.")
        for r in reader:
            state, city = r.get("State_text") or r.get("State_Region") or "", r.get("City_text") or r["Title"]
            code = re.search(r"sanborn\w+", r["Id"] or "")
            if code and a.state.lower() == state.strip().lower() and a.city.lower() in city.lower():
                rows.append((f"{r['Title']}  ID {code[0]}", r["Date"], r["Id"].replace("http://", "https://")))
    return show(len(rows), sorted(rows, key=lambda r: r[1] or "9999"))


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--living-ok", action="store_true", help="the owner has ruled that a living person may be searched")
    sub = p.add_subparsers(dest="do", required=True)
    sub.add_parser("keys")
    s = sub.add_parser("maps")
    s.add_argument("--state", required=True, help="in full, as in Illinois")
    s.add_argument("--city")
    s.add_argument("--sheets", metavar="ID")
    for name in SEARCH:
        s = sub.add_parser(name)
        s.add_argument("words", nargs="+")
        s.add_argument("-n", type=int, default=10, help="how many rows, up to 100")
        if name == "govinfo":
            s.add_argument("--in", dest="collection", choices=["SERIALSET", "STATUTE", "PLAW"])
    a = p.parse_args(argv)
    lookup.LIVING_OK = a.living_ok
    if a.do == "keys":
        return keys()
    try:
        if a.do == "maps":
            lookup.guard()
            return maps(a)
        search, key = SEARCH[a.do]
        if key not in lookup.keys():
            raise Bad(f"{key} is not in {lookup.env_file()}. The key is free, {ABOUT[key][1]}")
        lookup.guard()
        return show(*search(" ".join(a.words), max(1, min(a.n, 100)), getattr(a, "collection", None)))
    except Bad as error:
        print(error, file=sys.stderr)
        return 2
    except lookup.Stop as stop:
        print(stop.text, file=sys.stderr)
        return stop.code


if __name__ == "__main__":
    sys.exit(main())
