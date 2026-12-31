"""GEDCOM in and out: the file that Ancestry, MyHeritage, Gramps and others exchange.

family.py uses it for "import" and "share". It works on data in memory and never touches a file.
"""
import collections
import re

MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
TAGS = {"birth": "BIRT", "baptism": "BAPM", "death": "DEAT", "burial": "BURI", "immigration": "IMMI",
        "naturalisation": "NATU", "census": "CENS", "emigration": "EMIG", "home": "RESI"}
FACTS = {v: k for k, v in TAGS.items()} | {"CHR": "baptism", "CREM": "burial", "OCCU": "work"}
NEAR = {"before": "BEF", "after": "AFT", "about": "ABT"}
WORDS = {v: k for k, v in NEAR.items()} | {"EST": "about", "CAL": "about"}
PEDIGREE = {"adopted": "adoptive", "foster": "guardian", "step": "step", "sealing": None}
KNOWN = ("NAME", "SEX", "FAMC", "FAMS", "SOUR", "CHAN", "RESN", "EVEN", "RIN", "REFN", "_UID")
PEDI = {"birth": "", "adoptive": "adopted", "guardian": "foster"}


# Out

def date_out(text):
    text = " ".join(str(text).split())
    m = re.fullmatch(r"(\d{4})(?:-(\d\d))?(?:-(\d\d))?", text)
    if m and (not m[2] or 1 <= int(m[2]) <= 12):
        return " ".join(filter(None, [m[3] and str(int(m[3])), m[2] and MONTHS[int(m[2]) - 1], m[1]]))
    m = re.fullmatch(r"(about|abt|circa|ca|c|before|after)\.? ?(\d{4}(?:-\d\d){0,2})", text, re.I)
    if m:
        return f"{NEAR.get(m[1].lower(), 'ABT')} {date_out(m[2])}"
    m = re.fullmatch(r"between (\d{4}(?:-\d\d){0,2}) and (\d{4}(?:-\d\d){0,2})", text, re.I)
    return f"BET {date_out(m[1])} AND {date_out(m[2])}" if m else f"({clean(text)})"


def clean(text):
    return " ".join(str(text).split()).replace("@", "@@")


def long(level, tag, text):
    """A text that may pass the 255 letters a line can hold. No piece may end in a space or halfway through @@."""
    text, out = clean(text), []
    while len(text) > 200:
        n = next((n for n in range(200, 100, -1) if " " not in text[n - 1:n + 1] and "@" not in text[n - 1:n + 1]), 200)
        out, text = out + [text[:n]], text[n:]
    return [f"{level if not n else level + 1} {tag if not n else 'CONC'} {piece}" for n, piece in enumerate(out + [text])]


