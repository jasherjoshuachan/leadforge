"""SearXNG: your own search relay (open source, https://docs.searxng.org). It asks several search engines at once and
returns their results as JSON, so there is no monthly allowance to buy. Run it yourself and point SEARXNG_URL at it
(e.g. http://127.0.0.1:8888); its settings must allow the json format. The engines behind it still slow down or block
a busy address, so keep a cap. Used like serpapi: public LinkedIn profiles from a search; it never logs into LinkedIn."""
import re
import urllib.parse

from ..http import Transport, url
from ..keys import need
from ..models import Person
from .serpapi import TITLES

NAME = "searxng"
CAPABILITIES = ("people", "website")


def search(q, http=None):
    http = http or Transport()
    base = need("SEARXNG_URL").rstrip("/")
    return http.request("GET", url(base + "/search", q=q, format="json", language="en-US", safesearch=0))


# Bing (what usually answers through SearXNG) mostly ignores Google's site: operator and long OR lists: with the serpapi
# query it returned unrelated pages (design-template sites for a firm named like a common word). Two plain queries found more
# real bosses (on 8 firms the first query missed: 1 became 4) in a 10 Dec 2026 comparison. Each query is one unit of the cap.
QUERIES = ('"{firm}" CEO OR President OR Owner OR Founder linkedin', 'linkedin.com/in "{firm}" president')


def people(firm_name, titles=TITLES, http=None, budget=None):
    out, links = [], set()
    for tpl in QUERIES:
        if budget:
            budget.spend(NAME, 1, firm_name)
        r = search(tpl.format(firm=firm_name), http)
        for it in r.get("results", []):
            link = (it.get("url") or "").split("?")[0].split("#")[0].rstrip("/")
            # one form per profile (as pipeline.py writes it), so uk.linkedin.com/in/x/ and www.linkedin.com/in/x are one person
            link = re.sub(r"^https?://([a-z]{2,3}\.)?linkedin\.com", "https://www.linkedin.com", link)
            if "linkedin.com/in/" not in link or link in links:
                continue
            links.add(link)
            title = (it.get("title") or "").replace(" | LinkedIn", "").replace(" - LinkedIn", "")
            parts = [x.strip() for x in title.split(" - ")]
            out.append(Person(name=parts[0], firm=firm_name, title=parts[1] if len(parts) > 2 else "", linkedin=link,
                              evidence=(title + " | " + (it.get("content") or ""))[:500], source=NAME))
    return out


def status(http=None):
    """Which engines answered the last test search and which were blocked (SearXNG's own report)."""
    r = search("leadforge test", http)
    return {"results": len(r.get("results", [])), "blocked": r.get("unresponsive_engines", [])}


# ---- step 2: a company's own website from its name and city (public records carry no domain) ----
# Measured 12 Dec 2026 on 40 Form 5500 real-estate sponsors in TX/OH/IL: a domain for 27, of which 23 were the firm's
# own site; 4 wrong picks were same-word firms (a big brand's site for a small firm sharing its first word). Keep a human read.
NOT_A_FIRM_SITE = {
    "linkedin.com", "facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com", "tiktok.com", "loopnet.com",
    "yelp.com", "bbb.org", "zoominfo.com", "bloomberg.com", "dnb.com", "wikipedia.org", "indeed.com", "glassdoor.com",
    "mapquest.com", "crunchbase.com", "rocketreach.co", "apartments.com", "zillow.com", "opencorporates.com", "bizapedia.com",
    "buzzfile.com", "manta.com", "chamberofcommerce.com", "yellowpages.com", "superpages.com", "signalhire.com", "pitchbook.com",
    "craft.co", "leadiq.com", "apollo.io", "prnewswire.com", "businesswire.com", "ziprecruiter.com", "comparably.com",
    "nextdoor.com", "realtor.com", "trulia.com", "redfin.com", "homes.com", "rent.com", "apartmentratings.com",
    "apartmentguide.com", "forrent.com", "reddit.com", "quora.com", "amazon.com", "wsj.com", "forbes.com", "nytimes.com",
    "bizjournals.com", "allbiz.com", "cortera.com", "opengovus.com", "opengovco.com", "opencorpdata.com", "naicslist.com",
    "incfact.com", "bisprofiles.com", "prospeo.io", "us-info.com", "eintaxid.com", "causeiq.com", "propublica.org",
    "unionlocator.com", "dandb.com", "britannica.com", "merriam-webster.com", "cambridge.org", "google.com", "bing.com",
    "yahoo.com", "microsoft.com", "chatgpt.com", "zhihu.com", "baidu.com", "newhomesource.com", "datacenters.com"}
