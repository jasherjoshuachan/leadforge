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
