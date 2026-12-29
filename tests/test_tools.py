"""Offline tests. python3 -m unittest discover -s tests"""
import copy, contextlib, http.server, io, json, os, re, subprocess, sys, tempfile, threading, time, unittest
import urllib.request, urllib.response
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "family-lines"
sys.dont_write_bytecode = True
sys.path[:0] = [str(SKILL / "scripts"), str(ROOT / "tools")]
import archives, catalog, family, gedcom, lookup, page, readings  # noqa: E402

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

    def test_the_page_asks_nothing_of_the_internet(self):
        site = self.build()
        for n in ("index.html", "engine.css"):
            self.assertNotRegex(site[n].replace("http://www.w3.org", ""), r"https?://", n)

    def test_settings_change_the_page_and_a_wrong_one_stops_it(self):
        home = self.file().parent
        (home / "page.json").write_text(json.dumps({"title": "Almasi & co", "sections": ["timeline", "known"], "accent": "#2f5d3a",
                                                    "lines": ["#112233"], "fonts": {"headings": "Palatino"}, "words": {"timeline": ["Years <1>", ""]}}))
        (home / "page.css").write_text("h1{letter-spacing:1px}")
        site = self.build()
        html = site["index.html"]
        self.assertIn("<h1>Almasi &amp; co</h1>", html)
        self.assertIn("<h2>Years &lt;1&gt;</h2>", html)
        self.assertLess(html.index('id="tree-top"'), html.index('id="timeline"'))
        self.assertLess(html.index('id="timeline"'), html.index('id="known"'))
        self.assertIn("hidden", html[html.index('id="circle"') - 40:html.index('id="circle"')])
        self.assertIn("--brick:light-dark(#2f5d3a", site["engine.css"])
        self.assertTrue(site["engine.css"].rstrip().endswith("h1{letter-spacing:1px}"))
        self.assertIn("#112233", site["tree.js"])
        for wrong in ({"colour": "x"}, {"accent": "red"}, {"accent": "#ffee88"}, {"sections": ["globe"]}, {"fonts": {"text": "x;}"}}, {"round": True}):
            with self.subTest(wrong), self.assertRaises(SystemExit):
                page.settings(json.dumps(wrong))

    def test_a_living_name_in_the_settings_stops_the_build(self):
        (self.file().parent / "page.json").write_text('{"title": "The tree of Dana Almasi"}')
        with mock.patch.object(sys, "argv", ["page.py", str(self.dir), str(self.dir / "site")]):
            self.assertEqual(quiet(page.main)[0], 1)

    def test_the_page_says_what_is_proven_and_asks_only_about_people_it_may_name(self):
        html = self.build()["index.html"]
        self.assertIn("named of 2<", html)
        self.assertIn("Who were the parents of Peter Almasi?", html)
        self.assertNotIn("parents of Living", html)
        self.assertNotIn("parents of Private", self.build("--wide")["index.html"])

    def test_the_map_knows_only_the_places_of_people_that_it_may_show(self):
        self.tree["places"]["Hiddenham"] = [51.5, 0.1]
        self.by["P1"]["facts"] = [{"type": "birth", "date": "1990", "place": "Hiddenham", "mark": "d", "source": "S5"}]
        shared = "".join(self.build().values())
        self.assertIn('"Bodrogfalva":["Bodrogfalva",48.29,21.44]', shared)
        self.assertNotIn("Hiddenham", shared)
        self.assertIn('"Hiddenham":["Hiddenham",51.5,0.1]', self.build("--with-living")["tree.js"])

    def test_a_place_needs_two_numbers_and_one_beyond_the_outline_is_named(self):
        self.assertEqual(family.structure(self.tree), [])
        for wrong in ([48.29], ["48", "21"], [95, 0], [True, 1], "48,21"):
            with self.subTest(wrong):
                self.assertTrue(family.structure({**self.tree, "places": {"Bodrogfalva": wrong}}))
        self.assertTrue(family.structure({**self.tree, "places": ["Bodrogfalva"]}))
        self.assertEqual(page.off_map({"places": {"Bodrogfalva": [48, 21], "Southport": [-34, -58]}}), ["Southport"])

    def test_hebrew_of_another_page_stays_out(self):
        table = {"One": "\u05d0", "A private question": "\u05d1"}
        self.assertEqual(page.hebrew(table, "<p>One</p>"), {"One": "\u05d0"})


