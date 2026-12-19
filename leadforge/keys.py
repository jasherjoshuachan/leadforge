"""Bring your own keys: every service reads its key from an environment variable.

    LEADFORGE env names                     service
    HUNTER_API_KEY                          Hunter (Discover, Domain Search, Finder, Verifier)
    SERPAPI_API_KEY                         SerpApi (Google search)
    SMTPCHECK_SSH                           user@host of your own smtpcheck server (leadforge/tools/smtpcheck.py)
    SEARXNG_URL                             your own SearXNG relay, e.g. http://127.0.0.1:8888 (no key)
    TAVILY_API_KEY                          Tavily (search)
    FIRECRAWL_API_KEY                       Firecrawl (page reading)
    SNOV_CLIENT_ID, SNOV_CLIENT_SECRET      Snov.io
    SKRAPP_API_KEY                          Skrapp
    TOMBA_API_KEY, TOMBA_SECRET             Tomba
    ICYPEAS_API_KEY                         Icypeas
    KICKBOX_API_KEY                         Kickbox
    EMAILABLE_API_KEY                       Emailable
    QUICKEMAILVERIFICATION_API_KEY          QuickEmailVerification
    PROSPEO_API_KEY                         Prospeo (Enrich Person)
    GETPROSPECT_API_KEY                     GetProspect (Email Finder)
    DATAGMA_API_KEY                         Datagma (Find Work Email)
    LUSHA_API_KEY                           Lusha (Contacts, API v3)
    MINELEAD_API_KEY                        Minelead (Email Finder)
    EXA_API_KEY                             Exa (people search)
    PDL_API_KEY                             People Data Labs (people search)

`leadforge providers` lists which ones are set. Load a private file with `set -a; . ./my.env; set +a`.
"""
import os


class MissingKey(Exception):
    pass


def need(*names):
    vals = [os.environ.get(n, "").strip().strip("'\"") for n in names]
    missing = [n for n, v in zip(names, vals) if not v]
    if missing:
        raise MissingKey("set " + ", ".join(missing))
    return vals if len(vals) > 1 else vals[0]


def have(*names):
    return all(os.environ.get(n, "").strip() for n in names)
