"""Exa people search: request shape, current-role reading, 402 as a cap, all with a fake HTTP."""
import os
import unittest
from unittest import mock

from leadforge.budget import Budget, CapReached
from leadforge.http import HTTPError
from leadforge.pipeline import KEYS
from leadforge.providers import ALL, exa


class FakeHTTP:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def request(self, method, url, headers=None, body=None, **kw):
        self.calls.append((method, url, headers, body))
        if self.error:
            raise self.error
        return self.reply


def person(name, roles, loc="Austin, Texas, United States", url="https://linkedin.com/in/x-1"):
    work = [{"title": t, "company": {"name": c}, "dates": {"from": "2020-01-01", "to": to}} for t, c, to in roles]
    return {"title": name, "url": url, "entities": [{"type": "person", "properties": {"name": name, "location": loc, "workHistory": work}}]}


@mock.patch.dict(os.environ, {"EXA_API_KEY": "test-x"})
class ExaPeople(unittest.TestCase):
    def test_registered_as_people_with_its_key(self):
        self.assertIn("people", ALL["exa"].CAPABILITIES)
        self.assertEqual(KEYS["exa"], ("EXA_API_KEY",))
        self.assertTrue(exa.NEEDS_DOMAIN)

    def test_request_names_firm_domain_and_titles_in_the_people_category(self):
        h = FakeHTTP({"results": []})
        exa.people("Acme Homes", titles='President OR COO OR "Chief Financial Officer"', domain="acmehomes.com", http=h)
        method, url, headers, body = h.calls[0]
        self.assertEqual((method, url), ("POST", "https://api.exa.ai/search"))
        self.assertEqual(headers, {"x-api-key": "test-x"})
        self.assertEqual(body["category"], "people")
        self.assertEqual(body["query"], "Acme Homes (acmehomes.com) President, COO, Chief Financial Officer")

    def test_current_role_becomes_title_and_evidence_past_roles_ignored(self):
        h = FakeHTTP({"results": [person("Pat Doe", [("Intern", "Old Co", "2010-01-01"), ("President", "Acme Homes", None)])]})
        [p] = exa.people("Acme Homes", domain="acmehomes.com", http=h)
        self.assertEqual((p.name, p.title, p.source), ("Pat Doe", "President", "exa"))
        self.assertTrue(p.evidence.startswith("Pat Doe - President at Acme Homes | Current role: President at Acme Homes"))
        self.assertIn("Location: Austin, Texas, United States", p.evidence)
        self.assertNotIn("Old Co", p.evidence)
        self.assertEqual(p.linkedin, "https://linkedin.com/in/x-1")

    def test_two_current_roles_keeps_the_one_at_the_searched_firm(self):
        h = FakeHTTP({"results": [person("Pat Doe", [("Board Member", "City Bank", None), ("CEO", "The Acme Homes", None)])]})
        [p] = exa.people("Acme Homes", http=h)
        self.assertEqual(p.title, "CEO")
        self.assertTrue(p.evidence.startswith("Pat Doe - CEO at The Acme Homes | Current role: CEO at The Acme Homes | Also: Board Member at City Bank"))

    def test_result_without_a_person_entity_is_skipped(self):
        h = FakeHTTP({"results": [{"title": "Some page", "url": "https://example.org"}]})
        self.assertEqual(exa.people("Acme Homes", http=h), [])

    def test_person_with_no_current_role_is_skipped(self):
        h = FakeHTTP({"results": [person("Lee Roe", [("CEO", "Acme Homes", "2019-01-01")])]})
        self.assertEqual(exa.people("Acme Homes", http=h), [])

    def test_non_linkedin_profile_keeps_no_link(self):
        h = FakeHTTP({"results": [person("Pat Doe", [("Owner", "Acme Homes", None)], url="https://example.org/pat")]})
        self.assertEqual(exa.people("Acme Homes", http=h)[0].linkedin, "")

    def test_402_is_a_cap_not_an_error(self):
        h = FakeHTTP(error=HTTPError(402, "credits", "https://api.exa.ai/search"))
        with self.assertRaises(CapReached):
            exa.people("Acme Homes", http=h)

    def test_other_errors_pass_through(self):
        h = FakeHTTP(error=HTTPError(500, "x", "https://api.exa.ai/search"))
        with self.assertRaises(HTTPError):
            exa.people("Acme Homes", http=h)

    def test_spends_one_search_before_the_call(self):
        b = Budget({"exa": 1}, strict=True)
        h = FakeHTTP({"results": []})
        exa.people("Acme Homes", http=h, budget=b)
        with self.assertRaises(CapReached):
            exa.people("Beta Homes", http=h, budget=b)
        self.assertEqual(len(h.calls), 1)


if __name__ == "__main__":
    unittest.main()
