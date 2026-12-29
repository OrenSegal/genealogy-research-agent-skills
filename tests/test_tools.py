"""Offline tests. python3 -m unittest discover -s tests"""
import copy, contextlib, http.server, io, json, os, re, subprocess, sys, tempfile, threading, unittest
import urllib.request, urllib.response
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "family-lines"
sys.dont_write_bytecode = True
sys.path[:0] = [str(SKILL / "scripts"), str(ROOT / "tools")]
import archives, catalog, family, lookup, page, readings  # noqa: E402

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
        urllib.request.urlopen("http://www.loc.gov/x")
        self.assertNotIn("secret", str(self.sent[-2:]))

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


REAL_APIS = lookup.APIS


class Repo(unittest.TestCase):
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
