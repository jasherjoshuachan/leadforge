#!/usr/bin/env python3
"""leadforge smtpcheck: a self-hosted email address checker (no mail is ever sent). Runs on a server whose
outbound port 25 is open; leadforge calls it over SSH (providers/smtpcheck.py). Settings come from the
environment or /etc/smtpcheck.env (KEY=VALUE lines): CHK_HELO and CHK_FROM are required (a hostname whose
forward and reverse DNS match the server, and an address at a domain with an SPF record for it).
For each address: look up MX, connect on port 25, EHLO, MAIL FROM, RCPT the address, RCPT a random
address at the same domain (catch-all test), QUIT before DATA. Verdicts: deliverable / undeliverable /
catch_all / blocked / unknown. Guardrails: >= MIN_GAP seconds between connections, <= PER_DOMAIN_DAY
checks per domain per day, daily cap, results cached forever in SQLite.
Usage: smtpcheck.py check a@b.com [c@d.com ...]   |   smtpcheck.py file emails.txt   (JSON lines out)"""
import json, os, random, re, smtplib, socket, sqlite3, string, subprocess, sys, time
def _load_env(path="/etc/smtpcheck.env"):
    if os.path.exists(path):
        for line in open(path):
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1); os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
_load_env()
HELO = os.environ.get("CHK_HELO", "")
FROM = os.environ.get("CHK_FROM", "")
DB = os.environ.get("CHK_DB", "/var/lib/smtpcheck/cache.sqlite")
MIN_GAP = float(os.environ.get("CHK_MIN_GAP", "2"))
PER_DOMAIN_DAY = int(os.environ.get("CHK_PER_DOMAIN_DAY", "20"))
DAILY_CAP = int(os.environ.get("CHK_DAILY_CAP", "3000"))
ENH = re.compile(r"(?<![\d.])([245])\.(\d{1,3})\.(\d{1,3})(?![\d.])")   # not part of an IP address
NOTFOUND_CODES = {"5.1.1", "5.1.10", "5.4.1", "5.1.6"}   # 5.4.1 = Microsoft 365 "Recipient address rejected: Access denied" (no such recipient)
NOTFOUND = re.compile(r"user unknown|no such user|does not exist|unknown user|recipient not found|mailbox unavailable|invalid recipient|NoSuchUser|RecipientNotFound|undeliverable address|no mailbox|not a valid mailbox", re.I)
BLOCKED = re.compile(r"spamhaus|\bpbl\b|zen\.|block|blacklist|denylist|listed|reputation|\brbl\b|banned|refused due to|sender ip|your ip|client host|administrative prohibition|access denied", re.I)

def db():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    c = sqlite3.connect(DB)
    c.execute("CREATE TABLE IF NOT EXISTS r(email TEXT PRIMARY KEY, verdict TEXT, detail TEXT, ts REAL)")
    c.execute("CREATE TABLE IF NOT EXISTS log(ts REAL, domain TEXT)")
    return c

def _dig(name, rtype):
    """(status, answers) from dig: status is NOERROR / NXDOMAIN / SERVFAIL / ... ('' when dig gives none)."""
    out = subprocess.run(["dig", "+noall", "+comments", "+answer", "+time=5", "+tries=2", rtype, name],
                         capture_output=True, text=True, timeout=25).stdout
    m = re.search(r"status: ([A-Z]+)", out)
    answers = [l.split() for l in out.splitlines() if l and not l.startswith(";") and len(l.split()) >= 5 and l.split()[3] == rtype]
    return (m.group(1) if m else ""), answers


def mx(domain):
    """MX hosts by preference; [] = the domain takes no mail (NXDOMAIN, null MX, or no MX and no A);
    None = DNS did not give a clear answer (SERVFAIL, timeout, no dig): never read as 'no mail'."""
    try:
        status, ans = _dig(domain, "MX")
        if status == "NXDOMAIN": return []
        if status != "NOERROR": return None
        recs = sorted((int(x[4]), x[5].rstrip(".")) for x in ans if len(x) >= 6 and x[4].isdigit())
        if recs:
            return [h for _, h in recs if h]          # a null MX ("0 .") leaves nothing: the domain takes no mail
        status, ans = _dig(domain, "A")
        if status == "NOERROR": return [domain] if ans else []
        return [] if status == "NXDOMAIN" else None
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return None


def classify(code, msg):
    """One server reply -> ok / notfound / blocked / reject / temp. The enhanced status code decides first
    (5.1.1, 5.1.10, 5.4.1 = no such mailbox; any 5.7.x = we were refused); then blocklist words beat
    not-found words, because a refusal of our IP says nothing about the mailbox."""
    if 200 <= code < 300: return "ok"
    if code < 500: return "temp"
    m = ENH.search(msg or "")
    enh = ".".join(m.groups()) if m else ""
    if enh in NOTFOUND_CODES: return "notfound"
    if enh.startswith("5.7.") or BLOCKED.search(msg or ""): return "blocked"
    if NOTFOUND.search(msg or ""): return "notfound"
    return "reject"


