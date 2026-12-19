"""People Data Labs person search: request shape, site check, title and profile reading, 402 as a cap, 404 as nobody. Fake HTTP."""
import os
import unittest
from unittest import mock

from leadforge.budget import Budget, CapReached
from leadforge.http import HTTPError
from leadforge.pipeline import KEYS
from leadforge.providers import ALL, pdl


class FakeHTTP:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, []

    def request(self, method, url, headers=None, body=None, **kw):
        self.calls.append((method, url, headers, body))
        if self.error:
            raise self.error
        return self.reply


def rec(name, title, site="acmehomes.com", company="acme homes", link="linkedin.com/in/pat-doe-1"):
    return {"full_name": name, "job_title": title, "job_company_name": company, "job_company_website": site, "linkedin_url": link,
            "job_start_date": "2019-03", "location_country": "united states", "work_email": True}


@mock.patch.dict(os.environ, {"PDL_API_KEY": "test-p"})
class PdlPeople(unittest.TestCase):
    def test_registered_as_people_with_its_key(self):
        self.assertIn("people", ALL["pdl"].CAPABILITIES)
        self.assertEqual(KEYS["pdl"], ("PDL_API_KEY",))
        self.assertTrue(pdl.NEEDS_DOMAIN)

    def test_request_asks_by_bare_website_at_owner_and_c_level_for_three(self):
        h = FakeHTTP({"data": []})
        pdl.people("Acme Homes", domain="https://www.AcmeHomes.com/about", http=h)
        method, url, headers, body = h.calls[0]
        self.assertEqual((method, url, headers), ("POST", "https://api.peopledatalabs.com/v5/person/search", {"X-Api-Key": "test-p"}))
        self.assertEqual(body, {"query": {"bool": {"must": [{"term": {"job_company_website": "acmehomes.com"}},
                                                            {"terms": {"job_title_levels": ["owner", "cxo"]}}]}}, "size": 3})

    def test_no_domain_asks_nothing(self):
        h = FakeHTTP({"data": []})
        self.assertEqual(pdl.people("Acme Homes", http=h), [])
        self.assertEqual(h.calls, [])

    def test_a_record_becomes_a_person_with_title_profile_and_evidence(self):
        h = FakeHTTP({"data": [rec("pat doe", "president")]})
        [p] = pdl.people("Acme Homes", domain="acmehomes.com", http=h)
        self.assertEqual((p.name, p.title, p.linkedin, p.source), ("Pat Doe", "President", "https://linkedin.com/in/pat-doe-1", "pdl"))
        self.assertEqual(p.evidence, "Pat Doe - President at Acme Homes | Current role: President at Acme Homes (since 2019-03) | Location: United States")

    def test_a_profile_at_another_site_or_without_a_title_is_dropped(self):
        h = FakeHTTP({"data": [rec("lee roe", "ceo", site="othersite.com"), rec("kim poe", ""), rec("pat doe", "owner")]})
        self.assertEqual([p.name for p in pdl.people("Acme Homes", domain="acmehomes.com", http=h)], ["Pat Doe"])

    def test_spends_the_profiles_it_may_return_up_front(self):
        b = Budget({"pdl": 4}, strict=True)
        pdl.people("Acme Homes", domain="acmehomes.com", http=FakeHTTP({"data": []}), budget=b)
        with self.assertRaises(CapReached):
            pdl.people("Acme Homes", domain="acmehomes.com", http=FakeHTTP({"data": []}), budget=b)

    def test_402_is_a_cap_404_is_nobody_and_other_errors_pass_through(self):
        with self.assertRaises(CapReached):
            pdl.people("Acme Homes", domain="acmehomes.com", http=FakeHTTP(error=HTTPError(402, "credits", pdl.URL)))
        self.assertEqual(pdl.people("Acme Homes", domain="acmehomes.com", http=FakeHTTP(error=HTTPError(404, "none", pdl.URL))), [])
        with self.assertRaises(HTTPError):
            pdl.people("Acme Homes", domain="acmehomes.com", http=FakeHTTP(error=HTTPError(500, "x", pdl.URL)))


if __name__ == "__main__":
    unittest.main()
