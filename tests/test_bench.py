"""The benchmark scoreboard (M-PR95): scores people sources against a hand-checked key, never on unchecked names."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout

from leadforge import bench, cli

TRUTH = {"firms": {
    "re001": {"segment": "real_estate", "leaders": [{"name": "Robert O'Neil", "title": "CEO"}, {"name": "Ann Bee", "title": "COO"}],
              "not_leaders": [{"name": "Cy Dee", "why": "left in 2023"}, {"name": "Di Eff", "why": "Unproven: no page"}]},
    "hv001": {"segment": "hvac", "leaders": [{"name": "José Núñez", "title": "Owner"}], "not_leaders": []},
    "de001": {"segment": "developer", "leaders": [], "not_leaders": [{"name": "Pat Roe", "why": "a vice president"}]}}}


def arm(name, rows, credits=0):
    return {"arm": name, "rows": [dict(zip(("id", "name"), r)) for r in rows], "paid_credits": credits}


class Names(unittest.TestCase):
    def test_name_forms_that_are_one_person(self):
        same = bench.same_person
        self.assertTrue(same("Robert O'Neil", "Rob O'Neil"))
        self.assertTrue(same("Mr. Robert J. O'Neil Jr.", "robert oneil".replace("oneil", "o'neil")))
        self.assertTrue(same("Jose Nunez", "José Núñez"))
        self.assertTrue(same("Ann Bee, CPA, MBA", "Ann Bee"))
        self.assertTrue(same('Robert "Bob" Smith', "Robert Smith"))

    def test_different_people(self):
        same = bench.same_person
        self.assertFalse(same("Ann Bee", "Ann Bell"))
        self.assertFalse(same("Al Bee", "Ann Bee"))                  # two letters is no short form
        self.assertFalse(same("Ann Bee", "Bob Bee"))
        self.assertFalse(same("", "Ann Bee"))


class Score(unittest.TestCase):
    def test_counts_leaders_once_and_wrong_people(self):
        a = arm("x", [("re001", "Rob O'Neil"), ("re001", "Robert O'Neil"), ("re001", "Cy Dee"), ("hv001", "Jose Nunez"),
                      ("de001", "Pat Roe")], credits=6)
        s = bench.score(a, TRUTH)
        self.assertEqual((s["leaders"], s["found"], s["firms_hit"], s["wrong"]), (3, 2, 2, 2))
        self.assertEqual((s["recall"], s["precision"], s["credits_per_lead"]), (0.667, 0.5, 3.0))

    def test_by_segment(self):
        a = arm("x", [("re001", "Ann Bee"), ("hv001", "Jose Nunez")])
        self.assertEqual(bench.score(a, TRUTH, "hvac")["found"], 1)
        self.assertEqual(bench.score(a, TRUTH, "hvac")["firms"], 1)
        self.assertEqual(bench.score(a, TRUTH, "real_estate")["found"], 1)

    def test_an_unjudged_name_blocks_the_score(self):
        a = arm("x", [("re001", "Zed Zee")])
        with self.assertRaisesRegex(ValueError, "not judged"):
            bench.score(a, TRUTH)

    def test_pool_lists_each_unchecked_name_once_across_arms(self):
        a, b = arm("a", [("re001", "Zed Zee"), ("re001", "Ann Bee")]), arm("b", [("re001", "Zed Zee"), ("hv001", "Q Rr")])
        self.assertEqual(bench.pool([a, b], TRUTH), [("re001", "Zed Zee"), ("hv001", "Q Rr")])

    def test_firms_outside_the_key_are_not_scored(self):
        self.assertEqual(bench.score(arm("x", [("zz999", "Anyone")]), TRUTH)["found"], 0)

    def test_free_source_shows_zero_credits(self):
        md = bench.markdown([bench.score(arm("free", [("re001", "Ann Bee")]), TRUTH),
                             bench.score(arm("paid", [], credits=5), TRUTH)])
        self.assertIn("| free | 1 of 3 (33%) | 1 of 3 | 0 | 0 | 100% | 0 |", md)
        self.assertIn("| paid | 0 of 3 (0%) | 0 of 3 | 0 | 0 | 0% | n/a |", md)

    def test_unproven_is_counted_apart_from_wrong(self):
        s = bench.score(arm("x", [("re001", "Di Eff"), ("re001", "Cy Dee"), ("re001", "Ann Bee")]), TRUTH)
        self.assertEqual((s["found"], s["wrong"], s["unproven"], s["precision"]), (1, 1, 1, 0.5))

    def test_cli(self):
        d = tempfile.mkdtemp()
        t, a = os.path.join(d, "truth.json"), os.path.join(d, "arm-x.json")
        for path, data in ((t, TRUTH), (a, arm("x", [("re001", "Ann Bee"), ("re001", "New Person")]))):
            with open(path, "w") as fh:
                json.dump(data, fh)
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["bench", t, a, "--pool"])
        self.assertEqual(out.getvalue(), "re001\tNew Person\n")


if __name__ == "__main__":
    unittest.main()
