import os
import unittest
from unittest import mock

from leadforge.budget import Budget, CapReached
from leadforge.http import HTTPError
from leadforge.pipeline import KEYS, _email
from leadforge.providers import ALL, getprospect, prospeo


class FakeHTTP:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def request(self, method, url, headers=None, body=None, **kw):
        self.calls.append((method, url, headers, body, kw))
        if self.error:
            raise self.error
        return self.reply


@mock.patch.dict(os.environ, {"PROSPEO_API_KEY": "test-p", "GETPROSPECT_API_KEY": "test-g"})
class Prospeo(unittest.TestCase):
    def test_registered_with_its_key(self):
        self.assertIn("email_find", ALL["prospeo"].CAPABILITIES)
        self.assertEqual(KEYS["prospeo"], ("PROSPEO_API_KEY",))

    def test_verified_find(self):
        h = FakeHTTP({"error": False, "free_enrichment": False, "person": {"email": {"email": "t.roe@example.com", "status": "VERIFIED"}}})
        e = prospeo.find_email("Ted", "Roe", "example.com", http=h)
        self.assertEqual((e.email, e.status, e.confidence, e.credits), ("t.roe@example.com", "found", 0.95, 1))
        method, url, headers, body, _ = h.calls[0]
        self.assertEqual((method, url, headers["X-KEY"]), ("POST", "https://api.prospeo.io/enrich-person", "test-p"))
        self.assertEqual(body["data"], {"first_name": "Ted", "last_name": "Roe", "company_website": "example.com"})

    def test_no_match_is_a_free_not_found(self):
        h = FakeHTTP(error=HTTPError(400, {"error": True, "error_code": "NO_MATCH"}, "https://api.prospeo.io/enrich-person"))
        e = prospeo.find_email("A", "B", "example.com", http=h)
        self.assertEqual((e.email, e.status, e.credits), (None, "not_found", 0))

    def test_other_errors_reach_the_pipeline(self):
        h = FakeHTTP(error=HTTPError(400, {"error": True, "error_code": "INSUFFICIENT_CREDITS"}, "u"))
        with self.assertRaises(HTTPError):
            prospeo.find_email("A", "B", "example.com", http=h)

    def test_masked_or_missing_address_is_not_an_address(self):
        for em in ({"email": "ted.*****@example.com", "status": "VERIFIED"}, {}):
            e = prospeo.find_email("A", "B", "example.com", http=FakeHTTP({"person": {"email": em}}))
            self.assertIsNone(e.email)

    def test_unverified_guess_gets_low_confidence(self):
        e = prospeo.find_email("A", "B", "example.com", http=FakeHTTP({"person": {"email": {"email": "a@example.com", "status": "UNVERIFIED"}}}))
        self.assertEqual(e.confidence, 0.5)

    def test_each_call_counts_against_the_cap(self):
        b = Budget({"prospeo": 1}, strict=True)
        h = FakeHTTP({"person": {}})
        prospeo.find_email("A", "B", "example.com", http=h, budget=b)
        with self.assertRaises(CapReached):
            prospeo.find_email("A", "B", "example.com", http=h, budget=b)


@mock.patch.dict(os.environ, {"PROSPEO_API_KEY": "test-p", "GETPROSPECT_API_KEY": "test-g"})
class GetProspect(unittest.TestCase):
    def test_registered_with_its_key(self):
        self.assertIn("email_find", ALL["getprospect"].CAPABILITIES)
        self.assertEqual(KEYS["getprospect"], ("GETPROSPECT_API_KEY",))

    def test_valid_find_on_another_domain_is_kept(self):
        h = FakeHTTP({"success": True, "data": {"email": "b.k@other.example", "status": "valid", "domain_status": "valid"}})
        e = getprospect.find_email("B", "K", "example.com", http=h)
        self.assertEqual((e.email, e.status, e.confidence, e.credits), ("b.k@other.example", "found", 0.9, 1))
        method, url, headers, body, kw = h.calls[0]
        self.assertEqual((method, url, headers["x-api-key"], kw["timeout"]), ("POST", "https://api.getprospect.com/v2/email/find", "test-g", 100))
        self.assertEqual(body["data"], {"first_name": "B", "last_name": "K", "domain": "example.com"})

    def test_not_found_with_200_or_error_status(self):
        for h in (FakeHTTP({"success": False, "data": {"status": "not_found"}, "errors": [{"name": "NOT_FOUND"}]}),
                  FakeHTTP(error=HTTPError(404, {"success": False, "errors": [{"name": "NOT_FOUND"}]}, "u"))):
            e = getprospect.find_email("A", "B", "example.com", http=h)
            self.assertEqual((e.email, e.status, e.credits), (None, "not_found", 0))

    def test_timeout_is_pending_and_free(self):
        e = getprospect.find_email("A", "B", "example.com", http=FakeHTTP(error=HTTPError(408, {"errors": [{"name": "TIMEOUT"}]}, "u")))
        self.assertEqual((e.status, e.credits), ("pending", 0))

    def test_no_credits_reaches_the_pipeline(self):
        with self.assertRaises(HTTPError):
            getprospect.find_email("A", "B", "example.com", http=FakeHTTP(error=HTTPError(402, {"errors": [{"name": "PAYMENT_REQUIRED"}]}, "u")))

    def test_accept_all_or_other_status_is_not_kept(self):
        for d in ({"email": "a@example.com", "status": "accept_all"}, {"status": "valid"}):
            self.assertIsNone(getprospect.find_email("A", "B", "example.com", http=FakeHTTP({"data": d})).email)


class Chain(unittest.TestCase):
    def test_prospeo_miss_falls_through_to_getprospect(self):
        class F:
            def __init__(self, name, email):
                self.NAME, self.email = name, email

            def find_email(self, *a, **k):
                from leadforge.models import EmailFind
                return EmailFind(self.email, 0.9 if self.email else None, "found" if self.email else "not_found", self.NAME)

        class V:
            NAME = "v"

            def verify(self, email, **k):
                from leadforge.models import Verify
                return Verify(email, "deliverable", "v", 1, "")

        row = {}
        call = lambda fn, *a, soft_cap=False, **kw: fn(*a, **kw)
        _email(row, ("Brian", "K"), "example.com", [F("prospeo", None), F("getprospect", "brian.k@other.example")], [V()], set(), call)
        self.assertEqual((row["email"], row["email_source"], row["email_verdict"]), ("brian.k@other.example", "getprospect", "deliverable"))


if __name__ == "__main__":
    unittest.main()
