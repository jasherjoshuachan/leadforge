import csv
import os
import tempfile
import types
import unittest
from unittest import mock

from leadforge import pipeline
from leadforge.models import Person
from leadforge.providers import ALL
from leadforge import records
from leadforge.records import form5500
from tests.test_records import F5500_HEAD, write


def fake_service(name, caps, website=None, people=None):
    calls = []
    m = types.SimpleNamespace(NAME=name, CAPABILITIES=caps, calls=calls)

    def _website(firm_name, city="", state="", http=None, budget=None):
        if budget:
            budget.spend(name, 1, firm_name)
        calls.append(("website", firm_name))
        return website(firm_name)

    def _people(firm_name, titles=None, http=None, budget=None):
        if budget:
            budget.spend(name, 1, firm_name)
        calls.append(("people", firm_name))
        return people(firm_name)
    m.website, m.people = _website, _people
    return m


def person(firm):
    return Person(name="Jane Roe", firm=firm, title="President", linkedin=f"https://www.linkedin.com/in/jr-{firm[:5].lower()}",
                  evidence=f"Jane Roe - President - {firm}")


@mock.patch.dict(os.environ, {"LEADFORGE_ENGINE": "basic"})
class RecordsPipeline(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        write(form5500.path(self.dir, "2024"), F5500_HEAD, [
            ["1", "2", "ALPHA HOMES LLC", "111111111", "TX", "", "DALLAS", "", "", "", "", "531310", "900", ""],
            ["2", "2", "BETA PROPERTIES INC", "222222222", "TX", "", "AUSTIN", "", "", "", "", "531110", "500", ""],
            ["3", "2", "GAMMA TITLE CO", "333333333", "TX", "", "AUSTIN", "", "", "", "", "531390", "400", ""],
            ["4", "2", "DELTA REALTY LLC", "444444444", "TX", "", "WACO", "", "", "", "", "531210", "300", ""],
            ["5", "2", "TINY REALTY LLC", "555555555", "TX", "", "WACO", "", "", "", "", "531210", "20", ""]])
        self.out = os.path.join(self.dir, "run")
        sites = {"Alpha Homes": ("alphahomes.example", 2), "Beta Properties": ("beta.example", 2),
                 "Gamma Title": ("gammatitle.example", 2), "Delta Realty": ("", 0)}
        self.web = fake_service("fakeweb", ("website",), website=lambda n: sites[n])
        self.free = fake_service("freepeople", ("people",), people=lambda n: [person(n)] if n.startswith("Alpha") else [])
        self.paid = fake_service("paidpeople", ("people",), people=lambda n: [person(n)])
        self.reg = mock.patch.dict(ALL, {"fakeweb": self.web, "freepeople": self.free, "paidpeople": self.paid})
        self.reg.start()
        self.addCleanup(self.reg.stop)

    def profile(self, **kw):
        p = {"states": ["TX"], "firms_source": "records", "website_service": "fakeweb", "people_service": ["freepeople", "paidpeople"],
             "records": {"data_dir": self.dir, "naics": ["531"], "min_staff": 150, "osha_year": ""},
             "skip_words": ["title"], "max_firms": 10, "per_firm": 1,
             "caps": {"fakeweb": 10, "freepeople": 10, "paidpeople": 10}}
        p.update(kw)
        return p

    def rows(self):
        with open(os.path.join(self.out, "candidates.csv"), newline="") as fh:
            return list(csv.DictReader(fh))

    def test_records_firms_get_websites_then_people_from_the_free_service_first(self):
        rep = pipeline.run(self.profile(), self.out, log=lambda *_: None, env_check=False)
        self.assertEqual(rep["firms"], 2)                     # gamma dropped by skip word, delta has no site, tiny too small
        self.assertEqual([c for c in self.web.calls], [("website", n) for n in ("Alpha Homes", "Beta Properties", "Gamma Title", "Delta Realty")])
        self.assertEqual(self.free.calls, [("people", "Alpha Homes"), ("people", "Beta Properties")])
        self.assertEqual(self.paid.calls, [("people", "Beta Properties")])      # only where the free one found nobody
        got = {(r["firm"], r["domain"], r["source"] if "source" in r else "") for r in self.rows()}
        self.assertEqual({(f, d) for f, d, _ in got}, {("Alpha Homes", "alphahomes.example"), ("Beta Properties", "beta.example")})
        self.assertTrue(all("active in plan" in r["headcount"] for r in self.rows()))
        firms = records.read_csv(os.path.join(self.out, "firms.csv"))
        self.assertEqual([(f.name, f.legal_name) for f in firms], [("Alpha Homes", "ALPHA HOMES LLC"), ("Beta Properties", "BETA PROPERTIES INC")])

    def test_a_firm_whose_licence_gave_its_site_costs_no_website_search(self):
        """A licence list that gives the firm's own site (Virginia's firm email, records._files.site_from_email) skips the
        search: that firm costs nothing, the others are searched as before, and the funnel counts the skipped searches."""
        from leadforge.models import Firm
        built = [Firm(name="Alpha Homes", domain="alphahomes.example", state="TX", city="Dallas", staff=900, source="vadpor"),
                 Firm(name="Beta Properties", domain="", state="TX", city="Austin", staff=500, source="vadpor")]
        with mock.patch.object(records, "build", return_value=built):
            rep = pipeline.run(self.profile(), self.out, log=lambda *_: None, env_check=False)
        self.assertEqual(self.web.calls, [("website", "Beta Properties")])
        self.assertEqual(rep["firms"], 2)
        self.assertEqual({r["domain"] for r in self.rows()}, {"alphahomes.example", "beta.example"})

    def test_a_moved_firms_email_is_looked_for_at_its_current_domain(self):
        """A people service that followed the firm's site to its new host (teampage, a moved firm) puts that host on the
        Person; the email finder, the email check and the domain column use it, not the old one (17 Dec 2026 review)."""
        from leadforge.models import EmailFind
        asked = []
        finder = types.SimpleNamespace(NAME="fakefind", CAPABILITIES=("email_find",))

        def find_email(first, last, domain, http=None, budget=None):
            asked.append(domain)
            return EmailFind(email=f"{first.lower()}@{domain}", confidence=0.9, status="found", source="fakefind")
        finder.find_email = find_email

        def moved(n):
            p = person(n)
            if n.startswith("Alpha"):
                p.domain = "alphanew.example"
            return p
        mover = fake_service("mover", ("people",), people=lambda n: [moved(n)])
        with mock.patch.dict(ALL, {"mover": mover, "fakefind": finder}):
            pipeline.run(self.profile(people_service=["mover"], email_finder="fakefind",
                                      caps={"fakeweb": 10, "mover": 10, "fakefind": 10}), self.out, log=lambda *_: None, env_check=False)
        self.assertEqual(asked, ["alphanew.example", "beta.example"])     # a firm that did not move keeps its own domain
        got = {r["firm"]: (r["domain"], r["email"]) for r in self.rows()}
        self.assertEqual(got["Alpha Homes"], ("alphanew.example", "jane@alphanew.example"))
        self.assertEqual(got["Beta Properties"], ("beta.example", "jane@beta.example"))

    def test_a_site_tier_row_stays_marked_site_whatever_the_vet_says(self):
        """M-PR96: a leader the firm's own page names, with no LinkedIn profile, goes out with an empty linkedin column and
        confidence "site", even when the vet hook writes its own confidence, so nobody takes it for a LinkedIn-checked lead."""
        def site(n):
            return Person(name="Jane Roe", firm=n, title="President", evidence=f"Jane Roe - President - {n}", extra={"tier": "site"})

        def vet(people, firm, profile):
            for p in people:
                p.extra["confidence"] = "auto"
            return people
        svc = fake_service("siteonly", ("people",), people=lambda n: [site(n)])
        with mock.patch.dict(ALL, {"siteonly": svc}), \
                mock.patch("leadforge.plugins.basic_vet_people", vet):
            pipeline.run(self.profile(people_service=["siteonly"], caps={"fakeweb": 10, "siteonly": 10}), self.out,
                         log=lambda *_: None, env_check=False)
        rows = self.rows()
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["linkedin"] == "" and r["confidence"] == "site" for r in rows), rows)

    def test_a_press_tier_row_stays_marked_press_whatever_the_vet_says(self):
        """A leader whose LinkedIn result disagreed with the page but a third-party page confirms goes out with an empty
        linkedin column and confidence "press", whatever the vet hook writes."""
        def press(n):
            return Person(name="Jane Roe", firm=n, title="President", evidence=f"Jane Roe - President - {n}", extra={"tier": "press"})

        def vet(people, firm, profile):
            for p in people:
                p.extra["confidence"] = "auto"
            return people
        svc = fake_service("pressonly", ("people",), people=lambda n: [press(n)])
        with mock.patch.dict(ALL, {"pressonly": svc}), \
                mock.patch("leadforge.plugins.basic_vet_people", vet):
            pipeline.run(self.profile(people_service=["pressonly"], caps={"fakeweb": 10, "pressonly": 10}), self.out,
                         log=lambda *_: None, env_check=False)
        rows = self.rows()
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["linkedin"] == "" and r["confidence"] == "press" for r in rows), rows)

    def test_excluded_firms_cost_no_website_search(self):
        """exclude_companies is applied BEFORE the paid website search (12 Dec 2026 review: it used to run after, so every
        firm an earlier run had searched was searched again, biggest first, out of the run's share)."""
        p = self.profile(exclude_companies=["Alpha Homes", "Delta Realty LLC"])
        rep = pipeline.run(p, self.out, log=lambda *_: None, env_check=False)
        self.assertEqual([c for c in self.web.calls], [("website", n) for n in ("Beta Properties", "Gamma Title")])
        self.assertEqual(rep["spend"]["fakeweb"]["used"], 2)               # two searches spent, not four
        self.assertEqual([r["firm"] for r in self.rows()], ["Beta Properties"])
        self.assertTrue(pipeline.EXCLUDE_BEFORE_SEARCH)

    def test_excluded_firms_do_not_use_up_max_firms_or_the_cap(self):
        p = self.profile(exclude_companies=["Alpha Homes"], max_firms=1, caps={"fakeweb": 1, "freepeople": 10, "paidpeople": 10})
        rep = pipeline.run(p, self.out, log=lambda *_: None, env_check=False)
        self.assertEqual(rep["firms"], 1)
        self.assertEqual(self.web.calls, [("website", "Beta Properties")])     # the one search went to a firm that can be used

    def test_the_engines_exclusion_rule_is_the_one_asked(self):
        """An engine's is_excluded replaces the basic rule, so what is skipped before the search is what its filter_firms drops after."""
        import types
        from leadforge import plugins
        eng = types.ModuleType("fake_engine_exclude")
        eng.is_excluded = lambda firm, profile: firm.name.startswith("Beta")
        import sys
        sys.modules["fake_engine_exclude"] = eng
        self.addCleanup(sys.modules.pop, "fake_engine_exclude", None)
        with mock.patch.dict(os.environ, {"LEADFORGE_ENGINE": "fake_engine_exclude"}):
            self.assertIs(plugins.load()["is_excluded"], eng.is_excluded)
            pipeline.run(self.profile(), self.out, log=lambda *_: None, env_check=False)
        self.assertNotIn(("website", "Beta Properties"), self.web.calls)
        self.assertIn(("website", "Alpha Homes"), self.web.calls)

    def test_website_cap_stops_the_firm_list(self):
        p = self.profile(caps={"fakeweb": 1, "freepeople": 10, "paidpeople": 10})
        rep = pipeline.run(p, self.out, log=lambda *_: None, env_check=False)
        self.assertEqual(rep["firms"], 1)
        self.assertEqual(len(self.web.calls), 1)

    def test_max_firms(self):
        rep = pipeline.run(self.profile(max_firms=1), self.out, log=lambda *_: None, env_check=False)
        self.assertEqual(rep["firms"], 1)
        self.assertEqual(len(self.web.calls), 1)

    def test_a_capped_people_service_hands_over_to_the_next(self):
        p = self.profile(caps={"fakeweb": 10, "freepeople": 0, "paidpeople": 10})
        pipeline.run(p, self.out, log=lambda *_: None, env_check=False)
        self.assertEqual(self.free.calls, [])
        self.assertEqual(len(self.rows()), 2)

    def test_profile_checks(self):
        with self.assertRaises(pipeline.ProfileError) as c:
            pipeline.check_profile(self.profile(records={}), env_check=False)
        self.assertIn("records.data_dir", str(c.exception))
        with self.assertRaises(pipeline.ProfileError) as c:
            pipeline.check_profile(self.profile(caps={"freepeople": 1, "paidpeople": 1}), env_check=False)
        self.assertIn("no cap for 'fakeweb'", str(c.exception))
        with self.assertRaises(pipeline.ProfileError):
            pipeline.check_profile(self.profile(website_service="paidpeople"), env_check=False)    # cannot do website
        with self.assertRaises(pipeline.ProfileError):
            pipeline.check_profile(self.profile(firms_source="nope"), env_check=False)
        for bad, why in (({"states": [], "cities": [["TX", "Dallas"]]}, "states"), ({"cities": [["TX", "Dallas"]]}, "not cities"),
                         ({"records": {"data_dir": self.dir, "licences": "tdlr"}}, "records.licences must be a list")):
            with self.assertRaises(pipeline.ProfileError) as c:
                pipeline.check_profile(self.profile(**bad), env_check=False)
            self.assertIn(why, str(c.exception))
        pipeline.check_profile(self.profile(), env_check=False)                                    # no hunter cap needed

    def test_missing_data_dir_is_an_error_not_a_crash(self):
        p = self.profile(records={"data_dir": os.path.join(self.dir, "nope")})
        rep = pipeline.run(p, self.out, log=lambda *_: None, env_check=False)
        self.assertEqual(rep["firms"], 0)
        self.assertTrue(any("does not exist" in e for e in rep["errors"]))


if __name__ == "__main__":
    unittest.main()
