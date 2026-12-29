"""Offline tests. python3 -m unittest discover -s tests"""
import copy, contextlib, http.server, io, json, os, re, subprocess, sys, tempfile, threading, unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "family-lines"
sys.dont_write_bytecode = True
sys.path[:0] = [str(SKILL / "scripts"), str(ROOT / "tools")]
import catalog, family, lookup, page  # noqa: E402

TREE = json.loads((ROOT / "examples" / "tree.json").read_text(encoding="utf-8"))


def quiet(f, *args):
    out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    with contextlib.redirect_stdout(out):
        code = f(*args)
    out.seek(0)
    return code, out.read()


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.tree = copy.deepcopy(TREE)
        self.by = {p["id"]: p for p in self.tree["people"]}

    def file(self):
        (self.dir / "tree.json").write_text(json.dumps(self.tree), encoding="utf-8")
        return self.dir / "tree.json"


class Page(Base):
    def build(self, *extra):
        out = self.dir / "site"
        with mock.patch.object(sys, "argv", ["page.py", str(self.file().parent), str(out), *extra]):
            self.assertEqual(quiet(page.main)[0], 0)
        return {f.name: f.read_text(encoding="utf-8") for f in out.iterdir()}

    def test_a_living_person_is_on_the_page_only_when_asked(self):
        self.assertNotIn("Dana", "".join(self.build().values()))
        self.assertIn("Dana Almasi", self.build("--with-living")["tree.js"])

    def test_a_living_name_in_an_added_file_stops_the_build(self):
        (self.file().parent / "story.js").write_text("window.FAMILY={...window.FAMILY,events:[['1990','Dana is born','','f',[]]]}")
        with mock.patch.object(sys, "argv", ["page.py", str(self.file().parent), str(self.dir / "site")]):
            self.assertEqual(quiet(page.main)[0], 1)
        self.assertFalse((self.dir / "site").exists())
        self.assertIn("Dana is born", self.build("--with-living")["story.js"])

    def test_a_guess_stays_a_guess_and_a_disproved_parent_is_left_out(self):
        self.tree["links"].append({"child": "P5", "parent": "P4", "kind": "birth", "grade": "disproved", "why": "x"})
        data = page.from_tree(self.tree)
        self.assertEqual(data["grades"]["P5"], {"P6": "g"})
        self.assertIn(["P3", "P4", ["P2"]], data["families"])

    def test_an_update_lists_only_what_changed(self):
        shell, record = "<title>T</title><p>One</p>", self.dir / "published.json"
        first = page.build(self.dir / "s", shell, {"a.js": "1", "b.js": "2"})
        record.write_text(json.dumps(first))
        second = page.build(self.dir / "s", shell, {"a.js": "1", "b.js": "3"})
        self.assertEqual(page.changed(second, record), (["b.js"], []))
        (self.dir / "s" / "notes.txt").write_text("mine")
        with self.assertRaises(SystemExit):
            page.build(self.dir / "s", shell, {"a.js": "1", "b.js": "3"})

    def test_hebrew_of_another_page_stays_out(self):
        table = {"One": "\u05d0", "A private question": "\u05d1"}
        self.assertEqual(page.hebrew(table, "<p>One</p>"), {"One": "\u05d0"})


