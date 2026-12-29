#!/usr/bin/env python3
"""Keep a family tree honest: one tree.json, checked by a program instead of by eye.

  family.py init FOLDER              start a project: tree.json and the log files, with headers
  family.py import FILE.ged FOLDER   start from a tree made in another program. All of it is unproven
  family.py brief FOLDER             start of a session: where the project stands, on one screen
  family.py brief FOLDER WORD...     what the logs already say about a name, a place or a site
  family.py next FOLDER              the gaps worth working on, and what was already searched for each
  family.py check tree.json          errors, impossible dates, what is proven, the weakest links
  family.py share tree.json OUT      copy without living people. OUT ends in .json or .ged.
                                     --wide blanks the parents of living people too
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

import gedcom

KINDS = ("birth", "adoptive", "step", "guardian")
GRADES = ("A", "B", "Bf", "C", "D", "disproved")
STATUS = ("dead", "living", "unknown")
MARKS = {"d": "documented", "f": "told by family", "g": "guess"}
SEEN = {"image": "the original or its scan was read by eye",
        "index": "an index, a transcript or a printed book was read, not the record",
        "told": "a relative said it", "compiled": "an online tree or a family history"}
RECORDS = ("image", "index")
LIVING_YEARS = 110
PAPERS = ("birth", "marriage", "death")  # the records that most often name parents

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


def load(path):
    """tree.json, or a plain sentence that says what is wrong with it."""
    try:
        tree = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"{path} is not there. Run this from the family's folder, or start one: family.py init FOLDER") from None
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise SystemExit(f"{path} is damaged: {e}. Fix that line, or take the last good copy.") from None
    if not (isinstance(tree, dict) and all(isinstance(tree.get(k), t) for k, t in (("people", list), ("links", list), ("sources", dict)))):
        raise SystemExit(f"{path} needs people, links and sources. The shape is in references/ledger.md")
    return tree


def save(path, content):
    """Write beside the file, then swap. A stop halfway leaves the old file whole."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    os.replace(part, path)


def dump(tree):
    return json.dumps(tree, ensure_ascii=False, indent=1) + "\n"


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
    side = re.match(r"(before|bef|by|until|after|aft|since)\b", text, re.I)
    if side and len(years) == 1:
        if side[1].lower() in ("after", "aft", "since"):
            return dt.date(years[0], 1, 1), dt.date.max
        return dt.date.min, dt.date(years[0], 12, 31)
    slack = 0 if re.fullmatch(r"\d{4}", text) else 2 if len(years) == 1 else 0
    return dt.date(min(years) - slack, 1, 1), dt.date(max(years) + slack, 12, 31)


def when(person, *types):
    for fact in person.get("facts", []):
        if fact.get("type") in types and span(fact.get("date")):
            return span(fact["date"])
    return None


def alive(tree):
    """Ids of everyone who is or may be living, or is marked private. A guess never makes a person dead."""
    by, kids, known = {p.get("id"): p for p in tree["people"]}, collections.defaultdict(list), {}
    for x in tree["links"]:
        if x.get("grade") != "disproved" and x.get("kind", "birth") == "birth":
            kids[x.get("parent")].append(x.get("child"))
    facts = lambda i, *types: [f for f in by.get(i, {}).get("facts", []) if f.get("type") in types and f.get("mark") != "g"]

    def born(i):
        """The latest year of birth that the tree allows: by their own dates, or the youngest child's less 12."""
        if i not in known:
            known[i] = None  # a loop in the tree ends here
            own = [s[1].year for f in facts(i, "birth", "baptism") if (s := span(f.get("date")))]
            below = [] if own else [y - 12 for k in kids[i] if (y := born(k))]
            known[i] = max(own or below, default=None)
        return known[i]

    limit = dt.date.today().year - LIVING_YEARS
    return {i for i, p in by.items() if p.get("status") == "living" or p.get("private")
            or not (facts(i, "death", "burial") or (born(i) or 9999) < limit)}


def years(a, b):
    return (b - a).days / 365.25


def structure(tree):
    """Errors that make the file unsafe to use."""
    out, people, sources = [], tree.get("people", []), tree.get("sources", {})
    ids, living = [p.get("id") for p in people], alive(tree)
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
        if p.get("status") == "dead" and p.get("id") in living and not p.get("private"):
            out.append(f"{who}: marked dead, but no death, no burial and no birth over {LIVING_YEARS} years ago. A guess does not count")
        for f in p.get("facts", []):
            name, src = f"{who}, {f.get('type')}", sources.get(f.get("source"))
            if f.get("with") and f["with"] not in ids:
                out.append(f"{name}: with {f['with']}, who is not in the tree")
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
        wed = when(p, "marriage")
        if born and wed and years(born[0], wed[1]) < 12:
            out.append(f"{p['name']}: married under 12")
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
    tree = load(path)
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
    maybe = len(alive(tree))
    print(f"\nLiving, or may be: {maybe}. No date conflicts." if not flags else
          f"\nLiving, or may be: {maybe}. {len(flags)} date conflicts to look into.")
    return 0


