"""teampage: the firm's own website as a people source. Reads the home page, follows up to MAX_PAGES links that look like
a team, leadership or about page (on the same site, allowed by its robots.txt), and keeps the names printed next to a
decision-maker title. Each name is then looked up once on SearXNG for that person's public LinkedIn profile, because the
lists this feeds are worked on LinkedIn. A person whose profile contradicts the page can still go out on a third-party page
that names them with a top title at this firm (the "press" tier); one with no profile or a role-less one goes out on the
page alone (the "site" tier). Standard library only. A site whose plain pages show no leader can be read again in a
headless browser after its JavaScript ran (leadforge.render, opt-in: LEADFORGE_RENDER=1 with Playwright installed; on the
M-PR95 board's 70 empty sites it found 0 more leaders, 18 Dec 2026, so it is a safety net for JS-drawn team pages).

Costs: page reads are counted as `teampage` units, the profile lookups as `searxng` units (both need caps). Use it last in
a people chain, for firms where a plain search found nobody: e.g. "people_service": ["searxng", "teampage"].
"""
import html
import re
import urllib.parse
import urllib.robotparser

from ..http import Transport, HTTPError
from ..models import Person
from .. import render as _render
from . import searxng

NAME = "teampage"
CAPABILITIES = ("people",)
NEEDS_DOMAIN = True                  # the pipeline passes domain= to people()
ALSO_SPENDS = ("searxng",)           # the profile lookups; check_profile asks for this cap too
MAX_PAGES = 6
MAX_PEOPLE = 12                      # profile lookups per firm (free SearXNG units): most pages list 4-9 leaders, a brokerage
                                     # can list 11 principals (M-PR95 bench, 18 Dec 2026: 6 -> 12 = +7 right, +1 wrong)
SKIP_PAGES = re.compile(r"(?:^|[/\-_.])(careers?|jobs?|join|hiring|faqs?|blog|news|press|events?|contact|privacy|terms|login|portal|residents?|apply|pay|search|listings?|floor[-_]?plans?|amenities|gallery|energy|warranty)(?=$|[/\-_.])", re.I)   # not where leaders are listed
PAGE_WORDS = re.compile(r"(leadership|our[-_ ]?team|the[-_ ]?team|team|executive|management|principals|our[-_ ]?people|"
                        r"people|who[-_ ]?we[-_ ]?are|about[-_ ]?us|about|our[-_ ]?story|company)", re.I)
TITLE = re.compile(r"\b(chief executive officer|ceo|president|founder|co-?founder|owner|principal|managing partner|"
                   r"managing director|chairman|chairwoman|chair|chief operating officer|coo|chief financial officer|cfo)\b", re.I)
NOT_TOP = re.compile(r"\b(vice|vp|assistant|associate|regional|district|area|division|branch|property manager|"
                     r"senior managing director|executive managing director|owner (?:amenities|login|portal|resources)|login|portal|"
                     r"community manager|leasing|marketing|sales|human resources|hr)\b", re.I)
_WORD = r"[A-Z](?:[a-z]|['’][A-Z])[a-zA-Z'’\-]*"      # Abel, McKay, O'Neil; not an all-caps credential
NAME_RE = re.compile(r"^(?:(?i:dr|mr|mrs|ms)\.?\s+)?(" + _WORD + r"(?:\s+[A-Z]\.?)?(?:\s+" + _WORD + r"){1,2})"
                     r"(?:,?\s+(?i:jr|sr|ii|iii|iv)\.?"                         # Jr., III
                     r"|,?\s+(?:[A-Z]{2,5})®?"                                  # CCIM, CPM®, with or without a comma
                     r"|,\s*(?:Ph\.?\s?D|M\.?D|Esq|LEED AP|(?:[A-Z]\.){2,4}[A-Z]?)\.?®?)*$")  # Ph.D., M.D., R.P.A.
# Any short credential after a name still leaves a name, else it stops counting and tips the page's layout vote. The layout
# vote is a guess all the same; what makes a title count is the profile check in linkedin_for.
NOT_NAME_WORDS = {"our", "team", "the", "about", "leadership", "contact", "us", "meet", "board", "company", "group", "homes",
                  "properties", "management", "services", "executive", "officer", "president", "founder", "partner",
                  "director", "read", "more", "view", "bio", "home", "news", "careers", "real", "estate", "llc", "inc",
                  "key", "personnel", "principals", "officers", "staff", "sales", "manager", "managers", "leaders",
                  "partners", "directors", "people", "get", "started", "learn", "investors", "portfolio", "community",
                  "communities", "residents", "corporate", "senior", "firm", "office", "offices", "privacy", "policy",
                  "terms", "cookie", "cookies", "rights", "reserved", "sitemap", "login", "accessibility", "disclaimer",
                  # a card's button ("Email Tim", "Call Jane", "Connect With Sam"): never a name (M-PR95 benchmark)
                  "email", "e-mail", "call", "message", "connect", "linkedin", "profile", "vcard", "schedule"}
BIO = re.compile(r"\b(is|was|has|have|joined|serves|served|leads|led|oversees|brings)\b", re.I)    # a sentence, not a title
ROLE_NOT_TOP = re.compile(r"(\b(vice|svp|evp|avp|assistant|associate|manager|regional|district|director of|head of|"
                          r"product|project|leasing|marketing|sales|intern|staff|representative|advisor|adviser|"
                          r"former|retired|emeritus|past|ex|to the|for the|"
                          r"principal (?:engineer|architect|consultant|designer|scientist|analyst|planner|investigator))\b"
                          r"|\bv\.?\s?p\b|['’]s\b)", re.I)     # a role that only mentions a top title ("Chief of Staff to the CEO")


def _text(page):
    page = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", page)
    page = re.sub(r"(?i)<br\s*/?>|</(p|div|h\d|li|span|td|a|strong|b|em)>", "\n", page)
    page = html.unescape(re.sub(r"<[^>]+>", " ", page))
    return [" ".join(x.split()) for x in page.split("\n") if x.strip()]


def _links(page, base):
    host = re.sub(r"^www\.", "", urllib.parse.urlsplit(base).netloc.lower())
    out = []
    for href, label in re.findall(r'(?is)<a[^>]+href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', page):
        url = urllib.parse.urljoin(base, href.strip())
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("http", "https") or re.sub(r"^www\.", "", u.netloc.lower()) != host:
            continue
        label = " ".join(re.sub(r"<[^>]+>", " ", label).split())
        if SKIP_PAGES.search(u.path):
            continue
        if PAGE_WORDS.search(u.path) or PAGE_WORDS.search(label):
            score = (0 if re.search(r"leader|team|executive|principal|people|officer|management|board", u.path + " " + label, re.I)
                     else 1, u.path.count("/"), len(u.path))       # leaders first, then the shallowest pages
            url = urllib.parse.urlunsplit((u.scheme, urllib.parse.urlsplit(base).netloc, u.path, "", ""))   # one form per page
            out.append((score, url.rstrip("/")))
    seen, ordered = set(), []
    for _, url in sorted(out):
        if url not in seen and url.rstrip("/") != base.rstrip("/"):
            seen.add(url)
            ordered.append(url)
    return ordered


