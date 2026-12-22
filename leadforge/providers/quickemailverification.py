"""QuickEmailVerification verifier (free tier is daily). Docs: https://docs.quickemailverification.com"""
from ..budget import charged_call
from ..http import Transport, url
from ..keys import need
from ..models import Verify

NAME = "quickemailverification"
CAPABILITIES = ("email_verify",)


def verify(email, http=None, budget=None):
    http = http or Transport()
    r = charged_call(budget, NAME, 1, email, lambda a: http.request(
        "GET", url("https://api.quickemailverification.com/v1/verify", email=email, apikey=need("QUICKEMAILVERIFICATION_API_KEY", account=a))))
    res = r.get("result") or "unknown"
    safe = str(r.get("safe_to_send")).lower() == "true"
    accept_all = str(r.get("accept_all")).lower() == "true"
    verdict = "deliverable" if res == "valid" and safe else "risky" if res == "valid" or accept_all else "undeliverable" if res == "invalid" else "unknown"
    return Verify(email, verdict, NAME, 1, f"{res}/{r.get('reason', '')}")
