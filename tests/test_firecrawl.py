import os
import unittest
from unittest import mock

from leadforge.providers import firecrawl


class FakeHTTP:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def request(self, method, url, headers=None, body=None, **kw):
        self.calls.append((method, url, headers, body))
        return self.reply


@mock.patch.dict(os.environ, {"FIRECRAWL_API_KEY": "test-f"})
class Firecrawl(unittest.TestCase):
    def test_scrape_calls_v2(self):        # v1 answers 410 ENDPOINT_REMOVED
        h = FakeHTTP({"success": True, "data": {"rawHtml": "<p>x</p>"}})
        self.assertEqual(firecrawl.scrape("https://example.com", formats=("rawHtml",), http=h), {"rawHtml": "<p>x</p>"})
        method, url, headers, body = h.calls[0]
        self.assertEqual((method, url, headers["Authorization"]), ("POST", "https://api.firecrawl.dev/v2/scrape", "Bearer test-f"))
        self.assertEqual(body["formats"], ["rawHtml"])

    def test_balance_reads_v2_field(self):
        h = FakeHTTP({"success": True, "data": {"remainingCredits": 924, "planCredits": 1000}})
        self.assertEqual(firecrawl.balance(http=h), {"left": 924})
        self.assertEqual(h.calls[0][1], "https://api.firecrawl.dev/v2/team/credit-usage")


if __name__ == "__main__":
    unittest.main()
