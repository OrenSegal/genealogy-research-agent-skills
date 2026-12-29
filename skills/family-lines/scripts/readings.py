#!/usr/bin/env python3
"""Hard words in old handwriting: the agent marks them, a person reads them.

  readings.py add FOLDER --image scan.jpg --box X,Y,W,H --line "Johann [Kampen|Kempen], smith" --source S4
  readings.py sheet FOLDER             writes FOLDER/readings.html: each word, enlarged, with its line
  readings.py settle FOLDER 1 "Kempen" --by Dana
  readings.py list FOLDER              what is still open

Marks:  [?Kampen] one doubtful reading   [Kampen|Kempen] two or more   [illegible] cannot be read
The box is the word on the picture, as parts of its width and height: 0.31,0.52,0.12,0.03.
On the sheet the person reads first and sees the agent's readings only on request.
The words are kept in FOLDER/docs/readings.json. Python 3.10+, no packages, no network.
"""
import argparse
import base64
import datetime as dt
import html
import json
import re
import sys
from pathlib import Path

MARK = re.compile(r"\[(\?[^\[\]|]+|[^\[\]|]+(?:\|[^\[\]|]+)+|illegible)\]")
KINDS = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".webp": "webp", ".gif": "gif"}
STYLE = """body{font:17px/1.5 system-ui,sans-serif;max-width:900px;margin:auto;padding:20px;color:#222;background:#faf8f3}
section{background:#fff;border:1px solid #ccc;border-radius:8px;padding:16px;margin:20px 0}
canvas{display:block;max-width:100%;margin:8px 0;border:1px solid #ccc}
input,textarea,button{font:inherit;padding:6px;box-sizing:border-box}textarea{width:100%;height:8em}"""
SCRIPT = """for (const s of document.querySelectorAll('section')) {
  const img = new Image(), [x, y, w, h] = JSON.parse(s.dataset.box), [word, line] = s.querySelectorAll('canvas');
  const cut = (c, l, t, r, b, wide) => {
    l = Math.max(0, l); t = Math.max(0, t); r = Math.min(1, r); b = Math.min(1, b);
    const W = (r - l) * img.width, H = (b - t) * img.height, k = wide / W;
    c.width = wide; c.height = Math.max(1, H * k);
    c.getContext('2d').drawImage(img, l * img.width, t * img.height, W, H, 0, 0, c.width, c.height);
  };
  img.onload = () => {
    cut(word, x - w / 4, y - h / 2, x + w * 5 / 4, y + h * 3 / 2, 600);
    cut(line, 0, y - h, 1, y + h * 2, 1700);
  };
  img.src = IMAGES[s.dataset.image];
}
const out = document.querySelector('textarea');
document.oninput = e => {
  if (e.target === out) return;
  out.value = [...document.querySelectorAll('section')].filter(s => s.querySelector('input').value.trim())
    .map(s => 'Word ' + s.dataset.id + ': ' + s.querySelector('input').value.trim()).join('\\n');
};"""


def load(folder):
    path = Path(folder) / "docs" / "readings.json"
    return path, json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def save(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def add(a):
    marks = MARK.findall(a.line)
    if len(marks) != 1:
        return f"The line needs exactly one mark: [?word], [one|two] or [illegible]. It has {len(marks)}. Add one word at a time."
    image = Path(a.folder) / a.image
    if image.suffix.lower() not in KINDS or not image.is_file():
        return f"{image}: needs a jpg, png, webp or gif inside the project. Save a copy of a TIFF or PDF page as png."
    try:
        box = [float(n) for n in a.box.split(",")]
        x, y, w, h = box
        if not (x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= 1.001 and y + h <= 1.001):
            raise ValueError
    except ValueError:
        return "--box is x,y,width,height, each from 0 to 1, as parts of the whole picture"
    path, rows = load(a.folder)
    rows.append({"id": len(rows) + 1, "source": a.source, "image": a.image, "box": box, "line": a.line,
                 "readings": [] if marks[0] == "illegible" else sorted(m.strip("? ") for m in marks[0].split("|"))})
    save(path, rows)
    print(f"Word {len(rows)} is open. Next: readings.py sheet")


def sheet(a):
    rows = [r for r in load(a.folder)[1] if "reading" not in r]
    if not rows:
        return "No open words."
    images, cards, e = {}, [], html.escape
    for r in rows:
        file = Path(a.folder) / r["image"]
        if not file.is_file():
            return f"Word {r['id']}: {file} is gone"
        images[r["image"]] = f"data:image/{KINDS[file.suffix.lower()]};base64,{base64.b64encode(file.read_bytes()).decode()}"
        guesses = " or ".join(map(e, r["readings"])) or "none, it could not read the word"
        cards.append(f'<section data-id="{r["id"]}" data-image="{e(r["image"])}" data-box="{r["box"]}">'
                     f'<h2>Word {r["id"]}</h2><canvas></canvas><p>The whole line. Compare the letters:</p><canvas></canvas>'
                     f'<label>What do you read? <input dir="auto"></label>'
                     f'<details><summary>After you have read it: what the agent saw</summary>'
                     f'<p>{guesses}</p><p>{e(r["line"])}</p><p>Source {e(r["source"])}</p></details></section>')
    out = Path(a.folder) / "readings.html"
    out.write_text('<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                   f"<title>Words to read</title><style>{STYLE}</style><h1>Words to read</h1>"
                   "<p>Write what the ink says, letter by letter, not what would make sense. "
                   "If you cannot read it, write: illegible.</p>" + "".join(cards) +
                   "<h2>Your answers</h2><p>Copy this and give it to the agent.</p><textarea readonly></textarea>"
                   f"<script>const IMAGES={json.dumps(images)};{SCRIPT}</script></html>", encoding="utf-8")
    print(f"{out}: {len(rows)} words. It holds the scans, so share it only with someone who may see them.")


def settle(a):
    path, rows = load(a.folder)
    row = next((r for r in rows if r["id"] == a.id), None)
    if not row:
        return f"No word {a.id}"
    if "reading" in row:  # the old answer stays: a correction keeps both readings
        row.setdefault("earlier", []).append({k: row[k] for k in ("reading", "by", "date")})
    row.update(reading=a.reading, by=a.by, date=dt.date.today().isoformat())
    save(path, rows)
    print(f"Word {a.id}: {a.reading}. Put it in the log and the source note, with who read it.")


def show(a):
    for r in load(a.folder)[1]:
        if "reading" not in r:
            print(f"{r['id']}. {r['source']}, {r['image']}: {r['line']}")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="do", required=True)
    for name, run in (("add", add), ("sheet", sheet), ("settle", settle), ("list", show)):
        s = sub.add_parser(name)
        s.set_defaults(run=run)
        s.add_argument("folder")
        if name == "add":
            for option, about in (("image", "path inside the project"), ("box", "x,y,width,height, 0 to 1"),
                                  ("line", "the line as read, with one mark"), ("source", "source id, such as S4")):
                s.add_argument("--" + option, required=True, help=about)
        if name == "settle":
            s.add_argument("id", type=int)
            s.add_argument("reading", help='what the person read, or "illegible"')
            s.add_argument("--by", required=True, help="the person who read it, never an agent")
    a = p.parse_args(argv)
    problem = a.run(a)
    if problem:
        print(problem, file=sys.stderr)
    return 1 if problem else 0


if __name__ == "__main__":
    sys.exit(main())
