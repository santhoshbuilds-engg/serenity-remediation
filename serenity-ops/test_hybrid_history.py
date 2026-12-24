import json
import unittest
from hybrid_history import search
from record import record
from triage import connect, ingest


class HybridTests(unittest.TestCase):
    def test_eligible_history_and_block(self):
        db=connect(":memory:")
        self.addCleanup(db.close)
        for i, outcome in enumerate(("resolved","failed",None)):
            raw=json.dumps(dict(name=str(i),result="FAILED",actual=401,api_method="GET",
                                response_body={"message":"unknown account"})).encode()
            run=ingest(db,raw,".json",str(i),batch=str(i),service="cart")
            if outcome:
                record(db,i+1,"renewed-test-identity",outcome)
        result=search(db,3,"GET identity",1)
        self.assertEqual(result["status"],"review_failed_attempts")
        self.assertIsNone(result["candidate"])
        self.assertEqual(result["matches"][0]["outcome"],"failed")
        with self.assertRaises(ValueError):
            search(db,3,"",0)
