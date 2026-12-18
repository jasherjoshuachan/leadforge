"""Minelead email finder (GET /v1/find/). Docs: https://minelead.io/email-finder-api/
Free plan: 25 credits a month with API access; 1 credit per finder lookup (a domain search with no result is not charged;
the docs do not say for a name lookup, so every lookup counts against the cap). The key goes in the `key` query parameter
(http.redact hides it). The finder's response fields are not published: this reads `email` (or the first of `emails`), a
`status` of not_found, and an integer `quality` (0-100) when present, like the domain search's. Confirm on the first live
test before relying on the confidence."""
from ..http import HTTPError, Transport, url
from ..keys import need
from ..models import EmailFind

NAME = "minelead"
CAPABILITIES = ("email_find",)
API = "https://api.minelead.io/v1/find/"


def find_email(first, last, domain, http=None, budget=None):
    http = http or Transport()
    if budget:
        budget.spend(NAME, 1, f"find {domain}")
    try:
        r = http.request("GET", url(API, key=need("MINELEAD_API_KEY"), firstname=first, lastname=last, domain=domain), timeout=60)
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
    if st.lower() in ("not_found", "not found", "error") or not e or "@" not in e or "*" in e:
        return EmailFind(None, None, "not_found", NAME, 0, st or "no email")
    try:
        conf = max(0.0, min(1.0, float(q) / 100)) if q is not None else 0.6
    except (TypeError, ValueError):
        conf = 0.6
    return EmailFind(e, conf, "found", NAME, 1, f"{st or 'found'}/quality {q}")