def decide(c1, m1, c2, m2):
    """Verdict from the real address (c1, m1) and the made-up one (c2, m2). 'undeliverable' only when the real
    address itself was reported as not found; a refusal or an unexplained rejection is 'blocked' or 'unknown',
    so a verifier chain asks the next service."""
    k1, k2 = classify(c1, m1), classify(c2, m2)
    if k1 == "ok": return "catch_all" if k2 == "ok" else "deliverable"
    if k1 == "notfound": return "undeliverable"
    if k1 == "blocked": return "blocked"
    return "unknown"


def probe(email):
    domain = email.split("@", 1)[1].lower()
    hosts = mx(domain)
    if hosts is None: return "unknown", "DNS lookup failed"
    if not hosts: return "undeliverable", "domain takes no mail (no MX/A, or null MX)"
    rnd = "zz" + "".join(random.choices(string.ascii_lowercase + string.digits, k=14)) + "@" + domain
    last = ""
    for host in hosts[:2]:
        try:
            s = smtplib.SMTP(host, 25, local_hostname=HELO, timeout=30)
            s.ehlo_or_helo_if_needed()
            if s.has_extn("starttls"):
                try:
                    s.starttls(); s.ehlo()
                except Exception:
                    try: s.close()
                    except Exception: pass
                    s = smtplib.SMTP(host, 25, local_hostname=HELO, timeout=30); s.ehlo_or_helo_if_needed()
            c, m = s.mail(FROM); m = m.decode(errors="replace")
            if c >= 400:
                kind = classify(c, m); s.quit()
                return ("blocked" if kind == "blocked" else "unknown"), f"MAIL FROM {c} {m[:160]}"
            c1, m1 = s.rcpt(email); m1 = m1.decode(errors="replace")
            c2, m2 = s.rcpt(rnd); m2 = m2.decode(errors="replace")
            try: s.quit()
            except Exception: pass
            return decide(c1, m1, c2, m2), f"real {c1} {m1[:120]} | random {c2} {m2[:80]}"
        except (socket.timeout, OSError, smtplib.SMTPException) as e:
            last = f"{host}: {type(e).__name__} {str(e)[:120]}"
            continue
    return "unknown", last

CACHED = ("deliverable", "undeliverable", "catch_all")   # facts about the address; blocked/unknown are about us, now


def check(emails):
    import fcntl
    c = db()
    lock = open(DB + ".lock", "w")                                    # one checker at a time on this server
    for _ in range(300):
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB); break
        except BlockingIOError:
            time.sleep(1)
    else:
        for e in emails: print(json.dumps({"email": e.strip().lower(), "verdict": "skipped", "detail": "checker busy"}))
        return
    last = c.execute("SELECT MAX(ts) FROM log").fetchone()[0] or 0.0
    for e in emails:
        e = e.strip().lower()
        if not e: continue
        if not EMAIL.match(e):
            print(json.dumps({"email": e, "verdict": "undeliverable", "detail": "not a valid address"})); continue
        row = c.execute("SELECT verdict, detail FROM r WHERE email=?", (e,)).fetchone()
        if row:
            print(json.dumps({"email": e, "verdict": row[0], "detail": row[1], "cached": True})); continue
        day = time.time() - 86400; dom = e.split("@")[1]
        if c.execute("SELECT COUNT(*) FROM log WHERE ts>?", (day,)).fetchone()[0] >= DAILY_CAP:
            print(json.dumps({"email": e, "verdict": "skipped", "detail": "daily cap"})); continue
        if c.execute("SELECT COUNT(*) FROM log WHERE ts>? AND domain=?", (day, dom)).fetchone()[0] >= PER_DOMAIN_DAY:
            print(json.dumps({"email": e, "verdict": "skipped", "detail": "per-domain cap"})); continue
        wait = MIN_GAP - (time.time() - last)
        if wait > 0: time.sleep(wait)
        v, d = probe(e); last = time.time()
        c.execute("INSERT INTO log VALUES (?,?)", (last, dom))
        if v in CACHED: c.execute("INSERT OR REPLACE INTO r VALUES (?,?,?,?)", (e, v, d, last))
        c.commit()
        print(json.dumps({"email": e, "verdict": v, "detail": d}), flush=True)

EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]{1,64}@[A-Za-z0-9][A-Za-z0-9.-]{0,252}\.[A-Za-z]{2,63}$")

if __name__ == "__main__":
    if not HELO or not FROM:
        print("set CHK_HELO and CHK_FROM (environment or /etc/smtpcheck.env)"); sys.exit(2)
    if len(sys.argv) >= 3 and sys.argv[1] == "check": check(sys.argv[2:])
    elif len(sys.argv) == 3 and sys.argv[1] == "file": check(open(sys.argv[2]))
    else: print(__doc__); sys.exit(2)
