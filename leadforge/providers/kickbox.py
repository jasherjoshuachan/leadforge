"""Kickbox verifier. Docs: https://docs.kickbox.com"""
from ..http import Transport, url
from ..keys import need
from ..models import Verify

NAME = "kickbox"
CAPABILITIES = ("email_verify",)


def verify(email, http=None, budget=None):
    http = http or Transport()
    if budget:
        budget.spend(NAME, 1, email)
    r = http.request("GET", url("https://api.kickbox.com/v2/verify", email=email, apikey=need("KICKBOX_API_KEY")))
    s = r.get("result") or "unknown"
    return Verify(email, s if s in ("deliverable", "undeliverable", "risky") else "unknown", NAME, 1, f"{s}/{r.get('reason', '')}")


def balance(http=None):
    """Best effort: Kickbox documents the balance in the X-Balance header of verify responses."""
    http = http or Transport()
    return http.request("GET", url("https://api.kickbox.com/v2/balance", apikey=need("KICKBOX_API_KEY"))).get("balance")
