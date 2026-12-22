"""Prospeo email finder (Enrich Person). Docs: https://prospeo.io/api-docs/enrich-person
Free plan: 100 credits a month; the API allows 1 request a second and 50 a day. A credit is spent only when an email is
found; NO_MATCH (HTTP 400) is free and is a plain not_found here. Prospeo answers from its own index, so the address
can sit on another domain than the firm's website (a company that mails from a second domain)."""
from ..budget import charged_call
from ..http import HTTPError, Transport
from ..keys import need
from ..models import EmailFind

NAME = "prospeo"
CAPABILITIES = ("email_find",)
API = "https://api.prospeo.io"
CONF = {"VERIFIED": 0.95}                         # other statuses (e.g. unverified guesses) stay low: verify them


def find_email(first, last, domain, http=None, budget=None):
    http = http or Transport()
    body = {"only_verified_email": False, "data": {"first_name": first, "last_name": last, "company_website": domain}}
    try:
        r = charged_call(budget, NAME, 1, f"find {domain}", lambda a: http.request(
            "POST", API + "/enrich-person", headers={"X-KEY": need("PROSPEO_API_KEY", account=a)}, body=body))
    except HTTPError as e:
        code = e.body.get("error_code") if isinstance(e.body, dict) else ""
        if e.status == 400 and code == "NO_MATCH":
            return EmailFind(None, None, "not_found", NAME, 0, "NO_MATCH")
        raise                                       # INSUFFICIENT_CREDITS, INVALID_API_KEY, 429: the pipeline logs it
    em = ((r.get("person") or {}).get("email") or {})
    e, st = em.get("email"), str(em.get("status") or "")
    if not e or "*" in e:                           # a masked address is no address
        return EmailFind(None, None, "not_found", NAME, 0, st or "no email")
    return EmailFind(e, CONF.get(st.upper(), 0.5), "found", NAME, 0 if r.get("free_enrichment") else 1, st)
