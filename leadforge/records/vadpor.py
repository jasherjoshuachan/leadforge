"""Virginia Board for Contractors licences (DPOR regulant lists, https://www.dpor.virginia.gov/RegulantLists, free, refreshed
every five business days): Class A, B and C contractor firms. Only firms holding the HVAC specialty ("HVA") are kept (about
4,300). A firm licence names no person (the individual-name column is empty on firm rows), so these firms carry no contact
and the people services find the boss; the certification date is the firm's own licence date (its age proof). The firm's
email gives its website when the domain carries the firm's name (_files.site_from_email; about 700 firms), so those cost
no website search.
"""
import csv
import os

from ..models import Firm
from . import _files

NAME = "vadpor"
CAPABILITIES = ("firms",)
BASE = "https://www.dpor.virginia.gov/sites/default/files/Records%20and%20Documents/Regulant%20List/"
FILES = ("2701__crnt.txt", "2705a__crnt.txt", "2705b__crnt.txt", "2705c__crnt.txt")
SPECIALTY = "HVA"


def download(data_dir):
    """The four lists, HVAC firms only, into one file. It replaces the file in use only when it is whole and has firms; no partial
    or raw file is left behind."""
    d = f"{data_dir}/vadpor"
    os.makedirs(d, exist_ok=True)
    dest, part = f"{d}/va_hvac_contractors.txt", f"{d}/va_hvac_contractors.txt.part"
    try:
        head, n = None, 0
        with open(part, "w", newline="", encoding="utf-8") as out:
            w = csv.writer(out, delimiter="\t")
            for f in FILES:
                _files.fetch(BASE + f, f"{d}/{f}", text=True)
                with open(f"{d}/{f}", newline="", encoding="latin-1") as fh:
                    r = csv.reader(fh, delimiter="\t")
                    h = [x.strip() for x in next(r, [])]
                    if head is None:
                        head = h
                        w.writerow(head)
                    elif h != head:
                        raise _files.DownloadError(f"DPOR columns differ in {f}: {h[:4]}")
                    if "LICENSE SPECIALTY" not in head:
                        raise _files.DownloadError(f"DPOR: no LICENSE SPECIALTY column in {f}")
                    spec = head.index("LICENSE SPECIALTY")
                    for row in r:
                        if len(row) > spec and SPECIALTY in row[spec].split():
                            w.writerow(row)
                            n += 1
        if not n:
            raise _files.DownloadError("DPOR: no HVAC firms in the lists (the files may have changed)")
        os.replace(part, dest)
    finally:
        for f in [part] + [f"{d}/{x}" for x in FILES]:
            if os.path.exists(f):
                os.remove(f)
    return dest


def firms(path):
    out, seen = [], set()
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            r = {k.strip(): (v or "").strip() for k, v in r.items() if k}
            biz, num = r.get("BUSINESS NAME", ""), r.get("CERTIFICATE #", "")
            if not biz or num in seen:
                continue
            seen.add(num)
            issued = _files.iso_date(r.get("CERTIFICATION DATE", ""))
            site = _files.site_from_email(biz, r.get("EMAILADDRESS", ""))
            out.append(Firm(name=biz, domain=site, state=(r.get("STATE") or "VA").upper(), city=r.get("CITY", "").title(), source=NAME,
                            address=" ".join(x for x in (r.get("FIRST LINE ADDRESS"), r.get("FIVE DIGIT ZIP CODE")) if x),
                            code="Class " + r.get("LICENSE RANK", ""), licence=num, founded=issued,
                            age_source=f"Virginia contractor licence {num} issued {issued}" if issued else "",
                            age_kind="licence" if issued else ""))
    return out
