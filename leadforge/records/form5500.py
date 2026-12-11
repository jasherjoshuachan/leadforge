"""US Department of Labor Form 5500: every employer with a retirement or welfare plan files one a year, and the DOL
publishes them all as free CSVs, updated monthly (https://www.dol.gov/agencies/ebsa/about-ebsa/our-activities/public-disclosure/foia/form-5500-datasets).

What a firm row gets: legal name, EIN, address and phone of the sponsor, its industry code (NAICS, self-reported), the
plan's active participants (people on the payroll in the plan: a floor for staff, closer to W-2 employees than a
social-network headcount) and the name of whoever signed for the sponsor.

Only single-employer and multiple-employer plans are read: multiemployer plans are union funds (e.g. a builders' local),
not companies. The short form (5500-SF) is for plans under 100 participants, so it is not needed for 100+ staff.
"""
from ..models import Firm
from . import _files

NAME = "form5500"
CAPABILITIES = ("firms",)
URL = "https://askebsa.dol.gov/FOIA%20Files/{year}/Latest/F_5500_{year}_Latest.zip"
COMPANY_PLANS = ("2", "3")          # TYPE_PLAN_ENTITY_CD: 1 multiemployer, 2 single-employer, 3 multiple-employer, 4 DFE


def path(data_dir, year):
    return f"{data_dir}/form5500/f_5500_{year}_latest.csv"


def download(data_dir, years):
    out = []
    for y in years:
        z = f"{data_dir}/form5500/F_5500_{y}_Latest.zip"
        _files.fetch(URL.format(year=y), z)
        out.append(_files.unzip_csv(z, r"f_5500_\d{4}_latest\.csv$"))
    return out


def firms(data_dir, years, states=None, codes=None, min_staff=0):
    """One Firm per EIN (its largest plan, newest year on a tie) whose NAICS code starts with one of `codes`."""
    states = {s.upper() for s in states} if states else None
    best = {}
    for y in sorted(years):
        for r in _files.rows(path(data_dir, y)):
            code = r.get("BUSINESS_CODE", "")
            if codes and not any(code.startswith(c) for c in codes):
                continue
            if r.get("TYPE_PLAN_ENTITY_CD", "") not in COMPANY_PLANS:
                continue
            st = (r.get("SPONS_DFE_LOC_US_STATE") or r.get("SPONS_DFE_MAIL_US_STATE") or "").upper()
            if states and st not in states:
                continue
            staff = _files.to_int(r.get("TOT_ACTIVE_PARTCP_CNT"))
            ein = _files.digits(r.get("SPONS_DFE_EIN"))
            key = ein or (r.get("SPONSOR_DFE_NAME", "").upper(), st)
            if key in best and best[key].staff > staff:
                continue
            signer = r.get("SPONS_SIGNED_NAME") or r.get("SPONS_MANUAL_SIGNED_NAME") or ""
            street = " ".join(x for x in (r.get("SPONS_DFE_LOC_US_ADDRESS1") or r.get("SPONS_DFE_MAIL_US_ADDRESS1"),
                                          r.get("SPONS_DFE_LOC_US_ZIP") or r.get("SPONS_DFE_MAIL_US_ZIP")) if x)
            best[key] = Firm(name=r.get("SPONSOR_DFE_NAME", ""), domain="", state=st,
                             city=(r.get("SPONS_DFE_LOC_US_CITY") or r.get("SPONS_DFE_MAIL_US_CITY") or "").title(),
                             headcount=f"{staff} active in plan ({y})", source=NAME, staff=staff, ein=ein,
                             phone=r.get("SPONS_DFE_PHONE_NUM", ""), address=street, contact=signer.title(),
                             contact_role="signed the plan return" if signer else "", code=code)
    return [f for f in best.values() if f.staff >= min_staff]
