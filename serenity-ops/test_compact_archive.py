import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from compact_archive import import_archive
from regression import cycle
from triage import connect


def zip_data(entries):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, content in entries:
            archive.writestr(name, content)
    return out.getvalue()


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)
        self.outcome = json.dumps({"name":"example","testCaseName":"demo.Test","result":"FAILURE",
            "testSteps":[{"result":"FAILURE","restQuery":{"statusCode":401,
                                                        "responseBody":{"message":"unknown account"}}}]})
        self.name = "serenity/" + "a"*64 + ".json"

    def test_ingest_and_retry_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            data = zip_data([(self.name, self.outcome)])
            args = dict(scope="https://example.invalid/job/demo/42", service="cart", batch="batch", bundle_dir=folder)
            result = import_archive(self.db, data, **args)
            self.assertEqual(result["tests"], 1)
            self.assertEqual(import_archive(self.db, data, **args)["run"], result["run"])
            self.assertEqual(self.db.execute("SELECT number FROM builds").fetchone()[0], 42)
            self.assertEqual(self.db.execute("SELECT count(*) FROM cases").fetchone()[0], 1)

    def test_bad_paths_and_duplicate(self):
        with tempfile.TemporaryDirectory() as folder:
            args = dict(scope="https://example.invalid/job/demo/42", service="cart", batch="batch", bundle_dir=folder)
            for name in ("../outside", "/absolute", "C:/external", "folder\\item"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    import_archive(self.db, zip_data([(name,b"bad"),(self.name,self.outcome)]), **args)

    def test_runner_integration(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, REPORT_ARTIFACT="reports.zip",
                TRIAGE_REPORTS=folder, SERENITY_COMPACT_ZIP="1"):
            plan=dict(batch="batch",features=["cart"],environment="qa",prefix="agent",
                      threads=1,tags="",parallel=1,threshold=90)
            data = zip_data([(self.name, self.outcome)])
            def fetch(url):
                if url.startswith("/computer"):
                    return json.dumps({"computer":[{"displayName":"agent-1","offline":False,
                        "temporarilyOffline":False,"executors":[{"currentExecutable":None}]}]})
                if url.startswith("/queue"):
                    return '{"id":3,"executable":{"number":42}}'
                if "/artifact/" in url:
                    return data
                if "/testReport/" in url:
                    return '{"passCount":9,"failCount":1}'
                return '{"number":42,"queueId":3,"building":false,"result":"UNSTABLE","duration":10}'
            api=("https://example.invalid","/job/demo",fetch)
            cycle(self.db,plan,api,lambda *_:3)
            state=cycle(self.db,plan,api,lambda *_:self.fail("unexpected retry"))
            self.assertEqual(state[0]["status"],"passed")
            self.assertEqual(self.db.execute("SELECT count(*) FROM compact_results").fetchone()[0],1)
            self.assertEqual(len(list(Path(folder).glob("*.html"))),1)

class ScreenshotExportTests(unittest.TestCase):
    def test_export_and_tamper(self):
        from compact_serenity import import_directory
        from bundle_images import list_images, export_image
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            image=b"\x89PNG\r\n\x1a\nexample"
            (root/"ui.png").write_bytes(image)
            obj={"name":"test","result":"FAILED","testSteps":[
                {"result":"FAILED","screenshots":["ui.png"]}]}
            (root/("1"*64+".json")).write_text(json.dumps(obj))
            db=connect(":memory:")
            try:
                run=import_directory(db,root,"build","cart","batch",root/"bundles",max_images=1)["run"]
                item=list_images(db,run)[0]
                output=root/"copy.png"
                self.assertEqual(export_image(db,run,item["identity"],item["content"],root/"bundles",output),len(image))
                self.assertEqual(output.read_bytes(),image)
                (root/"bundles"/(item["content"]+item["suffix"])).write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    export_image(db,run,item["identity"],item["content"],root/"bundles",root/"bad.png")
            finally:
                db.close()
