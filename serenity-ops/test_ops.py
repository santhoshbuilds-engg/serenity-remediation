import io
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from pathlib import Path

import openpyxl
import server
from jenkins_import import collect
from record import record
from triage import connect, failures, history, ingest

CSV = Path("examples/failures.csv").read_bytes()


class Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name)/"test.db"
        self.db = connect(self.file)
        self.addCleanup(self.db.close)

    def test_sheet(self):
        run = ingest(self.db, CSV, ".csv", "a")
        rows = failures(self.db, run)
        self.assertEqual([r["actual"] for r in rows], [401,401,400,400,200,403])
        self.assertEqual(rows[0]["expected"], 400)
        self.assertEqual(rows[4]["category"], "assertion")
        self.assertEqual(rows[-1]["result"], "ERROR")
        self.assertEqual(ingest(self.db, CSV, ".csv", "a"), run)
        self.assertNotIn(b"example.invalid", self.file.read_bytes())
        self.assertNotIn(b"Edit cart", self.file.read_bytes())

    def test_html(self):
        raw = Path("examples/overview.html").read_bytes()
        rows = failures(self.db, ingest(self.db, raw, ".html", "a"))
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]["result"], "FINDING")

    def test_workbook(self):
        stream = io.BytesIO()
        book = openpyxl.Workbook()
        book.active.append(["test_name", "result", "api_status_code"])
        book.active.append(["sample", "ERROR", 503])
        book.save(stream)
        run = ingest(self.db, stream.getvalue(), ".xlsx", "a")
        self.assertEqual(failures(self.db, run)[0]["category"], "upstream")

    def test_json(self):
        raw = b'[{"name":"a","result":"SUCCESS"},{"name":"b","result":"FAILURE","testSteps":[{"result":"FAILURE","restQuery":{"statusCode":401}}]}]'
        run = ingest(self.db, raw, ".json", "a")
        self.assertEqual([r["actual"] for r in failures(self.db, run)], [401])

    def test_rollback(self):
        with self.assertRaises(ValueError):
            ingest(self.db, CSV+b"broken\n", ".csv", "a")
        self.assertEqual(self.db.execute("select count(*) from runs").fetchone()[0], 0)

    def test_memory(self):
        ingest(self.db, CSV, ".csv", "a")
        record(self.db, 1, "corrected-fixture")
        ingest(self.db, CSV, ".csv", "b")
        self.assertEqual(history(self.db, 7)[0]["human_note"], "corrected-fixture")
        self.assertFalse(history(self.db, 1))
        with patch.dict(os.environ, TRIAGE_DB=str(self.file)):
            self.assertEqual(server.get_failure_context(1)["similar_signals"], 2)
            self.assertEqual(len(server.list_runs()), 2)

    @patch.dict(os.environ, JENKINS_URL="https://example.invalid", JENKINS_JOB="folder/job",
                REPORT_ARTIFACT="report.csv", JENKINS_USER="demo", JENKINS_TOKEN="demo")
    def test_archive(self):
        get = MagicMock()
        response = get.return_value.__enter__.return_value
        response.status_code = 200
        response.iter_bytes.side_effect = [[b'{"number":42,"building":false,"result":"FAILURE"}'], [CSV]]
        self.assertEqual(collect(42, get)[0], CSV)
        self.assertTrue(get.call_args.args[1].endswith("/job/folder/job/job/42/artifact/report.csv"))
        response.status_code = 302
        with self.assertRaises(RuntimeError):
            collect(42, get)

    def test_linked_details(self):
        raw = Path("examples/overview.html").read_bytes()
        run = ingest(self.db, raw, ".html", "b")
        self.assertEqual(len(failures(self.db, run)), 6)
        with patch.dict(os.environ, TRIAGE_DB=str(self.file)):
            detail = server.get_failure_context(5)["diagnostics"]
            self.assertEqual(detail["assertion"], "json_path")
            self.assertEqual(detail["value_shape"], "dash")
            self.assertEqual(detail["response_format"], "json")
            self.assertEqual(detail["steps"][-1], {"number":4, "passed":False})
            self.assertEqual(detail["calls"], [{"method":"POST","status":201},
                                               {"method":"GET","status":200}])
            denied = server.get_failure_context(6)
            self.assertEqual(denied["diagnostics"]["response_format"], "html")
            self.assertEqual(denied["expected"], 202)
            self.assertEqual(denied["category"], "permission")
        for token in (b"identity unavailable", b"Forbidden", b"SampleCart", b"/cart"):
            self.assertNotIn(token, self.file.read_bytes())

    def test_wrong_target(self):
        raw = Path("examples/overview.html").read_bytes()
        run = ingest(self.db, raw.replace(b'href="#case1"', b'href="#case6"'), ".html", "c")
        self.assertIsNone(failures(self.db, run)[0]["expected"])
