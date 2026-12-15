import unittest

from leadforge.budget import Budget, CapReached
from leadforge.models import Verify
from leadforge.pipeline import _email, check_profile, ProfileError
from leadforge.providers import ALL, patterns


def fake(verdicts, calls):
    """verify(addr) answering from a dict address -> verdict; anything else is undeliverable."""
    def verify(addr, http=None, budget=None):
        calls.append(addr)
        if budget:
            budget.spend("smtpcheck", 1, addr)
        return Verify(addr, verdicts.get(addr, "undeliverable"), "smtpcheck", 1, "raw")
    return verify


class Patterns(unittest.TestCase):
    def test_registered_as_a_finder_that_also_spends_smtpcheck(self):
        self.assertIn("email_find", ALL["patterns"].CAPABILITIES)
        self.assertEqual(ALL["patterns"].ALSO_SPENDS, ("smtpcheck",))

    def test_shapes_in_order_and_ascii_only(self):
        self.assertEqual(patterns.candidates("Jane", "Doe", "Example.com"),
                         ["jane.doe@example.com", "jdoe@example.com", "jane@example.com", "janedoe@example.com"])
        self.assertEqual(patterns.candidates("José", "O'Brien", "x.com")[0], "jose.obrien@x.com")
        self.assertEqual(patterns.candidates("Zoë", "Müller", "x.com")[0], "zoe.muller@x.com")

    def test_names_that_cannot_be_written_in_ascii_or_are_initials_are_never_guessed(self):
        calls = []
        for first, last in [("李", "雷"), ("J", "Doe"), ("Jane", "D"), ("", "Doe")]:
            r = patterns.find_email(first, last, "x.com", verify=fake({}, calls))
            self.assertIsNone(r.email, (first, last))
        self.assertEqual(calls, [])

    def test_the_first_accepted_shape_wins_and_later_ones_are_not_asked(self):
        calls = []
        r = patterns.find_email("Jane", "Doe", "example.com", verify=fake({"jdoe@example.com": "deliverable"}, calls))
        self.assertEqual((r.email, r.status, r.credits), ("jdoe@example.com", "found", 0.0))
        self.assertEqual(calls, ["jane.doe@example.com", "jdoe@example.com"])

    def test_a_catch_all_or_unjudgeable_domain_stops_at_once(self):
        for verdict in ("risky", "unknown"):
            calls = []
            r = patterns.find_email("Jane", "Doe", "example.com", verify=fake({"jane.doe@example.com": verdict}, calls))
            self.assertIsNone(r.email)
            self.assertEqual(r.status, "not_found")
            self.assertEqual(len(calls), 1, verdict)

    def test_every_shape_undeliverable_gives_not_found_after_max_tries(self):
        calls = []
        r = patterns.find_email("Jane", "Doe", "example.com", verify=fake({}, calls))
        self.assertIsNone(r.email)
        self.assertEqual(len(calls), patterns.MAX_TRIES)

    def test_each_try_counts_against_the_smtpcheck_cap(self):
        calls = []
        b = Budget({"smtpcheck": 2}, strict=True)
        with self.assertRaises(CapReached):
            patterns.find_email("Jane", "Doe", "example.com", budget=b, verify=fake({}, calls))
        self.assertEqual(len(calls), 3)          # the third call was refused by the budget before it was made

    def test_pipeline_uses_it_as_a_finder_and_the_verifier_chain_still_decides(self):
        class V:
            NAME = "smtpcheck"
            @staticmethod
            def verify(email, **kw): return Verify(email, "deliverable", "smtpcheck")
        class F:
            NAME = "patterns"
            @staticmethod
            def find_email(first, last, domain, http=None, budget=None):
                return patterns.find_email(first, last, domain, verify=fake({"jane.doe@example.com": "deliverable"}, []))
        row = {}
        call = lambda fn, *a, soft_cap=False, **kw: fn(*a)
        _email(row, ("Jane", "Doe"), "example.com", [F], [V], set(), call)
        self.assertEqual((row["email"], row["email_source"], row["email_verdict"]), ("jane.doe@example.com", "patterns", "deliverable"))

    def test_profile_check_asks_for_the_smtpcheck_cap(self):
        prof = {"states": ["TX"], "industry": "Real Estate", "email_finder": ["patterns"], "email_verifier": ["smtpcheck"],
                "caps": {"hunter_discover": 1, "tavily": 1, "patterns": 1}}
        prof["caps"] = {"hunter_discover": 1, "tavily": 1}
        with self.assertRaises(ProfileError) as e:
            check_profile(prof, env_check=False)
        self.assertIn("no cap for 'smtpcheck'", str(e.exception))
        self.assertNotIn("no cap for 'patterns'", str(e.exception))      # it spends only smtpcheck units
        prof["caps"]["smtpcheck"] = 5
        check_profile(prof, env_check=False)


if __name__ == "__main__":
    unittest.main()


class HunterRunWritesFirmsCsv(unittest.TestCase):
    """A later scheduled run leaves out the firms an earlier one searched, so a Hunter run must list them like a records run."""

    def test_firms_csv_lists_the_firms_people_were_looked_up_for(self):
        import csv, os, tempfile
        from leadforge import pipeline
        from leadforge.demo import FakeHTTP
        env = dict(os.environ)
        os.environ.update(LEADFORGE_ENGINE="basic", TAVILY_API_KEY="x", HUNTER_API_KEY="x")
        try:
            with tempfile.TemporaryDirectory() as d:
                p = {"states": ["TX"], "people_service": "tavily", "caps": {"hunter_discover": 1, "tavily": 50}}
                rep = pipeline.run(p, d, http=FakeHTTP(), log=lambda *_: None, env_check=False)
                with open(os.path.join(d, "firms.csv"), newline="") as fh:
                    rows = list(csv.DictReader(fh))
        finally:
            os.environ.clear(); os.environ.update(env)
        self.assertEqual(len(rows), rep["firms"])
        self.assertTrue(rows and all(r["name"] for r in rows))
