"""Read-only comparison of explicitly scoped regression imports."""
import hashlib
import json
from collections import Counter, defaultdict


def tag(label):
    return hashlib.sha256(label.strip().encode()).hexdigest()


def add_options(parser):
    parser.add_argument("--batch", help="Unique project/environment/regression ID")
    parser.add_argument("--service", help="Stable service label for this report")


def correlate(db, run):
    if not db.execute("SELECT 1 FROM runs WHERE id=?", (run,)).fetchone():
        raise ValueError("Unknown run")
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='run_context'").fetchone():
        return {"status": "missing_context", "groups": []}
    meta = db.execute("SELECT batch FROM run_context WHERE run=?", (run,)).fetchone()
    if not meta:
        return {"status": "missing_context", "groups": []}
    rows = db.execute("""
        SELECT c.service, c.run, f.id, f.actual, d.data
        FROM run_context c LEFT JOIN failures f ON f.run=c.run
        LEFT JOIN diagnostics d ON d.failure=f.id
        WHERE c.batch=? ORDER BY c.run, f.id
    """, (meta["batch"],))
    services = {}
    groups = defaultdict(list)
    excluded = Counter()
    total = 0
    for row in rows:
        service = services.setdefault(row["service"], f"service-{len(services)+1}")
        if row["id"] is None:
            continue
        total += 1
        diagnosis = json.loads(row["data"] or "{}").get("diagnosis") or {}
        strength = diagnosis.get("evidence_strength", "missing")
        if strength != "supported" or diagnosis["hypothesis"] == "unknown":
            excluded[strength] += 1
            continue
        # Expected codes may differ even when a shared authentication check fails.
        signals = tuple(sorted(e for e in diagnosis["evidence"]
                               if not e.startswith(("http_", "expected_http_"))))
        if not signals:
            excluded["status_only"] += 1
            continue
        key = (diagnosis["hypothesis"], row["actual"], signals)
        groups[key].append((service, row["run"], row["id"]))

    candidates = []
    for (hypothesis, status, reasons), matches in groups.items():
        counts = Counter(service for service, _, _ in matches)
        if len(counts) < 2:
            excluded["single_service"] += len(matches)
            continue
        # Keep one example per service before applying the output cap.
        examples = {}
        for service, source, failure in matches:
            examples.setdefault(service, dict(service=service, run=source, failure=failure))
        candidates.append(dict(hypothesis=hypothesis, http=status, signals=list(reasons),
                               findings=len(matches), service_count=len(counts),
                               examples=[dict(entry, findings=counts[name])
                                         for name, entry in list(examples.items())[:50]]))
    candidates.sort(key=lambda g: (-g["service_count"], -g["findings"], g["hypothesis"]))
    return dict(status="compared" if len(services) > 1 else "need_more_services",
                services=len(services), findings=total, excluded=dict(excluded),
                groups=candidates, interpretation="Shared symptoms only. Check timing and shared dependencies before assigning cause.")
