"""Opt-in local MCP server for one configured Jenkins suite."""
import asyncio
import json
import os
import re
import threading
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from correlation import tag
from jenkins_import import connection, path
from orchestration import report
from optimization import policy
from regression import cycle
from triage import connect

mcp = FastMCP("Jenkins regression control")
lock = threading.RLock()
worker = None
current = None
last = None
OPEN = {"active", "submitting", "pending", "retry"}


def settings():
    cfg = json.loads(Path(os.environ["TRIAGE_SUITE"]).read_text(encoding="utf8"))
    features = cfg["features"]
    if not isinstance(features, list) or not features:
        raise ValueError("Configure a nonempty feature list")
    for value in [cfg["environment"], cfg["prefix"], *features]:
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            raise ValueError("Invalid suite label")
    if len(set(features)) != len(features):
        raise ValueError("Duplicate feature")
    for key in ("parallel", "threads"):
        if type(cfg[key]) is not int or cfg[key] < 1:
            raise ValueError("Invalid concurrency")
    if not isinstance(cfg["tags"], str):
        raise ValueError("Invalid tags")
    return cfg


def database():
    return closing(connect(os.getenv("TRIAGE_DB", ".triage.db")))


def batch_key(batch):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", batch):
        raise ValueError("Use a short alphanumeric batch ID with optional dots, underscores or dashes")
    return tag(batch)


def load(db, key):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='schedules'").fetchone():
        return []
    row = db.execute("SELECT state FROM schedules WHERE batch=?", (key,)).fetchone()
    return json.loads(row[0]) if row else []


def run(plan, api):
    global last
    try:
        deadline = time.monotonic() + 5400
        with database() as db:
            while time.monotonic() < deadline:
                state = cycle(db, plan, api)
                if not any(e["status"] in OPEN for e in state):
                    last = "finished"
                    return
                time.sleep(30)
        last = "timed_out"
    except Exception:
        # Never return transport errors or credential-bearing configuration to MCP.
        last = "controller_error"


@mcp.tool()
def regression_suite() -> dict:
    """Inspect the configured environment, feature scope and concurrency before submitting."""
    cfg = settings()
    return dict(environment=cfg["environment"], features=cfg["features"],
                max_parallel=cfg["parallel"], threads=cfg["threads"], retries=1, reviewed_signatures=len(policy(cfg.get("skip_signatures", []))))


def launch(batch, parallel, threshold, resume):
    global worker, current, last
    key = batch_key(batch)
    with lock:
        if worker and worker.is_alive():
            return {"status": "already_running" if current == key else "controller_busy"}
        cfg = settings()
        if parallel is None:
            parallel = cfg["parallel"]
        if not 1 <= parallel <= cfg["parallel"] or not 0 < threshold <= 100:
            raise ValueError("Invalid parallelism or threshold")
        plan = {k: cfg[k] for k in ("features", "environment", "prefix", "threads", "tags")}
        plan.update(batch=batch, parallel=parallel, threshold=float(threshold))
        reviewed = policy(cfg.get("skip_signatures", []))
        if reviewed:
            plan["skip_signatures"] = reviewed
        api = connection()
        artifact = os.environ["REPORT_ARTIFACT"]
        path(artifact)
        fingerprint_inputs = [plan, *api[:2], artifact]
        if os.getenv("SERENITY_COMPACT_ZIP") == "1":
            fingerprint_inputs.append("compact-zip-v1")
        fingerprint = tag(json.dumps(fingerprint_inputs, sort_keys=True))
        with database() as db:
            state = load(db, key)
            if not state:
                if resume:
                    return {"status": "unknown_batch"}
                if db.execute("SELECT 1 FROM run_context WHERE batch=?", (key,)).fetchone():
                    return {"status": "batch_in_use"}
            else:
                if not resume:
                    return {"status": "batch_exists"}
                saved = db.execute("SELECT plan FROM schedules WHERE batch=?", (key,)).fetchone()
                if saved[0] != fingerprint:
                    return {"status": "plan_mismatch"}
                if any(e["status"] == "submitting" for e in state):
                    return {"status": "check_jenkins_before_recovery"}
                if not any(e["status"] in OPEN for e in state):
                    return {"status": "finished"}
        current, last = key, None
        worker = threading.Thread(target=run, args=(plan, api), daemon=True)
        worker.start()
        return dict(status="resuming" if resume else "starting", batch=batch,
                    parallel=parallel, threshold=threshold)


@mcp.tool()
def start_regression(batch: str, parallel: int | None = None, threshold: float = 90) -> dict:
    """Submit real builds for the complete configured suite only on explicit user request."""
    return launch(batch, parallel, threshold, False)


@mcp.tool()
def resume_regression(batch: str, parallel: int | None = None, threshold: float = 90) -> dict:
    """Continue an interrupted batch with its original options. Can submit pending builds."""
    return launch(batch, parallel, threshold, True)


def snapshot(batch, details=False):
    key = batch_key(batch)
    with lock, database() as db:
        db.execute("BEGIN")
        state = load(db, key)
        running = current == key and worker is not None and worker.is_alive()
        finished = bool(state) and not any(e["status"] in OPEN for e in state)
        status = "paused" if state else "unknown_batch"
        if running:
            status = "running"
        elif finished:
            status = "finished"
        elif current == key and last:
            status = last
        if not running and any(e["status"] == "submitting" for e in state):
            status = "check_jenkins_before_recovery"
        counts = Counter(e["status"] for e in state)
        result = dict(batch=batch, status=status, counts=dict(counts),
                      gate_passed=counts["passed"] == len(state) if finished else None)
        if details:
            result["features"] = [dict(index=i, status=e["status"], history=e.get("history"), attempts=[
                {k:v for k,v in a.items() if k != "node"} for a in e["attempts"]])
                for i,e in enumerate(state, 1)]
            row = db.execute("SELECT run FROM run_context WHERE batch=? LIMIT 1", (key,)).fetchone()
            if state and row:
                result["investigation"] = report(db, row[0], runtime=False)
                result["html_filename"] = key + ".html"
        return result


@mcp.tool()
async def regression_status(batch: str, wait_seconds: int = 0) -> dict:
    """Read progress. Optionally wait up to 30 seconds for completion, then poll again."""
    if not 0 <= wait_seconds <= 30:
        raise ValueError("Wait must be 0 to 30 seconds")
    for _ in range(wait_seconds):
        result = snapshot(batch)
        if result["status"] != "running":
            return result
        await asyncio.sleep(1)
    return snapshot(batch)


@mcp.tool()
def regression_report(batch: str) -> dict:
    """Read attempts in original suite order and available Jenkins-only findings and fixes."""
    return snapshot(batch, True)


@mcp.prompt()
def monitor_regression(batch: str) -> str:
    """Monitor a previously requested run without submitting any builds."""
    batch_key(batch)
    return (f"Use regression_status for batch {batch} with wait_seconds=30 while running. "
            "When monitoring stops, use regression_report for that batch. Summarize the gate, "
            "retries, unresolved findings and missing evidence. Identify services by their "
            "original feature index. Do not launch, resume or change anything.")


if __name__ == "__main__":
    mcp.run()
