"""California Contractors State License Board lists (https://www.cslb.ca.gov/OnlineServices/DataPortal/).

The statewide master file is ~150 MB and the server tends to cut it off part way (11 Dec 2026: four tries, four cut
files), so this reads the "list by classification and county" page instead: one class (C-20 = warm-air heating,
ventilating and air-conditioning) for up to 10 counties per request, which arrives whole. A firm row gets the licence
number, business name, address, phone, county and classes. Owners' names are in the separate personnel file, not here.
Email addresses are never published (Business & Professions Code 27).
"""
import csv
import html
import http.cookiejar
import io
import os
import re
import urllib.parse
import urllib.request

from ..models import Firm
from . import _files

NAME = "cslb"
CAPABILITIES = ("firms",)
URL = "https://www.cslb.ca.gov/OnlineServices/DataPortal/ListByCounty"
COUNTIES_PER_REQUEST = 10          # the page's own limit


def _hidden(page, name):
    m = re.search(r'id="%s" value="([^"]*)"' % re.escape(name), page)
    return html.unescape(m.group(1)) if m else ""


def _session():
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = [("User-Agent", _files.BROWSER_UA)]
    page = op.open(URL, timeout=120).read().decode("utf-8", "replace")
    return op, page


def counties(page):
    sel = page.split('name="ctl00$MainContent$lbCounty"', 1)[1].split("</select>", 1)[0]
    return re.findall(r'<option value="([^"]+)">([^<]+)</option>', sel)


def _table(raw):
    if raw[:2] == b"PK":
        return list(_files.xlsx_rows(raw))
    return list(csv.reader(io.StringIO(raw.decode("latin-1"))))


def download(data_dir, classification="C-20"):
    """Every county, 10 at a time, into one CSV; returns its path. Each batch starts a fresh session (the page refuses a
    second download on the same form state)."""
    _, page = _session()
    allc = counties(page)
    out = f"{data_dir}/cslb/{classification.lower()}_by_county.csv"
    head, n = None, 0
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out + ".part", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        for i in range(0, len(allc), COUNTIES_PER_REQUEST):
            batch = allc[i:i + COUNTIES_PER_REQUEST]
            op, page = _session()
            form = [("__EVENTTARGET", ""), ("__EVENTARGUMENT", ""), ("__VIEWSTATE", _hidden(page, "__VIEWSTATE")),
                    ("__VIEWSTATEGENERATOR", _hidden(page, "__VIEWSTATEGENERATOR")),
                    ("__EVENTVALIDATION", _hidden(page, "__EVENTVALIDATION")), ("ctl00$MainContent$lbClassification", classification)]
            form += [("ctl00$MainContent$lbCounty", v) for v, _ in batch] + [("ctl00$MainContent$btnSearch", "Download")]
            with op.open(urllib.request.Request(URL, data=urllib.parse.urlencode(form).encode()), timeout=600) as r:
                if "attachment" not in (r.headers.get("Content-Disposition") or ""):
                    raise _files.DownloadError(f"CSLB returned a page, not a file, for {batch[0][1]}..")
                table = _table(r.read())
            if not table:
                continue
            if head is None:
                head = table[0]
                w.writerow(head)
            elif table[0] != head:
                raise _files.DownloadError(f"CSLB columns changed between batches: {table[0][:4]}")
            w.writerows(table[1:])
            n += len(table) - 1
    os.replace(out + ".part", out)
    return out, n


def firms(csv_path, classification="C-20"):
    """Licences in good standing ("CLEAR") as Firms in CA. No staff count: join with osha300a/form5500 for size."""
    out = []
    for r in _files.rows(csv_path, encoding="utf-8"):
        if "CLEAR" not in r.get("Status", "").upper():
            continue
        out.append(Firm(name=r.get("BusinessName", ""), domain="", state="CA", city=r.get("City", "").title(), source=NAME,
                        phone=r.get("PhoneNumber", ""), address=" ".join(x for x in (r.get("Address"), r.get("ZIP Code")) if x),
                        code=classification, headcount=""))
    return out
