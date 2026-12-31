#!/usr/bin/env python3
"""Build the family page: a folder with a small index.html, the engine, the data and the photos.

  page.py FOLDER OUT                 FOLDER holds tree.json. People marked living in it show only as Living
  page.py FOLDER OUT --wide          for anyone beyond close family: the parents of living people are hidden too
  page.py FOLDER OUT --with-living   everyone, with sources. For the family's own eyes

Optional in FOLDER: page.json (title, sections, colours, fonts), page.css (your own styles), fonts/,
page.html (a title and the sections, in place of page/shell.html), story.js (events, map, photos), papers.json (stories, records),
he.json (Hebrew), img/. All in references/page.md. A project with its own data calls build() instead. These files go out as written: only tree.json is filtered. The build stops when
one has the name of a living person, but it cannot see who is in a photo. Files that did not change are left alone, so an update can send only the
rest: changed() lists them. Python 3.10+, no packages, no network.
"""
import argparse
import hashlib
import html
import json
import re
import sys
from pathlib import Path

import family
import papers

ENGINE = Path(__file__).resolve().parent.parent / "page"
SECTIONS = {"tree": ("tree-top", "Tree"), "map": ("map", "Map"), "people": ("people", "People"), "known": ("known", "What we know"), "relatives": ("circle", "Relatives"),
            "related": ("related", ""), "branches": ("branches", ""), "timeline": ("timeline", "Timeline"), "stories": ("documents", "Stories")}
SETTINGS = {"title": str, "sections": list, "words": dict, "accent": str, "lines": list, "fonts": dict, "round": int}
HUES = 7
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
    # the engine joins these labels as it runs, so their text stands nowhere
    joined = re.compile(r"Ancestor(?: \(woman\))?, generation \d+")
    return {k: v for k, v in table.items() if re.sub(r"<\d+>", "<#", k) in both or joined.fullmatch(k)}


# a boat on the water, the same as on the password page of hosting/gate.js
ICON = ("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Ccircle cx='16' cy='16' r='16' fill='%23ffc486'/%3E"
        "%3Cpath d='M15 5v17H6zM17 8l8 14h-8zM4 24h24l-4 5H8z' fill='%238d3a22'/%3E%3C/svg%3E")


def build(out, page, data, images=(), he=None, lang="en", css="", fonts=()):
    """page: a title and the sections. data: {file name: JavaScript}. images: paths, served from img/.
    css: more styles, after the engine's own. fonts: paths, served from fonts/."""
    out = Path(out)
    engine = part("lang.js") + part("app.js").replace("{{FAN}}", part("fan.js")).replace("{{CHART}}", part("chart.js")) + part("atlas.js") + part("site.js") + part("you.js")
    files = {"engine.css": part("base.css") + part("page.css") + part("site.css") + css,
             "engine.js": "{\n" + engine + "setLang(document.documentElement.lang);route();hello();\n}\n", **data}
    if he:
        files["he.js"] = "window.HEBREW=" + js(hebrew(he, page + engine + "".join(data.values()))) + ";\n"
    head, body = re.match(r"\s*(<title>.*?</title>\s*(?:<meta [^>]*>\s*)*)(.*)", page, re.S).groups()
    order = [n for n in files if n.endswith(".js") and n != "engine.js"] + ["engine.js"]
    files["index.html"] = (
        f'<!DOCTYPE html>\n<html lang="{lang}" dir="{"rtl" if lang == "he" else "ltr"}"><head><meta charset="utf-8">\n{head.strip()}\n'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">\n<meta name="robots" content="noindex">\n'
        f'<link rel="icon" href="{ICON}">\n<link rel="stylesheet" href="engine.css"></head><body>\n{body.strip()}\n'
        + "".join(f'<script src="{n}"></script>\n' for n in order) + "</body></html>\n")
    files = {n: t.encode("utf-8") for n, t in files.items()} | {"img/" + Path(i).name: Path(i).read_bytes() for i in images}
    files |= {"fonts/" + Path(i).name: Path(i).read_bytes() for i in fonts}
    extra = [str(p) for p in out.rglob("*") if p.is_file() and p.name != ".DS_Store" and p.relative_to(out).as_posix() not in files]
    if extra:
        raise SystemExit("Not made by this build, so move them away first: " + ", ".join(extra))
    for name, content in files.items():
        f = out / name
        if not f.exists() or f.read_bytes() != content:
            family.save(f, content)
    return {n: hashlib.sha256(c).hexdigest()[:16] for n, c in files.items()}


