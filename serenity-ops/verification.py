"""Bind a pending local action to one explicit Jenkins rerun."""
import json
from correlation import tag

SCHEMA = """
CREATE TABLE IF NOT EXISTS builds(run INTEGER PRIMARY KEY, job TEXT, number INTEGER);
CREATE TABLE IF NOT EXISTS cases(run INTEGER, identity TEXT, failure INTEGER, result TEXT,
    PRIMARY KEY(run, identity));
CREATE INDEX IF NOT EXISTS case_failure ON cases(failure);
CREATE TABLE IF NOT EXISTS verified(failure INTEGER PRIMARY KEY, rerun INTEGER);
"""


def index_case(db, run, row, failure):
    key = [row.get(k) for k in ("story_class", "test_name")]
    if not all(isinstance(v, str) and v.strip() for v in key):
        return
    result = str(row["result"]).strip().upper()
    db.execute("""INSERT INTO cases VALUES(?,?,?,?)
                  ON CONFLICT(run,identity) DO UPDATE SET result='AMBIGUOUS'""",
               (run, tag(json.dumps(key)), failure, result))


def verify(db, failure, rerun):
    with db:
        db.execute("BEGIN IMMEDIATE")
        match = db.execute("""
            SELECT target.result, f.signature, repeated.signature AS later
            FROM failures f JOIN fixes x ON x.failure=f.id
            JOIN cases original ON original.failure=f.id AND original.run=f.run
            JOIN builds a ON a.run=f.run
            JOIN builds b ON b.run=? AND b.job=a.job AND b.number>a.number
            JOIN run_context p ON p.run=a.run
            JOIN run_context q ON q.run=b.run AND q.batch=p.batch AND q.service=p.service
            JOIN cases target ON target.run=b.run AND target.identity=original.identity
            LEFT JOIN failures repeated ON repeated.id=target.failure
            WHERE f.id=? AND original.result!='AMBIGUOUS'
        """, (rerun, failure)).fetchone()
        if not match:
            return "no_verified_match"
        if match["result"] in {"PASS", "PASSED", "SUCCESS"}:
            outcome = "resolved"
        elif (match["result"] in {"FAILURE", "FAILED", "ERROR", "REGRESSION"}
              and match["signature"] == match["later"]):
            outcome = "failed"
        else:
            return "inconclusive"
        saved = db.execute("INSERT OR IGNORE INTO outcomes VALUES(?,?)", (failure, outcome))
        if not saved.rowcount:
            return "already_final"
        db.execute("INSERT INTO verified VALUES(?,?)", (failure, rerun))
        return outcome
