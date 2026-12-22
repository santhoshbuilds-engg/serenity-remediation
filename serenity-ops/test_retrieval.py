import json
import unittest
from triage import connect, ingest
from record import record
from retrieval import retrieve
from verification import verify


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)

    def add(self, n, batch=None, service="private", outcome=None, **fields):
        row = dict(name=f"hidden-{n}", story_class="private", result="FAILED",
                   actual=401, expected=200, api_method="POST",
                   response_body={"message": "unknown account private"})
        row.update(fields)
        run = ingest(self.db, json.dumps(row).encode(), ".json", f"job/{n}",
                     batch=batch or str(n), service=service, jenkins=True)
        if row["result"] == "PASS":
            return run
        fid = self.db.execute("SELECT id FROM failures WHERE run=?", (run,)).fetchone()[0]
        if outcome:
            record(self.db, fid, "renewed-test-identity", outcome)
        return fid

    def test_cross_service_jenkins(self):
        prior = self.add(1, outcome="pending")
        rerun = self.add(2, batch="1", result="PASS", name="hidden-1")
        self.assertEqual(verify(self.db, prior, rerun), "resolved")
        current = self.add(3, service="second", expected=201, api_method="PUT",
                           response_body={"message": "Invalid userId private"})
        data = retrieve(self.db, current)
        self.assertEqual(data["candidate"], "renewed-test-identity")
        match, = data["matches"]
        self.assertFalse(match["same_service"])
        self.assertEqual(match["source"], "jenkins")
        self.assertLess(match["similarity"], 1)
        for word in ("hidden", "private", "second"):
            self.assertNotIn(word, json.dumps(data))

    def test_negative_outside_limit(self):
        self.add(1, outcome="failed", expected=201)
        self.add(2, outcome="resolved")
        self.add(3, batch="2", outcome="resolved")
        result = retrieve(self.db, self.add(4), 1)
        self.assertIsNone(result["candidate"])
        self.assertEqual(result["resolved_batches"], 1)
        self.assertEqual(result["matches"][0]["outcome"], "failed")

    def test_exclusions(self):
        self.add(1, outcome="pending")
        self.add(2, outcome="resolved", response_body={})
        self.add(3, outcome="resolved", batch="4")
        current = self.add(4)
        self.add(5, outcome="resolved")
        self.assertEqual(retrieve(self.db, current)["status"], "no_history")
        self.assertEqual(retrieve(self.db, self.add(6, api_status_code=403))["matches"], [])
        with self.assertRaises(ValueError):
            retrieve(self.db, current, 0)
