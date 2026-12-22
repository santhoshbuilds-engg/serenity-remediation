import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import control
from regression import cycle


class ControlTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cfg = root / "suite.json"
        cfg.write_text(json.dumps(dict(environment="QA", prefix="agent-", tags="smoke",
                                       features=["cart"], parallel=3, threads=5)))
        env = patch.dict(os.environ, TRIAGE_SUITE=str(cfg), TRIAGE_DB=str(root/"state.db"),
                         REPORT_ARTIFACT="report.json", TRIAGE_REPORTS=str(root))
        env.start()
        self.addCleanup(env.stop)
        self.posts = []
        api = ("https://example.invalid", "/job/demo", self.fetch)
        for mock in (patch("control.connection", return_value=api),
                     patch("control.time.sleep", return_value=None),
                     patch("control.cycle", side_effect=lambda db,p,a: cycle(db,p,a,self.post)),
                     patch("orchestration.collect_once", side_effect=AssertionError),
                     patch("control.worker", None), patch("control.current", None)):
            mock.start()
            self.addCleanup(mock.stop)

    def post(self, url, params):
        self.posts.append(params)
        return 7

    def fetch(self, url):
        if url.startswith("/computer"):
            return json.dumps(dict(computer=[dict(displayName="agent-1", offline=False,
                temporarilyOffline=False, executors=[dict(currentExecutable=None)])]))
        if url.startswith("/queue"):
            return json.dumps(dict(id=7, executable=dict(number=8)))
        if "/testReport/" in url:
            return '{"passCount":9,"failCount":1}'
        if "/artifact/" in url:
            return b'{"name":"secret-test","result":"FAILED","actual":401}'
        return json.dumps(dict(number=8, queueId=7, building=False, result="UNSTABLE"))

    def test_lifecycle(self):
        self.assertEqual(control.regression_suite()["features"], ["cart"])
        self.assertEqual(control.start_regression("qa1")["status"], "starting")
        control.worker.join(5)
        self.assertEqual(asyncio.run(control.regression_status("qa1"))["status"], "finished")
        data = control.regression_report("qa1")
        self.assertTrue(data["gate_passed"])
        self.assertEqual(data["investigation"]["summary"]["findings"], 1)
        self.assertNotIn("secret-test", str(data))
        self.assertEqual(control.start_regression("qa1")["status"], "batch_exists")
        self.assertEqual(control.resume_regression("qa1")["status"], "finished")
        self.assertEqual(len(self.posts), 1)

    def test_interrupted_poll(self):
        with patch.object(self, "fetch", side_effect=TimeoutError):
            # Interrupt after the queue assignment has been saved.
            original = control.connection.return_value
            def stop(url):
                if url.startswith("/queue"):
                    raise TimeoutError
                return original[2](url)
            control.connection.return_value = (*original[:2], stop)
            control.start_regression("qa2")
            control.worker.join(5)
            self.assertEqual(control.snapshot("qa2")["status"], "controller_error")
            control.connection.return_value = original
        self.assertEqual(control.resume_regression("qa2", parallel=1)["status"], "plan_mismatch")
        self.assertEqual(control.resume_regression("qa2")["status"], "resuming")
        control.worker.join(5)
        self.assertTrue(control.snapshot("qa2")["gate_passed"])
        self.assertEqual(len(self.posts), 1)

    def test_limits(self):
        with self.assertRaises(ValueError):
            control.start_regression("qa", parallel=4)
        self.assertEqual(control.resume_regression("new")["status"], "unknown_batch")
        self.assertFalse(self.posts)
