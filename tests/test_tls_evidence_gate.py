"""Synthetic evidence only; no claim of an executed HTTPS browser session."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
IDS = [
    "tls-untrusted-browser-rejected", "tls-public-https", "tls-login-surfaces",
    "tls-negative-origin-host", "tls-edu-canonical", "tls-preview-private",
    "tls-old-sid-relogin", "tls-freeze-revoke", "tls-entitlement-revoke", "tls-revoke-timing",
]

class TlsScanGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.results = [{"id": x, "status": "PASS"} for x in IDS]
        self.meta = dict(untrustedBrowserRejected=True, defaultTrustRejected=True,
                         ignoreHTTPSErrors=False, verifyDisabled=False)
        self.revoke = dict(repeats=[dict(i=i, logoutStatus=302, firstRejectMs=45000) for i in range(10)],
                           oldSid=dict(firstRejectMs=45000), freeze=dict(firstRejectMs=45000),
                           entitlement=dict(firstRejectMs=45000), maxRejectMs=45000, targetMs=60000)

    def scan(self, expected, nav=None):
        if nav is None:
            nav = [{"at": "2026-12-26T00:00:00Z", "scenario": "tls-negative-origin-host", "event": "scenario-start", "url": "https://www.portal.test/", "error": "", "status": None}]
        for name, value in [("results", self.results), ("cookies", {}), ("run-meta", self.meta), ("revoke", self.revoke), ("nav", nav)]:
            (self.dir/f"003b-tls-{name}.json").write_text(json.dumps(value))
        env = dict(os.environ, AI_PORTAL_EVIDENCE_DIR=str(self.dir))
        r = subprocess.run([sys.executable, str(ROOT/"scripts/scan_evidence.py"), "--tls"], env=env, capture_output=True)
        self.assertEqual(r.returncode, 0 if expected else 1, r.stdout)
        self.assertIs(json.loads((self.dir/"scan-summary.json").read_text())["ok"], expected)

    def test_valid_synthetic_evidence(self): self.scan(True)
    def test_missing_nav(self):
        self.scan(False, nav=[])
    def test_missing_case(self):
        self.results.pop(); self.scan(False)
    def test_duplicate_case(self):
        self.results[-1] = self.results[0]; self.scan(False)
    def test_browser_unverified(self):
        self.meta["untrustedBrowserRejected"] = False; self.scan(False)
    def test_verify_disabled(self):
        self.meta["verifyDisabled"] = True; self.scan(False)
    def test_revoke_over_target(self):
        self.revoke["freeze"]["firstRejectMs"] = 60001; self.scan(False)
    def test_missing_repeat(self):
        self.revoke["repeats"].pop(); self.scan(False)
    def test_bad_maximum(self):
        self.revoke["maxRejectMs"] = 1; self.scan(False)
    def test_null_revoke(self):
        self.revoke["oldSid"]["firstRejectMs"] = None; self.scan(False)
    def test_sensitive_evidence(self):
        (self.dir/"leak.txt").write_text("access_token=synthetic"); self.scan(False)

if __name__ == "__main__":
    unittest.main()
