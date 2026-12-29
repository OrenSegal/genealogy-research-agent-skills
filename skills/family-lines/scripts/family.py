#!/usr/bin/env python3
"""Keep a family tree honest: one tree.json, checked by a program instead of by eye.

  family.py init FOLDER              start a project: tree.json and the log files, with headers
  family.py brief FOLDER             start of a session: where the project stands, on one screen
  family.py brief FOLDER WORD...     what the logs already say about a name, a place or a site
  family.py check tree.json          errors, impossible dates, what is proven, the weakest links
  family.py share tree.json OUT      copy without living people. OUT ends in .json or .ged
  family.py log FOLDER ...           add one search to the log. "log --help" for the fields

"check" exits 1 when there is an error. "share" writes nothing if a living person's name would
leak. The shape of tree.json is in references/ledger.md. Python 3.10+, no packages, no network.
"""
import argparse
import collections
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

KINDS = ("birth", "adoptive", "step", "guardian")
GRADES = ("A", "B", "Bf", "C", "D", "disproved")
STATUS = ("dead", "living", "unknown")
MARKS = {"d": "documented", "f": "told by family", "g": "guess"}
SEEN = {"image": "the original or its scan was read by eye",
        "index": "an index, a transcript or a printed book was read, not the record",
        "told": "a relative said it", "compiled": "an online tree or a family history"}
RECORDS = ("image", "index")
LIVING_YEARS = 110

FILES = {
    ".gitignore": ".env\n.cache/\nclosed-sites.json\n",
    "searches.md": "| Place | Site A | Site B |\n|---|---|---|\n",
    "doubts.md": "| # | The question | Version A (and its source) | Version B | Stronger, and why | Settles it |\n"
                 "|---|---|---|---|---|---|\n",
    "docs/sources.md": "| Site and URL | What it has for this family | Access | How to search it well | Entries |\n"
                       "|---|---|---|---|---|\n\n"
                       "| Person | Documented | Missing | Real negative | Worth repeating, and how |\n"
                       "|---|---|---|---|---|\n",
    "docs/lanes.md": "| Site or shared file | Claimed by | Since |\n|---|---|---|\n",
    "docs/results.md": "", "docs/rejected.md": "", "docs/ask-owner.md": "", "docs/friction.md": "",
    "docs/method.md": "Rulings by the owner, each with its date.\n",
}


def span(text):
    """Earliest and latest day a date can mean, or None. A year inside other text counts as that year."""
    text = str(text or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d\d)(?:-(\d\d))?", text)
    try:
        if m and m[3]:
            day = dt.date(int(m[1]), int(m[2]), int(m[3]))
            return day, day
        if m:
            first = dt.date(int(m[1]), int(m[2]), 1)
            return first, (first + dt.timedelta(days=31)).replace(day=1) - dt.timedelta(days=1)
    except ValueError:
        return None
    years = [int(y) for y in re.findall(r"(?<!\d)(1[0-9]{3}|20\d\d)(?!\d)", text)]
    if not years:
        return None
    slack = 0 if re.fullmatch(r"\d{4}", text) else 2 if len(years) == 1 else 0
    return dt.date(min(years) - slack, 1, 1), dt.date(max(years) + slack, 12, 31)


def when(person, *types):
    for fact in person.get("facts", []):
        if fact.get("type") in types and span(fact.get("date")):
            return span(fact["date"])
    return None


def maybe_living(person):
    """True unless the tree shows that the person is dead."""
    if person.get("status") == "living":
        return True
    if any(f.get("type") in ("death", "burial") for f in person.get("facts", [])):
        return False
    born = when(person, "birth", "baptism")
    return not (born and born[1].year < dt.date.today().year - LIVING_YEARS)


def years(a, b):
    return (b - a).days / 365.25


