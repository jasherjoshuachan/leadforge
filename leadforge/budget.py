"""Hard per-run caps. A call is refused BEFORE it is sent once its service's cap is used up.

strict=True (what `leadforge run` and `leadforge bakeoff` use): a service with no cap is refused, so
forgetting a cap can never mean "unlimited". Caps live only in the run's config; nothing refills them.
Every spend is logged so a run can report credits used against leads kept.

A service with a second free account has a list as its monthly cap (see ledger.py). spend() then sets `budget.account` to the
account the call is charged to (1, or 2 ...) and the provider sends the call with that account's key. `charged_call` is the one way a
provider does that: it also sends the call again on the next account when the provider answers that this one's credits
are gone, taking the first charge back so the call is counted once.
"""
import json
import re
import time
from collections import Counter

from .http import HTTPError
from .ledger import total_cap


class CapReached(Exception):
    pass


class CreditsGone(Exception):
    """A provider's own "no credits" answer that is not an HTTP error (e.g. a status inside a 200 reply)."""


# What a provider says when an account has no credits left. 402 always means it. Some providers use 400, 403 or 429 with a
# message instead; a plain rate-limit 429 ("too many requests") must NOT match, or one busy minute would put an account
# out for the whole month.
_NO_CREDITS = re.compile(r"insufficient[ _-]?(credits|funds|balance)|out[ _-]of[ _-]credits|no (more )?credits|"
                         r"credits? (are |is )?(used up|exhausted|gone)|run out of (searches|credits)|usage[ _-]limit", re.I)


def is_out_of_credits(e):
    if isinstance(e, CreditsGone):
        return True
    if not isinstance(e, HTTPError):
        return False
    return e.status == 402 or (e.status in (400, 403, 429, 432, 433) and bool(_NO_CREDITS.search(str(e.body))))


def charged_call(budget, service, units, what, send):
    """Charge the call to an account, then run send(account), which makes the request with that account's key
    (`need("X_KEY", account=account)`). With no budget it is send(1). If send raises a provider's "credits are gone"
    answer and another account has room, the first charge is taken back, that account is out for the month, and send runs
    again on the next account (charged once there). With one account (a plain monthly cap) the error goes up as before."""
    if not budget:
        return send(1)
    while True:
        budget.spend(service, units, what)
        account = budget.account
        try:
            return send(account)
        except (HTTPError, CreditsGone) as e:
            if not is_out_of_credits(e) or not budget.credits_gone(service, account, units, what):
                raise


class Budget:
    def __init__(self, caps=None, log_path=None, strict=False, ledger=None, monthly_caps=None, who="", share=None):
        self.caps = dict(caps or {})          # {"serpapi": 40, "tavily": 100, ...}
        self.strict = strict
        self.ledger = ledger                  # leadforge.ledger.Ledger shared across runs and campaigns, or None
        self.monthly_caps = dict(monthly_caps or {})
        self.who = who
        self.share = None if share is None else dict(share)   # this campaign's part of the month; a service not in it gets 0
        self.used = Counter()
        self.account = 1                      # the account the latest spend() was charged to
        self.log_path = log_path

    def spend(self, service, units=1.0, what=""):
        """Charge the call. self.account is the account it goes to (always 1 unless the service has a list of monthly caps)."""
        cap = self.caps.get(service)
        if cap is None and self.strict:
            raise CapReached(f"{service}: no cap set for this run (set caps.{service}; 0 means do not use)")
        if cap is not None and self.used[service] + units > cap:
            raise CapReached(f"{service}: cap {cap} reached ({self.used[service]} used)")
        account = 1
        if self.ledger is not None:
            mine = None if self.share is None else float(self.share.get(service, 0))
            ok, before = self.ledger.try_spend(service, units, self.monthly_caps.get(service), self.who, who_cap=mine)
            if not ok and getattr(self.ledger, "last_refusal", None) == "share":
                raise CapReached(f"{service}: {self.who}'s share of the month ({mine:g}) reached ({before:g} used by it)")
            if not ok:
                raise CapReached(f"{service}: monthly cap {total_cap(self.monthly_caps.get(service))} reached ({before} used this month, all campaigns)")
            account = self.ledger.last_account
        self.used[service] += units
        self.account = account
        self._log(service, units, what, account)

    def credits_gone(self, service, account, units=1.0, what=""):
        """A provider said `account`'s credits are gone: it is not used again this month. -> True when another account can take
        the call (this call's charge is taken back; send it again through spend()), False when there is none."""
        if self.ledger is None or not self.ledger.fall_over(service, units, self.monthly_caps.get(service), self.who, account):
            return False
        self.used[service] -= units
        self._log(service, -units, f"taken back: account {account} out of credits ({what})", account)
        return True

    def _log(self, service, units, what, account):
        if self.log_path:
            row = {"at": time.time(), "service": service, "units": units, "what": what}
            if account > 1:
                row["account"] = account
            with open(self.log_path, "a") as f:
                f.write(json.dumps(row) + "\n")

    def left(self, service):
        cap = self.caps.get(service)
        return None if cap is None else cap - self.used[service]

    def report(self):
        return {s: {"used": self.used[s], "cap": self.caps.get(s)} for s in sorted(set(self.used) | set(self.caps))}