class Family(Base):
    def test_agents_that_start_together_share_out_the_work(self):
        self.file()
        quiet(family.init, self.dir)
        run = lambda *a: subprocess.Popen([sys.executable, str(SKILL / "scripts/family.py"), *a], stdout=subprocess.PIPE, text=True, encoding="utf-8")
        jobs = [run("take", str(self.dir), "--as", f"W{n}") for n in range(5)]
        jobs += [run("log", str(self.dir), "--site", f"S{n}", "--query", "q", "--read", "all", "--status", "partial") for n in range(8)]
        for j in jobs:
            j.communicate()
        held = family.claims(self.dir)
        self.assertEqual(len(held), len({who for who, _, _ in held.values()}))
        self.assertIn("P2", held)
        self.assertEqual(sorted(int(e["n"]) for e in family.searches(self.dir)), list(range(1, 9)))
        self.assertFalse((self.dir / ".lock").exists())

    def test_a_claim_is_refused_given_back_and_goes_stale(self):
        self.file()
        quiet(family.init, self.dir)
        self.assertEqual(quiet(family.take, self.dir, "A", None, "https://Site.example/x")[0], 0)
        self.assertEqual(quiet(family.take, self.dir, "B", None, "site.example")[0], 1)
        code, order = quiet(family.take, self.dir, "A", "P2", None)
        self.assertIn("Settles it", order)
        self.assertIn("docs/inbox/A.md", order)
        self.assertIn("TAKEN by A", quiet(family.following, self.dir, 5)[1])
        self.assertEqual(quiet(family.drop, self.dir, "B", "P2", None)[0], 1)
        self.assertEqual(quiet(family.drop, self.dir, "A", None, "site.example")[0], 0)
        self.assertEqual(list(family.claims(self.dir)), ["P2"])
        lanes = self.dir / "docs/lanes.md"
        lanes.write_text(re.sub(r"\d{4}-\d\d-\d\d", "2020-01-01", lanes.read_text()))
        self.assertEqual(quiet(family.take, self.dir, "B", "P2", None)[0], 0)
        (self.dir / "closed-sites.json").write_text('{"shut.example": {}}')
        self.assertIn("closed", quiet(family.take, self.dir, "B", None, "shut.example")[1])

    def test_a_disproved_father_and_his_family_stay_in_the_tree_and_leave_every_copy(self):
        dead = lambda i, n: {"id": i, "name": n, "status": "dead", "facts": [{"type": "death", "date": "1890", "mark": "f", "source": next(iter(self.tree["sources"]))}]}
        self.tree["people"] += [dead("P8", "Samu Wrong"), dead("P9", "Lena Wrong")]
        self.tree["links"] += [{"child": "P5", "parent": "P8", "kind": "birth", "grade": "disproved", "why": "x"},
                               {"child": "P8", "parent": "P9", "kind": "birth", "grade": "D", "why": "x", "settles": "x"}]
        self.assertEqual(family.strays(self.tree), {"P8", "P9"})
        out, _, problems = family.shareable(self.tree)
        self.assertFalse(problems)
        self.assertNotIn("Wrong", json.dumps(out))
        self.assertNotIn("P9", json.dumps(out["links"]))
        self.assertEqual(len(out["people"]), len(self.tree["people"]) - 2)
        self.file()
        for extra in ([], ["--with-living"]):
            with mock.patch.object(sys, "argv", ["page.py", str(self.dir), str(self.dir / "site"), *extra]):
                self.assertEqual(quiet(page.main)[0], 0)
            self.assertNotIn("Wrong", (self.dir / "site/tree.js").read_text(encoding="utf-8"))

    def test_whoever_claims_a_site_hears_what_others_learned_there(self):
        self.file()
        quiet(family.init, self.dir)
        self.assertIn("robots.txt", quiet(family.take, self.dir, "A", None, "site.example")[1])
        with mock.patch.object(sys, "argv", ["family.py", "log", str(self.dir), "--site", "https://site.example/", "--query", "births, Varga", "--read", "all",
                                             "--status", "partial", "--control", "FAILED, births are broken", "--file", "docs/inbox/A.md"]):
            quiet(family.main)
        quiet(family.drop, self.dir, "A", None, "site.example")
        said = quiet(family.take, self.dir, "B", None, "site.example")[1]
        self.assertIn("births are broken", said)
        self.assertNotIn("robots.txt", said)

    def test_another_file_is_compared_and_nothing_changes(self):
        before = self.file().read_bytes()
        other = copy.deepcopy(self.tree)
        other["people"].append({"id": "P9", "name": "Berta Almasi", "surname": "Almasi", "status": "dead",
                                "facts": [{"type": "birth", "date": "1861", "mark": "g"}, {"type": "death", "date": "1900", "mark": "g"}]})
        other["links"].append({"child": "P9", "parent": "P5", "kind": "birth", "grade": "D", "why": "x", "settles": "x"})
        next(f for f in next(p for p in other["people"] if p["id"] == "P2")["facts"] if f["type"] == "death")["date"] = "1999"
        (self.dir / "o.ged").write_text(gedcom.write(other, family.MARKS)[0], encoding="utf-8")
        code, said = quiet(family.compare, self.dir, self.dir / "o.ged")
        self.assertEqual(code, 0)
        self.assertIn("Berta Almasi, child of Jakab Almasi (P5)", said)
        self.assertIn("Peter Almasi (P2): death 1999 there", said)
        self.assertEqual((self.dir / "tree.json").read_bytes(), before)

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

    def test_the_brief_shows_what_is_open_and_finds_old_searches(self):
        quiet(family.init, self.dir)
        self.file()
        with (self.dir / "doubts.md").open("a") as f:
            f.write("| 1 | Which Mor? | one | two | one | his marriage |\n")
        for name in ("Almasi", "Varga"):
            with mock.patch.object(sys, "argv", ["family.py", "log", str(self.dir), "--site", "Index", "--query", name,
                                                 "--read", "all", "--status", "partial"]):
                quiet(family.main)
        out = quiet(family.brief, self.dir, [])[1]
        for text in ("Proven ancestors: 1 of 5", "Peter Almasi to Mor Almasi", "2 entries", "Open doubts: 1",
                     "Claimed now: 0", "Rulings by the owner"):
            self.assertIn(text, out)
        self.assertNotIn("Which record", out)
        out = quiet(family.brief, self.dir, ["varga"])[1]
        self.assertIn("### 2.", out)
        self.assertNotIn("### 1.", out)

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
        code = int(self.path.strip("/").split("/")[1][:3])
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
                  mock.patch.object(lookup, "is_api", lambda url: url.startswith("http://127.0.0.1")),
                  mock.patch.dict(os.environ, {"GENEALOGY_CLOSED_SITES": str(self.dir / "closed.json"),
                                               "GENEALOGY_TREE": str(self.dir / "tree.json")})):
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

    def test_a_living_persons_name_is_never_sent(self):
        self.file()
        self.stopped("200?q=Dana%20Almasi", 5)
        self.stopped("200?q=almasi&given=DANA", 5)
        self.assertEqual(Site.seen, [])
        self.assertEqual(self.get("200?q=Peter+Almasi"), b"{}")
        with mock.patch.object(lookup, "LIVING_OK", True):
            self.assertEqual(self.get("200?q=Dana+Almasi"), b"{}")
        (self.dir / "tree.json").write_text("{broken")
        self.stopped("200?q=x", 5)

    def test_only_published_apis(self):
        with mock.patch.object(lookup, "APIS", REAL_APIS), mock.patch.object(lookup, "is_api", REAL_CHECK):
            self.assertFalse(lookup.is_api("http://archive.org/advancedsearch.php?q=x"), "not encrypted")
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


