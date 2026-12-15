"""patterns: a free email finder. It builds the usual address shapes for a person at a domain (first.last, flast, first,
firstlast) and asks your own smtpcheck server (providers/smtpcheck.py) which one the mail server accepts. No credits: only
the checker's own limits. An address is returned only when smtpcheck says `deliverable`, which already means the server
accepted the real address and refused a made-up one at the same domain.

Stops early, so a domain never costs more than it must:
  * catch-all domain (every address accepted): nothing can be told apart, so no address is returned;
  * blocked or unknown (the checker was refused, DNS failed, the server timed out): the domain cannot be judged now;
  * undeliverable: try the next shape (at most MAX_TRIES per person).
Put it first in an `email_finder` chain, before any paid finder: `["patterns", "hunter"]`. Needs SMTPCHECK_SSH (see
smtpcheck) and a cap for `smtpcheck` in the profile, because every try is one smtpcheck call."""
import re
import unicodedata

from ..models import EmailFind
from . import smtpcheck

NAME = "patterns"
CAPABILITIES = ("email_find",)
ALSO_SPENDS = ("smtpcheck",)          # check_profile asks for this cap (and its monthly cap) too
OWN_CAP_NOT_NEEDED = True             # it spends nothing under its own name: only smtpcheck is counted
SHAPES = ("{first}.{last}", "{f}{last}", "{first}", "{first}{last}")
MAX_TRIES = len(SHAPES)


def _ascii(word):
    """'José' -> 'jose', "O'Brien" -> 'obrien'; a name with letters that have no ASCII form -> '' (never guessed)."""
    s = unicodedata.normalize("NFKD", word or "")
    if any(ord(c) > 127 and not unicodedata.combining(c) for c in s):
        return ""
    return re.sub(r"[^a-z0-9]", "", s.lower())


def candidates(first, last, domain):
    f, l = _ascii(first), _ascii(last)
    domain = (domain or "").strip().lower()
    if len(f) < 2 or len(l) < 2 or "." not in domain:
        return []
    out = []
    for shape in SHAPES:
        a = shape.format(first=f, last=l, f=f[0]) + "@" + domain
        if a not in out:
            out.append(a)
    return out


def find_email(first, last, domain, http=None, budget=None, verify=None):
    verify = verify or smtpcheck.verify
    tried = 0
    for addr in candidates(first, last, domain)[:MAX_TRIES]:
        v = verify(addr, http=http, budget=budget)          # a spent cap raises CapReached here: the pipeline stops this finder
        tried += 1
        if v.verdict == "deliverable":
            return EmailFind(addr, 0.9, "found", NAME, 0.0, f"smtpcheck deliverable ({tried} tried)")
        if v.verdict != "undeliverable":                    # risky = catch-all, unknown = blocked or unreachable
            return EmailFind(None, None, "not_found", NAME, 0.0, f"domain not judged: {v.verdict} ({v.raw_status[:60]})")
    return EmailFind(None, None, "not_found", NAME, 0.0, f"{tried} shapes tried, none accepted")
