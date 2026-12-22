"""Local operator only. Store a predefined action, never untrusted report prose."""
import argparse
from triage import connect

ACTIONS = ["renewed-test-identity", "corrected-fixture", "restored-access",
           "updated-contract-test", "recovered-dependency"]


def record(db, failure, action):
    if action not in ACTIONS or not db.execute(
            "SELECT 1 FROM failures WHERE id=?", (failure,)).fetchone():
        raise ValueError("Invalid failure or action")
    with db:
        db.execute("INSERT INTO fixes VALUES(?,?)", (failure, action))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("failure", type=int)
    parser.add_argument("action", choices=ACTIONS)
    args = parser.parse_args()
    record(connect(), args.failure, args.action)