def single(text, he=None, lang="en"):
    """One private file with no engine, only its styles and its two languages: for a research page. text: a title, a body and one <script>."""
    cut = text.index("<script>")
    head, body = re.match(r"\s*(<title>.*?</title>)(.*)", text[:cut], re.S).groups()
    words = part("lang.js")
    script = ("window.HEBREW=" + js(hebrew(he, text + words)) + ";\n" if he else "") + words + text[cut + 8:text.rindex("</script>")] + f"setLang('{lang}');"
    return (f'<!DOCTYPE html>\n<html lang="{lang}" dir="{"rtl" if lang == "he" else "ltr"}"><head><meta charset="utf-8">{head}<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<style>{part("base.css")}{part("page.css")}</style></head><body>{body}<script>{{\n{script}\n}}</script></body></html>\n')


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


def addresses(tree, shown):
    """{title: link} of the sources in shown. Two sources with one title and two links get none, so that no fact opens the wrong record."""
    found = {}
    for s in tree.get("sources", {}).values():
        if s.get("title") in shown:
            found.setdefault(s["title"], set()).add(s.get("link") or "")
    return {t: u for t, all_ in found.items() if len(all_) == 1 for u in all_ if re.fullmatch(r"https?://\S+", u)}


def from_tree(tree):
    """tree.json in the form that the engine reads."""
    tree = family.spread(plain(tree))
    called = {p["id"]: p["name"] for p in tree["people"]}
    weds = {}  # a marriage is written on one of the two, and shown on both
    for p in tree["people"]:
        for f in p.get("facts", []):
            if f["type"] == "marriage" and f.get("with") in called:
                weds.setdefault(f["with"], []).append({**f, "with": p["id"]})
    listed = lambda ids, most=4: ", ".join(called[i] for i in ids[:most]) + (f" and {len(ids) - most} more" if len(ids) > most else "")
    title = {k: v.get("title", "") for k, v in tree.get("sources", {}).items()}
    sex = {p["id"]: p.get("sex") for p in tree["people"]}
    people, events, families, grades = [], [], {}, {}
    for p in tree["people"]:
        facts, year = [], {}
        for f in p.get("facts", []) + weds.get(p["id"], []):
            text = ", ".join([str(f[k]) for k in ("date", "place") if f.get(k)] + ([f"with {called[f['with']]}"] if f.get("with") in called else [])
                             + ([f"with {listed(f['among'])}"] if f.get("among") else []))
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
    for e in tree.get("events", []):  # once on the timeline, however many people were in it
        if re.search(r"\d{4}", str(e.get("date", ""))):
            place, who = e.get("place"), e["people"]
            text = (f"{listed(who)} {'arrives' if len(who) == 1 else 'arrive'}" + (f" in {place}" if place else "") if e["type"] == "immigration"
                    else f"{e['type'].capitalize()}{f', {place}' if place else ''}: {listed(who)}")
            events.append([str(e["date"]), text, title.get(e.get("source"), ""), e["mark"], who])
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
    urls = addresses(tree, {f[3] for p in people for f in p["f"]} | {e[2] for e in events})
    return {"people": people, "families": [[*k, v] for k, v in families.items()], "grades": grades,
            "events": events, "start": [tree["subject"]], **({"urls": urls} if urls else {}),
            **({"map": {"places": {k: [plain(k), *v] for k, v in tree["places"].items()}, "trips": []}} if tree.get("places") else {})}


def off_map(tree):
    """Places that are not on the outline in world.json. It has Europe, the Mediterranean, the Near East and eastern North America."""
    return [k for k, (lat, lon) in (tree.get("places") or {}).items() if not (6 <= lat <= 60 and -84 <= lon <= 97)]


