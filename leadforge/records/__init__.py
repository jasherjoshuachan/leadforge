"""Step 1 (find companies) from public records instead of a search service: free, bulk, and sized by what the employer
itself reported to a government body.

    form5500   DOL Form 5500 plan returns: name, EIN, address, phone, NAICS, active plan participants, signer
    osha300a   OSHA 300A injury summaries: name, EIN, address, NAICS, employees per site (summed per company)
    cslb       California contractor licences by class (C-20 = HVAC): name, address, phone
    tdlr       Texas air-conditioning contractor licences: business, licence holder, county (no issue date in the file)
    orccb      Oregon contractor licences whose name says HVAC: business, responsible managing individual, phone, licence date
    fldbpr     Florida air-conditioning and mechanical contractors: business, qualifier (file saved by hand: see fldbpr)
    iaccr      Iowa plumbing/heating/AC contractor registrations: business, registrant
    ctlicence  Connecticut heating, piping and cooling contractor licences that name a business: business, licence holder
    vadpor     Virginia contractor firms with the HVAC specialty: business, licence date (no person)
    txentity   Texas Comptroller franchise taxpayers: entity charter date, the age proof for a Texas firm with no licence date

`combine` joins them: sized sources on EIN, then on name + state; licence lists add phone, address and the licence holder
to a sized firm with the same name in the same state. Records have no website, except where a licence
list gives one (Virginia's firm email, records._files.site_from_email): step 2 (searxng.website) finds the rest.

`build(..., licence_first=True)` turns that round: the licence lists are the firm universe (a licence proves the trade and, for
cslb, the firm's age), and each licensed business needs a size from Form 5500 or OSHA 300A under the same name in the same
state, else it is dropped (unknown size = drop). See `build_licence_first`.
"""
import csv
import glob
import os
import re

from ..models import Firm, as_dict
from . import form5500, osha300a, cslb, tdlr, txentity, orccb, fldbpr, iaccr, ctlicence, vadpor

SOURCES = {m.NAME: m for m in (form5500, osha300a, cslb, tdlr, txentity, orccb, fldbpr, iaccr, ctlicence, vadpor)}
# licence lists: name -> (file under the licence dir, reader(path, classification) -> Firms)
LICENCES = {
    "cslb": (lambda c: os.path.join("cslb", c.lower() + "_by_county.csv"), lambda p, c: cslb.firms(p, c)),
    "tdlr": (lambda c: os.path.join("tdlr", "ltairref.csv"), lambda p, c: tdlr.firms(p)),
    "orccb": (lambda c: os.path.join("orccb", "or_ccb_hvac.csv"), lambda p, c: orccb.firms(p)),
    "fldbpr": (lambda c: fldbpr.FILE, lambda p, c: fldbpr.firms(p)),
    "iaccr": (lambda c: os.path.join("iaccr", "ia_contractors.csv"), lambda p, c: iaccr.firms(p)),
    "ctlicence": (lambda c: os.path.join("ctlicence", "ct_hvac_contractors.csv"), lambda p, c: ctlicence.firms(p)),
    "vadpor": (lambda c: os.path.join("vadpor", "va_hvac_contractors.txt"), lambda p, c: vadpor.firms(p)),
}


def licence_firms(name, lic_dir, classification="C-20", stats=None):
    """The Firms of one licence list. A list a person saves by hand (fldbpr) that is not on disk gives no firms and is noted in
    stats[name]['missing']; any other missing file is an error."""
    if name not in LICENCES:
        raise ValueError(f"unknown licence list: {name} ({', '.join(LICENCES)})")
    rel, reader = LICENCES[name]
    path = os.path.join(lic_dir, rel(classification))
    if not os.path.exists(path) and getattr(SOURCES[name], "MANUAL", False):
        if stats is not None:
            stats.setdefault(name, {})["missing"] = path
        return []
    return reader(path, classification)
