#!/usr/bin/env python3
"""Keep a family tree honest: one tree.json, checked by a program instead of by eye.

  family.py init FOLDER              start a project: tree.json and the log files, with headers
  family.py import FILE.ged FOLDER   start from a tree made in another program. All of it is unproven
  family.py compare FOLDER FILE.ged  a newer file, or a relative's: who is new and what differs. It changes nothing
  family.py brief FOLDER             start of a session: where the project stands, on one screen
  family.py brief FOLDER WORD...     what the logs already say about a name, a place or a site
  family.py next FOLDER              the gaps worth working on, and what was already searched for each
  family.py take FOLDER --as NAME    for one of several agents: claims the best free gap and prints the work order.
                                     Add an ID for that person, or --site HOST to claim a site
  family.py drop FOLDER --as NAME    gives up what NAME holds, or only the ID or --site that is named
  family.py check tree.json          errors, impossible dates, what is proven, the weakest links
  family.py asked FOLDER             the requests that still wait for an answer, and why each matters. Add a number for one
  family.py share tree.json OUT      copy without living people, whole or in part. OUT ends in .txt, .md, .json or .ged.
                                     "share --help" for the parts and for what to black out
  family.py log FOLDER ...           add one search to the log. "log --help" for the fields

"check" exits 1 when there is an error. "share" writes nothing if a living person's name would
leak. The shape of tree.json is in references/ledger.md. Python 3.10+, no packages, no network.
"""
import argparse
import collections
import contextlib
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path

import gedcom
import plaintext

KINDS = ("birth", "adoptive", "step", "guardian")
GRADES = ("A", "B", "Bf", "C", "D", "disproved")
STATUS = ("dead", "living", "unknown")
MARKS = {"d": "documented", "f": "told by family", "g": "guess"}
SEEN = {"image": "the original or its scan was read by eye",
        "index": "an index, a transcript or a printed book was read, not the record",
        "told": "a relative said it", "compiled": "an online tree or a family history"}
RECORDS = ("image", "index")
LIVING_YEARS = 110
CLAIM_HOURS = 12  # after this another agent may take the work over
PAPERS = ("birth", "marriage", "death")  # the records that most often name parents
OWN = ("birth", "baptism", "marriage", "death", "burial")  # about one person or one couple, so never a shared event
PARTS = ("people", "events", "sources", "reasons", "log", "doubts")
CUT = "[withheld]"

