"""Licences as the firm source (HVAC): issue dates, the strict licence-to-size join, the Texas entity age, the weekly file cache,
and the licence holder as a lead only when a second source confirms the title. No network."""
import csv
import json
import os
import tempfile
import time
import types
import unittest
from unittest import mock

from leadforge import pipeline, records
from leadforge.budget import Budget, CapReached
from leadforge.http import HTTPError
from leadforge.models import Firm, Person
from leadforge.providers import ALL, licence_holder
from leadforge.records import _files, cache, cslb, form5500, osha300a, tdlr, txentity
from tests.test_records import F5500_HEAD, OSHA_HEAD, write

CSLB_HEAD = ["LicenseNumber", "BusinessType", "BusinessName", "Address", "City", "State", "ZIP Code", "County", "PhoneNumber",
             "IssueDate", "ExpirationDate", "Classification(s)", "Status"]
TDLR_HEAD = ["LICENSE TYPE", "LICENSE NUMBER", "LICENSE EXPIRATION DATE", "COUNTY", "NAME", "BUSINESS NAME", "BUSINESS COUNTY",
             "BUSINESS CITY, STATE ZIP", "BUSINESS PHONE", "BUSINESS ADDRESS-LINE1", "LICENSE SUBTYPE", "PHONE NUMBER"]
ENTITY_HEAD = ["taxpayer_number", "taxpayer_name", "taxpayer_city", "taxpayer_state", "sos_charter_date", "_621111"]


def lic(name, state="CA", city="", founded="", number="1", source="cslb", contact="", role=""):
    return Firm(name=name, domain="", state=state, city=city, source=source, licence=number, founded=founded,
                age_source=f"{source} {number} {founded}" if founded else "", age_kind="licence" if founded else "",
                contact=contact, contact_role=role)


def sized(name, staff, state="CA", city="", code="238220", ein="", source="osha300a"):
    return Firm(name=name, domain="", state=state, city=city, staff=staff, code=code, ein=ein, source=source)


class IsoDate(unittest.TestCase):
    def test_the_formats_the_state_files_use(self):
        for raw, want in [("10/02/2015", "2015-10-02"), ("1/5/2020", "2020-01-05"), ("2015-10-02T00:00:00.000", "2015-10-02"),
                          ("20151002", "2015-10-02"), ("42279", "2015-10-02"), ("", ""), ("n/a", ""), ("13/40/2015", ""), ("00/00/0000", "")]:
            self.assertEqual(_files.iso_date(raw), want, raw)