LEGAL = r"\b(inc|incorporated|llc|l l c|ltd|limited|lp|l p|llp|co|corp|corporation|company|the|and)\b"
TRADE = r"\b(heating|cooling|air|conditioning|a c|hvac|plumbing|mechanical|services?|contractors?|systems|enterprises)\b"
# NAICS prefixes a licensed HVAC/mechanical firm may file under (construction, repair, wholesale, equipment)
TRADE_CODES = ("23", "8113", "4237", "3334")
COLS = ["name", "legal_name", "domain", "state", "city", "staff", "headcount", "code", "ein", "licence", "phone", "address", "contact",
        "contact_role", "source", "founded", "age_source", "age_kind", "licence_name"]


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
    for k in ("ein", "phone", "address", "contact", "contact_role", "city", "code", "domain", "licence", "founded", "age_source", "age_kind", "licence_name"):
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
          keep_unsized=False, require_licence=False, max_staff=0, licence_first=False, licence_dir=None, trade_codes=TRADE_CODES,
          entity_age=False, stats=None):
    """The firms list from files already downloaded under data_dir, biggest first. require_licence keeps only firms a
    licence list confirmed (an industry code alone is self-reported: 238220 also holds plumbing and fire sprinklers).
    licence_first starts from the licence lists instead (build_licence_first); naics is not used then."""
    if licence_first:
        return build_licence_first(data_dir, states, min_staff, years, osha_year, licences, classification, licence_dir, trade_codes,
                                   entity_age, max_staff, stats)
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
    lic = [licence_firms(name, data_dir, classification, stats) for name in licences]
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
        firms = [f for f in firms if any(x in f.source.split("+") for x in LICENCES)]
    firms.sort(key=lambda f: -f.staff)
    for f in firms:
        f.legal_name, f.name = f.name, trading_name(f.name)
    return firms



def _same_place(a, b):
    return bool(a and b and a.strip().lower() == b.strip().lower())


def _plausible(sized, lic, trade_codes):
    """A sized record with the licence's name in the same state is the same business when it is filed under a trade code or in
    the same city: 'Smith Plumbing' must not take the staff of 'Smith Dental Inc'."""
    return any((sized.code or "").startswith(c) for c in trade_codes) or _same_place(sized.city, lic.city)


def join_licences(sized, licences, trade_codes=TRADE_CODES, stats=None):
    """sized: Firms with staff (merged form5500 + osha300a). licences: lists of licence Firms (cslb, tdlr).
    -> Firms: one per sized business that a licence names, carrying the licence number, issue date and holder.

    The match is deliberately strict, because a wrong size makes a wrong lead: the same name in the same state, filed under a
    trade code or in the same city ('Smith Plumbing' must not take the staff of 'Smith Dental Inc'); or, when only the name
    without its trade words agrees ('Roe Brothers Plumbing & Air' / 'Roe Brothers Inc'), the same city as well. Licensed
    businesses with no sized record are counted in stats[source]['unsized'] and are NOT returned (unknown size = drop); a name
    that fits two different sized businesses is counted 'ambiguous' and dropped."""
    stats = stats if stats is not None else {}
    strict, loose = {}, {}
    for f in sized:
        k = (name_key(f.name), f.state)
        if k[0]:
            strict.setdefault(k, []).append(f)
        k = (name_key(f.name, True), f.state)
        if k[0]:
            loose.setdefault(k, []).append(f)
    won = {}                                              # id(sized firm) -> (sized firm, [licence firms that matched it])
    for lst in licences:
        for lic in lst:
            st = stats.setdefault(lic.source, {"firms": 0, "sized": 0, "unsized": 0, "ambiguous": 0})
            st["firms"] += 1
            cands = [f for f in strict.get((name_key(lic.name), lic.state), []) if _plausible(f, lic, trade_codes)] if name_key(lic.name) else []
            if not cands:
                k = (name_key(lic.name, True), lic.state)
                cands = [f for f in loose.get(k, []) if _same_place(f.city, lic.city)] if k[0] else []
            if not cands:
                st["unsized"] += 1
                continue
            if len(cands) > 1:                            # two businesses of one name: the licence's own city may settle which
                here = [f for f in cands if _same_place(f.city, lic.city)]
                cands = here if len(here) == 1 else cands
            if len(cands) > 1:
                st["ambiguous"] += 1
                continue
            st["sized"] += 1
            won.setdefault(id(cands[0]), (cands[0], []))[1].append(lic)
    out = []
    for f, lics in won.values():
        # several licences for one business: the licence in the firm's own city, else the youngest (the careful reading)
        lic = next((x for x in lics if _same_place(x.city, f.city)), None) or sorted(lics, key=lambda x: x.founded or "0000", reverse=True)[0]
        g = Firm(**as_dict(f))
        g.licence, g.founded, g.age_source, g.age_kind = lic.licence, lic.founded, lic.age_source, lic.age_kind
        g.licence_name = lic.name
        g.contact, g.contact_role = lic.contact or g.contact, lic.contact_role if lic.contact else g.contact_role
        g.phone, g.address = g.phone or lic.phone, g.address or lic.address
        g.city = g.city or lic.city
        g.code = g.code or lic.code
        g.source = f.source + "+" + lic.source
        out.append(g)
    return out


