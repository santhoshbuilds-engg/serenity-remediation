"""Match an original local report against a stored failure and locate its Java frame."""
import json
import re
from pathlib import Path

from java_localize import locate, FRAME
from triage import normalize

STACK = re.compile(r"(?:at\s+)?[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+\.[A-Za-z_$][\w$]*\([A-Za-z_$][\w$]*\.java:[1-9][0-9]*\)")


def associate(db, failure, outcome, checkout):
    saved = db.execute("SELECT signature FROM failures WHERE id=?", (failure,)).fetchone()
    if not saved:
        raise ValueError("Unknown failure")
    data = Path(outcome).read_bytes()
    if len(data) > 16_000_000:
        raise ValueError("Outcome exceeds limit")
    obj = json.loads(data)
    from compact_serenity import steps, FAILED
    all_steps = list(steps(obj.get("testSteps") or []))
    step = next((s for s in reversed(all_steps) if str(s.get("result", "")).upper() in FAILED), {})
    rest, error = step.get("restQuery") or {}, step.get("exception") or {}
    row = dict(result=obj["result"], story_class=obj.get("testCaseName") or None,
               test_name=obj.get("methodName") or obj.get("name") or obj.get("title"),
               failing_step=step.get("description"), api_method=rest.get("method"),
               api_status_code=rest.get("statusCode"), error_type=error.get("errorType"),
               response_body=rest.get("responseBody"))
    normalized = normalize(row)
    if not normalized or normalized["signature"] != saved["signature"]:
        return {"status": "signature_mismatch", "candidates": []}
    trace = error.get("stackTrace", "")
    trace = "\n".join(map(str, trace)) if isinstance(trace, list) else str(trace)
    frames = STACK.findall(trace[:100000])
    if not frames:
        return {"status": "no_frame", "candidates": []}
    results = []
    for frame in frames[:20]:
        match = FRAME.fullmatch(frame.strip())
        if match:
            result = locate(checkout, frame)
            if result["status"] == "found":
                results.append(result)
    return {"status": "found" if results else "not_found", "locations": results,
            "note": "Match uses a pseudonymous failure signature. Check run and checkout revision."}


if __name__ == "__main__":
    import argparse
    import sqlite3
    from contextlib import closing

    parser = argparse.ArgumentParser()
    parser.add_argument("failure", type=int)
    parser.add_argument("outcome")
    parser.add_argument("checkout")
    parser.add_argument("--db", default=".triage.db")
    args = parser.parse_args()
    uri = Path(args.db).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        print(json.dumps(associate(db, args.failure, args.outcome, args.checkout), indent=2))
