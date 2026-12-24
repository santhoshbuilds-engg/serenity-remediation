"""Single-controller Jenkins regression scheduler. No cluster access."""
import argparse
import json
import os
import re
import ssl
import sys
import time
from collections import Counter
from urllib.parse import urlsplit

import httpx

from correlation import tag
from jenkins_import import MissingResource, connection, path, positive
from orchestration import automate
from optimization import assess, baseline, initialize, policy, priority, remember, scope
from triage import connect, ingest


def submit(url, params):
    with httpx.Client(verify=ssl.create_default_context(cafile=os.getenv("JENKINS_CA")),
                      auth=(os.environ["JENKINS_USER"], os.environ["JENKINS_TOKEN"]),
                      timeout=30, follow_redirects=False) as client:
        response = client.post(url + "/buildWithParameters", data=params)
    location = urlsplit(response.headers.get("Location", ""))
    match = re.fullmatch(r".*/queue/item/([0-9]+)/?", location.path)
    if response.status_code != 201 or not match:
        raise RuntimeError("Unconfirmed submission. Check Jenkins before resuming.")
    return positive(int(match[1]))


def capacity(fetch, prefix, reserved):
    payload = json.loads(fetch("/computer/api/json?tree=computer[displayName,offline,"
                               "temporarilyOffline,executors[currentExecutable[url]]]"))
    free = {}
    for node in payload["computer"]:
        name = node["displayName"]
        if (not name.startswith(prefix) or name in {"master", "Built-In Node"}
                or node.get("offline") is not False or node.get("temporarilyOffline") is not False):
            continue
        idle = sum(e.get("currentExecutable", True) is None for e in node["executors"])
        free[name] = max(0, idle - reserved[tag(name)])
    return free


def pass_rate(data):
    passed, failed = data["passCount"], data["failCount"]
    if any(type(n) is not int or n < 0 for n in (passed, failed)) or not passed + failed:
        return None
    return 100 * passed / (passed + failed)


