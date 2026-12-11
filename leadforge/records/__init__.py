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
import glob
import os
import re

from ..models import Firm, as_dict
from . import form5500, osha300a, cslb, tdlr

SOURCES = {m.NAME: m for m in (form5500, osha300a, cslb, tdlr)}
LEGAL = r"\b(inc|incorporated|llc|l l c|ltd|limited|lp|l p|llp|co|corp|corporation|company|the|and)\b"
TRADE = r"\b(heating|cooling|air|conditioning|a c|hvac|plumbing|mechanical|services?|contractors?|systems|enterprises)\b"
COLS = ["name", "legal_name", "domain", "state", "city", "staff", "headcount", "code", "ein", "licence", "phone", "address", "contact",
        "contact_role", "source"]


def name_key(name, loose=False):
    """'EXCO, INC. D.B.A. THE EXAMPLE COMPANIES' -> 'exco'. loose=True also drops trade words ('Roe Brothers Plumbing &
    Air' -> 'roe brothers'), for joining licence lists whose names carry the trade and record names that don't."""
    n = re.split(r"\bd\s*/?\s*b\s*/?\s*a\b", (name or "").lower().replace(".", ""))[0]
    n = re.sub(r"[^a-z0-9 ]", " ", n)
    n = re.sub(LEGAL, " ", n)
    if loose:
        n = re.sub(TRADE, " ", n)
    return " ".join(n.split())


PAYROLL_ENDINGS = r"(\s+(services?|holdings?|opco|employment|employer|employees|operations|payroll|management services))+$"


def trading_name(name):
    """The name people use for the firm, which is what LinkedIn pages carry: the part after 'dba' when there is one,
    else the filed name without legal endings and payroll-entity words. 'EXCO, INC. D.B.A. THE SAMPLE COMPANIES' ->
    'The Sample Companies'; 'SAMPLE REALTY SERVICES, LLC' -> 'Sample Realty'. All-caps names are title-cased, but short
    words without vowels stay capitals (QRS, XTV)."""
    parts = re.split(r"\b[dD]\.?\s*/?\s*[bB]\.?\s*/?\s*[aA]\b\.?", name or "", maxsplit=1)
    n = parts[1] if len(parts) > 1 and parts[1].strip(" ,.") else parts[0]
    n = re.sub(r"\s*\(.*?\)", "", n)
    legal_end = r"[\s,./&-]*\b(inc|incorporated|llc|l\.l\.c|ltd|limited|lp|l\.p|llp|corp|corporation|co|pllc)\b\.?[\s,./-]*$"
    while re.search(legal_end, n, flags=re.I):          # legal words only at the end: 'LIMITED EDITION HOMES' keeps its LIMITED
        n = re.sub(legal_end, "", n, flags=re.I)
    n = " ".join(n.replace(",", " ").split()).strip(" .-/&")
    short = re.sub(PAYROLL_ENDINGS, "", n, flags=re.I).strip()
    if short and short != n and (len(short.split()) > 1 or len(short) > 4):
        n = short
    if n.isupper():
        n = " ".join(w if (len(w) <= 4 and not re.search(r"[AEIOUY]", w)) or not w.isalpha() and len(w) <= 4 else w.title()
                     for w in n.split())
    return n or (name or "").strip()


def _fill(into, other):
    for k in ("ein", "phone", "address", "contact", "contact_role", "city", "code", "domain", "licence"):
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


def build(data_dir, states=(), naics=(), min_staff=0, years=("2024",), osha_year="2024", licences=(), classification="C-20",
          keep_unsized=False, require_licence=False, max_staff=0):
    """The firms list from files already downloaded under data_dir, biggest first. require_licence keeps only firms a
    licence list confirmed (an industry code alone is self-reported: 238220 also holds plumbing and fire sprinklers)."""
    if not os.path.isdir(os.path.expanduser(data_dir)):
        raise FileNotFoundError(f"records data_dir {data_dir} does not exist (run: leadforge records download ...)")
    data_dir = os.path.expanduser(data_dir)
    states = [s.upper() for s in states]
    sized = []
    if years:
        sized.append(form5500.firms(data_dir, list(years), states, list(naics)))
    oshas = sorted(glob.glob(os.path.join(data_dir, "osha300a", "*.csv")))
    if osha_year and oshas:
        sized.append(osha300a.firms(oshas[-1], osha_year, states, list(naics)))
    lic = []
    for name in licences:
        if name == "cslb":
            lic.append(cslb.firms(os.path.join(data_dir, "cslb", classification.lower() + "_by_county.csv"), classification))
        elif name == "tdlr":
            lic.append(tdlr.firms(os.path.join(data_dir, "tdlr", "ltairref.csv")))
        else:
            raise ValueError(f"unknown licence list: {name} (cslb, tdlr)")
    firms = combine(sized, lic, keep_unsized=keep_unsized)
    firms = [f for f in firms if (not states or f.state in states) and (f.staff >= min_staff or (keep_unsized and not f.staff))]
    if max_staff:                  # the biggest filers are often national groups filed under a borrowed code (12 Dec 2026:
        firms = [f for f in firms if f.staff <= max_staff]      # a clinic chain, a tower owner and a lawn-care brand as 531)
    officers_csv = os.path.join(data_dir, "cslb", "personnel.csv")
    if "cslb" in licences and os.path.exists(officers_csv):
        want = {f.licence for f in firms if f.state == "CA" and f.licence}
        found = cslb.officers(officers_csv, want)
        for f in firms:
            if f.state == "CA" and f.licence in found and not f.contact:
                f.contact, f.contact_role = found[f.licence][0]
    if require_licence:
        firms = [f for f in firms if any(x in f.source.split("+") for x in ("cslb", "tdlr"))]
    firms.sort(key=lambda f: -f.staff)
    for f in firms:
        f.legal_name, f.name = f.name, trading_name(f.name)
    return firms
