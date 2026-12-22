"""Local report ingestion. Only derived, allowlisted fields cross the storage boundary."""
import argparse
import csv
import hashlib
import io
import json
import re
import sqlite3
from pathlib import Path

from correlation import add_options, tag
from details import overview
from diagnosis import diagnose
from verification import SCHEMA, index_case

LIMIT = 16_000_000
csv.field_size_limit(LIMIT)
GUIDE = {
    "authentication": "Check the test identity, token lifetime and target environment.",
    "permission": "Compare required scopes with effective access and gateway decisions.",
    "request": "Check fixture relationships and required fields against the contract.",
    "assertion": "Compare the asserted field with the versioned response contract.",
    "upstream": "Correlate failures with dependency health during the test window.",
    "unknown": "Inspect the original evidence locally before assigning ownership.",
}


def code(value):
    match = re.fullmatch(r"(?:HTTP\s*)?([1-5]\d\d)(?:\.0)?", str(value).strip(), re.I)
    return int(match[1]) if match else None


def normalize(row):
    result = str(row["result"]).strip().upper()
    if result in {"PASS", "SUCCESS", "PASSED", "SKIPPED", "PENDING", "IGNORED"}:
        return None
    if result not in {"ERROR", "FAILURE", "FAILED", "REGRESSION", "COMPROMISED", "FINDING"}:
        raise ValueError("Unsupported outcome")
    actual = code(row.get("actual")) or code(row.get("api_status_code"))
    expected = code(row.get("expected"))
    method = str(row.get("api_method", "")).upper().strip()
    if method not in {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"}:
        method = None
    kind = "unknown"
    if actual and actual != expected:
        kind = {401: "authentication", 403: "permission", 400: "request",
                422: "request"}.get(actual, "unknown")
        if actual >= 500:
            kind = "upstream"
    if (actual and actual < 300 or actual == expected and actual or
            "assertion" in str(row.get("error_type", "")).lower() and not actual):
        kind = "assertion"
    identity = [row.get(k) for k in ("story_class", "test_name", "title", "failing_step")]
    if not any(identity[:3]):
        raise ValueError("Missing test identity")
    key = hashlib.sha256(json.dumps([identity, method, expected, actual, kind]).encode()).hexdigest()
    return dict(signature=key, result=result,
                method=method, expected=expected, actual=actual, category=kind)


def table_rows(table):
    headers = [re.sub(r"\W+", "_", str(v).strip().lower()) for v in next(table, [])]
    if "result" not in headers or len(set(headers)) != len(headers):
        raise ValueError("Missing result or duplicate columns")
    for row in table:
        if any(row):
            yield dict(zip(headers, row, strict=True))


def read_report(raw, suffix):
    if len(raw) > LIMIT:
        raise ValueError("Report exceeds size limit")
    if suffix == ".xlsx":
        from zipfile import ZipFile
        from openpyxl import load_workbook
        with ZipFile(io.BytesIO(raw)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 4 * LIMIT:
                raise ValueError("Workbook exceeds size limit")
        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True, keep_links=False)
        try:
            sheet = book["serenity_failures"] if "serenity_failures" in book else book.active
            yield from table_rows(sheet.values)
        finally:
            book.close()
        return
    text = raw.decode("utf-8-sig")
    if suffix == ".csv":
        yield from table_rows(csv.reader(io.StringIO(text, newline=""), strict=True))
    elif suffix == ".html":
        yield from overview(text, code)
    elif suffix == ".json":
        data = json.loads(text)
        for item in data if isinstance(data, list) else [data]:
            row = dict(item)
            row.setdefault("test_name", item.get("name"))
            for step in reversed(item.get("testSteps", [])):
                if step.get("result") in ("ERROR", "FAILURE", "FAILED"):
                    row["failing_step"] = step.get("description")
                    rest = step.get("restQuery") or {}
                    row.setdefault("response_body", rest.get("responseBody"))
                    row.setdefault("api_method", rest.get("method"))
                    row.setdefault("api_status_code", rest.get("statusCode"))
                    break
            yield row
    else:
        raise ValueError("Unsupported format")


def connect(path=".triage.db"):
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA + """
    CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, digest TEXT UNIQUE, rows_seen INTEGER);
    CREATE TABLE IF NOT EXISTS failures(id INTEGER PRIMARY KEY, run INTEGER, signature TEXT,
        result TEXT, method TEXT, expected INTEGER, actual INTEGER, category TEXT);
    CREATE TABLE IF NOT EXISTS run_context(run INTEGER PRIMARY KEY, batch TEXT, service TEXT);
    CREATE INDEX IF NOT EXISTS by_batch ON run_context(batch,run);
    CREATE INDEX IF NOT EXISTS by_run ON failures(run);
    CREATE TABLE IF NOT EXISTS diagnostics(failure INTEGER PRIMARY KEY, data TEXT);
    CREATE INDEX IF NOT EXISTS by_signature ON failures(signature,run);
    CREATE TABLE IF NOT EXISTS fixes(failure INTEGER PRIMARY KEY, note TEXT);
    CREATE TABLE IF NOT EXISTS outcomes(failure INTEGER PRIMARY KEY, outcome TEXT NOT NULL);
    """)
    return db


