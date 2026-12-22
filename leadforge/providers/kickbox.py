"""Kickbox verifier. Docs: https://docs.kickbox.com"""
from ..budget import charged_call
from ..http import Transport, url
from ..keys import need
from ..models import Verify

NAME = "kickbox"
CAPABILITIES = ("email_verify",)


def verify(email, http=None, budget=None):
    http = http or Transport()
    r = charged_call(budget, NAME, 1, email, lambda a: http.request(
        "GET", url("https://api.kickbox.com/v2/verify", email=email, apikey=need("KICKBOX_API_KEY", account=a))))
    s = r.get("result") or "unknown"
    return Verify(email, s if s in ("deliverable", "undeliverable", "risky") else "unknown", NAME, 1, f"{s}/{r.get('reason', '')}")


def balance(http=None, account=1):
    """Best effort: Kickbox documents the balance in the X-Balance header of verify responses."""
    http = http or Transport()
    return http.request("GET", url("https://api.kickbox.com/v2/balance", apikey=need("KICKBOX_API_KEY", account=account))).get("balance")
