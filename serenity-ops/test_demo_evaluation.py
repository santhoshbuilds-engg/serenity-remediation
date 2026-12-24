import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from compact_serenity import import_directory
from demo_evaluation import CASES, evaluate, write_outcomes
from triage import connect


class DemoEvaluationTests(unittest.TestCase):
    def test_end_to_end_and_wrong_diagnosis(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            write_outcomes(root / "report")
            db = connect(":memory:")
            self.addCleanup(db.close)
            imported = import_directory(db, root / "report", "demo", "demo", "demo", root / "images")
            result = evaluate(db, imported["run"])
            self.assertTrue(result["passed"])
            self.assertEqual(len(result["cases"]), 5)
            self.assertEqual(sum(result["outcome_counts"].values()), len(CASES))
            db.execute("""UPDATE diagnostics SET data=? WHERE failure=(
                SELECT min(id) FROM failures WHERE run=?)""",
                (json.dumps({"diagnosis": {"hypothesis":"unknown", "evidence_strength":"limited"}}),
                 imported["run"]))
            changed = evaluate(db, imported["run"])
            self.assertFalse(changed["passed"])
            self.assertFalse(changed["cases"][0]["passed"])

    def test_cli_without_network(self):
        result = subprocess.run([sys.executable, "demo_evaluation.py"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["passed"])
