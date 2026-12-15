"""Texas Comptroller "Active Franchise Taxpayers" (https://data.texas.gov/d/9cir-efmm, open data, updated weekly): every
entity registered to do business in Texas with its Secretary of State charter date and industry code.

Why it is here: the Texas air-conditioning licence file (tdlr) carries no issue date, so a Texas firm's age has no licence
date to prove it. The charter date says when the legal entity was formed, which is when the firm cannot be younger than; it
is a weaker proof than a licence issued to the business and is only used for a Texas firm that has no licence date.

Only construction-code rows and rows whose name says heating, cooling or mechanical are downloaded (about 30,000 of 3
million), so the file stays small.
"""
import csv
import urllib.parse

from . import _files

NAME = "txentity"
URL = "https://data.texas.gov/resource/9cir-efmm.csv"
LIMIT = 200000
WHERE = ("_621111 like '23%' OR upper(taxpayer_name) like '%AIR COND%' OR upper(taxpayer_name) like '%HEATING%' "
         "OR upper(taxpayer_name) like '%COOLING%' OR upper(taxpayer_name) like '%MECHANICAL%' "
         "OR upper(taxpayer_name) like '%HVAC%' OR upper(taxpayer_name) like '%REFRIG%'")


def download(data_dir):
    dest = f"{data_dir}/txentity/tx_entities.csv"
    query = urllib.parse.urlencode({"$where": WHERE, "$limit": LIMIT, "$order": "taxpayer_number"})
    _files.fetch(f"{URL}?{query}", dest, text=True)
    n = sum(1 for _ in _files.rows(dest, encoding="utf-8"))
    if n >= LIMIT:
        raise _files.DownloadError(f"{URL}: {n} rows reached the limit {LIMIT}, the file may be cut")
    return dest


def charters(csv_path):
    """[(name, city, iso charter date)] for Texas entities that have a charter date."""
    out = []
    for r in _files.rows(csv_path, encoding="utf-8"):
        if (r.get("taxpayer_state") or "TX").upper() != "TX":
            continue
        d = _files.iso_date(r.get("sos_charter_date", ""))
        if r.get("taxpayer_name") and d:
            out.append((r["taxpayer_name"], (r.get("taxpayer_city") or "").title(), d))
    return out
