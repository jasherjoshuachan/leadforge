import tempfile
import unittest

from leadforge.budget import Budget, CapReached
from leadforge.ledger import Ledger
from leadforge.pipeline import ProfileError, check_profile, share_for


class MonthlyShare(unittest.TestCase):
    def test_campaign_stops_at_its_share_while_the_month_has_room(self):
        with tempfile.TemporaryDirectory() as d:
            a = Budget({"tavily": 100}, strict=True, ledger=Ledger(d, "2027-01"), monthly_caps={"tavily": 10}, who="a", share={"tavily": 3})
            b = Budget({"tavily": 100}, strict=True, ledger=Ledger(d, "2027-01"), monthly_caps={"tavily": 10}, who="b", share={"tavily": 7})
            for _ in range(3):
                a.spend("tavily")
            with self.assertRaisesRegex(CapReached, "share of the month"):
                a.spend("tavily")
            for _ in range(7):
                b.spend("tavily")               # a's refusal did not eat b's part
            rep = Ledger(d, "2027-01").report()["tavily"]
            self.assertEqual(rep["used"], 10)
            self.assertEqual(rep["by"], {"a": 3, "b": 7})

    def test_service_missing_from_the_share_gets_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            a = Budget({"serpapi": 5}, strict=True, ledger=Ledger(d, "2027-01"), monthly_caps={"serpapi": 5}, who="a", share={"tavily": 3})
            with self.assertRaises(CapReached):
                a.spend("serpapi")
            self.assertEqual(Ledger(d, "2027-01").report().get("serpapi", {}).get("used", 0), 0)

    def test_monthly_cap_still_wins_over_a_share(self):
        with tempfile.TemporaryDirectory() as d:
            a = Budget({"tavily": 100}, strict=True, ledger=Ledger(d, "2027-01"), monthly_caps={"tavily": 2}, who="a", share={"tavily": 9})
            a.spend("tavily"); a.spend("tavily")
            with self.assertRaisesRegex(CapReached, "monthly cap"):
                a.spend("tavily")

    def test_no_share_means_old_behaviour(self):
        with tempfile.TemporaryDirectory() as d:
            a = Budget({"tavily": 100}, strict=True, ledger=Ledger(d, "2027-01"), monthly_caps={"tavily": 4}, who="a")
            for _ in range(4):
                a.spend("tavily")

    def test_share_for_needs_the_month_and_the_campaign(self):
        prof = {"name": "x", "monthly_share": {"2027-01": {"x": {"tavily": 3}, "y": {}}}}
        self.assertEqual(share_for(prof, "2027-01"), {"tavily": 3})
        self.assertIsNone(share_for({"name": "x"}, "2027-01"))
        with self.assertRaisesRegex(ProfileError, "no split for 2027-02"):
            share_for(prof, "2027-02")
        with self.assertRaisesRegex(ProfileError, "no row for campaign 'z'"):
            share_for(dict(prof, name="z"), "2027-01")

    def test_shares_over_the_monthly_cap_are_refused(self):
        prof = {"name": "x", "states": ["TX"], "caps": {"hunter_discover": 1, "tavily": 1}, "ledger_dir": "/tmp/x",
                "monthly_caps": {"hunter_discover": 10, "tavily": 5},
                "monthly_share": {"2027-01": {"x": {"tavily": 4}, "y": {"tavily": 4}}}}
        with self.assertRaisesRegex(ProfileError, "add up to 8, over its monthly cap 5"):
            check_profile(prof, env_check=False)


if __name__ == "__main__":
    unittest.main()