def structure(tree):
    """Errors that make the file unsafe to use."""
    out, people, sources = [], tree.get("people", []), tree.get("sources", {})
    ids = [p.get("id") for p in people]
    out += [f"two people with the id {i}" for i, n in collections.Counter(ids).items() if n > 1]
    if tree.get("subject") not in ids:
        out.append("subject: not the id of a person")
    for i, s in sources.items():
        if s.get("seen") not in SEEN:
            out.append(f"source {i}: seen must be one of {', '.join(SEEN)}")
        if not (s.get("link") or s.get("held_by")):
            out.append(f"source {i}: no link and nobody who holds it")
    for p in people:
        who = f"{p.get('id')} {p.get('name', '')}"
        if p.get("status") not in STATUS:
            out.append(f"{who}: status must be one of {', '.join(STATUS)}")
        if p.get("status") == "dead" and maybe_living(p):
            out.append(f"{who}: marked dead, but no death, no burial and no birth over {LIVING_YEARS} years ago")
        for f in p.get("facts", []):
            name, src = f"{who}, {f.get('type')}", sources.get(f.get("source"))
            if f.get("mark") not in MARKS:
                out.append(f"{name}: mark must be d, f or g")
            elif f["mark"] != "g" and not src:
                out.append(f"{name}: no source with the id {f.get('source')}")
            elif f["mark"] == "d" and src.get("seen") not in RECORDS:
                out.append(f"{name}: marked documented, but the source is not a record ({src.get('seen')})")
    for x in tree.get("links", []):
        name = f"link {x.get('child')} to {x.get('parent')}"
        seen = {sources[s].get("seen") for s in x.get("sources", []) if s in sources}
        if x.get("child") not in ids or x.get("parent") not in ids:
            out.append(f"{name}: no such person")
        if x.get("kind", "birth") not in KINDS:
            out.append(f"{name}: kind must be one of {', '.join(KINDS)}")
        if x.get("grade") not in GRADES:
            out.append(f"{name}: grade must be one of {', '.join(GRADES)}")
        if not x.get("why"):
            out.append(f"{name}: no reason written")
        out += [f"{name}: no source with the id {s}" for s in x.get("sources", []) if s not in sources]
        if x.get("grade") == "A" and "image" not in seen:
            out.append(f"{name}: grade A, but no source was read as an image")
        if x.get("grade") == "B" and not seen & set(RECORDS):
            out.append(f"{name}: grade B, but no source is a record. A relative's word is Bf, an online tree is D")
        if x.get("grade") in ("Bf", "C", "D") and not x.get("settles"):
            out.append(f"{name}: grade {x['grade']}, but nothing says what would settle it")
    live = [(x.get("child"), x.get("parent")) for x in tree.get("links", []) if x.get("grade") != "disproved"]
    out += [f"link {c} to {p}: written twice" for (c, p), n in collections.Counter(live).items() if n > 1]
    count = collections.Counter(x.get("child") for x in tree.get("links", [])
                                if x.get("grade") != "disproved" and x.get("kind", "birth") == "birth")
    out += [f"{c}: {n} birth parents. Mark the wrong one disproved" for c, n in count.items() if n > 2]
    above = collections.defaultdict(list)
    for c, p in live:
        above[c].append(p)
    done = set()

    def loop(i, path):
        if i in path:
            out.append("a person is their own ancestor: " + " > ".join(map(str, path[path.index(i):] + [i])))
        elif i not in done:
            for p in above.get(i, []):
                loop(p, path + [i])
            done.add(i)

    for i in ids:
        loop(i, [])
    return out


def dates(tree):
    """Sequences to look into. A date alone never disproves a link."""
    out, by = [], {p["id"]: p for p in tree["people"]}
    kids = collections.defaultdict(list)
    for p in by.values():
        born, died = when(p, "birth", "baptism"), when(p, "death", "burial")
        if born and died and died[1] < born[0]:
            out.append(f"{p['name']}: died before birth")
        if born and died and years(born[1], died[0]) > 110:
            out.append(f"{p['name']}: lived more than 110 years")
    for x in tree["links"]:
        if x["grade"] == "disproved" or x.get("kind", "birth") != "birth":
            continue
        child, parent = by[x["child"]], by[x["parent"]]
        pair, born = f"{child['name']}, child of {parent['name']}", when(child, "birth", "baptism")
        if not born:
            continue
        kids[parent["id"]].append((child["name"], born))
        own, died = when(parent, "birth", "baptism"), when(parent, "death", "burial")
        limit = {"f": 52, "m": 85}.get(parent.get("sex"), 85)
        if own and years(own[0], born[1]) < 13:
            out.append(f"{pair}: the parent was under 13")
        if own and years(own[1], born[0]) > limit:
            out.append(f"{pair}: the parent was over {limit}")
        if died and years(died[1], born[0]) > (0.01 if parent.get("sex") == "f" else 1):
            out.append(f"{pair}: born after the parent died")
    for i, rows in kids.items():
        rows = sorted((r for r in rows if r[1][0] == r[1][1]), key=lambda r: r[1])
        for (a, one), (b, two) in zip(rows, rows[1:]):
            if by[i].get("sex") == "f" and 2 < (two[0] - one[0]).days < 270:
                out.append(f"{a} and {b}: same mother, less than nine months apart")
    return out


