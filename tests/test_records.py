import csv
import io
import json
import os
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from leadforge import cli, records
from leadforge.budget import Budget, CapReached
from leadforge.models import Firm
from leadforge.providers import ALL, searxng
from leadforge.records import _files, cslb, form5500, osha300a, tdlr

F5500_HEAD = ["ACK_ID", "TYPE_PLAN_ENTITY_CD", "SPONSOR_DFE_NAME", "SPONS_DFE_EIN", "SPONS_DFE_LOC_US_STATE", "SPONS_DFE_MAIL_US_STATE",
              "SPONS_DFE_LOC_US_CITY", "SPONS_DFE_MAIL_US_CITY", "SPONS_DFE_LOC_US_ADDRESS1", "SPONS_DFE_LOC_US_ZIP", "SPONS_DFE_PHONE_NUM",
              "BUSINESS_CODE", "TOT_ACTIVE_PARTCP_CNT", "SPONS_SIGNED_NAME"]
OSHA_HEAD = ["company_name", "establishment_name", "ein", "street_address", "city", "state", "zip_code", "naics_code",
             "annual_average_employees", "year_filing_for"]


def write(path, head, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="latin-1") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        w.writerows(rows)


def tiny_xlsx(rows):
    """An .xlsx with shared strings and one inline string, as CSLB serves it."""
    ss, cells = [], []
    for i, row in enumerate(rows, 1):
        xs = []
        for j, v in enumerate(row):
            ref = chr(65 + j) + str(i)
            if j == 1 and i > 1:
                xs.append(f'<c r="{ref}" t="inlineStr"><is><t>{v}</t></is></c>')
            else:
                ss.append(v)
                xs.append(f'<c r="{ref}" t="s"><v>{len(ss) - 1}</v></c>')
        cells.append(f'<row r="{i}">{"".join(xs)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/sharedStrings.xml", f"<sst {ns}>" + "".join(f"<si><t>{s}</t></si>" for s in ss) + "</sst>")
        z.writestr("xl/worksheets/sheet.xml", f"<worksheet {ns}><sheetData>{''.join(cells)}</sheetData></worksheet>")
    return buf.getvalue()


class Records(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        write(form5500.path(self.dir, "2024"), F5500_HEAD, [
            ["1", "2", "EXAMPLE PROPERTIES, LLC", "12-3456789", "TX", "", "DALLAS", "", "1 MAIN ST", "75201", "2145550100", "531310", "180", "JANE ROE"],
            ["2", "2", "EXAMPLE PROPERTIES, LLC", "123456789", "TX", "", "DALLAS", "", "", "", "", "531310", "40", ""],   # smaller plan, same EIN
            ["3", "1", "BUILDERS LOCAL 99 FUND", "111111111", "TX", "", "HOUSTON", "", "", "", "", "531390", "900", ""],  # union fund
            ["4", "2", "SAMPLE HOMES INC", "222222222", "", "OH", "", "CLEVELAND", "", "", "", "236115", "120", ""],
            ["5", "3", "OTHER CO", "333333333", "TX", "", "AUSTIN", "", "", "", "", "541110", "500", ""]])               # not RE
        self.osha = os.path.join(self.dir, "osha300a", "osha.csv")
        write(self.osha, OSHA_HEAD, [
            ["Example Properties LLC", "Site A", "123456789", "1 Main St", "Dallas", "TX", "75201", "531110", "100", "2024"],
            ["Example Properties LLC", "Site B", "123456789", "2 Main St", "Dallas", "TX", "75202", "531110", "150", "2024"],
            ["Example Properties LLC", "Site B", "123456789", "2 Main St", "Dallas", "TX", "75202", "531110", "999", "2023"],
            ["Cool Air Mechanical, Inc.", "Shop", "", "9 Elm", "Houston", "TX", "77001", "238220", "60", "2024"],
            ["Cool Air Mechanical Inc", "Shop 2", "", "10 Elm", "Houston", "TX", "77002", "238220", "15", "2024"]])

    def test_form5500_keeps_company_plans_in_the_codes_one_per_ein(self):
        got = form5500.firms(self.dir, ["2024"], states=["TX", "OH"], codes=["531", "2361"])
        self.assertEqual(sorted((f.name, f.staff, f.ein) for f in got),
                         [("EXAMPLE PROPERTIES, LLC", 180, "123456789"), ("SAMPLE HOMES INC", 120, "222222222")])
        ex = [f for f in got if f.ein == "123456789"][0]
        self.assertEqual((ex.contact, ex.phone, ex.city, ex.source), ("Jane Roe", "2145550100", "Dallas", "form5500"))
        self.assertEqual([f.name for f in form5500.firms(self.dir, ["2024"], codes=["531"], min_staff=150)], ["EXAMPLE PROPERTIES, LLC"])

    def test_osha_sums_sites_per_company_for_one_year_and_joins_by_name_without_ein(self):
        got = {f.name: f.staff for f in osha300a.firms(self.osha, 2024)}
        self.assertEqual(got, {"Example Properties LLC": 250, "Cool Air Mechanical, Inc.": 75})
        self.assertEqual([f.name for f in osha300a.firms(self.osha, 2024, codes=["2382"], min_staff=70)], ["Cool Air Mechanical, Inc."])

    def test_combine_joins_on_ein_then_adds_licence_details_by_loose_name(self):
        sized = [form5500.firms(self.dir, ["2024"], codes=["531"]), osha300a.firms(self.osha, 2024)]
        lic = [[Firm("COOL AIR HEATING & A/C", "", state="TX", phone="7135550100", contact="Sam Poe", contact_role="licence holder", source="tdlr"),
                Firm("NOBODY HVAC", "", state="TX", source="tdlr")]]
        out = {f.name: f for f in records.combine(sized, lic)}
        self.assertEqual(set(out), {"EXAMPLE PROPERTIES, LLC", "Cool Air Mechanical, Inc."})
        ex = out["EXAMPLE PROPERTIES, LLC"]
        self.assertEqual((ex.staff, ex.source, ex.contact), (250, "form5500+osha300a", "Jane Roe"))
        ca = out["Cool Air Mechanical, Inc."]
        self.assertEqual((ca.phone, ca.contact, ca.source), ("7135550100", "Sam Poe", "osha300a+tdlr"))
        self.assertEqual(len(records.combine(sized, lic, keep_unsized=True)), 3)

    def test_combine_does_not_change_the_input_firms(self):
        a = [Firm("Acme", "", state="TX", staff=10, ein="1", source="form5500")]
        records.combine([a, [Firm("Acme", "", state="TX", staff=99, ein="1", source="osha300a")]])
        self.assertEqual((a[0].staff, a[0].source), (10, "form5500"))

    def test_combine_keeps_two_companies_with_the_same_name_key_but_different_eins(self):
        a = Firm("Smith and Jones Inc", "", state="TX", staff=200, ein="111111111", source="form5500")
        b = Firm("Smith Jones LLC", "", state="TX", staff=300, ein="222222222", source="form5500")
        c = Firm("Smith Jones", "", state="TX", staff=400, source="osha300a")          # no EIN: joins by name
        out = records.combine([[a, b], [c]])
        self.assertEqual(sorted((f.ein, f.staff) for f in out), [("111111111", 400), ("222222222", 300)])

    def test_combine_never_joins_on_an_empty_name(self):
        out = records.combine([[Firm("The Company", "", state="TX", staff=200, source="form5500"),
                                Firm("Co Inc", "", state="TX", staff=300, source="form5500")]])
        self.assertEqual(len(out), 2)

    def test_osha_folds_sites_without_ein_into_the_same_named_company(self):
        write(self.osha, OSHA_HEAD, [
            ["Delta Builders LLC", "A", "444444444", "", "Austin", "TX", "", "236220", "200", "2024"],
            ["Delta Builders, LLC", "B", "", "", "Austin", "TX", "", "236220", "100", "2024"],
            ["", "", "", "", "Austin", "TX", "", "236220", "900", "2024"]])
        got = osha300a.firms(self.osha, 2024)
        self.assertEqual([(f.ein, f.staff) for f in got], [("444444444", 300)])

    def test_build_max_staff_and_trading_names(self):
        got = records.build(self.dir, ["TX"], ["531"], min_staff=100, max_staff=200, osha_year="")
        self.assertEqual([(f.name, f.legal_name, f.staff) for f in got], [("Example Properties", "EXAMPLE PROPERTIES, LLC", 180)])
        self.assertEqual(records.build(self.dir, ["TX"], ["531"], min_staff=100, max_staff=100, osha_year=""), [])

    def test_cli_states_are_not_case_sensitive(self):
        out = os.path.join(self.dir, "firms.csv")
        with redirect_stdout(io.StringIO()) as so:
            cli.main(["records", "firms", self.dir, out, "--states", "tx", "--naics", "531", "--min-staff", "150"])
        self.assertEqual(json.loads(so.getvalue())["firms"], 1)

    def test_trading_name(self):
        cases = {"EXCO, INC. D.B.A. THE SAMPLE COMPANIES": "The Sample Companies", "SAMPLE REALTY SERVICES, LLC": "Sample Realty",
                 "QRS SERVICES, INC.": "QRS Services", "OMEGA REALTY SERVICES (TEXAS), INC": "Omega Realty",
                 "Lakeside Management": "Lakeside Management", "SFX, LP DBA SAMPLE MORTGAGE COMPANY": "Sample Mortgage Company",
                 "LIMITED EDITION HOMES LLC": "Limited Edition Homes", "ROE & CO": "Roe", "SAMPLE HOMES, L.P., LLC": "Sample Homes"}
        for n, want in cases.items():
            self.assertEqual(records.trading_name(n), want, n)

    def test_name_key(self):
        self.assertEqual(records.name_key("EXCO, INC. D.B.A. THE EXAMPLE COMPANIES"), "exco")
        self.assertEqual(records.name_key("Roe Brothers Plumbing & Air Conditioning, LLC", loose=True), "roe brothers")

    def test_tdlr_one_firm_per_business_with_holder_name(self):
        p = os.path.join(self.dir, "tdlr", "ltairref.csv")
        write(p, ["LICENSE TYPE", "NAME", "BUSINESS NAME", "BUSINESS CITY, STATE ZIP", "BUSINESS COUNTY", "BUSINESS PHONE", "PHONE NUMBER",
                  "BUSINESS ADDRESS-LINE1", "LICENSE SUBTYPE"],
              [["A/C Contractor", "ROE, JANE ANN", "SAMPLE AIR COMPANY", "", "HARRIS", "", "", "", "AC"],
               ["A/C Contractor", "DOE, JOHN", "SAMPLE AIR COMPANY", "", "HARRIS", "", "", "", "AC"],
               ["A/C Technician", "ROE, RICK", "", "", "HARRIS", "", "", "", ""]])
        got = tdlr.firms(p)
        self.assertEqual([(f.name, f.contact, f.city) for f in got], [("SAMPLE AIR COMPANY", "Jane Ann Roe", "Harris")])

    def test_cslb_reads_xlsx_batches_and_keeps_clear_licences(self):
        raw = tiny_xlsx([["LicenseNumber", "BusinessName", "Status"], ["1", "GOOD AIR INC", "CLEAR"], ["2", "BAD AIR INC", "SUSPENDED"]])
        table = cslb._table(raw)
        self.assertEqual(table, [["LicenseNumber", "BusinessName", "Status"], ["1", "GOOD AIR INC", "CLEAR"], ["2", "BAD AIR INC", "SUSPENDED"]])
        p = os.path.join(self.dir, "cslb", "c-20_by_county.csv")
        os.makedirs(os.path.dirname(p))
        with open(p, "w", newline="", encoding="utf-8") as fh:
            csv.writer(fh).writerows(table)
        self.assertEqual([f.name for f in cslb.firms(p)], ["GOOD AIR INC"])

    def test_cslb_officers_current_decision_makers_first_and_never_past_the_cut(self):
        p = os.path.join(self.dir, "cslb", "personnel.csv")
        head = ["LIC-NO", "LastUpdated", "REC-TP", "SEQ-NO", "Name-TP", "Name", "EMP-Titl-CDE", "CL-CDE", "CL-CDE-STAT", "ASSN-DT", "DIS-ASSN-DT"]
        rows = [["10", "", "Class/Title", "1", " Principal", " ROE                 JANE           ANN", " Officer", " ", " ", " 01/01/2010", " "],
                ["10", "", "Class/Title", "2", " Principal", " POE                 SAM            JR", " Chief Executive Officer/President", " ", " ", " 01/01/2010", " "],
                ["10", "", "Class/Title", "3", " Principal", " DOE                 GONE", " Officer| Officer", " | ", " | ", " 01/01/2000| 01/01/2005", " 01/01/2004| 01/01/2009"],
                ["10", "", "Class/Title", "4", " Principal", " QUAL                RICK", " Responsible Managing Employee", " C20", " N", " 01/01/2010", " "],
                ["20", "", "Class/Title", "1", " Principal", " LATE                LIZ", " Officer", " ", " ", " 01/01/2010", " "]]
        os.makedirs(os.path.dirname(p))
        write(p, head, rows)
        self.assertEqual(cslb.officers(p), {"10": [("Sam Poe Jr", "CEO/President"), ("Jane Ann Roe", "Officer")]})   # 20 may be cut
        self.assertEqual(cslb.last_complete(p), "10")
        self.assertEqual(cslb.person_name("MC KAY                  ANN      LEE"), "Ann Lee Mc Kay")
        self.assertEqual(cslb.person_name("ROE                 JANE           V"), "Jane V Roe")

    def test_download_personnel_keeps_a_recent_longer_copy_only_for_a_few_days(self):
        d = os.path.join(self.dir, "pp")
        old = os.path.join(d, "cslb", "personnel.csv")
        head = ["LIC-NO", "REC-TP"]
        write(old, head, [["10", "x"], ["20", "x"], ["30", "x"]])
        short = "LIC-NO,REC-TP\r\n10,x\r\n20,x\r\n"

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_op(body):
            op = mock.Mock()
            page = Resp(b'<input id="__VIEWSTATE" value="v" />')
            op.open.side_effect = [Resp(page.getvalue()), Resp(page.getvalue()), Resp(body)]
            return op
        with mock.patch("urllib.request.build_opener", return_value=fake_op(short.encode())), redirect_stderr(io.StringIO()):
            self.assertEqual(cslb.download_personnel(d), (old, "20"))            # recent, reaches licence 20 > 10
        os.utime(old, (0, 0))                                                     # now old: fresh data wins
        with mock.patch("urllib.request.build_opener", return_value=fake_op(short.encode())):
            self.assertEqual(cslb.download_personnel(d), (old, "10"))
        with mock.patch("urllib.request.build_opener", return_value=fake_op(b"<html>error</html>")):
            with self.assertRaises(_files.DownloadError):
                cslb.download_personnel(d)
        self.assertEqual(cslb.last_complete(old), "10")

    def test_fetch_refuses_a_cut_download_and_leaves_no_file(self):
        class Resp(io.BytesIO):
            headers = {"Content-Length": "100"}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        op = mock.Mock()
        op.open.return_value = Resp(b"x" * 40)
        dest = os.path.join(self.dir, "dl", "f.csv")
        with self.assertRaises(_files.DownloadError):
            _files.fetch("https://example.invalid/f.csv", dest, opener=op)
        self.assertFalse(os.path.exists(dest) or os.path.exists(dest + ".part"))
        op.open.return_value = Resp(b"x" * 100)
        _files.fetch("https://example.invalid/f.csv", dest, opener=op)
        self.assertEqual(os.path.getsize(dest), 100)

    def test_fetch_text_refuses_a_csv_cut_mid_line_when_no_length_is_sent(self):
        class Resp(io.BytesIO):
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        op = mock.Mock()
        dest = os.path.join(self.dir, "dl", "t.csv")
        op.open.return_value = Resp(b"a,b\r\n1,2\r\n3,")
        with self.assertRaises(_files.DownloadError):
            _files.fetch("https://example.invalid/t.csv", dest, opener=op, text=True)
        self.assertFalse(os.path.exists(dest))
        op.open.return_value = Resp(b"a,b\r\n1,2\r\n")
        _files.fetch("https://example.invalid/t.csv", dest, opener=op, text=True)
        self.assertTrue(os.path.exists(dest))

    def test_cli_firms_from_records(self):
        out = os.path.join(self.dir, "firms.csv")
        with redirect_stdout(io.StringIO()) as so:
            cli.main(["records", "firms", self.dir, out, "--states", "TX", "--naics", "531", "--min-staff", "150"])
        self.assertEqual(json.loads(so.getvalue())["firms"], 1)
        got = records.read_csv(out)
        self.assertEqual((got[0].name, got[0].legal_name, got[0].staff, got[0].source), ("Example Properties", "EXAMPLE PROPERTIES, LLC", 250, "form5500+osha300a"))


class Website(unittest.TestCase):
    def test_name_match(self):
        cases = {("Meadow Homes Holdings, Inc.", "meadowhomes.com"): 2, ("J. Ann Roe", "jannroe.com"): 2,
                 ("EXCO, INC. D.B.A. THE SAMPLE COMPANIES", "samplecompanies.com"): 2, ("Example Property Company", "epc.com"): 1,
                 ("Zentacorp, Inc.", "zentapm.com"): 1, ("Acme Realty", "zillow.com"): 0, ("123456-01 Quill Construction", "quillconstruct.com"): 2}
        for (n, d), want in cases.items():
            self.assertEqual(searxng.name_match(n, d), want, (n, d))

    def test_firm_site(self):
        self.assertTrue(searxng.firm_site("careers.example.com"))
        for host in ("www.loopnet.com", "central.com.ph", "es.linkedin.com", "agency.gov"):
            self.assertFalse(searxng.firm_site(host), host)

    @mock.patch.dict(os.environ, {"SEARXNG_URL": "http://127.0.0.1:8888"})
    def test_website_refuses_a_brand_that_only_shares_the_first_word(self):
        class Fake:
            def request(self, method, url, **kw):
                return {"results": [{"url": "https://www.zqxview.com/", "title": "Zqxview Health | Insurance plans"},
                                    {"url": "https://zqxviewliving.com/", "title": "Zqxview Residential | Apartments"}]}
        self.assertEqual(searxng.website("Zqxview Residential", http=Fake()), ("zqxviewliving.com", 2))

    @mock.patch.dict(os.environ, {"SEARXNG_URL": "http://127.0.0.1:8888"})
    def test_website_accepts_a_filed_tail_the_site_does_not_use(self):
        class Fake:
            def request(self, method, url, **kw):
                return {"results": [{"url": "https://www.qorvale.com/", "title": "Qorvale Real Estate Investment",
                                     "content": "a real estate company headquartered in Dallas"}]}
        self.assertEqual(searxng.website("Qorvale Asset Management", http=Fake()), ("", 0))            # as before
        self.assertEqual(searxng.website("Qorvale Asset Management", "Dallas", "TX", http=Fake()), ("", 0))   # the city alone: no
        self.assertEqual(searxng.website("Qorvale Asset Management", words=["real estate"], http=Fake()), ("qorvale.com", 2))
        self.assertEqual(searxng.website("Qorvale Asset Management", "Austin", "TX", words=["apartments"], http=Fake()), ("", 0))

    @mock.patch.dict(os.environ, {"SEARXNG_URL": "http://127.0.0.1:8888"})
    def test_website_trade_words_do_not_let_another_trade_in(self):
        class Fake:
            def request(self, method, url, **kw):
                return {"results": [{"url": "https://www.zqxview.com/", "title": "Zqxview Health | Insurance plans",
                                     "content": "health insurance plans in Dallas"}]}
        self.assertEqual(searxng.website("Zqxview Residential", "Dallas", "TX", words=["real estate", "apartments"], http=Fake()), ("", 0))

    @mock.patch.dict(os.environ, {"SEARXNG_URL": "http://127.0.0.1:8888"})
    def test_website_picks_the_firms_own_site_and_counts_one_search(self):
        class Fake:
            urls = []

            def request(self, method, url, **kw):
                self.urls.append(url)
                return {"results": [{"url": "https://www.bbb.org/acme"}, {"url": "https://acmeinc.example.ph/"},
                                    {"url": "https://www.acmerealty.com/about"}]}
        http = Fake()
        b = Budget({"searxng": 1}, strict=True)
        self.assertEqual(searxng.website("Acme Realty, LLC", "Dallas", "TX", http=http, budget=b), ("acmerealty.com", 2))
        self.assertIn("Acme+Realty+Dallas+TX", http.urls[0])
        with self.assertRaises(CapReached):
            searxng.website("Acme Realty", http=http, budget=b)
        self.assertIn("website", ALL["searxng"].CAPABILITIES)


if __name__ == "__main__":
    unittest.main()
