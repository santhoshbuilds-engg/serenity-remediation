import json
import unittest
from recommendations import recommend
from record import record
from triage import connect, ingest


class Recommendations(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)

    def add(self, batch, service="shop", scope="1", message="unknown account"):
        raw = json.dumps(dict(name="demo", result="FAILED", actual=401,
                              response_body={"message": message})).encode()
        run = ingest(self.db, raw, ".json", scope, service=service, batch=batch)
        return self.db.execute("SELECT id FROM failures WHERE run=?", (run,)).fetchone()[0]

    def test_pending_then_resolved(self):
        first = self.add("a")
        current = self.add("b")
        action = "renewed-test-identity"
        record(self.db, first, action)
        self.assertIsNone(recommend(self.db, current)["recommendation"])
        record(self.db, first, action, "resolved")
        record(self.db, self.add("c"), action, "failed")
        self.assertEqual(recommend(self.db, current)["recommendation"], action)
        with self.assertRaises(ValueError):
            record(self.db, first, action, "failed")

    def test_scope(self):
        for key in [self.add("a", "different"), self.add("b"), self.add("c", message="")]:
            record(self.db, key, "renewed-test-identity", "resolved")
        current = self.add("b", scope="2")
        self.assertEqual(recommend(self.db, current)["prior_batches"], 0)
        self.assertEqual(recommend(self.db, self.add("d", message=""))["status"], "insufficient_evidence")
        self.assertEqual(recommend(self.db, self.add(None, None))["status"], "missing_context")

    def test_retries_and_negative_outcomes(self):
        for n in range(3):
            record(self.db, self.add("a", scope=str(n)), "renewed-test-identity", "resolved")
        record(self.db, self.add("b"), "renewed-test-identity", "failed")
        result = recommend(self.db, self.add("c"))
        self.assertEqual(result["resolved_batches"], 1)
        self.assertEqual(result["failed_batches"], 1)
        self.assertIsNone(result["recommendation"])
