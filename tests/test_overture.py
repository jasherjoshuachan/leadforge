"""Overture Maps website lookup: made-up firms only (the repo is public), no network, no duckdb."""
import csv
import json
import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

from leadforge import pipeline
from leadforge.models import Firm
from leadforge.providers import ALL
from leadforge.records import overture, cache, _files
from tests.test_records_pipeline import fake_service, person

RELEASE = "2026-12-16.0"
CATS = ["hvac_service", "plumbing"]


def idx(rows):
    """An Index from (name, city, state, website) rows."""
    i = overture.Index(RELEASE)
    for name, city, st, site in rows:
        i.add(name, city, st, site)
    return i


def F(**kw):
    kw.setdefault("domain", "")
    return Firm(**kw)


def raw(name, city, st, sites, primary="hvac_service", alternates=None, country="US", region=None):
    return (name, [{"locality": city, "region": region or st, "country": country, "postcode": "00000"}],
            sites, primary, alternates or [])


class Lookup(unittest.TestCase):
    def site(self, firm, rows, **kw):
        return overture.site_for(firm, idx(rows), **kw)

    def test_same_name_same_state_gives_the_registrable_domain(self):
        rows = [("Sample Heating & Air, LLC", "Dallas", "TX", "https://www.sampleheating-test.com/")]
        self.assertEqual(self.site(F(name="Sample Heating & Air", state="TX", city="Dallas"), rows), "sampleheating-test.com")
        self.assertEqual(self.site(F(name="Sample Heating & Air", state="VA", city="Dallas"), rows), "")      # other state: never

    def test_the_legal_name_and_the_trading_name_are_both_tried(self):
        rows = [("Roe Mechanical", "Austin", "TX", "roemech-test.com")]
        self.assertEqual(self.site(F(name="Other Name", legal_name="ROE MECHANICAL, INC.", state="TX", city="Austin"), rows), "roemech-test.com")
        rows = [("The Roe Companies", "Austin", "TX", "roecompanies-test.com")]
        self.assertEqual(self.site(F(name="x", legal_name="SAMPLE INC. D.B.A. THE ROE COMPANIES", state="TX", city="Austin"), rows), "roecompanies-test.com")

    def test_same_city_is_preferred_and_two_cities_with_one_name_need_the_city(self):
        rows = [("Roe Air", "Austin", "TX", "roeairsample-austin.com"), ("Roe Air", "Waco", "TX", "roeairsample-waco.com")]
        self.assertEqual(self.site(F(name="Roe Air", state="TX", city="Waco"), rows), "roeairsample-waco.com")
        self.assertEqual(self.site(F(name="Roe Air", state="TX", city="Austin"), rows), "roeairsample-austin.com")
        self.assertEqual(self.site(F(name="Roe Air", state="TX", city="Dallas"), rows), "")       # name not unique in the state: unsure

    def test_a_state_only_match_counts_when_the_name_is_the_one_listing(self):
        rows = [("Roe Air", "Waco", "TX", "roeairsample.com")]
        self.assertEqual(self.site(F(name="Roe Air", state="TX", city="Dallas"), rows), "roeairsample.com")
        self.assertEqual(self.site(F(name="Roe Air", state="TX", city=""), rows), "roeairsample.com")
        # the same listing twice (a duplicate) is still one listing; a listing with no website next to it is not
        self.assertEqual(self.site(F(name="Roe Air", state="TX", city="Dallas"), rows + rows), "roeairsample.com")
        self.assertEqual(self.site(F(name="Roe Air", state="TX", city="Dallas"), rows + [("Roe Air", "Waco", "TX", "")]), "roeairsample.com")
        self.assertEqual(self.site(F(name="Roe Air", state="TX", city="Dallas"), rows + [("Roe Air", "Tyler", "TX", "")]), "")

    def test_a_state_only_match_also_needs_the_domain_to_carry_the_firms_name(self):
        """'Roe Air Conditioning' filed in one city and a listing of the same name in another city with an unrelated website is
        a different firm (measured: a Florida firm taken for a different one)."""
        rows = [("Roe Air Conditioning", "Waco", "TX", "https://www.unrelated-sample.com")]
        self.assertEqual(self.site(F(name="Roe Air Conditioning Inc", state="TX", city="Dallas"), rows), "")
        self.assertEqual(self.site(F(name="Roe Air Conditioning Inc", state="TX", city="Waco"), rows), "unrelated-sample.com")   # same city: a direct listing

    def test_spellings_listings_differ_in_still_match(self):
        rows = [("S. I. Roe Company", "Waco", "TX", "siroe-sample.com"), ("Sample Cooling", "Waco", "TX", "samplecooling-sample.com"),
                ("R & W Sample Builders", "Waco", "TX", "rwsample-sample.com")]
        for name, want in (("S.I. Roe Company", "siroe-sample.com"), ("Sample Cooling Company Of Waco", ""),
                           ("R. & W. Sample Builders, Inc.", "rwsample-sample.com"), ("Sample Cooling Co", "samplecooling-sample.com")):
            self.assertEqual(self.site(F(name=name, state="TX", city="Waco"), rows), want, name)
        self.assertEqual(self.site(F(name="Sample Air Company Of Waco", state="TX", city="Waco"),
                                   [("Sample Air of Waco", "Waco", "TX", "sampleair-sample.com")]), "sampleair-sample.com")

    def test_two_different_websites_in_one_city_are_unsure(self):
        rows = [("Roe Air", "Waco", "TX", "roeairsample.com"), ("Roe Air", "Waco", "TX", "roeairsample2.com")]
        self.assertEqual(self.site(F(name="Roe Air", state="TX", city="Waco"), rows), "")

    def test_listing_with_no_website_gives_nothing(self):
        self.assertEqual(self.site(F(name="Roe Air", state="TX", city="Waco"), [("Roe Air", "Waco", "TX", "")]), "")
        self.assertEqual(overture.site_for(F(name="Roe Air", state="TX"), None), "")
        self.assertEqual(self.site(F(name="", state="TX"), [("Roe Air", "Waco", "TX", "roeairsample.com")]), "")

    def test_social_listing_and_site_builder_hosts_are_refused(self):
        for url in ("https://www.facebook.com/roeairsample", "https://roeairsample.business.site/", "https://roeairsample.wixsite.com/mysite",
                    "https://www.yelp.com/biz/roe-air", "https://roeairsample.godaddysites.com", "ftp://roeairsample.com", "not a url"):
            self.assertEqual(self.site(F(name="Roe Air", state="TX", city="Waco"), [("Roe Air", "Waco", "TX", url)]), "", url)

    def test_the_next_listed_website_is_tried_when_the_first_is_refused(self):
        rows = [("Roe Air", "Waco", "TX", "https://www.facebook.com/roeairsample|https://roeairsample.com")]
        self.assertEqual(self.site(F(name="Roe Air", state="TX", city="Waco"), rows), "roeairsample.com")

    def test_equipment_makers_dealer_pages_are_refused_and_the_list_is_configurable(self):
        for url in ("https://www.bryant.com/", "https://www.heil-hvac.com/dealers/roe-air", "https://westinghousehvac.com",
                    "https://www.carrier.com/residential/en/us/dealers/roe"):
            self.assertEqual(self.site(F(name="Roe Air", state="TX", city="Waco"), [("Roe Air", "Waco", "TX", url)]), "", url)
        firm = F(name="Roe Air", state="TX", city="Waco")
        rows = [("Roe Air", "Waco", "TX", "https://roeairsample.com")]
        self.assertEqual(self.site(firm, rows, deny=["roeairsample.com"]), "")
        self.assertEqual(self.site(firm, [("Roe Air", "Waco", "TX", "https://www.bryant.com/")], deny=[]), "bryant.com")   # explicit empty list

    def test_a_deep_path_is_fine_on_the_firms_own_host_and_refused_on_any_other(self):
        firm = F(name="Roe Air", state="TX", city="Waco")
        self.assertEqual(self.site(firm, [("Roe Air", "Waco", "TX", "https://roeairsample.com/contact-us?utm=g")]), "roeairsample.com")
        self.assertEqual(self.site(firm, [("Roe Air", "Waco", "TX", "https://roeairsample.com/index.html")]), "roeairsample.com")
        self.assertEqual(self.site(firm, [("Roe Air", "Waco", "TX", "https://www.gottrust-sample.org/members/roe-air")]), "")
        self.assertEqual(self.site(firm, [("Roe Air", "Waco", "TX", "https://www.gottrust-sample.org/")]), "gottrust-sample.org")  # bare host: a direct listing

    def test_a_site_that_is_not_a_firm_tld_is_refused(self):
        firm = F(name="Roe Air", state="TX", city="Waco")
        self.assertEqual(self.site(firm, [("Roe Air", "Waco", "TX", "https://roeairsample.co.uk")]), "")


