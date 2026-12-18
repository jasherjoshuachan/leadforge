"""Datagma, Lusha and Minelead email finders: request shape, not-found, errors and caps, all with a fake HTTP. Off unless the
key is set (KEYS, check_profile)."""
import os
import unittest
from unittest import mock

from leadforge.budget import Budget, CapReached
from leadforge.http import HTTPError, redact
from leadforge.pipeline import KEYS, ProfileError, check_profile
from leadforge.providers import ALL, datagma, lusha, minelead

NOSLEEP = lambda s: None
ENV = {"DATAGMA_API_KEY": "test-d", "LUSHA_API_KEY": "test-l", "MINELEAD_API_KEY": "test-m"}


class FakeHTTP:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def request(self, method, url, headers=None, body=None, **kw):
        self.calls.append((method, url, headers, body, kw))
        if self.error:
            raise self.error
        return self.reply


@mock.patch.dict(os.environ, ENV)
class Registered(unittest.TestCase):
    def test_each_is_an_email_finder_with_its_key(self):
        for name, key in (("datagma", "DATAGMA_API_KEY"), ("lusha", "LUSHA_API_KEY"), ("minelead", "MINELEAD_API_KEY")):
            self.assertIn("email_find", ALL[name].CAPABILITIES)
            self.assertEqual(KEYS[name], (key,))

    def test_query_keys_never_show_in_an_error(self):
        self.assertNotIn("test-d", redact("https://gateway.datagma.net/x?apiId=test-d&firstName=A"))
        self.assertNotIn("test-m", redact("https://api.minelead.io/v1/find/?key=test-m"))

    def test_off_unless_the_key_is_set(self):
        prof = {"firms_source": "hunter", "states": ["TX"], "people_service": "searxng", "email_finder": ["datagma"],
                "caps": {"hunter_discover": 1, "searxng": 1, "datagma": 1}}
        check_profile(prof, env_check=False)
        with mock.patch.dict(os.environ, {"DATAGMA_API_KEY": ""}):
            with self.assertRaisesRegex(ProfileError, "DATAGMA_API_KEY"):
                check_profile(prof)


@mock.patch.dict(os.environ, ENV)
class Datagma(unittest.TestCase):
    def test_verified_find(self):
        h = FakeHTTP({"email": "t.roe@example.com", "emailDomain": "example.com", "status": "valid", "mxfound": True,
                      "smtpCheck": True, "cachAll": False})
        e = datagma.find_email("Ted", "Roe", "example.com", http=h)
        self.assertEqual((e.email, e.status, e.confidence, e.credits), ("t.roe@example.com", "found", 0.9, 1))
        method, u, headers, body, kw = h.calls[0]
        self.assertEqual(method, "GET")
        self.assertTrue(u.startswith("https://gateway.datagma.net/api/ingress/v8/findEmail?"))
        for part in ("apiId=test-d", "firstName=Ted", "lastName=Roe", "company=example.com"):
            self.assertIn(part, u)

    def test_catch_all_is_a_low_confidence_guess(self):
        e = datagma.find_email("A", "B", "example.com", http=FakeHTTP({"email": "a.b@example.com", "smtpCheck": True, "cachAll": True}))
        self.assertEqual((e.email, e.confidence), ("a.b@example.com", 0.5))

    def test_no_email_or_404_is_a_free_not_found(self):
        for h in (FakeHTTP({"email": "", "status": "not_found"}), FakeHTTP({}),
                  FakeHTTP(error=HTTPError(404, {"message": "not found"}, "u"))):
            e = datagma.find_email("A", "B", "example.com", http=h)
            self.assertEqual((e.email, e.status, e.credits), (None, "not_found", 0))

    def test_other_errors_reach_the_pipeline(self):
        for code in (401, 402, 429):
            with self.assertRaises(HTTPError):
                datagma.find_email("A", "B", "example.com", http=FakeHTTP(error=HTTPError(code, {}, "u")))


