"""SerpApi Google search. 1 search per call. Used to find public LinkedIn profiles; it never logs into LinkedIn.
Docs: https://serpapi.com/search-api"""
from ..budget import charged_call
from ..http import Transport, url
from ..keys import need
from ..models import Person

NAME = "serpapi"
CAPABILITIES = ("people",)
TITLES = 'CEO OR President OR COO OR CFO OR Founder OR "Managing Partner" OR Principal OR "Managing Director" OR Owner OR Chairman'


def people(firm_name, titles=TITLES, http=None, budget=None):
    http = http or Transport()
    q = f'site:linkedin.com/in "{firm_name}" ({titles})'
    r = charged_call(budget, NAME, 1, firm_name, lambda a: http.request(
        "GET", url("https://serpapi.com/search.json", engine="google", q=q, num=10, gl="us", hl="en", api_key=need("SERPAPI_API_KEY", account=a))))
    out = []
    for it in r.get("organic_results", []):
        link = it.get("link", "")
        if "linkedin.com/in/" not in link:
            continue
        title = it.get("title", "").replace(" | LinkedIn", "").replace(" - LinkedIn", "")
        parts = [x.strip() for x in title.split(" - ")]
        out.append(Person(name=parts[0], firm=firm_name, title=parts[1] if len(parts) > 2 else "", linkedin=link.split("?")[0],
                          evidence=(title + " | " + it.get("snippet", ""))[:500], source=NAME))
    return out


def balance(http=None, account=1):
    http = http or Transport()
    r = http.request("GET", url("https://serpapi.com/account.json", api_key=need("SERPAPI_API_KEY", account=account)))
    return {"used": r.get("this_month_usage"), "left": r.get("plan_searches_left")}