class Joins(unittest.TestCase):
    def test_cslb_rows_carry_the_licence_issue_date_and_where_it_came_from(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "c.csv")
        write(p, CSLB_HEAD, [["1007876", "Corporation", "ACME HEATING & AIR", "1 Main", "FRESNO", "CA", "93706", "Fresno", "(559) 1", "10/02/2015", "", "C20", " CLEAR"],
                             ["5", "Corporation", "OLD LAPSED CO", "1 Main", "FRESNO", "CA", "93706", "Fresno", "", "10/02/1990", "", "C20", " EXPIRED"]])
        got = cslb.firms(p)
        self.assertEqual([(f.name, f.founded, f.age_source, f.age_kind) for f in got],
                         [("ACME HEATING & AIR", "2015-10-02", "CSLB licence 1007876 issued 2015-10-02", "licence")])

    def test_a_licence_gets_the_size_of_the_same_name_under_a_trade_code(self):
        out = records.join_licences([sized("Acme Heating & Air Inc", 80, code="238220", city="Elsewhere")],
                                    [[lic("ACME HEATING & AIR", city="Fresno", founded="2015-10-02", number="77")]])
        self.assertEqual([(f.staff, f.licence, f.founded, f.source) for f in out], [(80, "77", "2015-10-02", "osha300a+cslb")])

    def test_the_same_name_under_a_non_trade_code_needs_the_same_city(self):
        l = [[lic("Smith Plumbing", city="Fresno")]]
        self.assertEqual(records.join_licences([sized("Smith Plumbing Inc", 90, code="621210", city="Reno")], l), [])
        self.assertEqual(len(records.join_licences([sized("Smith Plumbing Inc", 90, code="621210", city="fresno")], l)), 1)

    def test_a_name_that_agrees_only_without_its_trade_words_needs_the_same_city(self):
        """'American Air Conditioning' must not take the staff of 'American Incorporated' in another town."""
        l = [[lic("AMERICAN AIR CONDITIONING COMPANY", city="Pinole")]]
        self.assertEqual(records.join_licences([sized("American Incorporated", 636, city="Visalia")], l), [])
        got = records.join_licences([sized("American Incorporated", 636, city="Pinole")], l)
        self.assertEqual([f.staff for f in got], [636])

    def test_unsized_and_ambiguous_licences_are_counted_and_dropped(self):
        stats = {}
        out = records.join_licences([sized("Twin Heating", 50, city="A", ein="1"), sized("Twin Heating", 60, city="B", ein="2")],
                                    [[lic("Twin Heating", city="A"), lic("Nobody Air", city="A"), lic("Twin Heating Llc", city="C")]], stats=stats)
        self.assertEqual([f.staff for f in out], [50])        # the licence in city A settles which of two same-name businesses it is
        self.assertEqual(stats["cslb"], {"firms": 3, "sized": 1, "unsized": 1, "ambiguous": 1})   # city C fits neither: dropped

    def test_several_licences_for_one_business_use_the_one_in_its_city_else_the_youngest(self):
        s = sized("Roe Heating", 70, city="Fresno")
        out = records.join_licences([s], [[lic("Roe Heating", city="Visalia", founded="2001-01-01", number="1"),
                                           lic("Roe Heating", city="Fresno", founded="2010-01-01", number="2")]])
        self.assertEqual((out[0].licence, out[0].founded), ("2", "2010-01-01"))
        out = records.join_licences([sized("Roe Heating", 70, city="Elsewhere")], [[lic("Roe Heating", founded="2001-01-01", number="1"),
                                                                                    lic("Roe Heating", founded="2012-06-01", number="2")]])
        self.assertEqual(out[0].founded, "2012-06-01")

    def test_the_licence_holder_replaces_the_plan_signer_as_the_contact(self):
        s = sized("Roe Heating", 70, state="TX"); s.contact, s.contact_role = "Hr Person", "signed the plan return"
        out = records.join_licences([s], [[lic("Roe Heating", state="TX", source="tdlr", contact="Jane Roe", role="licence holder")]])
        self.assertEqual((out[0].contact, out[0].contact_role), ("Jane Roe", "licence holder"))

    def test_texas_entity_age_fills_only_a_firm_with_no_licence_date_and_one_clear_answer(self):
        a, b, c, d = (Firm("Alpha Air Inc", "", state="TX"), Firm("Beta Air", "", state="TX"), Firm("Gamma Air", "", state="TX", licence_name="GAMMA AIR HEATING"),
                      Firm("Delta Air", "", state="TX", founded="2015-01-01", age_source="x"))
        ch = [("ALPHA AIR, INC.", "Austin", "1990-05-01"), ("BETA AIR LLC", "Austin", "2000-01-01"), ("BETA AIR LLC", "Waco", "2020-01-01"),
              ("GAMMA AIR COMPANY", "Austin", "1980-01-01")]
        stats = {}
        records.add_entity_ages([a, b, c, d], ch, stats)
        self.assertEqual((a.founded, b.founded, c.founded, d.founded), ("1990-05-01", "", "", "2015-01-01"))
        self.assertIn("Comptroller", a.age_source)
        self.assertEqual((a.age_kind, d.age_kind, stats["age_from_entity"]), ("entity", "", 1))

    def test_the_entity_name_must_be_exactly_the_licensed_businesss_not_a_longer_or_shorter_one(self):
        """The date is the licence's business name, matched exactly (legal endings aside): a charter for 'Alpha Air Heating Inc' is not
        'Alpha Air', and a firm whose filed name differs from its licence name is matched on the licence name."""
        a = Firm("Alpha Air Inc", "", state="TX")
        b = Firm("Delta Holdings", "", state="TX", licence_name="DELTA AIR LLC")
        c = Firm("Omega Air", "", state="TX")
        records.add_entity_ages([a, b, c], [("ALPHA AIR HEATING INC", "Austin", "1980-01-01"), ("DELTA AIR, L.L.C.", "Austin", "1995-02-03"),
                                            ("DELTA HOLDINGS INC", "Austin", "1970-01-01"), ("OMEGA", "Austin", "1960-01-01")])
        self.assertEqual((a.founded, b.founded, c.founded), ("", "1995-02-03", ""))

    def test_only_texas_firms_take_an_entity_date(self):
        ca = Firm("Alpha Air Inc", "", state="CA")
        records.add_entity_ages([ca], [("ALPHA AIR INC", "Austin", "1990-05-01")])
        self.assertEqual(ca.founded, "")

    def test_a_joined_firm_remembers_the_licence_name(self):
        out = records.join_licences([sized("Cool Air Mechanical Inc", 80, state="TX", code="238220")],
                                    [[lic("COOL AIR MECHANICAL, INC.", state="TX", source="tdlr")]])
        self.assertEqual(out[0].licence_name, "COOL AIR MECHANICAL, INC.")

    def test_entity_charters_read_only_texas_entities_with_a_date(self):
        p = os.path.join(tempfile.mkdtemp(), "e.csv")
        write(p, ENTITY_HEAD, [["1", "ALPHA AIR INC ", "AUSTIN ", "TX ", "1990-05-01T00:00:00.000", "238220 "],
                               ["2", "ALPHA AIR INC", "BOSTON", "MA", "1980-05-01T00:00:00.000", "238220"],
                               ["3", "NO DATE INC", "AUSTIN", "TX", "", "238220"]])
        self.assertEqual(txentity.charters(p), [("ALPHA AIR INC", "Austin", "1990-05-01")])