def _is_name(s):
    m = NAME_RE.match(s.strip())
    if not m or len(s) > 40:
        return None
    if {w.lower().strip(".,") for w in s.split()} & NOT_NAME_WORDS:
        return None
    return m.group(1)


def read_people(lines):
    """(name, title) pairs from a page's text lines: 'Jane Roe, President', 'Jane Roe - CEO', or a name line followed
    (or preceded) by a title line. Only top titles; vice presidents, regional and property managers are skipped."""
    out, stacked = [], []
    # a quote's attribution line ("– Jane Roe, President", "— Jane Roe | CEO"): drop the leading dash or quote mark
    lines = [re.sub(r"^[\s\-–—~\"“”'‘’]+(?=[A-Z])", "", ln) for ln in lines]
    lines = _join_split_names(lines)
    for i, ln in enumerate(lines):
        if not TITLE.search(ln) or len(ln) > 80 or BIO.search(ln):
            continue
        m = re.match(r"^(.{3,40}?)\s*(?:,|\s[-–—|]\s)\s*(.+)$", ln)
        if m and _is_name(m.group(1)) and TITLE.search(m.group(2)):
            out.append((i, _is_name(m.group(1)), m.group(2).strip()))
        else:
            stacked.append(i)
    # Name and title on separate lines: one page uses one layout (name above its title, or below it). A run of cards (name,
    # title, name, title...) that starts with a name and ends with a title is name-first; title first and name last is
    # title-first; a run that starts and ends alike (a heading that reads like a name above a title-first page) says nothing.
    # The runs' pairs vote; with no deciding run, the older count of names above and below the top titles decides.
    # Counting alone ties on a plain name-first page (the next card's name sits under every title) and lost whole pages.
    step = _layout(lines, {i for i, _, _ in out}, stacked)
    for i in (stacked if step else ()):
        j = i + step
        if 0 <= j < len(lines) and _is_name(lines[j]):
            k = i                                   # a title split over two lines ("President &" / "Chief Operating Officer")
            title = lines[i].strip()
            if step == -1:
                while k + 1 < len(lines) and _role_line(lines[k + 1]) and TITLE_JOIN.search(title):
                    k += 1; title += " " + lines[k].strip()
            out.append((i, _is_name(lines[j]), title))
    for i, j, title in _split_titles(lines, step):
        if not any(o[0] == i for o in out):
            out.append((i, _is_name(lines[j]), title))
    out = [(n, t) for _, n, t in sorted(out) if not NOT_TOP.search(t)]     # page order
    seen, uniq = set(), []
    for n, t in out:
        if n.lower() not in seen:
            seen.add(n.lower())
            uniq.append((n, t))
    return uniq


def _name_word(ln):
    """One capitalised word that can be part of a name ("Alan"), never a role or a heading word."""
    w = ln.strip()
    return (bool(re.fullmatch(_WORD, w)) and w.lower() not in NOT_NAME_WORDS and not ROLE_WORDS.search(w)
            and not TITLE.search(w) and not HEADING.search(w))


def _join_split_names(lines):
    """A card that prints the first and the last name on lines of their own ("Alan" / "Abel" / "CEO", M-PR95
    benchmark) reads as one name line: two one-word name lines are joined when a role line follows them."""
    out, i = [], 0
    while i < len(lines):
        if (i + 2 < len(lines) and _name_word(lines[i]) and _name_word(lines[i + 1]) and _role_line(lines[i + 2])
                and _is_name(lines[i].strip() + " " + lines[i + 1].strip())):
            out.append(lines[i].strip() + " " + lines[i + 1].strip())
            i += 2
            continue
        out.append(lines[i])
        i += 1
    return out


ROLE_WORDS = re.compile(r"\b(officer|director|vice president|vp|evp|svp|avp|manager|head|counsel|chief|partner|principal|"
                        r"president|founder|co-?founder|owner|chairman|chairwoman|chair|ceo|cfo|coo|cmo|cto|cio|treasurer|"
                        r"secretary|controller|superintendent|estimator|executive|broker|agent|associate|analyst|coordinator|"
                        r"administrator|accountant|engineer|specialist|supervisor|lead)\b", re.I)


HEADING = re.compile(r"\b(team|leadership|board|our|meet|executives|officers|directors|partners|principals|staff|people|"
                     r"management team|who we are)\b", re.I)
TITLE_JOIN = re.compile(r"(?:&|\band|,|/)\s*$", re.I)       # a title line that goes on on the next line


def _role_line(ln):
    """A line that reads as a job title (any level), so a card run can be followed past a vice president or a manager. A
    heading ("Executive Team", "Board of Directors") is not one unless it holds a top title ("Chairman of the Board")."""
    if len(ln) > 80 or not ROLE_WORDS.search(ln) or BIO.search(ln) or _is_name(ln):
        return False
    return bool(TITLE.search(ln)) or not HEADING.search(ln)


def _layout(lines, inline, stacked):
    """-1 when names sit above their titles on this page, 1 when below, 0 when the page does not say."""
    kinds = []                                     # one entry per line: "N" name, "T" title, None anything else
    for i, ln in enumerate(lines):
        kinds.append(None if i in inline else ("N" if _is_name(ln) else ("T" if _role_line(ln) else None)))
    votes, run = {-1: 0, 1: 0}, []
    def close(run):
        groups = [k for n, k in enumerate(run) if n == 0 or k != run[n - 1] or k == "N"]   # a multi-line title is one
        if len(groups) >= 2 and "N" in groups and "T" in groups and groups[0] != groups[-1]:
            votes[-1 if groups[0] == "N" else 1] += groups.count("N")
    for n, k in enumerate(kinds):
        if k is None or (k == "N" and run and run[-1] == "N"):      # two names in a row: a heading, a new run starts
            close(run); run = [k] if k else []
        else:
            run.append(k)
    close(run)
    if votes[-1] != votes[1]:
        return -1 if votes[-1] > votes[1] else 1
    above = sum(1 for i in stacked if i > 0 and _is_name(lines[i - 1]))
    below = sum(1 for i in stacked if i + 1 < len(lines) and _is_name(lines[i + 1]))
    # an equal count says nothing (a heading that looks like a name sits above a title-first page's first title): skip
    return -1 if above > below else (1 if below > above else 0)


