import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from regression import cycle, pass_rate, MissingResource
from triage import connect


class Scheduler(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, REPORT_ARTIFACT="report.json", TRIAGE_REPORTS=tmp.name,
                         TRIAGE_TARGETS="unused", TRIAGE_AUTO="1")
        env.start()
        self.addCleanup(env.stop)
        self.db = connect(self.root / "state.db")
        self.addCleanup(self.db.close)
        self.plan = dict(batch="demo", features=["one","two","three"], environment="qa",
                         prefix="agent-", parallel=2, threshold=90, tags="", threads=5)
        self.api = ("https://example.invalid", "/job/demo", self.fetch)
        self.calls = []
        self.running = False
        self.missing = False
        self.offline = False

    def post(self, url, params):
        self.calls.append(params)
        return len(self.calls)

    def fetch(self, url):
        if url.startswith("/computer"):
            return json.dumps(dict(computer=[dict(displayName=name, offline=self.offline,
                temporarilyOffline=False, executors=[dict(currentExecutable=None),
                dict(currentExecutable=dict(url="busy"))]) for name in ("agent-a","agent-b","other")]))
        if url.startswith("/queue"):
            q = int(url.split("/")[3])
            return json.dumps(dict(id=q, executable=dict(number=100+q)))
        n = int(url.split("/")[3])
        if "/artifact/" in url:
            if self.missing and n == 101:
                raise MissingResource()
            return b'{"result":"FAILED","actual":401,"name":"sample"}'
        if "/testReport/" in url:
            return json.dumps(dict(passCount=8 if n in (101,103) else 9, failCount=2 if n in (101,103) else 1))
        return json.dumps(dict(number=n, queueId=n-100, building=self.running, result="UNSTABLE"))

    @patch("orchestration.investigate", side_effect=AssertionError)
    @patch("orchestration.collect_once", side_effect=AssertionError)
    def test_retry_and_report(self, collect, investigate):
        for _ in range(3):
            state = cycle(self.db, self.plan, self.api, self.post)
        self.assertEqual([p["feature"] for p in self.calls], ["one","two","one","three"])
        self.assertEqual([p["jenkinsNode"] for p in self.calls[:2]], ["agent-a","agent-b"])
        self.assertEqual([s["status"] for s in state], ["failed","passed","passed"])
        html, = self.root.glob("*.html")
        self.assertNotIn("Runtime evidence", html.read_text())
        self.assertIn("4 findings", html.read_text())

    def test_resume(self):
        self.running = True
        cycle(self.db, self.plan, self.api, self.post)
        with connect(self.root / "state.db") as other:
            state = cycle(other, self.plan, self.api, self.post)
            self.assertEqual(state[0]["attempts"][0]["build"], 101)
        self.assertEqual(len(self.calls), 2)
        with self.assertRaises(ValueError):
            cycle(self.db, dict(self.plan, threads=1), self.api, self.post)

    def test_ambiguous(self):
        def lost(*args):
            raise TimeoutError
        with self.assertRaises(TimeoutError):
            cycle(self.db, self.plan, self.api, lost)
        with self.assertRaises(RuntimeError):
            cycle(self.db, self.plan, self.api, self.post)
        self.assertFalse(self.calls)

    def test_offline_and_missing(self):
        self.offline = True
        cycle(self.db, self.plan, self.api, self.post)
        self.assertFalse(self.calls)
        self.offline = False
        self.missing = True
        cycle(self.db, self.plan, self.api, self.post)
        state = cycle(self.db, self.plan, self.api, self.post)
        self.assertTrue(state[0]["attempts"][0]["artifact_missing"])
        self.assertEqual(state[1]["status"], "passed")
        self.assertIsNone(pass_rate(dict(passCount=0, failCount=0)))
