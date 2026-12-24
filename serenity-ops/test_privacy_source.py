import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

from associate_source import associate
from compact_serenity import import_directory
from triage import connect


class PrivacySourceTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("PIL"), "Install Pillow")
    def test_mask_and_resize(self):
        from PIL import Image
        from image_privacy import process
        original = Image.new("RGB", (300, 100), "white")
        data = io.BytesIO()
        original.save(data, "PNG")
        masked = Image.open(io.BytesIO(process(data.getvalue(), [[0, 0, 100, 100]], max_width=150)))
        self.assertEqual(masked.size, (150, 50))
        self.assertLess(max(masked.getpixel((10, 10))), 10)
        self.assertGreater(min(masked.getpixel((120, 10))), 240)
        with self.assertRaises(ValueError):
            process(data.getvalue(), [[-1, 0, 1, 1]])

    def test_original_report_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = root / "report"
            report.mkdir()
            java = root / "checkout/src/test/java/demo/Example.java"
            java.parent.mkdir(parents=True)
            java.write_text("class Example {\n void sample() {}\n}\n")
            obj = dict(name="sample", testCaseName="demo.Example", result="FAILED", testSteps=[
                dict(result="FAILED", exception={"errorType":"AssertionError",
                     "stackTrace":"at demo.Example.sample(Example.java:2)"})])
            outcome = report / ("1"*64+".json")
            outcome.write_text(json.dumps(obj))
            db = connect(":memory:")
            try:
                import_directory(db, report, "build", "cart", "batch", root/"bundles")
                result = associate(db, 1, outcome, root/"checkout")
                self.assertEqual(result["status"], "found")
                self.assertEqual(result["locations"][0]["candidates"][0]["line"], 2)
                obj["name"] = "different"
                outcome.write_text(json.dumps(obj))
                self.assertEqual(associate(db, 1, outcome, root/"checkout")["status"], "signature_mismatch")
            finally:
                db.close()
