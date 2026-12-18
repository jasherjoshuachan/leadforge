"""render: an optional headless browser (Playwright Chromium) that reads a page after its JavaScript has run, for team pages
that are drawn in the browser. Free and local: no service, no key. Off unless LEADFORGE_RENDER=1 and Playwright is installed
(`pip install playwright && python -m playwright install chromium`); without either, renderer() returns None and every
caller reads pages the plain way.

It identifies itself with leadforge's own user agent, obeys the robots rules its caller already checked, loads no images,
media or fonts, and does nothing to get past a bot wall: a page that refuses it stays unread.
"""
import atexit
import ipaddress
import os
import urllib.parse

from .http import UA

GOTO_TIMEOUT_MS = 30000
SETTLE_MS = 1500                     # time for scripts to draw the page after the load event
SKIP_TYPES = {"image", "media", "font"}

_shared = None


def _local(url):
    """True for an address on this machine or a private network (localhost, 10.x, 192.168.x, 169.254.x, ::1, .local ...):
    a page's scripts may not reach them, since the plain reader never runs scripts. A name is judged by its text only."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower().rstrip(".")
    if host in ("", "localhost") or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return not ip.is_global


def enabled():
    return os.environ.get("LEADFORGE_RENDER", "").strip().lower() in ("1", "true", "yes", "on")


class Renderer:
    """render(url) -> (html, final url) after scripts ran; ("", url) when the page failed, refused or is not http(s).
    The browser starts on the first call and closes at exit (or close())."""

    def __init__(self):
        self._pw = self._browser = self._ctx = None
        self.broken = False              # set when the browser could not start: every later call reads nothing at once

    def _start(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=True)
        self._ctx = self._browser.new_context(user_agent=UA, accept_downloads=False, java_script_enabled=True)
        self._ctx.route("**/*", lambda route: route.abort() if route.request.resource_type in SKIP_TYPES
                        or _local(route.request.url) else route.continue_())
        # live sockets are never needed to draw a team page, and the route above does not see them: all are closed, so a
        # page's scripts cannot reach this machine or a private network that way either
        self._ctx.route_web_socket(lambda url: True, lambda ws: ws.close())

    def render(self, url):
        if self.broken or urllib.parse.urlsplit(url).scheme not in ("http", "https") or _local(url):
            return "", url
        try:
            if self._ctx is None:
                self._start()
            page = self._ctx.new_page()
        except Exception:                # Playwright or its browser missing or broken: read nothing, never crash a run
            self.broken = True
            self.close()
            return "", url
        try:
            r = page.goto(url, wait_until="load", timeout=GOTO_TIMEOUT_MS)
            if r is None or r.status >= 400:
                return "", url
            page.wait_for_timeout(SETTLE_MS)
            return page.content(), page.url
        except Exception:
            return "", url
        finally:
            try:
                page.close()
            except Exception:
                pass

    def close(self):
        for x in (self._ctx, self._browser):
            try:
                x and x.close()
            except Exception:
                pass
        try:
            self._pw and self._pw.stop()
        except Exception:
            pass
        self._pw = self._browser = self._ctx = None


def renderer():
    """The shared Renderer when LEADFORGE_RENDER is on and Playwright is installed, else None."""
    global _shared
    if not enabled():
        return None
    if _shared is None:
        try:
            import playwright.sync_api  # noqa: F401
        except ImportError:
            return None
        _shared = Renderer()
        atexit.register(_shared.close)
    return _shared
