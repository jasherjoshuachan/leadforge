"""A second free account per credit-limited service: its own key (NAME_2), its own part of the monthly cap, one ledger.
Fakes only: no call here leaves the machine and no credit is spent."""
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from leadforge import ledger as L
from leadforge import pipeline
from leadforge.budget import Budget, CapReached, CreditsGone, charged_call, is_out_of_credits
from leadforge.demo import FakeHTTP as DemoHTTP
from leadforge.http import HTTPError
from leadforge.keys import MissingKey, need
from leadforge.ledger import Ledger
from leadforge.providers import ALL, icypeas, lusha, prospeo, snov

MONTH = "2027-01"
NO_CREDITS = {"error": True, "error_code": "INSUFFICIENT_CREDITS"}


def budget(d, caps, who="a", share=None, log=None):
    return Budget({"prospeo": 1000}, strict=True, ledger=Ledger(d, MONTH), monthly_caps={"prospeo": caps}, who=who, share=share, log_path=log)


def spend_lines(path):
    with open(path) as f:
        return [json.loads(x) for x in f]


def rows(d):
    with open(os.path.join(d, MONTH + ".json")) as f:
        return json.load(f)


class Keys(unittest.TestCase):
    @mock.patch.dict(os.environ, {"PROSPEO_API_KEY": "one", "PROSPEO_API_KEY_2": "two", "SNOV_CLIENT_ID_2": "id2"}, clear=True)
    def test_second_account_names_end_in_2(self):
        self.assertEqual(need("PROSPEO_API_KEY"), "one")
        self.assertEqual(need("PROSPEO_API_KEY", account=2), "two")
        with self.assertRaisesRegex(MissingKey, "SNOV_CLIENT_ID_2.*SNOV_CLIENT_SECRET_2|SNOV_CLIENT_SECRET_2"):
            need("SNOV_CLIENT_ID", "SNOV_CLIENT_SECRET", account=2)
        with self.assertRaisesRegex(MissingKey, "PROSPEO_API_KEY_3"):
            need("PROSPEO_API_KEY", account=3)


class OneAccountIsUnchanged(unittest.TestCase):
    def test_a_plain_cap_writes_the_same_ledger_as_before(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "spend.jsonl")
            b = budget(d, 3, log=log)
            for _ in range(3):
                b.spend("prospeo", 1, "x")
                self.assertEqual(b.account, 1)
            with self.assertRaisesRegex(CapReached, "monthly cap 3 reached"):
                b.spend("prospeo")
            self.assertEqual(rows(d), {"prospeo": {"used": 3.0, "by": {"a": 3}}})
            self.assertTrue(all("account" not in x for x in spend_lines(log)))

    def test_a_list_of_one_is_a_plain_cap(self):
        with tempfile.TemporaryDirectory() as d:
            b = budget(d, [2])
            b.spend("prospeo"); b.spend("prospeo")
            with self.assertRaises(CapReached):
                b.spend("prospeo")
            self.assertEqual(rows(d), {"prospeo": {"used": 2.0, "by": {"a": 2}}})

    def test_a_list_cap_with_no_second_key_is_trimmed_to_account_one(self):
        said = []
        env = {"PROSPEO_API_KEY": "one"}
        self.assertEqual(pipeline.live_caps({"prospeo": [80, 80], "exa": 5}, env, said.append), {"prospeo": 80, "exa": 5})
        self.assertIn("PROSPEO_API_KEY_2 is missing", said[0])
        env["PROSPEO_API_KEY_2"] = "two"
        self.assertEqual(pipeline.live_caps({"prospeo": [80, 60], "exa": 5}, env)["prospeo"], [80, 60])
        self.assertEqual(pipeline.live_caps({"prospeo": [80, 60, 40]}, env)["prospeo"], [80, 60])      # no third key

    def test_a_provider_error_with_a_plain_cap_goes_up_and_marks_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            h = FakeProspeo({1: HTTPError(400, NO_CREDITS, "u")})
            with mock.patch.dict(os.environ, {"PROSPEO_API_KEY": "one"}, clear=True), self.assertRaises(HTTPError):
                prospeo.find_email("Jane", "Doe", "acme.test", http=h, budget=budget(d, 80))
            self.assertEqual(rows(d), {"prospeo": {"used": 1.0, "by": {"a": 1}}})     # counted as it always was; no "out"


