"""Hunter.io. Discover (company search) is free; Finder costs 1 credit, Verifier 0.5.
Docs: https://hunter.io/api-documentation/v2"""
from ..budget import charged_call
from ..http import Transport, url
from ..keys import need
from ..models import Firm, EmailFind, Verify

NAME = "hunter"
CAPABILITIES = ("firms", "email_find", "email_verify")
HEADCOUNTS = ("1-10", "11-50", "51-200", "201-500", "501-1000", "1001-5000", "5001-10000", "10001+")
API = "https://api.hunter.io/v2"


def discover(state, headcounts=("201-500", "501-1000", "1001-5000", "5001-10000", "10001+"), industry="Real Estate",
             city=None, country="US", keywords=None, http=None, budget=None):
    """One call, up to 100 companies (the free plan has no paging). Free: logged at 0 units."""
    http = http or Transport()
    loc = {"country": country, "state": state}
    if city:
        loc["city"] = city
    body = {"headquarters_location": {"include": [loc]}, "headcount": list(headcounts)}
    if industry:
        body["industry"] = {"include": [industry]}
    if keywords:
        body["keywords"] = {"include": list(keywords)}
    if budget:
        budget.spend("hunter_discover", 1, f"{state} {city or ''} {headcounts[0]}+")
    r = http.request("POST", url(API + "/discover", api_key=need("HUNTER_API_KEY")), body=body)
    firms = [Firm(name=c.get("organization") or "", domain=(c.get("domain") or "").lower(), state=state, city=city or "",
                  headcount="|".join(headcounts), industry=industry or "", source=NAME)
             for c in r.get("data", [])]
    return firms, (r.get("meta") or {}).get("results")


def find_email(first, last, domain, http=None, budget=None):
    http = http or Transport()
    r = charged_call(budget, NAME, 1, f"find {domain}", lambda a: http.request(
        "GET", url(API + "/email-finder", domain=domain, first_name=first, last_name=last, api_key=need("HUNTER_API_KEY", account=a))))
    d = r.get("data") or {}
    e = d.get("email")
    return EmailFind(email=e, confidence=(d.get("score") or 0) / 100 if e else None, status="found" if e else "not_found",
                     source=NAME, credits=1, raw_status=str((d.get("verification") or {}).get("status") or ""))


def verify(email, http=None, budget=None):
    http = http or Transport()
    d = (charged_call(budget, NAME, 0.5, f"verify {email}", lambda a: http.request(
        "GET", url(API + "/email-verifier", email=email, api_key=need("HUNTER_API_KEY", account=a)))).get("data") or {})
    s = d.get("status") or ""
    verdict = {"valid": "deliverable", "invalid": "undeliverable", "accept_all": "risky", "webmail": "risky",
               "disposable": "undeliverable"}.get(s, "unknown")
    return Verify(email=email, verdict=verdict, source=NAME, credits=0.5, raw_status=s)


def balance(http=None, account=1):
    http = http or Transport()
    d = http.request("GET", url(API + "/account", api_key=need("HUNTER_API_KEY", account=account))).get("data") or {}
    return d.get("requests")
