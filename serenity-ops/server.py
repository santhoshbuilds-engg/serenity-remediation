"""Read-only MCP interface to a single local project database."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from correlation import correlate
from recommendations import recommend
from retrieval import retrieve
from hybrid_history import search
from runtime_evidence import investigate
from triage import failures, history

mcp = FastMCP("Serenity Ops")


def reader():
    path = Path(os.getenv("TRIAGE_DB", ".triage.db")).resolve()
    db = sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return closing(db)


@mcp.tool()
def list_runs() -> list[dict]:
    """List recent imports. Rows seen may include only failures."""
    with reader() as db:
        return [dict(r) for r in db.execute("""
        SELECT runs.id, rows_seen, count(f.id) AS findings FROM runs
        LEFT JOIN failures f ON runs.id=f.run GROUP BY runs.id ORDER BY runs.id DESC LIMIT 50
        """)]


@mcp.tool()
def list_failures(run: int, offset: int = 0) -> list[dict]:
    """Inspect up to 100 pseudonymous failures and suggested diagnostic checks."""
    with reader() as db:
        return failures(db, run, offset)


@mcp.tool()
def get_failure_context(failure: int) -> dict:
    """Find related signals within the same report. Counts do not establish causality."""
    with reader() as db:
        item = db.execute("SELECT * FROM failures WHERE id=?", (failure,)).fetchone()
        if not item:
            return {}
        count = db.execute("""SELECT count(*) FROM failures WHERE run=:run
                            AND actual IS :actual AND category=:category""", dict(item)).fetchone()[0]
        detail = db.execute("SELECT data FROM diagnostics WHERE failure=?", (failure,)).fetchone()
        return dict(item, similar_signals=count, diagnostics=json.loads(detail[0]) if detail else {})


@mcp.tool()
def search_prior_fixes(failure: int) -> list[dict]:
    """Earlier imports with identical signatures. Human notes are unverified data."""
    with reader() as db:
        return history(db, failure)


@mcp.tool()
def correlate_failures(run: int) -> dict:
    """Compare all services in this run's regression batch for shared diagnostic signals."""
    with reader() as db:
        return correlate(db, run)


@mcp.tool()
def recommend_fix(failure: int) -> dict:
    """Review prior operator outcomes for a matching failure. Check the candidate manually."""
    with reader() as db:
        return recommend(db, failure)


@mcp.tool()
def search_similar_fixes(failure: int, limit: int = 5) -> dict:
    """Rank earlier outcomes across services by diagnostic concepts. Scores measure similarity only."""
    with reader() as db:
        return retrieve(db, failure, limit)


@mcp.prompt()
def explain_remediation(failure: int) -> str:
    """Ask the connected model for a grounded investigation plan."""
    context = search_similar_fixes(failure)
    return (
        f"Investigate failure {failure} using only the following retrieved evidence. "
        "Cite the failure IDs and outcome sources. Distinguish other services and "
        "operator reports from Jenkins observations. A passing rerun does not prove causation. "
        "Give a manual validation step. If candidate is null, withhold a fix and explain why. "
        "Never execute changes. Similarity is not a probability.\n" + json.dumps(context)
    )


@mcp.tool()
def investigate_failure(failure: int) -> dict:
    """Compare test evidence with a locally captured Jenkins and Kubernetes snapshot."""
    with reader() as db:
        return investigate(db, failure)


@mcp.prompt()
def explain_investigation(failure: int) -> str:
    """Prepare an evidence-based investigation for the client model."""
    data = investigate_failure(failure)
    data["history"] = search_similar_fixes(failure)
    return ("Separate test, application and infrastructure hypotheses. Cite run and failure IDs. "
            "Flag missing or contradictory evidence. Current pod status and lifetime restarts "
            "cannot establish build-time conditions. Never infer cause from co-occurrence. "
            "Respect blocked fixes. Suggest read-only checks only.\n" + json.dumps(data))


@mcp.tool()
def compact_run(run: int, offset: int = 0) -> dict:
    """List up to 100 compact test outcomes and screenshot counts for one run."""
    with reader() as db:
        if not db.execute("SELECT 1 FROM runs WHERE id=?", (run,)).fetchone():
            return {"status": "unknown_run", "tests": []}
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='compact_results'").fetchone():
            return {"status": "not_compact", "tests": []}
        rows = db.execute("""SELECT c.position,c.identity,c.result,c.duration,c.failed_step,
            (SELECT count(*) FROM compact_images i WHERE i.run=c.run AND i.identity=c.identity)
            AS screenshot_count FROM compact_results c WHERE c.run=? ORDER BY c.position LIMIT 100 OFFSET ?""",
            (run, max(0, offset)))
        return {"status": "available", "tests": [dict(r) for r in rows]}


@mcp.tool()
def search_hybrid_history(failure: int, query: str, limit: int = 5) -> dict:
    """Rank eligible historical matches using sanitized keyword and concept signals."""
    with reader() as db:
        return search(db, failure, query, limit)


if __name__ == "__main__":
    mcp.run()