def words(text):
    return {w for w in re.findall(r"\w+", str(text).casefold()) if len(w) > 1}


def names(person):
    return [person.get("name", ""), *person.get("names", [])]


def secret(tree, hidden):
    """Words that only hidden people have. A word shared with someone who died, such as the surname, is not
    a leak, but a note inside a dead person's name does not make its words theirs."""
    kept = [re.split(r"[(,;]", n)[0] for p in tree["people"] if p["id"] not in hidden for n in names(p)]
    return set().union(*(words(n) for p in tree["people"] if p["id"] in hidden for n in names(p)), set()) - words(" ".join(kept))


def public(tree, wide=False):
    """Copy approved fields only. A hidden person keeps a place in the tree and nothing else. Returns who is
    hidden, and the copy. Wide: the parents of living people are hidden too, because "Living, child of two
    named people" is one person."""
    living = alive(tree)
    hidden = living | ({x["parent"] for x in tree["links"] if x["child"] in living and x["grade"] != "disproved"} if wide else set())
    # An id is copied as it is only when it says nothing: P12, but not "dana"
    private, new = secret(tree, hidden), {}
    for n, p in enumerate(tree["people"], 1):
        i = str(p["id"])
        plain = re.fullmatch(r"[A-Za-z]{0,3}\d+", i) or (p["id"] not in hidden and not any(w in i.casefold() for w in private))
        new[p["id"]] = p["id"] if plain else f"hidden-{n}"
    people = [{"id": new[p["id"]], "name": "Living" if p["id"] in living else "Private", "living": True} if p["id"] in hidden else
              {"id": new[p["id"]], "name": p["name"], "names": p.get("names", []), "surname": p.get("surname"), "sex": p.get("sex"),
               "facts": [{k: f[k] for k in ("type", "date", "place", "mark") if f.get(k)} | ({"with": new[f["with"]]} if f.get("with") else {})
                         for f in p.get("facts", []) if f.get("with") not in hidden]} for p in tree["people"]]
    links = [{"child": new[x["child"]], "parent": new[x["parent"]], "kind": x.get("kind", "birth"), "grade": x["grade"]}
             for x in tree["links"] if x["grade"] != "disproved"]
    return hidden, {"subject": new[tree["subject"]], "people": people, "links": links}


def shareable(tree, wide=False):
    """The copy that may leave the machine, how many people are blanked in it, and why it may not leave."""
    if structure(tree):
        return None, 0, ["The tree has errors. Run family.py check first. Nothing was written."]
    hidden, out = public(tree, wide)
    private = secret(tree, hidden)
    full = [n for p in tree["people"] if p["id"] in hidden for n in map(words, names(p)) if len(n) > 1]
    leaks = []
    for p in out["people"]:
        if p.get("living"):
            continue
        leaks += [f"{p['name']}: {w}" for w in sorted(private & words(" ".join(names(p))))]
        for f in p["facts"]:
            found = words(" ".join(str(f.get(k, "")) for k in ("type", "date", "place")))
            leaks += [f"{p['name']}, {f['type']}: {w}" for w in sorted(private & found) or [" ".join(sorted(n)) for n in full if n <= found]]
    return out, len(hidden), leaks and ["The name of a living or hidden person is in the shared copy. Nothing was written.", *leaks]


def share(path, target, wide=False):
    target = Path(target)
    if target.suffix not in (".json", ".ged"):
        print("OUT must end in .json or .ged")
        return 2
    if target.exists() and target.samefile(path):
        print("OUT is the tree itself. Give the copy another name.")
        return 2
    out, hidden, problems = shareable(load(path), wide)
    if problems:
        print("\n".join(problems))
        return 1
    text, left = gedcom.write(out, MARKS) if target.suffix == ".ged" else (dump(out), 0)
    save(target, text)
    print(f"{target}: {len(out['people'])} people, {hidden} of them blanked. "
          "Names inside photos and file names are not checked.")
    if left:
        print(f"{left} step-parent links left out: GEDCOM has no word for them.")
    return 0


