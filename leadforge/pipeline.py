"""The pipeline: firms -> people -> (optional) emails -> rows.

Safety rules (from the 10 Dec 2026 review):
  * the budget is strict: every service a run will use must have a cap in the profile, checked before any call;
  * every service is checked up front (exists, can do the job, key set), so a typo never costs credits;
  * one failed call is logged and skipped, never the whole run; rows are written as they are found.
"""
import csv
import json
import os
import re
import time

from .budget import Budget, CapReached
from .http import Transport, HTTPError
from .keys import MissingKey, env_name
from .ledger import is_multi, total_cap
from .models import Firm, as_dict
from .providers import ALL, hunter
from . import plugins

ACRONYMS = {"ceo", "coo", "cfo", "cio", "evp", "svp", "vp"}
SUFFIX_WORDS = {"jr", "sr", "ii", "iii", "iv", "md", "phd", "cpa", "mba", "esq", "pe", "cfa", "cpm", "ccim"}
COLS = ["name", "title", "firm", "domain", "state", "headcount", "linkedin", "email", "email_status", "email_verdict", "email_source",
        "confidence", "vet", "source", "evidence", "licence", "founded", "age_source", "age_kind", "owner_source"]
KEYS = {"hunter": ("HUNTER_API_KEY",), "serpapi": ("SERPAPI_API_KEY",), "searxng": ("SEARXNG_URL",), "teampage": ("SEARXNG_URL",), "licence_holder": ("SEARXNG_URL",), "smtpcheck": ("SMTPCHECK_SSH",), "patterns": ("SMTPCHECK_SSH",), "tavily": ("TAVILY_API_KEY",),
        "firecrawl": ("FIRECRAWL_API_KEY",), "snov": ("SNOV_CLIENT_ID", "SNOV_CLIENT_SECRET"), "skrapp": ("SKRAPP_API_KEY",),
        "tomba": ("TOMBA_API_KEY", "TOMBA_SECRET"), "icypeas": ("ICYPEAS_API_KEY",), "kickbox": ("KICKBOX_API_KEY",),
        "emailable": ("EMAILABLE_API_KEY",), "quickemailverification": ("QUICKEMAILVERIFICATION_API_KEY",),
        "prospeo": ("PROSPEO_API_KEY",), "getprospect": ("GETPROSPECT_API_KEY",),
        "datagma": ("DATAGMA_API_KEY",), "lusha": ("LUSHA_API_KEY",), "minelead": ("MINELEAD_API_KEY",),
        "exa": ("EXA_API_KEY",), "pdl": ("PDL_API_KEY",)}


# Services with no credit-limited API key of their own: a second account makes no sense for them.
NO_ACCOUNTS = {"searxng", "teampage", "licence_holder", "smtpcheck", "patterns"}


class ProfileError(Exception):
    pass


def live_caps(monthly_caps, env=None, say=None):
    """The monthly caps a run can use. A cap that is a list ("prospeo": [80, 80]) has one account per number; an account
    counts only once its key is set (PROSPEO_API_KEY_2, in the order of the list), so a cap set before the key arrives, or a
    second key missing from one machine, leaves the first account working alone. A list left with one account is that
    account's plain number, exactly as if the profile had never mentioned a second one."""
    env = os.environ if env is None else env
    out = {}
    for svc, cap in (monthly_caps or {}).items():
        if is_multi(cap):
            usable = 1
            while usable < len(cap) and KEYS.get(svc) and all((env.get(env_name(k, usable + 1)) or "").strip() for k in KEYS[svc]):
                usable += 1
            if usable < len(cap) and say:
                say(f"{svc}: {len(cap)} accounts in monthly_caps but only {usable} with a key set "
                    f"({', '.join(env_name(k, usable + 1) for k in KEYS[svc])} is missing): using {usable}")
            cap = cap[:usable]
            cap = cap[0] if len(cap) == 1 else cap
        out[svc] = cap
    return out


def _title(t):
    return " ".join(w.upper() if w.lower() in ACRONYMS else w.capitalize() if w.islower() else w for w in (t or "").split())


