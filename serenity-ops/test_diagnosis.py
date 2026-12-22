import json
import unittest
from pathlib import Path

from triage import connect, failures, ingest


class DiagnosisTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)

    def analyze(self, **fields):
        raw = json.dumps(dict(name="example", result="FAILURE", **fields)).encode()
        run = ingest(self.db, raw, ".json", "test")
        return failures(self.db, run)[0]["diagnosis"]

    def test_html_examples(self):
        run = ingest(self.db, Path("examples/overview.html").read_bytes(), ".html", "demo")
        self.assertEqual([r["diagnosis"]["hypothesis"] for r in failures(self.db, run)],
                         ["test_identity", "test_identity", "unknown", "test_data_relationship",
                          "response_contract", "access_denied"])

    def test_no_status_only_attribution(self):
        for status in [200, 400, 401, 403, 503]:
            self.assertEqual(self.analyze(actual=status)["hypothesis"], "unknown")

    def test_conflict(self):
        d = self.analyze(actual=401, api_status_code=400, response_body={"message":"invalid user"})
        self.assertEqual(d["evidence_strength"], "conflicting")

    def test_expected_denial(self):
        d = self.analyze(actual=401, expected=401, response_body={"message":"invalid user"})
        self.assertEqual(d["hypothesis"], "unknown")

    def test_exceptions(self):
        for error, guess in [("UnknownHostException", "connectivity"),
                             ("NoSuchElementException", "ui_automation")]:
            self.assertEqual(self.analyze(error_type=error)["hypothesis"], guess)

    def test_untrusted_diagnostics(self):
        d = self.analyze(actual=401, diagnostics={"diagnosis":"private-marker"},
                         response_body={"errorMessage":"Invalid userId private-marker"})
        self.assertEqual(d["hypothesis"], "test_identity")
        self.assertNotIn("private-marker", " ".join(self.db.iterdump()))

    def test_csv(self):
        raw = b'test_name,result,api_status_code,api_response_snippet\na,ERROR,400,"{""message"":""does not belong to""}"\n'
        run = ingest(self.db, raw, ".csv", "csv")
        self.assertEqual(failures(self.db, run)[0]["diagnosis"]["hypothesis"], "test_data_relationship")