def bring(path, folder, subject):
    """Import a GEDCOM file as an unproven tree. A tree that has work in it is never replaced."""
    path, home = Path(path), Path(folder) / "tree.json"
    if not path.is_file():
        print(f"{path} is not there.")
        return 1
    if home.exists() and (load(home)["links"] or any(p.get("name") for p in load(home)["people"])):
        print(f"{home} already holds a tree. Import into an empty folder, then compare the two.")
        return 1
    try:
        text, warning = gedcom.decode(path.read_bytes())
    except ValueError as error:
        print(error)
        return 1
    tree, left, skipped = gedcom.read(text, path.name)
    if not tree["people"]:
        print(f"No people in {path.name}. Is it a GEDCOM file?")
        return 1
    if subject:
        found = [p for p in tree["people"] if words(subject) <= words(p["name"])]
        if len(found) != 1:
            print(f"{len(found)} people fit \"{subject}\"." + "".join(f"\n  {p['id']} {p['name']}" for p in found[:20]))
            found = [p for p in tree["people"] if p["id"] == subject]
        if not found:
            return 1
        tree["subject"] = found[0]["id"]
    living = alive(tree)
    for p in tree["people"]:
        p["status"] = "unknown" if p["id"] in living else "dead"
    private = sum(bool(p.get("private")) for p in tree["people"])
    errors = structure(tree)
    if errors:
        print("The file has errors that a tree cannot hold. Fix them in the program it came from. Nothing was written.")
        print("\n".join(errors[:20]))
        return 1
    save(home, dump(tree))
    init(folder, quiet=True)
    if left:
        with (Path(folder) / "doubts.md").open("a", encoding="utf-8") as f:
            f.writelines(f"| {n} | A third birth parent in {path.name}: {x.replace('|', '/')} | the two in tree.json | this one | not checked "
                         "| A birth record |\n" for n, x in enumerate(left, 1))
    who = next(p["name"] for p in tree["people"] if p["id"] == tree["subject"])
    print("\n".join(filter(None, [
        f"{home}: {len(tree['people'])} people and {len(tree['links'])} links, all grade D until a record is read.", warning,
        f"{len(left)} third birth parents left out. They are in doubts.md." if left else "",
        f"The tree starts from {who}. Another person: import into an empty folder with --subject NAME, or change subject in tree.json.",
        f"{private} people are marked private in the file. They stay off every shared copy, like the living." if private else "",
        f"Not copied, but still in the file: {', '.join(f'{t} {n}' for t, n in skipped.most_common(8))}." if skipped else "", "Next: family.py check"])))
    return 0


def init(folder, quiet=False):
    folder = Path(folder)
    files = {**FILES, "tree.json": dump(
        {"subject": "P1", "sources": {}, "people": [{"id": "P1", "name": "", "status": "living", "facts": []}], "links": []})}
    done = []
    for name, text in files.items():
        path = folder / name
        done.append(f"{'kept   ' if path.exists() else 'created'} {path}")
        if not path.exists():
            save(path, text)
    if any((up / ".git").exists() for up in (folder.resolve(), *folder.resolve().parents)):
        print("This folder is inside a git repository. Make sure it is a private one before you add names.")
    if not quiet:  # last, so that a cut pipe cannot stop it halfway
        print("\n".join(done))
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


def searches(folder):
    """Every logged search as its fields, with the number and the site."""
    out = []
    for path in logs(Path(folder)):
        for e in entries(path):
            head = re.match(r"### (\d+)\. (.*?)(?:, \d{4}-\d\d-\d\d)?$", e.splitlines()[0])
            if head:
                row = {k.lower(): v.strip() for k, v in re.findall(r"^- (\w+): (.*)$", e, re.M)}
                out.append({**row, "n": head[1] if path.name == "results.md" else f"{path.stem} {head[1]}", "site": head[2]})
    return out


def one(e):
    return cut(f"entry {e['n']}, {e['site']}: {e.get('status', '?')}. {e.get('query', '')} -> {e.get('found', '?')}")