def write(tree, marks, everyone=False):
    """The shared copy as GEDCOM 5.5.1, and how many links it has no word for. marks: what d, f and g stand for.
    An event of several people is written on each of them, with the others in a note: GEDCOM has no shared event."""
    out = ["0 HEAD", "1 SOUR family-lines", "1 GEDC", "2 VERS 5.5.1", "2 FORM LINEAGE-LINKED", "1 CHAR UTF-8",
           "1 SUBM @U1@", *(["1 NOTE PRIVATE. Living people are in this file."] if everyone else []), "0 @U1@ SUBM", "1 NAME Not stated"]
    ref = {p["id"]: f"@I{n}@" for n, p in enumerate(tree["people"], 1)}
    called, cited = {p["id"]: p["name"] for p in tree["people"]}, {s: f"@S{n}@" for n, s in enumerate(tree.get("sources", {}), 1)}
    why = {(x["child"], x["parent"]): x for x in tree["links"] if x.get("why")}
    sex = {p["id"]: p.get("sex") for p in tree["people"]}
    above = collections.defaultdict(dict)
    for x in tree["links"]:
        above[x["child"], x["kind"]][x["parent"]] = 1
    families = collections.defaultdict(lambda: ({}, {}))  # a couple, or one parent: the children, the weddings
    for p in tree["people"]:
        for kind in PEDI:
            parents = tuple(sorted(above[p["id"], kind]))
            for pair in [parents] if len(parents) == 2 else [(i,) for i in parents]:
                families[pair][0].setdefault(p["id"], PEDI[kind])
        for f in p.get("facts", []):
            if f["type"] == "marriage" and f.get("with"):
                families[tuple(sorted((p["id"], f["with"])))][1][f.get("date"), f.get("place"), f["mark"], f.get("source")] = 1
    mine = collections.defaultdict(list)  # the family lines of each person
    for n, (pair, (children, _)) in enumerate(families.items(), 1):
        for i, pedigree in children.items():
            mine[i] += [f"1 FAMC @F{n}@"] + ([f"2 PEDI {pedigree}"] if pedigree else [])
            for x in filter(None, (why.get((i, k)) for k in pair)):
                mine[i] += long(2, "NOTE", f"{called[x['parent']]}: grade {x['grade']}. {x['why']}")
                mine[i] += [f"1 SOUR {cited[s]}" for s in x.get("sources", []) if s in cited]
        for i in pair:
            mine[i].append(f"1 FAMS @F{n}@")

    def event(rows, date, place, mark, source=None, among=()):
        return rows + ([f"2 DATE {date_out(date)}"] if date else []) + ([f"2 PLAC {clean(place)}"] if place else []) + [f"2 NOTE {marks[mark]}"] \
            + (long(2, "NOTE", "Together with " + ", ".join(called[i] for i in among)) if among else []) + ([f"2 SOUR {cited[source]}"] if source in cited else [])

    for p in tree["people"]:
        name, last = clean(p["name"]), clean(p.get("surname") or "")
        out += [f"0 {ref[p['id']]} INDI", f"1 NAME {name.replace(last, f'/{last}/', 1) if last else name}"]
        out += [f"1 NAME {clean(n)}" for n in [*p.get("names", []), *filter(None, [p.get("name_he")])]]
        out += [f"1 SEX {p['sex'].upper()}"] if p.get("sex") else []
        for f in p.get("facts", []):
            if not (f["type"] == "marriage" and f.get("with")):
                tag = TAGS.get(f["type"])
                out += event([f"1 {tag}"] if tag else ["1 EVEN", f"2 TYPE {clean(f['type'])}"], f.get("date"), f.get("place"), f["mark"], f.get("source"), f.get("among", ()))
        out += [f"1 NOTE Details held back: {p['withheld']}"] if p.get("withheld") else []
        out += mine[p["id"]]
    for n, (pair, (children, weddings)) in enumerate(families.items(), 1):
        out.append(f"0 @F{n}@ FAM")
        roles = ["WIFE" if sex[i] == "f" else "HUSB" for i in pair]
        if len(roles) == 2 and roles[0] == roles[1]:
            roles = ["HUSB", "WIFE"]
        out += [f"1 {r} {ref[i]}" for r, i in zip(roles, pair)] + [f"1 CHIL {ref[i]}" for i in children]
        for date, place, mark, source in weddings:
            out += event(["1 MARR"], date, place, mark, source)
    for s, i in cited.items():
        row = tree["sources"][s]
        out += [f"0 {i} SOUR", *long(1, "TITL", row.get("title") or s)]
        out += [x for k in ("link", "held_by") if row.get(k) for x in long(1, "NOTE", f"{k.replace('_', ' ').capitalize()}: {row[k]}")]
    return "\n".join(out + ["0 TRLR", ""]), sum(x["kind"] not in PEDI for x in tree["links"])


def check(text):
    """What is wrong with the form of a GEDCOM file: a line, a level, a link to nobody, or a family and a person that disagree."""
    wrong, records, here, level = [], {}, None, -1
    for line in text.lstrip("\ufeff").splitlines():
        m = re.fullmatch(r"(\d+) (@\w+@ )?(\w+)( .*)?", line)
        if not m or int(m[1]) > level + 1 or len(line) > 255:
            wrong.append(f"line: {line[:80]}")
            continue
        level = int(m[1])
        if level:
            here.append((level, m[3], (m[4] or "").strip()))
        else:
            here = records.setdefault((m[2] or m[3]).strip(), [])
    says = lambda i, *tags: {t for n, tag, t in records[i] if n == 1 and tag in tags}
    other = {"HUSB": ["FAMS"], "WIFE": ["FAMS"], "CHIL": ["FAMC"], "FAMS": ["HUSB", "WIFE"], "FAMC": ["CHIL"]}
    for i, rows in records.items():
        for _, tag, to in rows:
            if re.fullmatch(r"@\w+@", to) and to not in records:
                wrong.append(f"{i}: {tag} {to} is not in the file")
            elif tag in other and i not in says(to, *other[tag]):
                wrong.append(f"{i}: {tag} {to} is not said on the other side")
    return wrong


