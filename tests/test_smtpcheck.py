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
        self.assertEqual(c(250, "2.1.5 Recipient OK"), "ok")
        self.assertEqual(c(550, "5.1.1 The email account that you tried to reach does not exist"), "notfound")
        self.assertEqual(c(550, "5.4.1 Recipient address rejected: Access denied"), "notfound")
        self.assertEqual(c(550, "zen.example Listed by PBL, see check.spamhaus.org"), "blocked")
        self.assertEqual(c(550, "5.7.1 Mail from <203.0.113.5> was refused due to the sender IP"), "blocked")
        self.assertEqual(c(451, "4.7.1 try again later"), "temp")


if __name__ == "__main__":
    unittest.main()
