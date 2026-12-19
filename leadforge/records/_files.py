"""Download and read the bulk files public bodies publish. Standard library only.

Downloads go to a temporary name and are renamed only when complete, so a cut connection never leaves a half file that
looks whole (11 Dec 2026: a California list stopped at 38 MB of ~150 MB with no error from the server).
"""
import csv
import io
import os
import re
import shutil
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

from ..http import UA

BROWSER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
csv.field_size_limit(2 ** 31 - 1)


class DownloadError(Exception):
    pass


def fetch(url, dest, data=None, headers=None, opener=None, timeout=900, text=False):
    """Save url to dest; returns the response headers. Refuses a body shorter than its Content-Length, and with text=True
    (a CSV sent without a length) one that does not end with a line break, the usual sign of a cut transfer."""
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    tmp = dest + ".part"
    req = urllib.request.Request(url, data=data, headers={"User-Agent": BROWSER_UA, **(headers or {})})
    op = opener or urllib.request.build_opener()
    try:
        with op.open(req, timeout=timeout) as r, open(tmp, "wb") as fh:
            shutil.copyfileobj(r, fh, 1 << 20)
            hdrs = r.headers
        want = hdrs.get("Content-Length")
        got = os.path.getsize(tmp)
        if want and int(want) != got:
            raise DownloadError(f"{url}: got {got} of {want} bytes")
        if text:
            with open(tmp, "rb") as fh:
                fh.seek(max(0, got - 1))
                if got == 0 or fh.read(1) not in (b"\n", b"\r"):
                    raise DownloadError(f"{url}: {got} bytes, does not end with a line break (cut off?)")
    except Exception as e:
        if os.path.exists(tmp):
            os.remove(tmp)
        if isinstance(e, DownloadError):
            raise
        raise DownloadError(f"{url}: {e}") from e
    os.replace(tmp, dest)
    return hdrs


def unzip_csv(zpath, pattern):
    """Extract the member whose name matches pattern (regex, case-insensitive) next to the zip; returns its path."""
    with zipfile.ZipFile(zpath) as z:
        names = [n for n in z.namelist() if re.search(pattern, n, re.I)]
        if not names:
            raise DownloadError(f"{zpath}: no file matching {pattern} in {z.namelist()[:5]}")
        out = os.path.join(os.path.dirname(zpath), os.path.basename(names[0]))
        with z.open(names[0]) as src, open(out + ".part", "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 20)
        os.replace(out + ".part", out)
        return out


def rows(path, encoding="latin-1"):
    """Dict rows of a CSV, header names stripped."""
    with open(path, newline="", encoding=encoding) as fh:
        r = csv.reader(fh)
        head = [h.strip() for h in next(r, [])]
        for line in r:
            yield dict(zip(head, (x.strip() for x in line)))


_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def xlsx_rows(data):
    """Rows (lists) of the first sheet of an .xlsx given as bytes."""
    z = zipfile.ZipFile(io.BytesIO(data))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(_NS + "si"):
            shared.append("".join(t.text or "" for t in si.iter(_NS + "t")))
    sheet = sorted(n for n in z.namelist() if n.startswith("xl/worksheets/") and n.endswith(".xml"))[0]
    for row in ET.fromstring(z.read(sheet)).iter(_NS + "row"):
        cells = {}
        for c in row.iter(_NS + "c"):
            ref = re.match(r"[A-Z]+", c.get("r", "A"))
            col = 0
            for ch in ref.group():
                col = col * 26 + ord(ch) - 64
            v, t = c.find(_NS + "v"), c.get("t")
            if t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(_NS + "t"))
            elif v is None:
                val = ""
            elif t == "s":
                val = shared[int(v.text)]
            else:
                val = v.text or ""
            cells[col - 1] = val
        if cells:
            yield [cells.get(i, "") for i in range(max(cells) + 1)]


def iso_date(s):
    """'10/02/2015', '2015-10-02T00:00:00.000', '20151002' or an Excel day number -> '2015-10-02'; '' when it is none of them."""
    s = (s or "").strip()
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", s)
    if m:
        mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$", s) or re.match(r"^(\d{4})(\d{2})(\d{2})$", s)
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        elif re.match(r"^\d{5}(\.\d+)?$", s):                     # an Excel serial day (1899-12-30 is day 0)
            import datetime
            try:
                return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(float(s)))).isoformat()
            except (OverflowError, ValueError):
                return ""
        else:
            return ""
    if not (1800 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31):
        return ""
    return f"{y:04d}-{mo:02d}-{d:02d}"


def digits(s):
    return re.sub(r"\D", "", s or "")


def site_from_email(firm_name, email):
    """The firm's website from an address a licence list gives for it ('office@samplehvac.com' -> 'samplehvac.com'), only when
    the domain passes the same strict check the website search applies to a result: an own-site domain (not Gmail, a directory
    or a foreign site) that carries the firm's own name, with its further distinctive words too. Otherwise '' and the search
    finds the site as before. Saves one search per firm; never a guess."""
    from ..providers import searxng
    email = (email or "").strip().lower()
    if email.count("@") != 1:
        return ""
    dom = searxng.registrable(email.split("@")[1])
    if not searxng.firm_site(dom) or searxng.name_match(firm_name, dom) != 2 or searxng._rest_missing(firm_name, dom, ""):
        return ""
    return dom


def to_int(s):
    try:
        return int(float(s or 0))
    except ValueError:
        return 0


__all__ = ["fetch", "unzip_csv", "rows", "xlsx_rows", "digits", "to_int", "iso_date", "DownloadError", "UA", "BROWSER_UA"]