def split_name(name):
    """'Jane Doe, CPA' -> ('Jane', 'Doe'); 'John Smith Jr.' -> ('John', 'Smith'); 'Hon. Jon C. Porter' -> ('Jon', 'Porter'); blank or one word -> None."""
    words = [w for w in re.split(r"\s+", (name or "").split(",")[0].strip()) if w]
    # "Hon" without a dot is a given name (Hon Lam Chan), so only "Hon." or "Honorable" count as a title.
    while words and (words[0].lower().strip(".") in ("dr", "mr", "mrs", "ms", "mx", "miss", "prof", "honorable", "rev", "sir")
                     or words[0].lower() == "hon."):
        words.pop(0)
    while len(words) > 2 and words[-1].lower().strip(".") in SUFFIX_WORDS:
        words.pop()
    if len(words) < 2:
        return None
    return words[0], words[-1]


def _as_list(v):
    return [x for x in (v if isinstance(v, list) else [v]) if x]


def check_profile(profile, env_check=True):
    """Every service the profile will use must exist, do the job, have a cap, and (optionally) have its key.
    email_finder / email_verifier may be one service or a list tried in order (a chain)."""
    source = profile.get("firms_source", "hunter")
    problems = []
    uses = []
    if source == "hunter":
        uses.append(("hunter_discover", "hunter", "firms"))
    elif source == "records":
        rc = profile.get("records") or {}
        if not rc.get("data_dir"):
            problems.append("firms_source records needs records.data_dir (where `leadforge records download` saved the files)")
        if profile.get("cities"):
            problems.append("firms_source records reads whole states: use states, not cities")
        if not profile.get("states"):
            problems.append("firms_source records needs a non-empty states list (records are never searched nationwide by accident)")
        if rc.get("licence_first"):
            if not rc.get("licences"):
                problems.append("records.licence_first needs records.licences, e.g. [\"cslb\", \"tdlr\"]")
            if not rc.get("min_staff"):
                problems.append("records.licence_first needs records.min_staff: a size is required, an unsized firm is dropped")
            if rc.get("keep_unsized"):
                problems.append("records.licence_first drops firms with no size record: keep_unsized cannot be on")
        for k in ("naics", "years", "licences"):
            if k in rc and not isinstance(rc[k], list):
                problems.append(f"records.{k} must be a list, e.g. [\"{ {'naics': '531', 'years': '2024', 'licences': 'tdlr'}[k] }\"]")
        uses.append(("website", profile.get("website_service", "searxng"), "website"))
    else:
        problems.append(f"firms_source: '{source}' is not hunter or records")
    uses += [("people", s, "people") for s in (_as_list(profile.get("people_service", "tavily")) or ["tavily"])]
    uses += [("email_find", s, "email_find") for s in _as_list(profile.get("email_finder"))]
    uses += [("email_verify", s, "email_verify") for s in _as_list(profile.get("email_verifier"))]
    caps = profile.get("caps") or {}
    if profile.get("monthly_caps") and not profile.get("ledger_dir"):
        problems.append("monthly_caps needs ledger_dir (where the month's totals are kept)")
    if profile.get("monthly_share") and not profile.get("ledger_dir"):
        problems.append("monthly_share needs ledger_dir (where each campaign's part of the month is counted)")
    bad_lists = set()
    for svc, cap in (profile.get("monthly_caps") or {}).items():
        if isinstance(cap, list):
            if svc in NO_ACCOUNTS or svc not in KEYS:
                problems.append(f"monthly_caps.{svc}: a list of accounts is only for a service with its own API key")
                bad_lists.add(svc)
            if not cap or not all(isinstance(c, (int, float)) and not isinstance(c, bool) and c >= 0 for c in cap):
                problems.append(f"monthly_caps.{svc}: give one number of at least 0 per account, e.g. [80, 80]")
                bad_lists.add(svc)
    for month, rows in (profile.get("monthly_share") or {}).items():
        for svc in set().union(*[set(r) for r in rows.values()]) if rows else ():
            total = sum(float(r.get(svc, 0)) for r in rows.values())
            configured = (profile.get("monthly_caps") or {}).get(svc)
            if svc in bad_lists:
                continue
            cap = total_cap(configured)                  # all accounts of a service together; a plain number as it was
            if cap is not None and total > cap:
                shown = f"{cap:g} ({len(configured)} accounts)" if is_multi(configured) else cap
                problems.append(f"monthly_share {month}: '{svc}' shares add up to {total:g}, over its monthly cap {shown}")
    if profile.get("monthly_share"):
        import time
        try:
            share_for(profile, time.strftime("%Y-%m"))
        except ProfileError as e:
            problems.append(str(e))
    ww = profile.get("website_words")
    if ww is not None and not (isinstance(ww, list) and all(isinstance(w, str) and len(w.strip()) >= 3 for w in ww)):
        problems.append("website_words: a list of words of 3+ letters, e.g. [\"real estate\", \"apartments\"]")
    for c in profile.get("cities", []):
        if not (isinstance(c, list) and len(c) == 2):
            problems.append(f"cities: each entry is [\"TX\", \"Dallas\"], not {c!r}")
    if not isinstance(profile.get("states", []), list) or not (profile.get("states") or profile.get("cities")):
        problems.append("states or cities: give a non-empty list such as [\"TX\"] or [[\"TX\", \"Dallas\"]]")
    for step, svc, cap in uses:
        if svc not in ALL:
            problems.append(f"{step}: unknown service '{svc}'")
            continue
        if cap not in ALL[svc].CAPABILITIES:
            problems.append(f"{step}: '{svc}' cannot do {cap}")
        cap_key = "hunter_discover" if step == "hunter_discover" else svc
        own = () if getattr(ALL[svc], "OWN_CAP_NOT_NEEDED", False) else (cap_key,)     # a service that spends only others' units
        for key in own + tuple(getattr(ALL[svc], "ALSO_SPENDS", ())):
            if key not in caps:
                problems.append(f"{step}: no cap for '{key}' in caps")
            if profile.get("ledger_dir") and key not in (profile.get("monthly_caps") or {}):
                problems.append(f"{step}: no monthly cap for '{key}' in monthly_caps")
        if env_check:
            missing = [k for k in KEYS.get(svc, ()) if not os.environ.get(k, "").strip()]
            if missing:
                problems.append(f"{step}: key not set ({', '.join(missing)})")
    if problems:
        raise ProfileError("; ".join(problems))