def settings(text):
    """page.json, checked. A wrong key or value stops the build: a page that ignores a wish in silence is worse."""
    try:
        made = json.loads(text or "{}")
    except json.JSONDecodeError as e:
        raise SystemExit(f"page.json is damaged: {e}") from None
    bad = lambda what: SystemExit(f"page.json: {what}. See references/page.md")
    if not isinstance(made, dict) or set(made) - set(SETTINGS):
        raise bad(f"the keys are {', '.join(SETTINGS)}")
    for k, v in made.items():
        if not isinstance(v, SETTINGS[k]) or isinstance(v, bool):
            raise bad(f"{k} has the wrong form")
    if set(made.get("sections", [])) - set(SECTIONS) or set(made.get("words", {})) - set(SECTIONS):
        raise bad(f"the sections are {', '.join(SECTIONS)}")
    if any(not (isinstance(w, list) and len(w) == 2 and all(isinstance(x, str) for x in w)) for w in made.get("words", {}).values()):
        raise bad('words has the form {"timeline": ["heading", "text under it"]}')
    colours = [*made.get("lines", []), *([made["accent"]] if "accent" in made else [])]
    if any(not (isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c)) for c in colours):
        raise bad("a colour is written #1f4e5f")
    if "accent" in made:
        r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in (int(made["accent"][n:n + 2], 16) / 255 for n in (1, 3, 5)))
        if 1.05 / (0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05) < 4.5:
            raise bad("accent is too pale for white text on it. Take a darker one")
    if set(made.get("fonts", {})) - {"headings", "text"} or any(not re.fullmatch(r"[\w ,\"'-]+", str(v)) for v in made.get("fonts", {}).values()):
        raise bad("fonts has headings and text, each a list of font names")
    return made


def style(made, files):
    """The settings as styles. A file fonts/Name.woff2 can be used as the font Name."""
    out = [f'@font-face{{font-family:"{f.stem}";src:url("fonts/{f.name}");font-display:swap}}' for f in files]
    rules = [f"--{var}:{made['fonts'][k]},{last}" for k, var, last in (("headings", "head", "Georgia,serif"), ("text", "text", "Arial,sans-serif"))
             if k in made.get("fonts", {})]
    if "accent" in made:
        rules.append(f"--brick:light-dark({made['accent']},color-mix(in srgb,{made['accent']} 45%,#fff))")
    if "round" in made:
        rules.append(f"--round:{max(0, min(made['round'], 24))}px")
    return "".join(f"\n{x}" for x in out + ([f":root{{{';'.join(rules)}}}"] if rules else []))


def heading(tree):
    """The surnames of the first ancestors: the parents', or those of the generation above while the parents are hidden."""
    by, at = {p["id"]: p for p in tree["people"]}, [tree["subject"]]
    for _ in range(3):
        at = [x["parent"] for i in at for x in tree["links"] if x["child"] == i and x.get("kind", "birth") == "birth" and x["grade"] != "disproved"]
        found = list(dict.fromkeys(filter(None, (by[i].get("surname") for i in at))))
        if len(found) > 1 or (found and _ == 2):
            break
    return f"The {' and '.join(found[:4]) if len(found) < 3 else ', '.join(found[:3]) + (' and ' + found[3] if len(found) > 3 else '')} family" if found else "Our family tree"


def known(tree):
    """How much is proven, generation by generation, and the questions that a relative may be able to answer."""
    level, holds, weak = family.proven(tree)
    hidden = {p["id"] for p in tree["people"] if p.get("living")}  # as blanked by family.shareable()
    by = {p["id"]: p for p in tree["people"]}
    asked = {}
    for _, _, x in sorted(weak, key=lambda w: (w[1], -w[0])):
        if not {x["child"], x["parent"]} & hidden:
            asked.setdefault(x["child"], []).append(x)
    say = {"Bf": "a relative said so", "C": "probable, but not certain", "D": "a guess for now"}
    text = lambda i: html.escape(by[i]["name"])
    cards = [f'<div class="q"><h3>Who were the parents of {text(i)}?</h3><p>We have '
             + " and ".join(f"{text(x['parent'])} ({say[x['grade']]})" for x in xs) + ". A paper, a photo or a memory could settle it.</p></div>"
             for i, xs in list(asked.items())[:6]]
    return papers.bars(level, holds) + (f'<div id="questions">{"".join(cards)}</div>' if cards else "")


