"""Local semantic retrieval over sparse, controlled diagnostic concepts."""
import json
from math import sqrt

from recommendations import ACTIONS_BY_SIGNAL, recommend

SIGNALS = {
    "test_identity": "identity_rejected",
    "test_data_relationship": "reference_mismatch",
    "access_denied": "html_response",
    "response_contract": "json_path_mismatch",
}


def vector(row):
    diagnosis = json.loads(row["data"] or "{}").get("diagnosis") or {}
    topic = diagnosis.get("hypothesis")
    signal = SIGNALS.get(topic)
    if not signal or diagnosis.get("evidence_strength") != "supported":
        return {}
    if signal not in diagnosis.get("evidence", []):
        return {}
    features = {("topic", topic): 3, ("signal", signal): 3}
    for field, weight in (("actual", 2), ("method", 1), ("expected", 1)):
        if row[field] is not None:
            features[field, row[field]] = weight
    length = sqrt(sum(v*v for v in features.values()))
    return {k: v/length for k, v in features.items()}


def retrieve(db, failure, limit=5):
    if not 1 <= limit <= 20:
        raise ValueError("Limit must be between 1 and 20")
    exact = recommend(db, failure)
    if exact["status"] in {"upgrade_required", "missing_context", "insufficient_evidence"}:
        return dict(status=exact["status"], matches=[], candidate=None)
    source = db.execute("""
        SELECT f.*, d.data, c.batch, c.service FROM failures f
        JOIN diagnostics d ON d.failure=f.id JOIN run_context c ON c.run=f.run
        WHERE f.id=?""", (failure,)).fetchone()
    topic = json.loads(source["data"])["diagnosis"]["hypothesis"]
    query = vector(source)
    action = ACTIONS_BY_SIGNAL[topic]
    rows = db.execute("""
        SELECT f.*, d.data, c.batch, c.service, o.outcome, v.rerun
        FROM fixes x JOIN outcomes o ON o.failure=x.failure
        JOIN failures f ON f.id=x.failure JOIN diagnostics d ON d.failure=f.id
        JOIN run_context c ON c.run=f.run LEFT JOIN verified v ON v.failure=f.id
        WHERE x.note=:action AND f.run<:run AND c.batch<>:batch
          AND (v.rerun IS NULL OR v.rerun<:run)
          AND o.outcome IN ('resolved','failed')
    """, dict(source, action=action))
    best = {}
    for row in rows:
        prior = vector(row)
        score = sum(value * prior.get(key, 0) for key, value in query.items())
        if score < 0.74:
            continue
        same = row["service"] == source["service"]
        rank = (round(score, 4), same, bool(row["rerun"]), row["run"], row["id"])
        key = row["batch"], row["outcome"]
        if key in best and best[key][0] >= rank:
            continue
        best[key] = rank, dict(failure=row["id"], run=row["run"], similarity=rank[0],
                               same_service=same, outcome=row["outcome"],
                               source="jenkins" if row["rerun"] else "operator",
                               matched_fields=sorted(k[0] for k in query.keys() & prior.keys()))
    ranked = [entry for _, entry in sorted(best.values(), key=lambda pair: pair[0], reverse=True)]
    negatives = [item for item in ranked if item["outcome"] == "failed"]
    if negatives and negatives[0] not in ranked[:limit]:
        ranked.insert(0, negatives[0])
    blocked = bool(negatives or exact["failed_batches"])
    status = "review_failed_attempts" if blocked else "candidate" if best else "no_history"
    return dict(status=status, hypothesis=topic, signal=SIGNALS[topic],
                next_check=exact["next_check"], candidate=action if status == "candidate" else None,
                reviewed_action=action, resolved_batches=len(best)-len(negatives),
                failed_batches=len(negatives), matches=ranked[:limit])