def proven(tree):
    """Walk up from the subject. Returns generation, and whether every link below is A or B."""
    links = collections.defaultdict(list)
    for x in tree["links"]:
        if x["grade"] != "disproved" and x.get("kind", "birth") == "birth":
            links[x["child"]].append(x)
    level, holds, queue = {tree["subject"]: 0}, {tree["subject"]: True}, collections.deque([tree["subject"]])
    while queue:  # a person reached twice is proven if one of the ways is
        i = queue.popleft()
        for x in links[i]:
            p, ok = x["parent"], holds[i] and x["grade"] in ("A", "B")
            if p not in level or (ok and not holds[p]):
                level.setdefault(p, level[i] + 1)
                holds[p] = ok
                queue.append(p)

    def above(i, seen):
        for x in links[i]:
            if x["parent"] not in seen:
                seen.add(x["parent"])
                above(x["parent"], seen)
        return seen

    weak = [(len(above(x["parent"], {x["parent"]})), level[i], x) for i in level for x in links[i]
            if x["grade"] not in ("A", "B")]
    return level, holds, sorted(weak, key=lambda w: (-w[0], w[1]))


def check(path):
    tree = json.loads(Path(path).read_text(encoding="utf-8"))
    errors = structure(tree)
    for e in errors:
        print("ERROR", e)
    if errors:
        print(f"\n{len(errors)} errors. The tree was not graded.")
        return 1
    flags, by = dates(tree), {p["id"]: p["name"] for p in tree["people"]}
    for f in flags:
        print("LOOK ", f)
    level, holds, weak = proven(tree)
    print(f"\n{len(by)} people, {len(level) - 1} ancestors of {by[tree['subject']]}. "
          f"Proven: {sum(holds.values()) - 1}. That means every link below them is A or B.\n")
    for g in range(1, max(level.values()) + 1):
        row = [i for i in level if level[i] == g]
        print(f"  generation {g}: {sum(holds[i] for i in row)} proven of {len(row)} named")
    if weak:
        print("\nWeakest links first, by how many people rest on each:")
        for n, _, x in weak[:10]:
            print(f"  {n:>3}  {x['grade']:<2} {by[x['child']]} to {by[x['parent']]}. Settles it: {x['settles']}")
    maybe = sum(maybe_living(p) for p in tree["people"])
    print(f"\nLiving, or may be: {maybe}. No date conflicts." if not flags else
          f"\nLiving, or may be: {maybe}. {len(flags)} date conflicts to look into.")
    return 0


def words(text):
    return {w for w in re.findall(r"\w+", str(text).casefold()) if len(w) > 1}


def public(tree):
    """Copy approved fields only. A living person keeps a place in the tree and nothing else."""
    living = {p["id"] for p in tree["people"] if maybe_living(p)}
    people = [{"id": p["id"], "name": "Living", "living": True} if p["id"] in living else
              {"id": p["id"], "name": p["name"], "surname": p.get("surname"), "sex": p.get("sex"),
               "facts": [{k: f[k] for k in ("type", "date", "place", "mark") if f.get(k)}
                         for f in p.get("facts", [])]} for p in tree["people"]]
    links = [{"child": x["child"], "parent": x["parent"], "kind": x.get("kind", "birth"), "grade": x["grade"]}
             for x in tree["links"] if x["grade"] != "disproved"]
    return living, {"subject": tree["subject"], "people": people, "links": links}


