"""One small HTTP helper: JSON in, JSON out, retries on 429/5xx, never prints a key."""
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "leadforge/0.1 (+https://github.com/jasherjoshuachan/leadforge)"


class HTTPError(Exception):
    def __init__(self, status, body, url):
        super().__init__(f"HTTP {status} from {redact(url)}: {str(body)[:200]}")
        self.status, self.body = status, body


def redact(url):
    p = urllib.parse.urlsplit(url)
    q = [(k, "***" if any(s in k.lower() for s in ("key", "token", "secret", "apiid")) else v) for k, v in urllib.parse.parse_qsl(p.query)]
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, urllib.parse.urlencode(q), ""))


class Transport:
    """Real network. Tests swap in a fake with the same .request signature."""

    def request(self, method, url, headers=None, body=None, form=False, timeout=60):
        h = {"User-Agent": UA, "Accept": "application/json", **(headers or {})}
        data = None
        if body is not None:
            data = (urllib.parse.urlencode(body) if form else json.dumps(body)).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"
        for attempt in range(3):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h, method=method), timeout=timeout) as r:
                    raw = r.read().decode() or "{}"
                    try:
                        return json.loads(raw)
                    except ValueError:
                        return {"_text": raw, "_url": r.geturl()}     # _url: where redirects ended
            except urllib.error.HTTPError as e:  # noqa: PERF203
                txt = e.read().decode(errors="replace")
                if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                    time.sleep(2 * (attempt + 1) * (5 if e.code == 429 else 1))
                    continue
                try:
                    txt = json.loads(txt)
                except ValueError:
                    pass
                raise HTTPError(e.code, txt, url)
            except (urllib.error.URLError, OSError) as e:
                reason = getattr(e, "reason", e)
                # A timeout may mean the service got (and charged) the request: never resend it. Only DNS failures and
                # refused connections, which never reached the service, are retried.
                timed_out = isinstance(reason, (TimeoutError, socket.timeout)) or isinstance(e, (TimeoutError, socket.timeout))
                never_sent = isinstance(reason, (socket.gaierror, ConnectionRefusedError)) or isinstance(e, (socket.gaierror, ConnectionRefusedError))
                if never_sent and attempt < 2:
                    time.sleep(3 * (attempt + 1))
                    continue
                raise HTTPError(0, ("timeout: " if timed_out else "") + str(reason), url)


def url(base, **params):
    params = {k: v for k, v in params.items() if v is not None}
    return base + ("?" + urllib.parse.urlencode(params) if params else "")
