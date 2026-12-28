"""Read and write GEDCOM, the file every family tree program can export. Used by family.py."""
import collections
import re
from pathlib import Path

MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
TAGS = {"birth": "BIRT", "baptism": "BAPM", "death": "DEAT", "burial": "BURI", "immigration": "IMMI",
        "emigration": "EMIG", "naturalisation": "NATU", "census": "CENS", "residence": "RESI"}
EVENTS = {**{tag: name for name, tag in TAGS.items()}, "CHR": "baptism"}
WORDS = {"ABT": "about", "EST": "about", "CAL": "about", "BEF": "before", "AFT": "after"}
PEDIGREE = {"birth": None, "adoptive": "adopted", "guardian": "foster"}
MARKS = {"d": "documented", "f": "told by family", "g": "guess"}


def clean(text):
    return " ".join(str(text).split()).replace("@", "@@")


def date_out(text):
    text = str(text)
    m = re.fullmatch(r"(\d{4})(?:-(\d\d))?(?:-(\d\d))?", text)
    if m:
        return " ".join(filter(None, [m[3] and str(int(m[3])), m[2] and MONTHS[int(m[2]) - 1], m[1]]))
    m = re.fullmatch(r"(about|abt|circa|ca|c|before|after)\.? ?(\d{4})", text, re.I)
    if m:
        return {"before": "BEF ", "after": "AFT "}.get(m[1].lower(), "ABT ") + m[2]
    m = re.fullmatch(r"between (\d{4}) and (\d{4})", text, re.I)
    return f"BET {m[1]} AND {m[2]}" if m else f"({clean(text)})"


def date_in(text):
    text = " ".join(text.split()).strip("()")
    m = re.fullmatch(r"(?:(\d{1,2}) )?(?:([A-Z]{3}) )?(\d{4})", text.upper())
    if m and (m[2] in MONTHS or not (m[1] or m[2])):
        return "-".join(filter(None, [m[3], m[2] and f"{MONTHS.index(m[2]) + 1:02}", m[1] and f"{int(m[1]):02}"]))
    m = re.fullmatch(r"(ABT|EST|CAL|BEF|AFT)\.? (.+)", text, re.I)
    if m:
        return f"{WORDS[m[1].upper()]} {date_in(m[2])}"
    m = re.fullmatch(r"BET\.? (.+) AND (.+)", text, re.I)
    return f"between {date_in(m[1])} and {date_in(m[2])}" if m else text


def write(tree):
    """GEDCOM text for a tree that has already been through family.public."""
    out = ["0 HEAD", "1 SOUR family-lines", "1 GEDC", "2 VERS 5.5.1", "2 FORM LINEAGE-LINKED", "1 CHAR UTF-8",
           "1 SUBM @U1@", "0 @U1@ SUBM", "1 NAME Not stated"]
    ref = {p["id"]: f"@I{n}@" for n, p in enumerate(tree["people"], 1)}
    sex = {p["id"]: p.get("sex") for p in tree["people"]}
    children, weddings, skipped = collections.defaultdict(list), collections.defaultdict(list), 0
    for p in tree["people"]:
        for kind in PEDIGREE:
            parents = tuple(sorted({x["parent"] for x in tree["links"] if x["child"] == p["id"] and x["kind"] == kind}))
            for pair in ([parents] if 0 < len(parents) < 3 else [(i,) for i in parents]):
                children[pair].append((p["id"], PEDIGREE[kind]))
        for f in p.get("facts", []):
            if f["type"] == "marriage" and f.get("with"):
                pair, event = tuple(sorted((p["id"], f["with"]))), (f.get("date"), f.get("place"))
                if event not in weddings[pair]:
                    weddings[pair].append(event)
    skipped = sum(x["kind"] not in PEDIGREE for x in tree["links"])
    fam = {pair: f"@F{n}@" for n, pair in enumerate(dict.fromkeys([*children, *weddings]), 1)}

    def event(tag, date, place, level=1):
        return ([f"{level} {tag}"] + ([f"{level + 1} DATE {date_out(date)}"] if date else [])
                + ([f"{level + 1} PLAC {clean(place)}"] if place else []))

    for p in tree["people"]:
        name, last = clean(p["name"]), clean(p.get("surname") or "")
        out += [f"0 {ref[p['id']]} INDI", f"1 NAME {name.replace(last, f'/{last}/', 1) if last else name}"]
        out += [f"1 NAME {clean(n)}" for n in p.get("names", [])]
        out += [f"1 SEX {p['sex'].upper()}"] if p.get("sex") else []
        for f in p.get("facts", []):
            if f["type"] == "marriage" and f.get("with"):
                continue
            rows, tag = event(TAGS.get(f["type"], "EVEN"), f.get("date"), f.get("place")), TAGS.get(f["type"])
            out += rows[:1] + ([] if tag else [f"2 TYPE {clean(f['type'])}"]) + rows[1:]
            out += [f"2 NOTE {MARKS[f['mark']]}"]
        for pair, kids in children.items():
            for i, pedigree in kids:
                if i == p["id"]:
                    out += [f"1 FAMC {fam[pair]}"] + ([f"2 PEDI {pedigree}"] if pedigree else [])
        out += [f"1 FAMS {fam[pair]}" for pair in fam if p["id"] in pair]
    for pair in fam:
        out.append(f"0 {fam[pair]} FAM")
        roles = ["WIFE" if sex[i] == "f" else "HUSB" for i in pair]
        if len(roles) == 2 and roles[0] == roles[1]:
            roles = ["HUSB", "WIFE"]
        out += [f"1 {r} {ref[i]}" for r, i in zip(roles, pair)]
        out += [f"1 CHIL {ref[i]}" for i in dict.fromkeys(i for i, _ in children.get(pair, []))]
        for date, place in weddings.get(pair, []):
            out += event("MARR", date, place)
    return "\n".join(out + ["0 TRLR", ""]), skipped


