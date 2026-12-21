"""Overture Maps places: a firm's website from a free listing, so a firm from the public records costs no website search.

Overture Maps (overturemaps.org, CDLA-Permissive/ODbL-style open data, a release every month) publishes business listings with
a name, an address and, for about half the trades firms we looked at, a website. `download` keeps a small per-state file of
the listings in the trades a campaign asks for; `site_for` finds one firm's website in it. The pipeline asks it before it
spends a search (profile: "records": {"overture": true}).

Measured 19 Dec 2026 on Florida and Virginia HVAC: Overture gave a website for 19 of the 40 firms a run considered, and
agreed with our own search 17 of 19 times (the other 2 were the same firm on an older domain); on the 4,041 firms of the
Virginia licence list it gave 703 websites.

    DATA_DIR/overture/manifest.json            what the files hold: release, states, categories, counts (written last)
    DATA_DIR/overture/<release>/<ST>.csv       name, city, state, postcode, website, category   (website: up to 3, "|" apart)

Reading the release needs `duckdb` (pip install duckdb), an optional dependency: nothing else in leadforge imports it. The
release is found by listing the public bucket (anonymous, no account, nothing paid). One scan covers all the states asked for
(about 4 minutes and 5 MB for two states). A failed or empty download never replaces the files in use.
"""
import csv
import datetime
import json
import os
import re
import shutil
import urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

from . import _files, name_key, trading_name
from ..providers import searxng

NAME = "overture"
BUCKET = "overturemaps-us-west-2"
LIST_URL = f"https://{BUCKET}.s3.amazonaws.com/?prefix=release/&delimiter=/"
REGION = "us-west-2"
RELEASE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(\.\d+)?(-[a-z]+\.\d+)?$")
CATEGORY_RE = re.compile(r"^[a-z0-9_]+$")
MANIFEST = "overture/manifest.json"
COLS = ["name", "city", "state", "postcode", "website", "category"]
MAX_SITES = 3

# Approximate bounding boxes (lon min, lon max, lat min, lat max) of the 50 states and DC. They only narrow the scan; the state
# of a listing is the one its own address says, so a box that spills into a neighbour does no harm.
BBOX = {
    "AL": (-88.5, -84.9, 30.1, 35.0), "AK": (-179.2, -129.9, 51.2, 71.5), "AZ": (-114.9, -109.0, 31.3, 37.0),
    "AR": (-94.7, -89.6, 33.0, 36.5), "CA": (-124.5, -114.1, 32.5, 42.0), "CO": (-109.1, -102.0, 36.9, 41.0),
    "CT": (-73.8, -71.7, 40.9, 42.1), "DE": (-75.8, -75.0, 38.4, 39.9), "DC": (-77.2, -76.9, 38.8, 39.0),
    "FL": (-87.7, -79.8, 24.4, 31.0), "GA": (-85.7, -80.8, 30.3, 35.0), "HI": (-160.3, -154.7, 18.9, 22.3),
    "ID": (-117.3, -111.0, 41.9, 49.0), "IL": (-91.6, -87.0, 36.9, 42.6), "IN": (-88.2, -84.7, 37.7, 41.8),
    "IA": (-96.7, -90.1, 40.3, 43.6), "KS": (-102.1, -94.5, 36.9, 40.1), "KY": (-89.6, -81.9, 36.4, 39.2),
    "LA": (-94.1, -88.7, 28.8, 33.1), "ME": (-71.1, -66.9, 42.9, 47.5), "MD": (-79.5, -75.0, 37.8, 39.8),
    "MA": (-73.6, -69.9, 41.2, 42.9), "MI": (-90.5, -82.1, 41.6, 48.3), "MN": (-97.3, -89.4, 43.4, 49.5),
    "MS": (-91.7, -88.0, 30.1, 35.1), "MO": (-95.8, -89.0, 35.9, 40.7), "MT": (-116.1, -104.0, 44.3, 49.1),
    "NE": (-104.1, -95.2, 39.9, 43.1), "NV": (-120.1, -114.0, 35.0, 42.1), "NH": (-72.6, -70.6, 42.6, 45.4),
    "NJ": (-75.6, -73.8, 38.9, 41.4), "NM": (-109.1, -103.0, 31.3, 37.1), "NY": (-79.8, -71.8, 40.4, 45.1),
    "NC": (-84.4, -75.4, 33.8, 36.6), "ND": (-104.1, -96.5, 45.9, 49.1), "OH": (-84.9, -80.5, 38.3, 42.0),
    "OK": (-103.1, -94.4, 33.6, 37.1), "OR": (-124.7, -116.4, 41.9, 46.3), "PA": (-80.6, -74.6, 39.7, 42.3),
    "RI": (-71.9, -71.1, 41.1, 42.1), "SC": (-83.4, -78.5, 32.0, 35.3), "SD": (-104.1, -96.4, 42.4, 46.0),
    "TN": (-90.4, -81.6, 34.9, 36.7), "TX": (-106.7, -93.5, 25.8, 36.6), "UT": (-114.1, -109.0, 36.9, 42.1),
    "VT": (-73.5, -71.4, 42.7, 45.1), "VA": (-83.7, -75.2, 36.5, 39.5), "WA": (-124.9, -116.9, 45.5, 49.1),
    "WV": (-82.7, -77.7, 37.1, 40.7), "WI": (-92.9, -86.7, 42.4, 47.1), "WY": (-111.1, -104.0, 40.9, 45.1),
}

