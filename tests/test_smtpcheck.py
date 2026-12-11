import json
import os
import subprocess
import unittest
from unittest import mock

from leadforge.budget import Budget, CapReached
from leadforge.pipeline import _verify
from leadforge.providers import ALL, smtpcheck
from leadforge.tools import smtpcheck as tool
from leadforge.models import Verify


class P:
    def __init__(self, out, rc=0, err=""):
        self.stdout, self.returncode, self.stderr = out, rc, err


def fake(verdict, detail="x"):
    calls = []
    def run(cmd, **kw):
        calls.append(cmd)
        return P(json.dumps({"email": "a@example.com", "verdict": verdict, "detail": detail}) + "\n")
    return run, calls


@mock.patch.dict(os.environ, {"SMTPCHECK_SSH": "check@203.0.113.5"})
class Connector(unittest.TestCase):
    def test_registered_as_a_verifier(self):
        self.assertIn("email_verify", ALL["smtpcheck"].CAPABILITIES)

    def test_verdicts_map_so_only_blocked_and_unknown_fall_through(self):
        for raw, want in [("deliverable", "deliverable"), ("undeliverable", "undeliverable"), ("catch_all", "risky"),
                          ("blocked", "unknown"), ("unknown", "unknown"), ("skipped", "unknown"), ("weird", "unknown")]:
            run, _ = fake(raw)
            self.assertEqual(smtpcheck.verify("Jane.Roe@Example.com", run=run).verdict, want, raw)

    def test_address_is_quoted_and_bad_input_never_reaches_ssh(self):
        run, calls = fake("deliverable")
        smtpcheck.verify("jane@example.com", run=run)
        self.assertEqual(calls[0][-2:], ["check@203.0.113.5", "smtpcheck check jane@example.com"])
        for bad in ["a@b.com; rm -rf /", "$(id)@x.com", "a@b", "", "x y@b.com"]:
            run, calls = fake("deliverable")
            self.assertEqual(smtpcheck.verify(bad, run=run).verdict, "undeliverable", bad)
            self.assertEqual(calls, [], bad)

    def test_ssh_failure_and_timeout_are_unknown(self):
        self.assertEqual(smtpcheck.verify("a@example.com", run=lambda c, **k: P("", 255, "Permission denied")).verdict, "unknown")
        def slow(c, **k): raise subprocess.TimeoutExpired(c, 150)
        self.assertEqual(smtpcheck.verify("a@example.com", run=slow).verdict, "unknown")

    def test_each_check_counts_against_the_cap(self):
        run, _ = fake("deliverable")
        b = Budget({"smtpcheck": 1}, strict=True)
        smtpcheck.verify("a@example.com", budget=b, run=run)
        with self.assertRaises(CapReached):
            smtpcheck.verify("b@example.com", budget=b, run=run)

    def test_chain_asks_the_next_verifier_only_after_unknown(self):
        class V:
            def __init__(self, name, verdict): self.NAME, self.v = name, verdict
            def verify(self, email, **kw): return Verify(email, self.v, self.NAME)
        call = lambda fn, *a, soft_cap=False, **kw: fn(*a)
        for first, want in [("risky", "risky"), ("deliverable", "deliverable"), ("unknown", "deliverable")]:
            row = {"email": "a@example.com"}
            _verify(row, [V("smtpcheck", first), V("qev", "deliverable")], set(), call)
            self.assertEqual(row["email_verdict"], want, first)


