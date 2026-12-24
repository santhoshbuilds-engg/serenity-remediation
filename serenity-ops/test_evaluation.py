import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from evaluation import eligible_history, parse_result, read_cases, run_cases, score


class Fake:
    def __init__(self):
        self.inputs = []

    def invoke(self, messages):
        self.inputs.append(messages[1][1])
        class Result:
            text = '{"diagnosis":"unknown","explanation":"Insufficient","evidence":[],"next_check":"Inspect"}'
            usage_metadata = {"input_tokens": 10, "output_tokens": 5}
        return Result()


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.cases = read_cases("examples/evaluation/cases.example")

    def test_temporal_leakage_and_blinding(self):
        model = Fake()
        out = run_cases(self.cases, "history", model)
        self.assertEqual(len(eligible_history(self.cases[0])), 1)
        self.assertIn("past-01", model.inputs[0])
        self.assertNotIn("later-01", model.inputs[0])
        self.assertNotIn("review_note", model.inputs[0])
        self.assertEqual(out[0]["usage"]["input_tokens"], 10)

    def test_source_modes_and_bad_output(self):
        model = Fake()
        run_cases(self.cases, "details", model)
        self.assertNotIn("source-01", model.inputs[0])
        run_cases(self.cases, "source", model)
        self.assertIn("source-01", model.inputs[2])
        with self.assertRaises(ValueError):
            parse_result('{"diagnosis":"made_up"}')

    def test_baseline_and_missing_answer(self):
        rows = run_cases(self.cases, "baseline")
        result = score(rows, {"cases":[{"id":"identity-01","diagnosis":"test_identity"}]})
        self.assertEqual((result["reviewed"], result["correct"]), (1, 1))
        self.assertIsNone(result["rows"][1]["expected"])

    def test_cli_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)/"run.json"
            cmd = [sys.executable, "evaluation.py", "run", "examples/evaluation/cases.example",
                   "--strategy", "baseline", "--output", str(output)]
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            review = Path(folder)/"review.json"
            cmd = [sys.executable, "evaluation.py", "score", str(output),
                   "examples/evaluation/answers.example", "--output", str(review)]
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            self.assertEqual(json.loads(review.read_text())["correct"], 2)
