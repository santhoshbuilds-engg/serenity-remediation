"""History from scheduler-controlled batches only."""
import json
import re
from statistics import median

from correlation import tag


def scope(job, plan, feature):
    return tag(json.dumps([job, plan["environment"], feature, plan["tags"], plan["threads"]]))


def policy(values):
    if not isinstance(values, list) or any(
            not isinstance(v, str) or not re.fullmatch("[0-9a-f]{64}", v) for v in values):
        raise ValueError("Expected a list of reviewed failure signatures")
    return sorted(set(values))


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS performance(
        scope TEXT, batch TEXT, attempt INTEGER, run INTEGER UNIQUE,
        duration INTEGER, rate REAL, decision TEXT, PRIMARY KEY(scope,batch,attempt))""")


def baseline(db, key, batch, threshold):
    rows = db.execute("""SELECT duration, rate FROM performance
        WHERE scope=? AND batch<>? AND attempt=1 AND rate IS NOT NULL
        ORDER BY run DESC LIMIT 10""", (key, batch)).fetchall()
    durations = [r["duration"] for r in rows if r["duration"]]
    return dict(samples=len(rows), below_gate=sum(r["rate"] < threshold for r in rows),
                median_ms=median(durations) if durations else None)


def priority(entry):
    stats = entry.get("history", {})
    risk = stats.get("below_gate", 0) / max(1, stats.get("samples", 0))
    return (entry["status"] != "retry", -risk, -(stats.get("median_ms") or 0))


def assess(db, key, batch, run, fail_count, reviewed):
    cases = db.execute("""SELECT f.id,f.signature,c.identity,c.result FROM failures f
        LEFT JOIN cases c ON f.id=c.failure AND f.run=c.run WHERE f.run=?""", (run,)).fetchall()
    trusted = bool(cases) and len(cases) == fail_count
    signals = []
    for case in cases:
        if not case["identity"] or case["result"] not in ("FAILED", "FAILURE", "ERROR"):
            trusted = False
            continue
        rows = db.execute("""
            WITH recent AS (
                SELECT * FROM performance WHERE scope=? AND batch<>? AND attempt=1
                ORDER BY run DESC LIMIT 10)
            SELECT a.signature AS original, y.result, b.signature AS repeated
            FROM recent p
            LEFT JOIN performance q ON q.scope=p.scope AND q.batch=p.batch AND q.attempt=2
            LEFT JOIN cases x ON x.run=p.run AND x.identity=? AND x.result IN ('FAILED','FAILURE','ERROR')
            LEFT JOIN failures a ON a.id=x.failure
            LEFT JOIN cases y ON y.run=q.run AND y.identity=x.identity
            LEFT JOIN failures b ON b.id=y.failure
            ORDER BY p.run DESC
        """, (key, batch, case["identity"])).fetchall()
        flips = sum(r["result"] in ("SUCCESS", "PASS", "PASSED") for r in rows)
        repeats = sum(r["original"] == case["signature"] == r["repeated"]
                      and r["result"] in ("FAILED", "FAILURE", "ERROR") for r in rows[:3])
        if flips >= 2:
            signals.append(dict(failure=case["id"], fail_then_pass=flips))
        if flips or repeats != 3 or case["signature"] not in reviewed:
            trusted = False
    return trusted, signals


def remember(db, key, batch, number, run, duration, rate, decision):
    with db:
        db.execute("""INSERT OR REPLACE INTO performance VALUES(?,?,?,?,?,?,?)""",
                   (key, batch, number, run, duration, rate, json.dumps(decision)))
