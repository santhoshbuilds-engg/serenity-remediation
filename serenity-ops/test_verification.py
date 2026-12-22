import json
import os
import unittest
from unittest.mock import patch

import httpx

from jenkins_import import collect
from recommendations import recommend
from record import record
from triage import connect, ingest
from verification import verify


class Verification(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)
        self.load(10)
        record(self.db, 1, "renewed-test-identity")

    def load(self, number, result="FAILED", batch="batch", service="cart", count=1,
             job="demo", **changes):
        row = dict(story_class="Sample", name="test", result=result, actual=401,
                   response_body={"message": "unknown account"})
        row.update(changes)
        return ingest(self.db, json.dumps([row]*count).encode(), ".json", f"{job}/{number}",
                      batch=batch, service=service, jenkins=True)

    def test_pending(self):
        for run in [self.load(9, "PASS"), self.load(11, "PASS", job="other"),
                    self.load(11, "PASS", service="other"), self.load(11, "PASS", batch="other"),
                    self.load(11, "PASS", name="other"), self.load(11, "PASS", story_class=None),
                    self.load(11, "SKIPPED"), self.load(11, "PASS", count=2),
                    self.load(11, actual=403), self.load(11, count=0)]:
            self.assertIn(verify(self.db, 1, run), ("inconclusive", "no_verified_match"))
        self.assertEqual(self.db.execute("SELECT count(*) FROM outcomes").fetchone()[0], 0)

    def test_repeat_failure(self):
        self.assertEqual(verify(self.db, 1, self.load(11)), "failed")
        self.assertEqual(verify(self.db, 1, self.load(12, "PASS")), "already_final")

    def test_manual_outcome_protected(self):
        record(self.db, 1, "renewed-test-identity", "failed")
        self.assertEqual(verify(self.db, 1, self.load(11, "SUCCESS")), "already_final")

    @patch.dict(os.environ, JENKINS_URL="https://example.invalid", JENKINS_JOB="demo",
                REPORT_ARTIFACT="report.json", JENKINS_USER="demo", JENKINS_TOKEN="demo")
    def test_queue_to_recommendation(self):
        self.load(15, job="https://example.invalid/job/demo")
        record(self.db, 2, "renewed-test-identity")
        replies = iter([dict(id=3, executable=dict(number=16)),
                        dict(number=16, queueId=3, building=False, result="UNSTABLE"),
                        [dict(story_class="Sample", name="test", result="SUCCESS")]])
        transport = httpx.MockTransport(lambda req: httpx.Response(200, json=next(replies)))
        with httpx.Client(transport=transport) as client:
            data, scope, _ = collect(queue_id=3, get=lambda m,u,**kw: client.stream(m,u))
        run = ingest(self.db, data, ".json", scope, batch="batch", service="cart", jenkins=True)
        self.assertEqual(verify(self.db, 2, run), "resolved")
        self.assertEqual(verify(self.db, 2, run), "already_final")
        self.load(17, batch="next")
        result = recommend(self.db, 3)
        self.assertEqual(result["outcome_source"], "jenkins")
        self.assertEqual(result["recommendation"], "renewed-test-identity")