def sections():
    """{name: HTML} of the sections in shell.html. A project with its own page takes from here what it does not change."""
    return dict(re.findall(r"<!--(\w+)-->\n(.*?)(?=<!--|<aside)", part("shell.html"), re.S))


def shell(tree, made, stories=False):
    """The sections in the order that page.json gives. The engine draws into all of them, so the others are hidden, not left out."""
    pieces = sections()
    kids = {}
    for x in tree["links"]:
        kids.setdefault(x["parent"], set()).add(x["child"])
    side = any(len(k) > 1 for k in kids.values())  # with no brother or sister anywhere, the fan shows it all
    order = list(dict.fromkeys(made.get("sections") or [n for n in SECTIONS if side or n not in ("relatives", "branches")]))
    order = [n for n in order if stories or n != "stories"]
    order = order if "tree" in order else ["tree", *order]
    title = html.escape(made.get("title") or heading(tree))
    for n, (head, below) in made.get("words", {}).items():
        pieces[n] = re.sub(r"(<h[12]>).*?(</h[12]>)", lambda m: m[1] + html.escape(head) + m[2], pieces[n], count=1)
        pieces[n] = re.sub(r"<p>.*?</p>", lambda m: f"<p>{html.escape(below)}</p>" if below else "", pieces[n], count=1)
    for k, n in enumerate(order):  # every second section has the tinted ground, in any order
        pieces[n] = re.sub(r'class="band(?: lake)?"', f'class="band{" lake" if k % 2 else ""}"', pieces[n], count=1)
    pieces = {n: t if n in order else t.replace("<section ", "<section hidden ", 1) for n, t in pieces.items()}
    links = [(SECTIONS[n][0], SECTIONS[n][1]) for n in order if SECTIONS[n][1]]
    nav = "".join(f'<a href="#{i}"{" aria-current=true" if not k else ""}>{t}</a>' for k, (i, t) in enumerate(links))
    text = "".join(pieces[n] for n in [*order, *(n for n in pieces if n not in order)])
    tail = part("shell.html")[part("shell.html").index("<aside"):]
    return (f'<title>{title}</title>\n<nav class="pill" aria-label="Main parts">{nav}</nav>\n'
            + text.replace("{{TITLE}}", title).replace("{{KNOWN}}", known(tree)) + tail)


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
    fonts = sorted((a.folder / "fonts").glob("*.*"))
    read = lambda n: (a.folder / n).read_text(encoding="utf-8") if (a.folder / n).exists() else ""
    if not a.with_living:
        found = leaks(tree, {n: read(n) for n in ("page.html", "page.json", "page.css", "story.js", "papers.json", "he.json")}, a.wide)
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
    else:
        gone = family.strays(tree)
        tree = {**tree, "people": [p for p in tree["people"] if p["id"] not in gone], "links": [x for x in tree["links"] if x["child"] not in gone and x["parent"] not in gone],
                "events": [{**e, "people": who} for e in tree.get("events", []) if (who := [i for i in e["people"] if i not in gone])]}
    made = settings(read("page.json"))
    hues = made.get("lines")
    data = {"tree.js": more(**from_tree(tree), **({"hues": [hues[n % len(hues)] for n in range(HUES)]} if hues else {})), "world.js": more(world=json.loads(part("world.json")))}
    if read("story.js"):
        data["story.js"] = read("story.js")
    he = json.loads(read("he.json") or "null")
    told = json.loads(read("papers.json") or "{}")
    text = read("page.html") or shell(tree, made, bool(told))
    text = papers.Papers(from_tree(tree).get("urls"), he, [p["id"] for p in tree["people"]]).fill(text, told)
    files = build(a.out, text, data, sorted((a.folder / "img").glob("*.*")), he, a.lang,
                  style(made, fonts) + "\n" + read("page.css"), fonts)
    print(f"{a.out / 'index.html'}: {len(files)} files")
    if off_map(tree):
        print("No coast or border is drawn around these places, only their circle: " + ", ".join(off_map(tree)))
    if not a.with_living and any(n.startswith("img/") for n in files):
        print("Photos are not checked. Look for living people in them before you share the page.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
