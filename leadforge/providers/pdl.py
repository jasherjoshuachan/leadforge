"""People Data Labs person search: the people its index holds at a firm's website whose current job is at owner or C-suite
level, each with their current title and LinkedIn profile. The free plan gives 100 credits a month with no card (contact
fields are hidden, names, titles and profiles are not); a search costs 1 credit per profile returned, so a call asks for at
most SIZE profiles and spends SIZE units of the budget up front. PDL refuses with 402 when the month's credits are used up,
reported as a cap reached; 404 means nobody matched. Docs: https://docs.peopledatalabs.com/docs/person-search-api"""
import re

from ..budget import CapReached, charged_call
from ..http import HTTPError, Transport
from ..keys import need
from ..models import Person

NAME = "pdl"
CAPABILITIES = ("people",)
NEEDS_DOMAIN = True
SIZE = 3                                   # profiles per firm = credits per call at most
LEVELS = ["owner", "cxo"]                  # PDL's own title levels: owners, founders and C-suite (CEO, president, COO ...)
URL = "https://api.peopledatalabs.com/v5/person/search"


def _site(domain):
    d = re.sub(r"^https?://", "", (domain or "").strip().lower())
    return d.split("/")[0].removeprefix("www.")


def people(firm_name, titles=None, domain="", http=None, budget=None):
    site = _site(domain)
    if not site:
        return []                          # PDL is asked by website only: a name alone matches too loosely
    http = http or Transport()
    body = {"query": {"bool": {"must": [{"term": {"job_company_website": site}},
                                        {"terms": {"job_title_levels": LEVELS}}]}}, "size": SIZE}
    try:
        r = charged_call(budget, NAME, SIZE, firm_name, lambda a: http.request("POST", URL, headers={"X-Api-Key": need("PDL_API_KEY", account=a)}, body=body))
    except HTTPError as e:
        if e.status == 402:
            raise CapReached("pdl: People Data Labs refused (402): the month's free credits are used up") from e
        if e.status == 404:
            return []
        raise
    out = []
    for x in r.get("data") or []:
        name = " ".join(w.capitalize() if w.islower() else w for w in (x.get("full_name") or "").split())
        title = (x.get("job_title") or "").strip()
        company = (x.get("job_company_name") or "").strip()
        if not name or not title:
            continue                       # no current title: nothing to vet
        if _site(x.get("job_company_website")) != site:
            continue                       # the index matched another firm's site
        title = " ".join(w.capitalize() if w.islower() else w for w in title.split())
        company = " ".join(w.capitalize() if w.islower() else w for w in company.split()) or firm_name
        link = x.get("linkedin_url") or ""
        link = ("https://" + link) if link and not link.startswith("http") else link
        ev = f"{name} - {title} at {company} | Current role: {title} at {company}"
        if x.get("job_start_date"):
            ev += f" (since {x['job_start_date']})"
        if x.get("location_country") and isinstance(x["location_country"], str):
            ev += f" | Location: {x['location_country'].title()}"
        out.append(Person(name=name, firm=firm_name, title=title, linkedin=link if "linkedin.com/in/" in link else "",
                          evidence=ev[:800], source=NAME))
    return out
