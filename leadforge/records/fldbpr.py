"""Florida DBPR Construction Industry Licensing Board licensees (https://www2.myfloridalicense.com/construction-industry/public-records/,
free public-records download, refreshed weekly): certified air-conditioning (CAC) and mechanical (CMC) contractors. A licence
is held by a person, the qualifier, who is tied to the business they qualify (the "doing business as" name); only licences
that qualify a business and are current and active are kept (about 13,000). The licensure date is the person's, not the
firm's, so it is not used as age.

The file has no header row (columns per the board's layout notes, below). MANUAL: the site sits behind a bot check that
refuses scripts, and leadforge never tries to get past one, so the file is saved by a person from a browser
("Construction" -> CONSTRUCTIONLICENSE_1.csv) into DATA_DIR/fldbpr/. `records refresh` reports its age and never fails a run
for it; a missing file simply gives no Florida firms.
"""
import csv

from ..models import Firm
from . import _soda

NAME = "fldbpr"
CAPABILITIES = ("firms",)
MANUAL = True
FILE = "fldbpr/CONSTRUCTIONLICENSE_1.csv"
PAGE = "https://www2.myfloridalicense.com/construction-industry/public-records/"
CLASSES = ("CAC", "CMC")
# Board, Occupation Code, Licensee Name, Doing Business As Name, Class Code, Address 1-3, City, State, Zip, County Code,
# License Number, Primary Status, Secondary Status, Original Licensure Date, Effective Date, Expiration Date, Blank,
# Renewal Period, Alternate Lic#
COLS = ("board", "occupation", "licensee", "dba", "class", "addr1", "addr2", "addr3", "city", "state", "zip", "county", "number",
        "primary", "secondary", "original", "effective", "expires", "blank", "renewal", "alt")


def firms(csv_path, classes=CLASSES):
    out, seen = [], set()
    with open(csv_path, newline="", encoding="latin-1") as fh:
        for row in csv.reader(fh):
            if len(row) < 15:
                continue
            r = dict(zip(COLS, (x.strip() for x in row)))
            biz = r["dba"]
            if r["occupation"] not in classes or r["primary"] != "C" or r["secondary"] != "A" or not biz or biz.upper() in seen:
                continue
            seen.add(biz.upper())
            num = r.get("alt") or r["occupation"] + r["number"]
            out.append(Firm(name=biz, domain="", state=(r["state"] or "FL").upper(), city=r["city"].title(), source=NAME,
                            address=" ".join(x for x in (r["addr1"], r["zip"]) if x), contact=_soda.person(r["licensee"]),
                            contact_role="licence qualifier", code=r["occupation"], licence=num))
    return out
