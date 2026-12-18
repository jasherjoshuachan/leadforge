"""Iowa active construction contractor registrations (Iowa Data Hub dataset 1052, https://idh-be.iowa.gov, licence CC BY 4.0:
"Source: Iowa Division of Labor, via the Iowa Data Hub"). Every contractor working in Iowa registers with a named person and a
primary activity; only "Plumbing/Heating & A/C Contractors" are kept (about 1,600, some based in neighbouring states). The
registration date is renewed every two years, so it is not an age proof.
"""
import os

from ..models import Firm
from . import _files, _soda

NAME = "iaccr"
CAPABILITIES = ("firms",)
URL = "https://idh-be.iowa.gov/api/v1/datasets/1052/rows.csv"
ACTIVITY = "Plumbing/Heating & A/C Contractors"


def download(data_dir):
    z, dest, got = f"{data_dir}/iaccr/rows.zip", f"{data_dir}/iaccr/ia_contractors.csv", None
    try:                                           # checked before it replaces the file in use: a bad copy never looks fresh
        _files.fetch(URL, z)
        got = _files.unzip_csv(z, r"\.csv$")
        if not any(r.get("primary_activity") == ACTIVITY for r in _files.rows(got, encoding="utf-8")):
            raise _files.DownloadError(f"{URL}: no '{ACTIVITY}' rows (the dataset may have changed)")
        os.replace(got, dest)
    finally:
        for f in (z, got):
            if f and os.path.exists(f):
                os.remove(f)
    return dest


def firms(csv_path):
    out, seen = [], set()
    for r in _files.rows(csv_path, encoding="utf-8"):
        biz = r.get("business_name", "")
        if r.get("primary_activity") != ACTIVITY or not biz or biz.upper() in seen:
            continue
        seen.add(biz.upper())
        who = _soda.person(" ".join(x for x in (r.get("first_name"), r.get("last_name")) if x))
        out.append(Firm(name=biz, domain="", state=(r.get("state") or "IA").upper(), city=(r.get("city") or "").title(), source=NAME,
                        address=" ".join(x for x in (r.get("address_1"), r.get("zip_code")) if x), contact=who,
                        contact_role="contractor registrant" if who else "", code=ACTIVITY, licence=r.get("registration_number", "")))
    return out
