"""Datagma work-email finder (Find Work Verified Email, v8). Docs: https://datagmaapi.readme.io/reference (ingress findEmail v8)
Free plan: the pricing page says 100 credits a month with API access on every plan (its API page says 90 emails a year: check
the dashboard); 0 credits when nothing verified is found. The key goes in the `apiId` query parameter (http.redact hides it).
`company` takes a domain or a company name; we send the domain. Response: email, emailDomain, status, mxfound, smtpCheck,
cachAll (spelled so), creditBurn, currentCredit. Live replies (19 Dec 2026): status "Valid" with the address (creditBurn 1),
"NotFound" with email null (creditBurn 0); smtpCheck and cachAll came back null. "Valid" is trusted; any other status with an
address, or cachAll, is a guess with low confidence, so the pipeline's verifier and its risky gate decide."""
from ..budget import charged_call
from ..http import HTTPError, Transport, url
from ..keys import need
from ..models import EmailFind

NAME = "datagma"
CAPABILITIES = ("email_find",)
API = "https://gateway.datagma.net/api/ingress/v8/findEmail"


def find_email(first, last, domain, http=None, budget=None):
    http = http or Transport()
    try:
        r = charged_call(budget, NAME, 1, f"find {domain}", lambda a: http.request(
            "GET", url(API, apiId=need("DATAGMA_API_KEY", account=a), firstName=first, lastName=last, company=domain), timeout=90))
    except HTTPError as e:
        if e.status == 404:
            return EmailFind(None, None, "not_found", NAME, 0, "404")
        raise                                       # 401 bad key, 402/403 no credits, 429: the pipeline logs it
    d = r.get("data") if isinstance(r.get("data"), dict) else r
    e, st = (d.get("email") or "").strip(), str(d.get("status") or "")
    if not e or "@" not in e or "*" in e:
        return EmailFind(None, None, "not_found", NAME, 0, st or "no email")
    burn = str(d.get("creditBurn") if d.get("creditBurn") is not None else "1").strip()
    used = int(burn) if burn.isdigit() else 1
    if d.get("cachAll") or d.get("catchAll"):
        return EmailFind(e, 0.5, "found", NAME, used, f"{st}/catch-all")
    if st.lower() == "valid" or d.get("smtpCheck"):
        return EmailFind(e, 0.9, "found", NAME, used, st or "smtp")
    return EmailFind(e, 0.5, "found", NAME, used, st or "unverified")
