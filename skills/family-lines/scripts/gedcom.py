"""GEDCOM in and out: the file that Ancestry, MyHeritage, Gramps and others exchange.

family.py uses it for "import" and "share". It works on data in memory and never touches a file.
"""
import collections
import re

MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
TAGS = {"birth": "BIRT", "baptism": "BAPM", "death": "DEAT", "burial": "BURI", "immigration": "IMMI",
        "naturalisation": "NATU", "census": "CENS"}
FACTS = {v: k for k, v in TAGS.items()} | {"CHR": "baptism", "CREM": "burial", "EMIG": "emigration",
                                           "RESI": "home", "OCCU": "work"}
NEAR = {"before": "BEF", "after": "AFT", "about": "ABT"}
WORDS = {v: k for k, v in NEAR.items()} | {"EST": "about", "CAL": "about"}
PEDIGREE = {"adopted": "adoptive", "foster": "guardian", "step": "step", "sealing": None}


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


def write(tree, marks):
    """The shared copy as GEDCOM 5.5.1. marks: what d, f and g stand for."""
    out = ["0 HEAD", "1 SOUR family-lines", "1 GEDC", "2 VERS 5.5.1", "2 FORM LINEAGE-LINKED", "1 CHAR UTF-8",
           "1 SUBM @U1@", "0 @U1@ SUBM", "1 NAME Not stated"]
    ref = {p["id"]: f"@I{n}@" for n, p in enumerate(tree["people"], 1)}
    sex = {p["id"]: p.get("sex") for p in tree["people"]}
    above, families = collections.defaultdict(set), collections.defaultdict(list)
    for x in tree["links"]:
        if x["kind"] == "birth":
            above[x["child"]].add(x["parent"])
    for p in tree["people"]:
        if above[p["id"]]:
            families[tuple(sorted(above[p["id"]]))].append(p["id"])
    mine = collections.defaultdict(list)  # the family lines of each person, in the order of the families
    for n, (parents, children) in enumerate(families.items(), 1):
        for i in children:
            mine[i].append(f"1 FAMC @F{n}@")
        for i in parents:
            mine[i].append(f"1 FAMS @F{n}@")
    for p in tree["people"]:
        name, last = clean(p["name"]), clean(p.get("surname") or "")
        out += [f"0 {ref[p['id']]} INDI", f"1 NAME {name.replace(last, f'/{last}/') if last else name}"]
        out += [f"1 SEX {p['sex'].upper()}"] if p.get("sex") else []
        for f in p.get("facts", []):
            tag = TAGS.get(f["type"])
            out += [f"1 {tag}"] if tag else ["1 EVEN", f"2 TYPE {clean(f['type'])}"]
            out += [f"2 DATE {date_out(f['date'])}"] if f.get("date") else []
            out += [f"2 PLAC {clean(f['place'])}"] if f.get("place") else []
            out += [f"2 NOTE {marks[f['mark']]}"]
        out += mine[p["id"]]
    for n, (parents, children) in enumerate(families.items(), 1):
        out.append(f"0 @F{n}@ FAM")
        roles = ["WIFE" if sex[i] == "f" else "HUSB" for i in parents]
        if len(roles) == 2 and roles[0] == roles[1]:
            roles = ["HUSB", "WIFE"]
        out += [f"1 {r} {ref[i]}" for r, i in zip(roles, parents)] + [f"1 CHIL {ref[i]}" for i in children]
    return "\n".join(out + ["0 TRLR", ""])


# In

def decode(data):
    """The text of a GEDCOM file, and a warning when its letters may be wrong."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16"), ""
    try:
        return data.decode("utf-8-sig"), ""
    except UnicodeDecodeError:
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


def facts(node):
    out = []
    for n in node["sub"]:
        kind = FACTS.get(n["tag"]) or (value(n, "TYPE").lower() if n["tag"] == "EVEN" else "")
        if not kind:
            continue
        place = value(n, "PLAC") or (n["value"].strip() if n["tag"] == "OCCU" else "")
        when = value(n, "DATE")
        f = {"type": kind, "date": date_in(when) if when else "", "place": place, "mark": "g", "source": "S1"}
        f = {k: v for k, v in f.items() if v}
        if len(f) > 3 or kind in ("death", "burial"):  # an empty event says nothing, except that a person died
            out.append(f)
    return out


def read(text, title):
    """A GEDCOM file as a tree. Nothing in it is proven: a compiled tree is a list of claims to check.
    Returns the tree, and what could not be kept."""
    records, left = nodes(text), []
    cited = {n["id"]: value(n, "TITL") for n in records if n["tag"] == "SOUR"}
    people, new, pedigree = [], {}, {}
    for n in records:
        if n["tag"] != "INDI" or not n["id"]:
            continue
        name = value(n, "NAME")
        last = re.search(r"/([^/]*)/", name)
        p = {"id": f"P{len(people) + 1}", "name": " ".join(name.replace("/", " ").split()) or "Not known",
             "surname": last[1].strip() if last else "", "sex": value(n, "SEX")[:1].lower(), "status": "unknown", "facts": facts(n)}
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
            wed = {"type": "marriage", "date": date_in(value(m, "DATE")), "place": value(m, "PLAC"), "mark": "g", "source": "S1"}
            if wed["date"] or wed["place"]:
                for i in pair:
                    by[i]["facts"].append({k: v for k, v in wed.items() if v})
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
    return {"subject": people[0]["id"] if people else "", "sources": sources, "people": people, "links": list(links.values())}, left
