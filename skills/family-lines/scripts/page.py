#!/usr/bin/env python3
"""Build the family page: a folder with a small index.html, the engine, the data and the photos.

  page.py FOLDER OUT                 FOLDER holds tree.json. People marked living in it show only as Living
  page.py FOLDER OUT --wide          for anyone beyond close family: the parents of living people are hidden too
  page.py FOLDER OUT --with-living   everyone, with sources. For the family's own eyes

Optional in FOLDER: page.html (a title and the sections, in place of page/shell.html), story.js
(events, map, photos: see references/page.md), he.json (Hebrew), img/. A project with its own data
calls build() instead. These files go out as written: only tree.json is filtered. The build stops when
one has the name of a living person, but it cannot see who is in a photo. Files that did not change are left alone, so an update can send only the
rest: changed() lists them. Python 3.10+, no packages, no network.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

import family

ENGINE = Path(__file__).resolve().parent.parent / "page"
FONTS = ('<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Frank+Ruhl+Libre:wght@500;700'
         '&family=Heebo:wght@400;500;700&display=swap">')
part = lambda name: (ENGINE / name).read_text(encoding="utf-8")
js = lambda value: json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def more(**data):
    """A data file: it adds its keys to window.FAMILY."""
    return "window.FAMILY={...window.FAMILY," + ",\n".join(f"{k}:{js(v)}" for k, v in data.items()) + "};\n"


def hebrew(table, text):
    """The entries that this page uses. The rest may belong to another, private page."""
    flat = lambda t: re.sub(r"<\w+ [^>]*>", "<#", t)
    plain = text.replace("\\'", "'")
    both = flat(plain) + plain
    return {k: v for k, v in table.items() if re.sub(r"<\d+>", "<#", k) in both}


def build(out, page, data, images=(), he=None, lang="en"):
    """page: a title and the sections. data: {file name: JavaScript}. images: paths, served from img/."""
    out = Path(out)
    engine = part("lang.js") + part("app.js").replace("{{FAN}}", part("fan.js"))
    files = {"engine.css": part("base.css") + part("page.css"),
             "engine.js": "{\n" + engine + "setLang(document.documentElement.lang);route();\n}\n", **data}
    if he:
        files["he.js"] = "window.HEBREW=" + js(hebrew(he, page + engine + "".join(data.values()))) + ";\n"
    head, body = re.match(r"\s*(<title>.*?</title>\s*(?:<meta [^>]*>\s*)*)(.*)", page, re.S).groups()
    order = [n for n in files if n.endswith(".js") and n != "engine.js"] + ["engine.js"]
    files["index.html"] = (
        f'<!DOCTYPE html>\n<html lang="{lang}" dir="{"rtl" if lang == "he" else "ltr"}"><head><meta charset="utf-8">\n{head.strip()}\n'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">\n{FONTS}\n'
        f'<link rel="stylesheet" href="engine.css"></head><body>\n{body.strip()}\n'
        + "".join(f'<script src="{n}"></script>\n' for n in order) + "</body></html>\n")
    files = {n: t.encode("utf-8") for n, t in files.items()} | {"img/" + Path(i).name: Path(i).read_bytes() for i in images}
    extra = [str(p) for p in out.rglob("*") if p.is_file() and p.name != ".DS_Store" and p.relative_to(out).as_posix() not in files]
    if extra:
        raise SystemExit("Not made by this build, so move them away first: " + ", ".join(extra))
    for name, content in files.items():
        f = out / name
        if not f.exists() or f.read_bytes() != content:
            family.save(f, content)
    return {n: hashlib.sha256(c).hexdigest()[:16] for n, c in files.items()}


def changed(files, record):
    """Names that differ from the last published set. record: a JSON file {name: hash}, or not there yet."""
    old = json.loads(Path(record).read_text(encoding="utf-8")) if Path(record).exists() else {}
    return [n for n, h in files.items() if old.get(n) != h], [n for n in old if n not in files]


def plain(value):
    """The engine draws text as HTML. A tree can come from a stranger's file, so nothing in it may act as HTML."""
    if isinstance(value, str):
        return value.translate({60: "\u2039", 62: "\u203a", 34: "\u201d"})
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    return [plain(v) for v in value] if isinstance(value, list) else value


