"""Scale features: shared monthly ledger, campaign profiles that extend a client, email finder/verifier chains."""
import json
import os
import tempfile
import unittest

from leadforge.budget import Budget, CapReached
from leadforge.ledger import Ledger
from leadforge import profiles, pipeline
from leadforge.models import EmailFind, Verify


class MonthlyLedger(unittest.TestCase):
    def test_two_campaigns_share_one_month(self):
        with tempfile.TemporaryDirectory() as d:
            a = Budget({"tavily": 100}, strict=True, ledger=Ledger(d, "2026-12"), monthly_caps={"tavily": 5}, who="campaign-a")
            b = Budget({"tavily": 100}, strict=True, ledger=Ledger(d, "2026-12"), monthly_caps={"tavily": 5}, who="campaign-b")
            for _ in range(3):
                a.spend("tavily")
            b.spend("tavily"); b.spend("tavily")
            with self.assertRaises(CapReached) as c:
                b.spend("tavily")
            self.assertIn("monthly cap", str(c.exception))
            rep = Ledger(d, "2026-12").report()["tavily"]
            self.assertEqual(rep["used"], 5)
            self.assertEqual(rep["by"], {"campaign-a": 3, "campaign-b": 2})


class Profiles(unittest.TestCase):
    def test_campaign_extends_client(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "campaigns"))
            json.dump({"monthly_caps": {"tavily": 800, "serpapi": 200}, "exclude_companies": ["Example Holdings"], "per_firm": 2},
                      open(os.path.join(d, "client.json"), "w"))
            json.dump({"extends": "../client.json", "industry": "Construction", "monthly_caps": {"serpapi": 0}, "per_firm": 1},
                      open(os.path.join(d, "campaigns", "hvac.json"), "w"))
            p = profiles.load(os.path.join(d, "campaigns", "hvac.json"))
        self.assertEqual(p["monthly_caps"], {"tavily": 800, "serpapi": 0})     # objects merge key by key
        self.assertEqual(p["per_firm"], 1)
        self.assertEqual(p["exclude_companies"], ["Example Holdings"])
        self.assertEqual(p["name"], "hvac")


class Chains(unittest.TestCase):
    def test_finder_chain_and_verifier_fallback(self):
        class F:
            def __init__(self, name, email):
                self.NAME, self.email = name, email
            def find_email(self, first, last, domain, http=None, budget=None):
                return EmailFind(self.email, None, "found" if self.email else "not_found", self.NAME)

        class V:
            def __init__(self, name, verdict):
                self.NAME, self.verdict = name, verdict
            def verify(self, email, http=None, budget=None):
                return Verify(email, self.verdict, self.NAME)
        call = lambda fn, *a, soft_cap=False, **k: fn(*a, **k)
        row = {}
        pipeline._email(row, ("Jane", "Doe"), "acme.example", [F("hunter", None), F("snov", "jane@acme.example")],
                        [V("emailable", "unknown"), V("quickemailverification", "deliverable")], set(), call)
        self.assertEqual((row["email"], row["email_source"], row["email_verdict"]), ("jane@acme.example", "snov", "deliverable"))


class Spread(unittest.TestCase):
    def test_round_robin_by_state(self):
        from leadforge.models import Firm
        firms = [Firm(f"tx{i}", f"tx{i}.example", state="TX") for i in range(10)] + [Firm("az1", "az1.example", state="AZ"), Firm("ga1", "ga1.example", state="GA")]
        got = pipeline._spread(firms, 5)
        self.assertEqual([f.state for f in got], ["TX", "AZ", "GA", "TX", "TX"])


class UndeliverableMovesOn(unittest.TestCase):
    def test_next_finder_after_undeliverable(self):
        class F:
            def __init__(self, name, email):
                self.NAME, self.email = name, email
            def find_email(self, first, last, domain, http=None, budget=None):
                return EmailFind(self.email, None, "found", self.NAME)

        class V:
            NAME = "emailable"
            def verify(self, email, http=None, budget=None):
                return Verify(email, "undeliverable" if email.startswith("bad") else "deliverable", self.NAME)
        call = lambda fn, *a, soft_cap=False, **k: fn(*a, **k)
        row = {}
        pipeline._email(row, ("Jane", "Doe"), "x.example", [F("skrapp", "bad@x.example"), F("snov", "jane@x.example")], [V()], set(), call)
        self.assertEqual((row["email"], row["email_source"], row["email_verdict"]), ("jane@x.example", "snov", "deliverable"))


if __name__ == "__main__":
    unittest.main()
