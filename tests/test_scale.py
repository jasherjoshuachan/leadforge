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


class RoundFour(unittest.TestCase):
    def test_monthly_caps_need_ledger_and_cover_every_service(self):
        base = {"states": ["TX"], "people_service": "tavily", "caps": {"hunter_discover": 1, "tavily": 1}}
        with self.assertRaises(pipeline.ProfileError):
            pipeline.check_profile({**base, "monthly_caps": {"tavily": 1}}, env_check=False)
        with self.assertRaises(pipeline.ProfileError) as c:
            pipeline.check_profile({**base, "ledger_dir": "/tmp/x", "monthly_caps": {"tavily": 1}}, env_check=False)
        self.assertIn("hunter_discover", str(c.exception))

    def test_exclude_companies(self):
        from leadforge.models import Firm
        from leadforge import plugins
        firms = [Firm("Example Holdings", "ex.example"), Firm("Example Holdings, Inc.", "ex2.example"),
                 Firm("Example Holdings LLC", "ex3.example"), Firm("Acme", "acme.example")]
        got = plugins.basic_filter_firms(firms, {"exclude_companies": ["Example Holdings"]})
        self.assertEqual([f.name for f in got], ["Acme"])

    def test_seen_db_restored(self):
        import tempfile
        from leadforge.demo import FakeHTTP
        os.environ.pop("LEADFORGE_SEEN_DB", None)
        env = dict(os.environ)
        os.environ.update(LEADFORGE_ENGINE="basic", TAVILY_API_KEY="x", HUNTER_API_KEY="x")
        try:
            with tempfile.TemporaryDirectory() as d:
                p = {"states": ["TX"], "people_service": "tavily", "caps": {"hunter_discover": 1, "tavily": 1}, "seen_db": "/tmp/clientA.sqlite"}
                pipeline.run(p, d, http=FakeHTTP(), log=lambda *_: None, env_check=False)
            self.assertNotIn("LEADFORGE_SEEN_DB", os.environ)
        finally:
            os.environ.clear(); os.environ.update(env)

    def test_relative_ledger_dir_belongs_to_the_file(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            json.dump({"ledger_dir": "ledger"}, open(os.path.join(d, "client.json"), "w"))
            os.makedirs(os.path.join(d, "c"))
            json.dump({"extends": "../client.json"}, open(os.path.join(d, "c", "x.json"), "w"))
            self.assertEqual(profiles.load(os.path.join(d, "c", "x.json"))["ledger_dir"], os.path.join(d, "ledger"))
