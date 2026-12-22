"""Exa people search (category "people"): profiles with a structured work history, so each person comes with their
current title and the employer it is at. 1 search per call (about $0.007 at Exa's rate; Exa's free plan gives $10 of
credit a month with no card, and refuses with 402 once it is used up, which this connector reports as a cap reached).
Docs: https://exa.ai/docs/reference/verticals/people"""
import re

from ..budget import CapReached, charged_call
from ..http import HTTPError, Transport
from ..keys import need
from ..models import Person

NAME = "exa"
CAPABILITIES = ("people",)
NEEDS_DOMAIN = True
TITLES = "owner, president, CEO, founder or principal"


def _query(firm_name, titles, domain):
    words = re.sub(r'"', "", titles or TITLES)
    words = re.sub(r"\s+OR\s+", ", ", words)
    return f"{firm_name} ({domain}) {words}" if domain else f"{firm_name} {words}"


def _current(work):
    """Roles with no end date, in Exa's order: [(title, company)]."""
    out = []
    for w in work or []:
        if (w.get("dates") or {}).get("to"):
            continue
        title, company = (w.get("title") or "").strip(), ((w.get("company") or {}).get("name") or "").strip()
        if title and company:
            out.append((title, company))
    return out


def _key(s):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).replace(" the ", " ").split()).removeprefix("the ")


def _pick(roles, firm_name):
    """The current role at the searched firm when there is one (a board seat elsewhere is often listed first), else the first."""
    f = _key(firm_name)
    for title, company in roles:
        c = _key(company)
        if c and f and (c == f or c in f or f in c):
            return title, company
    return roles[0]


def people(firm_name, titles=None, domain="", http=None, budget=None):
    http = http or Transport()
    body = {"query": _query(firm_name, titles, domain), "category": "people", "numResults": 10}
    try:
        r = charged_call(budget, NAME, 1, firm_name, lambda a: http.request(
            "POST", "https://api.exa.ai/search", headers={"x-api-key": need("EXA_API_KEY", account=a)}, body=body))
    except HTTPError as e:
        if e.status == 402:
            raise CapReached("exa: Exa refused (402): the month's free credit is used up") from e
        raise
    out = []
    for x in r.get("results", []):
        link = (x.get("url") or "").split("?")[0]
        ent = next((e for e in x.get("entities") or [] if e.get("type") == "person"), {})
        props = ent.get("properties") or {}
        name = (props.get("name") or (x.get("title") or "").split(" - ")[0]).strip()
        roles = _current(props.get("workHistory"))
        if not name or not roles:
            continue                                  # no current role: nothing to vet the title against
        title, company = _pick(roles, firm_name)
        roles = [(title, company)] + [r for r in roles if r != (title, company)]
        loc = props.get("location") or ""
        ev = f"{name} - {title} at {company} | Current role: {title} at {company}"
        if len(roles) > 1:
            ev += " | Also: " + "; ".join(f"{t} at {c}" for t, c in roles[1:3])
        if loc:
            ev += f" | Location: {loc}"
        out.append(Person(name=name, firm=firm_name, title=title, linkedin=link if "linkedin.com/in/" in link else "",
                          evidence=ev[:800], source=NAME))
    return out
