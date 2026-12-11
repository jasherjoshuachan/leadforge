"""Texas Department of Licensing and Regulation, air-conditioning and refrigeration licences: one CSV, updated daily
(https://www.tdlr.texas.gov/LicenseSearch/licfile.asp). A contractor licence names the licence holder (a person:
usually the owner or the firm's licensed contractor), the business name and county; address and phone are often empty.
"""
from ..models import Firm
from . import _files

NAME = "tdlr"
CAPABILITIES = ("firms",)
URL = "https://www.tdlr.texas.gov/dbproduction2/ltairref.csv"


def download(data_dir):
    dest = f"{data_dir}/tdlr/ltairref.csv"
    _files.fetch(URL, dest, text=True)
    return dest


def _person(name):
    """'ROE, JANE ANN' -> 'Jane Ann Roe'."""
    last, _, first = (name or "").partition(",")
    return " ".join(x for x in (first.strip(), last.strip()) if x).title()


def firms(csv_path, license_type="A/C Contractor"):
    """One Firm per business (first licence seen), licence holder as the contact."""
    out, seen = [], set()
    for r in _files.rows(csv_path):
        if r.get("LICENSE TYPE") != license_type:
            continue
        biz = r.get("BUSINESS NAME") or r.get("NAME", "")
        key = biz.upper()
        if key in seen:
            continue
        seen.add(key)
        city = (r.get("BUSINESS CITY, STATE ZIP") or "").split(",")[0]
        out.append(Firm(name=biz, domain="", state="TX", city=city.title() or r.get("BUSINESS COUNTY", "").title(), source=NAME,
                        phone=r.get("BUSINESS PHONE") or r.get("PHONE NUMBER", ""), address=r.get("BUSINESS ADDRESS-LINE1", ""),
                        contact=_person(r.get("NAME")), contact_role="licence holder", code=r.get("LICENSE SUBTYPE", ""),
                        licence=r.get("LICENSE NUMBER", "")))
    return out
