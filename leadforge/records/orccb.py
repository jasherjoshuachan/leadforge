"""Oregon Construction Contractors Board, active licences (https://data.oregon.gov/d/g77e-6bhs, open data, public domain,
updated daily). Each licence names the firm, its phone and its Responsible Managing Individual (RMI): the person the board
holds responsible for the business, usually the owner of a small firm, but it can be a manager, so the licence holder
service still needs a second source to confirm a top title.

Oregon has no separate HVAC licence class, so only licences whose business name says heating, cooling, air conditioning,
HVAC, mechanical or refrigeration are downloaded (about 1,300 of 56,000). The original registration date is the firm's
own licence date (its age proof).
"""
from ..models import Firm
from . import _files, _soda

NAME = "orccb"
CAPABILITIES = ("firms",)
URL = "https://data.oregon.gov/resource/g77e-6bhs.csv"
LIMIT = 50000
TRADE_WORDS = ("HEATING", "COOLING", "AIR CONDITION", "HVAC", "MECHANICAL", "REFRIGERAT", "HEAT PUMP", "COMFORT")
WHERE = " OR ".join(f"upper(full_name) like '%{w}%'" for w in TRADE_WORDS)


def download(data_dir):
    return _soda.download(URL, f"{data_dir}/orccb/or_ccb_hvac.csv", WHERE, LIMIT, "license_number")


def firms(csv_path):
    out, seen = [], set()
    for r in _files.rows(csv_path, encoding="utf-8"):
        biz, num = r.get("full_name", ""), r.get("license_number", "")
        if not biz or num in seen:
            continue
        seen.add(num)
        issued = _files.iso_date(r.get("orig_regis_date", ""))
        rmi = _soda.person(r.get("rmi_name", ""))
        who = rmi if rmi.upper() != biz.upper() else ""            # an RMI that is the firm's own name is no person
        out.append(Firm(name=biz, domain="", state=(r.get("state") or "OR").upper(), city=(r.get("city") or "").title(), source=NAME,
                        phone=r.get("phone_number", ""), address=" ".join(x for x in (r.get("address"), r.get("zip_code")) if x),
                        contact=who, contact_role="responsible managing individual" if who else "",
                        code=r.get("license_type", ""), licence=num, founded=issued,
                        age_source=f"Oregon CCB licence {num} first registered {issued}" if issued else "", age_kind="licence" if issued else ""))
    return out
