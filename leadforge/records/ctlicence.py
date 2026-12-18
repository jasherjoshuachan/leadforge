"""Connecticut Department of Consumer Protection licences (https://data.ct.gov/d/ngch-56tr, open data, public domain): the
heating, piping and cooling contractor licences (S-1/S-2 unlimited, limited). A licence is held by a person; the business
name is filled only when the holder gave one (a few hundred of ~3,800 active contractors), and only those rows are kept,
since a firm is needed to join a size. The issue date is the person's licence, not the firm's, so it is not used as age.
"""
from ..models import Firm
from . import _files, _soda

NAME = "ctlicence"
CAPABILITIES = ("firms",)
URL = "https://data.ct.gov/resource/ngch-56tr.csv"
LIMIT = 50000
WHERE = "credential like 'HEATING, PIPING & COOLING%CONTRACTOR' AND active = '1'"


def download(data_dir):
    return _soda.download(URL, f"{data_dir}/ctlicence/ct_hvac_contractors.csv", WHERE, LIMIT, "credentialid")


def firms(csv_path):
    out, seen = [], set()
    for r in _files.rows(csv_path, encoding="utf-8"):
        biz = r.get("dba") or r.get("businessname") or ""
        if not biz or r.get("active", "1") != "1" or biz.upper() in seen:
            continue
        seen.add(biz.upper())
        out.append(Firm(name=biz, domain="", state=(r.get("state") or "CT").upper(), city=(r.get("city") or "").title(), source=NAME,
                        address=" ".join(x for x in (r.get("address"), r.get("zip")) if x), contact=_soda.person(r.get("name", "")),
                        contact_role="licence holder", code=r.get("fullcredentialcode", ""), licence=r.get("fullcredentialcode", "")))
    return out
