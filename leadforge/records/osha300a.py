"""OSHA Injury Tracking Application, Form 300A summaries (https://www.osha.gov/Establishment-Specific-Injury-and-Illness-Data):
one row per work site per year with its average number of employees. Every site with 250+ staff files, and sites with
20-249 staff in listed industries (all of construction, NAICS 23, and lessors of real estate, 5311; not 5312/5313).

A company's staff is the sum of its sites, joined on EIN when the site gave one, otherwise on name and state.
The file name changes with each release, so pass the URL of the year you want (the default is the 2024 summaries).
"""
import re

from ..models import Firm
from . import _files

NAME = "osha300a"
CAPABILITIES = ("firms",)
URL = "https://www.osha.gov/sites/default/files/ITA_300A_Summary_Data_2024_through_12-31-2025.zip"


def download(data_dir, url=URL):
    z = f"{data_dir}/osha300a/{url.rsplit('/', 1)[-1]}"
    _files.fetch(url, z)
    return _files.unzip_csv(z, r"\.csv$")


def _name_key(name, state):
    n = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower())
    n = re.sub(r"\b(inc|llc|ltd|lp|llp|co|corp|corporation|company|the)\b", " ", n)
    return (" ".join(n.split()), state)


def firms(csv_path, year, states=None, codes=None, min_staff=0):
    """One Firm per company with the sites' employees summed, for filings about `year`."""
    states = {s.upper() for s in states} if states else None
    by = {}
    for r in _files.rows(csv_path):
        if r.get("year_filing_for") != str(year):
            continue
        code = r.get("naics_code", "")
        if codes and not any(code.startswith(c) for c in codes):
            continue
        st = r.get("state", "").upper()
        if states and st not in states:
            continue
        name = r.get("company_name") or r.get("establishment_name") or ""
        ein = _files.digits(r.get("ein"))
        key = ein if len(ein) == 9 else _name_key(name, st)
        if not isinstance(key, str) and not key[0]:
            continue                                   # no EIN and no usable name: cannot be told apart from others
        f = by.get(key)
        if f is None:
            f = by[key] = Firm(name=name, domain="", state=st, city=r.get("city", "").title(), source=NAME,
                               ein=ein if len(ein) == 9 else "", address=" ".join(x for x in (r.get("street_address"), r.get("zip_code")) if x),
                               code=code)
        f.staff += _files.to_int(r.get("annual_average_employees"))
    # a company whose sites gave its EIN only sometimes: fold the sites without one into the EIN entry of the same name
    named = {}
    for k, f in by.items():
        if isinstance(k, str):
            named.setdefault(_name_key(f.name, f.state), []).append(k)
    for k in [k for k in by if not isinstance(k, str)]:
        eins = named.get(k, [])
        if len(eins) == 1 and k[0]:
            by[eins[0]].staff += by.pop(k).staff
    for f in by.values():
        f.headcount = f"{f.staff} employees at OSHA-reporting sites ({year})"
    return [f for f in by.values() if f.staff >= min_staff]
