"""The state licence lists added on 19 Dec 2026 (Oregon, Florida, Iowa, Connecticut, Virginia): what each reader keeps, who it names,
which dates count as the firm's age, and the hand-saved Florida file. Made-up rows only. No network."""
import csv
import os
import tempfile
import time
import unittest

from leadforge import records
from leadforge.records import cache, ctlicence, fldbpr, iaccr, orccb, vadpor

OR_HEAD = ["license_number", "license_type", "county_name", "orig_regis_date", "full_name", "address", "city", "state", "zip_code",
           "phone_number", "rmi_name", "endorsement_text"]
VA_HEAD = ["BOARD", "OCCUPATION", "CERTIFICATE #", "INDIVIDUAL NAME", "BUSINESS NAME", "FIRST LINE ADDRESS", "SECOND LINE ADDRESS",
           "P O BOX #", "CITY", "STATE", "FIVE DIGIT ZIP CODE", "ZIP CODE EXTENSION", "PROVINCE", "COUNTRY", "POSTAL CODE",
           "EXPIRATION DATE", "CERTIFICATION DATE", "LICENSE RANK", "LICENSE SPECIALTY", "EMAILADDRESS"]


def write(path, head, rows, delimiter=","):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=delimiter)
        if head:
            w.writerow(head)
        w.writerows(rows)
    return path


def fl_row(occ, licensee, dba, primary="C", secondary="A", state="FL"):
    return ["06", occ, licensee, dba, "B", "1 Main St", "", "", "SAMPLETOWN", state, "33000", "39", "0001", primary, secondary,
            "01/01/1990", "01/01/2020", "08/31/2028", "", "", occ + "0001", ""]