def add_entity_ages(firms, charters, stats=None):
    """Texas firms with no licence date get the charter date of the Texas entity whose name is EXACTLY the licensed business's name
    (the name on the licence, else the firm's filed name; legal endings like Inc and LLC and a dba part are ignored, nothing else:
    'Alpha Air Inc' never takes the date of 'Alpha Air Heating Inc'). When two entities of that exact name have different charter dates
    (the entity's city may settle which) or none exists, the firm keeps no date: its age stays to be proven another way."""
    by = {}
    for name, city, date in charters:
        k = name_key(name)
        if k:
            by.setdefault(k, []).append((city, date))
    n = 0
    for f in firms:
        if f.state != "TX" or f.founded:
            continue
        hits = by.get(name_key(f.licence_name or f.name), [])
        same = [h for h in hits if _same_place(h[0], f.city)] or hits
        dates = {d for _, d in same}
        if len(dates) == 1:
            f.founded = dates.pop()
            f.age_source = f"Texas entity charter date {f.founded} (Comptroller franchise taxpayer file, exact name match)"
            f.age_kind = "entity"
            n += 1
    if stats is not None:
        stats["age_from_entity"] = n
    return firms


def build_licence_first(data_dir, states, min_staff, years=("2024", "2025"), osha_year="2024", licences=("cslb", "tdlr"),
                        classification="C-20", licence_dir=None, trade_codes=TRADE_CODES, entity_age=False, max_staff=0, stats=None):
    """The firms whose HVAC (or other trade) licence names them, sized by a federal record under the same name in the same state.
    data_dir holds form5500/ and osha300a/; licence_dir (default data_dir) holds cslb/, tdlr/ and txentity/ (leadforge records
    refresh). Every licence list asked for must be on disk. `stats` (a dict) is filled with the funnel: per licence list how many
    licensed businesses there were, how many got a size, how many had none, plus founded / min_staff counts."""
    data_dir = os.path.expanduser(data_dir)
    lic_dir = os.path.expanduser(licence_dir or data_dir)
    stats = stats if stats is not None else {}
    states = [s.upper() for s in states]
    if not licences:
        raise ValueError("licence_first needs licences: a list such as [\"cslb\", \"tdlr\"]")
    lic = [[f for f in licence_firms(name, lic_dir, classification, stats) if not states or f.state in states] for name in licences]
    sized = []
    if years:
        sized.append(form5500.firms(data_dir, list(years), states, []))
    oshas = sorted(glob.glob(os.path.join(data_dir, "osha300a", "*.csv")))
    if osha_year and oshas:
        sized.append(osha300a.firms(oshas[-1], osha_year, states, []))
    if not sized:
        raise ValueError("licence_first needs a size record: years (form5500) or osha_year (osha300a)")
    merged = combine(sized, [])
    firms = join_licences(merged, lic, trade_codes, stats)
    stats["sized_total"] = len(firms)
    firms = [f for f in firms if f.staff >= min_staff]
    stats["under_min_staff"] = stats["sized_total"] - len(firms)
    if max_staff:
        firms = [f for f in firms if f.staff <= max_staff]
    officers_csv = os.path.join(lic_dir, "cslb", "personnel.csv")
    if "cslb" in licences and os.path.exists(officers_csv):
        want = {f.licence for f in firms if f.state == "CA" and f.licence}
        found = cslb.officers(officers_csv, want)
        for f in firms:
            if f.state == "CA" and f.licence in found and (not f.contact or f.contact_role == "signed the plan return"):
                f.contact, f.contact_role = found[f.licence][0]
    if entity_age:
        ent = os.path.join(lic_dir, "txentity", "tx_entities.csv")
        if os.path.exists(ent):
            add_entity_ages(firms, txentity.charters(ent), stats)
    stats["age_from_licence"] = sum(1 for f in firms if f.age_kind == "licence")
    stats["with_founded"] = sum(1 for f in firms if f.founded)
    stats["with_contact"] = sum(1 for f in firms if f.contact and f.contact_role != "signed the plan return")
    firms.sort(key=lambda f: -f.staff)
    for f in firms:
        f.legal_name, f.name = f.name, trading_name(f.name)
    stats["firms"] = len(firms)
    return firms
