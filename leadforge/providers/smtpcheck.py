"""smtpcheck: your own email verifier (leadforge/tools/smtpcheck.py) running on a server whose port 25 is open,
called over SSH. No credits: the limits are the server's own (gap between connections, per-domain and daily caps).
Env: SMTPCHECK_SSH = "user@host" (required); SMTPCHECK_SSH_KEY = private key path and SMTPCHECK_KNOWN_HOSTS =
known_hosts path (optional). Verdict mapping: deliverable / undeliverable as is; catch_all -> risky (no checker
can tell more); blocked (the server refused us, e.g. a blocklist) and unknown -> unknown, so a verifier chain
such as ["smtpcheck", "quickemailverification"] asks the next service only for those."""
import json
import os
import re
import shlex
import subprocess

from ..keys import need
from ..models import Verify

NAME = "smtpcheck"
CAPABILITIES = ("email_verify",)
EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]{1,64}@[A-Za-z0-9][A-Za-z0-9.-]{0,252}\.[A-Za-z]{2,63}$")
MAP = {"deliverable": "deliverable", "undeliverable": "undeliverable", "catch_all": "risky",
       "blocked": "unknown", "unknown": "unknown", "skipped": "unknown"}


def _ssh_cmd(email):
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15"]
    if os.environ.get("SMTPCHECK_SSH_KEY"):
        cmd += ["-i", os.path.expanduser(os.environ["SMTPCHECK_SSH_KEY"])]
    if os.environ.get("SMTPCHECK_KNOWN_HOSTS"):
        cmd += ["-o", "UserKnownHostsFile=" + os.path.expanduser(os.environ["SMTPCHECK_KNOWN_HOSTS"])]
    # ssh joins the remote command into one shell string: quote it, and only ever pass a validated address
    return cmd + [need("SMTPCHECK_SSH"), "smtpcheck check " + shlex.quote(email)]


def verify(email, http=None, budget=None, run=subprocess.run):
    email = (email or "").strip().lower()
    if not EMAIL.match(email):
        return Verify(email, "undeliverable", NAME, 0, "not a valid address")
    if budget:
        budget.spend(NAME, 1, email)
    try:
        p = run(_ssh_cmd(email), capture_output=True, text=True, timeout=150)
    except subprocess.TimeoutExpired:
        return Verify(email, "unknown", NAME, 1, "timeout")
    line = next((l for l in reversed(p.stdout.splitlines()) if l.startswith("{")), "")
    try:
        r = json.loads(line)
    except ValueError:
        return Verify(email, "unknown", NAME, 1, ("ssh exit %s: %s" % (p.returncode, (p.stderr or p.stdout)[:120])).strip())
    raw = r.get("verdict", "unknown")
    return Verify(email, MAP.get(raw, "unknown"), NAME, 1, ("%s: %s" % (raw, r.get("detail", "")))[:300])
