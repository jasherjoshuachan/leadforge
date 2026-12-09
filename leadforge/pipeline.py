"""The pipeline: firms -> people -> (optional) emails -> rows.

Safety rules (from the 10 Dec 2026 review):
  * the budget is strict: every service a run will use must have a cap in the profile, checked before any call;
  * every service is checked up front (exists, can do the job, key set), so a typo never costs credits;
  * one failed call is logged and skipped, never the whole run; rows are written as they are found.
"""
import csv
import json
import os
import re
import time

from .budget import Budget, CapReached
from .http import Transport, HTTPError
from .keys import MissingKey
from .models import as_dict
from .providers import ALL, hunter
from . import plugins

ACRONYMS = {"ceo", "coo", "cfo", "cio", "evp", "svp", "vp"}
SUFFIX_WORDS = {"jr", "sr", "ii", "iii", "iv", "md", "phd", "cpa", "mba", "esq", "pe", "cfa", "cpm", "ccim"}
COLS = ["name", "title", "firm", "domain", "state", "linkedin", "email", "email_status", "email_verdict", "source", "evidence"]
KEYS = {"hunter": ("HUNTER_API_KEY",), "serpapi": ("SERPAPI_API_KEY",), "tavily": ("TAVILY_API_KEY",),
        "firecrawl": ("FIRECRAWL_API_KEY",), "snov": ("SNOV_CLIENT_ID", "SNOV_CLIENT_SECRET"), "skrapp": ("SKRAPP_API_KEY",),
        "tomba": ("TOMBA_API_KEY", "TOMBA_SECRET"), "icypeas": ("ICYPEAS_API_KEY",), "kickbox": ("KICKBOX_API_KEY",),
        "emailable": ("EMAILABLE_API_KEY",), "quickemailverification": ("QUICKEMAILVERIFICATION_API_KEY",)}


class ProfileError(Exception):
    pass


def _title(t):
    return " ".join(w.upper() if w.lower() in ACRONYMS else w.capitalize() if w.islower() else w for w in (t or "").split())


def split_name(name):
    """'Jane Doe, CPA' -> ('Jane', 'Doe'); 'John Smith Jr.' -> ('John', 'Smith'); blank or one word -> None."""
    words = [w for w in re.split(r"\s+", (name or "").split(",")[0].strip()) if w]
    while words and words[0].lower().strip(".") in ("dr", "mr", "mrs", "ms", "prof"):
        words.pop(0)
    while len(words) > 2 and words[-1].lower().strip(".") in SUFFIX_WORDS:
        words.pop()
    if len(words) < 2:
        return None
    return words[0], words[-1]


def check_profile(profile, env_check=True):
    """Every service the profile will use must exist, do the job, have a cap, and (optionally) have its key."""
    uses = [("hunter_discover", "hunter", "firms"), ("people", profile.get("people_service", "tavily"), "people")]
    if profile.get("email_finder"):
        uses.append(("email_find", profile["email_finder"], "email_find"))
    if profile.get("email_verifier"):
        uses.append(("email_verify", profile["email_verifier"], "email_verify"))
    caps = profile.get("caps") or {}
    problems = []
    if not isinstance(profile.get("states"), list) or not profile["states"]:
        problems.append("states: give a non-empty list such as [\"TX\"]")
    for step, svc, cap in uses:
        if svc not in ALL:
            problems.append(f"{step}: unknown service '{svc}'")
            continue
        if cap not in ALL[svc].CAPABILITIES:
            problems.append(f"{step}: '{svc}' cannot do {cap}")
        cap_key = "hunter_discover" if step == "hunter_discover" else svc
        if cap_key not in caps:
            problems.append(f"{step}: no cap for '{cap_key}' in caps")
        if env_check:
            missing = [k for k in KEYS.get(svc, ()) if not os.environ.get(k, "").strip()]
            if missing:
                problems.append(f"{step}: key not set ({', '.join(missing)})")
    if problems:
        raise ProfileError("; ".join(problems))


def run(profile, out_dir, http=None, log=print, env_check=True):
    check_profile(profile, env_check)
    os.makedirs(out_dir, exist_ok=True)
    http = http or Transport()
    hooks = plugins.load()
    budget = Budget(profile.get("caps"), log_path=os.path.join(out_dir, "spend.jsonl"), strict=True)
    errors = []

    def call(fn, *a, soft_cap=False, **kw):
        try:
            return fn(*a, http=http, budget=budget, **kw)
        except CapReached as e:
            log(str(e)); errors.append(str(e))
            if soft_cap:
                return "capped"
            raise
        except (HTTPError, MissingKey, OSError, ValueError, KeyError, AttributeError) as e:
            msg = f"{getattr(fn, '__module__', '')}.{getattr(fn, '__name__', '')}: {str(e)[:160]}"
            log(msg); errors.append(msg)
            return None

    firms = []
    try:
        for st in profile["states"]:
            got = call(hunter.discover, st, tuple(profile.get("headcounts", hunter.HEADCOUNTS[3:])), profile.get("industry"))
            if got:
                log(f"{st}: {got[1]} firms, {len(got[0])} returned")
                firms += got[0]
    except CapReached:
        pass
    firms = [f for f in hooks["filter_firms"](firms, profile) if not hooks["already_seen"](f)][: profile.get("max_firms", 20)]
    svc = ALL[profile.get("people_service", "tavily")]
    finder = ALL.get(profile.get("email_finder") or "")
    verifier = ALL.get(profile.get("email_verifier") or "")
    path = os.path.join(out_dir, "candidates.csv")
    n = 0
    verifier_capped = False
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        try:
            for f in firms:
                cands = call(svc.people, f.name, titles=profile["titles_query"]) if profile.get("titles_query") else call(svc.people, f.name)
                if not cands:
                    continue
                cands = [p for p in cands if not hooks["already_seen"](p)]     # drop seen people BEFORE the per-firm cap
                for p in hooks["vet_people"](cands, f, profile):
                    p.domain = f.domain
                    p.linkedin = re.sub(r"^https?://[a-z]{2,3}\.linkedin\.com", "https://www.linkedin.com", p.linkedin.rstrip("/"))
                    p.title = _title(p.title)
                    p.evidence = " ".join(p.evidence.split())[:400]
                    row = as_dict(p)
                    row["state"] = f.state
                    nm = split_name(p.name)
                    if finder and nm:
                        e = call(finder.find_email, nm[0], nm[1], f.domain, soft_cap=True)
                        if e == "capped":
                            row["email_status"] = "skipped (cap)"
                            finder = None                      # stop calling it; keep finding people
                        elif e:
                            row["email"], row["email_status"] = e.email or "", e.status
                            if e.email and verifier:
                                v = call(verifier.verify, e.email, soft_cap=True)
                                if v == "capped":
                                    row["email_verdict"] = "skipped (cap)"
                                    verifier, verifier_capped = None, True
                                else:
                                    row["email_verdict"] = v.verdict if v else "error"
                            elif e.email and verifier_capped:
                                row["email_verdict"] = "skipped (cap)"
                    w.writerow(row)
                    fh.flush()
                    n += 1
        except CapReached:
            pass
    report = {"at": time.strftime("%Y-%m-%d %H:%M"), "engine": hooks["engine"] or "basic", "firms": len(firms),
              "candidates": n, "errors": errors, "spend": budget.report(), "file": path}
    with open(os.path.join(out_dir, "report.json"), "w") as fh:
        json.dump(report, fh, indent=1)
    return report
