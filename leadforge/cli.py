"""leadforge command line.

  leadforge providers                         which services have keys set, and their balances
  leadforge run PROFILE.json OUT_DIR          firms -> people -> rows (CSV) under the profile's caps
  leadforge bakeoff PEOPLE.csv OUT_DIR --finders a,b --verifiers c,d [--cap N]
  leadforge demo OUT_DIR                      the whole pipeline on built-in sample data, no keys, no network
"""
import argparse
import json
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
    print(json.dumps(pipeline.run(json.load(open(a.profile)), a.out), indent=1))


def cmd_bakeoff(a):
    people = bakeoff.read_people(a.people)
    finders, verifiers = [x for x in a.finders.split(",") if x], [x for x in a.verifiers.split(",") if x]
    caps = {s: a.cap for s in finders + verifiers} if a.cap else {}
    sc, finds, checks, spend = bakeoff.run(people, finders, verifiers, budget=Budget(caps))
    json.dump({"score": sc, "finds": finds, "checks": checks, "spend": spend}, open(a.out.rstrip("/") + "/bakeoff.json", "w"), indent=1)
    print(json.dumps(sc, indent=1))


def cmd_demo(a):
    from .demo import run_demo
    print(json.dumps(run_demo(a.out), indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="leadforge")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("providers").set_defaults(fn=cmd_providers)
    r = sub.add_parser("run"); r.add_argument("profile"); r.add_argument("out"); r.set_defaults(fn=cmd_run)
    b = sub.add_parser("bakeoff"); b.add_argument("people"); b.add_argument("out")
    b.add_argument("--finders", default=""); b.add_argument("--verifiers", default=""); b.add_argument("--cap", type=float)
    b.set_defaults(fn=cmd_bakeoff)
    d = sub.add_parser("demo"); d.add_argument("out"); d.set_defaults(fn=cmd_demo)
    a = ap.parse_args(argv)
    try:
        a.fn(a)
    except MissingKey as e:
        sys.exit(f"missing key: {e}")


if __name__ == "__main__":
    main()