def gedcom(tree):
    months = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
    tags = {"birth": "BIRT", "baptism": "BAPM", "death": "DEAT", "burial": "BURI", "immigration": "IMMI",
            "naturalisation": "NATU", "census": "CENS"}
    clean = lambda s: " ".join(str(s).split()).replace("@", "@@")

    def date(text):
        m = re.fullmatch(r"(\d{4})(?:-(\d\d))?(?:-(\d\d))?", str(text))
        about = re.fullmatch(r"(?:about|abt|circa|ca|c)\.? ?(\d{4})", str(text), re.I)
        if not m:
            return f"ABT {about[1]}" if about else f"({clean(text)})"
        return " ".join(filter(None, [m[3] and str(int(m[3])), m[2] and months[int(m[2]) - 1], m[1]]))

    out = ["0 HEAD", "1 SOUR family-lines", "1 GEDC", "2 VERS 5.5.1", "2 FORM LINEAGE-LINKED", "1 CHAR UTF-8",
           "1 SUBM @U1@", "0 @U1@ SUBM", "1 NAME Not stated"]
    ref = {p["id"]: f"@I{n}@" for n, p in enumerate(tree["people"], 1)}
    sex = {p["id"]: p.get("sex") for p in tree["people"]}
    families = collections.defaultdict(list)
    for p in tree["people"]:
        parents = tuple(sorted({x["parent"] for x in tree["links"] if x["child"] == p["id"] and x["kind"] == "birth"}))
        if parents:
            families[parents].append(p["id"])
    fam = {parents: f"@F{n}@" for n, parents in enumerate(families, 1)}
    for p in tree["people"]:
        name, last = clean(p["name"]), clean(p.get("surname") or "")
        out += [f"0 {ref[p['id']]} INDI", f"1 NAME {name.replace(last, f'/{last}/') if last else name}"]
        out += [f"1 SEX {p['sex'].upper()}"] if p.get("sex") else []
        for f in p.get("facts", []):
            tag = tags.get(f["type"])
            out += [f"1 {tag}"] if tag else ["1 EVEN", f"2 TYPE {clean(f['type'])}"]
            out += [f"2 DATE {date(f['date'])}"] if f.get("date") else []
            out += [f"2 PLAC {clean(f['place'])}"] if f.get("place") else []
            out += [f"2 NOTE {MARKS[f['mark']]}"]
        for parents, children in families.items():
            out += [f"1 FAMC {fam[parents]}"] if p["id"] in children else []
            out += [f"1 FAMS {fam[parents]}"] if p["id"] in parents else []
    for parents, children in families.items():
        out.append(f"0 {fam[parents]} FAM")
        roles = ["WIFE" if sex[i] == "f" else "HUSB" for i in parents]
        if len(roles) == 2 and roles[0] == roles[1]:
            roles = ["HUSB", "WIFE"]
        out += [f"1 {r} {ref[i]}" for r, i in zip(roles, parents)] + [f"1 CHIL {ref[i]}" for i in children]
    return "\n".join(out + ["0 TRLR", ""])


def share(path, target):
    tree, target = json.loads(Path(path).read_text(encoding="utf-8")), Path(target)
    if structure(tree):
        print("The tree has errors. Run check first. Nothing was written.")
        return 1
    if target.suffix not in (".json", ".ged"):
        print("OUT must end in .json or .ged")
        return 2
    living, out = public(tree)
    # A living person's first name can hide in a place or a date note. A word they share with
    # someone who died, such as the surname, is not a leak.
    dead = set().union(*(words(p["name"]) for p in tree["people"] if p["id"] not in living), set())
    private = set().union(*(words(p["name"]) for p in tree["people"] if p["id"] in living), {"living"}) - dead - {"living"}
    full = [p["name"].casefold() for p in tree["people"] if p["id"] in living and " " in p["name"]]
    leaks = [f"{p['name']}, {f['type']}: {w}" for p in out["people"] for f in p.get("facts", [])
             for text in [" ".join(str(f.get(k, "")) for k in ("type", "date", "place"))]
             for w in sorted(private & words(text)) + [n for n in full if n in text.casefold()]]
    if leaks:
        print("A living person's name is in the shared copy. Nothing was written.")
        print("\n".join(leaks))
        return 1
    text = gedcom(out) if target.suffix == ".ged" else json.dumps(out, ensure_ascii=False, indent=1) + "\n"
    target.write_text(text, encoding="utf-8")
    print(f"{target}: {len(tree['people'])} people, {len(living)} shown only as Living. "
          "Names inside photos and file names are not checked.")
    return 0


def init(folder):
    folder = Path(folder)
    files = {**FILES, "tree.json": json.dumps(
        {"subject": "P1", "sources": {}, "people": [{"id": "P1", "name": "", "status": "living", "facts": []}],
         "links": []}, indent=1) + "\n"}
    for name, text in files.items():
        path = folder / name
        if path.exists():
            print("kept   ", path)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print("created", path)
    return 0