def from_tree(tree):
    """tree.json in the form that the engine reads."""
    tree = plain(tree)
    called = {p["id"]: p["name"] for p in tree["people"]}
    weds = {}  # a marriage is written on one of the two, and shown on both
    for p in tree["people"]:
        for f in p.get("facts", []):
            if f["type"] == "marriage" and f.get("with") in called:
                weds.setdefault(f["with"], []).append({**f, "with": p["id"]})
    title = {k: v.get("title", "") for k, v in tree.get("sources", {}).items()}
    sex = {p["id"]: p.get("sex") for p in tree["people"]}
    people, events, families, grades = [], [], {}, {}
    for p in tree["people"]:
        facts, year = [], {}
        for f in p.get("facts", []) + weds.get(p["id"], []):
            text = ", ".join([str(f[k]) for k in ("date", "place") if f.get(k)] + ([f"with {called[f['with']]}"] if f.get("with") in called else []))
            text = text[:1].upper() + text[1:]
            facts.append([f["type"].capitalize(), text, f["mark"], title.get(f.get("source"), "")])
            found = re.search(r"\d{4}", str(f.get("date", "")))
            if found:
                year.setdefault(f["type"], found[0])
                verb = {"birth": "is born", "death": "dies"}.get(f["type"])
                if verb:
                    place = f" in {f['place']}" if f.get("place") else ""
                    events.append([str(f["date"]), f"{p['name']} {verb}{place}", title.get(f.get("source"), ""), f["mark"], [p["id"]]])
                if f["type"] == "marriage" and f in p.get("facts", []):
                    both = [p["id"], *([f["with"]] if f.get("with") in called else [])]
                    pair = f"{' and '.join(called[i] for i in both)} marry" if len(both) == 2 else f"{p['name']} marries"
                    events.append([str(f["date"]), pair + (f" in {f['place']}" if f.get("place") else ""), title.get(f.get("source"), ""), f["mark"], both])
        if p.get("names"):
            facts.append(["Also written", ", ".join(p["names"]), "", ""])
        life = " – ".join(filter(None, [year.get("birth"), year.get("death")]))
        people.append({"id": p["id"], "n": p["name"], "h": p.get("name_he") or p["name"], "f": facts,
                       "y": life if len(year.keys() & {"birth", "death"}) == 2 else f"born {life}" if year.get("birth") else f"died {life}" if life else "dates not known"})
    parents = {}
    for x in tree["links"]:
        if x["grade"] != "disproved" and x.get("kind", "birth") in ("birth", "adoptive"):
            parents.setdefault(x["child"], []).append(x)
    for p in tree["people"]:
        up = parents.get(p["id"], [])
        for x in up:
            grades.setdefault(p["id"], {})[x["parent"]] = {"A": "d", "B": "d", "Bf": "f"}.get(x["grade"], "g")
        if up:
            two = sorted(dict.fromkeys(x["parent"] for x in up), key=lambda i: sex[i] == "f")[:2]
            two = [None, two[0]] if len(two) == 1 and sex[two[0]] == "f" else (two + [None])[:2]
            families.setdefault(tuple(two), []).append(p["id"])
    for i, rows in weds.items():  # a couple with no child in the tree is a family too
        for f in rows:
            if not any({i, f["with"]} == set(k) for k in families):
                families[tuple(sorted((i, f["with"]), key=lambda x: sex[x] == "f"))] = []
    events.sort(key=lambda e: re.search(r"\d{4}", e[0])[0])
    return {"people": people, "families": [[*k, v] for k, v in families.items()], "grades": grades,
            "events": events, "start": [tree["subject"]]}


def leaks(tree, texts, wide=False):
    """Names of hidden people in the added files. Capitals count here: Rose is a person, rose is a word."""
    hidden, _ = family.public(tree, wide)
    split = lambda inside: {w for p in tree["people"] if (p["id"] in hidden) == inside
                            for w in re.findall(r"\w{2,}", " ".join([*family.names(p), p.get("name_he") or ""]))}
    private = split(True) - split(False)
    private |= {str(i) for i in hidden if not re.fullmatch(r"[A-Za-z]{0,3}\d+", str(i))}
    return [f"{n}: {w}" for n, t in texts.items() for w in sorted(private & set(re.findall(r"[\w-]{2,}|\w{2,}", t)))]


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("folder", type=Path)
    a.add_argument("out", type=Path)
    who = a.add_mutually_exclusive_group()
    who.add_argument("--with-living", action="store_true")
    who.add_argument("--wide", action="store_true")
    a.add_argument("--lang", default="en", choices=["en", "he"])
    a = a.parse_args()
    source = a.folder / "tree.json"
    tree = family.load(source)
    read = lambda n: (a.folder / n).read_text(encoding="utf-8") if (a.folder / n).exists() else ""
    if not a.with_living:
        found = leaks(tree, {n: read(n) for n in ("page.html", "story.js", "he.json")}, a.wide)
        if found:
            print("The name of a living or hidden person is in a file that goes out as written. Nothing was written.")
            print("\n".join(found))
            return 1
        tree, _, problems = family.shareable(tree, a.wide)
        if problems:
            print("\n".join(problems))
            return 1
    elif family.structure(tree):
        print("The tree has errors. Run family.py check first. Nothing was written.")
        return 1
    data = {"tree.js": more(**from_tree(tree)), "world.js": more(world=json.loads(part("world.json")))}
    if read("story.js"):
        data["story.js"] = read("story.js")
    he = json.loads(read("he.json") or "null")
    files = build(a.out, read("page.html") or part("shell.html"), data, sorted((a.folder / "img").glob("*.*")), he, a.lang)
    print(f"{a.out / 'index.html'}: {len(files)} files")
    if not a.with_living and any(n.startswith("img/") for n in files):
        print("Photos are not checked. Look for living people in them before you share the page.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