@mock.patch.dict(os.environ, ENV)
class Lusha(unittest.TestCase):
    FOUND = {"requestId": "r", "billing": {"creditsCharged": 2},
             "results": [{"id": "x", "clientReferenceId": "1",
                          "emails": [{"email": "jane@gmail.example", "type": "private", "confidence": "A+"},
                                     {"email": "jdoe@example.com", "type": "work", "confidence": "A"}]}]}

    def test_work_email_find(self):
        h = FakeHTTP(self.FOUND)
        e = lusha.find_email("Jane", "Doe", "example.com", http=h)
        self.assertEqual((e.email, e.status, e.confidence, e.credits), ("jdoe@example.com", "found", 0.85, 2))
        method, u, headers, body, _ = h.calls[0]
        self.assertEqual((method, u, headers["api_key"]), ("POST", "https://api.lusha.com/v3/contacts/search-and-enrich", "test-l"))
        self.assertEqual(body["contacts"][0], {"clientReferenceId": "1", "firstName": "Jane", "lastName": "Doe", "companyDomain": "example.com"})
        self.assertEqual(body["reveal"], ["emails"])

    def test_private_only_or_not_found_is_no_address(self):
        for reply in ({"results": [{"emails": [{"email": "jane@gmail.example", "type": "private"}]}]},
                      {"results": [{"error": {"code": "NOT_FOUND", "message": "Contact not found"}}]},
                      {"results": []}):
            e = lusha.find_email("A", "B", "example.com", http=FakeHTTP(reply))
            self.assertEqual((e.email, e.status), (None, "not_found"))

    def test_out_of_credits_and_errors_reach_the_pipeline(self):
        with self.assertRaises(HTTPError):
            lusha.find_email("A", "B", "example.com", http=FakeHTTP({"status": "OUT_OF_CREDITS", "results": []}))
        for code in (401, 402, 403, 429):
            with self.assertRaises(HTTPError):
                lusha.find_email("A", "B", "example.com", http=FakeHTTP(error=HTTPError(code, {}, "u")))

    def test_a_lookup_spends_two_units_of_the_cap(self):
        b = Budget({"lusha": 3}, strict=True)
        lusha.find_email("A", "B", "example.com", http=FakeHTTP(self.FOUND), budget=b)
        with self.assertRaises(CapReached):
            lusha.find_email("A", "B", "example.com", http=FakeHTTP(self.FOUND), budget=b)


@mock.patch.dict(os.environ, ENV)
class Minelead(unittest.TestCase):
    def test_find_with_quality(self):
        h = FakeHTTP({"status": "found", "email": "m.hill@example.com", "quality": 92})
        e = minelead.find_email("Mia", "Hill", "example.com", http=h, sleep=NOSLEEP)
        self.assertEqual((e.email, e.status, e.confidence, e.credits), ("m.hill@example.com", "found", 0.92, 1))
        method, u, _, _, _ = h.calls[0]
        self.assertEqual(method, "GET")
        self.assertTrue(u.startswith("https://api.minelead.io/v1/find/?"))
        for part in ("key=test-m", "firstname=Mia", "lastname=Hill", "domain=example.com"):
            self.assertIn(part, u)

    def test_emails_list_shape_is_read_too(self):
        e = minelead.find_email("A", "B", "example.com", http=FakeHTTP({"status": "found", "emails": [{"email": "a@example.com", "quality": 70}]}), sleep=NOSLEEP)
        self.assertEqual((e.email, e.confidence), ("a@example.com", 0.7))

    def test_not_found(self):
        for reply in ({"status": "not_found"}, {}, {"status": "found", "email": "a.*****@example.com"}):
            e = minelead.find_email("A", "B", "example.com", http=FakeHTTP(reply), sleep=NOSLEEP)
            self.assertEqual((e.email, e.status, e.credits), (None, "not_found", 0))

    def test_each_call_counts_against_the_cap(self):
        b = Budget({"minelead": 1}, strict=True)
        minelead.find_email("A", "B", "example.com", http=FakeHTTP({}), budget=b, sleep=NOSLEEP)
        with self.assertRaises(CapReached):
            minelead.find_email("A", "B", "example.com", http=FakeHTTP({}), budget=b)


