"""Synthetic regression investigation evaluation. No network or credentials."""
import argparse
import json
import tempfile
from collections import Counter
from pathlib import Path

from compact_serenity import import_directory
from triage import connect


# Expected labels describe the intended investigation, not confirmed causes.
CASES = [
    ("identity", "FAILURE", {"method": "PUT", "statusCode": 401,
                            "responseBody": {"message": "Invalid userId demo"}}, {},
     "test_identity", "supported"),
    ("fixture", "FAILURE", {"method": "POST", "statusCode": 400,
                           "responseBody": {"message": "unknown voucher"}}, {},
     "test_data_relationship", "supported"),
    ("denied", "FAILURE", {"method": "POST", "statusCode": 403,
                          "responseBody": "<html><body>Forbidden</body></html>"}, {},
     "access_denied", "supported"),
    ("ui_locator", "FAILURE", {}, {"errorType": "NoSuchElementException"},
     "ui_automation", "limited"),
    ("insufficient", "ERROR", {"method": "GET", "statusCode": 500}, {},
     "unknown", "limited"),
    ("passed", "SUCCESS", {}, {}, None, None),
    ("skipped", "SKIPPED", {}, {}, None, None),
]


def write_outcomes(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for index, (name, result, rest, exception, _, _) in enumerate(CASES, 1):
        body = dict(name=name, testCaseName="DemoSuite", methodName=name, result=result,
                    duration=50 * index, testSteps=[dict(result=result, children=[
                        dict(result=result, restQuery=rest, exception=exception)])])
        (folder / f"{index:064x}.json").write_text(json.dumps(body), encoding="utf-8")


def evaluate(db, run):
    actual = [json.loads(row[0])["diagnosis"] for row in db.execute(
        """SELECT d.data FROM failures f JOIN diagnostics d ON d.failure=f.id
           WHERE f.run=? ORDER BY f.id""", (run,))]
    expected = [(name, topic, strength) for name, _, _, _, topic, strength in CASES if topic]
    if len(actual) != len(expected):
        return dict(passed=False, error="failure count mismatch",
                    expected=len(expected), observed=len(actual), cases=[])
    cases = []
    for (name, topic, strength), observation in zip(expected, actual):
        cases.append(dict(case=name, expected=topic, observed=observation["hypothesis"],
                          expected_strength=strength, observed_strength=observation["evidence_strength"],
                          passed=(topic == observation["hypothesis"] and
                                  strength == observation["evidence_strength"])))
    return dict(passed=all(item["passed"] for item in cases), cases=cases,
                outcome_counts=dict(Counter(row[0] for row in db.execute(
                    "SELECT result FROM compact_results WHERE run=?", (run,)))))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--write-demo", type=Path,
                        help="Write synthetic outcome files to an empty directory")
    args = parser.parse_args()
    if args.write_demo:
        if args.write_demo.exists() and any(args.write_demo.iterdir()):
            parser.error("Demo directory must be empty")
        write_outcomes(args.write_demo)
        print(f"Wrote {len(CASES)} synthetic Serenity outcome files to {args.write_demo}")
        return 0
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        write_outcomes(root / "reports")
        db = connect(":memory:")
        try:
            imported = import_directory(db, root / "reports", "demo", "demo-service",
                                        "demo-batch", root / "bundles")
            result = evaluate(db, imported["run"])
            print(json.dumps(result, indent=2))
            return 0 if result["passed"] else 1
        finally:
            db.close()


if __name__ == "__main__":
    raise SystemExit(main())
