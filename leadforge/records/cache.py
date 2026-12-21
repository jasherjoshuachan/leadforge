"""Keep the licence files fresh without hammering the state servers: each file is downloaded at most once per `max_age_days`
(default 7), judged by the file's own modification time, and a failed download keeps the file that is there. A failure
stamp stops a retry for a day, so a job that runs every weekday cannot loop on a broken server.

    leadforge records refresh DATA_DIR [--sources cslb,tdlr,txentity] [--max-age-days 7] [--force]

A list a person saves by hand (fldbpr: its site refuses scripts) is never downloaded: refresh reports it as "manual" with its
age, and `usable` does not count it (a missing or old hand-saved file costs that state's firms, never the whole run).

Files live under DATA_DIR/<source>/ (never in git: they are public records of named businesses and people).
"""
import os
import time

from . import cslb, tdlr, txentity, orccb, fldbpr, iaccr, ctlicence, vadpor, overture, _files

RETRY_AFTER_FAILURE_DAYS = 1
DEFAULT_SOURCES = ("cslb", "tdlr", "txentity")


def _first(x):
    return x[0] if isinstance(x, tuple) else x


# name -> (file under data_dir, download(data_dir) -> path or (path, ...))
REGISTRY = {
    "cslb": ("cslb/c-20_by_county.csv", lambda d: cslb.download(d, "C-20")),
    "cslb-personnel": ("cslb/personnel.csv", cslb.download_personnel),
    "tdlr": ("tdlr/ltairref.csv", tdlr.download),
    "txentity": ("txentity/tx_entities.csv", txentity.download),
    "orccb": ("orccb/or_ccb_hvac.csv", orccb.download),
    "fldbpr": (fldbpr.FILE, None),                    # manual: saved by hand from a browser (see fldbpr)
    "iaccr": ("iaccr/ia_contractors.csv", iaccr.download),
    "ctlicence": ("ctlicence/ct_hvac_contractors.csv", ctlicence.download),
    "vadpor": ("vadpor/va_hvac_contractors.txt", vadpor.download),
    # Overture Maps listings (a website per firm): needs duckdb, and the states and categories asked for (options below)
    "overture": (overture.MANIFEST, overture.download),
}
# Overture publishes once a month, so its files are never refreshed sooner than this, whatever max_age_days says (force overrides).
MIN_AGE_DAYS = {"overture": 28}


def path_of(data_dir, name):
    return os.path.join(os.path.expanduser(data_dir), REGISTRY[name][0])


def refresh(data_dir, names=DEFAULT_SOURCES, max_age_days=7, force=False, now=None, registry=None, log=lambda m: None, options=None):
    """-> {name: {"status": fresh | downloaded | failed | failed-recently, "path", "age_days", "have_file", "error"}}.
    `registry` replaces REGISTRY in tests. `options` = {name: {keyword: value}} is passed on to that source's download (overture: states,
    categories); an overture file that does not yet hold every state and category asked for is downloaded again whatever its age."""
    reg = registry or REGISTRY
    now = time.time() if now is None else now
    data_dir = os.path.expanduser(data_dir)
    out = {}
    for name in names:
        if name not in reg:
            raise ValueError(f"unknown records source {name!r} (known: {', '.join(sorted(reg))})")
        rel, download = reg[name]
        path = os.path.join(data_dir, rel)
        stamp = path + ".failed"
        have = os.path.exists(path)
        age = (now - os.path.getmtime(path)) / 86400 if have else None
        res = {"path": path, "age_days": None if age is None else round(age, 1), "have_file": have}
        if download is None:
            res["status"] = "manual" if have else "manual-missing"
            res["manual"] = True
        elif have and age < max(max_age_days, MIN_AGE_DAYS.get(name, 0)) and not force and (name != "overture" or overture.covers(data_dir, **(options or {}).get(name, {}))):
            res["status"] = "fresh"
        elif not force and os.path.exists(stamp) and (now - os.path.getmtime(stamp)) / 86400 < RETRY_AFTER_FAILURE_DAYS:
            res["status"] = "failed-recently"
        else:
            try:
                got = _first(download(data_dir, **(options or {}).get(name, {})))
                res.update(status="downloaded", path=got or path, age_days=0.0, have_file=True)
                if os.path.exists(stamp):
                    os.remove(stamp)
            except Exception as e:                       # noqa: BLE001 - one source failing never stops the others
                res.update(status="failed", error=f"{type(e).__name__}: {str(e)[:200]}")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(stamp, "w") as fh:
                    fh.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n")
        log(f"records {name}: {res['status']}" + (f" ({res['error']})" if res.get("error") else ""))
        out[name] = res
    return out


def usable(result, max_stale_days=35):
    """True when every source has a file that is not older than max_stale_days (a failed refresh with a recent file is fine).
    Hand-saved lists are not counted."""
    return all(r["have_file"] and (r["age_days"] is None or r["age_days"] <= max_stale_days) for r in result.values() if not r.get("manual"))