class Readers(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def test_oregon_names_the_responsible_managing_individual_and_dates_the_licence(self):
        p = write(f"{self.d}/or.csv", OR_HEAD, [
            ["100", "CSC2", "Lane", "09/29/1994", "SAMPLE HEATING & AIR INC", "1 Main", "EUGENE", "OR", "97401", "5410000000",
             "JANE Q ROE", "Commercial Specialty Contractor Level 2"],
            ["101", "RSC", "Lane", "01/02/2010", "JOHN DOE MECHANICAL", "2 Main", "SALEM", "OR", "97301", "", "JOHN DOE MECHANICAL", ""],
            ["100", "CSC2", "Lane", "09/29/1994", "SAMPLE HEATING & AIR INC", "1 Main", "EUGENE", "OR", "97401", "", "JANE Q ROE", ""]])
        got = orccb.firms(p)
        self.assertEqual([(f.name, f.state, f.contact, f.contact_role, f.founded, f.age_kind) for f in got],
                         [("SAMPLE HEATING & AIR INC", "OR", "Jane Q Roe", "responsible managing individual", "1994-09-29", "licence"),
                          ("JOHN DOE MECHANICAL", "OR", "", "", "2010-01-02", "licence")])   # an RMI that is the firm's own name is no person

    def test_oregon_download_asks_only_for_hvac_names(self):
        for w in ("HEATING", "AIR CONDITION", "HVAC", "MECHANICAL", "REFRIGERAT"):
            self.assertIn(w, orccb.WHERE)

    def test_florida_keeps_current_active_air_and_mechanical_licences_that_qualify_a_business(self):
        p = write(f"{self.d}/fl.csv", None, [
            fl_row("CAC", "ROE, JANE ANN", "SAMPLE AIR INC."), fl_row("CMC", "DOE, JOHN JR", "SAMPLE MECHANICAL LLC"),
            fl_row("CBC", "POE, TIM", "SAMPLE BUILDERS"), fl_row("CAC", "LOE, AL", ""),             # wrong class / no business
            fl_row("CAC", "MOE, BO", "LAPSED AIR", secondary="I"), fl_row("CAC", "ROE, JANE ANN", "SAMPLE AIR INC.")])
        got = fldbpr.firms(p)
        self.assertEqual([(f.name, f.contact, f.contact_role, f.code, f.licence, f.founded) for f in got],
                         [("SAMPLE AIR INC.", "Jane Ann Roe", "licence qualifier", "CAC", "CAC0001", ""),
                          ("SAMPLE MECHANICAL LLC", "John Doe Jr", "licence qualifier", "CMC", "CMC0001", "")])

    def test_florida_rows_without_the_alternate_number_use_the_class_and_number(self):
        row = fl_row("CAC", "ROE, JANE", "SAMPLE AIR")[:20]               # the layout's last column missing
        p = write(f"{self.d}/fl2.csv", None, [row])
        self.assertEqual([f.licence for f in fldbpr.firms(p)], ["CAC0001"])

    def test_iowa_keeps_heating_and_air_registrations_with_the_registrant(self):
        head = ["registration_number", "first_name", "last_name", "business_name", "address_1", "address_2", "city", "state", "zip_code",
                "county", "issue_date", "expire_date", "primary_activity"]
        p = write(f"{self.d}/ia.csv", head, [
            ["C1", "JANE", "ROE", "SAMPLE PLUMBING & HEATING", "1 Main", "", "AMES", "IA", "50010", "STORY", "2025-01-01", "2027-01-01",
             "Plumbing/Heating & A/C Contractors"],
            ["C2", "JOHN", "DOE", "SAMPLE ROOFING", "1 Main", "", "AMES", "IA", "50010", "STORY", "2025-01-01", "2027-01-01", "Roofing Contractors"]])
        got = iaccr.firms(p)
        self.assertEqual([(f.name, f.contact, f.contact_role, f.founded) for f in got],
                         [("SAMPLE PLUMBING & HEATING", "Jane Roe", "contractor registrant", "")])   # a renewal date is no age

    def test_connecticut_keeps_only_licences_that_name_a_business_and_prefers_the_trading_name(self):
        head = ["credentialid", "name", "type", "businessname", "dba", "fullcredentialcode", "credential", "active", "issuedate", "address",
                "city", "state", "zip"]
        p = write(f"{self.d}/ct.csv", head, [
            ["1", "JANE A ROE", "INDIVIDUAL", "ROE PLUMBING", "ROE PLUMBING & HEATING", "HTG.1-S1", "HEATING, PIPING & COOLING UNLIMITED CONTRACTOR",
             "1", "1990-01-01T00:00:00.000", "1 Main", "Hartford", "CT", "06101"],
            ["2", "JOHN DOE", "INDIVIDUAL", "", "", "HTG.2-S1", "HEATING, PIPING & COOLING UNLIMITED CONTRACTOR", "1", "", "", "", "CT", ""]])
        got = ctlicence.firms(p)
        self.assertEqual([(f.name, f.contact, f.contact_role, f.founded) for f in got],
                         [("ROE PLUMBING & HEATING", "Jane A Roe", "licence holder", "")])

    def test_virginia_firms_have_no_person_but_a_licence_date(self):
        p = write(f"{self.d}/va.txt", VA_HEAD, [
            ["27", "01", "000123", "", "SAMPLE HEATING CO", "1 Main", "", "", "RICHMOND", "VA", "23220", "0000", "", "", "", "08/31/2027",
             "04/26/1990", "A", "HVA PLB", "office@example.com"]], delimiter="\t")
        got = vadpor.firms(p)
        self.assertEqual([(f.name, f.state, f.contact, f.founded, f.age_kind, f.code) for f in got],
                         [("SAMPLE HEATING CO", "VA", "", "1990-04-26", "licence", "Class A")])

    def test_virginia_firm_email_gives_the_site_only_when_the_domain_carries_the_firms_name(self):
        rows = [["27", "01", str(100 + i), "", biz, "1 Main", "", "", "RICHMOND", "VA", "23220", "0000", "", "", "", "08/31/2027",
                 "04/26/1990", "A", "HVA", mail] for i, (biz, mail) in enumerate([
                     ("SAMPLE HEATING & COOLING LLC", "Office@SampleHeatingCooling.com"),
                     ("SAMPLE HEATING & COOLING LLC", "jroe@gmail.com"),            # same firm twice: the first licence counts
                     ("OTHER AIR INC", "jroe@gmail.com"),                         # free mail: no site
                     ("NORTHWIND MECHANICAL INC", "j.roe@parentgroup.com"),       # a parent or another firm's domain: no site
                     ("PEAK HEATING INC", "info@peak.com"),                       # 'heating' is missing from the domain: no site
                     ("QUILL AIR INC", ""),
                     ("ROE HVAC INC", "not-an-email")])]
        got = {f.licence: f.domain for f in vadpor.firms(write(f"{self.d}/va.txt", VA_HEAD, rows, delimiter="\t"))}
        self.assertEqual(got, {"100": "sampleheatingcooling.com", "101": "", "102": "", "103": "", "104": "", "105": "", "106": ""})

    def test_site_from_email_uses_the_registrable_domain(self):
        from leadforge.records import _files
        self.assertEqual(_files.site_from_email("Sample Mechanical Inc", "jane@mail.samplemechanical.com"), "samplemechanical.com")
        self.assertEqual(_files.site_from_email("Sample Mechanical Inc", "jane@samplemechanical.co.uk"), "")
        self.assertEqual(_files.site_from_email("Sample Mechanical Inc", "a@b@samplemechanical.com"), "")


class HandSavedFlorida(unittest.TestCase):
    def test_a_missing_florida_file_gives_no_firms_and_is_noted_but_never_fails(self):
        d, stats = tempfile.mkdtemp(), {}
        self.assertEqual(records.licence_firms("fldbpr", d, stats=stats), [])
        self.assertIn("missing", stats["fldbpr"])

    def test_any_other_missing_licence_file_is_still_an_error(self):
        with self.assertRaises(OSError):
            records.licence_firms("orccb", tempfile.mkdtemp())

    def test_an_unknown_licence_list_is_an_error(self):
        with self.assertRaises(ValueError):
            records.licence_firms("nope", tempfile.mkdtemp())

    def test_refresh_never_downloads_it_and_usable_ignores_it(self):
        d = tempfile.mkdtemp()
        calls = []
        reg = {"fldbpr": (fldbpr.FILE, None), "x": ("x/x.csv", lambda dd: calls.append(1) or write(f"{dd}/x/x.csv", ["a"], [["1"]]))}
        res = cache.refresh(d, ["fldbpr", "x"], registry=reg)
        self.assertEqual((res["fldbpr"]["status"], res["fldbpr"]["manual"], res["x"]["status"]), ("manual-missing", True, "downloaded"))
        self.assertTrue(cache.usable(res))
        write(f"{d}/{fldbpr.FILE}", None, [fl_row("CAC", "ROE, JANE", "SAMPLE AIR")])
        old = time.time() - 90 * 86400
        os.utime(f"{d}/{fldbpr.FILE}", (old, old))
        res = cache.refresh(d, ["fldbpr", "x"], registry=reg)
        self.assertEqual((res["fldbpr"]["status"], round(res["fldbpr"]["age_days"])), ("manual", 90))
        self.assertTrue(cache.usable(res))                       # an old hand-saved file is reported, never blocks the run


class Downloads(unittest.TestCase):
    """A download that fails its checks never replaces the file in use (so it can never look fresh) and leaves nothing behind."""

    def setUp(self):
        self.d = tempfile.mkdtemp()

    def test_a_socrata_list_with_no_rows_keeps_the_old_file(self):
        from unittest import mock
        dest = write(f"{self.d}/orccb/or_ccb_hvac.csv", OR_HEAD, [["1"] + [""] * 11])
        before = open(dest).read()

        def fetch(url, path, **k):
            write(path, OR_HEAD, [])
        with mock.patch("leadforge.records._files.fetch", fetch):
            with self.assertRaises(Exception):
                orccb.download(self.d)
        self.assertEqual(open(dest).read(), before)
        self.assertEqual(sorted(os.listdir(f"{self.d}/orccb")), ["or_ccb_hvac.csv"])

    def test_virginia_with_no_hvac_firms_keeps_the_old_file_and_leaves_no_raw_files(self):
        from unittest import mock
        dest = write(f"{self.d}/vadpor/va_hvac_contractors.txt", VA_HEAD, [["old"] * 20], delimiter="\t")
        before = open(dest).read()

        def fetch(url, path, **k):
            write(path, VA_HEAD, [["27", "01", "1", "", "SAMPLE ROOFING", "", "", "", "", "VA", "", "", "", "", "", "", "", "A", "RBC", ""]],
                  delimiter="\t")
        with mock.patch("leadforge.records._files.fetch", fetch):
            with self.assertRaises(Exception):
                vadpor.download(self.d)
        self.assertEqual(open(dest).read(), before)
        self.assertEqual(sorted(os.listdir(f"{self.d}/vadpor")), ["va_hvac_contractors.txt"])


class LicenceFirst(unittest.TestCase):
    def test_a_state_list_joins_a_sized_record_and_carries_its_person_to_the_lead(self):
        sized = [records.Firm(name="Sample Heating & Air Inc", domain="", state="OR", city="Eugene", staff=60, code="238220", source="osha300a")]
        lic = [records.Firm(name="SAMPLE HEATING & AIR INC", domain="", state="OR", city="Eugene", source="orccb", licence="100",
                            contact="Jane Q Roe", contact_role="responsible managing individual", founded="1994-09-29", age_kind="licence")]
        stats = {}
        out = records.join_licences(sized, [lic], stats=stats)
        self.assertEqual([(f.staff, f.contact, f.contact_role, f.founded, f.source) for f in out],
                         [(60, "Jane Q Roe", "responsible managing individual", "1994-09-29", "osha300a+orccb")])
        self.assertEqual(stats["orccb"]["sized"], 1)


if __name__ == "__main__":
    unittest.main()
