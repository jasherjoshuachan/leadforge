import os
import unittest
from unittest import mock

from leadforge import pipeline
from leadforge.budget import Budget, CapReached
from leadforge.http import HTTPError
from leadforge.providers import ALL, teampage

HOME = """<html><head><style>.x{}</style><script>var a = "Fake Person, President";</script></head><body>
<nav><a href="/about-us/">About</a> <a href="https://www.example-builders.test/leadership">Our Leadership</a>
<a href="/contact">Contact</a> <a href="https://elsewhere.test/team">Partner team</a></nav>
<h1>Example Builders</h1></body></html>"""
LEADERSHIP = """<div class="card"><h3>Jane Q. Roe</h3><p>President &amp; CEO</p></div>
<div class="card"><h3>John Doe Jr.</h3><p>Founder</p></div>
<div class="card"><h3>Mary Major</h3><p>Vice President, Marketing</p></div>
<p>Sam Poe, Chief Financial Officer</p><p>Meet Our Team</p><p>President's Club</p>"""


class Fake:
    def __init__(self, robots="", pages=None):
        self.urls, self.robots, self.pages = [], robots, pages or {}

    def request(self, method, url, headers=None, body=None, form=False, timeout=60):
        self.urls.append(url)
        if url.endswith("/robots.txt"):
            if self.robots is None:
                raise HTTPError(404, "", url)
            return {"_text": self.robots}
        if "/search?" in url:
            name = "Jane Q. Roe" if "Jane" in url else ("John Doe" if "John" in url else "Sam Poe")
            last = name.split()[-1]
            return {"results": [
                {"url": "https://www.linkedin.com/in/someone-else", "title": "Other Person - Builder | LinkedIn"},
                {"url": f"https://uk.linkedin.com/in/{last.lower()}-1?trk=x", "title": f"{name} - Example Builders | LinkedIn",
                 "content": "President at Example Builders"}]}
        if url in self.pages:
            return {"_text": self.pages[url]}
        raise HTTPError(404, "", url)


SITE = {"https://example-builders.test": HOME, "https://example-builders.test/leadership": LEADERSHIP,
        "https://example-builders.test/about-us": "<p>About us</p>"}


