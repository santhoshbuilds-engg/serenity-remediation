"""Operator-side evidence capture. MCP only reads the resulting summaries."""
import argparse
import json
import re
import subprocess
from collections import Counter
from datetime import datetime, timezone

from correlation import tag
from jenkins_import import connection, check_result, positive
from triage import connect

PATTERNS = {
    "timeout": r"timed out|timeoutexception|upstream timeout",
    "connection_refused": r"connection refused",
    "memory_pressure": r"outofmemoryerror|oomkilled",
    "access_denied": r"access denied|forbidden",
    "authentication": r"unauthorized|invalid token",
}


def kubectl(*args):
    return subprocess.run(["kubectl", "--request-timeout=12s", *args], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20).stdout


def summarize(items, container, start, end, logs):
    signals = Counter()
    images = set()
    missing = unhealthy = restarts = sampled = 0
    for pod in items[:10]:
        statuses = pod.get("status", {}).get("containerStatuses", [])
        status = next((s for s in statuses if s["name"] == container), None)
        if not status:
            missing += 1
            continue
        unhealthy += int(not status.get("ready"))
        restarts += status["restartCount"]
        image = status.get("imageID") or status.get("image")
        if image:
            images.add(tag(image))
        try:
            lines = logs(pod["metadata"]["name"]).decode(errors="replace").splitlines()
        except subprocess.SubprocessError:
            continue
        sampled += 1
        for line in lines:
            timestamp, _, body = line.partition(" ")
            try:
                when = datetime.fromisoformat(timestamp)
                if not start <= when <= end:
                    continue
            except (ValueError, TypeError):
                continue
            for label, pattern in PATTERNS.items():
                if re.search(pattern, body, re.I):
                    signals[label] += 1
    return dict(matched_pods=len(items), inspected=min(len(items), 10),
                missing_container=missing, unready_now=unhealthy, lifetime_restarts=restarts,
                image_fingerprints=sorted(i[:16] for i in images), log_samples=sampled,
                build_window_signals=dict(signals))


def capture(db, run, service, context, namespace, selector, container, cli=kubectl):
    if not all(v.strip() for v in (service, context, namespace, selector, container)):
        raise ValueError("Empty target")
    row = db.execute("""SELECT job, number, service FROM builds JOIN run_context USING(run)
                        WHERE run=?""", (run,)).fetchone()
    if not row or tag(service) != row["service"]:
        raise ValueError("Expected scoped Jenkins run for this service")
    base, job, fetch = connection()
    if tag(base + job) != row["job"]:
        raise ValueError("Wrong Jenkins job")
    number = row["number"]
    info = json.loads(fetch(f"{job}/{number}/api/json?tree=number,building,result,timestamp,duration"))
    if positive(info["number"]) != number or info["building"] is not False:
        raise ValueError("Expected completed build")
    check_result(info)
    start_ms = positive(info["timestamp"])
    end_ms = start_ms + positive(info["duration"])
    start, end = [datetime.fromtimestamp(t / 1000, timezone.utc) for t in (start_ms, end_ms)]
    flags = [f"--context={context}", f"--namespace={namespace}"]
    items = json.loads(cli(*flags, "get", "pods", f"--selector={selector}", "-o", "json"))["items"]

    def logs(name):
        return cli(*flags, "logs", f"pod/{name}", f"--container={container}", "--timestamps",
                   f"--since-time={start.isoformat()}", "--limit-bytes=262144")

    data = summarize(items, container, start, end, logs)
    data.update(build=number, build_result=info["result"], start=start.isoformat(),
                end=end.isoformat(), captured=datetime.now(timezone.utc).isoformat())
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS runtime(run INTEGER PRIMARY KEY, data TEXT)")
        db.execute("INSERT OR REPLACE INTO runtime VALUES(?,?)", (run, json.dumps(data)))
    return data


def investigate(db, failure):
    row = db.execute("""SELECT f.run, d.data FROM failures f LEFT JOIN diagnostics d
                        ON d.failure=f.id WHERE f.id=?""", (failure,)).fetchone()
    if not row:
        raise ValueError("Unknown failure")
    diagnosis = json.loads(row["data"] or "{}").get("diagnosis")
    result = dict(failure=failure, run=row["run"], diagnosis=diagnosis, status="missing_snapshot")
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='runtime'").fetchone():
        return result
    entry = db.execute("SELECT data FROM runtime WHERE run=?", (row["run"],)).fetchone()
    if not entry:
        return result
    evidence = json.loads(entry[0])
    checks = []
    signals = evidence["build_window_signals"]
    if signals.keys() & {"timeout", "connection_refused"}:
        checks.append("Compare request timing with dependency availability.")
    if "memory_pressure" in signals:
        checks.append("Check historical memory metrics and termination events.")
    if signals.keys() & {"authentication", "access_denied"}:
        checks.append("Check which identity and authorization layer handled the request.")
    if len(evidence["image_fingerprints"]) > 1:
        checks.append("Check rollout history for mixed versions during the build.")
    if evidence["unready_now"] or evidence["lifetime_restarts"]:
        checks.append("Compare pod event timestamps with the build window.")
    return dict(result, status="captured", runtime=evidence, checks=checks,
                caution="Pod state is current at capture. Logs are sampled across the service. "
                        "Verify request correlation before attributing a cause.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=int)
    for key in ("service", "context", "namespace", "selector", "container"):
        parser.add_argument("--"+key, required=True)
    parser.add_argument("--db", default=".triage.db")
    args = vars(parser.parse_args())
    db = connect(args.pop("db"))
    print(json.dumps(capture(db, **args), indent=2))