class BuildLicenceFirst(unittest.TestCase):
    def setUp(self):
        self.data, self.lic = tempfile.mkdtemp(), tempfile.mkdtemp()
        write(form5500.path(self.data, "2024"), F5500_HEAD, [
            ["1", "2", "COOL AIR MECHANICAL, INC.", "111111111", "TX", "", "HOUSTON", "", "", "", "", "238220", "120", "HR PERSON"],
            ["2", "2", "TINY AIR LLC", "222222222", "TX", "", "AUSTIN", "", "", "", "", "238220", "10", ""]])
        write(os.path.join(self.data, "osha300a", "o.csv"), OSHA_HEAD, [
            ["Frost Heating", "Shop", "", "1 Elm", "Fresno", "CA", "93706", "238220", "45", "2024"]])
        write(os.path.join(self.lic, "cslb", "c-20_by_county.csv"), CSLB_HEAD, [
            ["1007876", "Corporation", "FROST HEATING", "1 Elm", "FRESNO", "CA", "93706", "Fresno", "", "10/02/2015", "", "C20", " CLEAR"],
            ["9", "Corporation", "UNSIZED AIR", "1 Elm", "FRESNO", "CA", "93706", "Fresno", "", "10/02/2005", "", "C20", " CLEAR"]])
        write(os.path.join(self.lic, "tdlr", "ltairref.csv"), TDLR_HEAD, [
            ["A/C Contractor", "55", "05/12/2027", "HARRIS", "COOL, JOHN", "COOL AIR MECHANICAL INC", "HARRIS", "HOUSTON, TX 77001", "", "", "AC", ""],
            ["A/C Contractor", "56", "05/12/2027", "TRAVIS", "TINY, TIM", "TINY AIR LLC", "TRAVIS", "AUSTIN, TX 78701", "", "", "AC", ""]])
        write(os.path.join(self.lic, "txentity", "tx_entities.csv"), ENTITY_HEAD, [
            ["1", "COOL AIR MECHANICAL INC", "HOUSTON", "TX", "1998-03-04T00:00:00.000", "238220"]])

    def build(self, **kw):
        args = dict(data_dir=self.data, states=["TX", "CA"], naics=[], min_staff=30, years=["2024"], osha_year="2024",
                    licences=["cslb", "tdlr"], licence_first=True, licence_dir=self.lic, entity_age=True)
        args.update(kw)
        stats = args.setdefault("stats", {})
        return records.build(**args), stats

    def test_the_funnel_and_the_firms(self):
        firms, st = self.build()
        by = {f.name: f for f in firms}
        self.assertEqual(sorted(by), ["Cool Air Mechanical", "Frost Heating"])
        cool, frost = by["Cool Air Mechanical"], by["Frost Heating"]
        self.assertEqual((cool.staff, cool.contact, cool.contact_role, cool.founded), (120, "John Cool", "licence holder", "1998-03-04"))
        self.assertIn("Comptroller", cool.age_source)
        self.assertEqual((frost.staff, frost.founded, frost.licence), (45, "2015-10-02", "1007876"))
        self.assertEqual(st["cslb"], {"firms": 2, "sized": 1, "unsized": 1, "ambiguous": 0})
        self.assertEqual((st["sized_total"], st["under_min_staff"], st["firms"], st["with_founded"], st["age_from_entity"], st["age_from_licence"]),
                         (3, 1, 2, 2, 1, 1))

    def test_states_limit_the_licences_and_a_missing_list_is_an_error_not_an_empty_result(self):
        firms, _ = self.build(states=["CA"])
        self.assertEqual([f.name for f in firms], ["Frost Heating"])
        os.remove(os.path.join(self.lic, "tdlr", "ltairref.csv"))
        with self.assertRaises(OSError):
            self.build()

    def test_no_licence_lists_or_no_size_source_is_refused(self):
        with self.assertRaisesRegex(ValueError, "needs licences"):
            self.build(licences=[])
        with self.assertRaisesRegex(ValueError, "size record"):
            self.build(years=[], osha_year="")

    def test_a_cslb_personnel_file_names_the_california_owner(self):
        write(os.path.join(self.lic, "cslb", "personnel.csv"),
              ["LIC-NO", "LastUpdated", "REC-TP", "SEQ-NO", "Name-TP", "Name", "EMP-Titl-CDE", "CL-CDE", "CL-CDE-STAT", "ASSN-DT", "DIS-ASSN-DT"],
              [["1007876", "", "Class/Title", "1", "Principal", "FROST                            JACK           A", "Officer| President", "", "", "01/01/2015", " |"],
               ["1007900", "", "Class/Title", "1", "Principal", "LAST                             ONE", "Officer", "", "", "01/01/2015", ""],
               ["1007901", "", "Class/Title", "1", "Principal", "LAST                             TWO", "Officer", "", "", "01/01/2015", ""]])
        firms, _ = self.build(states=["CA"])
        self.assertEqual((firms[0].contact, firms[0].contact_role), ("Jack A Frost", "President"))

    def test_check_profile_refuses_a_licence_first_run_that_could_keep_an_unsized_firm(self):
        base = {"name": "t", "firms_source": "records", "states": ["TX"], "people_service": ["licence_holder"],
                "caps": {"searxng": 5, "teampage": 5}, "records": {"data_dir": "/x", "licence_first": True, "licences": ["tdlr"], "min_staff": 30}}
        pipeline.check_profile(base, env_check=False)
        for change, msg in [({"licences": []}, "needs records.licences"), ({"min_staff": 0}, "needs records.min_staff"),
                            ({"keep_unsized": True}, "keep_unsized cannot be on")]:
            p = json.loads(json.dumps(base)); p["records"].update(change)
            with self.assertRaisesRegex(pipeline.ProfileError, msg):
                pipeline.check_profile(p, env_check=False)


