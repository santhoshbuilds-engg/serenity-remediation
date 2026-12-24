import json
import tempfile
import unittest
from pathlib import Path

from dashboard import read, summary
from triage import connect
from optimization import initialize


def fixture(db):
    initialize(db)
    db.execute("CREATE TABLE schedules(batch TEXT PRIMARY KEY, plan TEXT, state TEXT)")
    for i in range(1, 13):
        state = []
        for n in range(6):
            status = "failed" if n < i % 3 else "passed"
            if i == 12:
                status = ["passed","failed","passed","active","pending","retry"][n]
            attempts = [] if status == "pending" else [dict(build=100+i*6+n, node="hidden-node")]
            if status not in ("active","pending"):
                attempts[0].update(rate=98 if status=="passed" else 73, duration_ms=120000+n*30000)
            if n == 1:
                attempts.insert(0,dict(build=80))
            state.append(dict(status=status, attempts=attempts, history=dict(median_ms=150000)))
        db.execute("INSERT INTO schedules VALUES(?,?,?)",(f"{i:06d}abcdef123456","private",json.dumps(state)))
    for i in range(4):
        db.execute("INSERT INTO performance VALUES(?,?,?,?,?,?,?)",("scope",str(i//2),1+i%2,i+1,10,90,"{}"))
        db.execute("INSERT INTO cases VALUES(?,?,?,?)",(i+1,"example-test",None,"PASSED" if i%2 else "FAILED"))
    for i in range(3):
        db.execute("INSERT INTO fixes VALUES(?,?)",(i,"corrected-fixture"))
        db.execute("INSERT INTO outcomes VALUES(?,?)",(i,"resolved" if i else "failed"))
    db.execute("INSERT INTO verified VALUES(1,2)")
    db.commit()


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)

    def test_empty(self):
        self.assertFalse(any(summary(self.db).values()))

    def test_counts_and_privacy(self):
        fixture(self.db)
        data = summary(self.db)
        self.assertEqual(data["batches"][0]["done"],3)
        self.assertEqual(data["batches"][0]["passed"],2)
        self.assertEqual(data["services"][1]["attempts"],2)
        self.assertNotIn("hidden-node",str(data))
        self.assertNotIn("private",str(data))
        self.assertEqual(data["flakes"][0]["flips"],2)
        self.assertEqual(data["actions"][0],dict(action="corrected-fixture",resolved=2,total=3,jenkins=1))
        self.assertEqual(summary(self.db,"000001abcdef")["services"][0]["status"],"failed")

    def test_disk_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"snapshot.db"
            db = connect(path)
            fixture(db)
            db.close()
            before = path.read_bytes()
            self.assertEqual(len(read(path,None)["batches"]),12)
            self.assertEqual(before,path.read_bytes())
