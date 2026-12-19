"""Service connectors. Each one is a thin wrapper around one public API and declares what it can do:

    firms        find companies by place, size and industry
    people       find people (LinkedIn profile URLs plus the text around them)
    email_find   find a work email from name + company domain
    email_verify check whether an address accepts mail
    page         read a web page as text
"""
from . import (hunter, serpapi, searxng, tavily, firecrawl, snov, skrapp, tomba, icypeas,
               kickbox, emailable, quickemailverification, smtpcheck, teampage, patterns, licence_holder, prospeo, getprospect,
               datagma, lusha, minelead, exa, pdl)

ALL = {m.NAME: m for m in (hunter, serpapi, searxng, tavily, firecrawl, snov, skrapp, tomba, icypeas,
                           kickbox, emailable, quickemailverification, smtpcheck, teampage, patterns, licence_holder, prospeo, getprospect,
                           datagma, lusha, minelead, exa, pdl)}


def by_capability(cap):
    return [m for m in ALL.values() if cap in m.CAPABILITIES]