def ingest(db, raw, suffix, scope, *, batch=None, service=None, jenkins=False):
    if jenkins:
        job, number = scope.rsplit("/", 1)
    if batch is not None or service is not None:
        if not (batch and service and batch.strip() and service.strip()):
            raise ValueError("Provide both batch and service")
        scope = json.dumps([scope, tag(batch), tag(service)])
    if jenkins:
        scope = "jenkins-v1:" + scope
    digest = hashlib.sha256(scope.encode()+b"\0"+raw).hexdigest()
    with db:
        cursor = db.execute("INSERT OR IGNORE INTO runs VALUES(NULL,?,0)", (digest,))
        if not cursor.rowcount:
            return db.execute("SELECT id FROM runs WHERE digest=?", (digest,)).fetchone()[0]
        run = cursor.lastrowid
        if batch:
            db.execute("INSERT INTO run_context VALUES(?,?,?)", (run, tag(batch), tag(service)))
        if jenkins:
            db.execute("INSERT INTO builds VALUES(?,?,?)", (run, tag(job), int(number)))
        count = 0
        for count, row in enumerate(read_report(raw, suffix), 1):
            if count > 50000:
                raise ValueError("Row limit exceeded")
            item = normalize(row)
            if item:
                inserted = db.execute("""INSERT INTO failures VALUES(NULL,:run,:signature,:result,
                           :method,:expected,:actual,:category)""", dict(item, run=run))
                detail = row.get("diagnostics", {}) if suffix == ".html" else {}
                reported = code(row.get("api_status_code"))
                conflict = reported is not None and reported != item["actual"]
                detail["diagnosis"] = diagnose(row, item, detail, conflict)
                db.execute("INSERT INTO diagnostics VALUES(?,?)",
                           (inserted.lastrowid, json.dumps(detail)))
            if jenkins:
                index_case(db, run, row, inserted.lastrowid if item else None)
        db.execute("UPDATE runs SET rows_seen=? WHERE id=?", (count, run))
    return run


def failures(db, run, offset=0):
    rows = db.execute("""SELECT f.*, d.data FROM failures f LEFT JOIN diagnostics d
                       ON d.failure=f.id WHERE f.run=? ORDER BY f.id LIMIT 100 OFFSET ?""",
                      (run, max(0, offset)))
    page = []
    for row in rows:
        row = dict(row)
        diagnosis = json.loads(row.pop("data") or "{}").get("diagnosis")
        check = diagnosis["next_check"] if diagnosis else GUIDE[row["category"]]
        page.append(dict(row, diagnosis=diagnosis, next_check=check))
    return page


def history(db, failure):
    return [dict(r) for r in db.execute("""
        SELECT prior.run, prior.id, fixes.note AS human_note FROM failures current
        JOIN failures prior ON prior.signature=current.signature AND prior.run<current.run
        LEFT JOIN fixes ON fixes.failure=prior.id WHERE current.id=?
        ORDER BY prior.run DESC LIMIT 5""", (failure,))]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    parser.add_argument("--scope", required=True, help="unique build or execution identifier")
    parser.add_argument("--db", default=".triage.db")
    add_options(parser)
    args = parser.parse_args()
    with args.report.open("rb") as stream:
        content = stream.read(LIMIT+1)
    database = connect(args.db)
    run_id = ingest(database, content, args.report.suffix.lower(), args.scope,
                    batch=args.batch, service=args.service)
    print(json.dumps(dict(run=run_id, first_page=failures(database, run_id)), indent=2))
