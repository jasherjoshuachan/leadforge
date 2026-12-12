import os
import unittest
from unittest import mock

from leadforge.budget import Budget, CapReached
from leadforge.providers import ALL, searxng


class Fake:
    def __init__(self):
        self.urls = []

    def request(self, method, url, headers=None, body=None, form=False, timeout=60):
        self.urls.append(url)
        return {"results": [
            {"url": "https://www.linkedin.com/in/jane-roe?trk=x", "title": "Jane Roe - President - Example Holdings | LinkedIn", "content": "President at Example Holdings"},
            {"url": "https://www.linkedin.com/in/jane-roe", "title": "Jane Roe - President - Example Holdings | LinkedIn"},
            {"url": "https://uk.linkedin.com/in/jane-roe/", "title": "Jane Roe - President - Example Holdings | LinkedIn"},
            {"url": "http://linkedin.com/in/jane-roe#about", "title": "Jane Roe - President - Example Holdings | LinkedIn"},
            {"url": "https://www.canva.com/banners/", "title": "Banners"}]}


@mock.patch.dict(os.environ, {"SEARXNG_URL": "http://127.0.0.1:8888/"})
class SearxngConnector(unittest.TestCase):
    def test_registered_as_a_people_service(self):
        self.assertIn("searxng", ALL)
        self.assertIn("people", ALL["searxng"].CAPABILITIES)

    def test_reads_linkedin_profiles_once_each_and_drops_other_pages(self):
        http = Fake()
        out = searxng.people("Example Holdings", http=http)
        self.assertEqual([(p.name, p.title, p.linkedin) for p in out], [("Jane Roe", "President", "https://www.linkedin.com/in/jane-roe")])
        self.assertEqual(len(http.urls), len(searxng.QUERIES))
        self.assertTrue(all(u.startswith("http://127.0.0.1:8888/search?") and "format=json" in u for u in http.urls))

    def test_a_website_search_is_logged_by_firm_name(self):
        """engine tools read <run>/spend.jsonl for 'website <firm name>' lines to know which firms a run already searched
        (including those with no website); this pins that format."""
        import json
        import tempfile
        log = os.path.join(tempfile.mkdtemp(), "spend.jsonl")
        b = Budget({"searxng": 5}, log_path=log, strict=True)
        searxng.website("Example Holdings LLC", "Dallas", "TX", http=Fake(), budget=b)
        with open(log) as fh:
            self.assertEqual([json.loads(x)["what"] for x in fh], ["website Example Holdings LLC"])

    def test_every_query_counts_against_the_cap(self):
        b = Budget({"searxng": 1}, strict=True)
        with self.assertRaises(CapReached):
            searxng.people("Example Holdings", http=Fake(), budget=b)


if __name__ == "__main__":
    unittest.main()