# Equipment makers: their dealer-locator pages list a firm under the maker's own domain, which is not the firm's site.
DENY_DOMAINS = {"carrier.com", "bryant.com", "trane.com", "lennox.com", "heil-hvac.com", "westinghousehvac.com",
                "goodmanmfg.com", "rheem.com", "ruud.com", "daikincomfort.com", "amana-hac.com", "yorkhvacdealer.com",
                "americanstandardair.com"}
# Free site builders and listing hosts: the registrable domain is shared by thousands of firms, so it is nobody's own site
# (facebook, yelp and the other directories are already in searxng.NOT_A_FIRM_SITE; business.site and the odd TLDs fail firm_site).
SHARED_HOSTS = {"business.site", "wixsite.com", "godaddysites.com", "weebly.com", "squarespace.com", "wordpress.com",
                "blogspot.com", "myshopify.com", "yolasite.com", "webs.com", "square.site", "mybusinesssite.com", "site123.me"}
INDEX_PAGES = {"index.html", "index.htm", "index.php", "home", "home.html", "default.aspx", "en"}


# ---------------------------------------------------------------- download

def latest_release(opener=None):
    """The newest Overture release, by listing the public bucket (anonymous HTTPS, nothing paid)."""
    op = opener or urllib.request.build_opener()
    with op.open(urllib.request.Request(LIST_URL, headers={"User-Agent": _files.BROWSER_UA}), timeout=60) as r:
        root = ET.fromstring(r.read())
    found = []
    for el in root.iter():
        if el.tag.endswith("Prefix") and el.text and el.text.startswith("release/"):
            rel = el.text[len("release/"):].strip("/")
            if RELEASE_RE.match(rel):
                found.append(rel)
    if not found:
        raise _files.DownloadError("overture: no release found in the public bucket listing")
    return max(found)


def _clean(values, what, pattern=None, known=None):
    out = []
    for v in values or []:
        v = (v or "").strip()
        v = v.upper() if known is not None else v.lower()
        if not v:
            continue
        if known is not None and v not in known:
            raise ValueError(f"overture: unknown {what} {v!r}")
        if pattern is not None and not pattern.match(v):
            raise ValueError(f"overture: bad {what} {v!r}")
        if v not in out:
            out.append(v)
    return out


def _query(release, states, categories):
    """Rows (name, addresses, websites, primary, alternates) of the places in those states' boxes that carry one of the categories.
    Needs duckdb; the only function that touches the network or the library, so tests replace it."""
    try:
        import duckdb
    except ImportError as e:
        raise _files.DownloadError("overture needs the optional duckdb package: pip install duckdb") from e
    boxes = " OR ".join(f"(bbox.xmin BETWEEN {BBOX[s][0]} AND {BBOX[s][1]} AND bbox.ymin BETWEEN {BBOX[s][2]} AND {BBOX[s][3]})" for s in states)
    cats = ", ".join(f"'{c}'" for c in categories)               # categories were checked against CATEGORY_RE
    path = f"s3://{BUCKET}/release/{release}/theme=places/type=place/*"
    con = duckdb.connect()
    try:
        con.execute("INSTALL httpfs; LOAD httpfs;")
        con.execute(f"SET s3_region='{REGION}';")
        return con.execute(
            f"SELECT names.primary, addresses, websites, taxonomy.primary, taxonomy.alternates FROM read_parquet('{path}') "
            f"WHERE ({boxes}) AND (taxonomy.primary IN ({cats}) OR len(list_intersect(coalesce(taxonomy.alternates, []), [{cats}])) > 0)"
        ).fetchall()
    finally:
        con.close()


