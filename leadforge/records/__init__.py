"""Step 1 (find companies) from public records instead of a search service: free, bulk, and sized by what the employer
itself reported to a government body.

    form5500   DOL Form 5500 plan returns: name, EIN, address, phone, NAICS, active plan participants, signer
    osha300a   OSHA 300A injury summaries: name, EIN, address, NAICS, employees per site (summed per company)
    cslb       California contractor licences by class (C-20 = HVAC): name, address, phone
    tdlr       Texas air-conditioning contractor licences: business, licence holder, county

`combine` joins them: sized sources on EIN, then on name + state; licence lists add phone, address and the licence holder
to a sized firm with the same name in the same state. Records have no website: step 2 (searxng.website) finds it.
"""
import csv
import re

from ..models import Firm, as_dict
from . import form5500, osha300a, cslb, tdlr

SOURCES = {m.NAME: m for m in (form5500, osha300a, cslb, tdlr)}
LEGAL = r"\b(inc|incorporated|llc|l l c|ltd|limited|lp|l p|llp|co|corp|corporation|company|the|and)\b"
TRADE = r"\b(heating|cooling|air|conditioning|a c|hvac|plumbing|mechanical|services?|contractors?|systems|enterprises)\b"
COLS = ["name", "domain", "state", "city", "staff", "headcount", "code", "ein", "phone", "address", "contact", "contact_role", "source"]


def name_key(name, loose=False):
    """'EXCO, INC. D.B.A. THE EXAMPLE COMPANIES' -> 'exco'. loose=True also drops trade words ('Roe Brothers Plumbing &
    Air' -> 'roe brothers'), for joining licence lists whose names carry the trade and record names that don't."""
    n = re.split(r"\bd\s*/?\s*b\s*/?\s*a\b", (name or "").lower().replace(".", ""))[0]
    n = re.sub(r"[^a-z0-9 ]", " ", n)
    n = re.sub(LEGAL, " ", n)
    if loose:
        n = re.sub(TRADE, " ", n)
    return " ".join(n.split())


def _fill(into, other):
    for k in ("ein", "phone", "address", "contact", "contact_role", "city", "code", "domain"):
        if not getattr(into, k) and getattr(other, k):
            setattr(into, k, getattr(other, k))
    if other.staff > into.staff:
        into.staff, into.headcount = other.staff, other.headcount
    if other.source not in into.source.split("+"):
        into.source += "+" + other.source


def combine(sized, licences=(), keep_unsized=False):
    """sized: lists of Firms with staff (form5500, osha300a). licences: lists without staff (cslb, tdlr).
    Returns one Firm per company. A licence firm with no sized match is dropped unless keep_unsized."""
    out, by_ein, by_name = [], {}, {}
    for lst in sized:
        for f in lst:
            nk = (name_key(f.name), f.state)
            hit = by_ein.get(f.ein) if f.ein else None
            if hit is None and nk[0]:
                cand = by_name.get(nk)
                # same name but two different EINs = two companies (e.g. 'Smith and Jones Inc' / 'Smith Jones LLC')
                if cand is not None and not (cand.ein and f.ein and cand.ein != f.ein):
                    hit = cand
            if hit:
                _fill(hit, f)
            else:
                f = Firm(**as_dict(f))
                out.append(f)
            target = hit or f
            if target.ein:
                by_ein.setdefault(target.ein, target)
            if nk[0]:
                by_name.setdefault(nk, target)
    loose = {}
    for f in out:
        loose.setdefault((name_key(f.name, True), f.state), f)
    for lst in licences:
        for lic in lst:
            k = (name_key(lic.name, True), lic.state)
            hit = loose.get(k) if k[0] else None
            if hit:
                _fill(hit, lic)
            elif keep_unsized and k[0]:
                f = Firm(**as_dict(lic))
                out.append(f)
                loose[k] = f
    return out


def write_csv(firms, path):
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        for f in firms:
            w.writerow(as_dict(f))


def read_csv(path):
    out = []
    with open(path, newline="") as fh:
        for r in csv.DictReader(fh):
            r = {k: v for k, v in r.items() if k in COLS}
            r["staff"] = int(r.get("staff") or 0)
            out.append(Firm(**r))
    return out