class Keys(Base):
    """What leaves the computer, seen one step before the network."""

    def setUp(self):
        super().setUp()
        self.sent, self.reply = [], {}
        env = self.dir / ".env"
        env.write_text("# mine\n" + "".join(f'{k[0]}="secret-{k[0]}"\n' for k in lookup.KEYS.values()))

        def send(_, request, data=None, *args, **kwargs):
            self.sent.append((request.full_url, dict(request.headers), dict(request.unredirected_hdrs)))
            body = self.reply if isinstance(self.reply, bytes) else json.dumps(self.reply).encode()
            return urllib.response.addinfourl(io.BytesIO(body), {}, request.full_url, 200)

        for p in (mock.patch.object(lookup, "pace"), mock.patch.object(urllib.request.OpenerDirector, "open", send),
                  mock.patch.dict(os.environ, {"GENEALOGY_CLOSED_SITES": str(self.dir / "closed.json"),
                                               "GENEALOGY_ENV": str(env)})):
            p.start()
            self.addCleanup(p.stop)

    def run_it(self, *argv):
        with contextlib.redirect_stderr(io.TextIOWrapper(io.BytesIO(), encoding="utf-8")) as err:
            code, out = quiet(archives.main, list(argv))
            err.seek(0)
            return code, out + err.read()

    def test_a_key_goes_only_to_its_own_site_and_not_on_a_redirect(self):
        lookup.guard()
        for host, (name, where, _) in lookup.KEYS.items():
            path = next(a for a in lookup.APIS if a.startswith(host + "/"))
            answer = urllib.request.urlopen(f"https://{path}?wskey=api2demo")
            url, headers, once = self.sent[-1]
            self.assertIn("secret-" + name, url + str(once))
            self.assertEqual(str(self.sent[-1]).count("secret-"), 1)
            self.assertNotIn("secret", str(headers) + answer.url)
        urllib.request.urlopen("https://api.openarch.nl/x")
        self.assertNotIn("secret", str(self.sent[-1]))
        with self.assertRaises(lookup.Stop):
            urllib.request.urlopen("http://www.loc.gov/x")

    def test_a_script_cannot_see_a_key(self):
        with mock.patch.dict(os.environ, {"EUROPEANA_API_KEY": "secret"}):
            lookup.guard()
            self.assertNotIn("EUROPEANA_API_KEY", os.environ)

    def test_the_list_of_keys_does_not_print_them(self):
        code, out = self.run_it("keys")
        self.assertEqual((code, out.count("have ")), (0, len(lookup.KEYS)))
        self.assertNotIn("secret", out)
        self.assertEqual(set(archives.ABOUT), {k[0] for k in lookup.KEYS.values()})

    def test_each_search_reads_its_answer(self):
        for name, reply in {
            "nara": {"body": {"hits": {"total": {"value": 9}, "hits": [{"_source": {"record": {"naId": 7, "title": "Roll"}}}]}}},
            "govinfo": {"count": 9, "results": [{"title": "Roll", "packageId": "P"}]},
            "dpla": {"count": 9, "docs": [{"sourceResource": {"title": ["Roll"], "date": [{"displayDate": "1890"}]}}]},
            "nypl": {"nyplAPI": {"response": {"numResults": "9", "result": {"title": "Roll"}}}},
        }.items():
            self.reply = reply
            code, out = self.run_it(name, "Almasi")
            self.assertEqual(code, 0, out)
            self.assertIn("Roll", out)
            self.assertIn("1 of 9", out)

    def test_a_page_or_an_unknown_shape_is_not_a_zero(self):
        for self.reply in (b"<html>", {}):
            for name in archives.SEARCH:
                code, out = self.run_it(name, "Almasi")
                self.assertEqual(code, 2, name)
                self.assertIn("not a zero", out)

    def test_no_key_no_request(self):
        (self.dir / ".env").write_text("")
        self.assertEqual(self.run_it("nara", "Almasi")[0], 2)
        self.assertEqual(self.sent, [])

    def test_the_sheets_of_a_map_come_in_order(self):
        self.reply = b'<L xmlns="x"><C><Key>m_10.jpg</Key></C><C><Key>m_2.jpg</Key></C></L>'
        out = self.run_it("maps", "--state", "Illinois", "--sheets", "m")[1]
        self.assertLess(out.index("m_2"), out.index("m_10"))


