"""Lusha contact finder (API v3: POST /v3/contacts/search-and-enrich). Docs: https://docs.lusha.com/api-reference
The v2 person endpoint stopped on 30 Nov 2026 (Lusha's v3 migration guide), so this uses v3. Free plan: 40 credits a month and
API access with strict rate limits. Two charges per lookup, one for the search and one for the revealed email, so a lookup
spends 2 units of the `lusha` cap: set the cap in credits. The key goes in the `api_key` header. Only a `work` address is
taken; Lusha's own confidence (A+, A, B ...) sets ours. Lusha answers from its own database, so the address may sit on a
mail domain other than the website's. Live test (19 Dec 2026, free account): every one of 5 US decision makers came back
COMPLIANCE_RESTRICTED ("Contact is restricted due to compliance rules"), 0 credits: read as not found."""
from ..budget import charged_call
from ..http import HTTPError, Transport
from ..keys import need
from ..models import EmailFind

NAME = "lusha"
CAPABILITIES = ("email_find",)
API = "https://api.lusha.com/v3/contacts/search-and-enrich"
UNITS = 2                                           # search + one revealed email
CONF = {"A+": 0.9, "A": 0.85, "B+": 0.7, "B": 0.65}


def find_email(first, last, domain, http=None, budget=None):
    http = http or Transport()
    body = {"contacts": [{"clientReferenceId": "1", "firstName": first, "lastName": last, "companyDomain": domain}],
            "reveal": ["emails"]}

    def ask(account):
        r = http.request("POST", API, headers={"api_key": need("LUSHA_API_KEY", account=account)}, body=body, timeout=60)
        if str(r.get("status") or "").upper() == "OUT_OF_CREDITS":
            raise HTTPError(402, r, API)
        return r
    try:
        r = charged_call(budget, NAME, UNITS, f"find {domain}", ask)
    except HTTPError as e:
        if e.status == 404:
            return EmailFind(None, None, "not_found", NAME, 0, "404")
        raise                                       # 401 bad key, 402 no credits, 403 v3 not enabled, 429: the pipeline logs it
    res = (r.get("results") or [{}])[0] or {}
    if res.get("error"):
        return EmailFind(None, None, "not_found", NAME, 0, str((res["error"] or {}).get("code") or "error"))
    work = [m for m in (res.get("emails") or []) if (m or {}).get("type") == "work" and "@" in str(m.get("email") or "")]
    if not work:
        return EmailFind(None, None, "not_found", NAME, 0, "no work email")
    best = work[0]
    conf = str(best.get("confidence") or "")
    charged = (r.get("billing") or {}).get("creditsCharged")
    used = int(charged) if isinstance(charged, (int, float)) else UNITS
    return EmailFind(best["email"].strip(), CONF.get(conf.upper(), 0.5), "found", NAME, used, conf or "work")
