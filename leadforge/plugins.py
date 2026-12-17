"""Plug-in slots. leadforge runs on its own with the basic steps below. If a package named in
LEADFORGE_ENGINE (default: leadforge_engine) is importable, its functions replace the basic ones:

    filter_firms(firms, profile)        -> firms worth searching
    is_excluded(firm, profile)          -> True if the profile's exclude_companies names this firm (asked BEFORE a firm costs
                                           a website search; filter_firms should apply the same rule)
    vet_people(people, firm, profile)   -> people who really hold a decision-maker role at that firm
    already_seen(person_or_firm)        -> True if this lead was contacted before (dedupe)
    rank_targets(results, profile)      -> ordered list of states/sources to spend on next
    PROVIDERS (a tuple of modules)      -> extra services (NAME, CAPABILITIES, functions), added to providers.ALL

An engine may provide any subset; the rest fall back to the basics.
"""
import importlib
import os
import re

TITLE_WORDS = re.compile(r"\b(ceo|coo|cfo|president|founder|owner|principal|partner|managing director|chairman)\b", re.I)


def company_norm(s):
    """Lowercase, punctuation to spaces, common endings dropped: 'Example Holdings, Inc.' -> 'example holdings'."""
    s = re.sub(r"[^a-z0-9]+", " ", (s or "").lower())
    s = re.sub(r"\b(inc|incorporated|llc|ltd|limited|corp|corporation|co|company|lp|llp|plc)\b", " ", s)
    return " ".join(s.split())


def _excluded(f, excl):
    n = company_norm(f.name)
    return any(n == x or n.startswith(x + " ") or (f.domain or "").lower() == x for x in excl)


def basic_is_excluded(firm, profile):
    """The profile's exclude_companies, by the same rule basic_filter_firms uses. Needs no website, so it can run before a search."""
    return _excluded(firm, [company_norm(x) for x in profile.get("exclude_companies", []) if company_norm(x)])


def basic_filter_firms(firms, profile):
    skip = [w.lower() for w in profile.get("skip_words", [])]
    excl = [company_norm(x) for x in profile.get("exclude_companies", []) if company_norm(x)]
    out = []
    for f in firms:
        if not f.domain or any(w in f.name.lower() for w in skip):
            continue
        if _excluded(f, excl):
            continue
        out.append(f)
    return out


def basic_vet_people(people, firm, profile):
    """Deliberately simple: a decision-maker word and the firm's first word somewhere in the evidence.
    Expect false matches; a real engine should replace this."""
    key = (firm.name.split() or [""])[0].lower()
    out, seen = [], set()
    for p in people:
        who = p.linkedin or "name:" + p.name.lower()        # a site-tier person has no link (M-PR96): one per name
        if who in seen:
            continue
        if TITLE_WORDS.search(p.evidence) and key in p.evidence.lower():
            seen.add(who)
            out.append(p)
    return out[: profile.get("per_firm", 2)]


def basic_already_seen(_):
    return False


def load():
    explicit = "LEADFORGE_ENGINE" in os.environ
    name = os.environ.get("LEADFORGE_ENGINE", "leadforge_engine")
    hooks = {"filter_firms": basic_filter_firms, "is_excluded": basic_is_excluded, "vet_people": basic_vet_people, "already_seen": basic_already_seen,
             "rank_targets": None, "engine": None}
    if explicit and name in ("", "none", "basic"):
        return hooks
    try:
        mod = importlib.import_module(name)
    except ModuleNotFoundError as e:
        # only "the engine is not installed" falls back; a broken engine (or one asked for by name) is an error,
        # because falling back silently would also switch dedupe off
        if e.name != name or explicit:
            raise
        return hooks
    for k in ("filter_firms", "is_excluded", "vet_people", "already_seen", "rank_targets"):
        if hasattr(mod, k):
            hooks[k] = getattr(mod, k)
    from .providers import ALL                     # an engine may add services of its own (never replace a built-in one)
    for p in getattr(mod, "PROVIDERS", ()):
        ALL.setdefault(p.NAME, p)
    hooks["engine"] = name
    return hooks
