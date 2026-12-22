import json
import unittest

from correlation import correlate
from triage import connect, ingest


class CorrelationTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)

    def load(self, service, batch="private-batch", count=1, scope="1", **changes):
        fields = dict(name="sample", result="FAILURE", actual=401, expected=200,
                      response_body={"message": "Invalid userId private-name"})
        fields.update(changes)
        raw = json.dumps([fields] * count).encode()
        return ingest(self.db, raw, ".json", scope, service=service, batch=batch)

    def test_shared_identity(self):
        run = self.load("private-one", count=25)
        self.assertEqual(run, self.load("private-one", count=25))
        self.load("private-two", count=25, expected=201)
        summary = correlate(self.db, run)
        group, = summary["groups"]
        self.assertEqual(group["findings"], 50)
        self.assertEqual(group["service_count"], 2)
        self.assertEqual(group["signals"], ["identity_rejected"])
        self.assertNotIn("private-", str(summary) + str(list(self.db.iterdump())))

    def test_isolation(self):
        run = self.load("a")
        self.load("a", scope="retry")
        self.load("b", batch="other")
        self.assertEqual(correlate(self.db, run)["status"], "need_more_services")
        self.assertFalse(correlate(self.db, run)["groups"])

    def test_exclusions(self):
        run = self.load("a")
        self.load("b", response_body={})
        self.load("c", api_status_code=403)
        self.load("d", actual=400, response_body={"message":"invalid reference"})
        result = correlate(self.db, run)
        self.assertEqual(result["excluded"], {"limited":1, "conflicting":1, "single_service":2})
        self.assertFalse(result["groups"])

    def test_unscoped(self):
        self.assertEqual(correlate(self.db, self.load(None, batch=None))["status"], "missing_context")
        with self.assertRaises(ValueError):
            self.load(None)

    def test_read_only_tool(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from server import correlate_failures

        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "test.db")
            self.db = connect(path)
            try:
                with patch.dict("os.environ", TRIAGE_DB=path):
                    run = self.load("a")
                    self.load("b", result="SUCCESS")
                    summary = correlate_failures(run)
                    self.assertEqual(summary["services"], 2)
                    self.assertEqual(summary["findings"], 1)
                    self.assertEqual(summary["groups"], [])
                    self.db.execute("DROP TABLE run_context")
                    self.assertEqual(correlate_failures(run)["status"], "missing_context")
            finally:
                self.db.close()
