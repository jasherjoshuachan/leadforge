"""Tavily search, restricted to linkedin.com. 1 credit per basic search. Its result text often carries
"Headline: ..." and "Current role: ..." lines, which the vetting step reads.
Docs: https://docs.tavily.com"""
from ..http import Transport
from ..keys import need
from ..models import Person

NAME = "tavily"
CAPABILITIES = ("people",)
TITLES = "CEO OR President OR CFO OR COO OR Founder OR Principal OR Owner"


def people(firm_name, titles=TITLES, http=None, budget=None):
    http = http or Transport()
    if budget:
        budget.spend(NAME, 1, firm_name)
    r = http.request("POST", "https://api.tavily.com/search", headers={"Authorization": "Bearer " + need("TAVILY_API_KEY")},
                     body={"query": f'"{firm_name}" {titles} linkedin', "include_domains": ["linkedin.com"], "max_results": 10})
    out = []
    for x in r.get("results", []):
        link = x.get("url", "")
        if "linkedin.com/in/" not in link:
            continue
        content = x.get("content") or ""
        name = content.split("\n")[0].lstrip("# ").strip() if content.startswith("#") else x.get("title", "").split(" - ")[0].strip()
        parts = [p.strip() for p in x.get("title", "").replace(" | LinkedIn", "").split(" - ")]
        out.append(Person(name=name, firm=firm_name, title=parts[1] if len(parts) > 2 else "", linkedin=link.split("?")[0],
                          evidence=(x.get("title", "") + " | " + content)[:800], source=NAME))
    return out


def balance(http=None):
    http = http or Transport()
    a = http.request("GET", "https://api.tavily.com/usage", headers={"Authorization": "Bearer " + need("TAVILY_API_KEY")}).get("account") or {}
    return {"used": a.get("plan_usage"), "limit": a.get("plan_limit")}
