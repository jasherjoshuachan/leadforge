"""Skrapp email finder. Docs: https://skrapp.io/api"""
from ..budget import charged_call
from ..http import Transport, url
from ..keys import need
from ..models import EmailFind

NAME = "skrapp"
CAPABILITIES = ("email_find",)
API = "https://api.skrapp.io/api/v2"


def find_email(first, last, domain, http=None, budget=None):
    http = http or Transport()
    r = charged_call(budget, NAME, 1, f"find {domain}", lambda a: http.request(
        "GET", url(API + "/find", firstName=first, lastName=last, domain=domain), headers={"X-Access-Key": need("SKRAPP_API_KEY", account=a)}))
    e = r.get("email")
    q = (r.get("quality") or {}).get("status") or ""
    return EmailFind(e, {"valid": 1.0, "catch-all": 0.5}.get(str(q).lower(), 0.3) if e else None, "found" if e else "not_found", NAME, 1, str(q))


def balance(http=None, account=1):
    http = http or Transport()
    r = http.request("GET", API + "/account", headers={"X-Access-Key": need("SKRAPP_API_KEY", account=account)})
    c = (r.get("credit") or {}).get("email") or {}
    return {"quota": c.get("quota"), "used": c.get("used")}
