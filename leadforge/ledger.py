"""Monthly credit ledger, shared by every campaign and every run that points at the same ledger directory.

Free tiers are monthly. Per-run caps alone let several campaigns drain a month between them, so each profile can
set `monthly_caps` and `ledger_dir`; Budget then refuses a call once the month's total for that service would pass
its monthly cap. The ledger is one small JSON file per month, updated under a lock after every spend.

A profile may also split each month between its campaigns (`monthly_share`, see pipeline.share_for): then a campaign
is refused once its own part of the month is used, even while the service's monthly total still has room.
"""
import fcntl
import json
import os
import time
from contextlib import contextmanager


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
        campaign's own share of the month. Returns (ok, used_before); a refusal by the share sets self.last_refusal."""
        self.last_refusal = None
        with self._locked():
            data = self._read()
            row = data.setdefault(service, {"used": 0, "by": {}})
            before = float(row["used"])
            if cap is not None and before + units > cap:
                self.last_refusal = "month"
                return False, before
            mine = float(row["by"].get(who or "?", 0))
            if who_cap is not None and mine + units > who_cap:
                self.last_refusal = "share"
                return False, mine
            row["used"] = before + units
            row["by"][who or "?"] = row["by"].get(who or "?", 0) + units
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(data, f, indent=1)
            os.replace(tmp, self.path)
            return True, before

    def report(self):
        return self._read()