# In

def decode(data):
    """The text of a GEDCOM file, and a warning when its letters may be wrong."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16"), ""
    try:
        return data.decode("utf-8-sig"), ""
    except UnicodeDecodeError:
        if re.search(rb"1 CHAR ANSEL", data[:3000]):
            raise ValueError("This file uses the old ANSEL letters. Export it again as UTF-8. Nothing was written.") from None
        return data.decode("cp1252", "replace"), ("This file is not in UTF-8, so accented letters may be wrong. "
                                                  "Export it again as UTF-8 if names look broken.")


def nodes(text):
    """The records of the file. A node is a dict: tag, id, value, sub."""
    top = {"sub": []}
    path = [top]
    for line in text.splitlines():
        m = re.match(r"\s*(\d+)\s+(?:@([^@]+)@\s+)?(\w+)(?: (.*))?$", line)
        if not m:
            if len(path) > 1 and line.strip():  # a long note that a program broke over two lines
                path[-1]["value"] += "\n" + line.strip()
            continue
        level, tag, value = int(m[1]), m[3].upper(), (m[4] or "").replace("@@", "@")
        path = path[:level + 1]
        if tag in ("CONC", "CONT") and len(path) > 1:
            path[-1]["value"] += ("\n" if tag == "CONT" else "") + value
            continue
        node = {"tag": tag, "id": m[2], "value": value, "sub": []}
        path[-1]["sub"].append(node)
        path.append(node)
    return top["sub"]


def every(node, *tags):
    return [n for n in node["sub"] if n["tag"] in tags]


def value(node, tag):
    return next((n["value"].strip() for n in every(node, tag) if n["value"].strip()), "")


def date_in(text):
    """A GEDCOM date in the words that tree.json uses. What it does not know stays as written."""
    text = " ".join(text.split())
    calendar = re.match(r"@?#D(\w+(?: \w+)?)@? ?(.*)", text)
    if calendar and calendar[1].upper() != "GREGORIAN":
        return f"{calendar[2]} ({calendar[1].capitalize()} calendar)"
    text = calendar[2] if calendar else text

    def one(t):
        m = re.fullmatch(r"(?:(?:(\d{1,2}) )?([A-Z]{3}) )?(\d{4})", t.strip().upper())
        if not m or (m[2] and m[2] not in MONTHS):
            return None
        return m[3] + (f"-{MONTHS.index(m[2]) + 1:02}" if m[2] else "") + (f"-{int(m[1]):02}" if m[1] else "")

    m = re.fullmatch(r"(?:BET|FROM) (.+) (?:AND|TO) (.+)", text, re.I)
    if m and one(m[1]) and one(m[2]):
        return f"between {one(m[1])} and {one(m[2])}"
    m = re.fullmatch(r"(ABT|EST|CAL|BEF|AFT)\.? (.+)", text, re.I)
    if m and one(m[2]):
        return f"{WORDS[m[1].upper()]} {one(m[2])}"
    return one(text) or text.strip("()")


def fact(node, kind):
    """One event. The file says so, which is a family's word at best, and a guess stays a guess."""
    place = value(node, "PLAC") or (node["value"].strip() if node["tag"] == "OCCU" else "")
    row = {"type": kind, "date": date_in(value(node, "DATE")), "place": place,
           "mark": "g" if value(node, "NOTE") == "guess" else "f", "source": "S1"}
    return {k: v for k, v in row.items() if v}


def facts(node):
    out = []
    for n in node["sub"]:
        kind = FACTS.get(n["tag"]) or (value(n, "TYPE").lower() if n["tag"] == "EVEN" else "")
        f = fact(n, kind) if kind else {}
        if "date" in f or "place" in f or kind in ("death", "burial"):  # an empty event says nothing, except that a person died
            out.append(f)
    return out


