"""Regression tests for the 10 Dec 2026 code review (public repo)."""
import os
import sys
import tempfile
import types
import unittest

from leadforge import pipeline, plugins
from leadforge.budget import Budget, CapReached
from leadforge.http import Transport, HTTPError
from leadforge.demo import FakeHTTP


class StrictBudget(unittest.TestCase):
    def test_uncapped_service_refused(self):
        with self.assertRaises(CapReached):
            Budget({"tavily": 5}, strict=True).spend("hunter")

    def test_zero_cap_means_do_not_use(self):
        with self.assertRaises(CapReached):
            Budget({"hunter": 0}, strict=True).spend("hunter")


class ProfileCheck(unittest.TestCase):
    base = {"states": ["TX"], "people_service": "tavily", "caps": {"hunter_discover": 1, "tavily": 1}}

    def test_ok(self):
        pipeline.check_profile(self.base, env_check=False)

    def test_unknown_service_and_wrong_capability_and_missing_cap(self):
        for extra, needle in (({"email_finder": "hunterr"}, "unknown service"), ({"email_finder": "tavily"}, "cannot do"),
                              ({"email_finder": "skrapp"}, "no cap for 'skrapp'")):
            with self.assertRaises(pipeline.ProfileError) as c:
                pipeline.check_profile({**self.base, **extra}, env_check=False)
            self.assertIn(needle, str(c.exception))

    def test_website_words_must_be_a_list_of_words(self):
        pipeline.check_profile({**self.base, "website_words": ["real estate", "apartment"]}, env_check=False)
        for bad in ("real estate", ["re"], [1], ["real estate", ""]):
            with self.assertRaises(pipeline.ProfileError) as c:
                pipeline.check_profile({**self.base, "website_words": bad}, env_check=False)
            self.assertIn("website_words", str(c.exception))

    def test_missing_key_refused_before_spending(self):
        os.environ.pop("SKRAPP_API_KEY", None)
        with self.assertRaises(pipeline.ProfileError) as c:
            pipeline.check_profile({**self.base, "email_finder": "skrapp", "caps": {**self.base["caps"], "skrapp": 1}}, env_check=True)
        self.assertIn("SKRAPP_API_KEY", str(c.exception))


class Names(unittest.TestCase):
    def test_split_name(self):
        self.assertEqual(pipeline.split_name("Jane Doe, CPA"), ("Jane", "Doe"))
        self.assertEqual(pipeline.split_name("John Smith Jr."), ("John", "Smith"))
        self.assertEqual(pipeline.split_name("Hon. Jon C. Porter"), ("Jon", "Porter"))
        self.assertEqual(pipeline.split_name("Rev Mary Ann Lee"), ("Mary", "Lee"))
        self.assertEqual(pipeline.split_name("Hon Lam Chan"), ("Hon", "Chan"))
        self.assertEqual(pipeline.split_name("Hon Lam"), ("Hon", "Lam"))
        self.assertEqual(pipeline.split_name("Honorable Jane Roe"), ("Jane", "Roe"))
        self.assertIsNone(pipeline.split_name("Sir Jones"))
        self.assertIsNone(pipeline.split_name("Miss Smith"))
        self.assertIsNone(pipeline.split_name(""))
        self.assertIsNone(pipeline.split_name("#"))


class OneErrorDoesNotLoseTheRun(unittest.TestCase):
    def test_rows_survive_a_failed_firm(self):
        class Flaky(FakeHTTP):
            def request(self, method, url, headers=None, body=None, form=False, timeout=60):
                if "tavily" in url and "Northwind" in (body or {}).get("query", ""):
                    raise HTTPError(432, "plan limit", url)
                return super().request(method, url, headers, body, form, timeout)
        env = dict(os.environ)
        os.environ.update(LEADFORGE_ENGINE="basic", TAVILY_API_KEY="x", HUNTER_API_KEY="x")
        try:
            with tempfile.TemporaryDirectory() as d:
                profile = {"states": ["TX"], "industry": "Real Estate", "people_service": "tavily", "per_firm": 2, "max_firms": 5,
                           "skip_words": ["title"], "caps": {"tavily": 5, "hunter_discover": 2}}
                r = pipeline.run(profile, d, http=Flaky(), log=lambda *_: None, env_check=False)
                rows = open(r["file"]).read()
        finally:
            os.environ.clear(); os.environ.update(env)
        self.assertIn("Jane Doe", rows)
        self.assertEqual(len(r["errors"]), 1)
        self.assertIn("Ceo", rows.title())


