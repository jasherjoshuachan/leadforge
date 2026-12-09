"""Plug-in slots. leadforge runs on its own with the basic steps below. If a package named in
LEADFORGE_ENGINE (default: leadforge_engine) is importable, its functions replace the basic ones:

    filter_firms(firms, profile)        -> firms worth searching
    vet_people(people, firm, profile)   -> people who really hold a decision-maker role at that firm
    already_seen(person_or_firm)        -> True if this lead was contacted before (dedupe)
    rank_targets(results, profile)      -> ordered list of states/sources to spend on next

An engine may provide any subset; the rest fall back to the basics.
"""
import importlib
import os
import re

TITLE_WORDS = re.compile(r"\b(ceo|coo|cfo|president|founder|owner|principal|partner|managing director|chairman)\b", re.I)


def basic_filter_firms(firms, profile):
    skip = [w.lower() for w in profile.get("skip_words", [])]
    excl = [x.lower() for x in profile.get("exclude_companies", [])]
    return [f for f in firms if f.domain and not any(w in f.name.lower() for w in skip)
            and not any(x == f.name.lower() or x == f.domain.lower() or f.name.lower().startswith(x + " ") for x in excl)]


def basic_vet_people(people, firm, profile):
    """Deliberately simple: a decision-maker word and the firm's first word somewhere in the evidence.
    Expect false matches; a real engine should replace this."""
    key = (firm.name.split() or [""])[0].lower()
    out, seen = [], set()
    for p in people:
        if p.linkedin in seen:
            continue
        if TITLE_WORDS.search(p.evidence) and key in p.evidence.lower():
            seen.add(p.linkedin)
            out.append(p)
    return out[: profile.get("per_firm", 2)]


def basic_already_seen(_):
    return False


def load():
    explicit = "LEADFORGE_ENGINE" in os.environ
    name = os.environ.get("LEADFORGE_ENGINE", "leadforge_engine")
    hooks = {"filter_firms": basic_filter_firms, "vet_people": basic_vet_people, "already_seen": basic_already_seen,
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
    for k in ("filter_firms", "vet_people", "already_seen", "rank_targets"):
        if hasattr(mod, k):
            hooks[k] = getattr(mod, k)
    hooks["engine"] = name
    return hooks