class Family(Base):
    def test_example_is_clean_and_nothing_above_a_relatives_word_is_proven(self):
        self.assertEqual(family.structure(self.tree), [])
        level, holds, weak = family.proven(self.tree)
        self.assertEqual([i for i in level if holds[i]], ["P1", "P2"])
        self.assertFalse(holds["P5"], "a grade A link above a Bf link is not proven")
        self.assertEqual((weak[0][0], weak[0][2]["parent"]), (3, "P3"))

    def error(self, change, expect):
        change(self)
        self.assertIn(expect, " ".join(family.structure(self.tree)))

    def test_a_relatives_word_or_an_online_tree_is_never_grade_b(self):
        for source in ("S3", "S4"):
            self.error(lambda t: t.tree["links"][1].update(grade="B", sources=[source]), "no source is a record")

    def test_grade_a_needs_an_image(self):
        self.error(lambda t: t.tree["links"][3].update(sources=["S2"]), "no source was read as an image")

    def test_told_is_not_documented(self):
        self.error(lambda t: t.by["P2"]["facts"][0].update(mark="d"), "not a record")

    def test_cycle_and_third_parent(self):
        link = {"why": "x", "grade": "D", "settles": "x"}
        self.tree["links"] += [{**link, "child": "P6", "parent": "P2"}, {**link, "child": "P2", "parent": "P6"}]
        text = " ".join(family.structure(self.tree))
        self.assertIn("own ancestor", text)
        self.assertIn("3 birth parents", text)

    def test_dead_needs_a_reason(self):
        self.error(lambda t: t.by["P2"].update(facts=[]), "marked dead, but")

    def test_date_conflicts(self):
        self.by["P4"]["facts"][0]["date"] = "1870"
        self.by["P3"]["facts"].append({"type": "death", "date": "1929", "mark": "d", "source": "S1"})
        text = " ".join(family.dates(self.tree))
        self.assertIn("over 52", text)
        self.assertIn("born after the parent died", text)

    def test_a_vague_date_is_not_a_conflict(self):
        self.by["P4"]["facts"][0]["date"] = "about 1878"
        self.assertEqual(family.dates(self.tree), [])

    def test_shared_copy_has_no_living_person(self):
        self.by["P1"]["facts"] = [{"type": "birth", "date": "1961-07-09", "place": "Leeds", "mark": "f", "source": "S3"}]
        for name in ("out.json", "out.ged"):
            self.assertEqual(quiet(family.share, self.file(), self.dir / name)[0], 0)
            text = (self.dir / name).read_text(encoding="utf-8")
            for secret in ("Dana", "1961", "Leeds", "Nora"):
                self.assertNotIn(secret, text)
            self.assertIn("Bodrogfalva", text)
        # a second opinion from the bundled checker, which we did not write
        r = subprocess.run([sys.executable, "-B", str(SKILL / "scripts/lookup.py"), "gps_proof_cli",
                            "verify-gedcom-privacy", "--file", "out.ged", "--living-names", "Dana Almasi"],
                           cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_unknown_status_counts_as_living(self):
        self.by["P2"].update(status="unknown", facts=self.by["P2"]["facts"][:1])
        self.assertIn("P2", family.public(self.tree)[0])

    def test_a_living_name_inside_a_fact_stops_the_export(self):
        for text in ("house of Dana", "Dana Almasi's album"):
            self.by["P3"]["facts"][0]["place"] = text
            code, out = quiet(family.share, self.file(), self.dir / "out.json")
            self.assertEqual(code, 1, out)
            self.assertFalse((self.dir / "out.json").exists())

    def test_init_keeps_existing_files(self):
        (self.dir / "doubts.md").write_text("mine")
        quiet(family.init, self.dir)
        self.assertEqual((self.dir / "doubts.md").read_text(), "mine")
        self.assertEqual(family.structure(json.loads((self.dir / "tree.json").read_text())), [])

    def test_a_zero_without_a_control_is_not_logged_as_read(self):
        def log(*more):
            args = ["family.py", "log", str(self.dir), "--site", "Index", "--query", "Almasi", "--read", "all", *more]
            with mock.patch.object(sys, "argv", args):
                return quiet(family.main)[0]
        self.assertEqual(log("--status", "read"), 1)
        self.assertEqual(log("--status", "partial"), 0)
        self.assertEqual(log("--status", "read", "--control", "Varga: 14 rows"), 0)
        text = (self.dir / "docs/results.md").read_text()
        self.assertIn("### 2. Index", text)
        self.assertIn("a zero proves nothing", text)


class Site(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_GET(self):
        Site.seen.append((self.path, self.headers["User-Agent"]))
        code = int(self.path.strip("/").split("/")[1])
        self.send_response(code)
        if code == 302:
            self.send_header("Location", "http://localhost:1/page")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


class Gate(Base):
    def setUp(self):
        super().setUp()
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url, Site.seen = f"http://127.0.0.1:{server.server_port}/api/", []
        for p in (mock.patch.object(lookup, "APIS", ("127.0.0.1/api/",)),
                  mock.patch.object(lookup.time, "sleep"),
                  mock.patch.object(urllib.request.OpenerDirector, "open", urllib.request.OpenerDirector.open),
                  mock.patch.dict(os.environ, {"GENEALOGY_CLOSED_SITES": str(self.dir / "closed.json")})):
            p.start()
            self.addCleanup(p.stop)
        lookup.guard()

    def get(self, code):
        request = urllib.request.Request(self.url + str(code), headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request) as r:
            return r.read()

    def stopped(self, code, then):
        with self.assertRaises(lookup.Stop) as stop:
            self.get(code)
        self.assertEqual(stop.exception.code, then)

    def test_an_api_answers_and_sees_an_honest_agent(self):
        self.assertEqual(self.get(200), b"{}")
        self.assertEqual(Site.seen[0][1], lookup.AGENT)

    def test_a_refusal_closes_the_site_for_the_next_agent(self):
        for code, until in ((429, True), (403, False)):
            lookup.save({})
            self.stopped(code, 4)
            self.assertEqual("until" in lookup.closed()["127.0.0.1"], until)
            before = len(Site.seen)
            self.stopped(200, 4)
            self.assertEqual(len(Site.seen), before, "a closed site was asked again")

    def test_too_many_requests_ends_the_next_day(self):
        lookup.save({"127.0.0.1": {"since": "2020-01-01", "why": "HTTP 429", "until": "2020-01-02"}})
        self.assertEqual(self.get(200), b"{}")

    def test_a_missing_page_does_not_close_the_site(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.get(404)
        self.assertEqual(lookup.closed(), {})

    def test_a_redirect_to_a_page_for_people_stops(self):
        self.stopped(302, 3)

    def test_only_published_apis(self):
        with mock.patch.object(lookup, "APIS", REAL_APIS):
            for url in ("https://www.familysearch.org/ark:/61903/1", "https://catalog.archives.gov/proxy/v3/records",
                        "https://archive.org.evil.example/advancedsearch.php", "file:///etc/hosts",
                        "https://user@evil.example/archive.org/advancedsearch.php"):
                self.assertFalse(lookup.is_api(url), url)
            self.assertTrue(lookup.is_api("https://archive.org/advancedsearch.php?q=x"))


    def test_the_scripts_can_lock_on_windows(self):
        with mock.patch.dict(sys.modules, {"fcntl": None}), mock.patch("builtins.open", open):
            lookup.windows()
            import fcntl
            with open("/tmp/family-lines-test.lock", "a+") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
            self.assertEqual(Path(f.name).parent, Path(tempfile.gettempdir()))
        Path(f.name).unlink()


REAL_APIS = lookup.APIS


class Repo(unittest.TestCase):
    def test_catalog_matches_the_scripts(self):
        self.assertEqual(json.loads(lookup.CATALOG.read_text(encoding="utf-8")), catalog.build())

    def test_every_offline_script_starts(self):
        for name in ("family.py", "lookup.py"):
            r = subprocess.run([sys.executable, "-B", str(SKILL / "scripts" / name), "--help"], capture_output=True)
            self.assertEqual(r.returncode, 0, name)

    def test_skill_file_follows_the_open_format(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        head = dict(re.findall(r"^([a-z-]+): (.+)$", text.split("---")[1], re.M))
        self.assertEqual(head["name"], SKILL.name)
        self.assertLessEqual(len(head["description"]), 1024)
        self.assertLessEqual(len(head.get("compatibility", "")), 500)
        self.assertLessEqual(set(head), {"name", "description", "license", "compatibility", "metadata", "allowed-tools"})
        self.assertLess(len(text.splitlines()), 500)

    def test_links_and_file_names_in_the_text_exist(self):
        for page in [*ROOT.glob("*.md"), *SKILL.rglob("*.md")]:
            text = page.read_text(encoding="utf-8")
            for target in re.findall(r"\]\((?!https?:|#|mailto:)([^)#]+)", text):
                self.assertTrue((page.parent / target).exists(), f"{page.name}: {target}")
            for target in re.findall(r"`((?:references|scripts)/[\w./-]+)`", text):
                self.assertTrue((SKILL / target).exists(), f"{page.name}: {target}")

    def test_the_credited_scripts_keep_their_licence(self):
        for name in ("LICENSE", "NOTICE"):
            self.assertTrue((lookup.VENDOR / name).is_file())
        for script in lookup.VENDOR.glob("*.py"):
            self.assertIn("Copyright", script.read_text(encoding="utf-8")[:600], script.name)


if __name__ == "__main__":
    unittest.main()
