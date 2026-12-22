"""Icypeas email search (async: start, then read). Docs: https://api-doc.icypeas.com"""
import time
from ..budget import CreditsGone, charged_call
from ..http import Transport
from ..keys import need
from ..models import EmailFind

NAME = "icypeas"
CAPABILITIES = ("email_find",)
API = "https://app.icypeas.com/api"


def find_email(first, last, domain, http=None, budget=None, wait=90):
    http = http or Transport()
    try:
        return charged_call(budget, NAME, 1, f"find {domain}", lambda a: _search(http, first, last, domain, wait, a))
    except CreditsGone:                              # no second account to fall over to: the answer is the same as it always was
        return EmailFind(None, None, "error", NAME, 1, "INSUFFICIENT_FUNDS")


def _search(http, first, last, domain, wait, account):
    h = {"Authorization": need("ICYPEAS_API_KEY", account=account)}
    start = http.request("POST", API + "/email-search", headers=h, body={"firstname": first, "lastname": last, "domainOrCompany": domain})
    sid = (start.get("item") or {}).get("_id")
    if not sid:
        return EmailFind(None, None, "error", NAME, 1, str(start)[:120])
    deadline = time.time() + wait
    while time.time() < deadline:
        time.sleep(4)
        r = http.request("POST", API + "/bulk-single-searchs/read", headers=h, body={"id": sid})
        items = r.get("items") or []
        it = items[0] if items else {}
        st = it.get("status", "")
        if st in ("DEBITED", "NOT_FOUND", "DEBITED_NOT_FOUND", "BAD_INPUT", "INSUFFICIENT_FUNDS", "ABORTED"):
            emails = ((it.get("results") or {}).get("emails")) or []
            if emails:
                e = emails[0]
                return EmailFind(e.get("email"), {"ultra_sure": 1.0, "sure": 0.9, "probable": 0.6}.get(e.get("certainty"), 0.4), "found", NAME, 1, e.get("certainty", ""))
            if st == "INSUFFICIENT_FUNDS":
                raise CreditsGone(st)                # find_email: tried on the next account if there is one
            if st in ("BAD_INPUT", "ABORTED"):
                return EmailFind(None, None, "error", NAME, 1, st)
            return EmailFind(None, None, "not_found", NAME, 1, st)
    return EmailFind(None, None, "pending", NAME, 1, "timeout")