class SecondAccountSpends(unittest.TestCase):
    def test_account_one_until_its_cap_then_account_two_then_refused(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "spend.jsonl")
            b = budget(d, [2, 3], log=log)
            got = []
            for _ in range(5):
                b.spend("prospeo", 1, "x")
                got.append(b.account)
            self.assertEqual(got, [1, 1, 2, 2, 2])
            with self.assertRaisesRegex(CapReached, r"monthly cap 5 reached"):
                b.spend("prospeo")
            r = rows(d)
            self.assertEqual(r["prospeo"]["used"], 5)                         # the whole service, as every reader expects
            self.assertEqual(r["prospeo#2"], {"used": 3, "by": {"a": 3}})
            self.assertEqual(L.account_used(r, "prospeo", [2, 3]), [2, 3])
            self.assertEqual(L.month_left(r, "prospeo", [2, 3]), 0)
            lines = spend_lines(log)
            self.assertEqual([x.get("account", 1) for x in lines], [1, 1, 2, 2, 2])

    def test_usage_from_before_the_second_account_counts_as_account_one(self):
        with tempfile.TemporaryDirectory() as d:
            Ledger(d, MONTH).try_spend("prospeo", 30, 80, "a")                 # the month so far: one account
            b = budget(d, [80, 80])
            b.spend("prospeo", 50); self.assertEqual(b.account, 1)             # 30 + 50 = 80 fits account 1
            b.spend("prospeo", 1); self.assertEqual(b.account, 2)
            self.assertEqual(L.account_used(rows(d), "prospeo", [80, 80]), [80, 1])

    def test_a_job_with_a_plain_cap_on_the_same_ledger_counts_against_account_one(self):
        with tempfile.TemporaryDirectory() as d:
            b = budget(d, [2, 5])
            b.spend("prospeo")
            Ledger(d, MONTH).try_spend("prospeo", 1, 80, "track2")             # knows nothing of accounts
            b.spend("prospeo")
            self.assertEqual(b.account, 2)

    def test_the_campaign_share_covers_both_accounts(self):
        with tempfile.TemporaryDirectory() as d:
            a = budget(d, [2, 3], who="a", share={"prospeo": 4})
            c = budget(d, [2, 3], who="c", share={"prospeo": 1})
            for _ in range(4):
                a.spend("prospeo")
            with self.assertRaisesRegex(CapReached, "share of the month"):
                a.spend("prospeo")
            c.spend("prospeo")
            self.assertEqual(c.account, 2)
            r = rows(d)
            self.assertEqual(r["prospeo"]["by"], {"a": 4, "c": 1})
            self.assertEqual(r["prospeo#2"]["by"], {"a": 2, "c": 1})

    def test_month_left_sums_the_accounts_and_skips_one_that_is_out(self):
        r = {"prospeo": {"used": 30, "by": {}}, "prospeo#2": {"used": 10, "by": {}}}
        self.assertEqual(L.account_used(r, "prospeo", [50, 60]), [20, 10])
        self.assertEqual(L.month_left(r, "prospeo", [50, 60]), 80)
        self.assertEqual(L.month_left(r, "prospeo", 80), 50)                   # a plain cap, as before
        self.assertIsNone(L.month_left(r, "prospeo", None))
        r["prospeo"]["out"] = [1]
        self.assertEqual(L.month_left(r, "prospeo", [50, 60]), 50)             # account 1 said its credits are gone
        self.assertEqual(L.total_cap([50, 60]), 110)
        self.assertEqual(L.total_cap(80), 80)