class Pace(Base):
    def test_the_wait_lasts_between_runs(self):
        with mock.patch.object(lookup.tempfile, "gettempdir", return_value=str(self.dir)), \
                mock.patch.object(lookup.time, "sleep") as sleep:
            lookup.pace("www.loc.gov")
            sleep.assert_not_called()
            lookup.pace("www.loc.gov")
            self.assertGreater(sleep.call_args[0][0], 4)


class Readings(Base):
    def run_it(self, *argv):
        with contextlib.redirect_stderr(io.TextIOWrapper(io.BytesIO(), encoding="utf-8")):
            return quiet(readings.main, [argv[0], str(self.dir), *argv[1:]])

    def add(self, line, box="0.1,0.1,0.2,0.1"):
        (self.dir / "s.png").write_bytes(b"scan")
        return self.run_it("add", "--image", "s.png", "--source", "S4", "--box", box, "--line", line)[0]

    def test_a_word_needs_a_mark_and_a_box_on_the_picture(self):
        for line in ("Johann Kempen", "[a|b] and [?c]"):
            self.assertEqual(self.add(line), 1, line)
        self.assertEqual(self.add("[?Kempen]", "310,520,40,20"), 1)
        for line in ("[?Kempen]", "[Kempen|Kampen]", "[illegible]"):
            self.assertEqual(self.add(line), 0, line)

    def test_the_person_reads_before_the_agents_readings_show(self):
        self.add("Johann [Kempen|Kampen] <b>")
        self.assertEqual(self.run_it("sheet")[0], 0)
        text = (self.dir / "readings.html").read_text(encoding="utf-8")
        before, after = text.split("<details>")
        self.assertNotIn("Kampen", before)
        self.assertIn("Kampen or Kempen", after)
        self.assertNotIn("<b>", after)

    def test_a_new_answer_keeps_the_old_one(self):
        self.add("[?Kempen]")
        for word in ("Kempen", "Kampen"):
            self.assertEqual(self.run_it("settle", "1", word, "--by", "Dana")[0], 0)
        row = readings.load(self.dir)[1][0]
        self.assertEqual((row["reading"], row["earlier"][0]["reading"]), ("Kampen", "Kempen"))