def _split_titles(lines, step):
    """A top title whose first line is not a top title on its own ("President &" / "Chief Operating Officer" reads as two
    lines; the second one is a title line too): (title line, name line, joined title) on a name-first page."""
    out = []
    if step != -1:
        return out
    for i in range(1, len(lines) - 1):
        if _is_name(lines[i - 1]) and _role_line(lines[i]) and not TITLE.search(lines[i]) and TITLE_JOIN.search(lines[i]):
            joined = lines[i].strip() + " " + lines[i + 1].strip()
            if _role_line(lines[i + 1]) and TITLE.search(joined):
                out.append((i, i - 1, joined))
    return out


REFUSED = (401, 403, 405, 406, 407, 429, 451, 503)     # the site said no (a bot wall, a rate limit), not "no such page"


def _fetch(http, url, refused=None):
    """(page text, address it ended at after redirects). ("", url) for a dead site, a timeout or a page that is not UTF-8.
    ``refused`` (a list), when given, gets the url when the site refused the read (REFUSED statuses): the browser never
    opens a page, or a site, that refused the plain reader."""
    try:
        r = http.request("GET", url, headers={"Accept": "text/html"}, timeout=30)
    except HTTPError as e:
        if refused is not None and int(e.status or 0) in REFUSED:
            refused.append(url)
        return "", url
    except (OSError, ValueError):
        return "", url
    if not isinstance(r, dict):
        return "", url
    return r.get("_text", ""), r.get("_url") or url


def _get(http, url):
    return _fetch(http, url)[0]


def _origin(url):
    u = urllib.parse.urlsplit(url)
    return f"{u.scheme or 'https'}://{u.netloc}"


GENERIC_TITLE = re.compile(r"^(home(\s*page)?|welcome|index|official (web)?site|about( us)?|our (team|company)|untitled|default)$", re.I)
PARKED_HOSTS = ("sedo.com", "afternic.com", "dan.com", "hugedomains.com", "godaddy.com", "parkingcrew.net", "bodis.com",
                "undeveloped.com", "squadhelp.com", "atom.com", "namecheap.com", "domainmarket.com", "brandbucket.com")
PARKED_PAGE = re.compile(r"(this domain (name )?(is|may be) for sale|buy this domain|domain (is )?for sale|"
                         r"parked (free|domain)|this domain has been registered|make an offer on this domain)", re.I)


def site_name(page, host=""):
    """The site's own name, trusted only when the site's address carries it: og:site_name, else a part of the <title>, kept
    only if one of its distinctive words (no filler, suffix or industry words) is in the host name ("Home | The Founders
    Group" on thefoundersgroup.com -> "The Founders Group"; a tagline or "Our Story" -> ""). Without a host, "" always."""
    m = (re.search(r'(?is)<meta[^>]+property=["\']og:site_name["\'][^>]+content=["\']([^"\']{2,80})', page)
         or re.search(r'(?is)<meta[^>]+content=["\']([^"\']{2,80})["\'][^>]+property=["\']og:site_name', page))
    parts = [html.unescape(m.group(1)).strip()] if m else []
    if not parts:
        t = re.search(r"(?is)<title[^>]*>(.*?)</title>", page)
        parts = [p.strip() for p in re.split(r"\s+[|\-–—:]\s+", html.unescape(t.group(1)).strip())] if t else []
    for p in parts:
        if p and not GENERIC_TITLE.match(p) and len(p) <= 80 and _in_host(p, host):
            return re.sub(r"(?i)^(welcome to|about)\s+", "", p).strip()
    return ""


def _host_tokens(host):
    """The host's name parts, split on dots and hyphens, without www and the top-level part ("live-rangewater.co.uk" ->
    ["live", "rangewater", "co"])."""
    parts = [t for t in re.split(r"[.\-]+", re.sub(r"^www\.", "", (host or "").lower())) if t]
    return parts[:-1] if len(parts) > 1 else parts


HOST_AFFIXES = {"the", "live", "get", "go", "my", "try", "join", "visit", "meet", "hq", "usa", "us", "online", "web", "inc",
                "llc", "co", "corp", "ltd", "lp"}


def _splits_into(token, vocab, distinct):
    """Can the host part be cut, end to end, into words of vocab, with at least one of them a distinctive name word?
    ("thefoundersgroup" -> the + founders + group)."""
    reach = {0: False}                       # position -> a distinctive word was used on the way there
    for i in range(len(token)):
        if i not in reach:
            continue
        for j in range(i + 2, len(token) + 1):
            w = token[i:j]
            if w in vocab:
                reach[j] = reach.get(j, False) or reach[i] or w in distinct
    return reach.get(len(token), False)


def _in_host(name, host):
    """True when the host carries the name: a distinctive word is a whole host part (oak-hill.com), or a part cuts fully,
    end to end, into the name's words and filler (thefoundersgroup.com = the + founders + group, liverangewater.com =
    live + rangewater). A word that only opens or sits inside a part never counts: "New Beginnings" is not newtownhomes.com,
    "Oak Hill" is not soakhills.com, "Park Homes" is not parkinglots.com. A name made only of filler words ("Living Homes")
    counts when the whole name, run together, is the host's name (livinghomes.com, living-homes.com)."""
    tokens = _host_tokens(host)
    if not tokens:
        return False
    words = _distinct(name)
    if not words:
        whole = _compact_name(name)
        return len(whole) >= 4 and (whole in tokens or whole == "".join(tokens))
    vocab = set(re.findall(r"[a-z0-9]+", name.lower())) | GENERIC_FIRM_WORDS | STOP_WORDS | HOST_AFFIXES
    for t in tokens:
        if t in words or _splits_into(t, vocab, words):
            return True
    return False


def _parked(final, page):
    host = _host(final)
    return any(host == h or host.endswith("." + h) for h in PARKED_HOSTS) or bool(PARKED_PAGE.search(page[:20000]))


def _host(url):
    return re.sub(r"^www\.", "", urllib.parse.urlsplit(url).netloc.lower())


def _robots(http, base):
    """The site's robots rules. No robots file (a 404 or other 4xx) allows all; a refused (401/403), failing (5xx) or
    unreachable one disallows all, as the robots standard and Python's own parser do."""
    rp = urllib.robotparser.RobotFileParser()
    try:
        r = http.request("GET", base + "/robots.txt", headers={"Accept": "text/plain"}, timeout=30)
        text = r.get("_text", "") if isinstance(r, dict) else ""
    except HTTPError as e:
        if e.status in (401, 403) or not (400 <= int(e.status or 0) < 500):
            rp.disallow_all = True
        text = ""
    except (OSError, ValueError):
        rp.disallow_all = True
        text = ""
    rp.parse(text.splitlines())
    return rp


