"""The optional headless-browser read (leadforge.render): used only when the plain pages show no leader, robots obeyed,
same host only, and never required (no Playwright, or LEADFORGE_RENDER off, means no renderer)."""
import os
import unittest
from unittest import mock

from leadforge import render
from leadforge.budget import Budget
from leadforge.http import HTTPError
from leadforge.providers import teampage
from tests.test_teampage_reach import Site, TEAM

SHELL = '<div id="app"></div><script src="/app.js"></script>'          # what a JS-drawn site sends a plain reader
DRAWN_HOME = '<div id="app"><a href="/leadership">Leadership</a></div>'


class FakeRenderer:
    """pages: url -> html after scripts ran; moved: url -> final url."""
    def __init__(self, pages, moved=None):
        self.pages, self.moved, self.urls = pages, moved or {}, []

    def render(self, url):
        self.urls.append(url)
        final = self.moved.get(url, url)
        return self.pages.get(final, ""), final


class RenderedRead(unittest.TestCase):
    def test_a_js_drawn_team_page_is_read_in_the_browser(self):
        s = Site({"https://js.test": SHELL})
        r = FakeRenderer({"https://js.test/": DRAWN_HOME, "https://js.test/leadership": TEAM})
        got = teampage.site_people(s, None, "js.test", render=r)
        self.assertEqual([(n, u) for n, _, u in got], [("Ross Mac", "https://js.test/leadership"),
                                                       ("Ann Bee", "https://js.test/leadership")])

    def test_no_browser_when_the_plain_pages_already_show_a_leader(self):
        s = Site({"https://plain.test": '<a href="/team">Team</a>', "https://plain.test/team": TEAM})
        r = FakeRenderer({})
        self.assertEqual(len(teampage.site_people(s, None, "plain.test", render=r)), 2)
        self.assertEqual(r.urls, [])

    def test_robots_rules_hold_for_the_browser_too(self):
        class Robots(Site):
            def request(self, method, url, **kw):
                if url.endswith("/robots.txt"):
                    self.urls.append(url)
                    return {"_text": "User-agent: *\nDisallow: /leadership"}
                return super().request(method, url, **kw)
        s = Robots({"https://js.test": SHELL})
        r = FakeRenderer({"https://js.test/": DRAWN_HOME, "https://js.test/leadership": TEAM})
        self.assertEqual(teampage.site_people(s, None, "js.test", render=r), [])
        self.assertNotIn("https://js.test/leadership", r.urls)

    def test_a_page_the_browser_lands_on_another_host_is_dropped(self):
        s = Site({"https://js.test": SHELL})
        r = FakeRenderer({"https://js.test/": DRAWN_HOME, "https://other.test/people": TEAM},
                         moved={"https://js.test/leadership": "https://other.test/people"})
        self.assertEqual(teampage.site_people(s, None, "js.test", render=r), [])

    def test_a_site_that_refuses_the_plain_reader_is_not_tried_in_the_browser(self):
        s = Site({})                                                     # every page 404 / refused
        r = FakeRenderer({"https://walled.test/": TEAM})
        self.assertEqual(teampage.site_people(s, None, "walled.test", render=r), [])
        self.assertEqual(r.urls, [])

    def test_every_browser_page_is_charged_to_the_teampage_cap(self):
        s = Site({"https://js.test": SHELL})
        r = FakeRenderer({"https://js.test/": DRAWN_HOME, "https://js.test/leadership": TEAM})
        b = Budget({"teampage": 100})
        teampage.site_people(s, b, "js.test", render=r)
        self.assertEqual(b.used["teampage"], 2 + 2)                     # robots + home, then 2 browser pages


    def test_a_team_page_that_refused_the_plain_reader_is_never_opened_in_the_browser(self):
        for status in (401, 403, 429, 503):
            class Walled(Site):
                def request(self, method, url, **kw):
                    if url == "https://js.test/leadership":
                        self.urls.append(url)
                        raise HTTPError(status, "", url)
                    return super().request(method, url, **kw)
            s = Walled({"https://js.test": '<div id="app"><a href="/leadership">Leadership</a></div>'})
            r = FakeRenderer({"https://js.test/": DRAWN_HOME, "https://js.test/leadership": TEAM})
            self.assertEqual(teampage.site_people(s, None, "js.test", render=r), [], status)
            self.assertEqual(r.urls, [], status)                         # the whole site is left alone

    def test_a_missing_team_page_still_lets_the_browser_read(self):
        s = Site({"https://js.test": '<a href="/team">Team</a>'})           # /team is a plain 404, not a refusal
        r = FakeRenderer({"https://js.test/": DRAWN_HOME, "https://js.test/leadership": TEAM})
        self.assertEqual(len(teampage.site_people(s, None, "js.test", render=r)), 2)

    def test_a_browser_that_could_not_start_is_charged_nothing(self):
        s = Site({"https://js.test": SHELL})
        r = FakeRenderer({})
        r.broken = True
        b = Budget({"teampage": 100})
        self.assertEqual(teampage.site_people(s, b, "js.test", render=r), [])
        self.assertEqual((r.urls, b.used["teampage"]), ([], 2))          # robots + home only


class Switch(unittest.TestCase):
    def test_off_unless_asked(self):
        with mock.patch.dict(os.environ, {"LEADFORGE_RENDER": ""}):
            self.assertIsNone(render.renderer())

    def test_no_playwright_means_no_renderer(self):
        with mock.patch.dict(os.environ, {"LEADFORGE_RENDER": "1"}), \
             mock.patch.dict("sys.modules", {"playwright": None, "playwright.sync_api": None}), \
             mock.patch.object(render, "_shared", None):
            self.assertIsNone(render.renderer())

    def test_a_non_web_address_is_never_opened(self):
        self.assertEqual(render.Renderer().render("file:///etc/passwd"), ("", "file:///etc/passwd"))

    def test_local_and_private_addresses_are_never_opened(self):
        for u in ("http://localhost:8080/", "http://127.0.0.1/", "http://10.0.0.5/x", "http://192.168.1.1/", "http://169.254.169.254/",
                  "http://[::1]/", "http://printer.local/", "http://a.localhost/"):
            self.assertTrue(render._local(u), u)
            self.assertEqual(render.Renderer().render(u), ("", u))
        for u in ("https://acme.example/team", "https://93.184.216.34/"):
            self.assertFalse(render._local(u), u)

    def test_every_live_socket_is_closed(self):
        ctx = mock.MagicMock()
        pw = mock.MagicMock()
        pw.chromium.launch.return_value.new_context.return_value = ctx
        api = mock.MagicMock()
        api.sync_playwright.return_value.start.return_value = pw
        with mock.patch.dict("sys.modules", {"playwright": mock.MagicMock(), "playwright.sync_api": api}):
            render.Renderer()._start()
        match, handler = ctx.route_web_socket.call_args[0]
        self.assertTrue(match("ws://127.0.0.1:9/") and match("wss://acme.example/live"))
        ws = mock.MagicMock()
        handler(ws)
        ws.close.assert_called_once()

    def test_a_browser_that_failed_to_start_is_not_started_again(self):
        r = render.Renderer()
        with mock.patch.object(render.Renderer, "_start", side_effect=RuntimeError("no chromium")) as start:
            self.assertEqual(r.render("https://acme.example/"), ("", "https://acme.example/"))
            self.assertEqual(r.render("https://acme.example/team"), ("", "https://acme.example/team"))
        self.assertTrue(r.broken)
        self.assertEqual(start.call_count, 1)


if __name__ == "__main__":
    unittest.main()