class LiveShapes(unittest.TestCase):
    """The replies the live test of 19 Dec 2026 got back, reduced to their fields (made-up names and domains)."""
    @mock.patch.dict(os.environ, ENV)
    def test_datagma_valid_and_not_found(self):
        e = datagma.find_email("T", "G", "example.com", http=FakeHTTP({"email": "t.g@example.com", "status": "Valid", "smtpCheck": None,
                                                                       "cachAll": None, "creditBurn": "1", "currentCredit": "98"}))
        self.assertEqual((e.email, e.confidence, e.credits), ("t.g@example.com", 0.9, 1))
        e = datagma.find_email("G", "K", "example.com", http=FakeHTTP({"email": None, "status": "NotFound", "creditBurn": "0"}))
        self.assertEqual((e.email, e.status, e.credits), (None, "not_found", 0))
        e = datagma.find_email("A", "B", "example.com", http=FakeHTTP({"email": "a@example.com", "status": "MostProbable"}))
        self.assertEqual(e.confidence, 0.5)

    @mock.patch.dict(os.environ, ENV)
    def test_minelead_success_catch_all_not_found(self):
        e = minelead.find_email("T", "G", "example.com", sleep=NOSLEEP,
                                http=FakeHTTP({"status": "success", "email": "t.g@example.com", "quality": 100}))
        self.assertEqual((e.email, e.confidence), ("t.g@example.com", 1.0))
        for reply in ({"status": "catch-all", "email": "no emails found", "message": "catch all domain, no emails found"},
                      {"status": "not found", "email": "no emails found"}):
            e = minelead.find_email("A", "B", "example.com", http=FakeHTTP(reply), sleep=NOSLEEP)
            self.assertEqual((e.email, e.status), (None, "not_found"))

    @mock.patch.dict(os.environ, ENV)
    def test_minelead_waits_between_calls_and_retries_a_wait_answer_once(self):
        slept, now = [], [1000.0]
        clock = lambda: now[0]
        sleep = lambda s: (slept.append(s), now.__setitem__(0, now[0] + s))
        minelead._last[0] = 0.0
        minelead.find_email("A", "B", "example.com", http=FakeHTTP({"status": "not found"}), sleep=sleep, clock=clock)
        now[0] += 5
        minelead.find_email("A", "B", "example.com", http=FakeHTTP({"status": "not found"}), sleep=sleep, clock=clock)
        self.assertEqual(slept, [26.0])                                 # 31 s after the last call
        class Wait(FakeHTTP):
            def request(self, *a, **k):
                self.calls.append(a)
                return ({"status": "error", "message": "You need to wait 29 seconds before making another request"}
                        if len(self.calls) == 1 else {"status": "success", "email": "a@example.com", "quality": 90})
        now[0] += 100
        slept.clear()
        h = Wait()
        e = minelead.find_email("A", "B", "example.com", http=h, sleep=sleep, clock=clock)
        self.assertEqual((e.email, len(h.calls)), ("a@example.com", 2))
        self.assertEqual(slept[0], 30)
        class AlwaysWait(FakeHTTP):
            def request(self, *a, **k):
                return {"status": "error", "message": "You need to wait 30 seconds"}
        with self.assertRaises(HTTPError):
            minelead.find_email("A", "B", "example.com", http=AlwaysWait(), sleep=sleep, clock=clock)

    @mock.patch.dict(os.environ, ENV)
    def test_minelead_never_waits_out_a_long_wait_answer(self):
        slept = []
        h = FakeHTTP({"status": "error", "message": "You need to wait 3600 seconds before making another request"})
        with self.assertRaises(HTTPError):
            minelead.find_email("A", "B", "example.com", http=h, sleep=slept.append, clock=lambda: 10 ** 6)
        self.assertEqual((len(h.calls), [x for x in slept if x > 60]), (1, []))

    @mock.patch.dict(os.environ, ENV)
    def test_datagma_numeric_zero_credit_burn(self):
        e = datagma.find_email("A", "B", "example.com", http=FakeHTTP({"email": "a@example.com", "status": "Valid", "creditBurn": 0}))
        self.assertEqual(e.credits, 0)

    @mock.patch.dict(os.environ, ENV)
    def test_lusha_compliance_restricted_is_a_free_not_found(self):
        e = lusha.find_email("A", "B", "example.com", http=FakeHTTP({"results": [{"clientReferenceId": "1", "error": {
            "code": "COMPLIANCE_RESTRICTED", "message": "Contact is restricted due to compliance rules"}}],
            "billing": {"creditsCharged": 0}}))
        self.assertEqual((e.email, e.status, e.credits), (None, "not_found", 0))
        found = dict(Lusha.FOUND, billing={"creditsCharged": 0})
        self.assertEqual(lusha.find_email("A", "B", "example.com", http=FakeHTTP(found)).credits, 0)


if __name__ == "__main__":
    unittest.main()
