"""Firecrawl: read a page as markdown (1 credit) or list a site's links.
Docs: https://docs.firecrawl.dev (API v2: v1 answers 410 ENDPOINT_REMOVED since Dec 2026)"""
from ..budget import charged_call
from ..http import Transport
from ..keys import need

NAME = "firecrawl"
CAPABILITIES = ("page",)


def scrape(page_url, formats=("markdown",), http=None, budget=None):
    http = http or Transport()
    body = {"url": page_url, "formats": list(formats), "onlyMainContent": False, "timeout": 45000}
    r = charged_call(budget, NAME, 1, page_url, lambda a: http.request(
        "POST", "https://api.firecrawl.dev/v2/scrape", headers={"Authorization": "Bearer " + need("FIRECRAWL_API_KEY", account=a)}, body=body, timeout=120))
    return r.get("data") or {}


def balance(http=None, account=1):
    http = http or Transport()
    d = http.request("GET", "https://api.firecrawl.dev/v2/team/credit-usage", headers={"Authorization": "Bearer " + need("FIRECRAWL_API_KEY", account=account)}).get("data") or {}
    return {"left": d.get("remainingCredits", d.get("remaining_credits"))}
