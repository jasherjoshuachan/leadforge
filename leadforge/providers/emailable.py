"""Emailable verifier. Docs: https://emailable.com/docs/api"""
import time
from ..http import Transport, url
from ..keys import need
from ..models import Verify

NAME = "emailable"
CAPABILITIES = ("email_verify",)


def verify(email, http=None, budget=None):
    http = http or Transport()
    if budget:
        budget.spend(NAME, 1, email)
    for _ in range(4):                     # HTTP 249: "still verifying, try again" comes back with no state
        r = http.request("GET", url("https://api.emailable.com/v1/verify", email=email, api_key=need("EMAILABLE_API_KEY")), timeout=90)
        if r.get("state") or "try again" not in str(r.get("message", "")).lower():
            break
        time.sleep(10)
    s = r.get("state") or "unknown"
    return Verify(email, s if s in ("deliverable", "undeliverable", "risky") else "unknown", NAME, 1, f"{s}/{r.get('reason', '')}")


def balance(http=None):
    http = http or Transport()
    return http.request("GET", url("https://api.emailable.com/v1/account", api_key=need("EMAILABLE_API_KEY"))).get("available_credits")
