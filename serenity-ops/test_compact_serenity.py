import json
import tempfile
import unittest
from pathlib import Path

from compact_serenity import import_directory
from triage import connect


class CompactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.report = self.root / "report"
        self.report.mkdir()
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)
        self.kw = dict(directory=self.report, scope="build-1", service="cart", batch="qa-1",
                       bundle_dir=self.root/"bundles")

    def add(self, i, item):
        (self.report / (f"{i:064x}.json")).write_text(json.dumps(item))

    def test_compact_and_private(self):
        self.add(1, dict(name="private-name", testCaseName="private-class", result="SUCCESS", duration=120))
        self.add(2, dict(name="private-failed", result="FAILURE", testSteps=[
            dict(result="SUCCESS", screenshots=[dict(screenshot="before.png")]),
            dict(result="FAILURE", description="private-description", children=[
                dict(result="FAILURE", exception=dict(errorType="AssertionError", message="secret"),
                     restQuery=dict(method="PUT", statusCode=401, responseBody="unknown account private"),
                     screenshots=[dict(screenshot="fail.png")])])]))
        for name in ("before.png", "fail.png"):
            (self.report/name).write_bytes(b"\x89PNG\r\n\x1a\n"+name.encode())
        data = import_directory(self.db, **self.kw, max_images=2)
        self.assertEqual((data["tests"], data["screenshots"]), (2, 2))
        self.assertEqual(self.db.execute("select count(*) from failures").fetchone()[0], 1)
        self.assertEqual(self.db.execute("select count(*) from compact_results").fetchone()[0], 2)
        self.assertNotIn("private", str(list(self.db.iterdump())))
        self.assertEqual(import_directory(self.db, **self.kw, max_images=2)["run"], data["run"])
        self.assertEqual(len(list((self.root/"bundles").iterdir())), 2)

    def test_limits_and_escape(self):
        outside = self.root/"outside.png"
        outside.write_bytes(b"\x89PNG\r\n\x1a\nsecret")
        (self.report/"link.png").symlink_to(outside)
        self.add(1, dict(name="test", result="FAILED", testSteps=[
            dict(result="FAILED", screenshots=["link.png", "../outside.png"])]))
        data = import_directory(self.db, **self.kw, max_images=2)
        self.assertEqual(data["screenshots"], 0)
        with self.assertRaises(ValueError):
            import_directory(self.db, **self.kw, max_images=3)

    def test_no_screenshots_by_default(self):
        self.add(1, dict(name="test", result="SKIPPED"))
        data = import_directory(self.db, **self.kw)
        self.assertEqual(data["outcomes"], {"SKIPPED":1})
        self.assertFalse((self.root/"bundles").exists())