class IndexFiles(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def rows(self):
        return [raw("ROE AIR LLC", "Waco", "TX", ["https://roeairsample.com/"], alternates=["plumbing"]),
                raw("Sample Plumbing", "Austin", "TX", [], primary="plumbing"),
                raw("Sample Heating", "Reston", "VA", ["https://www.sampleheating-test.com"], primary="contractor", alternates=["hvac_service"]),
                raw("Sample Heating", "Reston", "VA", ["https://www.sampleheating-test.com"], primary="contractor", alternates=["hvac_service"]),
                raw("Elsewhere Air", "Tulsa", "OK", ["https://elsewhere.com"]),                       # a state we did not ask for
                raw("Abroad Air", "Mexico City", "TX", ["https://abroad-sample.com"], country="MX"),       # not a US address
                raw("", "Waco", "TX", ["https://noname.com"])]

    def test_download_writes_state_files_and_the_manifest_last(self):
        with mock.patch.object(overture, "_query", return_value=self.rows()) as q:
            path = overture.download(self.d, ["tx", "VA"], ["hvac_service", "plumbing", "contractor"], release=RELEASE)
        self.assertEqual(q.call_args[0], (RELEASE, ["TX", "VA"], ["hvac_service", "plumbing", "contractor"]))
        self.assertEqual(path, os.path.join(self.d, "overture", "manifest.json"))
        with open(os.path.join(self.d, "overture", RELEASE, "TX.csv"), newline="") as fh:
            tx = list(csv.DictReader(fh))
        self.assertEqual(list(tx[0]), ["name", "city", "state", "postcode", "website", "category"])
        self.assertEqual({r["name"]: (r["category"], r["website"]) for r in tx},
                         {"ROE AIR LLC": ("hvac_service", "https://roeairsample.com/"), "Sample Plumbing": ("plumbing", "")})
        with open(os.path.join(self.d, "overture", RELEASE, "VA.csv"), newline="") as fh:
            va = list(csv.DictReader(fh))
        self.assertEqual([(r["name"], r["category"]) for r in va], [("Sample Heating", "contractor")])      # the duplicate is one row
        with open(path) as fh:
            m = json.load(fh)
        self.assertEqual((m["release"], m["states"], m["listings"], m["with_website"]), (RELEASE, ["TX", "VA"], {"TX": 2, "VA": 1}, 2))
        self.assertIn("3 listings in 2 states", overture.summary(self.d))

    def test_load_index_reads_the_files_in_use_and_is_none_without_them(self):
        self.assertIsNone(overture.load_index(self.d))
        with mock.patch.object(overture, "_query", return_value=self.rows()):
            overture.download(self.d, ["TX", "VA"], ["hvac_service"], release=RELEASE)
        i = overture.load_index(self.d)
        self.assertEqual((i.release, i.rows), (RELEASE, 3))
        self.assertEqual(overture.site_for(F(name="Roe Air", state="TX", city="Waco"), i), "roeairsample.com")
        self.assertEqual(overture.site_for(F(name="Sample Heating Inc", state="VA", city="Reston"), i), "sampleheating-test.com")
        self.assertEqual(overture.load_index(self.d, ["VA"]).rows, 1)
        self.assertIsNone(overture.load_index(self.d, ["FL"]))

    def test_a_failed_download_keeps_the_files_in_use(self):
        with mock.patch.object(overture, "_query", return_value=self.rows()):
            overture.download(self.d, ["TX"], ["hvac_service"], release="2026-11-18.0")
        with mock.patch.object(overture, "_query", side_effect=_files.DownloadError("cut off")):
            with self.assertRaises(_files.DownloadError):
                overture.download(self.d, release=RELEASE)
        with mock.patch.object(overture, "_query", return_value=[]):                 # an empty answer is not a download either
            with self.assertRaises(_files.DownloadError):
                overture.download(self.d, release=RELEASE)
        self.assertEqual(overture.read_manifest(self.d)["release"], "2026-11-18.0")
        self.assertEqual(overture.load_index(self.d).rows, 2)
        self.assertFalse(os.path.exists(os.path.join(self.d, "overture", RELEASE)))

    def test_a_later_release_replaces_the_older_files_and_repeats_what_was_asked(self):
        with mock.patch.object(overture, "_query", return_value=self.rows()):
            overture.download(self.d, ["TX"], ["hvac_service"], release="2026-11-18.0")
        with mock.patch.object(overture, "_query", return_value=self.rows()) as q:
            overture.download(self.d, release=RELEASE)                              # nothing named: what the files in use hold
        self.assertEqual(q.call_args[0], (RELEASE, ["TX"], ["hvac_service"]))
        self.assertEqual(os.listdir(os.path.join(self.d, "overture")).count("2026-11-18.0"), 0)
        self.assertTrue(os.path.exists(os.path.join(self.d, "overture", RELEASE, "TX.csv")))

    def test_new_states_are_added_to_the_ones_held(self):
        with mock.patch.object(overture, "_query", return_value=self.rows()):
            overture.download(self.d, ["TX"], ["hvac_service"], release=RELEASE)
        with mock.patch.object(overture, "_query", return_value=self.rows()) as q:
            overture.download(self.d, ["VA"], ["plumbing"], release=RELEASE)
        self.assertEqual(q.call_args[0], (RELEASE, ["VA", "TX"], ["plumbing", "hvac_service"]))
        self.assertTrue(overture.covers(self.d, ["TX", "VA"], ["plumbing"]))
        self.assertFalse(overture.covers(self.d, ["FL"], []))

    def test_no_states_or_categories_and_nothing_to_repeat_is_a_clear_error(self):
        with self.assertRaises(_files.DownloadError) as e:
            overture.download(self.d, release=RELEASE)
        self.assertIn("which states and categories", str(e.exception))

    def test_bad_input_never_reaches_the_query(self):
        with mock.patch.object(overture, "_query") as q:
            for kw in ({"states": ["XX"], "categories": ["a"]}, {"states": ["TX"], "categories": ["a'); drop"]},
                       {"states": ["TX"], "categories": ["a"], "release": "../etc"}):
                with self.assertRaises(ValueError):
                    overture.download(self.d, **kw)
        q.assert_not_called()

    def test_without_duckdb_the_error_says_what_to_install(self):
        with mock.patch.dict(sys.modules, {"duckdb": None}):
            with self.assertRaises(_files.DownloadError) as e:
                overture._query(RELEASE, ["TX"], ["hvac_service"])
        self.assertIn("pip install duckdb", str(e.exception))

    def test_latest_release_comes_from_the_bucket_listing(self):
        xml = (b'<?xml version="1.0"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><Prefix>release/</Prefix>'
               b'<CommonPrefixes><Prefix>release/2026-10-21.0/</Prefix></CommonPrefixes>'
               b'<CommonPrefixes><Prefix>release/2026-12-16.0/</Prefix></CommonPrefixes>'
               b'<CommonPrefixes><Prefix>release/2026-11-18.0/</Prefix></CommonPrefixes>'
               b'<CommonPrefixes><Prefix>release/not-a-release/</Prefix></CommonPrefixes></ListBucketResult>')
        op = mock.MagicMock()
        op.open.return_value.__enter__.return_value.read.return_value = xml
        self.assertEqual(overture.latest_release(op), "2026-12-16.0")
        empty = mock.MagicMock()
        empty.open.return_value.__enter__.return_value.read.return_value = b"<ListBucketResult/>"
        with self.assertRaises(_files.DownloadError):
            overture.latest_release(empty)

    def test_the_box_table_has_the_fifty_states_and_dc(self):
        self.assertEqual(len(overture.BBOX), 51)
        self.assertIn("DC", overture.BBOX)
        for st, (x0, x1, y0, y1) in overture.BBOX.items():
            self.assertTrue(-180 <= x0 < x1 <= -66 and 18 <= y0 < y1 <= 72, st)


class RefreshCache(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.rows = [raw("Roe Air", "Waco", "TX", ["https://roeairsample.com"])]

    def refresh(self, **kw):
        with mock.patch.object(overture, "_query", return_value=self.rows), mock.patch.object(overture, "latest_release", return_value=RELEASE):
            return cache.refresh(self.d, ["overture"], **kw)["overture"]

    def test_overture_is_a_named_source_and_downloads_with_the_options_given(self):
        r = self.refresh(options={"overture": {"states": ["TX"], "categories": CATS}})
        self.assertEqual(r["status"], "downloaded")
        self.assertEqual(r["path"], cache.path_of(self.d, "overture"))

    def test_it_is_not_refreshed_sooner_than_monthly_but_a_new_state_is_fetched_at_once(self):
        opts = {"overture": {"states": ["TX"], "categories": CATS}}
        self.refresh(options=opts)
        week = time.time() + 8 * 86400
        self.assertEqual(self.refresh(options=opts, now=week)["status"], "fresh")             # 8 days: weekly lists would refresh, this does not
        self.assertEqual(self.refresh(options={"overture": {"states": ["TX", "VA"], "categories": CATS}}, now=week)["status"], "downloaded")
        self.assertEqual(self.refresh(options=opts, now=time.time() + 40 * 86400)["status"], "downloaded")   # past a month

    def test_a_failed_refresh_keeps_the_old_file_and_says_so(self):
        self.refresh(options={"overture": {"states": ["TX"], "categories": CATS}})
        with mock.patch.object(overture, "_query", side_effect=_files.DownloadError("no network")), \
                mock.patch.object(overture, "latest_release", return_value="2027-01-20.0"):
            r = cache.refresh(self.d, ["overture"], force=True)["overture"]
        self.assertEqual((r["status"], r["have_file"]), ("failed", True))
        self.assertEqual(overture.read_manifest(self.d)["release"], RELEASE)

    def test_with_no_earlier_download_and_no_options_it_fails_with_the_reason(self):
        r = self.refresh()
        self.assertEqual(r["status"], "failed")
        self.assertIn("which states and categories", r["error"])


class PipelineWithOverture(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.out = os.path.join(self.dir, "run")
        sites = {"Beta Properties": ("beta.example", 2), "Gamma Title": ("gammatitle.example", 2)}
        self.web = fake_service("fakeweb", ("website",), website=lambda n: sites.get(n, ("", 0)))
        self.free = fake_service("freepeople", ("people",), people=lambda n: [person(n)])
        reg = mock.patch.dict(ALL, {"fakeweb": self.web, "freepeople": self.free})
        reg.start()
        self.addCleanup(reg.stop)
        env = mock.patch.dict(os.environ, {"LEADFORGE_ENGINE": "basic"})
        env.start()
        self.addCleanup(env.stop)
        self.built = [Firm(name="Alpha Homes", domain="", state="TX", city="Dallas", staff=900, source="vadpor"),
                      Firm(name="Beta Properties", domain="", state="TX", city="Austin", staff=500, source="vadpor"),
                      Firm(name="Gamma Title", domain="gammalicence.example", state="TX", city="Austin", staff=400, source="vadpor"),
                      Firm(name="Delta Realty", domain="", state="TX", city="Waco", staff=300, source="vadpor")]
        rows = [raw("ALPHA HOMES LLC", "Dallas", "TX", ["https://www.alphahomes-sample.com/"]),
                raw("Gamma Title Co", "Austin", "TX", ["https://gamma-overture-sample.com"]),         # the licence's own site wins over this
                raw("Delta Realty", "Waco", "TX", ["https://www.facebook.com/deltarealty"])]       # refused: the search is spent
        with mock.patch.object(overture, "_query", return_value=rows):
            overture.download(self.dir, ["TX"], ["real_estate"], release=RELEASE)

    def run_pipeline(self, overture_on=True, **rc):
        profile = {"states": ["TX"], "firms_source": "records", "website_service": "fakeweb", "people_service": ["freepeople"],
                   "records": {"data_dir": self.dir, "overture": overture_on, **rc}, "skip_words": [], "max_firms": 10, "per_firm": 1,
                   "caps": {"fakeweb": 10, "freepeople": 10}}
        logs = []
        with mock.patch("leadforge.records.build", return_value=self.built):
            rep = pipeline.run(profile, self.out, log=logs.append, env_check=False)
        return rep, logs

    def domains(self):
        with open(os.path.join(self.out, "candidates.csv"), newline="") as fh:
            return {r["firm"]: r["domain"] for r in csv.DictReader(fh)}

    def test_order_is_licence_site_then_overture_then_search(self):
        rep, _ = self.run_pipeline()
        self.assertEqual(self.web.calls, [("website", "Beta Properties"), ("website", "Delta Realty")])     # only these two cost a search
        self.assertEqual(self.domains(), {"Alpha Homes": "alphahomes-sample.com", "Beta Properties": "beta.example",
                                          "Gamma Title": "gammalicence.example"})
        self.assertEqual({k: v for k, v in rep["records_funnel"].items() if k.startswith("website_")},
                         {"website_from_overture": 1, "website_from_licence": 1})

    def test_off_by_default(self):
        rep, _ = self.run_pipeline(overture_on=False)
        self.assertEqual([c[1] for c in self.web.calls], ["Alpha Homes", "Beta Properties", "Delta Realty"])
        self.assertNotIn("website_from_overture", rep["records_funnel"])

    def test_missing_files_are_logged_and_every_firm_is_searched_as_before(self):
        os.remove(os.path.join(self.dir, "overture", "manifest.json"))
        rep, logs = self.run_pipeline()
        self.assertEqual([c[1] for c in self.web.calls], ["Alpha Homes", "Beta Properties", "Delta Realty"])
        self.assertEqual(rep["records_funnel"]["overture_index"], "missing")
        self.assertTrue(any(l.startswith("overture: no files") for l in logs))

    def test_the_profile_can_deny_more_domains(self):
        self.run_pipeline(overture_deny=["alphahomes-sample.com"])
        self.assertIn(("website", "Alpha Homes"), self.web.calls)


if __name__ == "__main__":
    unittest.main()