class FakeProspeo:
    """Answers by the key it is sent: {1: error or reply, 2: error or reply}."""

    def __init__(self, by_account):
        self.by, self.calls = by_account, []

    def request(self, method, url, headers=None, body=None, **kw):
        acct = {"one": 1, "two": 2}[headers["X-KEY"]]
        self.calls.append(acct)
        r = self.by.get(acct, {"person": {"email": {"email": f"jane@acme.test", "status": "VERIFIED"}}})
        if isinstance(r, Exception):
            raise r
        return r


KEYS_12 = {"PROSPEO_API_KEY": "one", "PROSPEO_API_KEY_2": "two"}


@mock.patch.dict(os.environ, KEYS_12, clear=True)
class OutOfCreditsFallsOver(unittest.TestCase):
    def test_the_same_call_goes_to_account_two_and_is_charged_once(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "spend.jsonl")
            b = budget(d, [80, 80], log=log)
            h = FakeProspeo({1: HTTPError(400, NO_CREDITS, "https://api.prospeo.io")})
            r = prospeo.find_email("Jane", "Doe", "acme.test", http=h, budget=b)
            self.assertEqual((r.email, r.status), ("jane@acme.test", "found"))
            self.assertEqual(h.calls, [1, 2])
            led = rows(d)
            self.assertEqual(led["prospeo"]["used"], 1)                          # once, not twice
            self.assertEqual(led["prospeo"]["by"], {"a": 1})
            self.assertEqual(led["prospeo#2"], {"used": 1, "by": {"a": 1}})
            self.assertEqual(led["prospeo"]["out"], [1])
            self.assertEqual(b.used["prospeo"], 1)
            lines = spend_lines(log)
            self.assertEqual(sum(x["units"] for x in lines), 1)                  # what the run reports as spent
            # account 1 is not tried again this month, by this run or any other
            h2 = FakeProspeo({})
            prospeo.find_email("Ann", "Roe", "acme.test", http=h2, budget=b)
            prospeo.find_email("Ann", "Roe", "acme.test", http=h2, budget=budget(d, [80, 80], who="b"))
            self.assertEqual(h2.calls, [2, 2])
            self.assertEqual(rows(d)["prospeo"]["used"], 3)

    def test_a_cap_that_still_has_room_on_account_one_does_not_bring_it_back(self):
        with tempfile.TemporaryDirectory() as d:
            b = budget(d, [80, 80])
            prospeo.find_email("Jane", "Doe", "acme.test", http=FakeProspeo({1: HTTPError(402, "x", "u")}), budget=b)
            b.spend("prospeo"); self.assertEqual(b.account, 2)

    def test_when_both_accounts_say_no_the_error_goes_up_and_nothing_is_tried_again(self):
        with tempfile.TemporaryDirectory() as d:
            b = budget(d, [80, 80])
            h = FakeProspeo({1: HTTPError(400, NO_CREDITS, "u"), 2: HTTPError(400, NO_CREDITS, "u")})
            with self.assertRaises(HTTPError):
                prospeo.find_email("Jane", "Doe", "acme.test", http=h, budget=b)
            self.assertEqual(h.calls, [1, 2])
            led = rows(d)
            self.assertEqual(led["prospeo"]["out"], [1, 2])
            self.assertEqual(led["prospeo"]["used"], 1)                          # account 2's attempt stays counted, as a failed call always was
            with self.assertRaises(CapReached):
                b.spend("prospeo")

    def test_an_ordinary_error_or_a_rate_limit_marks_nothing(self):
        for err in (HTTPError(500, "boom", "u"), HTTPError(429, "Too many requests, slow down", "u"), HTTPError(401, "bad key", "u")):
            with tempfile.TemporaryDirectory() as d:
                b = budget(d, [80, 80])
                h = FakeProspeo({1: err})
                with self.assertRaises(HTTPError):
                    prospeo.find_email("Jane", "Doe", "acme.test", http=h, budget=b)
                self.assertEqual(h.calls, [1])
                self.assertNotIn("out", rows(d)["prospeo"])
                self.assertEqual(rows(d)["prospeo"]["used"], 1)

    def test_what_counts_as_no_credits(self):
        yes = [HTTPError(402, "", "u"), HTTPError(400, NO_CREDITS, "u"), HTTPError(429, {"id": "usage_limit_reached"}, "u"),
               HTTPError(403, "Insufficient balance", "u"), CreditsGone("x")]
        no = [HTTPError(400, {"error_code": "NO_MATCH"}, "u"), HTTPError(429, "rate limit exceeded", "u"), HTTPError(500, "", "u"), ValueError("x")]
        self.assertTrue(all(is_out_of_credits(e) for e in yes))
        self.assertFalse(any(is_out_of_credits(e) for e in no))

    def test_a_call_with_no_budget_just_runs(self):
        self.assertEqual(charged_call(None, "prospeo", 1, "x", lambda a: ("ran", a)), ("ran", 1))

    def test_the_run_cap_is_not_double_counted_on_the_second_try(self):
        with tempfile.TemporaryDirectory() as d:
            b = Budget({"prospeo": 1}, strict=True, ledger=Ledger(d, MONTH), monthly_caps={"prospeo": [5, 5]}, who="a")
            prospeo.find_email("Jane", "Doe", "acme.test", http=FakeProspeo({1: HTTPError(402, "x", "u")}), budget=b)
            self.assertEqual(b.used["prospeo"], 1)

    def test_the_icypeas_status_inside_a_reply_falls_over_too(self):
        class H:
            def __init__(self):
                self.keys = []

            def request(self, method, url, headers=None, body=None, **kw):
                self.keys.append(headers["Authorization"])
                if url.endswith("/email-search"):
                    return {"item": {"_id": "s1"}}
                st = "INSUFFICIENT_FUNDS" if self.keys[-1] == "one" else "DEBITED"
                it = {"status": st, "results": {"emails": [{"email": "jane@acme.test", "certainty": "sure"}]} if st == "DEBITED" else {}}
                return {"items": [it]}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ICYPEAS_API_KEY": "one", "ICYPEAS_API_KEY_2": "two"}), \
                mock.patch("time.sleep"):
            b = Budget({"icypeas": 5}, strict=True, ledger=Ledger(d, MONTH), monthly_caps={"icypeas": [5, 5]}, who="a")
            r = icypeas.find_email("Jane", "Doe", "acme.test", http=H(), budget=b)
            self.assertEqual(r.email, "jane@acme.test")
            self.assertEqual(rows(d)["icypeas"]["used"], 1)
            self.assertEqual(rows(d)["icypeas#2"]["used"], 1)
            # one account: the same answer as before this change
            with tempfile.TemporaryDirectory() as d2:
                b1 = Budget({"icypeas": 5}, strict=True, ledger=Ledger(d2, MONTH), monthly_caps={"icypeas": 5}, who="a")
                r1 = icypeas.find_email("Jane", "Doe", "acme.test", http=H(), budget=b1)
                self.assertEqual((r1.status, r1.raw_status), ("error", "INSUFFICIENT_FUNDS"))

    def test_lusha_status_in_a_200_reply_falls_over(self):
        class H:
            def __init__(self):
                self.keys = []

            def request(self, method, url, headers=None, body=None, **kw):
                self.keys.append(headers["api_key"])
                if headers["api_key"] == "one":
                    return {"status": "OUT_OF_CREDITS"}
                return {"results": [{"emails": [{"type": "work", "email": "jane@acme.test", "confidence": "A"}]}], "billing": {"creditsCharged": 2}}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"LUSHA_API_KEY": "one", "LUSHA_API_KEY_2": "two"}):
            b = Budget({"lusha": 10}, strict=True, ledger=Ledger(d, MONTH), monthly_caps={"lusha": [10, 10]}, who="a")
            h = H()
            r = lusha.find_email("Jane", "Doe", "acme.test", http=h, budget=b)
            self.assertEqual((r.email, h.keys), ("jane@acme.test", ["one", "two"]))
            self.assertEqual(rows(d)["lusha"]["used"], 2)                        # the call's 2 units, once

    def test_snov_keeps_a_token_per_account(self):
        class H:
            def __init__(self):
                self.log = []

            def request(self, method, url, headers=None, body=None, form=False, **kw):
                if "oauth" in url:
                    self.log.append(("token", body["client_id"]))
                    return {"access_token": "tok-" + body["client_id"], "expires_in": 3000}
                self.log.append((url.rsplit("/", 1)[-1].split("?")[0], headers["Authorization"]))
                if "start" in url:
                    if headers["Authorization"] == "Bearer tok-id1":
                        raise HTTPError(402, "Not enough credits", url)
                    return {"data": {"task_hash": "t"}}
                return {"status": "completed", "data": [{"result": [{"email": "jane@acme.test", "smtp_status": "valid"}]}]}
        env = {"SNOV_CLIENT_ID": "id1", "SNOV_CLIENT_SECRET": "s1", "SNOV_CLIENT_ID_2": "id2", "SNOV_CLIENT_SECRET_2": "s2"}
        snov._tok.clear()
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, env):
            b = Budget({"snov": 5}, strict=True, ledger=Ledger(d, MONTH), monthly_caps={"snov": [5, 5]}, who="a")
            h = H()
            r = snov.find_email("Jane", "Doe", "acme.test", http=h, budget=b, wait=1)
            self.assertEqual(r.email, "jane@acme.test")
            self.assertEqual(h.log[-1], ("result", "Bearer tok-id2"))
            self.assertEqual(rows(d)["snov#2"]["used"], 1)
        snov._tok.clear()