def profile_role(title, content):
    """The person's own role from a LinkedIn search result: the middle of "Name - Role - Company | LinkedIn", the part before
    " at " in "Name - Role at Company", or the "Role at Company" that opens the snippet. Never the rest of the snippet (a
    company blurb saying "our founder" says nothing about this person). Empty when the result shows no role."""
    m = re.match(r"\s*(?:Experience:\s*)?([^·|\n]{2,80}?\s+(?:at|@)\s+[^·|\n]{2,60}?)\s*(?:·|\||\.\s|\.?$)", content or "")
    from_snippet = m.group(1).strip() if m and TITLE.search(m.group(1)) else ""
    t = re.sub(r"\s*[|\-–—]\s*LinkedIn.*$", "", title or "", flags=re.I)
    parts = [x.strip() for x in re.split(r"\s+[-–—|]\s+", t) if x.strip()]
    if len(parts) >= 3:                    # keep the company, so role_at_firm can check it is this firm
        role = parts[1] if re.search(r"\s(?:at|@)\s", parts[1]) else f"{parts[1]} at {parts[2]}"
    else:
        role = parts[1] if len(parts) == 2 and TITLE.search(parts[1]) else ""
    if not role or "..." in role or "…" in role:          # a cut title ("Founder at The ..."): the snippet has it whole
        role = from_snippet or role.replace("...", "").replace("…", "").strip()
    return role


def top_role(role):
    return bool(role) and bool(TITLE.search(role)) and not ROLE_NOT_TOP.search(role)


GENERIC_FIRM_WORDS = {"the", "a", "and", "of", "group", "company", "companies", "co", "management", "llc", "inc", "corp",
                      "corporation", "properties", "property", "real", "estate", "partners", "holdings", "services", "lp", "ltd"}


STOP_WORDS = {"to", "for", "our", "your", "we", "us", "welcome", "story", "at", "in", "on", "with", "by", "an", "is", "are",
              "from", "life", "living", "home", "homes", "building", "build", "communities", "community", "residential",
              "official", "site", "page", "about", "news", "people", "team", "leadership", "contact"}


def _distinct(x):
    """The words of a name that can tell one firm from another (no firm suffixes, filler or industry words)."""
    return {w for w in re.findall(r"[a-z0-9]+", (x or "").lower()) if w not in GENERIC_FIRM_WORDS and w not in STOP_WORDS and len(w) > 1}


FIRM_SUFFIXES = {"the", "llc", "inc", "corp", "corporation", "co", "company", "ltd", "lp", "llp", "pllc", "pc"}


def _compact_name(x):
    """The name run together without "the" and legal suffixes: "Living Homes, LLC" -> "livinghomes"."""
    return "".join(w for w in re.findall(r"[a-z0-9]+", (x or "").lower()) if w not in FIRM_SUFFIXES)


LEGAL_LETTER = {"inc": "I", "co": "C", "corp": "C", "company": "C", "corporation": "C", "llc": "LLC"}


def _acronym_of(org, firm_name):
    """"PSI Inc." for Plumbing Services (Inc.): the organisation is only an all-capitals word made of the firm's initials,
    plus legal endings. Three initials or more match as they are; two need the letter of a legal ending that is written
    out ("PSI Inc.": P, S + the I of Inc.), since two letters alone match unrelated firms ("AB InBev" is not Acme Builders)."""
    initials = "".join(w[0] for w in re.findall(r"[A-Za-z0-9]+", firm_name or "") if w.lower() not in FIRM_SUFFIXES).upper()
    words = re.findall(r"[A-Za-z]+", org or "")
    caps = [w for w in words if w.lower() not in LEGAL_LETTER]
    legal = {LEGAL_LETTER[w.lower()] for w in words if w.lower() in LEGAL_LETTER}
    if len(caps) != 1 or not re.fullmatch(r"[A-Z]{2,6}", caps[0]) or len(initials) < 2:
        return False
    w = caps[0]
    if len(initials) >= 3 and w in {initials} | {initials + x for x in legal}:
        return True
    return any(w == initials + x for x in legal)


def same_firm_name(org, firm_name):
    """Does the organisation in a role name this firm? By a shared distinctive word; for a firm whose name is only filler
    words ("Living Homes LLC"), by the whole name (legal suffixes aside), since a single filler word proves nothing."""
    mine = _distinct(firm_name)
    if _acronym_of(org, firm_name):
        return True
    if mine:
        return bool(_distinct(org) & mine)
    whole = _compact_name(firm_name)
    return bool(whole) and _compact_name(org) == whole


SECOND_ROLE = re.compile(r"(?:shareholder|stockholder|board member|member|co-?owner|investor|trustee|director)s?\.?", re.I)   # the whole rest


def role_at_firm(role, firm_name):
    """(role without its organisation, ok). A role that names an organisation ("COO at X", "President, X") counts only when
    X shares a distinctive word with the firm: a team page also lists people whose own role is at another company."""
    m = (re.match(r"^(.*?)(?:\s+(?:at|@)\s+|,\s+(?=[A-Z0-9]))(.+)$", role)
         or re.match(r"^(.*?\b(?:ceo|president|founder|owner|principal|chairman|chair|partner|coo|cfo))\s+of\s+(.+)$", role, re.I))
    if not m or not TITLE.search(m.group(1)) or (TITLE.search(m.group(2)) or SECOND_ROLE.fullmatch(m.group(2).strip())) and not re.search(r"\s(?:at|@)\s", role):
        return role, True                    # no organisation in it ("CEO, President" is two titles, not a company)
    return m.group(1).strip(), same_firm_name(m.group(2), firm_name)


RETIRED = re.compile(r"\b(retired|former|formerly|emeritus)\b|\bex-", re.I)
# any word that says what someone does: a part of a LinkedIn result holding one is a role, never silence
ROLE_WORD = re.compile(r"\b(manager|engineer|broker|agent|estimator|superintendent|developer|accountant|analyst|consultant|"
                       r"specialist|coordinator|officer|director|partner|executive|lead|leader|attorney|counsel|lawyer|"
                       r"realtor|architect|designer|technician|administrator|supervisor|foreman|operator|investor|advisor|"
                       r"adviser|associate|assistant|intern|recruiter|clerk|member|board|team|head|chief|vp|svp|evp|cpa|"
                       r"sales|leasing|marketing|operations|finance|controller|treasurer|secretary|trustee|student|"
                       r"self-employed|freelance|entrepreneur|builder|contractor|electrician|plumber|installer|teacher)\b",
                       re.I)
