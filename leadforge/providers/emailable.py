"""Emailable verifier. Docs: https://emailable.com/docs/api"""
import time
from ..budget import charged_call
from ..http import Transport, url
from ..keys import need
from ..models import Verify

NAME = "emailable"
CAPABILITIES = ("email_verify",)


def verify(email, http=None, budget=None):
    http = http or Transport()

    def ask(account):
        for _ in range(4):                 # HTTP 249: "still verifying, try again" comes back with no state
            r = http.request("GET", url("https://api.emailable.com/v1/verify", email=email, api_key=need("EMAILABLE_API_KEY", account=account)), timeout=90)
            if r.get("state"):
                break
            time.sleep(10)
        return r
    r = charged_call(budget, NAME, 1, email, ask)
    s = r.get("state") or "unknown"
    return Verify(email, s if s in ("deliverable", "undeliverable", "risky") else "unknown", NAME, 1, f"{s}/{r.get('reason', '')}")


def balance(http=None, account=1):
    http = http or Transport()
    return http.request("GET", url("https://api.emailable.com/v1/account", api_key=need("EMAILABLE_API_KEY", account=account))).get("available_credits")
