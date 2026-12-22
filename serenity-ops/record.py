"""Local operator only. Store a predefined action, never untrusted report prose."""
import argparse
from triage import connect

ACTIONS = ["renewed-test-identity", "corrected-fixture", "restored-access",
           "updated-contract-test", "recovered-dependency"]


def record(db, failure, action, outcome="pending"):
    if outcome not in ("pending", "resolved", "failed") or action not in ACTIONS or not db.execute(
            "SELECT 1 FROM failures WHERE id=?", (failure,)).fetchone():
        raise ValueError("Invalid failure or action")
    with db:
        db.execute("INSERT OR IGNORE INTO fixes VALUES(?,?)", (failure, action))
        if db.execute("SELECT note FROM fixes WHERE failure=?", (failure,)).fetchone()[0] != action:
            raise ValueError("Action already recorded for this failure")
        if outcome != "pending":
            db.execute("INSERT OR IGNORE INTO outcomes VALUES(?,?)", (failure, outcome))
            if db.execute("SELECT outcome FROM outcomes WHERE failure=?", (failure,)).fetchone()[0] != outcome:
                raise ValueError("Outcome already recorded")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("failure", type=int)
    parser.add_argument("action", choices=ACTIONS)
    parser.add_argument("--outcome", choices=["pending", "resolved", "failed"], default="pending")
    parser.add_argument("--db", default=".triage.db")
    args = parser.parse_args()
    record(connect(args.db), args.failure, args.action, args.outcome)
