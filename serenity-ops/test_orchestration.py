import json
import os
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from orchestration import automate, report
from record import record
from triage import connect, ingest


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.db = connect(self.folder / "test.db")
        self.addCleanup(self.db.close)
        self.config = self.folder / "targets.json"
        self.config.write_text(json.dumps({"private": dict(job_url="https://example.invalid/job/demo",
            context="private", namespace="private", selector="app=private", container="private")}))
        self.raw = b'{"name":"private","result":"FAILED","actual":401,"response_body":{"message":"unknown account private"}}'

    def add(self, n, service="private", batch="batch", raw=None):
        return ingest(self.db, raw or self.raw, ".json", f"https://example.invalid/job/demo/{n}",
                      batch=batch, service=service, jenkins=True)

    @patch("orchestration.capture")
    def test_skip(self, capture):
        run = self.add(1, raw=b'{"name":"private","result":"PASS"}')
        status, _ = automate(self.db, run, "private", self.config, self.folder)
        self.assertEqual(status, "no_findings")
        run = self.add(2, "other")
        self.assertEqual(automate(self.db, run, "other", self.config, self.folder)[0], "target_mismatch")
        capture.assert_not_called()

    @patch("orchestration.capture", side_effect=RuntimeError("private"))
    def test_partial_and_history(self, capture):
        self.add(1, batch="old")
        record(self.db, 1, "renewed-test-identity", "resolved")
        run = self.add(2)
        status, path = automate(self.db, run, "private", self.config, self.folder)
        self.assertEqual(status, "collection_failed")
        other = self.add(3, "other")
        self.assertEqual(automate(self.db, other, "other", None, self.folder)[1], path)
        text = path.read_text()
        self.assertIn("renewed-test-identity", text)
        self.assertIn("missing_snapshot", text)
        self.assertNotIn("private", text)
        self.assertEqual(len(report(self.db, run)["summary"]["groups"]), 1)
        self.assertEqual(len(report(self.db, run)["runs"]), 2)

    def test_import_hook(self):
        env = dict(TRIAGE_AUTO="1", TRIAGE_DB=str(self.folder/"test.db"),
                   TRIAGE_TARGETS=str(self.config), TRIAGE_REPORTS=str(self.folder),
                   JENKINS_URL="https://example.invalid", JENKINS_JOB="demo",
                   JENKINS_USER="demo", JENKINS_TOKEN="demo", REPORT_ARTIFACT="results.json")
        args = ["jenkins_import.py", "7", "--service", "private", "--batch", "batch"]
        build = httpx.Response(200, json=dict(number=7, building=False, result="UNSTABLE"))
        artifact = httpx.Response(200, content=self.raw)
        def snapshot(db, run, *args, **kwargs):
            with db:
                db.execute("CREATE TABLE runtime(run INTEGER PRIMARY KEY, data TEXT)")
                db.execute("INSERT INTO runtime VALUES(?,?)", (run,json.dumps(dict(
                    matched_pods=1, log_samples=1, build_window_signals={"timeout":1},
                    image_fingerprints=[], unready_now=0, lifetime_restarts=0))))
        with patch.dict(os.environ, env), patch("sys.argv", args), \
                patch("orchestration.capture", side_effect=snapshot) as capture, \
                patch("httpx.stream") as stream:
            stream.return_value.__enter__.side_effect = [build, artifact, build, artifact]
            for _ in range(2):
                runpy.run_module("jenkins_import", run_name="__main__")
            capture.assert_called_once()
        path, = self.folder.glob("*.html")
        self.assertIn("dependency availability", path.read_text())
