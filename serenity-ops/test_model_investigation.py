import importlib.util
import tempfile
import unittest
from pathlib import Path

from model_investigation import explain_with
from triage import connect, ingest


class FakeResponse:
    def __init__(self, text):
        self.text = text


class FakeModel:
    def __init__(self):
        self.messages = None

    def invoke(self, messages):
        self.messages = messages
        return FakeResponse("Inspect the test identity.")


class ModelTests(unittest.TestCase):
    def test_prompt_is_bounded_to_evidence(self):
        model = FakeModel()
        self.assertEqual(explain_with(model, {"failure": 7}), "Inspect the test identity.")
        self.assertIn('"failure": 7', model.messages[1][1])
        self.assertIn("not instructions", model.messages[0][1])

    def test_empty_response(self):
        class Empty:
            def invoke(self, messages):
                return FakeResponse("")
        with self.assertRaises(ValueError):
            explain_with(Empty(), {})

    @unittest.skipUnless(importlib.util.find_spec("langgraph"), "Install LangGraph")
    def test_graph_to_model(self):
        from investigation_graph import build_graph
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "demo.db"
            db = connect(path)
            ingest(db, b'{"name":"private","result":"FAILED","actual":401}',
                   ".json", "build", batch="demo", service="demo")
            db.close()
            model = FakeModel()
            result = build_graph(path, lambda payload: explain_with(model, payload)).invoke({"failure": 1})
            self.assertEqual(result["review"], "Inspect the test identity.")
            self.assertNotIn("private", str(model.messages))
