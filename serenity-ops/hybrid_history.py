"""Combine local keyword search with existing concept-vector retrieval."""
import re
from collections import defaultdict

from retrieval import retrieve

WORD = re.compile(r"[a-z0-9_]{2,40}")


def search(db, failure, query, limit=5):
    if not 1 <= limit <= 20:
        raise ValueError("Limit must be 1 to 20")
    tokens = list(dict.fromkeys(WORD.findall(query.lower())))[:20]
    vector = retrieve(db, failure, limit=20)
    # Only candidates approved by the existing scoped history retrieval are eligible.
    candidates = vector.get("matches", [])
    rankings = defaultdict(float)
    for rank, item in enumerate(candidates, 1):
        rankings[item["failure"]] += 1/(60+rank)
    keyword = []
    for item in candidates:
        row = db.execute("""SELECT f.category, f.method, d.data, x.note
            FROM failures f LEFT JOIN diagnostics d ON d.failure=f.id
            LEFT JOIN fixes x ON x.failure=f.id WHERE f.id=?""", (item["failure"],)).fetchone()
        if not row:
            continue
        text = " ".join(str(v or "") for v in row).lower()
        hits = sum(t in text for t in tokens)
        if hits:
            keyword.append((hits, item["failure"]))
    for rank, (_, fid) in enumerate(sorted(keyword, key=lambda x:(-x[0], x[1])), 1):
        rankings[fid] += 1/(60+rank)
    ordered = sorted(candidates, key=lambda x:(-rankings[x["failure"]], x["failure"]))
    if vector.get("status") == "review_failed_attempts":
        negatives = [x for x in ordered if x["outcome"] == "failed"]
        if negatives and negatives[0] not in ordered[:limit]:
            ordered.insert(0, negatives[0])
    return {"status": vector["status"], "candidate": vector.get("candidate"),
            "matches": [dict(item, rank_score=round(rankings[item["failure"]], 5))
                        for item in ordered[:limit]],
            "note": "Keyword search covers stored sanitized fields within concept-matched candidates."}
