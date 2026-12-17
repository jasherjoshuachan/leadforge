"""Benchmark scoreboard: how well each people source finds a firm's real leaders, measured against a hand-checked answer key.

Answer key (truth.json), kept private because it holds people's names:

    {"firms": {"re001": {"segment": "real_estate", "name": "Acme Homes",
                         "leaders": [{"name": "Ann Bee", "title": "CEO"}],          # current top decision-makers, checked by hand
                         "not_leaders": [{"name": "Cy Dee", "why": "left in 2023"},      # names a tool gave that are wrong
                                         {"name": "Di Eff", "why": "unproven: no page names her role"}]}}}

Arm file (arm-<name>.json), one per tool run on the same firms:

    {"arm": "teampage", "rows": [{"id": "re001", "name": "Ann Bee", "title": "CEO"}], "paid_credits": 0}

A not_leaders entry whose why starts with "unproven" is counted apart (the checker could prove it neither way), never as
wrong. A name an arm gives that the key has in neither list is "unjudged": the scoreboard refuses to print until a person judges
it (``pool`` lists them), so a new tool can never score well by naming people nobody checked. Leaders are counted once per
firm however many times an arm repeats them.
"""
import json
import re
import sys
import unicodedata

HONORIFICS = {"mr", "mrs", "ms", "dr", "prof", "sir"}
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "mba", "cpa", "pe", "phd", "esq", "cfa", "ccim", "leed", "ap", "md", "jd", "pmp", "cpm"}


def name_key(name):
    """(first, last) of a person's name, lower case, accents, honorifics, credentials and middle names dropped."""
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)|\".*?\"", " ", s)                      # nicknames in brackets or quotes
    parts = s.split(",")
    if len(parts) > 1 and all(w.strip(". ") in SUFFIXES for p in parts[1:] for w in p.split()):
        s = parts[0]                                               # "Ann Bee, CPA, MBA" -> "Ann Bee"
    words = [w.strip("'-") for w in re.findall(r"[a-z][a-z'\-]*", s)]
    words = [w for w in words if w.strip("'-") not in HONORIFICS | SUFFIXES and len(w.strip("'-")) > 1]
    if not words:
        return ("", "")
    return (words[0], words[-1])


def same_person(a, b):
    """Same last name, and the same first name or one a short form of the other (Rob / Robert, Jim / Jimmy)."""
    (fa, la), (fb, lb) = name_key(a), name_key(b)
    if not la or la != lb:
        return False
    return fa == fb or (min(len(fa), len(fb)) >= 3 and (fa.startswith(fb) or fb.startswith(fa)))


def _find(name, people):
    return next((p for p in people if same_person(name, p["name"])), None)


def judge(arm, truth):
    """Per-firm verdicts for one arm: right, wrong and unproven (firm id -> names, each once) and unjudged [(id, name)]."""
    right, wrong, unproven, unjudged = {}, {}, {}, []
    for r in arm["rows"]:
        firm = truth["firms"].get(r["id"])
        if firm is None:
            continue                                              # a firm outside the key is not scored
        hit = _find(r["name"], firm.get("leaders", []))
        if hit:
            right.setdefault(r["id"], set()).add(hit["name"])
        elif _find(r["name"], firm.get("not_leaders", [])):
            miss = _find(r["name"], firm["not_leaders"])
            into = unproven if (miss.get("why") or "").lower().startswith("unproven") else wrong
            into.setdefault(r["id"], set()).add(name_key(miss["name"]))
        elif (r["id"], r["name"]) not in unjudged:
            unjudged.append((r["id"], r["name"]))
    return {"right": right, "wrong": wrong, "unproven": unproven, "unjudged": unjudged}


def score(arm, truth, segment=None):
    """One scoreboard line: firms, leaders in the key, leaders found, firms with one found, wrong people, precision,
    paid credits and paid credits per right lead."""
    ids = {i for i, f in truth["firms"].items() if segment in (None, f.get("segment"))}
    v = judge(arm, truth)
    if v["unjudged"]:
        raise ValueError(f"{arm['arm']}: {len(v['unjudged'])} names not judged yet, e.g. {v['unjudged'][:3]}")
    leaders = sum(len(truth["firms"][i].get("leaders", [])) for i in ids)
    found = sum(len(v["right"].get(i, ())) for i in ids)
    wrong = sum(len(v["wrong"].get(i, ())) for i in ids)
    unproven = sum(len(v["unproven"].get(i, ())) for i in ids)
    credits = arm.get("paid_credits", 0) or 0
    return {"arm": arm["arm"], "segment": segment or "all", "firms": len(ids), "leaders": leaders, "found": found,
            "recall": round(found / leaders, 3) if leaders else 0.0,
            "firms_hit": sum(1 for i in ids if v["right"].get(i)), "wrong": wrong, "unproven": unproven,
            "precision": round(found / (found + wrong), 3) if found + wrong else 0.0,
            "paid_credits": credits, "credits_per_lead": round(credits / found, 2) if found else None}


def pool(arms, truth):
    """Every (firm id, name) some arm gave that the key has not judged: the list a person checks by hand."""
    out = []
    for a in arms:
        for item in judge(a, truth)["unjudged"]:
            if not any(item[0] == o[0] and same_person(item[1], o[1]) for o in out):
                out.append(item)
    return out


def markdown(lines):
    head = ("| Source | Leaders found | Firms with a leader | Wrong people | Unproven | Precision | Paid credits per right lead |\n"
            "|---|---|---|---|---|---|---|\n")
    body = ""
    for s in sorted(lines, key=lambda s: (-s["found"], s["wrong"])):
        cpl = "0" if s["paid_credits"] == 0 else ("n/a" if s["credits_per_lead"] is None else str(s["credits_per_lead"]))
        body += (f"| {s['arm']} | {s['found']} of {s['leaders']} ({s['recall']:.0%}) | {s['firms_hit']} of {s['firms']} | "
                 f"{s['wrong']} | {s['unproven']} | {s['precision']:.0%} | {cpl} |\n")
    return head + body


def _load(path):
    with open(path) as fh:
        return json.load(fh)


def main(argv):
    """python3 -m leadforge bench TRUTH.json ARM.json... [--segment S] [--pool]"""
    seg = None
    if "--segment" in argv:
        i = argv.index("--segment"); seg = argv[i + 1]; argv = argv[:i] + argv[i + 2:]
    want_pool = "--pool" in argv
    argv = [a for a in argv if a != "--pool"]
    truth, arms = _load(argv[0]), [_load(p) for p in argv[1:]]
    if want_pool:
        for i, n in pool(arms, truth):
            print(f"{i}\t{n}")
        return 0
    print(markdown([score(a, truth, seg) for a in arms]), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
