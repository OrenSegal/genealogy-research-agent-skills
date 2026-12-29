"""The shared copy as plain text: for a letter, a print, or another agent. family.py uses it for "share".

It gets data that was already filtered, and never opens a file.
"""
import collections
import datetime as dt
import re

SURE = {"A": "a record names this parent", "B": "an index or a transcript names this parent", "Bf": "told by family, not proven",
        "C": "probable, not proven", "D": "a guess, not proven"}
MARKS = {"d": "documented", "f": "told by family", "g": "guess"}
SEEN = {"image": "the record was read", "index": "an index or a transcript was read", "told": "told by a relative", "compiled": "an online tree or a file"}
KIND = {"birth": "", "adoptive": "by adoption, ", "step": "step, ", "guardian": "guardian, "}


def year(text):
    found = re.search(r"\d{4}", str(text or ""))
    return found[0] if found else "9999"


def write(tree, proof, parts, everyone, told):
    """proof: the generation of each ancestor, and whether every link below them is proven."""
    level, holds = proof
    people, sources = {p["id"]: p for p in tree["people"]}, tree.get("sources", {})
    line = lambda t: " ".join(str(t).split())
    called = lambda i: f"{line(people[i]['name'])} [{i}]"
    cite = lambda f: f" [{f['source']}]" if f.get("source") in sources else ""
    up, down, wed = (collections.defaultdict(list) for _ in range(3))
    for x in tree["links"]:
        up[x["child"]].append(x)
        down[x["parent"]].append(x)
    for p in tree["people"]:
        for f in p.get("facts", []):
            if f["type"] == "marriage" and f.get("with") in people:
                wed[f["with"]].append({**f, "with": p["id"]})
    top = people[tree["subject"]]
    out = ["OUR FAMILY" if top.get("living") else f"THE FAMILY OF {line(top['name']).upper()}",
           f"Written {dt.date.today()}. {len(people)} people."]
    if everyone:
        out.append("PRIVATE. Living people are named here. Do not publish or forward.")
    elif told["blanked"]:
        out.append(f"Not named, because they are or may be living, or are private: {told['blanked']}.")
    if told["facts"] or told["items"]:
        out.append("Some details were held back. The places are marked.")

    def about(f):
        text = ", ".join(line(f[k]) for k in ("date", "place") if f.get(k))
        mates = [f["with"]] if f.get("with") in people else f.get("among", [])
        return text + (", " if text and mates else "") + (f"with {', '.join(map(called, mates))}" if mates else "")

    if "people" in parts:
        out += ["", "PEOPLE"]
        born = lambda p: min((year(f.get("date")) for f in p.get("facts", []) if f["type"] in ("birth", "baptism")), default="9999")
        for p in sorted(tree["people"], key=lambda p: (level.get(p["id"], 99), born(p))):
            i = p["id"]
            out += ["", called(i)]
            others = [*filter(None, [p.get("name_he")]), *p.get("names", [])]
            if others:
                out.append(f"  Also written: {', '.join(map(line, others))}")
            if i in level and not holds[i]:
                out.append("  Not proven: a link between this person and the first one here rests on no record.")
            for f in sorted(p.get("facts", []) + wed[i], key=lambda f: year(f.get("date"))):
                out.append(f"  {line(f['type']).capitalize()}: {about(f) or 'no details'} ({MARKS[f['mark']]}){cite(f)}")
            for title, rows, end in (("Parent", up[i], "parent"), ("Child", down[i], "child")):
                for x in rows:
                    out.append(f"  {title}: {called(x[end])} ({KIND[x['kind']]}{SURE.get(x['grade'], x['grade'])})"
                               + "".join(f" [{s}]" for s in x.get("sources", []) if s in sources))
                    if end == "parent" and x.get("why") and not people[i].get("living") and not people[x["parent"]].get("living"):
                        out.append(f"    Why: {line(x['why'])}" + (f". To settle it: {line(x['settles'])}" if x.get("settles") else ""))
            if p.get("withheld"):
                out.append(f"  [{p['withheld']} withheld]")
    if "events" in parts and tree.get("events"):
        out += ["", "EVENTS OF SEVERAL PEOPLE", ""]
        for e in sorted(tree["events"], key=lambda e: year(e.get("date"))):
            out.append(f"{line(e['type']).capitalize()}: {', '.join(line(e[k]) for k in ('date', 'place') if e.get(k)) or 'no details'} "
                       f"({MARKS[e['mark']]}){cite(e)}. {', '.join(map(called, e['people']))}")
    if "sources" in parts:
        out += ["", "SOURCES", ""]
        for i, s in sources.items():
            out.append(f"[{i}] {line(s.get('title') or 'No title')}. {SEEN[s['seen']].capitalize()}."
                       + "".join(f" {k}: {line(s[v])}" for k, v in (("Link", "link"), ("Kept by", "held_by")) if s.get(v)))
    if "doubts" in parts:
        out += ["", "OPEN DOUBTS", "", *tree["doubts"]]
    if "log" in parts:
        out += ["", "SEARCH LOG", ""] + [e + "\n" for e in tree["log"]]
    return "\n".join(out).rstrip() + "\n"
