"""Monthly credit ledger, shared by every campaign and every run that points at the same ledger directory.

Free tiers are monthly. Per-run caps alone let several campaigns drain a month between them, so each profile can
set `monthly_caps` and `ledger_dir`; Budget then refuses a call once the month's total for that service would pass
its monthly cap. The ledger is one small JSON file per month, updated under a lock after every spend.

A profile may also split each month between its campaigns (`monthly_share`, see pipeline.share_for): then a campaign
is refused once its own part of the month is used, even while the service's monthly total still has room.

A service with a second free account: its monthly cap is a list with one number per account, `"prospeo": [80, 80]`
(a plain number is one account, exactly as before). The row `prospeo` stays the service's whole month (used, and used by
each campaign), so shares, readers and every other job see the right total. Account 2 is also counted on its own in the
row `prospeo#2` (account 3 in `prospeo#3`); account 1 is the total less the others, so history from before the second
account (and a job that knows nothing of accounts) counts as account 1. A spend goes to the first account that has room
and is not marked out: when a provider answers that an account's credits are gone, the account is added to `out` in the
service's row and is not asked again that month, whatever its cap says.
"""
import fcntl
import json
import os
import time
from contextlib import contextmanager


def _plain(cap):
    """A list of one account is that account's number."""
    return cap[0] if isinstance(cap, (list, tuple)) and len(cap) == 1 else cap


def is_multi(cap):
    return isinstance(cap, (list, tuple)) and len(cap) > 1


def account_caps(cap):
    """A monthly cap -> one number per account: 80 -> [80]; [80, 60] -> [80.0, 60.0]; None -> [None]."""
    cap = _plain(cap)
    return [float(c) for c in cap] if is_multi(cap) else [cap]


def total_cap(cap):
    """The service's cap over all its accounts (the number a plain cap always was)."""
    cap = _plain(cap)
    return sum(cap) if is_multi(cap) else cap


def account_key(service, account):
    return service if account == 1 else f"{service}#{account}"


def account_used(rows, service, cap):
    """Units used this month per account, from the ledger's rows ({service: {used, by}}): [account 1, account 2, ...]."""
    n = len(account_caps(cap))
    others = [float((rows.get(account_key(service, a)) or {}).get("used", 0)) for a in range(2, n + 1)]
    first = max(0.0, float((rows.get(service) or {}).get("used", 0)) - sum(others))
    return [first] + others


def accounts_out(rows, service):
    return set((rows.get(service) or {}).get("out", []))


def month_left(rows, service, cap):
    """Units the service can still spend this month over all its accounts, or None when it has no cap. An account marked
    out (the provider said its credits are gone) counts as 0 left."""
    caps = account_caps(cap)
    if caps == [None]:
        return None
    used, out = account_used(rows, service, cap), accounts_out(rows, service)
    return sum(0.0 if a in out and is_multi(cap) else max(0.0, c - u) for a, (c, u) in enumerate(zip(caps, used), 1))


class Ledger:
    def __init__(self, directory, month=None):
        self.dir = os.path.expanduser(directory)
        os.makedirs(self.dir, exist_ok=True)
        self.month = month or time.strftime("%Y-%m")
        self.path = os.path.join(self.dir, f"{self.month}.json")

    @contextmanager
    def _locked(self):
        with open(self.path + ".lock", "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lk, fcntl.LOCK_UN)

    def _read(self):
        if not os.path.exists(self.path):
            return {}
        with open(self.path) as f:
            return json.load(f)

    def used(self, service):
        return float(self._read().get(service, {}).get("used", 0))

    def try_spend(self, service, units, cap, who="", who_cap=None):
        """Add units if the month stays within cap (None = no monthly cap) and, when who_cap is given, within this
        campaign's own share of the month. Returns (ok, used_before); a refusal by the share sets self.last_refusal.
        cap may be a list, one number per account: the spend goes to the first account with room that is not out, and
        self.last_account says which (1 for a plain cap)."""
        self.last_refusal = None
        self.last_account = 1
        cap = _plain(cap)
        with self._locked():
            data = self._read()
            row = data.setdefault(service, {"used": 0, "by": {}})
            before = float(row["used"])
            account = 1
            if is_multi(cap):
                out, used = accounts_out(data, service), account_used(data, service, cap)
                account = next((a for a, (c, u) in enumerate(zip(account_caps(cap), used), 1) if a not in out and u + units <= c), None)
                if account is None:
                    self.last_refusal = "month"
                    return False, before
            elif cap is not None and before + units > cap:
                self.last_refusal = "month"
                return False, before
            mine = float(row["by"].get(who or "?", 0))
            if who_cap is not None and mine + units > who_cap:
                self.last_refusal = "share"
                return False, mine
            row["used"] = before + units
            row["by"][who or "?"] = row["by"].get(who or "?", 0) + units
            if account > 1:
                mine2 = data.setdefault(account_key(service, account), {"used": 0, "by": {}})
                mine2["used"] += units
                mine2["by"][who or "?"] = mine2["by"].get(who or "?", 0) + units
            self._write(data)
            self.last_account = account
            return True, before

    def _write(self, data):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, self.path)

    def fall_over(self, service, units, cap, who, account):
        """The provider answered that `account`'s credits are gone. The account is marked out for the rest of the month.
        When another account has room, this call's charge is taken back from `account` (the provider took nothing) so the
        caller can send the call again and be charged once, on the next account: returns True. When no account is left, or
        the cap is a plain number, nothing is taken back and False is returned: the call counts as it always did."""
        cap = _plain(cap)
        if not is_multi(cap):
            return False
        with self._locked():
            data = self._read()
            row = data.get(service)
            if not row:
                return False
            out = accounts_out(data, service) | {account}
            row["out"] = sorted(out)
            used = account_used(data, service, cap)
            more = any(a not in out and u + units <= c for a, (c, u) in enumerate(zip(account_caps(cap), used), 1))
            if more:
                for key in {service, account_key(service, account)}:
                    r = data.get(key)
                    if r:
                        r["used"] = max(0, r["used"] - units)
                        r["by"][who or "?"] = max(0, r["by"].get(who or "?", 0) - units)
            self._write(data)
            return more

    def report(self):
        return self._read()
