"""Exact matches within one service. Outcomes are operator attestations."""
import json

ACTIONS_BY_SIGNAL = {
    "test_identity": "renewed-test-identity",
    "test_data_relationship": "corrected-fixture",
    "access_denied": "restored-access",
    "response_contract": "updated-contract-test",
}


def recommend(db, failure):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"run_context", "outcomes", "diagnostics", "verified"} <= tables:
        return {"status": "upgrade_required", "recommendation": None}
    current = db.execute("""
        SELECT f.run, f.signature, c.batch, c.service, d.data FROM failures f
        LEFT JOIN run_context c ON c.run=f.run LEFT JOIN diagnostics d ON d.failure=f.id
        WHERE f.id=?""", (failure,)).fetchone()
    if not current:
        raise ValueError("Unknown failure")
    diagnosis = json.loads(current["data"] or "{}").get("diagnosis") or {}
    result = dict(recommendation=None, next_check=diagnosis.get("next_check"))
    if not current["service"]:
        return dict(result, status="missing_context")
    action = ACTIONS_BY_SIGNAL.get(diagnosis.get("hypothesis"))
    if not action or diagnosis.get("evidence_strength") != "supported":
        return dict(result, status="insufficient_evidence")
    matches = db.execute("""
        SELECT c.batch, f.id, d.data, x.note, o.outcome, v.rerun FROM failures f
        JOIN run_context c ON c.run=f.run JOIN diagnostics d ON d.failure=f.id
        LEFT JOIN fixes x ON x.failure=f.id LEFT JOIN outcomes o ON o.failure=f.id
        LEFT JOIN verified v ON v.failure=f.id
        WHERE f.signature=:signature AND f.run<:run AND c.service=:service AND c.batch<>:batch
        ORDER BY f.run DESC, f.id DESC""", dict(current))
    batches = set()
    resolved, failed = {}, {}
    sources = set()
    for row in matches:
        prior = json.loads(row["data"]).get("diagnosis") or {}
        if any(prior.get(k) != diagnosis.get(k)
               for k in ("hypothesis", "evidence_strength", "evidence")):
            continue
        batch = row["batch"]
        batches.add(batch)
        if row["note"] == action and (row["rerun"] is None or row["rerun"] < current["run"]):
            if row["outcome"]:
                sources.add("jenkins" if row["rerun"] else "operator")
            if row["outcome"] == "resolved":
                resolved.setdefault(batch, row["id"])
            elif row["outcome"] == "failed":
                failed.setdefault(batch, row["id"])
    result.update(prior_batches=len(batches), resolved_batches=len(resolved),
                  failed_batches=len(failed), outcome_source=next(iter(sources)) if len(sources)==1 else ("mixed" if sources else None),
                  resolved_examples=list(resolved.values())[:5],
                  failed_examples=list(failed.values())[:5])
    if failed:
        return dict(result, status="review_failed_attempts")
    if resolved:
        return dict(result, status="candidate", recommendation=action)
    return dict(result, status="no_confirmed_fix")
