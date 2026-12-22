"""leadforge command line.

  leadforge providers                         which services have keys set, and their balances
  leadforge run PROFILE.json OUT_DIR          firms -> people -> rows (CSV) under the profile's caps
  leadforge bakeoff PEOPLE.csv OUT_DIR --finders a,b --verifiers c,d [--cap N]
  leadforge bench TRUTH.json ARM.json... [--segment S] [--pool]   scoreboard of people sources against a hand-checked key
  leadforge demo OUT_DIR                      the whole pipeline on built-in sample data, no keys, no network
  leadforge records download SOURCE DATA_DIR  fetch a public-record file (form5500, osha300a, cslb, tdlr, orccb, iaccr, ctlicence, vadpor,
                                              overture with --overture-states VA,FL --overture-categories hvac_service,plumbing)
  leadforge records refresh DATA_DIR [--sources cslb,tdlr,txentity] [--max-age-days 7] [--force]   weekly cache of the licence files
                                              (--sources overture adds the Overture Maps website listings, at most monthly; needs duckdb)
  leadforge records firms DATA_DIR OUT.csv --states TX,OH --naics 531 --min-staff 150 [--licences cslb,tdlr] [--websites N]
  leadforge records firms DATA_DIR OUT.csv --states TX,CA --min-staff 30 --licences cslb,tdlr --licence-first [--licence-dir DIR]
                                              companies from those files, sized, joined, optionally with websites (searxng)
"""
import argparse
import json
import os
import sys

from . import pipeline, bakeoff
from .budget import Budget
from .keys import MissingKey, env_name
from .pipeline import KEYS
from .providers import ALL


def cmd_providers(_):
    for name, mod in sorted(ALL.items()):
        line = f"{name:24} {','.join(mod.CAPABILITIES):28}"
        try:
            bal = mod.balance() if hasattr(mod, "balance") else "-"
            line += f" key set, balance: {bal}"
        except MissingKey as e:
            line += f" no key ({e})"
        except Exception as e:  # a balance endpoint being down must not stop the listing
            line += f" key set, balance unavailable: {str(e)[:60]}"
        print(line)
        for acct in _more_accounts(name):
            try:
                bal = mod.balance(account=acct) if hasattr(mod, "balance") else "-"
                print(f"{'':24} {'':28} account {acct}: key set, balance: {bal}")
            except Exception as e:  # noqa: BLE001 - same as above
                print(f"{'':24} {'':28} account {acct}: key set, balance unavailable: {str(e)[:60]}")


def _more_accounts(name):
    """2, 3 ... for each extra free account of a service whose key is set (NAME_2, NAME_3)."""
    names, n = KEYS.get(name), 2
    while names and name not in pipeline.NO_ACCOUNTS and all(os.environ.get(env_name(k, n), "").strip() for k in names):
        yield n
        n += 1


def cmd_run(a):
    from .profiles import load
    try:
        profile = load(a.profile)
    except (OSError, ValueError) as e:
        sys.exit(f"profile problem, nothing was spent: {e}")
    try:
        print(json.dumps(pipeline.run(profile, a.out), indent=1))
    except pipeline.ProfileError as e:
        sys.exit(f"profile problem, nothing was spent: {e}")


def cmd_bakeoff(a):
    people = bakeoff.read_people(a.people)
    finders, verifiers = [x for x in a.finders.split(",") if x], [x for x in a.verifiers.split(",") if x]
    bad = [s for s in finders if s not in ALL or "email_find" not in ALL[s].CAPABILITIES]
    bad += [s for s in verifiers if s not in ALL or "email_verify" not in ALL[s].CAPABILITIES]
    if bad:
        sys.exit("not a finder/verifier: " + ", ".join(bad))
    os.makedirs(a.out, exist_ok=True)
    caps = {s: a.cap for s in finders + verifiers}
    sc, finds, checks, spend = bakeoff.run(people, finders, verifiers, budget=Budget(caps, strict=True))
    with open(os.path.join(a.out, "bakeoff.json"), "w") as fh:
        json.dump({"score": sc, "finds": finds, "checks": checks, "spend": spend}, fh, indent=1)
    print(json.dumps(sc, indent=1))


def cmd_demo(a):
    from .demo import run_demo
    print(json.dumps(run_demo(a.out), indent=1))


def _csv_list(v):
    return [x.strip() for x in (v or "").split(",") if x.strip()]


def cmd_records_download(a):
    from . import records
    src = records.SOURCES.get(a.source)
    if a.source == "form5500":
        print(src.download(a.data_dir, _csv_list(a.years) or ["2024"]))
    elif a.source == "osha300a":
        print(src.download(a.data_dir, a.url or src.URL))
    elif a.source == "cslb":
        print(src.download(a.data_dir, a.classification))
    elif a.source == "cslb-personnel":
        print(records.cslb.download_personnel(a.data_dir))
    elif a.source == "overture":
        from .records import overture, _files
        try:
            print(overture.download(a.data_dir, _csv_list(a.overture_states), _csv_list(a.overture_categories)))
        except (ValueError, _files.DownloadError) as e:
            sys.exit(str(e))
        print(overture.summary(a.data_dir), file=sys.stderr)
    else:
        print(src.download(a.data_dir))