class ProfileChecks(unittest.TestCase):
    BASE = {"states": ["TX"], "ledger_dir": "/tmp/x", "email_finder": "prospeo", "people_service": "tavily",
            "caps": {"hunter_discover": 1, "tavily": 1, "prospeo": 1}}

    def prof(self, **monthly):
        return {**self.BASE, "monthly_caps": {"hunter_discover": 10, "tavily": 10, "prospeo": 80, **monthly}}

    def test_a_list_of_accounts_is_accepted_for_a_keyed_service(self):
        pipeline.check_profile(self.prof(prospeo=[80, 60]), env_check=False)

    def test_a_list_is_refused_where_there_is_no_account(self):
        for svc in ("searxng", "hunter_discover", "smtpcheck"):
            with self.assertRaisesRegex(pipeline.ProfileError, f"monthly_caps.{svc}: a list of accounts"):
                pipeline.check_profile(self.prof(**{svc: [5, 5]}), env_check=False)

    def test_a_malformed_list_is_refused(self):
        for bad in ([], [80, "x"], [80, -1]):
            with self.assertRaisesRegex(pipeline.ProfileError, "one number of at least 0 per account"):
                pipeline.check_profile(self.prof(prospeo=bad), env_check=False)

    def test_shares_are_checked_against_all_accounts_together(self):
        month = time.strftime("%Y-%m")
        share = lambda n: {"monthly_share": {month: {"x": {"prospeo": n}}}, "name": "x"}
        pipeline.check_profile({**self.prof(prospeo=[80, 60]), **share(140)}, env_check=False)
        with self.assertRaisesRegex(pipeline.ProfileError, r"add up to 141, over its monthly cap 140 \(2 accounts\)"):
            pipeline.check_profile({**self.prof(prospeo=[80, 60]), **share(141)}, env_check=False)
        with self.assertRaisesRegex(pipeline.ProfileError, "add up to 81, over its monthly cap 80"):
            pipeline.check_profile({**self.prof(prospeo=80), **share(81)}, env_check=False)