def share_for(profile, month):
    """This campaign's part of the month from `monthly_share` {"YYYY-MM": {campaign: {service: units}}}, or None when the
    profile sets no split. A split that has no row for this month or this campaign is an error, never "unlimited"."""
    table = profile.get("monthly_share")
    if not table:
        return None
    if month not in table:
        raise ProfileError(f"monthly_share has no split for {month}: add one before spending this month")
    by = table[month]
    if profile.get("name") not in by:
        raise ProfileError(f"monthly_share {month} has no row for campaign '{profile.get('name')}' (give it {{}} to spend nothing)")
    return by[profile["name"]]


def _spread(firms, limit):
    """Take firms round-robin by state, so one big state cannot fill the whole run (10 Dec 2026: Texas took all 40)."""
    by, order = {}, []
    for f in firms:
        if f.state not in by:
            by[f.state] = []; order.append(f.state)
        by[f.state].append(f)
    out = []
    while len(out) < limit and any(by.values()):
        for st in order:
            if by[st] and len(out) < limit:
                out.append(by[st].pop(0))
    return out


def _email(row, nm, domain, finders, verifiers, capped, call):
    """Finder chain: try each finder in order; an address the verifiers call undeliverable sends the chain on to the
    next finder (10 Dec 2026: Skrapp's guesses failed 7 of 8 times). A capped service is skipped from then on.
    Verifier chain: the first verifier decides unless it says unknown, then the next one is asked."""
    row["email_status"] = "not_found"
    tried, errored = [], 0
    for fd in finders:
        if fd.NAME in capped:
            continue
        e = call(fd.find_email, nm[0], nm[1], domain, soft_cap=True)
        if e == "capped":
            capped.add(fd.NAME)
            continue
        if e is None:
            errored += 1
            continue
        if not e.email or e.email.lower() in tried:
            continue
        tried.append(e.email.lower())
        row["email"], row["email_status"], row["email_source"] = e.email, e.status, fd.NAME
        _verify(row, verifiers, capped, call)
        if row.get("email_verdict") != "undeliverable":
            return
    if not row.get("email"):
        if finders and all(fd.NAME in capped for fd in finders):
            row["email_status"] = "skipped (cap)"
        elif errored and errored == len([f for f in finders if f.NAME not in capped]):
            row["email_status"] = "error"
        return
    if len(tried) > 1:
        row["email_status"] = f"all {len(tried)} finds undeliverable"