REAL_APIS, REAL_CHECK = lookup.APIS, lookup.is_api


class Import(Base):
    MESSY = "\r\n".join([
        "0 HEAD", "1 CHAR UTF-8", "0 @S1@ SOUR", "1 TITL Parish book of", "2 CONC  Bodrogfalva",
        "0 @I1@ INDI", "1 NAME Dana /Almasi/", "1 SEX F", "1 FAMC @F1@",
        "0 @I2@ INDI", "1 NAME P\u00e9ter <img src=x onerror=alert(1)> \"Peti\" /Almasi/", "1 SEX M", "1 BIRT", "2 DATE ABT 12 MAR 1860",
        "2 PLAC Bodrogfalva", "2 SOUR @S1@", "1 DEAT Y",
        "0 @I3@ INDI", "1 NAME Vilma //", "1 SEX F", "1 BIRT", "2 DATE BET 1861 AND 1863", "1 FAMC @F2@", "2 PEDI adopted",
        "0 @I4@ INDI", "1 NAME Mor /Varga/", "1 BIRT", "2 DATE @#DHEBREW@ 5 TSH 5590",
        "0 @I5@ INDI", "1 NAME Third /Parent/",
        "0 @F1@ FAM", "1 HUSB @I2@", "1 WIFE @I3@", "1 CHIL @I1@", "1 MARR", "2 DATE JUN 1885",
        "0 @F2@ FAM", "1 HUSB @I4@", "1 CHIL @I3@", "0 @F3@ FAM", "1 HUSB @I5@", "1 CHIL @I1@", "1 CHIL @I99@", "0 TRLR"])

    def bring(self, text=None, subject=None):
        (self.dir / "old.ged").write_bytes((text or self.MESSY).encode("utf-8-sig"))
        return quiet(family.bring, self.dir / "old.ged", self.dir / "new", subject)

    def test_an_imported_tree_is_whole_and_nothing_in_it_is_proven(self):
        code, out = self.bring()
        self.assertEqual(code, 0, out)
        tree = family.load(self.dir / "new/tree.json")
        self.assertEqual(family.structure(tree), [])
        by = {p["id"]: p for p in tree["people"]}
        self.assertEqual([by[i]["status"] for i in ("P1", "P2", "P3")], ["unknown", "dead", "dead"])
        self.assertEqual([f["date"] for f in by["P2"]["facts"] if "date" in f], ["about 1860-03-12", "1885-06"])
        self.assertEqual(by["P3"]["facts"][0]["date"], "between 1861 and 1863")
        self.assertIn("Hebrew calendar", by["P4"]["facts"][0]["date"])
        self.assertEqual({x["grade"] for x in tree["links"]}, {"D"})
        self.assertEqual({f["mark"] for p in tree["people"] for f in p["facts"]}, {"f"})
        self.assertEqual([x["kind"] for x in tree["links"] if x["child"] == "P3"], ["adoptive"])
        self.assertIn("Parish book of Bodrogfalva", by["P2"]["cites"])
        self.assertIn("Dana Almasi to Third Parent", (self.dir / "new/doubts.md").read_text(encoding="utf-8"))
        self.assertEqual(quiet(family.check, self.dir / "new/tree.json")[0], 0)

    def test_a_private_mark_other_names_and_an_adoption_are_kept(self):
        text = """0 HEAD\n0 @I1@ INDI\n1 NAME Ada /Rudd/\n1 NAME Ada /Rood/\n1 DEAT Y\n1 RESN confidential
0 @I2@ INDI\n1 NAME Ben /Rudd/\n1 DEAT Y\n1 NOTE long\n0 @I3@ INDI\n1 NAME Cy /Rudd/\n1 FAMC @F1@\n2 PEDI adopted
0 @F1@ FAM\n1 HUSB @I2@\n1 CHIL @I3@\n0 TRLR"""
        code, out = self.bring(text)
        tree = family.load(self.dir / "new/tree.json")
        self.assertEqual((family.alive(tree), tree["subject"], tree["people"][0]["names"]), ({"P1", "P3"}, "P3", ["Ada Rood"]))
        self.assertIn("NOTE 1", out)
        shared = json.dumps(family.shareable(tree)[0])
        self.assertNotIn("Ada", shared)
        quiet(family.share, self.dir / "new/tree.json", self.dir / "out.ged")
        self.assertIn("2 PEDI adopted", (self.dir / "out.ged").read_text())

    def test_a_marriage_goes_out_and_comes_back(self):
        self.by["P3"]["facts"].append({"type": "marriage", "date": "1911-06-18", "place": "Miskolc", "with": "P4", "mark": "d", "source": "S1"})
        quiet(family.share, self.file(), self.dir / "a.ged")
        self.bring((self.dir / "a.ged").read_text(encoding="utf-8"))
        wed = [f for p in family.load(self.dir / "new/tree.json")["people"] for f in p["facts"] if f["type"] == "marriage"]
        self.assertEqual([(f["date"], f["place"], f["with"]) for f in wed], [("1911-06-18", "Miskolc", "P4")])
        data = page.from_tree(self.tree)
        self.assertIn("Mor Almasi and Vilma Varga marry in Miskolc", [e[1] for e in data["events"]])
        self.assertEqual(sum("with" in f[1] for p in data["people"] for f in p["f"]), 2)

    def test_a_guess_in_our_own_export_stays_a_guess(self):
        quiet(family.share, self.file(), self.dir / "a.ged")
        self.bring((self.dir / "a.ged").read_text(encoding="utf-8"))
        marks = {p["name"]: {f["mark"] for f in p["facts"]} for p in family.load(self.dir / "new/tree.json")["people"]}
        self.assertEqual((marks["Simon Almasi"], marks["Mor Almasi"]), ({"g"}, {"f"}))

    def test_old_letters_are_refused(self):
        (self.dir / "old.ged").write_bytes(b"0 HEAD\n1 CHAR ANSEL\n0 @I1@ INDI\n1 NAME J\xe2ozsef\n")
        code, out = quiet(family.bring, self.dir / "old.ged", self.dir / "new", None)
        self.assertEqual(code, 1)
        self.assertIn("UTF-8", out)

    def test_an_import_never_replaces_a_tree(self):
        self.bring()
        before = (self.dir / "new/tree.json").read_bytes()
        self.assertEqual(self.bring(subject="Mor Varga")[0], 1)
        self.assertEqual((self.dir / "new/tree.json").read_bytes(), before)

    def test_the_start_can_be_named(self):
        self.assertEqual(self.bring(subject="Almasi")[0], 1)
        self.assertFalse((self.dir / "new/tree.json").exists())
        self.assertEqual(self.bring(subject="mor varga")[0], 0)
        self.assertEqual(family.load(self.dir / "new/tree.json")["subject"], "P4")

    def test_our_own_export_comes_back(self):
        quiet(family.share, self.file(), self.dir / "a.ged")
        self.bring((self.dir / "a.ged").read_text(encoding="utf-8"))
        quiet(family.share, self.dir / "new/tree.json", self.dir / "b.ged")
        text = lambda n: re.sub(r"2 NOTE .*", "", (self.dir / n).read_text(encoding="utf-8"))
        self.assertEqual(text("a.ged"), text("b.ged"))

    def test_a_date_survives_both_ways(self):
        for d in ("1884", "1884-05", "1884-05-03", "about 1884", "before 1884-05", "after 1884", "between 1884 and 1886-02"):
            self.assertEqual(gedcom.date_in(gedcom.date_out(d)), d)

    def test_a_name_from_a_file_cannot_run_on_the_page(self):
        self.bring()
        data = json.dumps(page.from_tree(family.load(self.dir / "new/tree.json")), ensure_ascii=False)
        self.assertIn("onerror", data)
        self.assertNotRegex(data, r'<|>|\\"')


