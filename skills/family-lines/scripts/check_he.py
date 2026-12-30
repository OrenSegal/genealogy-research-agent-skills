#!/usr/bin/env python3
"""Lists text on a finished page with no Hebrew, Hebrew that nothing uses, and errors of the page. Opens the files in Chrome, with no network.

  uv run --with playwright python check_he.py HE.json PAGE.html [PAGE.html ...] [--later TEXT ...]

--later: a text that shows only after a click, so it is not "unused".
"""
import argparse
import json
import sys
from pathlib import Path


def look(pages):
    from playwright.sync_api import sync_playwright
    errors, miss, used = [], [], set()
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        for f in pages:
            tab = browser.new_page()
            tab.on("pageerror", lambda e: errors.append(str(e)))
            tab.goto(f.resolve().as_uri(), wait_until="domcontentloaded")
            # each card is made when its person is selected
            tab.evaluate("document.querySelectorAll('.p,.w').forEach(b=>b.dispatchEvent(new MouseEvent('click',{bubbles:true})))")
            m, u = tab.evaluate("[[...heLog.miss],[...heLog.used]]")
            miss += m
            used |= set(u)
        browser.close()
    return errors, miss, used


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("he", type=Path)
    ap.add_argument("pages", type=Path, nargs="+")
    ap.add_argument("--later", action="append", default=[])
    a = ap.parse_args()
    table = json.loads(a.he.read_text(encoding="utf-8"))
    errors, miss, used = look(a.pages)
    stale = [k for k in table if k not in used and k not in a.later]
    print("errors", errors, "\nno Hebrew", miss, "\nnot used", stale)
    return bool(errors or miss or stale)


if __name__ == "__main__":
    sys.exit(main())
