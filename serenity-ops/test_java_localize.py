import tempfile
import unittest
from pathlib import Path
from java_localize import locate


class LocateTests(unittest.TestCase):
    def test_candidates_and_privacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "src/test/java/com/example/Example.java"
            target.parent.mkdir(parents=True)
            target.write_text("class Example {\n  void test() {}\n}\n")
            other = root / "other/Example.java"
            other.parent.mkdir()
            other.write_text("class Example {}")
            result = locate(root, "at com.example.Example.test(Example.java:2)")
            self.assertEqual(result["candidates"][0]["path"], "src/test/java/com/example/Example.java")
            self.assertTrue(result["candidates"][0]["line_exists"])
            self.assertEqual(result["candidates"][1]["match"], "filename")
            self.assertNotIn("void test", str(result))
            self.assertFalse(locate(root, "com.example.Example.test(Example.java:99)")["candidates"][0]["line_exists"])

    def test_bad_frames_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            root = Path(tmp)
            external = Path(outside)/"Example.java"
            external.write_text("private")
            (root/"Example.java").symlink_to(external)
            self.assertEqual(locate(root, "com.example.Example.test(Example.java:1)")["status"], "not_found")
            for bad in ["../../Example.java:1", "com.example.Example.test(Example.java:0)",
                        "com.example.Example.test(../Example.java:1)"]:
                with self.assertRaises(ValueError):
                    locate(root, bad)