def _verify(row, verifiers, capped, call):
    row["email_verdict"] = "unchecked"
    for vf in verifiers:
        if vf.NAME in capped:
            row["email_verdict"] = "skipped (cap)"
            continue
        v = call(vf.verify, row["email"], soft_cap=True)
        if v == "capped":
            capped.add(vf.NAME)
            row["email_verdict"] = "skipped (cap)"
            continue
        if not v:
            row["email_verdict"] = "error"
            continue
        row["email_verdict"] = v.verdict
        if v.verdict != "unknown":
            break


def run(profile, out_dir, http=None, log=print, env_check=True):
    plugins.load()                                   # first, so services an engine adds are known to the profile check
    check_profile(profile, env_check)
    os.makedirs(out_dir, exist_ok=True)
    old_seen = os.environ.get("LEADFORGE_SEEN_DB")
    if profile.get("seen_db"):
        os.environ["LEADFORGE_SEEN_DB"] = profile["seen_db"]       # this client's list, restored when the run ends
    try:
        return _run(profile, out_dir, http, log)
    finally:
        if old_seen is None:
            os.environ.pop("LEADFORGE_SEEN_DB", None)
        else:
            os.environ["LEADFORGE_SEEN_DB"] = old_seen


def _hunter_firms(profile, hooks, call, log):
    """Firms from Hunter Discover: one call per state (or city), deduped by domain, filtered, unseen."""
    firms = []
    city_states = {c[0] for c in profile.get("cities", [])}
    places = [(st, None) for st in profile.get("states", []) if st not in city_states] + [tuple(x) for x in profile.get("cities", [])]
    try:
        for st, city in places:
            got = call(hunter.discover, st, tuple(profile.get("headcounts", hunter.HEADCOUNTS[3:])), profile.get("industry"),
                       city=city, keywords=profile.get("keywords"))
            if got:
                log(f"{st} {city or ''}: {got[1]} firms, {len(got[0])} returned")
                firms += got[0]
    except CapReached:
        pass
    uniq, doms = [], set()
    for f in firms:                                  # a firm found by two searches is searched for people once
        if f.domain and f.domain not in doms:
            doms.add(f.domain); uniq.append(f)
    return [f for f in hooks["filter_firms"](uniq, profile) if not hooks["already_seen"](f)]


EXCLUDE_BEFORE_SEARCH = True       # a firm in exclude_companies costs no website search (callers that size a run by it can check this)


