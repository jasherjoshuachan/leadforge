"""Profiles: one JSON file per campaign. `"extends": "../client.json"` pulls in a client's shared settings (seen list,
excluded companies, monthly caps, ledger), and the campaign file only says what differs. Objects merge key by key;
lists and plain values in the campaign replace the client's."""
import json
import os


def _merge(base, over):
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load(path, _seen=None):
    path = os.path.abspath(os.path.expanduser(path))
    _seen = _seen or set()
    if path in _seen:
        raise ValueError(f"profile extends itself: {path}")
    _seen.add(path)
    with open(path) as f:
        prof = json.load(f)
    for k in ("ledger_dir", "seen_db"):                 # relative paths belong to the file that set them
        if prof.get(k) and not os.path.isabs(os.path.expanduser(prof[k])):
            prof[k] = os.path.join(os.path.dirname(path), prof[k])
    own_name = prof.get("name")
    parent = prof.pop("extends", None)
    if parent:
        base = load(os.path.join(os.path.dirname(path), parent), _seen)
        prof = _merge(base, prof)
    prof["name"] = own_name or os.path.splitext(os.path.basename(path))[0]     # the campaign's own name, never the parent's
    for k in ("ledger_dir", "seen_db"):
        if prof.get(k):
            prof[k] = os.path.expanduser(prof[k])
    return prof