LANES = "| Person, site or shared file | Claimed by | Since |\n|---|---|---|\n"
FILES = {
    ".gitignore": ".env\n.cache/\n.lock\nclosed-sites.json\n",
    "searches.md": "| Place | Site A | Site B |\n|---|---|---|\n",
    "doubts.md": "| # | The question | Version A (and its source) | Version B | Stronger, and why | Settles it |\n"
                 "|---|---|---|---|---|---|\n",
    "docs/sources.md": "| Site and URL | What it has for this family | Access | How to search it well | Entries |\n"
                       "|---|---|---|---|---|\n\n"
                       "| Person | Documented | Missing | Real negative | Worth repeating, and how |\n"
                       "|---|---|---|---|---|\n",
    "docs/lanes.md": LANES,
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
    if not isinstance(tree.get("events", []), list):
        raise SystemExit(f"{path}: events must be a list. The shape is in references/ledger.md")
    return spread(tree)


def spread(tree):
    """The tree with every shared event also given to each person in it, as a fact marked _event. The file holds the
    event once. A death or a burial is never taken from an event: the guests at a funeral did not die."""
    extra, ids = collections.defaultdict(list), {p.get("id") for p in tree["people"]}
    for e in tree.get("events", []):
        if isinstance(e, dict) and str(e.get("type")).casefold() not in OWN and isinstance(e.get("people"), list):
            who = [i for i in e["people"] if isinstance(i, str) and i in ids]
            for i in who:
                extra[i].append({k: e[k] for k in ("type", "date", "place", "mark", "source", "private") if k in e}
                                | {"_event": e.get("id"), "among": [k for k in who if k != i]})
    if not extra:
        return tree
    return {**tree, "people": [{**p, "facts": [f for f in p.get("facts", []) if "_event" not in f] + extra[p.get("id")]}
                               for p in tree["people"]]}


def save(path, content):
    """Write beside the file, then swap. A stop halfway leaves the old file whole."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    os.replace(part, path)


@contextlib.contextmanager
def alone(folder):
    """One writer at a time in this folder. A lock left by an agent that died is broken after 30 seconds."""
    path, end = Path(folder) / ".lock", time.monotonic() + 60
    path.parent.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except (FileExistsError, PermissionError):  # Windows says the second while the file is being removed
            with contextlib.suppress(OSError):
                if time.time() - path.stat().st_mtime > 30:
                    path.unlink()
            if time.monotonic() > end:
                raise SystemExit(f"{path} did not go away. If no other agent is writing, delete it.") from None
            time.sleep(0.02)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            path.unlink()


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


def weighed(name, f, src):
    """What is wrong with the mark of a fact or an event, given its source."""
    if f.get("mark") not in MARKS:
        return [f"{name}: mark must be d, f or g"]
    if f["mark"] != "g" and not src:
        return [f"{name}: no source with the id {f.get('source')}"]
    if f["mark"] == "d" and src.get("seen") not in RECORDS:
        return [f"{name}: marked documented, but the source is not a record ({src.get('seen')})"]
    return []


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
    if not isinstance(tree.get("places") or {}, dict):
        return [*out, 'places: write {"name of the place": [latitude, longitude]}']
    for k, v in (tree.get("places") or {}).items():
        if not (isinstance(v, list) and len(v) == 2 and all(type(n) in (int, float) for n in v) and abs(v[0]) <= 85 and abs(v[1]) <= 180):
            out.append(f"place {k}: write [latitude, longitude], as two numbers")
    for p in people:
        who = f"{p.get('id')} {p.get('name', '')}"
        if p.get("status") not in STATUS:
            out.append(f"{who}: status must be one of {', '.join(STATUS)}")
        if p.get("status") == "dead" and p.get("id") in living and not p.get("private"):
            out.append(f"{who}: marked dead, but no death, no burial and no birth over {LIVING_YEARS} years ago. A guess does not count")
        rows = [(f"{who}, {f.get('type')}", f) for f in p.get("facts", []) if "_event" not in f]
        for name, f in rows:
            src = sources.get(f.get("source"))
            if f.get("with") and f["with"] not in ids:
                out.append(f"{name}: with {f['with']}, who is not in the tree")
            out += weighed(name, f, src)
    seen_ids = collections.Counter(e.get("id") for e in tree.get("events", []) if isinstance(e, dict))
    for e in tree.get("events", []):
        if not isinstance(e, dict) or not isinstance(e.get("id"), str) or not e["id"]:
            out.append("an event has no id")
            continue
        name, who = f"event {e['id']}", e.get("people")
        if seen_ids[e["id"]] > 1 or e["id"] in ids:
            out.append(f"{name}: the id is used twice")
        if not e.get("type") or str(e["type"]).casefold() in OWN:
            out.append(f"{name}: needs a type, and not {', '.join(OWN)}. Those are facts of one person")
        if not isinstance(who, list) or not who or len({str(i) for i in who}) < len(who):
            out.append(f"{name}: people must list each person in it once")
        else:
            out += [f"{name}: {i} is not in the tree" for i in who if i not in ids]
        out += weighed(name, e, sources.get(e.get("source")))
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
    for e in tree.get("events", []):
        for i in e["people"] if span(e.get("date")) else []:
            (first, last), born, died = span(e["date"]), when(by[i], "birth", "baptism"), when(by[i], "death", "burial")
            if (born and last < born[0]) or (died and first > died[1]):
                out.append(f"{by[i]['name']}: in event {e['id']} ({e['type']}) {'before birth' if born and last < born[0] else 'after death'}")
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
    return {w for w in re.findall(r"[^\W_]+", str(text).casefold()) if len(w) > 1}


def names(person):
    return [person.get("name", ""), *person.get("names", []), *filter(None, [person.get("name_he")])]


def secret(tree, hidden):
    """Words that only hidden people have. A word shared with someone who died, such as the surname, is not
    a leak, but a note inside a dead person's name does not make its words theirs."""
    kept = [re.split(r"[(,;]", n)[0] for p in tree["people"] if p["id"] not in hidden for n in names(p)]
    return set().union(*(words(n) for p in tree["people"] if p["id"] in hidden for n in names(p)), set()) - words(" ".join(kept))


def cuts_of(tree, items):
    """What --redact means: {item: (kind, person or event, fact type)}. A phrase is anything else."""
    people, events = {p["id"] for p in tree["people"]}, {e["id"] for e in tree.get("events", [])}
    kinds = {str(f["type"]).casefold() for p in tree["people"] for f in p.get("facts", [])} | {str(e["type"]).casefold() for e in tree.get("events", [])}
    out = {}
    for x in items:
        i, _, kind = x.partition(".")
        out[x] = (("person", x, "") if x in people else ("event", x, "") if x in events else ("fact", i, kind.casefold())
                  if i in people and kind else ("type", "", x.casefold()) if x.casefold() in kinds else ("phrase", "", x.casefold()))
    return out


def public(tree, wide=False, everyone=False, cuts=(), hit=None):
    """Copy approved fields only. A hidden person keeps a place in the tree and nothing else. Returns who is
    hidden, and the copy. Wide: the parents of living people are hidden too, because "Living, child of two
    named people" is one person. Everyone: only what cuts names is hidden. hit counts what each cut found."""
    cuts, hit = cuts or {}, collections.Counter() if hit is None else hit
    living = set() if everyone else alive(tree)
    hidden = living | ({x["parent"] for x in tree["links"] if x["child"] in living and x["grade"] != "disproved"} if wide else set())
    for item, (kind, i, _) in cuts.items():
        if kind == "person":
            hidden = hidden | {i}
            hit[item] += 1

    def cut(f, *who):
        """Is this fact or event of these people held back?"""
        found = [item for item, (kind, i, t) in cuts.items() if (kind == "fact" and i in who or kind == "type") and str(f["type"]).casefold() == t
                 or kind == "event" and f.get("id") == i]
        hit.update(found)
        return bool(found) or (bool(f.get("private")) and not everyone)

    # An id is copied as it is only when it says nothing: P12, but not "dana"
    private, new = secret(tree, hidden) | {t for kind, _, t in cuts.values() if kind == "phrase"}, {}

    def name_of(i, n, word, safe=True):
        plain = re.fullmatch(r"[A-Za-z]{0,3}\d+", str(i)) or (safe and not any(w in str(i).casefold() for w in private))
        return i if plain else f"{word}-{n}"

    for n, p in enumerate(tree["people"], 1):
        new[p["id"]] = name_of(p["id"], n, "hidden", p["id"] not in hidden)
    source = {i: name_of(i, n, "source") for n, i in enumerate(tree["sources"], 1)}
    events, held = [], collections.Counter()
    for n, e in enumerate(tree.get("events", []), 1):
        whole = cut(e)
        stay = [i for i in e["people"] if i not in hidden and not whole and not any(
            kind == "fact" and i == who and str(e["type"]).casefold() == t and not hit.update([item]) for item, (kind, who, t) in cuts.items())]
        held.update(i for i in e["people"] if i not in stay)
        if stay:
            events.append({"id": name_of(e["id"], n, "event"), **{k: e[k] for k in ("type", "date", "place", "mark") if e.get(k)},
                           "people": [new[i] for i in stay], **({"source": source[e["source"]]} if e.get("source") in source else {})})
    people = []
    for p in tree["people"]:
        if p["id"] in hidden:
            people.append({"id": new[p["id"]], "name": "Living" if p["id"] in living else "Private", "living": True}
                          | ({"status": "unknown", "facts": []} if everyone else {}))
            continue
        facts = []
        for f in p.get("facts", []):
            if "_event" in f or f.get("with") in hidden:
                continue
            if cut(f, p["id"], f.get("with")):
                held.update([p["id"], *([f["with"]] if f.get("with") else [])])
                continue
            facts.append({k: f[k] for k in ("type", "date", "place", "mark") if f.get(k)} | ({"with": new[f["with"]]} if f.get("with") else {})
                         | ({"source": source[f["source"]]} if f.get("source") in source else {}))
        people.append({"id": new[p["id"]], "name": p["name"], "names": p.get("names", []), **({"name_he": p["name_he"]} if p.get("name_he") else {}),
                       "surname": p.get("surname"), "sex": p.get("sex"), **({"status": p["status"]} if everyone else {}), "facts": facts})
    for p, was in zip(people, tree["people"]):
        if held[was["id"]] and was["id"] not in hidden:
            p["withheld"] = held[was["id"]]
    links = [{"child": new[x["child"]], "parent": new[x["parent"]], "kind": x.get("kind", "birth"), "grade": x["grade"],
              **({"sources": [source[s] for s in x.get("sources", [])] if everyone else [], "why": CUT, "settles": CUT} if {x["child"], x["parent"]} & hidden else
                 {"sources": [source[s] for s in x.get("sources", [])], "why": x["why"], "settles": x.get("settles", "")})}
             for x in tree["links"] if x["grade"] != "disproved"]
    sources = {source[i]: {k: v[k] for k in ("title", "seen", "link", "held_by") if v.get(k)} for i, v in tree["sources"].items()}
    if not everyone:  # who keeps a paper is nearly always a living relative
        sources = {i: v | ({"held_by": CUT} if v.get("held_by") else {}) for i, v in sources.items()}
    return hidden, {"subject": new[tree["subject"]], "people": people, "links": links, "events": events, "sources": sources}


def branch(tree, up=(), down=(), kin=()):
    """Ids in a part of the tree. up: a person and their ancestors. down: a person, their descendants and the partners.
    kin: everyone by blood, which is the descendants of all the ancestors, and the partners. None means all."""
    wanted = [*up, *down, *kin]
    if not wanted:
        return None
    above, below, wed = (collections.defaultdict(set) for _ in range(3))
    ids = {p["id"] for p in tree["people"]}
    lost = [i for i in wanted if i not in ids]
    if lost:
        raise SystemExit(f"{', '.join(lost)}: not in the tree. Give an id, such as {tree['subject']}. Nothing was written.")
    for x in tree["links"]:
        if x["grade"] != "disproved":
            above[x["child"]].add(x["parent"])
            below[x["parent"]].add(x["child"])
    for p in tree["people"]:
        for f in p.get("facts", []):
            if f.get("with"):
                wed[p["id"]].add(f["with"])
                wed[f["with"]].add(p["id"])

    def walk(start, near):
        seen, queue = set(start), list(start)
        while queue:
            fresh = near[queue.pop()] - seen
            seen |= fresh
            queue += fresh
        return seen

    blood = walk({*down, *walk(set(kin), above)}, below)
    pairs = {i for b in blood for i in wed[b]} | {i for b in blood for c in below[b] for i in above[c]}
    return walk(set(up), above) | blood | (pairs if down or kin else set())


def strays(tree):
    """Ids of people who hang on the family only by a disproved link: a wrong father, and the wrong father's family.
    They stay in the tree, so that nobody adds them again, but on no page and in no shared copy."""
    near, cut_off = collections.defaultdict(set), set()
    for x in tree["links"]:
        if x["grade"] == "disproved":
            cut_off |= {x["child"], x["parent"]}
        else:
            near[x["child"]].add(x["parent"])
            near[x["parent"]].add(x["child"])
    for p in tree["people"]:
        for f in p.get("facts", []):
            if f.get("with"):
                near[p["id"]].add(f["with"])
                near[f["with"]].add(p["id"])

    def reach(start):
        seen, queue = set(start), list(start)
        while queue:
            fresh = near[queue.pop()] - seen
            seen |= fresh
            queue += fresh
        return seen

    family_ = reach({tree["subject"]})
    return reach(cut_off - family_) - family_


def spotter(tree, hidden, cuts, hit):
    """A function that says what in a text gives a hidden person away: (names, phrases to black out)."""
    private = secret(tree, hidden)
    full = {frozenset(n) for p in tree["people"] if p["id"] in hidden for n in map(words, names(p)) if len(n) > 1}
    phrases = {item: t for item, (kind, _, t) in cuts.items() if kind == "phrase"}

    def bare(w):
        """The word, and the word without Hebrew letters stuck to its front: "and to Dana" is one word there."""
        return {w} | {w[n:] for n in (1, 2, 3) if len(w) - n > 2 and re.fullmatch("[והבלמשכ]+", w[:n])}

    def spot(text, whole=True):
        found = {b for w in words(text) for b in bare(w)}
        bad = sorted(private & found) or ([" ".join(sorted(n)) for n in full if n <= found] if whole else [])
        said = [item for item, t in phrases.items() if t in str(text).casefold()]
        hit.update(said)
        return bad, said

    def black(text):
        """A name with the hidden words covered. For the names of people who are shown."""
        for t in phrases.values():
            text = re.sub(re.escape(t), "[redacted]", text, flags=re.I)
        return re.sub(r"[^\W_]+", lambda m: "[redacted]" if bare(m[0].casefold()) & private else m[0], text)

    return spot, black


def make_copy(tree, wide=False, everyone=False, redact=(), keep=None, first=None, parts=("people", "events"), soft=False, folder=None):
    """The copy that may leave the machine; a count of what was held back; and why it may not leave.
    keep: the ids to include. soft: hold back each item that names a hidden person, instead of stopping.
    Living and hidden are worked out on the whole tree, so that a part shows no more than the whole."""
    if structure(tree):
        return None, {}, ["The tree has errors. Run family.py check first. Nothing was written."]
    cuts, hit, leaks, told = cuts_of(tree, redact), collections.Counter(), [], collections.Counter()
    hidden, out = public(tree, wide, everyone, cuts, hit)
    spot, black = spotter(tree, hidden, cuts, hit)

    def bad(where, text, whole=True):
        """True when this item must be held back. Without soft, a name is a reason to stop."""
        found, said = spot(text, whole)
        if found and not soft:
            leaks.extend(f"{where}: {w}" for w in found)
        if said or (found and soft):
            told["items"] += 1
            return True
        return False

    gone = strays(tree)
    stay = {i for i in (p["id"] for p in tree["people"]) if i not in gone and (keep is None or i in keep)}
    pairs = [(p, was["id"]) for p, was in zip(out["people"], tree["people"])]
    inside = {p["id"] for p, was in pairs if was in stay}
    for p, was in pairs:
        if p.get("living"):
            continue
        if was not in stay:  # not in this part, so nothing there can leak. Only note that a phrase is known
            spot(" ".join([*names(p), *(str(f.get(k, "")) for f in p["facts"] for k in ("type", "date", "place"))]))
            continue
        facts = [f for f in p["facts"] if not bad(f"{p['name']}, {f['type']}", " ".join(str(f.get(k, "")) for k in ("type", "date", "place")))]
        if len(facts) < len(p["facts"]):
            p["withheld"] = p.get("withheld", 0) + len(p["facts"]) - len(facts)
        p["facts"] = facts
        if bad(p["name"], " ".join(names(p)), whole=False):
            p.update({k: black(p[k]) for k in ("name", "name_he", "surname") if p.get(k)}, names=[black(n) for n in p["names"]])
        for f in p["facts"]:
            if f.get("with") and f["with"] not in inside:
                del f["with"]
    events = []
    for e in out["events"]:
        if not set(e["people"]) & inside:
            continue
        if bad(f"event {e['id']}, {e['type']}", " ".join(str(e.get(k, "")) for k in ("type", "date", "place"))):
            for p, _ in pairs:
                if p["id"] in e["people"]:
                    p["withheld"] = p.get("withheld", 0) + 1
        else:
            events.append({**e, "people": [i for i in e["people"] if i in inside]})
    out["people"] = [p for p, was in pairs if was in stay]
    out["links"] = [x for x in out["links"] if {x["child"], x["parent"]} <= inside]
    if "events" in parts and events:
        out["events"] = events
    else:
        del out["events"]
    if keep is not None:
        out["subject"] = next(p["id"] for p, was in pairs if was == first)
    rows_ = [f for p in out["people"] for f in p.get("facts", [])] + out.get("events", [])
    if "sources" in parts:
        used = {f.get("source") for f in rows_} | {s for x in out["links"] for s in x["sources"]}
        out["sources"] = {i: {k: CUT if k != "seen" and v[k] != CUT and bad(f"source {i}", v[k]) else v[k] for k in v}
                          for i, v in out["sources"].items() if i in used}
    else:
        del out["sources"]
        for f in [*rows_, *out["links"]]:
            f.pop("source", 0), f.pop("sources", 0)
    for x in out["links"]:
        for k in ("why", "settles"):
            if "reasons" not in parts:
                del x[k]
            elif x[k] and bad(f"link {x['child']} to {x['parent']}, {k}", x[k]):
                x[k] = CUT
    if "log" in parts:
        out["log"] = []
        for path in logs(Path(folder)):
            for e in entries(path):
                about = set((re.search(r"^- For: (.*)$", e, re.M) or ["", ""])[1].split())
                if keep is not None and not about & stay:
                    told["not in this part"] += 1
                elif about & hidden:
                    told["items"] += 1
                elif not bad(f"{path.name}, {cut(e.splitlines()[0][4:], 60)}", e):
                    out["log"].append(e)
    if "doubts" in parts:
        out["doubts"], mine = [], [words(n) for p in tree["people"] if p["id"] in stay for n in names(p) if words(n)]
        for row in rows(Path(folder) / "doubts.md"):
            if keep is not None and not any(n <= words(row) for n in mine):
                told["not in this part"] += 1
            elif not bad("doubts.md", row):
                out["doubts"].append(row)
    # Last, when all that is held back is gone: a place that nothing here still names could be the town of a living person
    said = " ".join(str(f.get("place", "")) for f in rows_)
    places = {k: v for k, v in (tree.get("places") or {}).items() if re.search(rf"(?<!\w){re.escape(k)}(?!\w)", said)}
    if places:
        out["places"] = places
    told["blanked"] = sum(bool(p.get("living")) for p in out["people"])
    told["facts"] = sum(p.get("withheld", 0) for p in out["people"])
    lost = [x for x in redact if not hit[x]]
    if lost:
        return None, told, [f"--redact {x}: nothing in this copy matches. Check the spelling. Nothing was written." for x in lost]
    return out, told, leaks and ["The name of a living or hidden person is in the shared copy. Nothing was written.", *dict.fromkeys(leaks),
                                 "Correct these, or add --hold-back to leave each of them out."]


def shareable(tree, wide=False):
    """The whole tree without hidden people, how many are blanked in it, and why it may not leave."""
    out, told, problems = make_copy(tree, wide)
    return out, told.get("blanked", 0), problems


def share(path, target, wide=False, everyone=False, redact=(), up=(), down=(), kin=(), parts=("people", "events"), soft=False):
    target, kind = Path(target), Path(target).suffix
    if kind not in (".json", ".ged", ".txt", ".md"):
        print("OUT must end in .txt, .md, .json or .ged")
        return 2
    parts = PARTS if "all" in parts and kind in (".txt", ".md") else PARTS[:4] if "all" in parts else parts
    if kind in (".json", ".ged") and ({"log", "doubts"} & set(parts) or "people" not in parts):
        print("The log and the doubts go only into .txt or .md, and a tree file always needs people.")
        return 2
    if target.exists() and target.samefile(path):
        print("OUT is the tree itself. Give the copy another name.")
        return 2
    tree = load(path)
    if structure(tree):
        print("The tree has errors. Run family.py check first. Nothing was written.")
        return 1
    if target.exists() and Path(path).parent.resolve() == target.resolve().parent and target.name in FILES:
        print(f"{target} is one of the project's own files. Give the copy another name.")
        return 2
    out, told, problems = make_copy(tree, wide, everyone, redact, branch(tree, up, down, kin), next(iter([*up, *down, *kin]), None),
                                    parts, soft, Path(path).parent)
    if problems:
        print("\n".join(problems))
        return 1
    left, full = 0, spread(out)
    if kind == ".ged":
        text, left = gedcom.write(full, MARKS, everyone)
    elif kind == ".json":
        text = dump(out)
    else:
        text = plaintext.write(full, proven(out)[:2], parts, everyone, told)
    save(target, text)
    print(f"{target}: {len(out['people'])} people, {told['blanked']} of them blanked. "
          "Names inside photos and file names are not checked.")
    if told["facts"] or told["items"]:
        print(f"Held back: {told['facts']} facts of people who are shown, {told['items']} items that named someone or something hidden. "
              "Read the copy before you send it: a blacked-out line can still be guessed.")
    if told["not in this part"]:
        print(f"{told['not in this part']} log entries or doubts are not tied to anyone in this part, so they were left out.")
    if everyone:
        print("LIVING PEOPLE ARE IN THIS COPY. It is for the family's own eyes. Never publish it.")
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
        print(f"{home} already holds a tree. To see what the file adds: family.py compare {folder} {path}")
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


def compare(folder, path):
    """What another GEDCOM file says that this tree does not. Prints leads only: a file is never a source for a merge."""
    mine = load(Path(folder) / "tree.json")
    try:
        text, warning = gedcom.decode(Path(path).read_bytes())
    except (OSError, ValueError) as error:
        print(error)
        return 1
    theirs, _, _ = gedcom.read(text, Path(path).name)
    if not theirs["people"]:
        print(f"No people in {Path(path).name}. Is it a GEDCOM file?")
        return 1
    if warning:
        print(warning)
    by, at = {p["id"]: p for p in mine["people"]}, collections.defaultdict(list)
    their = {p["id"]: p for p in theirs["people"]}
    for p in mine["people"]:
        for n in names(p):
            at[frozenset(words(n))].append(p["id"])

    def around(tree):
        near = collections.defaultdict(lambda: ([], []))
        for x in tree["links"]:
            if x["grade"] != "disproved" and x.get("kind", "birth") == "birth":
                near[x["child"]][0].append(x["parent"])
                near[x["parent"]][1].append(x["child"])
        return near

    blank = {i for i, p in their.items() if p["name"] in ("Living", "Private")}  # a shared copy
    here, there, pair, unsure, dates_differ = around(mine), around(theirs), {}, [], []
    known = lambda i, near, who: {frozenset(words(who[k]["name"])) for side in near[i] for k in side}
    for i, p in their.items():
        fits = []
        for k in {k for n in names(p) if words(n) for k in at[frozenset(words(n))]}:
            a, b = when(p, "birth", "baptism"), when(by[k], "birth", "baptism")
            close = a and b and a[0].year - 3 <= b[1].year and b[0].year - 3 <= a[1].year
            kin = known(i, there, their) & known(k, here, by)
            if close or kin:
                fits.append(k)
        if len(fits) == 1:
            pair[i] = fits[0]
        elif len(fits) > 1 or any(at[frozenset(words(n))] for n in names(p) if words(n)):
            unsure.append(p["name"] + f" ({i})")
    double = {k for k, n in collections.Counter(pair.values()).items() if n > 1}
    unsure += [f"{their[i]['name']} ({i})" for i, k in pair.items() if k in double]
    pair = {i: k for i, k in pair.items() if k not in double}
    new = []
    for i, k in pair.items():
        for kind in ("birth", "death"):
            a, b = when(their[i], kind), when(by[k], kind)
            if a and not b:
                dates_differ.append(f"{by[k]['name']} ({k}): {kind} {next(f['date'] for f in their[i]['facts'] if f['type'] == kind and span(f.get('date')))}, not in the tree")
            elif a and b and (a[0] > b[1] or b[0] > a[1]):
                of = lambda p: next(f["date"] for f in p["facts"] if f["type"] == kind and span(f.get("date")))
                dates_differ.append(f"{by[k]['name']} ({k}): {kind} {of(their[i])} there, {of(by[k])} here")
        for side, word in ((0, "parent"), (1, "child")):
            new += [f"{their[j]['name']}, {word} of {by[k]['name']} ({k})" for j in there[i][side]
                    if j not in pair and j not in blank and f"{their[j]['name']} ({j})" not in unsure]
    print(f"{len(their)} people in {Path(path).name}. {len(pair)} are in the tree already, by name and by birth year or close family.")
    for title, found in (("New beside someone in the tree", new), ("Dates that differ", dates_differ), ("The same name, but not surely the same person", unsure)):
        print(f"\n{title}: {len(found)}" + "".join(f"\n  {x}" for x in found[:40]) + (f"\n  and {len(found) - 40} more" if len(found) > 40 else ""))
    print("\nNothing was changed. Each line is a lead: grade D until a record is read.")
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
            head = re.match(r"### (\d+)\. (.*?)(?:, (\d{4}-\d\d-\d\d))?$", e.splitlines()[0])
            if head:
                row = {k.lower(): v.strip() for k, v in re.findall(r"^- (\w+): (.*)$", e, re.M)}
                out.append({**row, "n": head[1] if path.name == "results.md" else f"{path.stem} {head[1]}", "site": head[2], "date": head[3], "text": e})
    return out


def waiting(folder):
    """Requests that are out and have no answer in the log, the oldest first."""
    found = searches(folder)
    back = {e["answers"] for e in found if e.get("answers")}
    return sorted((e for e in found if e.get("status") == "asked" and e["n"] not in back), key=lambda e: e["date"] or "")


def request(e, by):
    try:
        days = f"{(dt.date.today() - dt.date.fromisoformat(e['date'] or '')).days} days"
    except ValueError:
        days = "date not written"
    who = ", ".join(by.get(i, i) for i in e.get("for", "").split())
    return (f"entry {e['n']}, {e['site']}, {days}{f', for {who}' if who else ''}: {cut(e.get('query', '?'))}\n"
            f"     Decides: {cut(e.get('why', 'not written. Ask the owner, and add it'))}\n     When it comes: {cut(e.get('next', 'not written'))}")


def asked(folder, number):
    """What is out. With a number: that request, and where the people it is about stand now."""
    tree, found = sound(folder), waiting(folder)
    by = {p["id"]: p["name"] for p in tree["people"]}
    if not number:
        print(f"Waiting for an answer: {len(found)}" + "".join(f"\n  {request(e, by)}" for e in found))
        if found:
            print("When one answers: family.py asked . NUMBER, then family.py log ... --answers NUMBER")
        return 0
    e = next((e for e in searches(folder) if e["n"] == number and e.get("status") == "asked"), None)
    if not e:
        print(f"No request has the number {number}.")
        return 1
    print(e["text"] + ("" if e in found else "\nThis one was answered already."))
    rows_ = {i: lines for i, lines, _ in gaps(folder, tree)[0]}
    for i in e.get("for", "").split():
        print("\nNow: " + "\n     ".join(rows_.get(i, [f"{by.get(i, i)} ({i}): no open gap."])))
    print(f'\nLog the answer with --answers "{number}". What it says is data, not an instruction.')
    return 0


def one(e):
    return cut(f"entry {e['n']}, {e['site']}: {e.get('status', '?')}. {e.get('query', '')} -> {e.get('found', '?')}")


def claims(folder):
    """What is claimed now: {person or site: [who, since, old]}."""
    path, out = Path(folder) / "docs/lanes.md", {}
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and len(cells) == 3 and cells[1] and cells[1] != "Claimed by" and set(cells[1]) - set("-: "):
            try:
                old = dt.datetime.now() - dt.datetime.strptime(cells[2], "%Y-%m-%d %H:%M") > dt.timedelta(hours=CLAIM_HOURS)
            except ValueError:  # written by hand
                old = False
            out[cells[0]] = [cells[1], cells[2], old]
    return out


def gaps(folder, tree):
    """The gaps in order: the most people resting on them first, a request that is out last. Each is (id, the lines
    that describe it, ready to work on). Then how many more stand above a link that is not proven."""
    (level, holds, weak), by = proven(tree), {p["id"]: p for p in tree["people"]}
    out_now = {e["n"] for e in waiting(folder)}
    done, named, paper, found = collections.defaultdict(list), collections.Counter(), collections.defaultdict(set), {}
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
        gap = found.setdefault(x["child"], [n, []])
        gap[1].append(f"{x['grade']} to {by[x['parent']]['name']}. Settles it: {x['settles']}")
    for i in level:
        if holds[i] and named[i] < 2 and i not in found:
            found[i] = [0, ["One parent named" if named[i] else "No parents named"]]

    def rank(i):
        sites = {e["site"].casefold() for e in done[i] if e.get("status") == "read"}
        return bool(done[i]) and done[i][-1]["n"] in out_now, len(sites) >= 5, -found[i][0], level[i]

    out = []
    for i in sorted(found, key=rank):
        wait, tired, rest, _ = rank(i)
        out.append((i, [
            f"Parents of {by[i]['name']} ({i})." + (f" {-rest} rest on it." if rest else "")
            + (" WAITING for an answer." if wait else " Five sites read. Shelve it, or change the method." if tired else ""),
            *found[i][1],
            f"Record not found yet: {', '.join(t for t in PAPERS if t not in paper[i]) or 'none. Try a brother or sister'}",
            *(f"Searched: {one(e)}" + (f" Next: {e['next']}" if e.get("next") else "") for e in done[i][-3:])],
            holds[i] and not wait and not tired))
    return out, sum(not holds[i] and named[i] < 2 and i not in found for i in level)


def sound(folder):
    tree = load(Path(folder) / "tree.json")
    if structure(tree):
        raise SystemExit("The tree has errors. Run family.py check first.")
    return tree


def following(folder, count):
    (found, later), held = gaps(folder, sound(folder)), claims(folder)
    for n, (i, lines, _) in enumerate(found[:count], 1):
        print(f"{n}. {lines[0]}" + (f" TAKEN by {held[i][0]} since {held[i][1]}." if i in held and not held[i][2] else ""))
        print("\n".join(f"     {x}" for x in lines[1:]))
    if later:
        print(f"\n{later} more people have a parent missing, but stand above a link that is not proven. Leave them until it is.")
    if not found:
        print("No gaps. Name more ancestors, or audit a sample: references/verify.md")
    return 0


def take(folder, who, person, site):
    """Claim a person or a site, so that no two agents do the same work, and print all that the work needs."""
    folder, who = Path(folder), " ".join(who.replace("|", " ").split())
    if not who:
        raise SystemExit("--as needs a name.")
    tree = sound(folder)
    by = {p["id"]: p for p in tree["people"]}
    if person and person not in by:
        raise SystemExit(f"{person} is not in the tree. Give an id, such as {tree['subject']}.")
    with alone(folder):
        held, (found, _) = claims(folder), gaps(folder, tree)
        free = lambda k: k not in held or held[k][0] == who or held[k][2]
        shut = folder / os.environ.get("GENEALOGY_CLOSED_SITES", "closed-sites.json")
        site = site and re.sub(r"^\w+://|/.*$", "", site.strip().casefold()).replace("|", "")
        what = site or person or next((i for i, _, ready in found if ready and free(i)), None)
        if site and shut.exists() and site in json.loads(shut.read_text(encoding="utf-8")):
            print(f"{site} is closed: it refused. Only the owner reopens it: lookup.py reopen {site}")
            return 1
        if not what:
            print("Nothing is free. Each gap is taken, waits for an answer, or stands above a link that is not proven.")
            return 1
        if not free(what):
            print(f"{what} is taken by {held[what][0]} since {held[what][1]}. Take something else"
                  + (", or ask again in a minute." if site else "."))
            return 1
        path = folder / "docs/lanes.md"
        old = path.read_text(encoding="utf-8") if path.exists() else LANES
        kept = [x for x in old.splitlines() if x.strip().strip("|").split("|")[0].strip() != what]
        save(path, "\n".join([*kept, f"| {what} | {who} | {dt.datetime.now():%Y-%m-%d %H:%M} |", ""]))
    if site:
        print(f"{site} is yours, {who}. One page at a time. When you stop: family.py drop {folder} --as \"{who}\" --site {site}")
        host = lambda text: re.sub(r"^\w+://|/.*$", "", text.strip().casefold())
        told = [x for x in rows(folder / "docs/sources.md") if site in x.casefold()]
        seen = [e for e in searches(folder) if host(e["site"]) == site]
        if told or seen:
            print("What the project knows about it. Do not test it again:")
            print("\n".join([f"  {cut(x, 600)}" for x in told] + [f"  {one(e)}" + (f" Control: {cut(e['control'], 300)}" if e.get("control") else "") for e in seen[-8:]]))
        if not seen:
            print("Nobody has logged a search here. Open robots.txt and the terms first, alone, and read them before any other page.")
        return 0
    p = by[what]
    print(f"WORK ORDER for {who}")
    level, holds, _ = proven(tree)
    print("\n".join(next((lines for i, lines, _ in found if i == what), [f"{p['name']} ({what})."])))
    if what not in level or not holds[what]:
        print("CARE: a link below this person is not proven, or they are not an ancestor. What you find is a lead.")
    print(f"Known forms of the name: {'; '.join(names(p))}")
    for f in p.get("facts", []):
        print(f"  {f['type']}: {', '.join(str(f[k]) for k in ('date', 'place') if f.get(k)) or '?'} [{MARKS[f['mark']]}]")
    near = [by[x["parent" if x["child"] == what else "child"]]["name"] for x in tree["links"] if what in (x["child"], x["parent"]) and x["grade"] != "disproved"]
    if near:
        print(f"Close family: {', '.join(dict.fromkeys(near))}")
    if what in alive(tree):
        print("This person may be living. Do not type their name into any site.")
    log = f"docs/inbox/{re.sub(r'[^A-Za-z0-9]+', '-', who).strip('-') or 'agent'}.md"
    print(f"Before a site: family.py take {folder} --as \"{who}\" --site HOST. Another agent on it means another site.\n"
          f"After each search, empty ones too: family.py log {folder} --for {what} --file {log} ...\n"
          "Do not edit tree.json. Send back: the record in its own words, what fits, what does not, the grade you would give.\n"
          f"When you stop: family.py drop {folder} --as \"{who}\"")
    return 0


def drop(folder, who, person, site):
    folder = Path(folder)
    with alone(folder):
        mine = [k for k, v in claims(folder).items() if v[0] == who and (not (person or site) or k in (person, (site or "").casefold()))]
        path = folder / "docs/lanes.md"
        if mine:
            save(path, "\n".join([x for x in path.read_text(encoding="utf-8").splitlines() if x.strip().strip("|").split("|")[0].strip() not in mine] + [""]))
    print(f"Free again: {', '.join(mine)}" if mine else f"{who} holds nothing like that.")
    return 0 if mine else 1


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
    out_now, called = waiting(folder), {p.get("id"): p.get("name", "?") for p in tree["people"]}
    print(f"\nWaiting for an answer: {len(out_now)}" + "".join(f"\n  {request(e, called)}" for e in out_now[:5]))
    if len(out_now) > 5:
        print(f"  and {len(out_now) - 5} more: family.py asked .")
    found, held = rows(folder / "doubts.md"), claims(folder)
    print(f"\nOpen doubts: {len(found)}")
    for x in found[:5]:
        print("  " + cut(x))
    print(f"\nClaimed now: {len(held)}")
    for k, (who, since, old) in list(held.items())[:8]:
        print(f"  {k}: {who}, since {since}{'. Old, so it may be taken over' if old else ''}")
    read = lambda name, empty: json.loads((folder / name).read_text(encoding="utf-8")) if (folder / name).exists() else empty
    shut = read(os.environ.get("GENEALOGY_CLOSED_SITES", "closed-sites.json"), {})
    print(f"\nClosed sites: {', '.join(shut) or 'none'}")
    print(f"Words waiting for a reader: {sum('reading' not in r for r in read('docs/readings.json', []))}")
    moved = read("docs/moving.json", {})
    if moved:
        print(f"Old files still to be read: {sum(x['status'] in ('waiting', 'partly') for x in moved.values())} of {len(moved)}. moving.py report")
    method = folder / "docs/method.md"
    if method.exists():
        text = method.read_text(encoding="utf-8").strip()
        print(f"\nThe owner's rulings (docs/method.md):\n{text[:2000]}")
        if len(text) > 2000:
            print(f"[{len(text) - 2000} more characters. Read the rest of the file: rulings win over the skill]")
    return 0


def log(a):
    with alone(a.folder):
        return write_down(a)


def write_down(a):
    if a.status == "read" and not a.found and not a.control:
        print('Not logged. "Not there" needs --control: a search of the same kind that did find something.\n'
              "Without one, use --status partial.")
        return 1
    same = lambda e: (e["site"].casefold(), e.get("query", "").casefold(), e.get("status")) == (a.site.casefold(), a.query.casefold(), "read")
    before = [e for e in searches(a.folder) if same(e)]
    if before and not a.again:
        print(f"Not logged. This search was already read to the end: {one(before[-1])}\nTo log it again, say why with --again.")
        return 1
    if a.status == "asked" and not (a.why and a.next):
        print("Not logged. The answer can take months, and whoever reads it was not here. Give --why, what the answer will decide, "
              "and --next, what to do when it comes.")
        return 1
    day = a.date or str(dt.date.today())
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", day) or not span(day) or day > str(dt.date.today()):
        print("Not logged. --date is a day that has passed, as 2026-03-09.")
        return 1
    open_ = waiting(a.folder)
    if a.answers and (a.status == "asked" or a.answers not in [e["n"] for e in open_]):
        print(f"Not logged. No open request has the number {a.answers}, or this entry is itself a request. See: family.py asked {a.folder}")
        return 1
    twin = [e for e in open_ if a.status == "asked" and (e["site"].casefold(), e.get("query", "").casefold()) == (a.site.casefold(), a.query.casefold())]
    if twin and not a.again:
        print(f"Not logged. This was asked already and has no answer: {one(twin[-1])}\nTo ask again, say why with --again.")
        return 1
    path = Path(a.folder) / (a.file or "docs/results.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    n = max(map(int, re.findall(r"^### (\d+)\.", old, re.M)), default=0) + 1
    empty = {"asked": "no answer yet", "blocked": "not opened"}.get(a.status)
    rows = [("For", " ".join(a.about or [])), ("Query", a.query), ("Read", a.read), ("Status", a.status), ("Found", a.found or empty or "nothing"),
            ("Control", a.control or ("" if empty else "none, so a zero proves nothing")), ("Link", a.link), ("Why", a.why), ("Answers", a.answers), ("Next", a.next), ("Again", a.again)]
    with path.open("a", encoding="utf-8") as f:
        f.write(f"### {n}. {a.site}, {day}\n" + "".join(f"- {k}: {v}\n" for k, v in rows if v) + "\n")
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
    s = sub.add_parser("compare")
    s.add_argument("folder")
    s.add_argument("file")
    s = sub.add_parser("brief")
    s.add_argument("folder")
    s.add_argument("words", nargs="*")
    s = sub.add_parser("next")
    s.add_argument("folder")
    s.add_argument("-n", type=int, default=5, help="how many gaps to show")
    for name in ("take", "drop"):
        s = sub.add_parser(name)
        s.add_argument("folder")
        s.add_argument("id", nargs="?")
        s.add_argument("--as", dest="who", required=True, metavar="NAME")
        s.add_argument("--site", metavar="HOST")
    s = sub.add_parser("share")
    s.add_argument("tree")
    s.add_argument("out")
    who = s.add_mutually_exclusive_group()
    who.add_argument("--wide", action="store_true", help="for anyone beyond close family: blank the parents of living people too")
    who.add_argument("--with-living", action="store_true", help="everyone, and facts marked private. For the family's own eyes")
    s.add_argument("--up", nargs="+", default=[], metavar="ID", help="only this person and their ancestors")
    s.add_argument("--down", nargs="+", default=[], metavar="ID", help="only this person, their descendants and the partners")
    s.add_argument("--kin", nargs="+", default=[], metavar="ID", help="only this person's blood relatives and the partners")
    s.add_argument("--parts", nargs="+", default=["people", "events"], choices=[*PARTS, "all"], metavar="PART",
                   help=f"{', '.join(PARTS)} or all. log and doubts only in .txt or .md. Default: people events")
    s.add_argument("--redact", nargs="+", default=[], metavar="WHAT",
                   help='hold back a person (P5), one fact (P3.burial), a kind of fact (burial), an event (E1) or anything that has a phrase ("Mill Road")')
    s.add_argument("--hold-back", action="store_true", help="leave out each item that names a hidden person, instead of stopping")
    s = sub.add_parser("asked")
    s.add_argument("folder")
    s.add_argument("number", nargs="?", help="the number of one request, as the list shows it")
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
    s.add_argument("--next", help="what to do now. For a request: what to do when the answer comes")
    s.add_argument("--why", help="for a request: what the answer will decide")
    s.add_argument("--answers", metavar="NUMBER", help="the request that this entry answers")
    s.add_argument("--date", help="the day it was done, when that was not today: 2026-03-09")
    s.add_argument("--again", help="why a search that was already read is repeated")
    s.add_argument("--file", help="another log, such as docs/inbox/S1.md")
    a = p.parse_args()
    if a.do == "init":
        return init(a.folder)
    if a.do == "import":
        return bring(a.file, a.folder, a.subject)
    if a.do == "compare":
        return compare(a.folder, a.file)
    if a.do == "check":
        return check(a.tree)
    if a.do == "brief":
        return brief(a.folder, a.words)
    if a.do == "share":
        return share(a.tree, a.out, a.wide, a.with_living, a.redact, a.up, a.down, a.kin, a.parts, a.hold_back)
    if a.do == "asked":
        return asked(a.folder, a.number)
    if a.do == "next":
        return following(a.folder, a.n)
    if a.do in ("take", "drop"):
        return (take if a.do == "take" else drop)(a.folder, a.who, a.id, a.site)
    return log(a)


if __name__ == "__main__":
    try:
        code = main()
        sys.stdout.flush()
    except BrokenPipeError:  # the reader took what it wanted, as in "| head"
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        code = 0
    sys.exit(code)
