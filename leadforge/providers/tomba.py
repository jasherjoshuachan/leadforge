"""Tomba email finder. Docs: https://tomba.io/api"""
import time
from ..budget import charged_call
from ..http import Transport, url
from ..keys import need
from ..models import EmailFind

NAME = "tomba"
CAPABILITIES = ("email_find",)
MIN_GAP = 3.0          # seconds between calls: the free plan answers 429 to faster calls (seen 10 Dec 2026)
_last = [0.0]


def _h(account=1):
    k, s = need("TOMBA_API_KEY", "TOMBA_SECRET", account=account)
    return {"X-Tomba-Key": k, "X-Tomba-Secret": s}


def find_email(first, last, domain, http=None, budget=None):
    http = http or Transport()
    wait = _last[0] + MIN_GAP - time.time()
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.time()
    d = charged_call(budget, NAME, 1, f"find {domain}", lambda a: http.request(
        "GET", url("https://api.tomba.io/v1/email-finder", domain=domain, first_name=first, last_name=last), headers=_h(a))).get("data") or {}
    e = d.get("email")
    return EmailFind(e, (d.get("score") or 0) / 100 if e else None, "found" if e else "not_found", NAME, 1,
                     str((d.get("verification") or {}).get("status") or ""))
