"""SearXNG: your own search relay (open source, https://docs.searxng.org). It asks several search engines at once and
returns their results as JSON, so there is no monthly allowance to buy. Run it yourself and point SEARXNG_URL at it
(e.g. http://127.0.0.1:8888); its settings must allow the json format. The engines behind it still slow down or block
a busy address, so keep a cap. Used like serpapi: public LinkedIn profiles from a search; it never logs into LinkedIn."""
import re

from ..http import Transport, url
from ..keys import need
from ..models import Person
from .serpapi import TITLES

NAME = "searxng"
CAPABILITIES = ("people",)


def search(q, http=None):
    http = http or Transport()
    base = need("SEARXNG_URL").rstrip("/")
    return http.request("GET", url(base + "/search", q=q, format="json", language="en-US", safesearch=0))


# Bing (what usually answers through SearXNG) mostly ignores Google's site: operator and long OR lists: with the serpapi
# query it returned unrelated pages (design-template sites for a firm named like a common word). Two plain queries found more
# real bosses (on 8 firms the first query missed: 1 became 4) in a 10 Dec 2026 comparison. Each query is one unit of the cap.
QUERIES = ('"{firm}" CEO OR President OR Owner OR Founder linkedin', 'linkedin.com/in "{firm}" president')


def people(firm_name, titles=TITLES, http=None, budget=None):
    out, links = [], set()
    for tpl in QUERIES:
        if budget:
            budget.spend(NAME, 1, firm_name)
        r = search(tpl.format(firm=firm_name), http)
        for it in r.get("results", []):
            link = (it.get("url") or "").split("?")[0].split("#")[0].rstrip("/")
            # one form per profile (as pipeline.py writes it), so uk.linkedin.com/in/x/ and www.linkedin.com/in/x are one person
            link = re.sub(r"^https?://([a-z]{2,3}\.)?linkedin\.com", "https://www.linkedin.com", link)
            if "linkedin.com/in/" not in link or link in links:
                continue
            links.add(link)
            title = (it.get("title") or "").replace(" | LinkedIn", "").replace(" - LinkedIn", "")
            parts = [x.strip() for x in title.split(" - ")]
            out.append(Person(name=parts[0], firm=firm_name, title=parts[1] if len(parts) > 2 else "", linkedin=link,
                              evidence=(title + " | " + (it.get("content") or ""))[:500], source=NAME))
    return out


def status(http=None):
    """Which engines answered the last test search and which were blocked (SearXNG's own report)."""
    r = search("leadforge test", http)
    return {"results": len(r.get("results", [])), "blocked": r.get("unresponsive_engines", [])}
