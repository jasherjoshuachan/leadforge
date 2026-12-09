import json
import os
import tempfile
import unittest

from leadforge.budget import Budget, CapReached
from leadforge.http import redact
from leadforge import plugins, bakeoff
from leadforge.demo import run_demo
from leadforge.models import Firm, Person


class BudgetTest(unittest.TestCase):
    def test_cap_refuses_before_spend(self):
        b = Budget({"tavily": 2})
        b.spend("tavily"); b.spend("tavily")
        with self.assertRaises(CapReached):
            b.spend("tavily")
        self.assertEqual(b.used["tavily"], 2)

    def test_no_cap_means_unlimited(self):
        b = Budget()
        for _ in range(50):
            b.spend("serpapi")
        self.assertEqual(b.report()["serpapi"]["used"], 50)


class RedactTest(unittest.TestCase):
    def test_keys_never_printed(self):
        u = redact("https://x.example/v1?email=a@b.c&api_key=SECRET&apikey=S2&token=T")
        self.assertNotIn("SECRET", u); self.assertNotIn("S2", u); self.assertNotIn("=T", u)
        self.assertIn("email=a%40b.c", u)


class BasicVetTest(unittest.TestCase):
    def test_title_and_firm_word_required(self):
        firm = Firm("Acme Realty", "acme.example")
        ppl = [Person("A", "Acme Realty", linkedin="1", evidence="A - CEO - Acme Realty"),
               Person("B", "Acme Realty", linkedin="2", evidence="B - Leasing Agent - Acme Realty"),
               Person("C", "Acme Realty", linkedin="3", evidence="C - CEO - Other Co")]
        got = plugins.basic_vet_people(ppl, firm, {"per_firm": 2})
        self.assertEqual([p.name for p in got], ["A"])

    def test_engine_absent_falls_back(self):
        os.environ["LEADFORGE_ENGINE"] = "no_such_engine_pkg"
        try:
            h = plugins.load()
        finally:
            del os.environ["LEADFORGE_ENGINE"]
        self.assertIsNone(h["engine"])
        self.assertIs(h["vet_people"], plugins.basic_vet_people)


class DemoTest(unittest.TestCase):
    def test_demo_runs_offline(self):
        os.environ["LEADFORGE_ENGINE"] = "no_such_engine_pkg"
        try:
            with tempfile.TemporaryDirectory() as d:
                r = run_demo(d)
                rows = open(r["file"]).read()
        finally:
            del os.environ["LEADFORGE_ENGINE"]
        self.assertEqual(r["firms"], 2)               # the title company is skipped
        self.assertIn("Jane Doe", rows)
        self.assertNotIn("John Roe", rows)           # a leasing agent is not a decision maker
        self.assertIn("Ana Lee", rows)


class BakeoffScoreTest(unittest.TestCase):
    def test_majority_and_controls(self):
        people = [{"first": "a", "last": "b", "domain": "x.example"}]
        finds = [{"person": "a b", "domain": "x.example", "finder": "f1", "email": "a@x.example", "status": "found"},
                 {"person": "a b", "domain": "x.example", "finder": "f2", "email": "a@x.example", "status": "found"},
                 {"person": "a b", "domain": "x.example", "finder": "f3", "email": "", "status": "not_found"}]
        checks = [{"email": "a@x.example", "control": False, "verifier": v, "verdict": d}
                  for v, d in (("v1", "deliverable"), ("v2", "deliverable"), ("v3", "unknown"))]
        checks += [{"email": "zz@x.example", "control": True, "verifier": "v1", "verdict": "deliverable"}]
        s = bakeoff.score(people, finds, checks, ["f1", "f2", "f3"], ["v1", "v2", "v3"])
        self.assertEqual(s["finders"]["f1"]["deliverable_by_majority"], 1)
        self.assertEqual(s["finders"]["f1"]["agrees_with_another_finder"], 1)
        self.assertEqual(s["finders"]["f3"]["found"], 0)
        self.assertEqual(s["verifiers"]["v3"]["unknown_or_error"], 1)
        self.assertEqual(s["verifiers"]["v1"]["controls"], {"x.example": "deliverable"})


if __name__ == "__main__":
    unittest.main()