class EngineLoading(unittest.TestCase):
    def test_broken_engine_is_an_error_not_a_silent_fallback(self):
        mod = types.ModuleType("broken_engine_pkg")
        sys.modules.pop("broken_engine_pkg", None)
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "broken_engine_pkg.py"), "w").write("import no_such_dependency_xyz\n")
            sys.path.insert(0, d)
            os.environ["LEADFORGE_ENGINE"] = "broken_engine_pkg"
            try:
                with self.assertRaises(ModuleNotFoundError):
                    plugins.load()
            finally:
                del os.environ["LEADFORGE_ENGINE"]; sys.path.remove(d)

    def test_explicit_engine_that_is_missing_is_an_error(self):
        os.environ["LEADFORGE_ENGINE"] = "no_such_engine_pkg"
        try:
            with self.assertRaises(ModuleNotFoundError):
                plugins.load()
        finally:
            del os.environ["LEADFORGE_ENGINE"]


if __name__ == "__main__":
    unittest.main()


class RoundTwo(unittest.TestCase):
    def setUp(self):
        self._env = dict(os.environ)

    def tearDown(self):
        os.environ.clear(); os.environ.update(self._env)

    def test_email_cap_keeps_the_row_and_the_run(self):
        from leadforge.models import EmailFind

        class WithEmail(FakeHTTP):
            def request(self, method, url, headers=None, body=None, form=False, timeout=60):
                if "email-finder" in url:
                    return {"data": {"email": "jane@acme-realty.example", "score": 90}}
                return super().request(method, url, headers, body, form, timeout)
        os.environ.update(LEADFORGE_ENGINE="basic", TAVILY_API_KEY="x", HUNTER_API_KEY="x", EMAILABLE_API_KEY="x")
        with tempfile.TemporaryDirectory() as d:
            profile = {"states": ["TX"], "industry": "Real Estate", "people_service": "tavily", "per_firm": 2, "max_firms": 5,
                       "skip_words": ["title"], "email_finder": "hunter", "email_verifier": "emailable",
                       "caps": {"tavily": 5, "hunter_discover": 2, "hunter": 1, "emailable": 0}}
            r = pipeline.run(profile, d, http=WithEmail(), log=lambda *_: None, env_check=False)
            rows = open(r["file"]).read()
        self.assertEqual(r["candidates"], 2)                        # Ana Lee still searched after the caps ran out
        self.assertIn("jane@acme-realty.example", rows)            # the paid email is kept
        self.assertIn("skipped (cap)", rows)

    def test_timeout_is_not_resent(self):
        import socket
        import urllib.request
        calls = []

        def boom(*a, **k):
            calls.append(1)
            raise socket.timeout("timed out")
        orig = urllib.request.urlopen
        urllib.request.urlopen = boom
        try:
            with self.assertRaises(HTTPError):
                Transport().request("GET", "https://example.invalid/x?api_key=SECRET")
        finally:
            urllib.request.urlopen = orig
        self.assertEqual(len(calls), 1)

    def test_states_required(self):
        with self.assertRaises(pipeline.ProfileError):
            pipeline.check_profile({"people_service": "tavily", "caps": {"hunter_discover": 1, "tavily": 1}}, env_check=False)

    def test_dr_prefix(self):
        self.assertEqual(pipeline.split_name("Dr. Jane Doe"), ("Jane", "Doe"))
