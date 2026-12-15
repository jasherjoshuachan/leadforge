"""Plain records passed between steps. Every record names the service that produced it."""
from __future__ import annotations
from dataclasses import dataclass, field, asdict


@dataclass
class Firm:
    name: str
    domain: str
    state: str = ""
    city: str = ""
    headcount: str = ""
    industry: str = ""
    source: str = ""
    # filled by public-record sources (leadforge.records); empty for search services
    staff: int = 0               # employees or active plan participants the record reports (0 = not known)
    ein: str = ""                # US employer id, digits only: the key that joins two federal files
    phone: str = ""
    address: str = ""
    contact: str = ""            # a named person in the record (plan signer, licence holder): a hint, not a vetted lead
    contact_role: str = ""
    code: str = ""               # industry code in the record (NAICS) or licence class
    legal_name: str = ""         # the name as filed, when `name` was turned into a trading name (records.trading_name)
    licence: str = ""            # state licence number (cslb, tdlr)
    founded: str = ""            # ISO date a public record proves the firm existed by (licence issue date, entity charter date)
    age_source: str = ""         # which record that date came from, in words ("CSLB licence 1007876 issued 2015-10-02")
    licence_name: str = ""       # the business name on the licence that matched (what an entity charter must match exactly)
    age_kind: str = ""           # "licence" (issued to the business) or "entity" (the legal entity's charter date): how strong the proof is


@dataclass
class Person:
    name: str
    firm: str
    domain: str = ""
    title: str = ""
    linkedin: str = ""
    evidence: str = ""          # the text the title and company were read from
    source: str = ""
    extra: dict = field(default_factory=dict)


@dataclass
class EmailFind:
    email: str | None
    confidence: float | None     # 0..1 when the service gives one
    status: str                  # found | not_found | error | pending
    source: str = ""
    credits: float = 0.0
    raw_status: str = ""


@dataclass
class Verify:
    email: str
    verdict: str                 # deliverable | undeliverable | risky | unknown
    source: str = ""
    credits: float = 0.0
    raw_status: str = ""


def as_dict(x):
    return asdict(x)
