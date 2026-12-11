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
NOTFOUND = re.compile(r"5\.1\.1|5\.1\.10|5\.4\.1|user unknown|no such user|does not exist|unknown user|recipient not found|mailbox unavailable|invalid recipient|not exist|NoSuchUser|RecipientNotFound|undeliverable address", re.I)
BLOCKED = re.compile(r"spamhaus|pbl|zen\.|block|blacklist|denylist|5\.7\.\d|policy|reputation|rbl|banned|not allowed", re.I)

def db():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    c = sqlite3.connect(DB)
    c.execute("CREATE TABLE IF NOT EXISTS r(email TEXT PRIMARY KEY, verdict TEXT, detail TEXT, ts REAL)")
    c.execute("CREATE TABLE IF NOT EXISTS log(ts REAL, domain TEXT)")
    return c

def mx(domain):
    out = subprocess.run(["dig", "+short", "MX", domain], capture_output=True, text=True, timeout=15).stdout.split("\n")
    recs = sorted((int(p), h.rstrip(".")) for p, h in (l.split() for l in out if len(l.split()) == 2))
    if recs: return [h for _, h in recs]
    a = subprocess.run(["dig", "+short", "A", domain], capture_output=True, text=True, timeout=15).stdout.strip()
    return [domain] if a else []

def classify(code, msg):
    if 200 <= code < 300: return "ok"
    if code >= 500 and BLOCKED.search(msg) and not NOTFOUND.search(msg): return "blocked"
    if code >= 500 and NOTFOUND.search(msg): return "notfound"
    if code >= 500: return "reject"
    return "temp"

def probe(email):
    domain = email.split("@", 1)[1].lower()
    hosts = mx(domain)
    if not hosts: return "undeliverable", "no MX or A record"
    rnd = "zz" + "".join(random.choices(string.ascii_lowercase + string.digits, k=14)) + "@" + domain
    last = ""
    for host in hosts[:2]:
        try:
            s = smtplib.SMTP(host, 25, local_hostname=HELO, timeout=30)
            s.ehlo_or_helo_if_needed()
            if s.has_extn("starttls"):
                try: s.starttls(); s.ehlo()
                except Exception: s = smtplib.SMTP(host, 25, local_hostname=HELO, timeout=30); s.ehlo_or_helo_if_needed()
            c, m = s.mail(FROM); m = m.decode(errors="replace")
            if c >= 400:
                kind = classify(c, m); s.quit()
                return ("blocked" if kind == "blocked" else "unknown"), f"MAIL FROM {c} {m[:160]}"
            c1, m1 = s.rcpt(email); m1 = m1.decode(errors="replace")
            c2, m2 = s.rcpt(rnd); m2 = m2.decode(errors="replace")
            try: s.quit()
            except Exception: pass
            k1, k2 = classify(c1, m1), classify(c2, m2)
            d = f"real {c1} {m1[:120]} | random {c2} {m2[:80]}"
            if k1 == "ok" and k2 == "ok": return "catch_all", d
            if k1 == "ok": return "deliverable", d
            if k1 == "blocked": return "blocked", d
            if k1 in ("notfound", "reject") and k2 in ("notfound", "reject"): return "undeliverable", d
            if k1 == "temp": return "unknown", d
            return "unknown", d
        except (socket.timeout, OSError, smtplib.SMTPException) as e:
            last = f"{host}: {type(e).__name__} {str(e)[:120]}"
            continue
    return "unknown", last

def check(emails):
    c = db(); last = 0.0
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
        if v not in ("unknown",): c.execute("INSERT OR REPLACE INTO r VALUES (?,?,?,?)", (e, v, d, last))
        c.commit()
        print(json.dumps({"email": e, "verdict": v, "detail": d}), flush=True)

EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}$")

if __name__ == "__main__":
    if not HELO or not FROM:
        print("set CHK_HELO and CHK_FROM (environment or /etc/smtpcheck.env)"); sys.exit(2)
    if len(sys.argv) >= 3 and sys.argv[1] == "check": check(sys.argv[2:])
    elif len(sys.argv) == 3 and sys.argv[1] == "file": check(open(sys.argv[2]))
    else: print(__doc__); sys.exit(2)