def cycle(db, plan, api, post=submit):
    base, job, fetch = api
    batch = tag(plan["batch"])
    features = plan["features"]
    artifact = os.environ["REPORT_ARTIFACT"]
    fingerprint_inputs = [plan, base, job, artifact]
    if os.getenv("SERENITY_COMPACT_ZIP") == "1":
        fingerprint_inputs.append("compact-zip-v1")
    fingerprint = tag(json.dumps(fingerprint_inputs, sort_keys=True))
    db.execute("CREATE TABLE IF NOT EXISTS schedules(batch TEXT PRIMARY KEY, plan TEXT, state TEXT)")
    row = db.execute("SELECT plan,state FROM schedules WHERE batch=?", (batch,)).fetchone()
    if row and row["plan"] != fingerprint:
        raise ValueError("Batch already belongs to another plan")
    state = json.loads(row["state"]) if row else [dict(status="pending", attempts=[]) for _ in features]
    initialize(db)
    if not row:
        for feature, entry in zip(features, state):
            entry["history"] = baseline(db, scope(base+job, plan, feature), batch, plan["threshold"])
    previous = row["state"] if row else None

    def save():
        nonlocal previous
        data = json.dumps(state)
        with db:
            if previous is None:
                db.execute("INSERT INTO schedules VALUES(?,?,?)", (batch, fingerprint, data))
            elif not db.execute("UPDATE schedules SET state=? WHERE batch=? AND state=?",
                                (data, batch, previous)).rowcount:
                raise RuntimeError("Concurrent scheduler detected")
        previous = data

    if previous is None:
        save()
    for feature, entry in zip(features, state):
        if entry["status"] == "submitting":
            raise RuntimeError("Unconfirmed submission. Inspect Jenkins before recovery.")
        if entry["status"] != "active":
            continue
        attempt = entry["attempts"][-1]
        queue = attempt["queue"]
        if "build" not in attempt:
            item = json.loads(fetch(f"/queue/item/{queue}/api/json?tree=id,cancelled,executable[number]"))
            if positive(item["id"]) != queue:
                raise ValueError("Unexpected queue ID")
            if item.get("cancelled"):
                entry["status"] = "cancelled"
                save()
                continue
            if not item.get("executable"):
                continue
            attempt["build"] = positive(item["executable"]["number"])
            save()
        root = f"{job}/{attempt['build']}"
        info = json.loads(fetch(root+"/api/json?tree=number,queueId,building,result,duration"))
        if positive(info["queueId"]) != queue or positive(info["number"]) != attempt["build"]:
            raise ValueError("Build identity mismatch")
        if info["building"] is not False or not info["result"]:
            continue
        if info["result"] not in ("SUCCESS", "FAILURE", "UNSTABLE"):
            entry["status"] = "interrupted"
            save()
            continue
        run = None
        try:
            raw = fetch(root+"/artifact/"+"/".join(path(artifact)))
            if os.getenv("SERENITY_COMPACT_ZIP") == "1":
                from compact_archive import import_archive
                run = import_archive(db, raw, scope=base+root, batch=plan["batch"], service=feature,
                                     bundle_dir=os.getenv("TRIAGE_BUNDLES", ".failure-bundles"))["run"]
            else:
                run = ingest(db, raw, "."+artifact.split(".")[-1].lower(), base+root,
                             batch=plan["batch"], service=feature, jenkins=True)
        except MissingResource:
            attempt["artifact_missing"] = True
        try:
            junit = json.loads(fetch(root+"/testReport/api/json?tree=passCount,failCount"))
            rate = pass_rate(junit)
        except MissingResource:
            rate = None
        duration = info.get("duration")
        if type(duration) is not int or duration <= 0:
            duration = None
        attempt.update(run=run, rate=rate, result=info["result"], duration_ms=duration)
        if rate is None:
            entry["status"] = "no_tests"
        elif rate < plan["threshold"]:
            entry["status"] = "retry" if len(entry["attempts"]) == 1 else "failed"
        elif run is None:
            entry["status"] = "missing_report"
        else:
            entry["status"] = "passed" if info["result"] != "FAILURE" else "build_failed"
        if run is not None:
            key = scope(base+job, plan, feature)
            skip, flaky = assess(db, key, batch, run, junit["failCount"] if rate is not None else None,
                                 plan.get("skip_signatures", []))
            if skip and entry["status"] == "retry":
                entry["status"] = "failed"
                attempt["retry_skipped"] = "reviewed signatures repeated on three prior retries"
            attempt["possible_flakes"] = flaky
            decision = dict(history=entry.get("history"), status=entry["status"],
                            possible_flakes=flaky, retry_skipped=attempt.get("retry_skipped"))
            remember(db, key, batch, len(entry["attempts"]), run, duration, rate, decision)
            _, output = automate(db, run, feature, directory=os.getenv("TRIAGE_REPORTS", "reports"),
                                 runtime=False)
            print("Investigation", output, file=sys.stderr)
        save()

    active = [e["attempts"][-1] for e in state if e["status"] == "active"]
    waiting = [i for status in ("retry", "pending") for i,e in enumerate(state) if e["status"] == status]
    waiting.sort(key=lambda i: priority(state[i]))
    slots = plan["parallel"] - len(active)
    if waiting and slots > 0:
        free = capacity(fetch, plan["prefix"], Counter(a["node"] for a in active if "build" not in a))
        for i in waiting[:slots]:
            if not any(free.values()):
                break
            node = max(free, key=free.get)
            free[node] -= 1
            entry = state[i]
            entry["status"] = "submitting"
            entry["attempts"].append(dict(node=tag(node)))
            save()
            params = dict(feature=features[i], testEnv=plan["environment"], jenkinsNode=node,
                          Parallel_Threads=str(plan["threads"]), tags=plan["tags"])
            entry["attempts"][-1]["queue"] = positive(post(base+job, params))
            entry["status"] = "active"
            save()
    return state


def main():
    parser = argparse.ArgumentParser()
    for name in ("batch", "environment", "prefix"):
        parser.add_argument("--"+name, required=True)
    parser.add_argument("--features", nargs="+", required=True)
    parser.add_argument("--parallel", type=int, default=3)
    parser.add_argument("--threads", type=int, default=5)
    parser.add_argument("--threshold", type=float, default=90)
    parser.add_argument("--tags", default="")
    parser.add_argument("--timeout", type=int, default=5400)
    parser.add_argument("--poll", type=int, default=30)
    parser.add_argument("--skip-signature", action="append", default=[])
    args = vars(parser.parse_args())
    reviewed = policy(args.pop("skip_signature"))
    if reviewed:
        args["skip_signatures"] = reviewed
    timeout, poll = positive(args.pop("timeout")), positive(args.pop("poll"))
    labels = [*args["features"], args["batch"], args["environment"], args["prefix"]]
    if (any(not v.strip() or v != v.strip() for v in labels)
            or len(set(args["features"])) != len(args["features"])
            or not 0 < args["threshold"] <= 100 or min(args["parallel"], args["threads"]) < 1):
        parser.error("Invalid plan or duplicate feature")
    api = connection()
    path(os.environ["REPORT_ARTIFACT"])
    db = connect(os.getenv("TRIAGE_DB", ".triage.db"))
    deadline = time.monotonic()+timeout
    while time.monotonic() < deadline:
        state = cycle(db, args, api)
        print(json.dumps(state, indent=2), flush=True)
        if all(e["status"] not in ("active", "pending", "retry") for e in state):
            return int(any(e["status"] != "passed" for e in state))
        time.sleep(min(poll, max(0, deadline-time.monotonic())))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
