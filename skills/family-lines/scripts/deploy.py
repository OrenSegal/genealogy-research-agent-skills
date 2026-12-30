#!/usr/bin/env python3
"""Put a built family page on Cloudflare, and only while a visitor who is not signed in cannot open it.

  deploy.py CONFIG --empty     the first time: an empty page, so that sign-in can be turned on before any name is up
  deploy.py CONFIG ADDRESS     the real page. ADDRESS is https://NAME.ACCOUNT.workers.dev, with the NAME of CONFIG

Two ways to keep strangers out: Cloudflare Access, or hosting/gate.js, which asks for one family password and needs no card.
CONFIG is a wrangler.json with "name" and "assets": {"directory": ...}, in the private project. The steps in the dashboard:
references/page.md, "Put it on the web". It asks the address as a stranger before and after the upload. Needs npx and your own login.
"""
import json
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


def closed(url, files):
    """True only when the page and each file send a stranger to the sign-in of Cloudflare Access, or answer 401 as gate.js does. Any other answer counts as open."""
    for name in ("", *files):
        try:
            # Cloudflare turns away the default name of Python (403, error 1010), and then the answer says nothing about the sign-in
            ask = urllib.request.Request(url.rstrip("/") + "/" + urllib.parse.quote(name), headers={"User-Agent": "family-lines-deploy-check"})
            urllib.request.build_opener(Stay).open(ask, timeout=20)
            return False
        except urllib.error.HTTPError as e:
            host = urllib.parse.urlparse(e.headers.get("Location") or "").hostname or ""
            if e.code != 401 and (e.code not in (302, 303) or not host.endswith(".cloudflareaccess.com")):
                return False
        except OSError:
            return False
    return True


def probes(site):
    """One file of each kind: a rule that covers the page and not its data, or not its photos, leaves the family open."""
    first = {}
    for f in sorted(p for p in site.rglob("*") if p.is_file() and not p.name.startswith(".")):
        first.setdefault(f.suffix, f.relative_to(site).as_posix())
    return list(first.values())


def upload(config, *more):
    r = subprocess.run(["npx", "wrangler", "deploy", "--config", str(config), *more], check=True, stdout=subprocess.PIPE, text=True)
    print(r.stdout)
    return set(re.findall(r"https://[\w.-]+\.workers\.dev", r.stdout))


def main():
    if len(sys.argv) != 3:
        return __doc__
    config, url = Path(sys.argv[1]).resolve(), sys.argv[2].rstrip("/")
    made = json.loads(config.read_text(encoding="utf-8"))
    way = made["assets"]
    if "main" in made and not (way.get("run_worker_first") is True and way.get("binding") == "ASSETS" and made.get("preview_urls") is False):
        return 'Stopped, nothing uploaded: with "main", CONFIG needs "preview_urls": false and, in "assets", "binding": "ASSETS" and "run_worker_first": true. Without them files go out past the gate'
    if url == "--empty":
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "index.html").write_text("<!DOCTYPE html><title>Soon</title>", encoding="utf-8")
            upload(config, "--assets", d)
        print("Now set the password: npx wrangler secret put PASSWORD --config CONFIG. Then open the address in a private window. It must ask for the password."
              if "main" in made else "Now turn on sign-in for all traffic, then open the address in a private window. It must ask for an email.")
        return 0
    site = (config.parent / made["assets"]["directory"]).resolve()
    if not (site / "index.html").exists():
        return f"Stopped, nothing uploaded: there is no built page in {site}"
    if not re.fullmatch(rf"https://{re.escape(made['name'])}\.[\w-]+\.workers\.dev", url):
        return f"Stopped, nothing uploaded: this is not the address of \"{made['name']}\" in {config.name}"
    if not closed(url, probes(site)):
        return f"Stopped, nothing uploaded: a stranger is not sent to the sign-in at {url}"
    if upload(config) != {url} or not closed(url, probes(site)):
        return f"DANGER: the page is open to strangers, or it went to another address than {url}. Turn off the workers.dev address in the dashboard now."
    print("Uploaded, and closed to strangers.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
