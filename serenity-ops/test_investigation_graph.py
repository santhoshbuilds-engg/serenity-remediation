import importlib.util
import tempfile
import unittest
from pathlib import Path

from triage import connect, ingest


@unittest.skipUnless(importlib.util.find_spec("langgraph"), "Install optional LangGraph dependency")
class GraphTests(unittest.TestCase):
    def test_investigation_uses_derived_evidence(self):
        from investigation_graph import build_graph
        with tempfile.TemporaryDirectory() as folder:
            db_path = Path(folder) / "results.db"
            db = connect(db_path)
            ingest(db, b'{"name":"secret-test","result":"FAILED","actual":401}', ".json",
                   "build", batch="demo", service="cart")
            db.close()
            received = []
            result = build_graph(db_path, lambda payload: received.append(payload) or "Review identity").invoke({"failure": 1})
            self.assertEqual(result["review"], "Review identity")
            self.assertNotIn("secret-test", str(received))
            with self.assertRaises(ValueError):
                build_graph(db_path).invoke({"failure": 999})
