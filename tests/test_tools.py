"""Offline tests. python3 -m unittest discover -s tests"""
import copy, contextlib, http.server, io, json, os, re, subprocess, sys, tempfile, threading, unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "family-lines"
sys.dont_write_bytecode = True
sys.path[:0] = [str(SKILL / "scripts"), str(ROOT / "tools")]
import catalog, family, gedcom, lookup  # noqa: E402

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


class Family(Base):
    def test_example_is_clean_and_nothing_above_a_relatives_word_is_proven(self):
        self.assertEqual(family.structure(self.tree), [])
        level, holds, weak, _ = family.proven(self.tree)
        self.assertEqual({i for i in level if holds[i]}, {"P1", "P2", "P7", "P8", "P9", "P10", "P12"})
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
        self.by["P1"]["facts"] = [{"type": "birth", "date": "1961-07-09", "place": "Hull", "mark": "f", "source": "S3"}]
        for name in ("out.json", "out.ged"):
            self.assertEqual(quiet(family.share, self.file(), self.dir / name)[0], 0)
            text = (self.dir / name).read_text(encoding="utf-8")
            for secret in ("Dana", "1961", "Hull", "Nora"):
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

    def test_a_guess_never_makes_a_person_dead(self):
        for guess in ({"type": "death", "mark": "g"}, {"type": "birth", "date": "1800", "mark": "g"}):
            self.by["P1"].update(status="unknown", facts=[guess])
            self.assertIn("P1", family.living(self.tree))

    def test_conflicting_birth_dates_mean_living(self):
        self.by["P10"]["facts"].append({"type": "birth", "date": "1971", "mark": "f", "source": "S3"})
        self.assertIn("P10", family.living(self.tree))

    def test_a_parent_of_someone_born_long_ago_is_not_living(self):
        self.assertNotIn("P6", family.living(self.tree))

    def test_before_and_after_are_open_ended(self):
        self.assertEqual(family.span("before 1900")[0].year, 1)
        self.by["P1"].update(status="unknown", facts=[{"type": "birth", "date": "after 1900", "mark": "f", "source": "S3"}])
        self.assertIn("P1", family.living(self.tree))

    def test_ids_and_other_names_of_the_living_do_not_leak(self):
        for x in self.tree["links"]:
            x["child"] = "dana" if x["child"] == "P1" else x["child"]
        self.by["P1"].update(id="dana", names=["Dani"])
        self.tree["subject"] = "dana"
        quiet(family.share, self.file(), self.dir / "out.json")
        self.assertNotIn("dan", (self.dir / "out.json").read_text(encoding="utf-8").lower())
        self.by["P3"]["facts"][0]["place"] = "Dani's album"
        self.assertEqual(quiet(family.share, self.file(), self.dir / "x.json")[0], 1)

    def test_a_wide_copy_blanks_the_parents_of_the_living(self):
        for name in ("out.json", "out.ged"):
            self.assertEqual(quiet(family.share, self.file(), self.dir / name, True)[0], 0)
            text = (self.dir / name).read_text(encoding="utf-8")
            for secret in ("Dana", "Peter", "Clara", "2004", "1934"):
                self.assertNotIn(secret, text)
            self.assertIn("Harold", text)
        self.by["P8"]["facts"][0]["place"] = "Clara's house"
        self.assertEqual(quiet(family.share, self.file(), self.dir / "x.json", True)[0], 1)

    def test_a_note_in_a_dead_persons_name_stops_the_export(self):
        self.by["P2"]["name"] = "Peter Almasi (father of Dana Almasi)"
        self.assertEqual(quiet(family.share, self.file(), self.dir / "out.json")[0], 1)

    def test_a_marriage_to_a_living_person_is_left_out(self):
        self.by["P2"]["facts"].append({"type": "marriage", "date": "1999", "with": "P1", "mark": "f", "source": "S3"})
        self.assertNotIn("1999", json.dumps(family.public(self.tree)[1]))

    def test_a_living_name_inside_a_fact_stops_the_export(self):
        for text in ("house of Dana", "Dana Almasi's album"):
            self.by["P3"]["facts"][0]["place"] = text
            code, out = quiet(family.share, self.file(), self.dir / "out.json")
            self.assertEqual(code, 1, out)
            self.assertFalse((self.dir / "out.json").exists())

    def test_the_page_calls_no_site_and_hides_the_living(self):
        self.by["P3"]["names"] = ["</script><b>"]
        self.assertEqual(quiet(family.page, self.file(), self.dir / "p.html")[0], 0)
        text = (self.dir / "p.html").read_text(encoding="utf-8")
        for secret in ("Dana", "Nora", "example.org", "Same street"):
            self.assertNotIn(secret, text)
        self.assertEqual(text.count("</script>"), 1)
        self.assertIn("default-src 'none'", text)
        self.assertEqual(re.findall(r"""(?:src|href)=["']?http|@import|url\(http""", text), [])
        self.assertEqual(quiet(family.page, self.file(), self.dir / "t.html", False, "For Dana Almasi")[0], 1)
        quiet(family.page, self.file(), self.dir / "p.html", True)
        self.assertIn("Dana", (self.dir / "p.html").read_text(encoding="utf-8"))

    def test_gedcom_there_and_back(self):
        self.tree["links"][3]["kind"] = "adoptive"
        quiet(family.share, self.file(), self.dir / "out.ged")
        back, _ = gedcom.read(self.dir / "out.ged")
        self.assertEqual(family.structure(back), [])
        self.assertEqual({(x["child"], x["parent"], x["kind"]) for x in back["links"]},
                         {(x["child"], x["parent"], x["kind"]) for x in self.tree["links"]})
        self.assertEqual({x["grade"] for x in back["links"]}, {"D"})
        wed = [f for p in back["people"] for f in p["facts"] if f["type"] == "marriage"]
        self.assertEqual({(f["date"], f["place"]) for f in wed}, {("1911-06-18", "Miskolc"), ("1931-04-11", "Whitby")})
        self.assertIn("P1", family.living(back), "a person with no dates may be living")

    def test_a_private_mark_in_a_gedcom_file_is_kept(self):
        (self.dir / "in.ged").write_text("0 HEAD\n0 @I1@ INDI\n1 NAME Ada /Rudd/\n1 DEAT Y\n1 RESN confidential\n"
                                         "0 @I2@ INDI\n1 NAME Ben /Rudd/\n1 DEAT Y\n0 @I3@ INDI\n1 NAME Cy /Rudd/\n1 FAMC @F1@\n"
                                         "0 @F1@ FAM\n1 HUSB @I2@\n1 CHIL @I3@\n0 TRLR\n", encoding="utf-8")
        tree, dropped = gedcom.read(self.dir / "in.ged")
        self.assertEqual(family.living(tree), {"P1", "P3"})
        self.assertEqual(family.structure(tree), [])
        self.assertEqual((tree["subject"], dict(dropped)), ("P3", {}))

    def test_gedcom_dates(self):
        for theirs, ours in (("3 MAY 1884", "1884-05-03"), ("MAY 1884", "1884-05"), ("ABT 1889", "about 1889"),
                             ("BET 1880 AND 1885", "between 1880 and 1885"), ("BEF 1900", "before 1900")):
            self.assertEqual(gedcom.date_in(theirs), ours)
            self.assertEqual(gedcom.date_out(ours), theirs)

    def test_import_never_overwrites_a_tree(self):
        quiet(family.share, self.file(), self.dir / "out.ged")
        self.assertEqual(quiet(family.bring, self.dir / "out.ged", self.dir, None)[0], 1)
        quiet(family.init, self.dir / "new")
        self.assertEqual(quiet(family.bring, self.dir / "out.ged", self.dir / "new", "Clara")[0], 0)

    def test_next_puts_the_widest_gap_first_and_a_waiting_one_last(self):
        self.file()
        self.assertIn("1. Parents of Peter Almasi", quiet(family.following, self.dir, 9)[1])
        args = ["family.py", "log", str(self.dir), "--for", "P2", "--site", "Registry", "--query", "Peter", "--read", "sent",
                "--status", "asked"]
        with mock.patch.object(sys, "argv", args):
            quiet(family.main)
        text = quiet(family.following, self.dir, 9)[1]
        self.assertNotIn("1. Parents of Peter", text)
        self.assertNotIn("nothing", text, "a request that is out has not found nothing")
        self.assertIn("WAITING", text.splitlines()[[i for i, l in enumerate(text.splitlines()) if "Peter Almasi (" in l][0]])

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
        self.assertEqual(log("--status", "read", "--control", "Varga: 14 rows"), 1, "the same search twice")
        self.assertEqual(log("--status", "read", "--control", "x", "--again", "new rows were added"), 0)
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


REAL_APIS, REAL_CHECK = lookup.APIS, lookup.is_api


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