class Cache(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.calls = []

        def make(name, fail=False):
            def dl(data_dir):
                self.calls.append(name)
                if fail:
                    raise OSError("server cut the file")
                path = os.path.join(data_dir, name, "f.csv")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as fh:
                    fh.write("new\n")
                return path
            return (f"{name}/f.csv", dl)
        self.reg = {"a": make("a"), "b": make("b", fail=True)}

    def put(self, name, age_days):
        p = os.path.join(self.d, name, "f.csv")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as fh:
            fh.write("old\n")
        t = time.time() - age_days * 86400
        os.utime(p, (t, t))
        return p

    def test_a_file_under_a_week_old_is_not_downloaded_again(self):
        self.put("a", 6)
        r = cache.refresh(self.d, ["a"], registry=self.reg)
        self.assertEqual((r["a"]["status"], self.calls), ("fresh", []))

    def test_an_older_or_missing_file_is_downloaded_and_force_overrides(self):
        self.put("a", 8)
        self.assertEqual(cache.refresh(self.d, ["a"], registry=self.reg)["a"]["status"], "downloaded")
        self.assertEqual(cache.refresh(self.d, ["a"], registry=self.reg)["a"]["status"], "fresh")
        self.assertEqual(cache.refresh(self.d, ["a"], force=True, registry=self.reg)["a"]["status"], "downloaded")
        self.assertEqual(self.calls, ["a", "a"])

    def test_a_failed_download_keeps_the_old_file_and_is_not_retried_for_a_day(self):
        old = self.put("b", 9)
        r = cache.refresh(self.d, ["b", "a"], registry=self.reg)
        with open(old) as fh:
            kept = fh.read()
        self.assertEqual((r["b"]["status"], r["b"]["have_file"], kept, r["a"]["status"]), ("failed", True, "old\n", "downloaded"))
        self.assertIn("server cut", r["b"]["error"])
        self.assertEqual(cache.refresh(self.d, ["b"], registry=self.reg)["b"]["status"], "failed-recently")
        self.assertEqual(self.calls.count("b"), 1)
        later = cache.refresh(self.d, ["b"], registry=self.reg, now=time.time() + 2 * 86400)
        self.assertEqual(later["b"]["status"], "failed")
        self.assertEqual(self.calls.count("b"), 2)

    def test_usable_means_every_file_exists_and_none_is_more_than_five_weeks_old(self):
        self.put("a", 40)
        r = cache.refresh(self.d, ["a", "b"], registry=self.reg)       # a is refreshed, b has no file and fails
        self.assertFalse(cache.usable(r))
        self.assertTrue(cache.usable({"x": {"have_file": True, "age_days": 20}}))
        self.assertFalse(cache.usable({"x": {"have_file": True, "age_days": 40}}))

    def test_an_unknown_source_is_an_error(self):
        with self.assertRaises(ValueError):
            cache.refresh(self.d, ["nope"], registry=self.reg)

    def test_the_real_registry_covers_the_licence_files_the_build_reads(self):
        self.assertEqual({k: v[0] for k, v in cache.REGISTRY.items()},
                         {"cslb": "cslb/c-20_by_county.csv", "cslb-personnel": "cslb/personnel.csv", "tdlr": "tdlr/ltairref.csv",
                          "txentity": "txentity/tx_entities.csv", "orccb": "orccb/or_ccb_hvac.csv",
                          "fldbpr": "fldbpr/CONSTRUCTIONLICENSE_1.csv", "iaccr": "iaccr/ia_contractors.csv",
                          "ctlicence": "ctlicence/ct_hvac_contractors.csv", "vadpor": "vadpor/va_hvac_contractors.txt",
                          "overture": "overture/manifest.json"})
        for name, (rel, _) in records.LICENCES.items():       # the build reads the very file the refresh keeps
            self.assertEqual(rel("C-20"), cache.REGISTRY[name][0], name)


PAGE = ('<html><body><a href="/team">Our team</a></body></html>')
TEAM = "<p>Jane Roe, President</p><p>Tim Poe, Technician</p>"


class FakeHttp:
    def __init__(self, profile=True, team=True, robots=""):
        self.profile, self.team, self.robots, self.urls = profile, team, robots, []

    def request(self, method, url, headers=None, body=None, form=False, timeout=60):
        self.urls.append(url)
        if url.endswith("/robots.txt"):
            return {"_text": self.robots}
        if "/search?" in url:
            if not self.profile:
                return {"results": [{"url": "https://www.linkedin.com/in/jane-roe", "title": "Jane Roe - Technician at Other Co | LinkedIn"}]}
            return {"results": [{"url": "https://www.linkedin.com/in/jane-roe", "title": "Jane Roe - President - Roe Heating | LinkedIn",
                                 "content": "President at Roe Heating"}]}
        if url == "https://roe.test":
            return {"_text": PAGE}
        if url == "https://roe.test/team" and self.team:
            return {"_text": TEAM}
        raise HTTPError(404, "", url)


@mock.patch.dict(os.environ, {"SEARXNG_URL": "http://127.0.0.1:8888/"})
class LicenceHolder(unittest.TestCase):
    def test_registered_with_the_flags_the_pipeline_reads(self):
        m = ALL["licence_holder"]
        self.assertTrue(m.NEEDS_DOMAIN and m.NEEDS_CONTACT and m.OWN_CAP_NOT_NEEDED)
        self.assertEqual(m.ALSO_SPENDS, ("searxng", "teampage"))

    def test_the_holders_own_profile_confirms_the_title(self):
        out = licence_holder.people("Roe Heating", http=FakeHttp(), domain="roe.test", contact="Jane Ann Roe", contact_role="licence holder")
        self.assertEqual(len(out), 1)
        p = out[0]
        self.assertEqual((p.name, p.title, p.source, p.extra["owner_source"]), ("Jane Ann Roe", "President", "licence_holder", "licence record + LinkedIn profile"))
        self.assertTrue(p.linkedin.endswith("/in/jane-roe"))
        self.assertTrue(p.evidence.startswith("Jane Ann Roe - President - Roe Heating"))

    def test_a_record_name_alone_is_never_a_lead(self):
        """No profile that confirms a top title and no team page naming them: the licence record cannot make an owner."""
        h = FakeHttp(profile=False, team=False)
        self.assertEqual(licence_holder.people("Roe Heating", http=h, domain="roe.test", contact="Jane Roe", contact_role="licence holder"), [])
        self.assertEqual(licence_holder.people("Roe Heating", http=FakeHttp(profile=False), domain="", contact="Jane Roe"), [])

    def test_the_team_page_is_the_second_source_when_no_profile_confirms(self):
        out = licence_holder.people("Roe Heating", http=FakeHttp(profile=False), domain="roe.test", contact="Jane A. Roe", contact_role="CEO/President")
        self.assertEqual([(p.name, p.title, p.linkedin, p.extra["owner_source"]) for p in out],
                         [("Jane A. Roe", "President", "", "licence record + team page")])
        self.assertIn("team page https://roe.test/team", out[0].evidence)

    def test_a_team_page_that_lists_someone_else_with_the_title_does_not_confirm(self):
        h = FakeHttp(profile=False)
        self.assertEqual(licence_holder.people("Roe Heating", http=h, domain="roe.test", contact="Sam Roe", contact_role="licence holder"), [])

    def test_a_plan_signer_or_a_company_name_is_not_a_licence_holder(self):
        for who, role in [("Jane Roe", "signed the plan return"), ("Roe Heating Inc", "licence holder"), ("Jane", "licence holder"), ("", "")]:
            h = FakeHttp()
            self.assertEqual(licence_holder.people("Roe Heating", http=h, domain="roe.test", contact=who, contact_role=role), [], who)
            self.assertEqual(h.urls, [], who)                     # nothing was searched or read

    def test_lookups_are_charged_to_the_searxng_and_teampage_caps(self):
        b = Budget({"searxng": 1, "teampage": 10}, strict=True)
        licence_holder.people("Roe Heating", http=FakeHttp(profile=False), budget=b, domain="roe.test", contact="Jane Roe")
        self.assertEqual((b.used["searxng"], b.used["teampage"]), (1, 3))
        with self.assertRaises(CapReached):
            licence_holder.people("Roe Heating", http=FakeHttp(), budget=Budget({"searxng": 0, "teampage": 1}, strict=True), domain="roe.test", contact="Jane Roe")

    def test_same_person_ignores_middle_names_and_suffixes(self):
        self.assertTrue(licence_holder.same_person("Jane Ann Roe", "Jane Roe"))
        self.assertTrue(licence_holder.same_person("Jerry L Jr Garrett", "Jerry Garrett"))
        self.assertFalse(licence_holder.same_person("Jane Roe", "Sam Roe"))
        self.assertFalse(licence_holder.same_person("Roe", "Jane Roe"))


def fake_service(name, caps, **fns):
    return types.SimpleNamespace(NAME=name, CAPABILITIES=caps, **fns)


@mock.patch.dict(os.environ, {"LEADFORGE_ENGINE": "basic"})
class PipelineWithLicences(unittest.TestCase):
    def test_a_licence_first_run_hands_the_record_contact_to_the_people_service_and_writes_the_age_and_owner_columns(self):
        d = tempfile.mkdtemp()
        data, licd = os.path.join(d, "data"), os.path.join(d, "lic")
        write(form5500.path(data, "2024"), F5500_HEAD, [
            ["1", "2", "ROE HEATING INC", "111111111", "TX", "", "HOUSTON", "", "", "", "", "238220", "120", ""]])
        write(os.path.join(licd, "tdlr", "ltairref.csv"), TDLR_HEAD, [
            ["A/C Contractor", "55", "05/12/2027", "HARRIS", "ROE, JANE ANN", "ROE HEATING INC", "HARRIS", "HOUSTON, TX 77001", "", "", "AC", ""]])
        seen = {}

        def people(firm_name, titles=None, http=None, budget=None, domain="", contact="", contact_role=""):
            seen.update(firm=firm_name, domain=domain, contact=contact, role=contact_role)
            return [Person(name=contact, firm=firm_name, title="President", linkedin="https://www.linkedin.com/in/jr",
                           evidence=f"{contact} - President - {firm_name}", extra={"owner_source": "licence record + LinkedIn profile"})]
        svc = fake_service("fakeholder", ("people",), people=people, NEEDS_DOMAIN=True, NEEDS_CONTACT=True, usable_contact=lambda *a: True)
        web = fake_service("fakeweb", ("website",), website=lambda n, c="", s="", http=None, budget=None: (budget.spend("fakeweb", 1, n) or ("roe.test", 2)))
        with mock.patch.dict(ALL, {"fakeholder": svc, "fakeweb": web}):
            prof = {"name": "t", "states": ["TX"], "firms_source": "records", "website_service": "fakeweb", "people_service": ["fakeholder"],
                    "records": {"data_dir": data, "licence_dir": licd, "licence_first": True, "licences": ["tdlr"], "min_staff": 30,
                               "osha_year": "", "years": ["2024"]},
                    "max_firms": 5, "per_firm": 1, "caps": {"fakeweb": 5, "fakeholder": 5}}
            rep = pipeline.run(prof, os.path.join(d, "run"), log=lambda *_: None, env_check=False)
        self.assertEqual(seen, {"firm": "Roe Heating", "domain": "roe.test", "contact": "Jane Ann Roe", "role": "licence holder"})
        with open(os.path.join(d, "run", "candidates.csv"), newline="") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual([(r["owner_source"], r["licence"], r["founded"]) for r in rows], [("licence record + LinkedIn profile", "55", "")])
        self.assertEqual(rep["records_funnel"]["owners_confirmed"], 1)
        self.assertEqual(rep["records_funnel"]["tdlr"]["sized"], 1)


if __name__ == "__main__":
    unittest.main()
