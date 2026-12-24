"""Loopback-only dashboard for local regression snapshots."""
import argparse
import json
import os
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

OPEN = {"active", "retry", "submitting", "pending"}


def summary(db, selected=None):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    batches, services, flakes, actions = [], [], [], []
    if "schedules" in tables:
        for key, raw in db.execute("SELECT batch,state FROM schedules ORDER BY rowid DESC LIMIT 30"):
            state = json.loads(raw)
            done = sum(e["status"] not in OPEN for e in state)
            passed = sum(e["status"] == "passed" for e in state)
            batches.append(dict(id=key[:12], total=len(state), done=done, passed=passed))
            if selected == key[:12] or (not selected and len(batches) == 1):
                for i, entry in enumerate(state, 1):
                    attempts = entry["attempts"]
                    last = attempts[-1] if attempts else {}
                    services.append(dict(index=i, status=entry["status"], attempts=len(attempts),
                        build=last.get("build"), rate=last.get("rate"), duration=last.get("duration_ms"),
                        baseline=entry.get("history", {}).get("median_ms"),
                        skipped=bool(last.get("retry_skipped"))))
    if {"performance", "cases"} <= tables:
        flakes = [dict(test=k[:12], flips=n, retries=total) for k,n,total in db.execute("""
            SELECT x.identity, sum(y.result IN ('SUCCESS','PASS','PASSED')) AS flips, count(*)
            FROM performance a JOIN performance b ON b.scope=a.scope AND b.batch=a.batch
            JOIN cases x ON x.run=a.run JOIN cases y ON y.run=b.run AND y.identity=x.identity
            WHERE a.attempt=1 AND b.attempt=2 AND x.result IN ('ERROR','FAILED','FAILURE')
              AND y.result IN ('SUCCESS','PASS','PASSED','ERROR','FAILED','FAILURE')
            GROUP BY a.scope,x.identity HAVING flips>=2 ORDER BY flips DESC, x.identity LIMIT 10
        """)]
    if {"fixes", "outcomes", "verified"} <= tables:
        actions = [dict(action=a, resolved=n, total=t, jenkins=j) for a,n,t,j in db.execute("""
            SELECT note,sum(outcome='resolved'),count(*),count(v.rerun)
            FROM fixes JOIN outcomes USING(failure) LEFT JOIN verified v USING(failure)
            WHERE outcome IN ('resolved','failed') GROUP BY note ORDER BY count(*) DESC
        """)]
    return dict(batches=batches, services=services, flakes=flakes, actions=actions)


def read(path, selected):
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        return summary(db, selected)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Host") not in {f"127.0.0.1:{self.server.server_port}",
                                            f"localhost:{self.server.server_port}"}:
            return self.send_error(403)
        url = urlsplit(self.path)
        if url.path == "/":
            content = Path(__file__).with_suffix(".htm").read_bytes()
            mime = "text/html"
        elif url.path == "/data":
            try:
                key = parse_qs(url.query).get("batch", [None])[0]
                if getattr(self.server, "demo", False):
                    from test_dashboard import fixture
                    from triage import connect
                    with closing(connect(":memory:")) as db:
                        fixture(db)
                        data = summary(db, key)
                    data["demo"] = True
                else:
                    data = read(self.server.database, key)
                content = json.dumps(data).encode()
            except (sqlite3.Error, ValueError, KeyError, TypeError):
                return self.send_error(503, "Snapshot unavailable")
            mime = "application/json"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", mime+"; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=os.getenv("TRIAGE_DB", ".triage.db"))
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.database = args.db
        server.demo = args.demo
        print(f"Open http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()