def cmd_records_refresh(a):
    from . import records
    from .records import cache
    names = _csv_list(a.sources) or list(cache.DEFAULT_SOURCES)
    opts = {}
    if _csv_list(a.overture_states) or _csv_list(a.overture_categories):
        opts["overture"] = {"states": _csv_list(a.overture_states), "categories": _csv_list(a.overture_categories)}
    try:
        res = cache.refresh(a.data_dir, names, a.max_age_days, a.force, log=lambda m: print(m, file=sys.stderr), options=opts)
    except ValueError as e:
        sys.exit(str(e))
    print(json.dumps(res, indent=1))
    if "overture" in res:
        from .records import overture
        r = res["overture"]
        print(f"overture: {r['status']}. " + overture.summary(a.data_dir) + (f" ({r['error']})" if r.get("error") else ""), file=sys.stderr)
    if not all(r["have_file"] for r in res.values() if not r.get("manual")):
        sys.exit("records refresh: no file for " + ", ".join(n for n, r in res.items() if not r["have_file"] and not r.get("manual")))


def cmd_records_firms(a):
    from . import records
    from .budget import CapReached
    from .providers import searxng
    stats = {}
    try:
        firms = records.build(a.data_dir, _csv_list(a.states), _csv_list(a.naics), a.min_staff, _csv_list(a.years), a.osha_year,
                              _csv_list(a.licences), a.classification, a.keep_unsized, a.require_licence, 0, a.licence_first,
                              a.licence_dir, records.TRADE_CODES, a.entity_age, stats)
    except (OSError, ValueError) as e:
        sys.exit(str(e))
    found = 0
    if a.licence_first:
        print(json.dumps(stats, indent=1, sort_keys=True), file=sys.stderr)
    if a.websites:
        budget = Budget({"searxng": a.websites}, strict=True)
        for f in firms:
            try:
                f.domain, _strength = searxng.website(f.name, f.city, f.state, budget=budget)
            except CapReached:
                break
            except Exception as e:  # one failed search never loses the list
                print(f"website {f.name}: {str(e)[:120]}", file=sys.stderr)
            found += bool(f.domain)
    records.write_csv(firms, a.out)
    print(json.dumps({"firms": len(firms), "with_website": found, "file": a.out}, indent=1))


def cmd_bench(a):
    from . import bench
    return bench.main([a.truth, *a.arms] + (["--segment", a.segment] if a.segment else []) + (["--pool"] if a.pool else []))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="leadforge")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("providers").set_defaults(fn=cmd_providers)
    r = sub.add_parser("run"); r.add_argument("profile"); r.add_argument("out"); r.set_defaults(fn=cmd_run)
    b = sub.add_parser("bakeoff"); b.add_argument("people"); b.add_argument("out")
    b.add_argument("--finders", default=""); b.add_argument("--verifiers", default=""); b.add_argument("--cap", type=float, required=True, help="calls allowed per service in this bake-off")
    b.set_defaults(fn=cmd_bakeoff)
    be = sub.add_parser("bench"); be.add_argument("truth"); be.add_argument("arms", nargs="+")
    be.add_argument("--segment", default=None); be.add_argument("--pool", action="store_true"); be.set_defaults(fn=cmd_bench)
    d = sub.add_parser("demo"); d.add_argument("out"); d.set_defaults(fn=cmd_demo)
    rec = sub.add_parser("records").add_subparsers(dest="what", required=True)
    rd = rec.add_parser("download"); rd.add_argument("source", choices=["form5500", "osha300a", "cslb", "cslb-personnel", "tdlr", "txentity", "orccb", "iaccr", "ctlicence", "vadpor", "overture"]); rd.add_argument("data_dir")
    rd.add_argument("--years", default="2024", help="form5500 form years, e.g. 2024,2025"); rd.add_argument("--url", help="osha300a file URL")
    rd.add_argument("--classification", default="C-20", help="cslb licence class")
    rd.add_argument("--overture-states", default="", help="overture: states to list, e.g. VA,FL")
    rd.add_argument("--overture-categories", default="", help="overture: place categories, e.g. hvac_service,plumbing,contractor")
    rd.set_defaults(fn=cmd_records_download)
    rr = rec.add_parser("refresh"); rr.add_argument("data_dir"); rr.add_argument("--sources", default="", help="default cslb,tdlr,txentity (also cslb-personnel, overture)")
    rr.add_argument("--overture-states", default="", help="overture: states to hold (added to those already held)")
    rr.add_argument("--overture-categories", default="", help="overture: place categories to hold (added to those already held)")
    rr.add_argument("--max-age-days", type=float, default=7); rr.add_argument("--force", action="store_true"); rr.set_defaults(fn=cmd_records_refresh)
    rf = rec.add_parser("firms"); rf.add_argument("data_dir"); rf.add_argument("out")
    rf.add_argument("--states", default=""); rf.add_argument("--naics", default="", help="NAICS prefixes, e.g. 531,2361")
    rf.add_argument("--min-staff", type=int, default=0); rf.add_argument("--years", default="2024", help="form5500 years ('' to skip)")
    rf.add_argument("--osha-year", default="2024", help="osha300a filing year ('' to skip)")
    rf.add_argument("--licences", default="", help="cslb,tdlr,orccb,fldbpr,iaccr,ctlicence,vadpor: add phone, address and licence holder")
    rf.add_argument("--classification", default="C-20"); rf.add_argument("--keep-unsized", action="store_true")
    rf.add_argument("--require-licence", action="store_true", help="keep only firms a licence list confirmed")
    rf.add_argument("--licence-first", action="store_true", help="start from the licence lists; each needs a Form 5500 / OSHA size or is dropped")
    rf.add_argument("--licence-dir", default=None, help="where cslb/, tdlr/, txentity/ are (default DATA_DIR)")
    rf.add_argument("--entity-age", action="store_true", help="Texas firms with no licence date: use the entity charter date (txentity)")
    rf.add_argument("--websites", type=int, default=0, help="find up to N websites with searxng (one search each)")
    rf.set_defaults(fn=cmd_records_firms)
    a = ap.parse_args(argv)
    try:
        a.fn(a)
    except MissingKey as e:
        sys.exit(f"missing key: {e}")


if __name__ == "__main__":
    main()