@mock.patch.dict(os.environ, {"SEARXNG_URL": "http://127.0.0.1:8888/"})
class TeamPage(unittest.TestCase):
    def test_registered_as_a_people_service_that_needs_the_domain(self):
        self.assertIn("people", ALL["teampage"].CAPABILITIES)
        self.assertTrue(teampage.NEEDS_DOMAIN)

    def test_reads_top_titles_from_the_leadership_page_and_finds_their_profiles(self):
        http = Fake(pages=SITE)
        out = teampage.people("Example Builders", http=http, domain="example-builders.test")
        self.assertEqual([p.name for p in out], ["Jane Q. Roe", "John Doe", "Sam Poe"])
        self.assertEqual(out[0].title, "President")                         # the profile's role, not the page's guess
        self.assertIn("President & CEO", out[0].evidence)
        self.assertEqual(out[0].linkedin, "https://www.linkedin.com/in/roe-1")
        self.assertIn("example-builders.test/leadership", out[0].evidence)
        self.assertIn("Example Builders", out[0].evidence)
        self.assertEqual(out[0].source, "teampage")
        self.assertFalse(any("elsewhere.test" in u for u in http.urls))       # never leaves the firm's site
        self.assertFalse(any("Fake" in u for u in http.urls))                # script text is not read

    def test_vice_presidents_and_property_managers_are_skipped(self):
        names = [n for n, _ in teampage.read_people(teampage._text(LEADERSHIP))]
        self.assertNotIn("Mary Major", names)
        self.assertNotIn("Richard Miles", names)
        self.assertNotIn("Meet Our Team", names)
        self.assertEqual(teampage.read_people(["Alan Abel", "Regional Property Manager", "Bea Bond", "President"]),
                         [("Bea Bond", "President")])

    def test_a_tied_layout_is_skipped_but_inline_titles_still_count(self):
        # a heading that reads like a name above a title-first page: one name above and one below each title
        lines = ["Westbrook Commons", "Vice President", "Alan Abel", "President", "Bea Bond", "Cal Cole, Founder"]
        self.assertEqual(teampage.read_people(lines), [("Cal Cole", "Founder")])
        lines = ["Westbrook Commons", "Vice President", "Alan Abel", "President", "Bea Bond, CPM", "Chief Operating Officer",
                 "Cal Cole, CCIM"]
        self.assertEqual(teampage.read_people(lines), [])

    def test_a_plain_name_first_page_is_read(self):
        """17 Dec 2026 benchmark (M-PR95): name, title, name, title... tied the old count (the next card's name sits under
        every title) and whole leadership pages were skipped (Trimont, FRED, Roberts, Hunt)."""
        lines = ["Our Leadership Team", "Alan Abel", "President / CEO", "Bea Bond", "EVP General Counsel", "Cal Cole",
                 "Chief Financial Officer", "Dee Dunn", "VP, Operations"]
        self.assertEqual(teampage.read_people(lines), [("Alan Abel", "President / CEO"), ("Cal Cole", "Chief Financial Officer")])

    def test_one_layout_per_page_even_past_an_unreadable_name(self):
        # "CJ Cole" does not read as a name: the run after it starts with a title, but the page is name-first
        lines = ["Leadership", "Alan Abel", "President", "Bea Bond", "EVP Operations", "CJ Cole", "Chief Product Officer",
                 "Dee Dunn", "Chief Financial Officer", "Eve Ely", "Director of Finance"]
        self.assertEqual(teampage.read_people(lines), [("Alan Abel", "President"), ("Dee Dunn", "Chief Financial Officer")])

    def test_a_heading_with_a_role_word_never_flips_the_layout(self):
        """#18 review: "Executive Team" read as a title made a name-first page title-first (every title to the next name)."""
        rp = teampage.read_people
        self.assertEqual(rp(["Executive Team", "Alan Abel", "Chief Executive Officer", "Bea Bond", "Chief Financial Officer", "Privacy Policy"]),
                         [("Alan Abel", "Chief Executive Officer"), ("Bea Bond", "Chief Financial Officer")])
        got = rp(["Executive Leadership", "Alan Abel", "President", "Bea Bond", "Chief Operating Officer", "Cal Cole",
                  "Chief Financial Officer", "Dee Dunn"])
        self.assertIn(got, ([], [("Alan Abel", "President"), ("Bea Bond", "Chief Operating Officer"), ("Cal Cole", "Chief Financial Officer")]))
        self.assertEqual(rp(["Board of Directors", "Alan Abel", "Chairman of the Board", "Bea Bond", "Chief Executive Officer", "Read more"]),
                         [("Alan Abel", "Chairman of the Board"), ("Bea Bond", "Chief Executive Officer")])

    def test_ranks_and_portal_links_are_not_top_titles(self):
        rp = teampage.read_people
        self.assertEqual(rp(["Team", "Alan Abel", "Senior Managing Director, Operations", "Bea Bond", "Chief Executive Officer"]),
                         [("Bea Bond", "Chief Executive Officer")])
        self.assertEqual(rp(["Alys Insider", "Owner Amenities", "Alys Shoppe", "Rental Owner Login"]), [])

    def test_a_place_name_ending_in_and_is_not_a_split_title(self):
        self.assertFalse(teampage.TITLE_JOIN.search("President, Rhode Island"))
        self.assertTrue(teampage.TITLE_JOIN.search("President and"))

    def test_a_title_over_two_lines(self):
        lines = ["Team", "Alan Abel", "Chief Executive Officer", "Bea Bond", "President &", "Chief Operating Officer", "Cal Cole",
                 "Controller"]
        self.assertEqual(teampage.read_people(lines), [("Alan Abel", "Chief Executive Officer"),
                                                       ("Bea Bond", "President & Chief Operating Officer")])

    def test_a_title_first_page_still_reads_title_then_name(self):
        lines = ["Our Team", "Chief Executive Officer", "Alan Abel", "Vice President", "Bea Bond", "Chief Financial Officer", "Cal Cole"]
        self.assertEqual(teampage.read_people(lines), [("Alan Abel", "Chief Executive Officer"), ("Cal Cole", "Chief Financial Officer")])

    def test_prefixes_and_credentials_leave_the_bare_name(self):
        for written in ("Dr. Cal Cole", "Mr. Cal Cole", "Cal Cole, CPM®", "Cal Cole, CRE", "Cal Cole, Ph.D.", "Cal Cole, R.P.A.",
                        "Cal Cole CCIM", "Cal Cole, CPM, CCIM"):
            self.assertEqual(teampage._is_name(written), "Cal Cole", written)
        for heading in ("Key Personnel", "Sales Manager", "Corporate Officers", "Get Started"):
            self.assertIsNone(teampage._is_name(heading), heading)
        # so a section heading over a title-first page no longer tips its layout, whatever the last name carries
        for last in ("Dr. Cal Cole", "Cal Cole, CPM®", "Cal Cole, Ph.D.", "Cal Cole, CRE"):
            lines = ["Key Personnel", "Vice President", "Alan Abel", "President", "Bea Bond", "Founder", last]
            self.assertEqual(teampage.read_people(lines), [("Bea Bond", "President"), ("Cal Cole", "Founder")], last)

    def test_a_bio_sentence_is_not_a_title(self):
        self.assertEqual(teampage.read_people(["Alan Abel", "Alan is President of a partner firm and leads its fund"]), [])

    def test_the_profile_must_confirm_a_top_title(self):
        # the page pairing is a guess; only the person's own role on the profile result counts, never a company blurb
        for headline, content, kept in (
                ("Alan Abel - Vice President - Example Builders | LinkedIn", "", False),
                ("Alan Abel - Example Builders | LinkedIn", "", False),
                ("Alan Abel - Property Manager - Example Builders | LinkedIn", "Owner and operator of 40 communities", False),
                ("Alan Abel - Example Builders | LinkedIn", "Regional Manager at Example Builders. Our founder started", False),
                ("Alan Abel - Example Builders | LinkedIn", "Director of Operations at Example Builders, reporting to the CEO", False),
                ("Alan Abel - V.P. Operations - Example Builders | LinkedIn", "", False),
                ("Alan Abel - Product Owner - Example Builders | LinkedIn", "", False),
                ("Alan Abel - President - Example Builders | LinkedIn", "", True),
                ("Alan Abel - President at Example Builders | LinkedIn", "", True),
                ("Alan Abel - Example Builders | LinkedIn", "President at Example Builders · Experience", True)):
            class OneProfile(Fake):
                def request(self, method, url, **kw):
                    if "/search?" in url:
                        return {"results": [{"url": "https://www.linkedin.com/in/alan-abel", "title": headline, "content": content}]}
                    return super().request(method, url, **kw)
            link, role, _ = teampage.linkedin_for("Alan Abel", "Example Builders", http=OneProfile())
            self.assertEqual(bool(link), kept, (headline, content))
            if kept:
                self.assertEqual(role, "President")

    def test_title_first_pages_give_each_title_to_the_name_below_it(self):
        lines = ["President", "Alan Abel", "Vice President", "Bea Bond", "Chief Financial Officer", "Cal Cole"]
        self.assertEqual(teampage.read_people(lines), [("Alan Abel", "President"), ("Cal Cole", "Chief Financial Officer")])
        self.assertEqual(teampage.read_people(["Vice President", "Alan Abel", "President", "Bea Bond"]),
                         [("Bea Bond", "President")])
        self.assertEqual(teampage.read_people(["Alan Abel", "President", "Bea Bond", "Vice President", "Cal Cole", "Founder"]),
                         [("Alan Abel", "President"), ("Cal Cole", "Founder")])

    def test_a_refused_or_failing_robots_file_disallows_everything(self):
        for status in (401, 403, 500, 503):
            class Refused(Fake):
                def request(self, method, url, **kw):
                    if url.endswith("/robots.txt"):
                        self.urls.append(url)
                        raise HTTPError(status, "", url)
                    return super().request(method, url, **kw)
            http = Refused(pages=SITE)
            self.assertEqual(teampage.people("Example Builders", http=http, domain="example-builders.test"), [], status)
            self.assertEqual(http.urls, ["https://example-builders.test/robots.txt"])

        class Unreachable(Fake):
            def request(self, method, url, **kw):
                raise OSError("timed out")
        self.assertEqual(teampage.people("Example Builders", http=Unreachable(pages=SITE), domain="example-builders.test"), [])

    def test_robots_txt_is_respected(self):
        http = Fake(robots="User-agent: *\nDisallow: /leadership\n", pages=SITE)
        self.assertEqual(teampage.people("Example Builders", http=http, domain="example-builders.test"), [])
        self.assertNotIn("https://example-builders.test/leadership", http.urls)
        http = Fake(robots="User-agent: *\nDisallow: /\n", pages=SITE)
        self.assertEqual(teampage.people("Example Builders", http=http, domain="example-builders.test"), [])
        self.assertNotIn("https://example-builders.test", http.urls)

    def test_no_robots_file_means_allowed(self):
        out = teampage.people("Example Builders", http=Fake(robots=None, pages=SITE), domain="example-builders.test")
        self.assertEqual(len(out), 3)

    def test_no_domain_or_a_dead_site_gives_nobody(self):
        self.assertEqual(teampage.people("Example Builders", http=Fake(pages=SITE)), [])
        self.assertEqual(teampage.people("Example Builders", http=Fake(), domain="dead.test"), [])

    def test_a_leader_with_no_profile_at_all_goes_out_as_the_site_tier(self):
        # M-PR96: the search answered and no result is this person's profile: the firm's own page is the evidence
        class NoProfiles(Fake):
            def request(self, method, url, **kw):
                if "/search?" in url:
                    return {"results": [{"url": "https://www.linkedin.com/in/x", "title": "Somebody Else | LinkedIn"}]}
                return super().request(method, url, **kw)
        out = teampage.people("Example Builders", http=NoProfiles(pages=SITE), domain="example-builders.test")
        self.assertEqual([(p.name, p.title) for p in out],
                         [("Jane Q. Roe", "President & CEO"), ("John Doe", "Founder"), ("Sam Poe", "Chief Financial Officer")])
        for p in out:
            self.assertEqual(p.linkedin, "")
            self.assertEqual(p.extra, {"tier": "site"})
            self.assertIn("site only: no LinkedIn profile found", p.evidence)
            self.assertIn("example-builders.test/leadership", p.evidence)

    def test_profile_confirmed_people_come_before_the_site_tier(self):
        class OnlySam(Fake):
            def request(self, method, url, **kw):
                if "/search?" in url and "Sam" not in url:
                    return {"results": []}
                return super().request(method, url, **kw)
        out = teampage.people("Example Builders", http=OnlySam(pages=SITE), domain="example-builders.test")
        self.assertEqual([(p.name, bool(p.linkedin)) for p in out], [("Sam Poe", True), ("Jane Q. Roe", False), ("John Doe", False)])

    def test_a_profile_that_contradicts_the_page_still_drops_the_person(self):
        class Contradicts(Fake):
            def request(self, method, url, **kw):
                if "/search?" in url:
                    name = "Jane Q. Roe" if "Jane" in url else ("John Doe" if "John" in url else "Sam Poe")
                    return {"results": [{"url": "https://www.linkedin.com/in/p", "title": f"{name} - Property Manager - Example Builders | LinkedIn"}]}
                return super().request(method, url, **kw)
        self.assertEqual(teampage.people("Example Builders", http=Contradicts(pages=SITE), domain="example-builders.test"), [])

    def test_a_result_showing_no_role_neither_confirms_nor_contradicts(self):
        # "Name - Company | LinkedIn" or a namesake with no role: the page's title goes out as the site tier, the result's
        # link stays out of the linkedin column; a real other role or "Retired" still drops the person
        for title, content, status in (
                ("Alan Abel - Example Builders | LinkedIn", "Experience: Example Builders · Location: Austin", "silent"),
                ("Alan Abel - Example Builders Inc. | LinkedIn", "", "silent"),
                ("Alan Abel - -- | LinkedIn", "-- · Experience: Example Builders · Location: Austin", "silent"),
                ("Alan Abel | LinkedIn", "Passionate about building homes families love across central Texas for thirty "
                                         "years · Experience: Example Builders", "contradicted"),   # a bio line is not silence
                ("Alan Abel | LinkedIn", "Alan has spent twelve years growing Other Residential Group across Dallas and Fort Worth",
                 "contradicted"),
                ("Alan Abel - Example | LinkedIn", "", "silent"),
                ("Alan Abel, MBA, PMP - Example Builders | LinkedIn", "", "silent"),
                ("Alan Abel - Example Builders, Inc. | LinkedIn", "", "silent"),
                ("Alan Abel | LinkedIn", "Experienced leader with a demonstrated history of working in the construction industry for "
                                         "thirty years · Experience: Example Builders", "contradicted"),
                ("Alan Abel - -- | LinkedIn", "-- · Experience: Other Construction Group", "contradicted"),   # another firm
                ("Alan Abel - Other Residential | LinkedIn", "Experience: Other Residential", "contradicted"),
                ("Alan Abel - Retired | LinkedIn", "Retired · Experience: Example Builders", "contradicted"),
                ("Alan Abel - Example Builders | LinkedIn", "Real Estate Developer · Experience: Example Builders", "contradicted"),
                ("Alan Abel - Leasing Manager - Example Builders | LinkedIn", "", "contradicted"),
                ("Alan Abel - Owner, Other Investment Group | LinkedIn", "", "contradicted"),
                # code review on leadforge #20: a role with no top title in it is a role, never silence
                ("Alan Abel - Leasing Manager | LinkedIn", "", "contradicted"),
                ("Alan Abel - Project Manager | LinkedIn", "", "contradicted"),
                ("Alan Abel - Superintendent - Example Builders | LinkedIn", "", "contradicted"),
                ("Alan Abel - Estimator - Example Builders | LinkedIn", "", "contradicted"),
                ("Alan Abel - Software Engineer - Google | LinkedIn", "", "contradicted"),
                # second review round: a role next to the firm's name, a comma headline, a long or dot-less snippet
                ("Alan Abel - Leasing Manager at Example Builders | LinkedIn", "", "contradicted"),
                ("Alan Abel - Example Builders | LinkedIn", "Leasing Manager at Example Builders · Experience: Example Builders", "contradicted"),
                ("Alan Abel - Example Builders Leasing Manager | LinkedIn", "", "contradicted"),
                ("Alan Abel - Example Builders | LinkedIn", "Example Builders Leasing Manager · Location: Austin", "contradicted"),
                ("Alan Abel, Leasing Manager | LinkedIn", "", "contradicted"),
                ("Alan Abel - Example Builders | LinkedIn", "Alan has spent twelve years in our Austin office as the leasing manager "
                                                            "for our communities · Experience: Example Builders", "contradicted"),
                ("Alan Abel - Example Builders | LinkedIn", "Alan works at Other Residential Group in Dallas as a leasing manager now", "contradicted"),
                ("Alan Abel - Ex-Example Builders | LinkedIn", "", "contradicted"),
                # third review round: this firm's name plus another firm or a department word, an Experience line ending at \n
                ("Alan Abel - Example Builders · Other Co | LinkedIn", "", "contradicted"),
                ("Alan Abel - Example Builders / Other Co | LinkedIn", "", "contradicted"),
                ("Alan Abel - Example Builders & Other Co | LinkedIn", "", "contradicted"),
                ("Alan Abel - Example Builders and Other Co | LinkedIn", "", "contradicted"),
                ("Alan Abel - Other Co (Example Builders) | LinkedIn", "", "contradicted"),
                ("Alan Abel - Example Builders (Acquired by Other Co) | LinkedIn", "", "contradicted"),
                ("Alan Abel - Example Builders | LinkedIn", "Experience: Example Builders; Other Co · Location: Austin", "contradicted"),
                ("Alan Abel - Example Builders HR | LinkedIn", "", "contradicted"),
                ("Alan Abel - Example Builders Accounting | LinkedIn", "", "contradicted"),
                ("Alan Abel - Example Realty | LinkedIn", "", "contradicted"),
                ("Alan Abel - Example Builders | LinkedIn", "Experience: Other Co\nLocation: Austin", "contradicted"),
                ("Alan Abel - The Example Builders Company | LinkedIn", "Experience: Example Builders\nLocation: Austin", "silent"),
                # the full snippet LinkedIn search results carry, with nothing about a role: silent
                ("Alan Abel - Example Builders | LinkedIn", "Experience: Example Builders · Education: University of Texas at Austin · "
                 "Location: Greater Minneapolis-St. Paul Area · 500+ connections on LinkedIn. View Alan Abel\u2019s profile on "
                 "LinkedIn, a professional community of 1 billion members.", "silent"),
                ("Alan Abel - -- | LinkedIn", "-- · Experience: Example Builders · Location: Austin · 11 connections on LinkedIn.", "silent"),
                # fourth review round: text after the first field marker is read too
                ("Alan Abel - Example Builders | LinkedIn", "Current role: Leasing Manager at Other Co · Experience: Example Builders", "contradicted"),
                ("Alan Abel - Example Builders | LinkedIn", "Seniority: Manager · Experience: Example Builders", "contradicted"),
                ("Alan Abel - Example Builders | LinkedIn", "Experience: Example Builders · Location: Dallas · 500+ connections on "
                 "LinkedIn. Alan is Director of Sales at Other Co.", "contradicted"),
                ("Alan Abel - Example Builders | LinkedIn", "View Alan Abel's profile on LinkedIn. Alan works at Other Co as VP. "
                 "Experience: Example Builders", "contradicted"),
                ("Alan Abel - Example Builders | LinkedIn", "Experience: Example Builders · Location: Dallas. Previously VP at Other Co",
                 "contradicted"),
                ("Alan Abel - Example Builders | LinkedIn", "Experience: Example Builders · Location: Dallas · Other Co", "contradicted")):
            class One(Fake):
                def request(self, method, url, **kw):
                    if "/search?" in url:
                        return {"results": [{"url": "https://www.linkedin.com/in/alan-abel", "title": title, "content": content}]}
                    return super().request(method, url, **kw)
            self.assertEqual(teampage.profile_check("Alan Abel", "Example Builders", http=One())[0], status, title)
            self.assertEqual(teampage.linkedin_for("Alan Abel", "Example Builders", http=One()), ("", "", ""), title)

        class Silent(Fake):
            def request(self, method, url, **kw):
                if "/search?" in url:
                    name = "Jane Q. Roe" if "Jane" in url else ("John Doe" if "John" in url else "Sam Poe")
                    return {"results": [{"url": "https://www.linkedin.com/in/p", "title": f"{name} - Example Builders | LinkedIn"}]}
                return super().request(method, url, **kw)
        out = teampage.people("Example Builders", http=Silent(pages=SITE), domain="example-builders.test")
        self.assertEqual([(p.name, p.title, p.linkedin) for p in out],
                         [("Jane Q. Roe", "President & CEO", ""), ("John Doe", "Founder", ""), ("Sam Poe", "Chief Financial Officer", "")])
        self.assertIn("LinkedIn result https://www.linkedin.com/in/p shows no role", out[0].evidence)

    def test_silence_needs_this_firms_own_name_not_a_generic_word_of_it(self):
        self.assertFalse(teampage._shows_no_role("Alan Abel - Holdings | LinkedIn", "", ("Example Holdings",)))
        self.assertTrue(teampage._shows_no_role("Alan Abel - Example Holdings, LLC | LinkedIn", "", ("Example Holdings",)))
        self.assertTrue(teampage._shows_no_role("Alan Abel - Living Homes LLC | LinkedIn", "", ("Living Homes",)))   # filler-only name
        self.assertFalse(teampage._shows_no_role("Alan Abel - Living | LinkedIn", "", ("Living Homes",)))

    def test_a_role_hidden_inside_a_neutral_part_of_the_snippet_is_read(self):
        # code review round five on leadforge #20: Location/Education values and LinkedIn's "View" line are dropped only
        # when they hold nothing else
        firms, title = ("Acme Builders LLC",), "Jane Doe - Acme Builders | LinkedIn"
        for snippet in ("Location: Houston | Current role: Partner at OtherCo",
                        "Location: Houston, Texas Experience: OtherCo Inc",
                        "Education: Rice University Current role: Partner at OtherCo",
                        "Education: Rice University Seniority: Owner",
                        "Location: Houston, Texas, CEO of OtherCo",
                        "Location: Houston; Owner of OtherCo",
                        "Location: Houston - President, OtherCo",
                        "Location: Houston \u2026 CEO at OtherCo",
                        "Location: Houston! CEO at OtherCo",
                        "Location: St. Louis Partner at OtherCo",
                        "View Jane Doe, CEO at OtherCo's profile on LinkedIn",
                        "View Jane Doe's profile on LinkedIn, CEO at OtherCo; 500+ connections",
                        "Location: Houston, Texas, working at OtherCo",
                        "Education: Rice University, works at OtherCo",
                        "Location: Houston OtherCo Inc",
                        "Education: Rice University and runs OtherCo",
                        "Education: Rice University and founded OtherCo",
                        "View Alan Abel Acme Corp Inc's profile on LinkedIn",
                        "Location: Houston, Texas and also helping grow a family business today"):
            self.assertFalse(teampage._shows_no_role(title, snippet, firms), snippet)
        for snippet in ("Experience: Acme Builders · Education: University of Texas at Austin · Location: St. Louis, Missouri",
                        "Experience: Acme Builders · Location: Houston, Texas, United States · 1.2K followers",
                        "View Jane Doe, MBA\u2019s profile on LinkedIn, the world\u2019s largest professional community.",
                        "Nov 17, 2022 \u00b7 Experience: Acme Builders",
                        "Experience: Acme Builders \u00b7 Location: Washington, District of Columbia"):
            self.assertTrue(teampage._shows_no_role(title, snippet, firms), snippet)

    def test_a_failed_search_checks_nothing_so_ships_nobody(self):
        class EnginesDown(Fake):
            def request(self, method, url, **kw):
                if "/search?" in url:
                    return {"results": [], "unresponsive_engines": [["bing", "timeout"]]}
                return super().request(method, url, **kw)
        self.assertEqual(teampage.people("Example Builders", http=EnginesDown(pages=SITE), domain="example-builders.test"), [])

        class SomeEnginesDown(Fake):
            # engines answered, nothing about the person; others listed unresponsive, as brave, google and qwant are on
            # every query on our SearXNG: that is "none", or no site-tier person could ever ship
            def request(self, method, url, **kw):
                if "/search?" in url:
                    return {"results": [{"url": "https://example.test/x", "title": "Unrelated"}],
                            "unresponsive_engines": [["google", "timeout"]]}
                return super().request(method, url, **kw)
        self.assertEqual(teampage.profile_check("Jane Q. Roe", "Example Builders", http=SomeEnginesDown())[0], "none")

    def test_the_basic_vet_keeps_two_site_tier_people_at_one_firm(self):
        from leadforge.models import Firm, Person
        from leadforge.plugins import basic_vet_people
        ps = [Person(name=n, firm="Example Builders", title="President", evidence=f"{n} - President - Example Builders")
              for n in ("Ann Ash", "Bo Birch", "Ann Ash")]
        kept = basic_vet_people(ps, Firm(name="Example Builders", domain="example-builders.test"), {"per_firm": 3})
        self.assertEqual([p.name for p in kept], ["Ann Ash", "Bo Birch"])

    def test_page_reads_and_lookups_are_charged_to_their_caps(self):
        b = Budget({"teampage": 10, "searxng": 2}, strict=True)
        with self.assertRaises(CapReached):
            teampage.people("Example Builders", http=Fake(pages=SITE), budget=b, domain="example-builders.test")
        self.assertEqual(b.used["searxng"], 2)
        self.assertEqual(b.used["teampage"], 4)          # robots.txt + home + leadership + about

    def test_profile_check_asks_for_the_searxng_cap_too(self):
        profile = {"name": "t", "firms_source": "hunter", "states": ["TX"], "people_service": ["teampage"],
                   "caps": {"hunter_discover": 1, "teampage": 10}}
        with self.assertRaisesRegex(pipeline.ProfileError, "no cap for 'searxng'"):
            pipeline.check_profile(profile, env_check=False)
        profile["caps"]["searxng"] = 5
        profile.update(ledger_dir="/tmp/x", monthly_caps={"hunter_discover": 1, "teampage": 10})
        with self.assertRaisesRegex(pipeline.ProfileError, "no monthly cap for 'searxng'"):
            pipeline.check_profile(profile, env_check=False)


    def test_a_role_at_another_company_does_not_count(self):
        cases = [("Founder & COO, Other Robotics", "Example Builders", ("Founder & COO", False)),
                 ("President, Other Residential", "Example Builders", ("President", False)),
                 ("Founder and Managing Partner at The Example Group", "Example Group Holdings", ("Founder and Managing Partner", True)),
                 ("CEO, President", "Example Builders", ("CEO, President", True)),
                 ("President & CEO", "Example Builders", ("President & CEO", True)),
                 ("Executive Chairman, Shareholder", "Example Builders", ("Executive Chairman, Shareholder", True)),   # two roles
                 ("Owner, PSI Inc.", "Plumbing Services", ("Owner", True)),            # the firm's own initials
                 ("Owner, PSI Inc.", "Blue Ridge Mechanical", ("Owner", False)),
                 # #18 review round 2: two initials alone, or a company whose name starts with a role word, is another firm
                 ("CEO at AB InBev", "Acme Builders", ("CEO", False)),
                 ("Owner at ABC Supply", "Acme Builders", ("Owner", False)),
                 ("Owner, BAC", "Bay Area", ("Owner", False)),
                 ("Owner, ABM Inc.", "Acme Builders Mechanical", ("Owner", True)),
                 ("CEO, Investors Title Company", "Example Builders", ("CEO", False)),
                 ("President, Members Credit Union", "Example Builders", ("President", False))]
        for role, firm, want in cases:
            self.assertEqual(teampage.role_at_firm(role, firm), want, role)

    def test_role_reading_handles_cut_titles_and_of(self):
        r = teampage.profile_role
        self.assertEqual(r("Alan Abel - Founder at The ... - LinkedIn", "Founder and Managing Partner at The Example Group · More"),
                         "Founder and Managing Partner at The Example Group")
        self.assertEqual(teampage.role_at_firm(r("Alan Abel - CEO of Example Properties | LinkedIn", "View the profile"), "Example PR"),
                         ("CEO", True))
        self.assertEqual(r("Alan Abel - Example Builders | LinkedIn", "Regional Manager at Example Builders. Our founder started"), "")

    def test_only_a_top_role_at_this_firm_counts(self):
        def judged(headline):
            role, same = teampage.role_at_firm(teampage.profile_role(headline, ""), "Example Builders Inc")
            return role, same and teampage.top_role(role)
        self.assertEqual(judged("Jane Roe - CEO - Other Ventures | LinkedIn"), ("CEO", False))       # an advisor's own company
        self.assertEqual(judged("Jane Roe - CEO - Example Builders | LinkedIn"), ("CEO", True))
        self.assertEqual(judged("Jane Roe - Principal - Example Builders | LinkedIn"), ("Principal", True))
        for role in ("Chief of Staff to the CEO", "Owner's Representative", "Former CEO", "Retired President", "Ex-CEO",
                     "Principal Engineer", "President Emeritus", "Advisor to the Founder"):
            self.assertFalse(judged(f"Jane Roe - {role} - Example Builders | LinkedIn")[1], role)

if __name__ == "__main__":
    unittest.main()
