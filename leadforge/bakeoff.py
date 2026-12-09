"""Bake-off: run several email finders on the same people, then several verifiers on every address found,
and score each service on the same sample. Input: CSV with first,last,domain[,firm,title].

Scores
  finder:   found %, deliverable % (by the verifiers' majority), agreement with the other finders
  verifier: unknown %, agreement with the majority, verdict on the control addresses (made-up mailboxes)
"""
import csv
import json
import os
import random
import string
from collections import Counter, defaultdict

from .budget import Budget, CapReached
from .http import Transport, HTTPError
from .providers import ALL


def _control(domain, rnd):
    return "zz" + "".join(rnd.choice(string.ascii_lowercase) for _ in range(10)) + "@" + domain


def run(people, finders, verifiers, budget=None, controls=2, seed=7, http=None, log=print):
    http = http or Transport()
    budget = budget or Budget()
    rnd = random.Random(seed)
    from .pipeline import KEYS
    missing = [k for s in finders + verifiers for k in KEYS.get(s, ()) if not os.environ.get(k, "").strip()]
    if missing and type(http) is Transport:          # check every key before the first paid call
        from .keys import MissingKey
        raise MissingKey(", ".join(missing))
    finds = []
    for p in people:
        for f in finders:
            try:
                r = ALL[f].find_email(p["first"], p["last"], p["domain"], http=http, budget=budget)
            except CapReached as e:
                r = None; log(f"cap: {e}")
            except (HTTPError, KeyError, ValueError, OSError, AttributeError) as e:
                r = None; log(f"{f} error: {str(e)[:120]}")
            finds.append({"person": f"{p['first']} {p['last']}", "domain": p["domain"], "finder": f,
                          "email": (r.email or "").lower() if r else "", "status": r.status if r else "error",
                          "confidence": r.confidence if r else None, "raw": r.raw_status if r else ""})
            log(f"{f:10} {p['first']} {p['last']} @{p['domain']}: {finds[-1]['status']} {finds[-1]['email']}")
    emails = sorted({x["email"] for x in finds if x["email"]})
    ctrl = [_control(d, rnd) for d in sorted({p["domain"] for p in people})[:controls]]
    checks = []
    for e in emails + ctrl:
        for v in verifiers:
            try:
                r = ALL[v].verify(e, http=http, budget=budget)
                verdict, raw = r.verdict, r.raw_status
            except CapReached as ex:
                verdict, raw = "skipped", str(ex)
            except (HTTPError, KeyError, ValueError, OSError, AttributeError) as ex:
                verdict, raw = "error", str(ex)[:120]
            checks.append({"email": e, "control": e in ctrl, "verifier": v, "verdict": verdict, "raw": raw})
            log(f"{v:22} {e}: {verdict}")
    return score(people, finds, checks, finders, verifiers), finds, checks, budget.report()


def score(people, finds, checks, finders, verifiers):
    by_email = defaultdict(dict)
    for c in checks:
        by_email[c["email"]][c["verifier"]] = c["verdict"]
    def majority(e):
        vs = [v for v in by_email.get(e, {}).values() if v in ("deliverable", "undeliverable", "risky")]
        if not vs:
            return "unknown"
        top, n = Counter(vs).most_common(1)[0]
        return top if n * 2 > len(vs) else "split"
    out = {"finders": {}, "verifiers": {}, "people": len(people)}
    per_person = defaultdict(set)
    for x in finds:
        if x["email"]:
            per_person[(x["person"], x["domain"])].add(x["email"])
    for f in finders:
        rows = [x for x in finds if x["finder"] == f]
        found = [x for x in rows if x["email"]]
        deliv = [x for x in found if majority(x["email"]) == "deliverable"]
        agree = [x for x in found if sum(1 for y in finds if y["email"] == x["email"] and y["finder"] != f) > 0]
        out["finders"][f] = {"asked": len(rows), "found": len(found), "errors": sum(1 for x in rows if x["status"] == "error"),
                             "deliverable_by_majority": len(deliv), "agrees_with_another_finder": len(agree)}
    controls = {c["email"] for c in checks if c["control"]}
    for v in verifiers:
        rows = [c for c in checks if c["verifier"] == v]
        real = [c for c in rows if not c["control"]]
        out["verifiers"][v] = {
            "checked": len(real),
            "unknown_or_error": sum(1 for c in real if c["verdict"] in ("unknown", "error", "skipped")),
            "agrees_with_majority": sum(1 for c in real if c["verdict"] == majority(c["email"])),
            "controls": {c["email"].split("@")[1]: c["verdict"] for c in rows if c["email"] in controls}}
    return out


def read_people(path):
    with open(path) as f:
        return [r for r in csv.DictReader(f) if r.get("first") and r.get("last") and r.get("domain")]