def following(folder, count):
    """Rank the gaps: the most people resting on them first, a request that is out last."""
    tree = load(Path(folder) / "tree.json")
    if structure(tree):
        print("The tree has errors. Run family.py check first.")
        return 1
    (level, holds, weak), by = proven(tree), {p["id"]: p for p in tree["people"]}
    done, named, paper, gaps = collections.defaultdict(list), collections.Counter(), collections.defaultdict(set), {}
    for e in searches(folder):
        for i in e.get("for", "").split():
            done[i].append(e)
    for x in tree["links"]:
        named[x["child"]] += x["grade"] != "disproved" and x.get("kind", "birth") == "birth"
    for p in tree["people"]:
        for f in p.get("facts", []):
            if f["mark"] == "d":
                paper[p["id"]].add(f["type"])
                paper[f.get("with")].add(f["type"])
    for n, _, x in weak:
        gap = gaps.setdefault(x["child"], [n, []])
        gap[1].append(f"{x['grade']} to {by[x['parent']]['name']}. Settles it: {x['settles']}")
    for i in level:
        if holds[i] and named[i] < 2 and i not in gaps:
            gaps[i] = [0, ["One parent named" if named[i] else "No parents named"]]

    def rank(i):
        sites = {e["site"].casefold() for e in done[i] if e.get("status") == "read"}
        return bool(done[i]) and done[i][-1].get("status") == "asked", len(sites) >= 5, -gaps[i][0], level[i]

    for n, i in enumerate(sorted(gaps, key=rank)[:count], 1):
        waiting, tired, rest, _ = rank(i)
        print(f"{n}. Parents of {by[i]['name']} ({i})." + (f" {-rest} rest on it." if rest else "")
              + (" WAITING for an answer." if waiting else " Five sites read. Shelve it, or change the method." if tired else ""))
        for line in gaps[i][1]:
            print(f"     {line}")
        print(f"     Record not found yet: {', '.join(t for t in PAPERS if t not in paper[i]) or 'none. Try a brother or sister'}")
        for e in done[i][-3:]:
            print(f"     Searched: {one(e)}" + (f" Next: {e['next']}" if e.get("next") else ""))
    later = sum(not holds[i] and named[i] < 2 and i not in gaps for i in level)
    if later:
        print(f"\n{later} more people have a parent missing, but stand above a link that is not proven. Leave them until it is.")
    if not gaps:
        print("No gaps. Name more ancestors, or audit a sample: references/verify.md")
    return 0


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
    tree = load(folder / "tree.json")
    errors = structure(tree)
    if errors:
        print(f"{len(errors)} errors in tree.json. Run family.py check first.\n")
    else:
        by, (level, holds, weak) = {p["id"]: p["name"] for p in tree["people"]}, proven(tree)
        print(f"{len(by)} people. Proven ancestors: {sum(holds.values()) - 1} of {len(level) - 1}.")
        for n, _, x in weak[:5]:
            print(f"  {x['grade']:<2} {by[x['child']]} to {by[x['parent']]}, {n} rest on it. Settles it: {cut(x['settles'])}")
        if weak:
            print("Do not climb above a C or D. What to work on, and what was tried: family.py next")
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
    same = lambda e: (e["site"].casefold(), e.get("query", "").casefold(), e.get("status")) == (a.site.casefold(), a.query.casefold(), "read")
    before = [e for e in searches(a.folder) if same(e)]
    if before and not a.again:
        print(f"Not logged. This search was already read to the end: {one(before[-1])}\nTo log it again, say why with --again.")
        return 1
    path = Path(a.folder) / (a.file or "docs/results.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    n = max(map(int, re.findall(r"^### (\d+)\.", old, re.M)), default=0) + 1
    empty = {"asked": "no answer yet", "blocked": "not opened"}.get(a.status)
    rows = [("For", " ".join(a.about or [])), ("Query", a.query), ("Read", a.read), ("Status", a.status), ("Found", a.found or empty or "nothing"),
            ("Control", a.control or ("" if empty else "none, so a zero proves nothing")), ("Link", a.link), ("Next", a.next), ("Again", a.again)]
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
    s = sub.add_parser("import")
    s.add_argument("file")
    s.add_argument("folder")
    s.add_argument("--subject", help="the person the tree starts from, by name. Otherwise the first in the file")
    s = sub.add_parser("brief")
    s.add_argument("folder")
    s.add_argument("words", nargs="*")
    s = sub.add_parser("next")
    s.add_argument("folder")
    s.add_argument("-n", type=int, default=5, help="how many gaps to show")
    s = sub.add_parser("share")
    s.add_argument("tree")
    s.add_argument("out")
    s.add_argument("--wide", action="store_true", help="for anyone beyond close family: blank the parents of living people too")
    s = sub.add_parser("log")
    s.add_argument("folder")
    s.add_argument("--for", dest="about", nargs="+", metavar="ID", help="whose parents or records this was for: P2 P3")
    s.add_argument("--site", required=True)
    s.add_argument("--query", required=True, help="exactly what was typed, filters included")
    s.add_argument("--read", required=True, help='how much was read: "first page, 20 of 134"')
    s.add_argument("--status", required=True, choices=["read", "partial", "blocked", "asked"])
    s.add_argument("--found", help="names as written. Leave out when nothing was found")
    s.add_argument("--control", help="the search that proves this one works, and its result")
    s.add_argument("--link")
    s.add_argument("--next")
    s.add_argument("--again", help="why a search that was already read is repeated")
    s.add_argument("--file", help="another log, such as docs/inbox/S1.md")
    a = p.parse_args()
    if a.do == "init":
        return init(a.folder)
    if a.do == "import":
        return bring(a.file, a.folder, a.subject)
    if a.do == "check":
        return check(a.tree)
    if a.do == "brief":
        return brief(a.folder, a.words)
    if a.do == "share":
        return share(a.tree, a.out, a.wide)
    if a.do == "next":
        return following(a.folder, a.n)
    return log(a)


if __name__ == "__main__":
    sys.exit(main())
