"""Team-page reach (17 Dec 2026 fair test, M-PR89/M-PR95): sites that redirect to a parent company, sites that answer only on
www, and link order, which cost the reader 4 of Veinore's 5 kept leads."""
import os
import unittest
from unittest import mock

from leadforge.http import HTTPError
from leadforge.providers import teampage

TEAM = '<div><h3>Ross Mac</h3><p>Principal</p></div><div><h3>Ann Bee</h3><p>Chief Executive Officer</p></div>'


class Site:
    """pages: url -> html; moved: url -> final url (a redirect); every request is recorded."""
    def __init__(self, pages, moved=None, profiles=None):
        self.pages, self.moved, self.urls, self.profiles = pages, moved or {}, [], profiles or {}

    def request(self, method, url, headers=None, body=None, form=False, timeout=60):
        self.urls.append(url)
        if url.endswith("/robots.txt"):
            return {"_text": ""}
        if "/search?" in url:
            for name, (link, title) in self.profiles.items():
                if name.split()[0] in url:
                    return {"results": [{"url": link, "title": title}]}
            return {"results": []}
        final = self.moved.get(url, url)
        if final in self.pages:
            return {"_text": self.pages[final], "_url": final}
        raise HTTPError(404, "", url)


@mock.patch.dict(os.environ, {"SEARXNG_URL": "http://127.0.0.1:8888/"})
class Reach(unittest.TestCase):
    def test_follows_a_redirect_to_a_parent_company_site(self):
        home = '<title>The Founders | Home</title><a href="https://founders.test/our-team">Our Team</a>'
        s = Site({"https://founders.test/": home, "https://founders.test/our-team": TEAM},
                 moved={"https://oldname.test": "https://founders.test/"})
        info = {}
        got = teampage.site_people(s, None, "oldname.test", info)
        self.assertEqual([n for n, _, _ in got], ["Ross Mac", "Ann Bee"])
        self.assertIn("https://founders.test/robots.txt", s.urls)          # the new site's robots rules are read
        self.assertEqual(info, {"moved_to": "founders.test", "site_name": "The Founders"})

    def test_the_profile_check_accepts_the_landed_site_name(self):
        home = '<meta property="og:site_name" content="The Founders Group"><a href="/our-team">Team</a>'
        s = Site({"https://founders.test/": home, "https://founders.test/our-team": TEAM},
                 moved={"https://oldname.test": "https://founders.test/"},
                 profiles={"Ross Mac": ("https://www.linkedin.com/in/rossmac", "Ross Mac - Principal - The Founders Group | LinkedIn")})
        out = teampage.people("Old Name Companies", http=s, domain="oldname.test")
        self.assertEqual([(p.name, p.linkedin) for p in out], [("Ross Mac", "https://www.linkedin.com/in/rossmac")])

    def test_a_site_that_answers_only_on_www(self):
        home = '<a href="/leadership">Leadership</a>'
        s = Site({"https://www.wwonly.test/": home, "https://www.wwonly.test/leadership": TEAM},
                 moved={"https://www.wwonly.test": "https://www.wwonly.test/"})
        self.assertEqual(len(teampage.site_people(s, None, "wwonly.test")), 2)
        self.assertIn("https://www.wwonly.test/leadership", s.urls)        # never rewritten to the bare domain

    def test_redirect_to_www_keeps_www_on_every_link(self):
        home = '<a href="/leadership">Leadership</a>'
        s = Site({"https://www.w.test/": home, "https://www.w.test/leadership": TEAM}, moved={"https://w.test": "https://www.w.test/"})
        teampage.site_people(s, None, "w.test")
        self.assertIn("https://www.w.test/leadership", s.urls)
        self.assertNotIn("https://w.test/leadership", s.urls)

    def test_leaders_first_and_no_careers_or_faq_pages(self):
        home = ('<a href="/about/faq">FAQ</a><a href="/about/energy-efficiency">Energy</a><a href="/join-our-team">Careers</a>'
                '<a href="/about">About</a><a href="/about/leadership">Leadership</a>')
        links = teampage._links(home, "https://x.test")
        self.assertEqual(links, ["https://x.test/about/leadership", "https://x.test/about"])

    def test_a_quote_attribution_line_names_its_speaker(self):
        lines = ["“I joined in 2020 to build the team.”", "– Jennifer Stac, President", "Janet Lep", "Founder & Chief Executive Officer"]
        self.assertEqual(teampage.read_people(lines), [("Jennifer Stac", "President"), ("Janet Lep", "Founder & Chief Executive Officer")])
        self.assertEqual(teampage.read_people(["— Vice President, Sales"]), [])

    def test_reads_up_to_six_pages(self):
        self.assertEqual(teampage.MAX_PAGES, 6)


if __name__ == "__main__":
    unittest.main()
