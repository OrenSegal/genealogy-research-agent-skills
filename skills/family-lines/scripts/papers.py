"""Stories and record cards from papers.json, the bars of "What we know", and the check of filmed quotes.
page.py uses it. A project with its own data can call the same functions. The shape of papers.json: references/page.md"""
import html
import re

MARKS = {"d": "Documented", "f": "Told by family", "g": "Guess"}
HEBREW = {"Documented": "מתועד", "Told by family": "מהמשפחה", "Guess": "ניחוש"}  # as in page/lang.js


def numbered(text):
    """The key that the engine looks for: each tag with attributes becomes <1>, <2> and so on."""
    n = iter(range(1, 999))
    return re.sub(r"<\w+ [^>]*>", lambda _: f"<{next(n)}>", text)


class Papers:
    """urls: source name -> address. he: the Hebrew table, or None. The Hebrew of each text goes into it, beside what the family wrote there.
    people: ids that may stand before a source name. "P4 Gravestone" opens the stone of P4, and the page shows only "Gravestone"."""

    def __init__(self, urls=None, he=None, people=()):
        self.urls, self.he, self.people = urls or {}, he, set(people)

    def both(self, tag, text, cls=""):
        """text: one string, or [English, Hebrew]."""
        en, *he = [text] if isinstance(text, str) else text
        if he and self.he is not None:
            self.he[numbered(en)] = numbered(he[0])
        return f"<{tag}" + (f' class="{cls}"' if cls else "") + f">{en}</{tag}>"

    def source(self, key, mark=""):
        """The name of a source, as a link when its record has an address."""
        url = self.urls.get(key, "")
        if url and not re.fullmatch(r'https?://[^"<>\s]+', url):
            raise SystemExit(f"{key}: this is not a web address")
        first, _, rest = key.partition(" ")
        words = [rest if first in self.people and rest else key] + ([MARKS[mark]] if mark else [])
        def line(name, tag=""):
            name = f'<a target="_blank" rel="noopener noreferrer" href="{url}">{name}</a>' if url else name
            return name + (f' <span class="t {mark}">{tag}</span>' if mark else "")
        # with no Hebrew for one of the words, the page keeps the English and check_he.py names it
        he = {**HEBREW, **(self.he or {})}
        return [line(*words), line(*(he[w] for w in words))] if self.he is not None and all(w in he for w in words) else line(*words)

    def story(self, s):
        more = s.get("more")
        onward = [f'<a href="{more[0]}">{x}</a>' for x in more[1:]] if more else ""
        return (f'<article class="short" style="--q:{s["color"]}">' + self.both("p", s["line"], "of") + self.both("h3", s["t"]) + self.both("p", s["p"])
                + (self.both("p", onward, "onward") if more else "") + "".join(self.both("p", self.source(k, m), "src") for k, m in s["src"]) + "</article>")

    def record(self, r):
        w = f'<blockquote lang="{r["lang"]}" dir="{"rtl" if r["lang"] in ("he", "yi", "ar") else "ltr"}">{r["words"]}</blockquote>' if "words" in r else ""
        if r.get("tr"):  # [English, Hebrew]. With one of them empty, only a reader of the other language sees it
            en, he = r["tr"]
            w += self.both("p", [en or he, he or en], "tr" + (" only-he" if not en else " only-en" if not he else ""))
        no = r.get("not", "")
        if no:
            no = "<b>What it does not prove:</b> " + no if isinstance(no, str) else [f"<b>{a}</b> {b}" for a, b in zip(("What it does not prove:", "מה הוא לא מוכיח:"), no)]
        return (f'<article class="rec" id="r-{r["id"]}">' + self.both("h3", r["t"]) + w + self.both("p", r["says"]) + (self.both("p", no, "not") if no else "")
                + self.both("p", self.source(r["src"]), "src") + "</article>")

    def fill(self, page, made):
        """{{STORIES}} and {{RECORDS}} in a page of your own, or the whole section of the shell."""
        stories, records = ("".join(map(f, made.get(k, []))) for f, k in ((self.story, "stories"), (self.record, "records")))
        section = (f'<div class="shorts">{stories}</div>' if stories else "") + (
            '<h2 class="next">The records, in their own words</h2><p>Each one also says what it does not prove.</p>' f'<div class="recs">{records}</div>' if records else "")
        return page.replace("{{STORIES}}", stories).replace("{{RECORDS}}", records).replace("{{PAPERS}}", section)


def bars(level, holds):
    """How much is proven in each generation, from family.proven(). Plain texts in their own tags, so that the page can translate them."""
    names = ["Parents", "Grandparents", "Great-grandparents"]
    rows = []
    for n in range(1, min(max(level.values(), default=0), 8) + 1):
        here = [i for i in level if level[i] == n]
        sure, full = sum(holds[i] for i in here), 2 ** n
        bar = lambda tag, k: f'<{tag} style="width:{100 * k / full:.2f}%">{k if k / full > .03 else ""}</{tag}>' if k else ""
        rows.append(f'<div class="gen-row"><p>{names[n - 1] if n < 4 else f"Generation {n} back"}</p><i>{bar("b", sure)}{bar("u", len(here) - sure)}</i><span>{len(here)} / {full}</span></div>')
    return ('<div class="gens">' + "".join(rows) + '</div><p class="known-key"><span><i class="b"></i>Proven by records</span> '
            '<span><i class="n"></i>Named, not proven</span> <span><i></i>Not known</span></p>')


def quotes(clips, transcript):
    """Stops when a quote is not in the transcript in that order, or its time is not there. transcript(clip) gives the text of one clip."""
    bare = lambda t: re.sub(r"[^\w]", "", re.sub(r"\[[\d:]+\]", "", t))
    for c in clips:
        raw, at = transcript(c["clip"]), 0
        if f"[{c['at']}]" not in raw:
            raise SystemExit(f"{c['id']}: the time {c['at']} is not in the transcript")
        for q in c.get("he", c.get("en"))[1].split("…"):
            at = bare(raw).find(bare(html.unescape(q)), at)
            if at < 0:
                raise SystemExit(f"{c['id']}: this is not in the transcript: {q}")