def _state_of(addresses, states):
    for a in addresses or []:
        region = (a.get("region") or "").upper().replace("US-", "")
        if region in states and (a.get("country") or "US").upper() == "US":
            return region, a
    return "", None


def read_manifest(data_dir):
    try:
        with open(os.path.join(os.path.expanduser(data_dir), MANIFEST)) as fh:
            m = json.load(fh)
        return m if isinstance(m, dict) and m.get("release") else None
    except (OSError, ValueError):
        return None


def covers(data_dir, states=None, categories=None):
    """True when the files in use already hold every state and category asked for."""
    m = read_manifest(data_dir)
    if not m:
        return False
    return set(_clean(states, "state", known=BBOX)) <= set(m.get("states", [])) and set(_clean(categories, "category", CATEGORY_RE)) <= set(m.get("categories", []))


def download(data_dir, states=None, categories=None, release=None, opener=None):
    """Write DATA_DIR/overture/<release>/<ST>.csv for the states and categories asked for and a manifest last. States and
    categories not given are the ones the files in use already hold (a monthly refresh keeps what was asked before); given ones
    are added to them. Nothing in use is replaced unless the new files are whole and hold listings. -> the manifest path."""
    data_dir = os.path.expanduser(data_dir)
    old = read_manifest(data_dir) or {}
    states = _clean(list(states or []) + list(old.get("states", [])), "state", known=BBOX)
    categories = _clean(list(categories or []) + list(old.get("categories", [])), "category", CATEGORY_RE)
    if not states or not categories:
        raise _files.DownloadError("overture: say which states and categories (e.g. --overture-states VA,FL "
                                   "--overture-categories hvac_service,plumbing); there is no earlier download to repeat")
    release = release or latest_release(opener)
    if not RELEASE_RE.match(release):
        raise ValueError(f"overture: bad release {release!r}")
    rows = _query(release, states, categories)
    per, n_site = {s: {} for s in states}, 0
    for name, addresses, websites, primary, alternates in rows:
        st, addr = _state_of(addresses, set(states))
        if not st or not (name or "").strip():
            continue
        cat = primary if primary in categories else next((c for c in (alternates or []) if c in categories), "")
        sites = "|".join([w.strip() for w in (websites or []) if w and w.strip()][:MAX_SITES])
        key = (name.strip().lower(), (addr.get("locality") or "").strip().lower(), sites)
        per[st][key] = [name.strip(), (addr.get("locality") or "").strip(), st, (addr.get("postcode") or "").strip(), sites, cat]
    total = sum(len(v) for v in per.values())
    if not total:
        raise _files.DownloadError(f"overture {release}: no listings for {','.join(states)} (the layout may have changed)")
    d = os.path.join(data_dir, "overture", release)
    os.makedirs(d, exist_ok=True)
    counts = {}
    for st, rec in per.items():
        if not rec:
            continue
        dest = os.path.join(d, st + ".csv")
        with open(dest + ".part", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(COLS)
            w.writerows(sorted(rec.values()))
        os.replace(dest + ".part", dest)
        counts[st] = len(rec)
        n_site += sum(1 for r in rec.values() if r[4])
    man = {"release": release, "states": states, "categories": categories, "listings": counts, "with_website": n_site,
           "built": datetime.date.today().isoformat()}
    mpath = os.path.join(data_dir, MANIFEST)
    with open(mpath + ".part", "w") as fh:
        json.dump(man, fh, indent=1)
    os.replace(mpath + ".part", mpath)                     # last: until this line the old files stay the ones in use
    for other in os.listdir(os.path.join(data_dir, "overture")):
        p = os.path.join(data_dir, "overture", other)
        if os.path.isdir(p) and other != release and RELEASE_RE.match(other):
            shutil.rmtree(p, ignore_errors=True)
    return mpath


def summary(data_dir):
    """One line for a person: what the files in use hold."""
    m = read_manifest(data_dir)
    if not m:
        return "overture: no files"
    n = sum((m.get("listings") or {}).values())
    return (f"overture {m['release']}: {n} listings in {len(m.get('states', []))} states "
            f"({m.get('with_website', 0)} with a website), categories {','.join(m.get('categories', []))}")


# ---------------------------------------------------------------- lookup

def _key(name):
    """records.name_key plus the two spellings listings differ in: dots read as spaces and initials joined ('S. I. Roe' and
    'S.I. Roe' are one name), and 'of' dropped ('Sample Air Company Of Dallas' = 'Sample Air Dallas')."""
    out, run = [], ""
    for t in re.sub(r"\bof\b", " ", name_key((name or "").replace(".", " "))).split():
        if len(t) == 1 and t.isalpha():
            run += t
            continue
        if run:
            out.append(run)
            run = ""
        out.append(t)
    if run:
        out.append(run)
    return " ".join(out)


class Index:
    """The listings of every state file, by (state, normalised name)."""

    def __init__(self, release=""):
        self.release, self.by, self.rows = release, {}, 0

    def add(self, name, city, state, website):
        key = _key(name)
        if key:
            self.by.setdefault((state.upper(), key), []).append((_city(city), [u for u in (website or "").split("|") if u]))
            self.rows += 1


def _city(c):
    return re.sub(r"[^a-z]", "", (c or "").lower())


def load_index(data_dir, states=None):
    """-> Index of the files in use, or None when there are none (the caller then searches as before)."""
    data_dir = os.path.expanduser(data_dir)
    m = read_manifest(data_dir)
    if not m:
        return None
    idx = Index(m["release"])
    want = {s.upper() for s in states} if states else None
    for st in m.get("states", []):
        path = os.path.join(data_dir, "overture", m["release"], st + ".csv")
        if (want is not None and st not in want) or not os.path.exists(path):
            continue
        with open(path, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                idx.add(r.get("name", ""), r.get("city", ""), st, r.get("website", ""))
    return idx if idx.rows else None


def _own_domain(url, names, deny):
    """The registrable domain of one listed website when it can be the firm's own, else ''."""
    u = (url or "").strip()
    if not u or " " in u:
        return ""
    try:
        sp = urlsplit(u if "://" in u else "http://" + u)
        host = (sp.hostname or "").lower()
    except ValueError:
        return ""
    if sp.scheme not in ("http", "https") or "." not in host:
        return ""
    dom = searxng.registrable(host)
    if dom in deny or dom in SHARED_HOSTS or not searxng.firm_site(dom):
        return ""
    if (sp.path.strip("/").lower() not in INDEX_PAGES and sp.path.strip("/")) or sp.query:
        # a page deep in a host is the firm's own only when the host carries the firm's name; else it is a dealer locator or a listing
        if max((searxng.name_match(n, dom) for n in names if n), default=0) < 2:
            return ""
    return dom


def site_for(firm, index, deny=None):
    """The firm's own website domain from the index, or '' when unsure. The name must match after normalisation (records.name_key,
    legal name and trading name both tried) in the firm's state; the same city is preferred, and a state-only match counts only
    when the name is the one listing in the state. Two different websites for the match = unsure."""
    if index is None or not getattr(firm, "state", ""):
        return ""
    deny = DENY_DOMAINS if deny is None else {d.lower() for d in deny}
    names = [n for n in (firm.name, getattr(firm, "legal_name", "")) if n]
    keys = []
    for n in names + [trading_name(getattr(firm, "legal_name", "") or "")]:
        k = _key(n)
        if k and k not in keys:
            keys.append(k)
    state, city = firm.state.upper(), _city(firm.city)
    for k in keys:
        rows = index.by.get((state, k))
        if not rows:
            continue
        same = [r for r in rows if city and r[0] == city]
        pool = same or rows
        listings = {(c, next((d for d in (_own_domain(u, names, deny) for u in urls) if d), "")) for c, urls in pool}
        domains = {d for _, d in listings if d}
        if same:
            return domains.pop() if len(domains) == 1 else ""
        # state only: the name must be the one listing (a copy with no website in a city that has one does not count as another)
        with_site = {(c, d) for c, d in listings if d}
        blank = {c for c, d in listings if not d} - {c for c, _ in with_site}
        if len(with_site) != 1 or blank:
            return ""
        dom = next(iter(with_site))[1]
        # another city, so the listing is only probably this firm: the domain must carry its name too ('Sample Air Conditioning'
        # in one city and a website that is nothing like it in another is a different firm)
        return dom if max(searxng.name_match(n, dom) for n in names) >= 2 else ""
    return ""