CREDENTIAL = re.compile(r"^(?:mba|pmp|cpa|ccim|sior|cpm|phd|ph\.d\.|jd|pe|esq\.?|jr\.?|sr\.?|ii|iii|iv|leed ap|cfa|cfp)$", re.I)
LEGAL_WORDS = (FIRM_SUFFIXES - {"the"}) | {"l", "c"}      # "L.L.C." splits into l, l, c
# parts of a LinkedIn snippet that say nothing about a role; everything else in it must be this firm's name. Each cut-out
# is checked on its own before it is dropped (_neutral): a role, another label or a separator inside one keeps it in.
NEUTRAL = re.compile(r"(?:Location|Education)\s*:\s*(?:\b(?:St|Ft|Mt)\.\s|[^·\n.])+"
                     r"|\d[\d,.]*[KkMm]?\+?\s+(?:connections|followers)(?:\s+on\s+LinkedIn)?"
                     r"|View\s[^·\n]{0,120}?profile on LinkedIn(?:,[^.·\n]*)?"
                     r"|\b[A-Z][a-z]{2} \d{1,2}, \d{4}\b", re.I)
_CRED = r"(?:MBA|PMP|CPA|CCIM|SIOR|CPM|PhD|Ph\.D\.|JD|PE|Esq\.?|Jr\.?|Sr\.?|II|III|IV|CFA|CFP)"
VIEW_LINE = re.compile(r"View\s+(?P<who>[A-Z][\w.'’-]*(?:\s+[A-Z][\w.'’-]*){0,4}(?:,\s*" + _CRED + r")*)['’]s?\s+profile on "
                       r"LinkedIn(?:,\s+(?:a|the)\s+(?:world['’]s\s+largest\s+)?professional\s+community"
                       r"(?:\s+of\s+[\d.,]+\s*(?:billion|million)?\s*members)?)?\.?$")
STUFFED = re.compile(r"[|;!…]|\s[-–—]\s|\.\.\.|:\s*$|\b[A-Z][a-z]+(?:\s+[a-z]+)?\s*:", re.I)


def _neutral(part):
    """Is this cut-out of a snippet really free of any role? (code review round five on leadforge #20)"""
    p = part.strip()
    if p.lower().startswith("view"):                          # LinkedIn's fixed line, with only a name in it
        m = VIEW_LINE.match(p)
        return bool(m) and not (ROLE_WORD.search(m["who"]) or TITLE.search(m["who"]) or RETIRED.search(m["who"]) or
                                set(re.findall(r"[a-z0-9]+", m["who"].lower())) & (LEGAL_WORDS - {"l", "c"}))
    p = re.sub(r"(?i)\bdistrict of columbia\b", "DC", p)   # a place, though "district" and "of" are role-ish words
    if ROLE_WORD.search(p) or TITLE.search(p) or ROLE_NOT_TOP.search(p) or RETIRED.search(p) or "@" in p:
        return False
    label, _, value = p.partition(":")
    if not value:                                            # a count or a date
        return True
    if STUFFED.search(value):                                # a second "Label:", or a separator a role could hide behind
        return False
    words = re.findall(r"[a-z0-9]+", value.lower())
    if len(words) > (6 if label.strip().lower() == "location" else 10) or set(words) & LEGAL_WORDS:
        return False                                         # longer than a place or a school, or a company's legal ending
    if label.strip().lower() == "location":
        return not re.search(r"\b(?:at|of)\b", value, re.I)
    # Education: "University of Texas at Austin" is a school's name; "at"/"of" after a comma, or a verb, is not
    return not (re.search(r",[^,]*\b(?:at|of)\b", value, re.I) or
                re.search(r"\b(?:works?|working|worked|employed|joined|joining|now|currently|serves?|serving|owns?|runs?|"
                          r"running|founded|started|leads?|leading)\b", value, re.I))


def _shows_no_role(title, content, firms):
    """True only when a LinkedIn result says nothing about the person's role and names no other firm. An allow-list: after
    the name the headline holds only "--" or this firm's whole name (its own words and legal endings, nothing else), with
    only credentials after a comma; in the snippet, once the parts known to say nothing about a role are taken out (the
    Location and Education values, connection and follower counts, LinkedIn's "View ...'s profile" line, a post's date,
    the "Experience:" label), every piece left is "--" or this firm's whole name; nothing says retired, former or ex-.
    Anything else is a reading that does not support the page, never silence (four code-review rounds on leadforge #20)."""
    def firm_only(x):
        x = x.replace("...", "").replace("…", "").strip(" -–—,·.")
        if not x or x == "--":
            return True
        if ROLE_WORD.search(x) or TITLE.search(x) or ROLE_NOT_TOP.search(x) or re.search(r"\s(?:at|@)\s", " " + x + " "):
            return False
        # the whole part must be this firm's name: once the firm's own words, legal endings and "the" are taken out,
        # nothing may be left ("Example Builders HR", "Example Builders / Other Co", "Example Realty" all leave a word)
        words = re.findall(r"[a-z0-9]+", x.lower())
        for f in firms:
            mine = set(re.findall(r"[a-z0-9]+", (f or "").lower()))
            key = _distinct(f) or (mine - FIRM_SUFFIXES)        # a filler-only firm name: all of its words are the key
            if f and words and (set(words) & key if _distinct(f) else key <= set(words)) and \
                    all(w in mine or w in LEGAL_WORDS or w == "the" for w in words):
                return True
        return False
    text = (title or "") + " " + (content or "")
    if RETIRED.search(text):
        return False
    t = re.sub(r"\s*[|\-–—]\s*LinkedIn.*$", "", title or "", flags=re.I)
    parts = re.split(r"\s+[-–—|]\s+", t)
    name, rest = parts[0], parts[1:]
    if "," in name and not all(CREDENTIAL.match(y.strip()) for y in name.split(",")[1:] if y.strip()):
        return False                                     # "Name, Leasing Manager"
    if not all(firm_only(x) for x in rest):
        return False
    c = NEUTRAL.sub(lambda m: " · " if _neutral(m.group(0)) else m.group(0), content or "")
    c = re.sub(r"\bExperience\s*:\s*", " · ", c, flags=re.I)
    return all(firm_only(piece) for piece in re.split(r"\s*·\s*|\n|\|\s|(?<=[a-z0-9)])\.(?:\s+|$)", c))