def read(text, title):
    """A GEDCOM file as a tree. Nothing in it is proven: a compiled tree is a list of claims to check.
    Returns the tree, the third birth parents it could not keep, and a count of the tags that were not read."""
    records, left, skipped = nodes(text), [], collections.Counter()
    cited = {n["id"]: value(n, "TITL") for n in records if n["tag"] == "SOUR"}
    people, new, pedigree = [], {}, {}
    for n in records:
        if n["tag"] != "INDI" or not n["id"]:
            continue
        spoken = lambda t: " ".join(t.replace("/", " ").split())
        name, *others = [x["value"] for x in every(n, "NAME") if spoken(x["value"])] or [""]
        last = re.search(r"/([^/]*)/", name)
        p = {"id": f"P{len(people) + 1}", "name": spoken(name) or "Not known",
             "names": [o for o in dict.fromkeys(map(spoken, others)) if o != spoken(name)],
             "surname": last[1].strip() if last else "", "sex": value(n, "SEX")[:1].lower().strip("ux"), "status": "unknown", "facts": facts(n)}
        # The file's own "keep this private" mark, on the person or on one of their facts
        p["private"] = any(x["value"].lower() != "locked" for e in n["sub"] for x in [e, *e["sub"]] if x["tag"] == "RESN")
        skipped.update(e["tag"] for e in n["sub"] if e["tag"] not in KNOWN and e["tag"] not in FACTS)
        new[n["id"]] = p["id"]
        titles = [cited.get(s["value"].strip("@")) or s["value"] for e in n["sub"] for s in [e, *every(e, "SOUR")]
                  if s["tag"] == "SOUR" and s["value"]]
        p["cites"] = [" ".join(t.split()) for t in dict.fromkeys(titles)][:5]
        for c in every(n, "FAMC"):
            pedigree[p["id"], c["value"].strip("@")] = PEDIGREE.get(value(c, "PEDI").lower(), "birth")
        people.append({k: v for k, v in p.items() if v or k == "facts"})
    by, links, parents = {p["id"]: p for p in people}, {}, collections.Counter()
    for n in records:
        if n["tag"] != "FAM":
            continue
        pair = [new[x["value"].strip("@")] for x in every(n, "HUSB", "WIFE") if x["value"].strip("@") in new]
        for m in every(n, "MARR"):
            if pair:  # written once, on one of the two
                by[pair[0]]["facts"].append(fact(m, "marriage") | ({"with": pair[1]} if len(pair) > 1 else {}))
        for c in every(n, "CHIL"):
            child = new.get(c["value"].strip("@"))
            kind = pedigree.get((child, n["id"]), "birth")
            for parent in pair:
                if not child or not kind or (child, parent) in links:
                    continue
                names = f"{by[child]['name']} to {by[parent]['name']}"
                if child == parent or (kind == "birth" and parents[child] == 2):
                    left.append(names)
                    continue
                parents[child] += kind == "birth"
                seek = f"A record that names the parents of {by[child]['name']}"
                cites = by[child].get("cites")
                links[child, parent] = {
                    "child": child, "parent": parent, "kind": kind, "grade": "D", "why": f"Only from {title}", "sources": ["S1"],
                    "settles": seek + (f". The file cites: {'; '.join(cites)}" if cites else "")}
    sources = {"S1": {"title": title, "seen": "compiled", "link": title}}
    above, young = collections.defaultdict(list), {p["id"] for p in people} - {x["parent"] for x in links.values()}
    for x in links.values():
        above[x["child"]].append(x["parent"])

    def height(i):
        seen, todo = set(), [i]
        while todo:
            fresh = [p for p in above[todo.pop()] if p not in seen]
            seen.update(fresh)
            todo += fresh
        return len(seen)

    # Start from the person with the most ancestors: the first of the youngest generation, when two are equal
    start = max((p["id"] for p in people if p["id"] in young or not young), key=height, default="")
    return {"subject": start, "sources": sources, "people": people, "links": list(links.values())}, left, skipped
