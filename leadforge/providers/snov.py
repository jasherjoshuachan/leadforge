"""Snov.io email finder (name + domain). OAuth client credentials, async task.
Docs: https://snov.io/api"""
import time
from ..budget import charged_call
from ..http import Transport, url
from ..keys import need
from ..models import EmailFind

NAME = "snov"
CAPABILITIES = ("email_find",)
_tok = {}                                          # one token per account


def _token(http, account=1):
    t = _tok.get(account) or {}
    if t.get("t") and t["exp"] > time.time():
        return t["t"]
    cid, sec = need("SNOV_CLIENT_ID", "SNOV_CLIENT_SECRET", account=account)
    r = http.request("POST", "https://api.snov.io/v1/oauth/access_token",
                     body={"grant_type": "client_credentials", "client_id": cid, "client_secret": sec}, form=True)
    _tok[account] = {"t": r["access_token"], "exp": time.time() + int(r.get("expires_in", 3000)) - 60}
    return _tok[account]["t"]


def find_email(first, last, domain, http=None, budget=None, wait=60):
    http = http or Transport()

    def begin(account):
        h = {"Authorization": "Bearer " + _token(http, account)}
        return h, http.request("POST", "https://api.snov.io/v2/emails-by-domain-by-name/start", headers=h,
                               body={"rows": [{"first_name": first, "last_name": last, "domain": domain}]})
    h, start = charged_call(budget, NAME, 1, f"find {domain}", begin)
    task = (start.get("data") or {}).get("task_hash") or start.get("task_hash")
    if not task:
        return EmailFind(None, None, "error", NAME, 1, str(start)[:120])
    deadline = time.time() + wait
    while time.time() < deadline:
        r = http.request("GET", url("https://api.snov.io/v2/emails-by-domain-by-name/result", task_hash=task), headers=h)
        if r.get("status") in ("completed", "done") or r.get("data"):
            rows = r.get("data") or []
            emails = []
            for row in rows if isinstance(rows, list) else [rows]:
                emails += row.get("result") or row.get("emails") or []
            best = next((e for e in emails if e.get("smtp_status") == "valid"), emails[0] if emails else None)
            if best:
                return EmailFind(best.get("email"), 1.0 if best.get("smtp_status") == "valid" else 0.5, "found", NAME, 1, best.get("smtp_status", ""))
            return EmailFind(None, None, "not_found", NAME, 1, str(r.get("status")))
        time.sleep(3)
    return EmailFind(None, None, "pending", NAME, 1, "timeout")


def balance(http=None, account=1):
    http = http or Transport()
    r = http.request("GET", "https://api.snov.io/v1/get-balance", headers={"Authorization": "Bearer " + _token(http, account)})
    return (r.get("data") or {}).get("balance")
