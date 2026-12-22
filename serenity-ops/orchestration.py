"""Post-import workflow. Cluster targets come only from trusted local configuration."""
import json
import os
import tempfile
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from correlation import correlate, tag
from retrieval import retrieve
from runtime_evidence import capture, investigate


def collect_once(db, run, service, config):
    if not db.execute("SELECT 1 FROM failures WHERE run=?", (run,)).fetchone():
        return "no_findings"
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='runtime'").fetchone():
        if db.execute("SELECT 1 FROM runtime WHERE run=?", (run,)).fetchone():
            return "cached"
    job = db.execute("SELECT job FROM builds WHERE run=?", (run,)).fetchone()
    if not job:
        return "no_build"
    if not config:
        return "not_configured"
    try:
        target = json.loads(Path(config).read_text(encoding="utf8")).get(service)
        if not target or tag(target["job_url"].rstrip("/")) != job[0]:
            return "target_mismatch"
        capture(db, run, service, **{k: target[k] for k in
                                    ("context", "namespace", "selector", "container")})
        return "captured"
    except Exception:
        # Never include transport errors, command arguments or credentials in reports.
        return "collection_failed"


def report(db, run, *, runtime=True):
    summary = correlate(db, run)
    if summary["status"] == "missing_context":
        raise ValueError("Scoped run required")
    batch = db.execute("SELECT batch FROM run_context WHERE run=?", (run,)).fetchone()[0]
    services = {}
    runs = []
    tracked = db.execute("SELECT 1 FROM sqlite_master WHERE name='performance'").fetchone()
    for item in db.execute("""SELECT c.run,c.service,b.number FROM run_context c
            LEFT JOIN builds b USING(run) WHERE c.batch=? ORDER BY c.run""", (batch,)):
        rid = item["run"]
        label = services.setdefault(item["service"], f"service-{len(services)+1}")
        ids = [r[0] for r in db.execute("SELECT id FROM failures WHERE run=? ORDER BY id", (rid,))]
        entry = dict(run=rid, service=label, build=item["number"], findings=len(ids),
                     coverage="no_findings", cases=[])
        if tracked:
            saved = db.execute("SELECT decision FROM performance WHERE run=?", (rid,)).fetchone()
            if saved:
                entry["scheduling"] = json.loads(saved[0])
        runs.append(entry)
        if not ids:
            continue
        first = investigate(db, ids[0]) if runtime else {}
        snapshot = first.get("runtime")
        if snapshot:
            entry["runtime"] = snapshot
            entry["checks"] = first["checks"]
            entry["coverage"] = ("sampled" if snapshot["matched_pods"] and
                                 snapshot["log_samples"] == snapshot["matched_pods"] else "partial")
        else:
            entry["coverage"] = "missing_snapshot"
        for fid in ids:
            detail = db.execute("SELECT data FROM diagnostics WHERE failure=?", (fid,)).fetchone()
            diagnosis = json.loads(detail[0]).get("diagnosis") if detail else None
            entry["cases"].append(dict(failure=fid, diagnosis=diagnosis,
                                       history=retrieve(db, fid, limit=3)))
    return dict(runtime_enabled=runtime, generated=datetime.now(timezone.utc).isoformat(), summary=summary, runs=runs)


def render(data):
    s = data["summary"]
    parts = ["""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Regression investigation</title><style>
body{font:16px/1.55 system-ui;color:#173044;background:#f3f7fa;margin:4% auto;max-width:980px;padding:0 16px}
section,details{background:white;padding:14px;border-radius:10px;margin:10px 0}
section{border-left:4px solid #137b76}summary{cursor:pointer;font-weight:600}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#edf4f6;padding:12px}
small{color:#486475}h2{font-size:19px}</style><h1>Regression investigation</h1>""",
             f"<small>{escape(data['generated'])}</small>",
             f"<h2>{s['services']} services · {s['findings']} findings · {len(s['groups'])} shared patterns</h2>",
             "<p>Includes retries and all imports received so far. Shared symptoms and prior fixes are leads. "
             "</p>"]
    if data.get("runtime_enabled", True):
        parts.append("<p>Pod state reflects capture time. Sampled log signals cover the build window.</p>")

    def block(value):
        return "<pre>" + escape(json.dumps(value, indent=2)) + "</pre>"

    for group in s["groups"]:
        parts.append(f"<details><summary>{escape(group['hypothesis'])} · {group['service_count']} services</summary>"
                     + block(group) + "</details>")
    for item in data["runs"]:
        parts.append(f"<section><h2>{item['service']} · Run {item['run']} · Build {item['build'] or '—'}</h2>"
                     f"{item['findings']} findings")
        if data.get("runtime_enabled", True):
            parts.append(f" · Runtime evidence: {item['coverage']}")
        if "scheduling" in item:
            decision = item["scheduling"]
            if decision["retry_skipped"]:
                parts.append("<p>Retry skipped. " + escape(decision["retry_skipped"]) + "</p>")
            if decision["possible_flakes"]:
                parts.append("<p>Possible flaky tests. Review prior retry outcomes.</p>")
            parts.append("<details><summary>Scheduling evidence</summary>" + block(decision) + "</details>")
        if "runtime" in item:
            parts.extend("<p>" + escape(check) + "</p>" for check in item["checks"])
            parts.append("<details><summary>Runtime snapshot</summary>" + block(item["runtime"]) + "</details>")
        for case in item["cases"]:
            d = case["diagnosis"] or {}
            h = case["history"]
            parts.append(f"<details><summary>#{case['failure']} · {escape(d.get('hypothesis','unknown'))}"
                         f" · {escape(h['status'])}</summary><p>{escape(d.get('next_check','Review locally.'))}</p>"
                         + block(case) + "</details>")
        parts.append("</section>")
    return "".join(parts)


def automate(db, run, service, config=None, directory="reports", *, runtime=True):
    row = db.execute("SELECT service,batch FROM run_context WHERE run=?", (run,)).fetchone()
    if not row or row["service"] != tag(service):
        raise ValueError("Service does not match the imported run")
    status = collect_once(db, run, service, config) if runtime else "disabled"
    folder = Path(directory)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination = folder / (row["batch"] + ".html")
    # Serialize publication for imports sharing this SQLite database.
    with db:
        db.execute("BEGIN IMMEDIATE")
        content = render(report(db, run, runtime=runtime))
        with tempfile.NamedTemporaryFile(dir=folder, delete=False, mode="w", encoding="utf8") as f:
            try:
                f.write(content)
                f.close()
                os.replace(f.name, destination)
            finally:
                Path(f.name).unlink(missing_ok=True)
    return status, destination