class ToolClassify(unittest.TestCase):
    def test_server_answers(self):
        c = tool.classify
        cases = [
            (250, "2.1.5 Recipient OK", "ok"),
            (550, "5.1.1 The email account that you tried to reach does not exist", "notfound"),
            (550, "5.4.1 Recipient address rejected: Access denied", "notfound"),      # Microsoft 365: no such recipient
            (550, "zen.example Listed by PBL, see check.spamhaus.org", "blocked"),
            (550, "5.7.1 Mail from <203.0.113.5> was refused due to the sender IP", "blocked"),
            (550, "5.7.1 mailbox unavailable, your IP is listed at zen.spamhaus.org", "blocked"),   # 5.7.x beats not-found words
            (550, "Administrative prohibition", "blocked"),
            (554, "Access denied", "blocked"),
            (550, "Requested action not taken", "reject"),
            (550, "No such user here", "notfound"),
            (451, "4.7.1 try again later", "temp"),
        ]
        for code, msg, want in cases:
            self.assertEqual(c(code, msg), want, msg)

    def test_undeliverable_only_when_the_real_address_is_not_found(self):
        d = tool.decide
        self.assertEqual(d(250, "OK", 550, "5.1.1 no"), "deliverable")
        self.assertEqual(d(250, "OK", 250, "OK"), "catch_all")
        self.assertEqual(d(550, "5.1.1 no", 550, "5.1.1 no"), "undeliverable")
        self.assertEqual(d(550, "Administrative prohibition", 550, "Administrative prohibition"), "blocked")   # a refusal is not "no such mailbox"
        self.assertEqual(d(550, "Requested action not taken", 550, "Requested action not taken"), "unknown")
        self.assertEqual(d(451, "later", 451, "later"), "unknown")

    def test_only_facts_about_the_address_are_cached(self):
        import tempfile, io, contextlib
        with tempfile.TemporaryDirectory() as td:
            answers = {"a@example.com": ("deliverable", "x"), "b@example.com": ("blocked", "pbl"), "c@example.com": ("unknown", "t")}
            with mock.patch.object(tool, "DB", os.path.join(td, "c.sqlite")), mock.patch.object(tool, "MIN_GAP", 0), \
                 mock.patch.object(tool, "probe", side_effect=lambda e: answers[e]):
                with contextlib.redirect_stdout(io.StringIO()):
                    tool.check(list(answers))
                rows = dict(tool.db().execute("SELECT email, verdict FROM r").fetchall())
        self.assertEqual(rows, {"a@example.com": "deliverable"})

    def test_dns_failure_is_never_read_as_no_mail(self):
        def dig(outputs):
            it = iter(outputs)
            return lambda *a, **k: P(next(it))
        ok_mx = ";; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 1\nexample.com.\t300\tIN\tMX\t10 mx1.example.com.\n"
        nx = ";; ->>HEADER<<- opcode: QUERY, status: NXDOMAIN, id: 1\n"
        servfail = ";; ->>HEADER<<- opcode: QUERY, status: SERVFAIL, id: 1\n"
        no_mx = ";; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 1\n"
        null_mx = ";; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 1\nexample.com.\t300\tIN\tMX\t0 .\n"
        a_rec = ";; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 1\nexample.com.\t300\tIN\tA\t203.0.113.9\n"
        cases = [([ok_mx], ["mx1.example.com"]), ([nx], []), ([servfail], None), ([""], None),
                 ([null_mx], []), ([no_mx, a_rec], ["example.com"]), ([no_mx, no_mx], []), ([no_mx, servfail], None)]
        for outs, want in cases:
            with mock.patch.object(tool.subprocess, "run", side_effect=dig(outs)):
                self.assertEqual(tool.mx("example.com"), want, outs)
        with mock.patch.object(tool, "mx", return_value=None):
            self.assertEqual(tool.probe("a@example.com")[0], "unknown")

    def test_an_ip_address_is_not_a_status_code(self):
        self.assertEqual(tool.classify(550, "Rejected 5.1.1.2 relay"), "reject")
        self.assertEqual(tool.classify(550, "550 5.1.1 <a@example.com> no such user"), "notfound")

    def test_domain_cannot_start_with_a_dash(self):
        run, calls = fake("deliverable")
        self.assertEqual(smtpcheck.verify("a@-x.example.com", run=run).verdict, "undeliverable")
        self.assertEqual(calls, [])
        self.assertIsNone(tool.EMAIL.match("a@-x.example.com"))


if __name__ == "__main__":
    unittest.main()