class Living(Base):
    """Each of these once put a living person in a shared copy."""

    def names(self, wide=False):
        out, _, problems = family.shareable(self.tree, wide)
        return json.dumps(problems or out)

    def test_a_guess_never_makes_a_person_dead(self):
        for fact in ({"type": "death", "mark": "g"}, {"type": "birth", "date": "1800", "mark": "g"}):
            self.by["P1"].update(status="unknown", facts=[fact])
            self.assertNotIn("Dana", self.names())

    def test_conflicting_or_open_dates_mean_living(self):
        birth = lambda d: {"type": "birth", "date": d, "mark": "f", "source": "S3"}
        for facts in ([birth("1880"), birth("1971")], [birth("after 1900")], [birth("before 1990")]):
            self.by["P1"].update(status="unknown", facts=facts)
            self.assertNotIn("Dana", self.names())

    def test_a_parent_of_someone_born_long_ago_is_dead(self):
        self.by["P6"].update(status="unknown", facts=[])
        self.assertNotIn("P6", family.alive(self.tree))

    def test_an_id_that_is_a_name_is_replaced(self):
        for x in self.tree["links"]:
            x["child"] = "dana" if x["child"] == "P1" else x["child"]
        self.by["P1"]["id"] = self.tree["subject"] = "dana"
        self.by["P6"]["names"] = ["Shimon"]
        self.assertNotIn("dana", self.names().lower())
        self.assertIn('"P2"', self.names(), "story.js points at these ids")
        self.assertEqual(page.leaks(self.tree, {"story.js": "faces:{dana:[]}"}), ["story.js: dana"])

    def test_every_form_of_a_name_is_looked_for(self):
        self.by["P1"]["names"] = ["Danushka"]
        self.by["P3"]["facts"][0]["place"] = "Danushka's album"
        self.assertIn("Nothing was written", self.names())

    def test_a_note_in_a_dead_persons_name_stops_the_copy(self):
        self.by["P2"]["name"] = "Peter Almasi (father of Dana Almasi)"
        self.assertIn("Nothing was written", self.names())

    def test_a_marriage_to_a_living_person_is_left_out(self):
        self.by["P2"]["facts"].append({"type": "marriage", "date": "1999", "with": "P1", "mark": "f", "source": "S3"})
        self.assertNotIn("1999", self.names())

    def test_wide_hides_the_parents_of_the_living(self):
        text = self.names(True)
        for word in ("Dana", "Peter", "2004", "1931"):
            self.assertNotIn(word, text)
        self.assertIn("Mor Almasi", text)
        self.by["P3"]["facts"][0]["place"] = "Peter's house"
        self.assertIn("Nothing was written", self.names(True))