class WholeRun(unittest.TestCase):
    """pipeline.run with the demo's fake network: the first Hunter account says no credits, the run goes on with the second."""

    def test_a_run_uses_account_two_when_account_one_is_out(self):
        keys = []

        class H(DemoHTTP):
            def request(self, method, url, headers=None, body=None, form=False, timeout=60):
                if "email-finder" in url:
                    keys.append(url.split("api_key=")[1])
                    if "api_key=one" in url:
                        raise HTTPError(402, "payment required", url)
                    return {"data": {"email": "jane@acme-realty.example", "score": 90}}
                return super().request(method, url, headers, body, form, timeout)
        env = {"LEADFORGE_ENGINE": "basic", "TAVILY_API_KEY": "x", "HUNTER_API_KEY": "one", "HUNTER_API_KEY_2": "two"}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, env):
            profile = {"states": ["TX"], "industry": "Real Estate", "people_service": "tavily", "per_firm": 2, "max_firms": 5,
                       "skip_words": ["title"], "email_finder": "hunter", "name": "t", "ledger_dir": os.path.join(d, "led"),
                       "caps": {"tavily": 5, "hunter_discover": 2, "hunter": 5},
                       "monthly_caps": {"tavily": 50, "hunter_discover": 50, "hunter": [3, 4]}}
            r = pipeline.run(profile, os.path.join(d, "out"), http=H(), log=lambda *_: None, env_check=False)
            self.assertEqual(r["candidates"], 2)
            self.assertEqual(keys, ["one", "two", "two"])                        # account 1 asked once, then not again
            month = r["month"]
            self.assertEqual(month["hunter"]["used"], 2)
            self.assertEqual(month["hunter#2"]["used"], 2)
            self.assertEqual(month["hunter"]["out"], [1])
            self.assertEqual(r["spend"]["hunter"]["used"], 2)

    def test_the_same_run_with_no_second_key_is_the_old_run(self):
        env = {"LEADFORGE_ENGINE": "basic", "TAVILY_API_KEY": "x", "HUNTER_API_KEY": "one"}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, env, clear=True):
            said = []
            profile = {"states": ["TX"], "industry": "Real Estate", "people_service": "tavily", "per_firm": 2, "max_firms": 5,
                       "skip_words": ["title"], "name": "t", "ledger_dir": os.path.join(d, "led"),
                       "caps": {"tavily": 5, "hunter_discover": 2},
                       "monthly_caps": {"tavily": 50, "hunter_discover": [50, 50]}}
            with self.assertRaisesRegex(pipeline.ProfileError, "hunter_discover"):
                pipeline.run(profile, os.path.join(d, "out"), http=DemoHTTP(), log=said.append, env_check=False)
            profile["monthly_caps"] = {"tavily": 50, "hunter_discover": 50}
            r = pipeline.run(profile, os.path.join(d, "out"), http=DemoHTTP(), log=said.append, env_check=False)
            self.assertEqual(r["candidates"], 2)
            self.assertEqual(set(r["month"]), {"tavily", "hunter_discover"})     # no "#2" rows, no "out"


class EveryKeyedServiceTakesAnAccount(unittest.TestCase):
    def test_each_keyed_provider_reads_its_key_through_need_with_an_account(self):
        """A provider that still called need("X_KEY") with no account would spend account 2's credit and use account 1's key."""
        import inspect
        import re
        for name, mod in ALL.items():
            if name in pipeline.NO_ACCOUNTS or name == "hunter":
                continue
            src = inspect.getsource(mod)
            for call in re.findall(r"need\(([^)]*)\)", src):
                self.assertIn("account=", call, f"{name}: need({call}) ignores the account")


if __name__ == "__main__":
    unittest.main()
