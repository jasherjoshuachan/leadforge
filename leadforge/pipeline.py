"""The pipeline: firms -> people -> (optional) emails -> rows. Every step goes through the budget,
and the engine hooks (plugins.load) decide what passes."""
import csv
import json
import os
import re
import time

from .budget import Budget, CapReached
from .http import Transport
from .models import as_dict
from .providers import ALL, hunter
from . import plugins


ACRONYMS = {"ceo", "coo", "cfo", "cio", "evp", "svp", "vp"}


def _title(t):
    return " ".join(w.upper() if w.lower() in ACRONYMS else w.capitalize() if w.islower() else w for w in (t or "").split())


def run(profile, out_dir, http=None, log=print):
    """profile (dict): states, headcounts, industry, people_service, per_firm, max_firms, caps, skip_words,
    email_finder (optional), email_verifier (optional)."""
    os.makedirs(out_dir, exist_ok=True)
    http = http or Transport()
    hooks = plugins.load()
    budget = Budget(profile.get("caps"), log_path=os.path.join(out_dir, "spend.jsonl"))
    firms = []
    for st in profile["states"]:
        try:
            got, total = hunter.discover(st, tuple(profile.get("headcounts", hunter.HEADCOUNTS[3:])), profile.get("industry"), http=http, budget=budget)
        except CapReached as e:
            log(str(e)); break
        log(f"{st}: {total} firms, {len(got)} returned")
        firms += got
    firms = [f for f in hooks["filter_firms"](firms, profile) if not hooks["already_seen"](f)][: profile.get("max_firms", 20)]
    svc = ALL[profile.get("people_service", "tavily")]
    rows = []
    for f in firms:
        try:
            cands = svc.people(f.name, http=http, budget=budget)
        except CapReached as e:
            log(str(e)); break
        for p in hooks["vet_people"](cands, f, profile):
            if hooks["already_seen"](p):
                continue
            p.domain, p.extra["state"] = f.domain, f.state
            p.linkedin = re.sub(r"^https?://[a-z]{2,3}\.linkedin\.com", "https://www.linkedin.com", p.linkedin.rstrip("/"))
            p.title = _title(p.title)
            p.evidence = " ".join(p.evidence.split())[:400]
            row = as_dict(p)
            row["state"] = f.state
            if profile.get("email_finder"):
                first, *rest = p.name.split()
                if rest:
                    try:
                        e = ALL[profile["email_finder"]].find_email(first, rest[-1], f.domain, http=http, budget=budget)
                        row["email"], row["email_status"] = e.email or "", e.status
                        if e.email and profile.get("email_verifier"):
                            v = ALL[profile["email_verifier"]].verify(e.email, http=http, budget=budget)
                            row["email_verdict"] = v.verdict
                    except CapReached as ex:
                        log(str(ex))
            rows.append(row)
    path = os.path.join(out_dir, "candidates.csv")
    cols = ["name", "title", "firm", "domain", "state", "linkedin", "email", "email_status", "email_verdict", "source", "evidence"]
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    report = {"at": time.strftime("%Y-%m-%d %H:%M"), "engine": hooks["engine"] or "basic", "firms": len(firms),
              "candidates": len(rows), "spend": budget.report(), "file": path}
    json.dump(report, open(os.path.join(out_dir, "report.json"), "w"), indent=1)
    return report