def _records_firms(profile, hooks, call, log, errors, funnel=None):
    """Firms from public records (biggest first, spread across states), each given a website by one search, kept only if
    the firm filter and the seen list let it through. Stops at max_firms or when the website service's cap is used.
    A firm the seen list or exclude_companies already names is skipped before its search is spent."""
    from . import records
    rc = profile["records"]
    stats = funnel if funnel is not None else {}
    try:
        built = records.build(rc["data_dir"], profile.get("states", []), rc.get("naics", []), rc.get("min_staff", 0),
                              rc.get("years", ["2024"]), rc.get("osha_year", "2024"), rc.get("licences", []),
                              rc.get("classification", "C-20"), rc.get("keep_unsized", False), rc.get("require_licence", False),
                              rc.get("max_staff", 0), licence_first=rc.get("licence_first", False),
                              licence_dir=rc.get("licence_dir"), trade_codes=tuple(rc.get("trade_codes") or records.TRADE_CODES),
                              entity_age=rc.get("entity_age", False), stats=stats)
    except (OSError, ValueError, KeyError) as e:
        msg = f"records: {str(e)[:160]}"
        log(msg); errors.append(msg)
        return []
    log(f"records: {len(built)} firms in {','.join(profile.get('states', [])) or 'all states'}")
    if rc.get("licence_first"):
        log("records funnel: " + json.dumps(stats, sort_keys=True))
    web = ALL[profile.get("website_service", "searxng")]
    web_kw = {"words": profile["website_words"]} if profile.get("website_words") else {}    # trade words, see searxng.website
    limit = profile.get("max_firms", 20)
    index = None
    if rc.get("overture"):                           # Overture listings give a website for about half the trades firms: no search for those
        from .records import overture
        index = overture.load_index(rc["data_dir"], profile.get("states") or None)
        if index is None:
            msg = "overture: no files (leadforge records refresh DATA_DIR --sources overture); every firm without a licence site is searched"
            log(msg); stats["overture_index"] = "missing"
        else:
            log(f"overture: {index.rows} listings, release {index.release}")
    picked, doms = [], set()
    for f in _spread(built, len(built)):
        if len(picked) >= limit:
            break
        if hooks["already_seen"](f) or (f.legal_name and hooks["already_seen"](Firm(f.legal_name, ""))):
            continue                                 # by name (trading and filed), before a search is spent
        if hooks["is_excluded"](f, profile):
            continue                                 # excluded companies (e.g. firms an earlier run searched) cost nothing either
        if not f.domain and index is not None:       # order: the licence's own email site, then Overture, then a search
            f.domain = overture.site_for(f, index, rc.get("overture_deny"))
            if f.domain:
                stats["website_from_overture"] = stats.get("website_from_overture", 0) + 1
        elif f.domain:
            stats["website_from_licence"] = stats.get("website_from_licence", 0) + 1
        if f.domain:                                 # a site from the licence list (records._files.site_from_email) or Overture: no search
            got = (f.domain, 2)
        else:
            try:
                got = call(web.website, f.name, f.city, f.state, **web_kw)
            except CapReached:
                break
        if not got or not got[0] or got[0] in doms:
            continue
        f.domain = got[0]
        if hooks["filter_firms"]([f], profile) and not hooks["already_seen"](f):
            doms.add(f.domain)
            picked.append(f)
    return picked