class Next(Base):
    def log(self, *extra):
        args = ["family.py", "log", str(self.dir), "--for", "P2", "--site", "Registry", "--query", "Peter", "--read", "all", *extra]
        with mock.patch.object(sys, "argv", args), mock.patch.object(sys, "stdout", io.TextIOWrapper(io.BytesIO())), \
                mock.patch.object(sys, "stderr", io.TextIOWrapper(io.BytesIO())):
            return family.main()

    def test_the_widest_gap_comes_first_and_a_waiting_one_last(self):
        self.file()
        first = quiet(family.following, self.dir, 9)[1]
        self.assertIn("1. Parents of Peter Almasi (P2). 3 rest on it.", first)
        self.assertEqual(self.log("--status", "asked"), 0)
        text = quiet(family.following, self.dir, 9)[1]
        self.assertNotIn("1. Parents of Peter", text)
        self.assertIn("WAITING", next(x for x in text.splitlines() if "Parents of Peter" in x))
        self.assertIn("no answer yet", text)

    def test_the_same_search_is_not_logged_twice(self):
        self.assertEqual(self.log("--status", "read", "--control", "Varga: 14 rows"), 0)
        self.assertEqual(self.log("--status", "read", "--control", "Varga: 14 rows"), 1)
        self.assertEqual(self.log("--status", "read", "--control", "x", "--again", "new rows were added"), 0)


