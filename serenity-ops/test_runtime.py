import json
import subprocess
import unittest
from unittest.mock import Mock, patch

from runtime_evidence import capture, investigate
from triage import connect, ingest


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)
        self.run_id = ingest(self.db, b'{"name":"test","result":"FAILED","actual":401}',
                             ".json", "https://example.invalid/job/demo/7", jenkins=True,
                             batch="demo", service="cart")
        self.args = (self.db, self.run_id, "cart", "private", "private", "app=private", "api")
        self.info = dict(number=7, building=False, result="FAILURE",
                         timestamp=1704067200000, duration=60000)
        mock = patch("runtime_evidence.connection", return_value=(
            "https://example.invalid", "/job/demo", lambda _: json.dumps(self.info)))
        mock.start()
        self.addCleanup(mock.stop)

    def test_window_and_privacy(self):
        pods = [dict(metadata=dict(name="private"), status=dict(containerStatuses=[
            dict(name="api", ready=False, restartCount=2, imageID="private"+str(i))]))
                for i in range(2)]
        cli = Mock(side_effect=[json.dumps(dict(items=pods)),
            b"2024-01-01T00:00:02Z private connection refused\n"
            b"2024-01-01T00:01:01Z forbidden\n2023-12-31T23:59:59Z unauthorized\n"
            b"untimed OOMKilled", subprocess.TimeoutExpired("kubectl", 20)])
        data = capture(*self.args, cli=cli)
        self.assertEqual(data["build_window_signals"], {"connection_refused": 1})
        self.assertEqual(data["log_samples"], 1)
        self.assertEqual(data["lifetime_restarts"], 4)
        self.assertEqual(len(data["image_fingerprints"]), 2)
        result = investigate(self.db, 1)
        self.assertEqual(result["diagnosis"]["evidence_strength"], "limited")
        self.assertNotIn("private", str(result)+str(list(self.db.iterdump())))
        self.assertEqual([call.args[2] for call in cli.call_args_list], ["get", "logs", "logs"])

    def test_missing(self):
        self.assertEqual(investigate(self.db, 1)["status"], "missing_snapshot")
        capture(*self.args, cli=lambda *_: b'{"items":[]}')
        self.assertEqual(investigate(self.db, 1)["runtime"]["matched_pods"], 0)

    def test_mismatch(self):
        cli = Mock()
        self.info["number"] = 8
        with self.assertRaises(ValueError):
            capture(*self.args, cli=cli)
        with self.assertRaises(ValueError):
            capture(self.db, self.run_id, "other", *self.args[3:], cli=cli)
        cli.assert_not_called()
