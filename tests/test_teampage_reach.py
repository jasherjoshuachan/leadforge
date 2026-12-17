"""Team-page reach (17 Dec 2026 fair test, M-PR89/M-PR95): sites that redirect to a parent company, sites that answer only on
www, and link order, which cost the reader 4 of a rival tool's 5 kept leads."""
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
        self.assertEqual([(p.name, p.linkedin) for p in out], [("Ross Mac", "https://www.linkedin.com/in/rossmac"), ("Ann Bee", "")])
        self.assertEqual(out[1].extra, {"tier": "site"})                   # no profile at all: the site tier (M-PR96)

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
        home = "".join(f'<a href="/team-{i}">Team {i}</a>' for i in range(9))
        pages = {"https://x.test/": home, **{f"https://x.test/team-{i}": "<p>x</p>" for i in range(9)}}
        s = Site(pages, moved={"https://x.test": "https://x.test/"})
        teampage.site_people(s, None, "x.test")
        self.assertEqual(sum(1 for u in s.urls if "/team-" in u), 6)

    def test_skipped_page_words_are_whole_path_parts(self):
        home = '<a href="/research-team">Team</a><a href="/prevention-leadership">Leaders</a><a href="/events">Events</a><a href="/join-our-team">Join</a>'
        self.assertEqual(teampage._links(home, "https://x.test"), ["https://x.test/research-team", "https://x.test/prevention-leadership"])

    def test_robots_is_read_again_when_only_www_differs(self):
        class WwwDisallows(Site):
            def request(self, method, url, **kw):
                if url == "https://www.x.test/robots.txt":
                    self.urls.append(url)
                    return {"_text": "User-agent: *\nDisallow: /\n"}
                if url == "https://x.test/robots.txt":
                    self.urls.append(url)
                    raise HTTPError(404, "", url)
                return super().request(method, url, **kw)
        for moved in ({"https://x.test": "https://www.x.test/"}, {"https://www.x.test": "https://www.x.test/"}):  # redirect; fallback
            s = WwwDisallows({"https://www.x.test/": '<a href="/leadership">L</a>', "https://www.x.test/leadership": TEAM}, moved=moved)
            self.assertEqual(teampage.site_people(s, None, "x.test"), [])
            self.assertIn("https://www.x.test/robots.txt", s.urls)
            self.assertNotIn("https://www.x.test/leadership", s.urls)
            if not moved.get("https://x.test"):                      # the fallback never fetches www before its robots
                self.assertNotIn("https://www.x.test", s.urls)

    def test_site_name_is_specific_or_nothing(self):
        sn = teampage.site_name
        self.assertEqual(sn("<title>Home | The Founders Group</title>", "thefoundersgroup.com"), "The Founders Group")
        self.assertEqual(sn("<title>Welcome to The Founders Group</title>", "thefoundersgroup.com"), "The Founders Group")
        self.assertEqual(sn('<meta property="og:site_name" content="RangeWater Residential">', "liverangewater.com"), "RangeWater Residential")
        self.assertEqual(sn("<title>Home</title>", "x.test"), "")
        self.assertEqual(sn("<title>Welcome - Real Estate Services</title>", "x.test"), "")
        self.assertEqual(sn("<title>Our Story - Acme</title>", "other-firm.test"), "")       # the name must be in the address
        self.assertEqual(sn("<title>Building Communities for Life | RangeWater</title>", "liverangewater.com"), "RangeWater")
        self.assertEqual(sn("<title>Building Communities for Life</title>", "liverangewater.com"), "")  # a tagline is no name
        self.assertEqual(sn("<title>Home | The Founders Group</title>"), "")                  # no address, no trust

    def test_the_host_must_carry_a_whole_word_or_a_long_one(self):
        sn = teampage.site_name
        self.assertEqual(sn("<title>New Beginnings</title>", "newtownhomes.com"), "")           # "new" inside "newtown" is no match
        self.assertEqual(sn("<title>Oak Hill Partners</title>", "soakhills.com"), "")            # nor "oak" inside "soakhills"
        self.assertEqual(sn("<title>Oak Hill Partners</title>", "oak-hill.com"), "Oak Hill Partners")   # whole host parts
        self.assertEqual(sn("<title>Oak Hill Partners</title>", "oakhill.com"), "Oak Hill Partners")    # cuts into its words
        self.assertEqual(sn("<title>Range Water</title>", "liverangewater.com"), "Range Water")
        self.assertEqual(sn("<title>Hill Country Homes</title>", "thehillgroup.com"), "Hill Country Homes")
        self.assertEqual(sn("<title>Hill Country Homes</title>", "chillhomes.com"), "")
        self.assertEqual(sn("<title>Oak Partners</title>", "www.oak.co.uk"), "Oak Partners")
        self.assertEqual(sn("<title>RangeWater</title>", "liverangewater.com"), "RangeWater")
        self.assertEqual(sn("<title>The Founders Group</title>", "www.thefoundersgroup.com"), "The Founders Group")
        self.assertEqual(sn("<title>Acme Homes</title>", "notacme.com"), "")                    # "not" is no filler word
        self.assertEqual(sn("<title>Park Homes</title>", "parkinglots.com"), "")                # opening a part is not enough
        self.assertEqual(sn("<title>Park Homes</title>", "parkhomes.com"), "Park Homes")
        self.assertEqual(sn("<title>Living Homes</title>", "living-homes.com"), "Living Homes")
        self.assertEqual(sn("<title>Living Homes</title>", "living-homes-for-sale.com"), "")
        self.assertEqual(sn("<title>Living Homes</title>", "livinghomes.com"), "Living Homes")  # filler-only: the whole name
        self.assertEqual(sn("<title>Living Homes</title>", "livinghomesforsale.com"), "")
        self.assertEqual(sn("<title>Living Homes</title>", "com"), "")

    def test_a_firm_named_only_with_filler_words_is_matched_by_its_whole_name(self):
        raf = teampage.role_at_firm
        self.assertEqual(raf("President at Living Homes", "Living Homes LLC"), ("President", True))
        self.assertEqual(raf("CEO at Living Homes, Inc.", "The Living Homes LLC"), ("CEO", True))
        self.assertEqual(raf("Founder, LivingHomes", "Living Homes LLC"), ("Founder", True))
        self.assertEqual(raf("President at Living Homes Realty", "Living Homes LLC"), ("President", False))  # another firm
        self.assertEqual(raf("President at Home Builders Association", "Living Homes LLC"), ("President", False))
        self.assertEqual(raf("President at Back to Basics Inc", "Welcome To Our Story Group"), ("President", False))

    def test_a_page_title_naming_another_organisation_costs_no_lookup(self):
        team = '<div><h3>Jane Roe</h3><p>Managing Director, Trinity Capital</p></div><div><h3>Ann Bee</h3><p>Chief Executive Officer</p></div>'
        s = Site({"https://acme.test/": '<a href="/our-team">Team</a>', "https://acme.test/our-team": team},
                 moved={"https://acme.test": "https://acme.test/"},
                 profiles={"Ann Bee": ("https://www.linkedin.com/in/annbee", "Ann Bee - CEO - Acme Commercial | LinkedIn"),
                           "Jane Roe": ("https://www.linkedin.com/in/janeroe", "Jane Roe - Managing Director - Acme Commercial | LinkedIn")})
        out = teampage.people("Acme Commercial", http=s, domain="acme.test")
        self.assertEqual([p.name for p in out], ["Ann Bee"])
        self.assertFalse([u for u in s.urls if "/search?" in u and "Jane" in u])

    def test_a_moved_firms_people_carry_the_landed_domain(self):
        home = '<meta property="og:site_name" content="The Founders Group"><a href="/our-team">Team</a>'
        s = Site({"https://founders.test/": home, "https://founders.test/our-team": TEAM},
                 moved={"https://oldname.test": "https://founders.test/"},
                 profiles={"Ross Mac": ("https://www.linkedin.com/in/rossmac", "Ross Mac - Principal - The Founders Group | LinkedIn")})
        self.assertEqual(teampage.people("Old Name Companies", http=s, domain="oldname.test")[0].domain, "founders.test")
        s = Site({"https://same.test/": '<a href="/our-team">Team</a>', "https://same.test/our-team": TEAM},
                 moved={"https://same.test": "https://same.test/"},
                 profiles={"Ross Mac": ("https://www.linkedin.com/in/rossmac", "Ross Mac - Principal - Same Co | LinkedIn")})
        self.assertEqual(teampage.people("Same Co", http=s, domain="same.test")[0].domain, "")   # not moved: the firm's own

    def test_filler_words_are_never_a_shared_firm_word(self):
        self.assertEqual(teampage.role_at_firm("President at Back to Basics Inc", "Welcome To Our Story Group"), ("President", False))
        self.assertEqual(teampage.role_at_firm("Principal at The Founders Group", "Founders Group"), ("Principal", True))

    def test_a_generic_landed_name_never_widens_the_profile_check(self):
        home = '<title>Home</title><a href="/our-team">Team</a>'
        s = Site({"https://other.test/": home, "https://other.test/our-team": TEAM},
                 moved={"https://oldname.test": "https://other.test/"},
                 profiles={"Ross Mac": ("https://www.linkedin.com/in/rossmac", "Ross Mac - President at Home Builders Association | LinkedIn")})
        # Ann Bee has no profile, but the landed site's own name is unknown, so the page is no proof she leads this firm
        self.assertEqual(teampage.people("Old Name Companies", http=s, domain="oldname.test"), [])

    def test_a_parked_or_for_sale_domain_is_no_site(self):
        for final, page in (("https://www.hugedomains.com/domain_profile.cfm?d=oldname.test", TEAM),
                            ("https://landing.test/", "<h1>This domain is for sale</h1>" + TEAM)):
            s = Site({final: page}, moved={"https://oldname.test": final})
            self.assertEqual(teampage.site_people(s, None, "oldname.test"), [], final)

    def test_people_from_a_moved_site_go_out_under_the_landed_name_with_the_move(self):
        home = '<meta property="og:site_name" content="The Founders Group"><a href="/our-team">Team</a>'
        s = Site({"https://founders.test/": home, "https://founders.test/our-team": TEAM},
                 moved={"https://oldname.test": "https://founders.test/"},
                 profiles={"Ross Mac": ("https://www.linkedin.com/in/rossmac", "Ross Mac - Principal - The Founders Group | LinkedIn")})
        p = teampage.people("Old Name Companies", http=s, domain="oldname.test")[0]
        self.assertEqual(p.firm, "The Founders Group")
        self.assertIn("site moved from oldname.test to founders.test", p.evidence)


if __name__ == "__main__":
    unittest.main()