def profile_check(name, firm_name, http=None, budget=None, also=()):
    """One SearXNG search for this person's public LinkedIn profile -> (status, link, role, text). status is "confirmed" (the
    result names the person AND the person's own role there, profile_role, is a top title at this firm with no lower word in
    it), "contradicted" (their profile shows another role, a role at another firm, or says retired or former), "silent"
    (the result names the person but shows no role and no other firm: _shows_no_role), "none" (the search answered and no
    result is this person's profile) or "failed" (no results at all while engines failed). The page's
    name-title pairing is a layout guess; this is the independent check that drops a mispaired vice president or manager."""
    if budget:
        budget.spend(searxng.NAME, 1, "profile " + name)
    last = name.split()[-1].lower()
    r = searxng.search(f'"{name}" {firm_name} linkedin', http) or {}
    for it in r.get("results", []):
        link = re.sub(r"^https?://([a-z]{2,3}\.)?linkedin\.com", "https://www.linkedin.com", (it.get("url") or "").split("?")[0].rstrip("/"))
        if "linkedin.com/in/" not in link or last not in (it.get("title") or "").lower():
            continue
        found_role = profile_role(it.get("title"), it.get("content"))
        role, same_firm = role_at_firm(found_role, firm_name)
        for other in also:                       # the firm's other name (the parent company its site moved to)
            if not same_firm:
                role, same_firm = role_at_firm(found_role, other)
        text = (it.get("title") or "") + " | " + (it.get("content") or "")
        if top_role(role) and same_firm:
            return "confirmed", link, role, text
        if _shows_no_role(it.get("title"), it.get("content"), (firm_name,) + tuple(also)):
            # the result shows no role at all ("Name - Acme Homes", "Name - --", "Experience: Acme Homes"): it neither
            # confirms nor contradicts the page (M-PR95 benchmark: most such leaders were right)
            return "silent", link, "", text
        return "contradicted", "", "", text      # this person's profile shows another role, another firm, or retired
    # nothing came back and engines failed: nothing was checked. Some engines failing alongside an answer is "none": on
    # our SearXNG brave, google and qwant are listed unresponsive on every query (18 Dec 2026), so that is the normal case
    if not r.get("results") and r.get("unresponsive_engines"):
        return "failed", "", "", ""
    return "none", "", "", ""


# A third-party page (news, a press release, a business directory) that says "Name, CEO of Firm" or "Firm CEO Name" in one
# phrase: the "press" tier's second confirmation for a leader whose LinkedIn result disagrees with the firm's own page.
# Never LinkedIn (that check already spoke), the firm's own site (not independent) or a social account the firm posts to.
PRESS_SKIP_HOSTS = ("linkedin.com", "facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com", "tiktok.com")
# the top titles without the outer group; "co-founder" is "co_founder" once normalised
_PRESS_TITLE = TITLE.pattern[len(r"\b("):-len(r")\b")].replace("co-?founder", "co_?founder")
PRESS_TITLE = rf"(?:{_PRESS_TITLE})(?: (?:and|&) (?:{_PRESS_TITLE}))?"
PRESS_JOIN = r"(?:(?:is |was |has been )?(?:named |appointed |promoted to )|is |serves as )?(?:the |our |its )?(?:new )?"
PRESS_BEFORE = re.compile(r"\b(former|formerly|retired|ex|late|previously|then|onetime|one time|past|founding|interim|acting|"
                          r"division|regional)\W*$")
# An allow-list, not a list of firm words (review on leadforge #22: any firm word missing from such a list got through):
# right after the firm's name only a break (punctuation, "~") or one of these plain words may stand, so "CEO of Acme
# Realty", "Acme Texas" or "Acme's Texas division" never confirm Acme Property Management. A legal ending ("Inc.") may follow
# the full name only. Before "<firm> CEO <name>" only a break or one of PRESS_LEFT may stand ("Pacific Acme CEO" is not Acme).
PRESS_RIGHT = ("and", "said", "says", "who", "which", "where", "since", "in", "based", "headquartered", "has", "had", "is",
               "will", "to", "on", "at", "for", "with", "as", "a", "an", "the", "its", "his", "her", "their", "today")
PRESS_PRONOUNS = ("she", "he", "they", "we", "it", "her", "his", "mr", "ms", "mrs", "dr")
PRESS_LEGAL = ("inc", "incorporated", "llc", "corp", "corporation", "co", "company", "ltd", "lp", "llp", "pllc", "pc")
PRESS_LEFT = ("the", "says", "said", "by", "with", "at", "from", "as", "for", "to", "of")
# a role with an end ("CEO of Acme until 2019", "Acme (2010-19)", "at the time", "stepped down in 2019") is a past role
PRESS_ENDED = re.compile(r"^ and (?:sons|daughters|brothers|co|company|associates|partners)\b"   # "Acme and Sons": another firm
                         r"|^(?: \S+){0,4}? (?:until|till|thru|through)\b|\b(?:19|20)\d\d (?:~ )?(?:[a-z_]+ (?:~ )?){0,4}(?:(?:19|20)\d\d|\d\d)\b|\b\d\d (?:~ )?\d\d\b"
                         r"|^(?: ~)? at the time\b|\b(?:stepped down|step down|retired|retiring|ret|resigned|departed|left the "
                         r"(?:company|firm)|left in|which (?:she|he|they) left|was succeeded|succeeded by|deceased|died|passed "
                         r"away|acquired by|(?:was|were) sold|sold to|in the (?:19|20)\d0s|successor|replacement|replaced|predecessor|retirement|will retire|to retire|stepping down|outgoing)\b")


def _press_norm(text):
    """Lower case words; a run of punctuation that breaks a phrase ("|", ",", ".", " - ") is one "~"; an apostrophe-s is
    " s"; a hyphen inside a word is a space: "Roe | Managing Partner, Acme's" -> "roe ~ managing partner ~ acme s"."""
    t = re.sub(r"(?<=\w)['’]s\b", " s", html.unescape(text or "").lower())   # "Acme's" -> "acme s"
    t = re.sub(r"(?<=\w)['’](?=\w)", "", t)                       # "O'Shea" -> "oshea": one word
    # "co-founder", "Mary-Jane", "Acme–Realty", "Acme/Beta" stay one word ("_"), so no part of one reads as a name or a firm
    t = re.sub(r"(?<=[a-z0-9])[-–—/](?=[a-z])", "_", t)
    t = re.sub(r"(?<=[a-z0-9])[-–—/](?=[0-9])", " ", t)         # "2010-19", "mid-2015": a year stays its own word
    t = re.sub(r"\b((?:[a-z]\.){2,})", lambda m: m.group(1).replace(".", ""), t)   # "L.L.C.", "P.C." -> "llc", "pc"
    t = re.sub(r"\b([a-z])\.(?=\s)", r"\1", t)                  # a middle initial ("Jane Q. Roe") is no break
    t = re.sub(r"[.,;:|!?()\[\]{}/·•–—\-\"“”]+", " ~ ", t)
    t = re.sub(r"[^a-z0-9_&~ ]+", " ", t)
    return re.sub(r"(?:~\s*)+", "~ ", " ".join(t.split())).strip()