def decode(raw):
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        if re.search(rb"1 CHAR ANSEL", raw[:2000]):
            raise ValueError("This file uses the old ANSEL letters. Export it again as UTF-8.") from None
        return raw.decode("cp1252", "replace")


def records(text):
    """The file as nested nodes: [tag, value, id, children]."""
    root = ["", "", None, []]
    path = [root]
    for line in text.splitlines():
        m = re.match(r"\s*(\d+) (?:@([^@]+)@ )?(\w+)(?: (.*))?$", line)
        if not m or int(m[1]) >= len(path):
            continue
        node = [m[3].upper(), (m[4] or "").replace("@@", "@"), m[2], []]
        path = path[:int(m[1]) + 1]
        if node[0] in ("CONC", "CONT"):
            path[-1][1] += ("\n" if node[0] == "CONT" else "") + node[1]
            continue
        path[-1][3].append(node)
        path.append(node)
    return root[3]


def read(path, subject=None):
    """A tree.json from a GEDCOM file. Nothing in it is proven: nobody has opened a record yet."""
    path = Path(path)
    nodes = records(decode(path.read_bytes()))
    get = lambda node, tag: next((n[1] for n in node[3] if n[0] == tag), "")
    key = lambda value: value.strip().strip("@")
    ids = {n[2]: f"P{i}" for i, n in enumerate((n for n in nodes if n[0] == "INDI"), 1)}
    sources = {"S1": {"title": path.name, "seen": "compiled", "held_by": "the owner"}}
    cited = {}
    for n in nodes:
        if n[0] == "SOUR" and n[2]:
            cited[n[2]] = f"S{len(sources) + 1}"
            sources[cited[n[2]]] = {"title": " ".join((get(n, "TITL") or get(n, "ABBR") or "untitled").split()),
                                    "seen": "compiled", "held_by": f"named in {path.name}, not opened"}
    people, links, dropped, by = [], [], collections.Counter(), {}

    def fact(node, kind):
        row = {"type": kind, "date": date_in(get(node, "DATE")), "place": " ".join(get(node, "PLAC").split()),
               "mark": "f", "source": next((cited[key(n[1])] for n in node[3] if n[0] == "SOUR" and key(n[1]) in cited), "S1")}
        return {k: v for k, v in row.items() if v}

    for n in nodes:
        if n[0] != "INDI":
            continue
        names = [" ".join(c[1].replace("/", " ").split()) for c in n[3] if c[0] == "NAME"]
        last = re.search(r"/([^/]+)/", get(n, "NAME"))
        p = {"id": ids[n[2]], "name": names[0] if names and names[0] else "Unknown", "surname": last[1].strip() if last else "",
             "names": list(dict.fromkeys(names[1:])), "status": "unknown", "sex": get(n, "SEX").lower()[:1], "facts": []}
        for c in n[3]:
            if c[0] in EVENTS:
                p["facts"].append(fact(c, EVENTS[c[0]]))
            elif c[0] not in ("NAME", "SEX", "FAMC", "FAMS", "CHAN", "RESN"):
                dropped[c[0]] += 1
        if any(f["type"] in ("death", "burial") for f in p["facts"]):
            p["status"] = "dead"
        # The file's own "keep this private" mark, on the person or on any of their facts.
        if any(c[0] == "RESN" for c in n[3]) or any(g[0] == "RESN" for c in n[3] for g in c[3]):
            p["private"] = True
        if p["sex"] not in ("m", "f"):
            p["sex"] = ""
        by[p["id"]] = p
        people.append({k: v for k, v in p.items() if v or k in ("facts", "name")})
        by[p["id"]] = people[-1]
    kinds = {(ids[n[2]], key(c[1])): {"adopted": "adoptive", "foster": "guardian"}.get(get(c, "PEDI").lower(), "birth")
             for n in nodes if n[0] == "INDI" for c in n[3] if c[0] == "FAMC"}
    done = set()
    for n in nodes:
        if n[0] != "FAM":
            continue
        couple = [ids[key(c[1])] for c in n[3] if c[0] in ("HUSB", "WIFE") and key(c[1]) in ids]
        for c in n[3]:
            if c[0] == "MARR" and couple:
                row = fact(c, "marriage")
                by[couple[0]]["facts"].append({**row, **({"with": couple[1]} if len(couple) == 2 else {})})
            if c[0] != "CHIL" or key(c[1]) not in ids:
                continue
            child = ids[key(c[1])]
            for parent in couple:
                if (child, parent) in done:
                    continue
                done.add((child, parent))
                links.append({"child": child, "parent": parent, "kind": kinds.get((child, n[2]), "birth"), "grade": "D",
                              "why": f"From {path.name}. No record opened yet", "sources": ["S1"],
                              "settles": f"A record that names the parents of {by[child]['name']}"})
    above = collections.defaultdict(list)
    for x in links:
        above[x["child"]].append(x["parent"])

    def ancestors(i):
        found, todo = set(), [i]
        while todo:
            new = [q for q in above[todo.pop()] if q not in found]
            found.update(new)
            todo += new
        return len(found)

    first = max((p["id"] for p in people), key=ancestors, default=None)
    if subject:
        first = next((p["id"] for p in people if subject.casefold() in p["name"].casefold()), None)
    return {"subject": first, "sources": sources, "people": people, "links": links}, dropped