SITE_TLDS = {"com", "net", "org", "us", "co", "biz", "io", "build", "homes", "properties", "realty", "company", "group",
             "construction", "partners", "capital", "info", "llc", "inc"}
LEGAL_WORDS = {"inc", "llc", "ltd", "lp", "l", "p", "co", "corp", "corporation", "company", "the", "dba", "of", "and"}
COMMON_WORDS = LEGAL_WORDS | {"group", "services", "service", "management", "holdings", "enterprises", "partners",
                              "partnership", "limited", "usa", "us", "america", "americas", "international", "operating",
                              "opco", "employment", "employer", "texas", "ohio", "illinois", "california"}


def registrable(host):
    host = re.sub(r"^www\d?\.", "", (host or "").lower().split(":")[0])
    parts = host.split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def firm_site(host):
    """True for a domain that can be a company's own site (not a directory, social network or a foreign country site)."""
    reg = registrable(host)
    return bool(reg) and "." in reg and reg.rsplit(".", 1)[-1] in SITE_TLDS and reg not in NOT_A_FIRM_SITE


def _names(name):
    """The legal name and, when the record has one, the trading name after 'dba' (EXCO DBA The Example Companies)."""
    parts = re.split(r"\bd\s*/?\s*b\s*/?\s*a\b", (name or "").lower().replace(".", ""), maxsplit=1)
    return [[w for w in re.findall(r"[a-z0-9]+", p) if not w.isdigit()] for p in parts if p.strip()]


def _match(all_words, stem):
    words = [w for w in all_words if w not in LEGAL_WORDS]
    key = [w for w in words if w not in COMMON_WORDS and len(w) >= 3]
    if len(words) >= 2 and stem.startswith("".join(words[:2])):
        return 2
    if key and len(key[0]) >= 4 and key[0] in stem:
        return 2
    if sum(1 for w in key if len(w) >= 4 and w in stem) >= 2:
        return 2
    initials = "".join(w[0] for w in all_words if w not in {"the", "of", "and", "inc", "llc", "ltd", "lp", "l", "p", "corp", "dba"})
    if len(initials) >= 3 and (stem == initials or stem.startswith(initials)):
        return 1
    if key and len(key[0]) >= 4 and stem.startswith(key[0][:4]):
        return 1
    return 0


def name_match(name, domain):
    """2 = the domain carries the firm's own first word (or its first two words); 1 = initials or a 4-letter prefix;
    0 = no. The trading name after 'dba' counts too."""
    stem = registrable(domain).split(".")[0].replace("-", "")
    return max((_match(w, stem) for w in _names(name)), default=0) if stem else 0


def _rest_missing(name, host, text, city="", words=()):
    """True when the firm's name has further distinctive words (after the first) and none of them is in the domain or the
    result's title/snippet: 'Sample Residential' -> a health insurer's sample.com. The firm's own city in the snippet, or
    one of the campaign's trade words ("real estate", "apartments"), also counts as the rest: filed names often carry a
    tail the site never uses ("Sample Asset Management" whose site says "Sample Real Estate ... headquartered in Dallas")."""
    stem = registrable(host).split(".")[0].replace("-", "")
    text = (text or "").lower()
    if city and re.search(r"\b" + re.escape(city.lower()) + r"\b", text):
        return False
    if any(w and re.search(r"\b" + re.escape(w.lower()), text) for w in words):
        return False
    for words in _names(name):
        key = [w for w in words if w not in COMMON_WORDS and len(w) >= 4]
        rest = key[1:]
        if not rest or any(w in stem or w in text for w in rest):
            return False
    return True


def website(firm_name, city="", state="", http=None, budget=None, words=()):
    """One search for '<name> <city> <state>'; the best-matching own-site domain among the first 10 results, or ''.
    Returns (domain, strength 0-2). words: the campaign's trade words (profile `website_words`), see _rest_missing."""
    q = re.sub(r",?\s*\b(inc|llc|l\.l\.c|ltd|lp|l\.p|corp|co)\b\.?", "", firm_name, flags=re.I)
    q = " ".join(x for x in (re.sub(r"\bd\.?/?b\.?/?a\.?\b", " ", q, flags=re.I).strip(" ,."), city, state) if x)
    if budget:
        budget.spend(NAME, 1, "website " + firm_name)
    best = ("", 0)
    for it in search(q, http).get("results", [])[:10]:
        host = urllib.parse.urlsplit(it.get("url") or "").netloc
        if not firm_site(host):
            continue
        s = name_match(firm_name, host)
        if s and _rest_missing(firm_name, host, (it.get("title") or "") + " " + (it.get("content") or ""), city, words):
            s = 0
        if s > best[1]:
            best = (registrable(host), s)
        if s == 2:
            break
    return best