def _press_words(firm_name):
    return [w for w in _press_norm(firm_name).replace("~", " ").split() if w not in FIRM_SUFFIXES]


def _press_firm(firm_name):
    """The firm as it is written in running text: its words up to the last distinctive one ("Acme Property Management" ->
    "acme"; "Property Bridges Group" -> "property bridges"); a firm named only with filler words keeps its whole name."""
    words = _press_words(firm_name)
    keep = [i for i, w in enumerate(words) if w in _distinct(firm_name)]
    if not keep:
        return " ".join(words)
    end = keep[-1] + 1
    while end < len(words) and words[end].isdigit():     # "Acme 3": the number is part of the name
        end += 1
    return " ".join(words[:end])


def _press_patterns(nm, firm_name):
    full, short = " ".join(_press_words(firm_name)), _press_firm(firm_name)
    left = rf"(?:^|~ |\b(?:{'|'.join(PRESS_LEFT)}) )"
    out = []
    for f, legal in ((full, True), (short, short == full)):
        if not f:
            continue
        fr = re.escape(f)
        words = PRESS_RIGHT + (PRESS_LEGAL if legal else ())
        # a break may close the full name; after the short name only when the text ends there or a plain word follows
        # ("Acme. She joined"), never "Acme, Inc.", "Acme - Texas" or "Acme (Texas)": those may be another entity
        brk = " ~" if legal else rf" ~(?=$| ~| (?:{'|'.join(map(re.escape, PRESS_RIGHT + PRESS_PRONOUNS))})\b)"
        right = rf"(?=$|{brk}| (?:{'|'.join(map(re.escape, words))})\b)"
        # "Acme Inc., CEO Jane Roe": a break only after a legal ending, never between the firm and the title (on a list
        # page that is the next person's entry: "... Acme Property Management, CEO Jane Roe of Beta Homes")
        tail = rf"(?: (?:~ )?(?:{'|'.join(PRESS_LEGAL)}))?" if legal else ""
        out += [re.compile(rf"\b{nm}(?: ~)? {PRESS_JOIN}{PRESS_TITLE}(?: ~)? (?:of |at |for |with )?"
                           rf"(?:the )?{fr}{right}"),
                re.compile(rf"{left}(?:the )?{fr}{tail}(?: s)? {PRESS_TITLE} {nm}\b")]
    return out


def press_check(name, firm_names, own_hosts=(), http=None, budget=None):
    """One SearXNG search for a third-party page naming this person with a top title AT this firm, in one phrase -> (url,
    phrase) or None. Accepted: "<name>[,] [is|named|serves as] [the] <top title>[,] [of|at|for] <firm>" and "<firm>['s]
    <top title> <name>". Nothing but those joining words stands between them (so "vice president", "regional president"
    or "former CEO" never match); the firm is written out in full or to its last distinctive word, and is closed on both
    sides by a break or a plain word (PRESS_RIGHT, PRESS_LEFT), so another firm sharing a word never matches; a role with
    an end date is past."""
    parts = [w for w in _press_norm(name).replace("~", " ").split() if len(w) > 1]
    if len(parts) < 2 or not any(firm_names):
        return None
    if budget:
        budget.spend(searxng.NAME, 1, "press " + name)
    nm = rf"{re.escape(parts[0])}(?: [a-z]+)? {re.escape(parts[-1])}"
    pats = [p for x in dict.fromkeys(f for f in firm_names if f) for p in _press_patterns(nm, x)]
    r = searxng.search(f'"{name}" "{firm_names[0]}"', http) or {}
    for it in r.get("results", []):
        url = it.get("url") or ""
        host = _host(url).lower()
        if not host or any(host == h or host.endswith("." + h) for h in PRESS_SKIP_HOSTS + tuple(own_hosts)):
            continue
        text = _press_norm((it.get("title") or "") + " . " + (it.get("content") or ""))
        for p in pats:
            for m in p.finditer(text):
                if not PRESS_BEFORE.search(text[:m.start()]) and not PRESS_ENDED.search(text[m.end():m.end() + 60]):
                    return url, text[max(0, m.start() - 40):m.end() + 40]
    return None


def linkedin_for(name, firm_name, http=None, budget=None, also=()):
    """(link, role, text) for a profile that confirms a top title at this firm, else ("", "", "")."""
    status, link, role, text = profile_check(name, firm_name, http, budget, also)
    return (link, role, text) if status == "confirmed" else ("", "", "")


def site_people(http, budget, domain, info=None, render=None):
    """(name, title, page url) for every decision-maker the firm's own pages print next to a top title, in page order; [] when the
    site is unreachable or its robots.txt says no. Page reads are charged to the teampage cap. ``info`` (a dict), when given,
    gets "moved_to" (the host a redirect ended on) and "site_name" (that site's own name) when the site moved. ``render``
    (a leadforge.render.Renderer), when given, reads the same site again after its JavaScript ran, only when the plain pages
    show no leader: the home page and up to MAX_PAGES team pages, robots rules obeyed, every page read charged."""
    base = "https://" + domain
    if budget:
        budget.spend(NAME, 1, "robots.txt " + domain)
    rp = _robots(http, base)
    if budget:
        budget.spend(NAME, 1, "home " + domain)
    if not rp.can_fetch("leadforge", base + "/"):
        return []
    refused = []
    home, final = _fetch(http, base, refused)
    if not home and not domain.startswith("www."):       # some sites answer only on www: read that host's robots first
        www = "https://www." + domain
        if budget:
            budget.spend(NAME, 1, "robots.txt www." + domain)
        rp = _robots(http, www)
        if not rp.can_fetch("leadforge", www + "/"):
            return []
        if budget:
            budget.spend(NAME, 1, "home www." + domain)
        home, final = _fetch(http, www, refused)
        base = www                                       # robots already read for this host
    if not home:
        return []
    if _origin(final).lower() != base.lower():         # another host, www. included: obey that host's own robots.txt
        if budget:
            budget.spend(NAME, 1, "robots.txt " + urllib.parse.urlsplit(final).netloc)
        rp = _robots(http, _origin(final))
        if not rp.can_fetch("leadforge", _origin(final) + "/"):
            return []
    if _host(final) != _host(base):                      # moved to another site (a parent company)
        if _parked(final, home):                         # a parked or for-sale domain is no site at all
            return []
        if info is not None:
            info.update(moved_to=_host(final), site_name=site_name(home, _host(final)))
    base = _origin(final)                                # links are kept and fetched on the host the visitor lands on
    pages = [(base, home)]
    for url in _links(home, base)[:MAX_PAGES]:
        if not rp.can_fetch("leadforge", url):
            continue
        if budget:
            budget.spend(NAME, 1, url)
        pages.append((url, _fetch(http, url, refused)[0]))
    found, where = _people_on(pages)
    # the browser only re-reads a site that let the plain reader in everywhere: one refused page (a bot wall, a rate limit)
    # and the site is left as it is, so the browser is never a way past a site's no
    if render is not None and not refused and not any(top_role(t) for _, t in found):
        rendered = _rendered_pages(render, rp, budget, base, [u for u, _ in pages[1:]])
        if rendered:
            found, where = _people_on(rendered)
    return [(n, t, where[n]) for n, t in found]


