"""licence_holder: the person a state licence record names (the licence holder or a qualifying officer) as a lead, but only
when a SECOND source confirms that person's top title at this firm. The record says who holds the licence, not who owns the
firm: a licensed contractor can be a salaried qualifier. So the name is a hint and the title must come from elsewhere:

  1. the person's own public LinkedIn profile (one SearXNG search, the same check the team-page reader uses: the profile's
     own role must be a top title with no lower word in it, at this firm), or
  2. the firm's own team or about page printing that name next to a top title (page reads are teampage units).

Neither confirms it: nobody is returned (the firm stays to the other people services in the chain). A contact that is only the
person who signed a plan return is not a licence holder and is not used. Standard library only.
"""
import re

from ..http import Transport
from ..models import Person
from . import teampage

NAME = "licence_holder"
CAPABILITIES = ("people",)
NEEDS_DOMAIN = True                   # the pipeline passes domain= to people()
NEEDS_CONTACT = True                  # ... and contact= / contact_role= (the name the record gives)
OWN_CAP_NOT_NEEDED = True             # it spends only searxng and teampage units
ALSO_SPENDS = ("searxng", "teampage")
SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}


def _tokens(name):
    words = [w for w in re.findall(r"[a-z]+", (name or "").lower()) if w not in SUFFIXES]
    return words


def same_person(a, b):
    """The same first and last name (a middle name or initial may differ)."""
    x, y = _tokens(a), _tokens(b)
    return len(x) >= 2 and len(y) >= 2 and x[0] == y[0] and x[-1] == y[-1]


def usable_contact(contact, contact_role=""):
    t = _tokens(contact)
    if len(t) < 2 or "signed" in (contact_role or "").lower():
        return False
    return not re.search(r"\b(inc|llc|ltd|corp|company|co|services|heating|cooling|plumbing|air|mechanical)\b", (contact or "").lower())


def people(firm_name, titles=None, http=None, budget=None, domain="", contact="", contact_role=""):
    if not usable_contact(contact, contact_role):
        return []
    http = http or Transport()
    how = contact_role or "licence holder"
    link, role, snippet = teampage.linkedin_for(contact, firm_name, http, budget)
    if link:
        return [Person(name=contact, firm=firm_name, title=role, linkedin=link, source=NAME,
                       evidence=f"{contact} - {role} - {firm_name} (profile; named in the licence record as {how}) | {snippet}"[:500],
                       extra={"owner_source": "licence record + LinkedIn profile"})]
    if domain:
        for n, t, url in teampage.site_people(http, budget, domain):
            if same_person(n, contact):
                return [Person(name=contact, firm=firm_name, title=t, linkedin="", source=NAME,
                               evidence=f"{contact} - {t} - {firm_name} (team page {url} reads: {n}, {t}; named in the licence record as {how})"[:500],
                               extra={"owner_source": "licence record + team page"})]
    return []