class Files(Base):
    def test_a_missing_or_damaged_tree_gets_a_plain_answer(self):
        with self.assertRaisesRegex(SystemExit, "is not there"):
            family.brief(self.dir, [])
        for text in ('{"subject": ', "[]", "{}"):
            (self.dir / "tree.json").write_text(text)
            with self.assertRaisesRegex(SystemExit, "damaged|needs people"):
                family.check(self.dir / "tree.json")

    def test_a_write_that_stops_halfway_keeps_the_old_file(self):
        target = self.dir / "out.json"
        target.write_text("old")
        with mock.patch.object(family.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            family.share(self.file(), target)
        self.assertEqual(target.read_text(), "old")

    def test_the_copy_never_lands_on_the_tree(self):
        path = self.file()
        self.assertEqual(quiet(family.share, path, path)[0], 2)

    def test_a_tree_of_thousands_is_quick(self):
        n = 3000
        self.tree["people"] = [{"id": f"P{i}", "name": f"N{i} S", "sex": "mf"[i % 2], "status": "dead", "facts": [
            {"type": "death", "date": "1800", "mark": "g"}]} for i in range(1, n + 1)]
        self.tree["links"] = [{"child": f"P{i // 2}", "parent": f"P{i}", "grade": "D", "why": "x", "settles": "y",
                               "sources": []} for i in range(2, n + 1)]
        self.tree["subject"] = "P1"
        path, start = self.file(), time.process_time()
        quiet(family.check, path), quiet(family.share, path, self.dir / "a.ged"), page.from_tree(self.tree)
        self.assertLess(time.process_time() - start, 5)  # under one second here. A loop inside a loop takes far longer


class Repo(unittest.TestCase):
    def test_the_plugin_and_its_commands_fit_together(self):
        read = lambda n: json.loads((ROOT / ".claude-plugin" / n).read_text(encoding="utf-8"))
        plugin, market = read("plugin.json"), read("marketplace.json")
        entry = market["plugins"][0]
        self.assertEqual((entry["name"], entry["description"]), (plugin["name"], plugin["description"]))
        self.assertEqual(market["renames"], {"family-lines": plugin["name"]})
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"/plugin install {plugin['name']} ", text)
        names = {p.stem for p in (ROOT / "commands").glob("*.md")}
        self.assertEqual(set(re.findall(rf"/{plugin['name']}:(\w+)", text)), names)
        for n in names:
            body = (ROOT / "commands" / f"{n}.md").read_text(encoding="utf-8")
            self.assertRegex(body, r"^---\ndescription: .+\n")
            self.assertIn("`family-lines`", body)
            self.assertIn("$ARGUMENTS", body)

    def test_catalog_matches_the_scripts(self):
        self.assertEqual(json.loads(lookup.CATALOG.read_text(encoding="utf-8")), catalog.build())

    def test_every_offline_script_starts(self):
        for name in ("family.py", "lookup.py", "archives.py", "readings.py"):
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
