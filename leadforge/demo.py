"""Demo: the whole pipeline on made-up data. No keys, no network. Shows what a run produces."""
from .http import Transport
from . import pipeline

SAMPLE = {
    "discover": {"data": [{"organization": "Acme Realty Group", "domain": "acme-realty.example"},
                          {"organization": "Sample Title Company", "domain": "sampletitle.example"},
                          {"organization": "Northwind Residential", "domain": "northwind.example"}],
                 "meta": {"results": 3}},
    "Acme Realty Group": [{"url": "https://www.linkedin.com/in/jane-doe-demo", "title": "Jane Doe - CEO - Acme Realty Group",
                           "content": "# Jane Doe\nHeadline: CEO at Acme Realty Group"},
                          {"url": "https://www.linkedin.com/in/john-roe-demo", "title": "John Roe - Leasing Agent - Acme Realty Group",
                           "content": "# John Roe\nHeadline: Leasing Agent at Acme Realty Group"}],
    "Northwind Residential": [{"url": "https://www.linkedin.com/in/ana-lee-demo", "title": "Ana Lee - President - Northwind Residential",
                               "content": "# Ana Lee\nHeadline: President at Northwind Residential"}],
}


class FakeHTTP(Transport):
    def request(self, method, url, headers=None, body=None, form=False, timeout=60):
        if "hunter.io" in url:
            return SAMPLE["discover"]
        if "tavily" in url:
            firm = body["query"].split('"')[1]
            return {"results": SAMPLE.get(firm, [])}
        return {}


def run_demo(out_dir):
    import os
    added = [k for k in ("HUNTER_API_KEY", "TAVILY_API_KEY") if k not in os.environ]
    for k in added:
        os.environ[k] = "demo"
    profile = {"states": ["TX"], "industry": "Real Estate", "people_service": "tavily", "per_firm": 2, "max_firms": 5,
               "skip_words": ["title"], "caps": {"tavily": 5, "hunter_discover": 2}}
    try:
        return pipeline.run(profile, out_dir, http=FakeHTTP(), log=lambda *_: None, env_check=False)
    finally:
        for k in added:
            del os.environ[k]
