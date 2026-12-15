"""California Contractors State License Board lists (https://www.cslb.ca.gov/OnlineServices/DataPortal/).

The statewide master file is ~150 MB and the server tends to cut it off part way (11 Dec 2026: four tries, four cut
files), so this reads the "list by classification and county" page instead: one class (C-20 = warm-air heating,
ventilating and air-conditioning) for up to 10 counties per request, which arrives whole. A firm row gets the licence
number, business name, address, phone, county and classes. Owners' names are in the separate personnel file, not here.
Email addresses are never published (Business & Professions Code 27).
"""
import csv
import html
import http.client
import http.cookiejar
import io
import os
import re
import sys
import time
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
    """Licences in good standing ("CLEAR") as Firms in CA, with the licence's issue date as `founded`. No staff count: join with
    osha300a/form5500 for size."""
    out = []
    for r in _files.rows(csv_path, encoding="utf-8"):
        if "CLEAR" not in r.get("Status", "").upper():
            continue
        issued = _files.iso_date(r.get("IssueDate", ""))
        num = r.get("LicenseNumber", "")
        out.append(Firm(name=r.get("BusinessName", ""), domain="", state="CA", city=r.get("City", "").title(), source=NAME,
                        phone=r.get("PhoneNumber", ""), address=" ".join(x for x in (r.get("Address"), r.get("ZIP Code")) if x),
                        code=classification, headcount="", licence=num, founded=issued,
                        age_source=f"CSLB licence {num} issued {issued}" if issued else "", age_kind="licence" if issued else ""))
    return out


MASTER_URL = "https://www.cslb.ca.gov/OnlineServices/DataPortal/ContractorList"
PERSONNEL_TARGET = "ctl00$MainContent$lbtnPersonnelcsv"
KEEP_OLDER_DAYS = 3                    # an earlier copy that reaches further is kept only this long; then fresh data wins
SUFFIXES = {"JR", "SR", "II", "III", "IV"}          # not "V": a middle initial far more often
# who decides, best first; a Responsible Managing Employee is a qualifier on the payroll, not an owner, so never named
RANK = (("chief executive officer", "CEO/President"), ("president", "President"), ("sole owner", "Owner"), ("owner", "Owner"),
        ("general partner", "General Partner"), ("partner", "Partner"), ("responsible managing officer", "Officer (RMO)"),
        ("officer", "Officer"), ("member", "Member"), ("manager", "Manager"))


def download_personnel(data_dir):
    """The statewide personnel file (officers, owners, qualifiers of every licence). The server usually cuts it off part
    way; the rows come sorted by licence number, so a cut file is kept and is complete for every licence before the
    last one in it (officers() drops that last, possibly half-read, licence). Returns (path, last complete licence)."""
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = [("User-Agent", _files.BROWSER_UA)]

    def post(page, target, timeout):
        form = {"__EVENTTARGET": target, "__EVENTARGUMENT": "", "__LASTFOCUS": "", "__VIEWSTATE": _hidden(page, "__VIEWSTATE"),
                "__VIEWSTATEGENERATOR": _hidden(page, "__VIEWSTATEGENERATOR"), "__EVENTVALIDATION": _hidden(page, "__EVENTVALIDATION"),
                "ctl00$MainContent$ddlStatus": "P"}
        return op.open(urllib.request.Request(MASTER_URL, data=urllib.parse.urlencode(form).encode()), timeout=timeout)
    page = op.open(MASTER_URL, timeout=120).read().decode("utf-8", "replace")
    page = post(page, "ctl00$MainContent$ddlStatus", 120).read().decode("utf-8", "replace")
    out = f"{data_dir}/cslb/personnel.csv"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out + ".part", "wb") as fh:
        try:
            with post(page, PERSONNEL_TARGET, 1800) as r:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    fh.write(chunk)
        except (OSError, http.client.HTTPException):
            pass                               # cut transfer: keep what arrived (see above)
    new_last = last_complete(out + ".part")
    if not new_last:
        os.remove(out + ".part")
        raise _files.DownloadError("CSLB personnel: nothing usable arrived (no complete licence)")
    old_last = last_complete(out) if os.path.exists(out) else None
    fresh_enough = os.path.exists(out) and time.time() - os.path.getmtime(out) < KEEP_OLDER_DAYS * 86400
    if old_last and fresh_enough and int(old_last) > int(new_last):
        os.remove(out + ".part")               # a copy from the last few days that reaches further is kept
        print(f"cslb personnel: kept the earlier copy (to licence {old_last}); this one stopped at {new_last}", file=sys.stderr)
        return out, old_last
    os.replace(out + ".part", out)
    return out, new_last


def last_complete(path):
    """The highest licence number whose rows are surely all in the file (the file's last licence may be cut)."""
    last = prev = None
    with open(path, newline="", encoding="latin-1") as fh:
        for row in csv.reader(fh):
            if row and row[0].isdigit() and row[0] != last:
                prev, last = last, row[0]
    return prev


def person_name(raw):
    """'VAN ROE             JANE           ANN' (fixed-width LAST FIRST MIDDLE) -> 'Jane Ann Van Roe'; with a name
    history ('A| B') the last one is taken."""
    raw = (raw or "").split("|")[-1]
    parts = [p.strip() for p in re.split(r"\s{2,}", raw.strip()) if p.strip()]
    if len(parts) < 2:
        return raw.strip().title()
    given = " ".join(parts[1:]).split()
    tail = [w for w in given if w.upper().strip(".") in SUFFIXES]
    given = [w for w in given if w not in tail]
    return " ".join([w.title() for w in given + [parts[0]]] + [t.upper() if len(t) > 2 else t.title() for t in tail])


def _role(titles):
    t = titles.lower()
    for key, label in RANK:
        if key in t:
            return label
    return ""


def officers(path, licences=None):
    """{licence: [(name, role), ...]} of people currently on each licence (no disassociation date on the title they
    hold now), decision-makers first; qualifier employees are left out. Licences after the file's last complete one are
    not answered, so a cut file never gives a half list."""
    stop = last_complete(path)
    stop = int(stop) if stop else -1
    out = {}
    with open(path, newline="", encoding="latin-1") as fh:
        r = csv.reader(fh)
        head = [h.strip() for h in next(r, [])]
        ix = {h: i for i, h in enumerate(head)}
        for row in r:
            if len(row) < len(head) - 2 or not row[0].isdigit() or int(row[0]) > stop:
                continue
            lic = row[0]
            if licences is not None and lic not in licences:
                continue
            if row[ix["REC-TP"]].strip() != "Class/Title":
                continue
            titles = [t.strip() for t in row[ix["EMP-Titl-CDE"]].split("|")]
            ended = [d.strip() for d in row[ix["DIS-ASSN-DT"]].split("|")]
            current = [t for i, t in enumerate(titles) if i >= len(ended) or not ended[i]]
            role = _role(" ".join(current))
            if not role:
                continue
            out.setdefault(lic, []).append((person_name(row[ix["Name"]]), role))
    order = {label: i for i, (_, label) in enumerate(RANK)}
    return {k: sorted(v, key=lambda x: order.get(x[1], 99)) for k, v in out.items()}
