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

A second free account for a credit-limited service adds its credits on top of the first. Its key has the same name with
`_2` on the end (`PROSPEO_API_KEY_2`; Snov and Tomba need both of their names: `SNOV_CLIENT_ID_2` + `SNOV_CLIENT_SECRET_2`).
It is used only once the profile's monthly cap for that service lists two accounts (`"prospeo": [80, 80]`, see ledger.py).
"""
import os


class MissingKey(Exception):
    pass


def env_name(name, account=1):
    """The first account's key keeps its name; account 2 is NAME_2, account 3 NAME_3."""
    return name if account == 1 else f"{name}_{account}"


def need(*names, account=1):
    names = [env_name(n, account) for n in names]
    vals = [os.environ.get(n, "").strip().strip("'\"") for n in names]
    missing = [n for n, v in zip(names, vals) if not v]
    if missing:
        raise MissingKey("set " + ", ".join(missing))
    return vals if len(vals) > 1 else vals[0]


def have(*names, account=1):
    return all(os.environ.get(env_name(n, account), "").strip() for n in names)
