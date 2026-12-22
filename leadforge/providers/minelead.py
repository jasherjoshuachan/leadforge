"""Minelead email finder (GET /v1/find/). Docs: https://minelead.io/email-finder-api/
Free plan: 25 credits a month with API access; 1 credit per finder lookup (a domain search with no result is not charged;
the docs do not say for a name lookup, so every lookup counts against the cap). The key goes in the `key` query parameter
(http.redact hides it). Live replies (19 Dec 2026): {"status": "success", "email": ..., "quality": 100}; "catch-all" and
"not found" with email "no emails found"; and on the free plan {"status": "error", "message": "You need to wait 30 seconds
before making another request ..."}: one lookup every 30 s, so calls are spaced here and a wait answer is retried once."""
import re
import time

from ..budget import charged_call
from ..http import HTTPError, Transport, url
from ..keys import need
from ..models import EmailFind

NAME = "minelead"
CAPABILITIES = ("email_find",)
API = "https://api.minelead.io/v1/find/"
GAP_S = 31                                          # the free plan: one request every 30 seconds
MAX_WAIT_S = 65                                     # a longer "wait" answer is not waited out: it is raised as 429
_last = [0.0]


def _call(http, first, last, domain, sleep, clock, account=1):
    wait = _last[0] + GAP_S - clock()
    if _last[0] and wait > 0:
        sleep(wait)
    try:
        return http.request("GET", url(API, key=need("MINELEAD_API_KEY", account=account), firstname=first, lastname=last, domain=domain), timeout=60)
    finally:
        _last[0] = clock()


def find_email(first, last, domain, http=None, budget=None, sleep=time.sleep, clock=time.monotonic):
    http = http or Transport()

    def ask(account):
        r = _call(http, first, last, domain, sleep, clock, account)
        if str(r.get("status") or "").lower() == "error" and "wait" in str(r.get("message") or "").lower():
            m = re.search(r"(\d+)\s*second", str(r.get("message")))
            wait = int(m.group(1)) + 1 if m else GAP_S
            if wait <= MAX_WAIT_S:
                sleep(wait)
                r = _call(http, first, last, domain, sleep, clock, account)
        if str(r.get("status") or "").lower() == "error":
            raise HTTPError(429 if "wait" in str(r.get("message") or "").lower() else 400, r, API)
        return r
    try:
        r = charged_call(budget, NAME, 1, f"find {domain}", ask)
    except HTTPError as e:
        if e.status == 404:
            return EmailFind(None, None, "not_found", NAME, 0, "404")
        raise                                       # bad key, no credits, 429: the pipeline logs it
    st = str(r.get("status") or "")
    e, q = r.get("email"), r.get("quality")
    if not e and isinstance(r.get("emails"), list) and r["emails"]:
        first_hit = r["emails"][0] if isinstance(r["emails"][0], dict) else {"email": r["emails"][0]}
        e, q = first_hit.get("email"), first_hit.get("quality", q)
    e = (e or "").strip() if isinstance(e, str) else ""
    if st.lower() in ("not_found", "not found", "catch-all") or not e or "@" not in e or "*" in e:
        return EmailFind(None, None, "not_found", NAME, 0, st or "no email")
    try:
        conf = max(0.0, min(1.0, float(q) / 100)) if q is not None else 0.6
    except (TypeError, ValueError):
        conf = 0.6
    return EmailFind(e, conf, "found", NAME, 1, f"{st or 'found'}/quality {q}")
