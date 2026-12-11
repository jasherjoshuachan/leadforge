"""leadforge command line.

  leadforge providers                         which services have keys set, and their balances
  leadforge run PROFILE.json OUT_DIR          firms -> people -> rows (CSV) under the profile's caps
  leadforge bakeoff PEOPLE.csv OUT_DIR --finders a,b --verifiers c,d [--cap N]
  leadforge demo OUT_DIR                      the whole pipeline on built-in sample data, no keys, no network
  leadforge records download SOURCE DATA_DIR  fetch a public-record file (form5500, osha300a, cslb, tdlr)
  leadforge records firms DATA_DIR OUT.csv --states TX,OH --naics 531 --min-staff 150 [--licences cslb,tdlr] [--websites N]
                                              companies from those files, sized, joined, optionally with websites (searxng)
"""
import argparse
import json
import os
import sys

from . import pipeline, bakeoff
from .budget import Budget
from .keys import MissingKey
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
    src = records.SOURCES[a.source]
    if a.source == "form5500":
        print(src.download(a.data_dir, _csv_list(a.years) or ["2024"]))
    elif a.source == "osha300a":
        print(src.download(a.data_dir, a.url or src.URL))
    elif a.source == "cslb":
        print(src.download(a.data_dir, a.classification))
    else:
        print(src.download(a.data_dir))


def cmd_records_firms(a):
    import glob
    from . import records
    from .budget import CapReached
    from .providers import searxng
    states, codes = [s.upper() for s in _csv_list(a.states)], _csv_list(a.naics)
    sized = []
    years = _csv_list(a.years)
    if years:
        sized.append(records.form5500.firms(a.data_dir, years, states, codes))
    oshas = sorted(glob.glob(os.path.join(a.data_dir, "osha300a", "*.csv")))
    if a.osha_year and oshas:
        sized.append(records.osha300a.firms(oshas[-1], a.osha_year, states, codes))
    lic = []
    for name in _csv_list(a.licences):
        if name == "cslb":
            lic.append(records.cslb.firms(os.path.join(a.data_dir, "cslb", a.classification.lower() + "_by_county.csv"), a.classification))
        elif name == "tdlr":
            lic.append(records.tdlr.firms(os.path.join(a.data_dir, "tdlr", "ltairref.csv")))
        else:
            sys.exit(f"unknown licence list: {name} (cslb, tdlr)")
    firms = records.combine(sized, lic, keep_unsized=a.keep_unsized)
    firms = [f for f in firms if (not states or f.state in states) and (f.staff >= a.min_staff or (a.keep_unsized and not f.staff))]
    firms.sort(key=lambda f: -f.staff)
    found = 0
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


def main(argv=None):
    ap = argparse.ArgumentParser(prog="leadforge")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("providers").set_defaults(fn=cmd_providers)
    r = sub.add_parser("run"); r.add_argument("profile"); r.add_argument("out"); r.set_defaults(fn=cmd_run)
    b = sub.add_parser("bakeoff"); b.add_argument("people"); b.add_argument("out")
    b.add_argument("--finders", default=""); b.add_argument("--verifiers", default=""); b.add_argument("--cap", type=float, required=True, help="calls allowed per service in this bake-off")
    b.set_defaults(fn=cmd_bakeoff)
    d = sub.add_parser("demo"); d.add_argument("out"); d.set_defaults(fn=cmd_demo)
    rec = sub.add_parser("records").add_subparsers(dest="what", required=True)
    rd = rec.add_parser("download"); rd.add_argument("source", choices=["form5500", "osha300a", "cslb", "tdlr"]); rd.add_argument("data_dir")
    rd.add_argument("--years", default="2024", help="form5500 form years, e.g. 2024,2025"); rd.add_argument("--url", help="osha300a file URL")
    rd.add_argument("--classification", default="C-20", help="cslb licence class"); rd.set_defaults(fn=cmd_records_download)
    rf = rec.add_parser("firms"); rf.add_argument("data_dir"); rf.add_argument("out")
    rf.add_argument("--states", default=""); rf.add_argument("--naics", default="", help="NAICS prefixes, e.g. 531,2361")
    rf.add_argument("--min-staff", type=int, default=0); rf.add_argument("--years", default="2024", help="form5500 years ('' to skip)")
    rf.add_argument("--osha-year", default="2024", help="osha300a filing year ('' to skip)")
    rf.add_argument("--licences", default="", help="cslb,tdlr: add phone, address and licence holder")
    rf.add_argument("--classification", default="C-20"); rf.add_argument("--keep-unsized", action="store_true")
    rf.add_argument("--websites", type=int, default=0, help="find up to N websites with searxng (one search each)")
    rf.set_defaults(fn=cmd_records_firms)
    a = ap.parse_args(argv)
    try:
        a.fn(a)
    except MissingKey as e:
        sys.exit(f"missing key: {e}")


if __name__ == "__main__":
    main()
