"""Hard per-run caps. A call is refused BEFORE it is sent once its service's cap is used up.

strict=True (what `leadforge run` and `leadforge bakeoff` use): a service with no cap is refused, so
forgetting a cap can never mean "unlimited". Caps live only in the run's config; nothing refills them.
Every spend is logged so a run can report credits used against leads kept.
"""
import json
import time
from collections import Counter


class CapReached(Exception):
    pass


class Budget:
    def __init__(self, caps=None, log_path=None, strict=False, ledger=None, monthly_caps=None, who="", share=None):
        self.caps = dict(caps or {})          # {"serpapi": 40, "tavily": 100, ...}
        self.strict = strict
        self.ledger = ledger                  # leadforge.ledger.Ledger shared across runs and campaigns, or None
        self.monthly_caps = dict(monthly_caps or {})
        self.who = who
        self.share = None if share is None else dict(share)   # this campaign's part of the month; a service not in it gets 0
        self.used = Counter()
        self.log_path = log_path

    def spend(self, service, units=1.0, what=""):
        cap = self.caps.get(service)
        if cap is None and self.strict:
            raise CapReached(f"{service}: no cap set for this run (set caps.{service}; 0 means do not use)")
        if cap is not None and self.used[service] + units > cap:
            raise CapReached(f"{service}: cap {cap} reached ({self.used[service]} used)")
        if self.ledger is not None:
            mine = None if self.share is None else float(self.share.get(service, 0))
            ok, before = self.ledger.try_spend(service, units, self.monthly_caps.get(service), self.who, who_cap=mine)
            if not ok and getattr(self.ledger, "last_refusal", None) == "share":
                raise CapReached(f"{service}: {self.who}'s share of the month ({mine:g}) reached ({before:g} used by it)")
            if not ok:
                raise CapReached(f"{service}: monthly cap {self.monthly_caps.get(service)} reached ({before} used this month, all campaigns)")
        self.used[service] += units
        if self.log_path:
            with open(self.log_path, "a") as f:
                f.write(json.dumps({"at": time.time(), "service": service, "units": units, "what": what}) + "\n")

    def left(self, service):
        cap = self.caps.get(service)
        return None if cap is None else cap - self.used[service]

    def report(self):
        return {s: {"used": self.used[s], "cap": self.caps.get(s)} for s in sorted(set(self.used) | set(self.caps))}