def _run(profile, out_dir, http, log):
    http = http or Transport()
    hooks = plugins.load()
    ledger = None
    if profile.get("ledger_dir"):
        from .ledger import Ledger
        ledger = Ledger(profile["ledger_dir"])
    budget = Budget(profile.get("caps"), log_path=os.path.join(out_dir, "spend.jsonl"), strict=True, ledger=ledger,
                    monthly_caps=live_caps(profile.get("monthly_caps"), say=log), who=profile.get("name", ""),
                    share=share_for(profile, ledger.month) if ledger else None)
    errors = []
    funnel = {}                                      # what each step kept, written to report.json for a human read

    def call(fn, *a, soft_cap=False, **kw):
        try:
            return fn(*a, http=http, budget=budget, **kw)
        except CapReached as e:
            log(str(e)); errors.append(str(e))
            if soft_cap:
                return "capped"
            raise
        except (HTTPError, MissingKey, OSError, ValueError, KeyError, AttributeError) as e:
            msg = f"{getattr(fn, '__module__', '')}.{getattr(fn, '__name__', '')}: {str(e)[:160]}"
            log(msg); errors.append(msg)
            return None

    if profile.get("firms_source", "hunter") == "records":
        firms = _records_firms(profile, hooks, call, log, errors, funnel)
        from . import records
        records.write_csv(firms, os.path.join(out_dir, "firms.csv"))     # the firms searched, for the human read
    else:
        firms = _hunter_firms(profile, hooks, call, log)
    firms = _spread(firms, profile.get("max_firms", 20))
    people_svcs = [ALL[s] for s in (_as_list(profile.get("people_service", "tavily")) or ["tavily"])]
    finders = [ALL[s] for s in _as_list(profile.get("email_finder"))]
    verifiers = [ALL[s] for s in _as_list(profile.get("email_verifier"))]
    path = os.path.join(out_dir, "candidates.csv")
    n = 0
    capped = set()
    searched = []                                    # firms people were looked up for (written to firms.csv for a Hunter run too)
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        try:
            for f in firms:
                # people chain: the next service is asked only when the one before found nobody who passes vetting
                # (e.g. ["searxng", "serpapi"]: the free search first, the paid one for the rest)
                if all(s.NAME in capped for s in people_svcs):
                    break
                searched.append(f)
                vetted = []
                for svc in people_svcs:
                    if svc.NAME in capped:
                        continue
                    kw = {"titles": profile["titles_query"]} if profile.get("titles_query") else {}
                    if getattr(svc, "NEEDS_DOMAIN", False):
                        kw["domain"] = f.domain
                    if getattr(svc, "NEEDS_CONTACT", False):
                        kw["contact"], kw["contact_role"] = f.contact, f.contact_role
                        if getattr(svc, "usable_contact", lambda *a: True)(f.contact, f.contact_role):
                            funnel["record_contacts_tried"] = funnel.get("record_contacts_tried", 0) + 1
                    cands = call(svc.people, f.name, soft_cap=True, **kw)
                    if cands == "capped":
                        capped.add(svc.NAME)
                        continue
                    if not cands:
                        continue
                    cands = [p for p in cands if not hooks["already_seen"](p)]     # drop seen people BEFORE the per-firm cap
                    vetted = hooks["vet_people"](cands, f, profile)
                    if vetted:
                        break
                for p in vetted:
                    p.domain = p.domain or f.domain   # a provider that found the firm's current site (it moved) says so
                    p.linkedin = re.sub(r"^https?://[a-z]{2,3}\.linkedin\.com", "https://www.linkedin.com", p.linkedin.rstrip("/"))
                    p.title = _title(p.title)
                    p.evidence = " ".join(p.evidence.split())[:400]
                    row = as_dict(p)
                    row["state"] = f.state
                    row["headcount"] = f.headcount        # Hunter band ("201-500|...") or what the record says ("250 active in plan (2024)")
                    # a site-tier person (no LinkedIn profile, the firm's own page is the evidence: M-PR96) stays marked "site"
                    # whatever confidence the vetting gave, so nobody takes the row for a LinkedIn-checked lead;
                    # a press-tier person (the LinkedIn result disagreed; a third-party page names the top title here) is "press"
                    tier = p.extra.get("tier")
                    row["confidence"] = tier if tier in ("site", "press") else p.extra.get("confidence", "check")
                    row["vet"] = p.extra.get("vet", "")
                    row["licence"], row["founded"], row["age_source"], row["age_kind"] = f.licence, f.founded, f.age_source, f.age_kind
                    row["owner_source"] = p.extra.get("owner_source", "")
                    if row["owner_source"]:
                        funnel["owners_confirmed"] = funnel.get("owners_confirmed", 0) + 1
                    nm = split_name(p.name)
                    if finders and nm:
                        _email(row, nm, p.domain, finders, verifiers, capped, call)
                    w.writerow(row)
                    fh.flush()
                    n += 1
        except CapReached:
            pass
    if profile.get("firms_source", "hunter") != "records":
        from . import records
        records.write_csv(searched, os.path.join(out_dir, "firms.csv"))   # so a later run can leave these firms out (runs.earlier_firms)
    report = {"at": time.strftime("%Y-%m-%d %H:%M"), "engine": hooks["engine"] or "basic", "firms": len(firms),
              "candidates": n, "errors": errors, "spend": budget.report(), "file": path, "records_funnel": funnel,
              "month": ledger.report() if ledger else None, "campaign": profile.get("name", "")}
    with open(os.path.join(out_dir, "report.json"), "w") as fh:
        json.dump(report, fh, indent=1)
    return report