def _people_on(pages):
    found, where = [], {}
    for url, page in pages:
        for n, t in read_people(_text(page)):
            if n.lower() not in {x[0].lower() for x in found}:
                found.append((n, t))
                where[n] = url
    return found, where


def _rendered_pages(render, rp, budget, base, plain_links):
    """(url, html) for the home page and its team pages read in the browser: links from the drawn home page first, then the
    plain ones, on the same host, robots allowed, MAX_PAGES at most. A page that ends on another host is dropped. A browser
    that could not start reads nothing and is charged nothing."""
    if getattr(render, "broken", False):
        return []
    if budget:
        budget.spend(NAME, 1, "render " + base)
    home, final = render.render(base + "/")
    if not home or _host(final) != _host(base):
        return []
    pages, links = [(base, home)], []
    for url in _links(home, base) + plain_links:
        if url not in links:
            links.append(url)
    for url in links[:MAX_PAGES]:
        if not rp.can_fetch("leadforge", url):
            continue
        if getattr(render, "broken", False):
            break
        if budget:
            budget.spend(NAME, 1, "render " + url)
        page, landed = render.render(url)
        if page and _host(landed) == _host(base):
            pages.append((url, page))
    return pages


def people(firm_name, titles=None, http=None, budget=None, domain=""):
    """Decision-makers named on the firm's own site. Each goes out with a LinkedIn profile when one confirms the top title.
    One the profile search finds no profile for, or only a result showing no role, still goes out, as the "site" tier (M-PR96): the firm's own
    leadership page is the evidence, linkedin is empty and extra["tier"] is "site", after every profile-confirmed person.
    A profile that contradicts the page with another role or firm goes out only as the "press" tier: a third-party page names
    the person with a top title at this firm in one phrase (press_check), after the profile-confirmed people and before the
    site tier. A profile that says retired or former drops the person; so does a failed search, and so does a site that moved
    to a host whose own name could not be read."""
    if not domain:
        return []
    http = http or Transport()
    info = {}
    found = site_people(http, budget, domain, info, render=_render.renderer())
    # A site that moved to a parent company: its people are checked against the landed site's own specific name (and the
    # name we searched for), and go out under the landed name with the move in their evidence, so a hand check sees it.
    # No specific landed name: only the name we searched for counts, as for any site.
    landed = info.get("site_name") or ""
    firm_out = landed or firm_name
    moved = f"; site moved from {domain} to {info['moved_to']}" if info.get("moved_to") else ""
    where = {n: u for n, _, u in found}
    # a page title that names another organisation ("Managing Director, Trinity Capital" on an advisors page) is someone
    # else's role: skipped before a lookup is spent on it (M-PR95 benchmark: 5 of the site reader's 16 wrong people)
    found = [x for x in found if role_at_firm(x[1], firm_out)[1] or role_at_firm(x[1], firm_name)[1]]
    # the site tier rests on the page being the firm's own: a site that moved to a host whose own name we could not read
    # may be someone else's, so only a profile-confirmed person goes out from it
    own_site = bool(landed) or not info.get("moved_to")
    out, press, site = [], [], []
    own_hosts = tuple(h for h in {_host("https://" + domain).lower(), (info.get("moved_to") or "").lower()} if h)
    for n, t, _ in found[:MAX_PEOPLE]:
        status, link, role, snippet = profile_check(n, firm_out, http, budget, also=(firm_name,) if landed else ())
        # domain: the host the site lives on now, so the email is looked for (and checked) at the firm's current address
        if status == "confirmed":
            # the title that goes out is the one the person's own profile shows; the page's (a layout guess) is only evidence
            out.append(Person(name=n, firm=firm_out, domain=info.get("moved_to", ""), title=role, linkedin=link, source=NAME,
                              evidence=f"{n} - {role} - {firm_out} (profile; team page {where[n]} reads: {t}{moved}) | {snippet}"[:500]))
        elif status == "contradicted" and own_site and not RETIRED.search(snippet):
            # the profile disagrees with the page (another role or firm, often an old headline or a namesake): a third-party
            # page that names this person with the page's top title at this firm, in one phrase, settles it ("press" tier)
            page_role = role_at_firm(t, firm_out)[0] or role_at_firm(t, firm_name)[0] or t
            hit = top_role(page_role) and press_check(n, [firm_out] + ([firm_name] if landed else []), own_hosts, http, budget)
            if hit:
                press.append(Person(name=n, firm=firm_out, domain=info.get("moved_to", ""), title=page_role, linkedin="",
                                    source=NAME, extra={"tier": "press"},
                                    evidence=(f"{n} - {page_role} - {firm_out} (press: {hit[0]} reads: {hit[1]}; "
                                              f"team page {where[n]} reads: {t}{moved}; LinkedIn result disagrees)")[:500]))
        elif status in ("none", "silent") and own_site:
            # the title is the page's; a profile that shows no role is kept only as evidence (its link stays out of the
            # linkedin column: it confirms no title, and may be a namesake)
            page_role = role_at_firm(t, firm_out)[0] or role_at_firm(t, firm_name)[0] or t
            seen = f"LinkedIn result {link} shows no role" if status == "silent" else "no LinkedIn profile found"
            if top_role(page_role):
                site.append(Person(name=n, firm=firm_out, domain=info.get("moved_to", ""), title=page_role, linkedin="",
                                   source=NAME, extra={"tier": "site"},
                                   evidence=(f"{n} - {page_role} - {firm_out} (site only: {seen}; "
                                            f"team page {where[n]} reads: {t}{moved})" + (f" | {snippet}" if snippet else ""))[:500]))
    return out + press + site
