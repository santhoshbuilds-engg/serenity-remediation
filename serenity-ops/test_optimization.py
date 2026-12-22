import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from correlation import tag
from optimization import assess, baseline, initialize, policy, priority, remember, scope
from regression import cycle
from triage import connect, ingest


class OptimizationTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)
        initialize(self.db)
        self.plan = dict(batch="current", features=["cart"], environment="qa", prefix="agent",
                         threads=5, tags="test", parallel=1, threshold=90)
        self.job = "https://example.invalid/job/demo"
        self.key = scope(self.job, self.plan, "cart")
        self.raw = b'{"story_class":"Suite","name":"test","result":"FAILED","actual":401}'

    def add(self, n, attempt=1, passed=False, duration=100):
        raw = self.raw.replace(b"FAILED", b"PASS") if passed else self.raw
        run = ingest(self.db, raw, ".json", f"{self.job}/{10*n+attempt}", batch=str(n),
                     service="cart", jenkins=True)
        remember(self.db, self.key, tag(str(n)), attempt, run, duration, 100 if passed else 80, {})
        return run

    def test_history(self):
        self.add(1, duration=200)
        self.add(1, 2, True)
        self.add(2, passed=True)
        stats = baseline(self.db, self.key, "other", 90)
        self.assertEqual(stats, dict(samples=2, below_gate=1, median_ms=150))
        self.assertEqual(baseline(self.db, "other", "other", 90)["samples"], 0)
        self.assertEqual(baseline(self.db, self.key, tag("1"), 90)["samples"], 1)

    def test_order(self):
        def entry(fails, ms, status="pending"):
            return dict(status=status, history=dict(samples=5, below_gate=fails, median_ms=ms))
        rows = [entry(0,1000),entry(1,100),entry(1,300),entry(0,1,"retry")]
        self.assertEqual(sorted(range(4), key=lambda i: priority(rows[i])), [3,2,1,0])

    def test_flakes(self):
        for n in range(1,6):
            self.add(n)
            self.add(n, 2, passed=n <= 2)
        run = self.add(6)
        signature = self.db.execute("SELECT signature FROM failures LIMIT 1").fetchone()[0]
        skip, signals = assess(self.db, self.key, tag("6"), run, 1, [signature])
        self.assertFalse(skip)
        self.assertEqual(signals[0]["fail_then_pass"], 2)
        with self.assertRaises(ValueError):
            policy(["*"])

    def test_skip_requires_review_and_complete_evidence(self):
        for n in range(1,4):
            self.add(n)
            self.add(n, 2)
        signature = self.db.execute("SELECT signature FROM failures LIMIT 1").fetchone()[0]
        run = self.add(4)
        self.assertFalse(assess(self.db, self.key, tag("4"), run, 1, [])[0])
        self.assertFalse(assess(self.db, self.key, tag("4"), run, 2, [signature])[0])
        self.add(4, 2)
        self.plan["skip_signatures"] = policy([signature])

        def fetch(url):
            if url.startswith("/computer"):
                return json.dumps(dict(computer=[dict(displayName="agent", offline=False,
                    temporarilyOffline=False, executors=[dict(currentExecutable=None)])]))
            if url.startswith("/queue"):
                return '{"id":7,"executable":{"number":50}}'
            if "/artifact/" in url:
                return self.raw
            if "/testReport/" in url:
                return '{"passCount":1,"failCount":1}'
            return '{"number":50,"queueId":7,"building":false,"duration":60,"result":"UNSTABLE"}'

        api = ("https://example.invalid", "/job/demo", fetch)
        with tempfile.TemporaryDirectory() as folder, patch.dict(
                os.environ, REPORT_ARTIFACT="results.json", TRIAGE_REPORTS=folder):
            cycle(self.db, self.plan, api, lambda *_: 7)
            state = cycle(self.db, self.plan, api, lambda *_: self.fail("unexpected retry"))
            self.assertEqual(state[0]["status"], "failed")
            self.assertIn("Retry skipped", next(Path(folder).glob("*.html")).read_text())