def rows(path):
    """The filled rows of the tables in a file, without their headers."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return [x for i, x in enumerate(lines) if x.startswith("|") and x.strip("|- :\t")
            and not (i + 1 < len(lines) and re.fullmatch(r"[|\-: ]+", lines[i + 1]))]


def cut(text, n=200):
    return text if len(text) <= n else text[:n] + "..."


def logs(folder):
    return [folder / "docs/results.md", *sorted((folder / "docs/inbox").glob("*.md"))]


def entries(path):
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    return [e.strip() for e in re.split(r"^(?=### )", text, flags=re.M) if e.startswith("### ")]


def brief(folder, wanted):
    folder = Path(folder)
    if wanted:
        fits = lambda text: all(w.casefold() in text.casefold() for w in wanted)
        found = [(p, e) for p in logs(folder) for e in entries(p) if fits(e)]
        for p, e in found[-8:]:
            print(f"{p.relative_to(folder)}\n{cut(e, 1200)}\n")
        lines = [(n, x) for n in ("searches.md", "doubts.md", "docs/sources.md", "docs/rejected.md", "docs/ask-owner.md")
                 if (folder / n).exists() for x in (folder / n).read_text(encoding="utf-8").splitlines() if fits(x)]
        for n, x in lines[:20]:
            print(f"{n}: {cut(x, 400)}")
        print(f"\nShown: {min(len(found), 8)} of {len(found)} log entries (the newest), {min(len(lines), 20)} of "
              f"{len(lines)} other lines. Try the other spellings too.")
        return 0
    tree = json.loads((folder / "tree.json").read_text(encoding="utf-8"))
    errors = structure(tree)
    if errors:
        print(f"{len(errors)} errors in tree.json. Run family.py check first.\n")
    else:
        by, (level, holds, weak) = {p["id"]: p["name"] for p in tree["people"]}, proven(tree)
        print(f"{len(by)} people. Proven ancestors: {sum(holds.values()) - 1} of {len(level) - 1}.")
        for n, _, x in weak[:5]:
            print(f"  {x['grade']:<2} {by[x['child']]} to {by[x['parent']]}, {n} rest on it. Settles it: {cut(x['settles'])}")
        if weak:
            print("Do not climb above a C or D.")
    done = [e for p in logs(folder) for e in entries(p)]
    print(f"\nLog: {len(done)} entries. The last:")
    for e in done[-3:]:
        status = re.search(r"^- Status: (.+)$", e, re.M)
        print(f"  {cut(e.splitlines()[0][4:])}{f' [{status[1]}]' if status else ''}")
    for title, path in (("Open doubts", "doubts.md"), ("Claimed now", "docs/lanes.md")):
        found = rows(folder / path)
        print(f"\n{title}: {len(found)}")
        for x in found[:5]:
            print("  " + cut(x))
    read = lambda name, empty: json.loads((folder / name).read_text(encoding="utf-8")) if (folder / name).exists() else empty
    shut = read(os.environ.get("GENEALOGY_CLOSED_SITES", "closed-sites.json"), {})
    print(f"\nClosed sites: {', '.join(shut) or 'none'}")
    print(f"Words waiting for a reader: {sum('reading' not in r for r in read('docs/readings.json', []))}")
    method = folder / "docs/method.md"
    if method.exists():
        text = method.read_text(encoding="utf-8").strip()
        print(f"\nThe owner's rulings (docs/method.md):\n{text[:2000]}")
        if len(text) > 2000:
            print(f"[{len(text) - 2000} more characters. Read the rest of the file: rulings win over the skill]")
    return 0


def log(a):
    if a.status == "read" and not a.found and not a.control:
        print('Not logged. "Not there" needs --control: a search of the same kind that did find something.\n'
              "Without one, use --status partial.")
        return 1
    path = Path(a.folder) / (a.file or "docs/results.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    n = max(map(int, re.findall(r"^### (\d+)\.", old, re.M)), default=0) + 1
    rows = [("Query", a.query), ("Read", a.read), ("Status", a.status), ("Found", a.found or "nothing"),
            ("Control", a.control or "none, so a zero proves nothing"), ("Link", a.link), ("Next", a.next)]
    with path.open("a", encoding="utf-8") as f:
        f.write(f"### {n}. {a.site}, {dt.date.today()}\n" + "".join(f"- {k}: {v}\n" for k, v in rows if v) + "\n")
    print(f"{path}: entry {n}")
    return 0


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="do", required=True)
    sub.add_parser("init").add_argument("folder")
    sub.add_parser("check").add_argument("tree")
    s = sub.add_parser("brief")
    s.add_argument("folder")
    s.add_argument("words", nargs="*")
    s = sub.add_parser("share")
    s.add_argument("tree")
    s.add_argument("out")
    s = sub.add_parser("log")
    s.add_argument("folder")
    s.add_argument("--site", required=True)
    s.add_argument("--query", required=True, help="exactly what was typed, filters included")
    s.add_argument("--read", required=True, help='how much was read: "first page, 20 of 134"')
    s.add_argument("--status", required=True, choices=["read", "partial", "blocked", "asked"])
    s.add_argument("--found", help="names as written. Leave out when nothing was found")
    s.add_argument("--control", help="the search that proves this one works, and its result")
    s.add_argument("--link")
    s.add_argument("--next")
    s.add_argument("--file", help="another log, such as docs/inbox/S1.md")
    a = p.parse_args()
    if a.do == "init":
        return init(a.folder)
    if a.do == "check":
        return check(a.tree)
    if a.do == "brief":
        return brief(a.folder, a.words)
    if a.do == "share":
        return share(a.tree, a.out)
    return log(a)


if __name__ == "__main__":
    sys.exit(main())
