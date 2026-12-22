"""GetProspect email finder. Docs: https://getprospect.com/api-docs/email-finder
Free plan: 50 email credits a month (API on every plan). A credit is spent only for a valid find: not_found and
accept_all are refunded. A live search can take over a minute, so the timeout is 100 s. Like Prospeo, the address can be
on another domain than the one asked (e.g. a firm whose website and mail domains differ)."""
from ..budget import charged_call
from ..http import HTTPError, Transport
from ..keys import need
from ..models import EmailFind

NAME = "getprospect"
CAPABILITIES = ("email_find",)
API = "https://api.getprospect.com/v2"


def find_email(first, last, domain, http=None, budget=None):
    http = http or Transport()
    body = {"data": {"first_name": first, "last_name": last, "domain": domain}}
    try:
        r = charged_call(budget, NAME, 1, f"find {domain}", lambda a: http.request(
            "POST", API + "/email/find", headers={"x-api-key": need("GETPROSPECT_API_KEY", account=a)}, body=body, timeout=100))
    except HTTPError as e:
        b = e.body if isinstance(e.body, dict) else {}
        name = ((b.get("errors") or [{}])[0] or {}).get("name", "")
        if name == "NOT_FOUND" or (b.get("data") or {}).get("status") == "not_found":
            return EmailFind(None, None, "not_found", NAME, 0, "not_found")
        if e.status == 408 or name == "TIMEOUT":    # not charged; the next run may find it
            return EmailFind(None, None, "pending", NAME, 0, "timeout")
        raise                                       # 402 no credits, 401 bad key, 429: the pipeline logs it
    d = r.get("data") or {}
    e, st = d.get("email"), str(d.get("status") or "")
    if not e or st != "valid":
        return EmailFind(None, None, "not_found", NAME, 0, st or "no email")
    return EmailFind(e, 0.9 if d.get("domain_status") != "accept_all" else 0.6, "found", NAME, 1, f"{st}/{d.get('domain_status', '')}")
