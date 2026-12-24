"""Import a local Serenity outcome directory with bounded, private failure bundles."""
import argparse
import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from pathlib import Path

from triage import LIMIT, connect, ingest

OUTCOMES = {"SUCCESS", "PASS", "PASSED", "FAILURE", "FAILED", "ERROR",
            "COMPROMISED", "PENDING", "SKIPPED", "IGNORED"}
FAILED = {"FAILURE", "FAILED", "ERROR", "COMPROMISED"}
NAME = re.compile(r"^[a-fA-F0-9]{64}\.json$")


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def steps(items, depth=0):
    if depth > 40:
        raise ValueError("Step nesting limit exceeded")
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Invalid step")
        yield item
        yield from steps(item.get("children") or [], depth + 1)


def refs(step):
    found = step.get("screenshots") or []
    if not isinstance(found, list):
        return []
    return [x.get("screenshot") if isinstance(x, dict) else x for x in found]


def import_directory(db, directory, scope, service, batch, bundle_dir, max_images=0, max_image_bytes=1_000_000, jenkins=False, masks=None):
    root = Path(directory).resolve(strict=True)
    if not root.is_dir() or not scope.strip() or not service.strip() or not batch.strip():
        raise ValueError("A directory and nonempty scope, service and batch are required")
    if not 0 <= max_images <= 2 or not 1 <= max_image_bytes <= 10_000_000:
        raise ValueError("Invalid screenshot limits")
    files = sorted(p for p in root.iterdir() if NAME.fullmatch(p.name) and p.is_file())
    if not files or len(files) > 50000:
        raise ValueError("Expected 1–50000 Serenity outcome files")
    rows, compact, selected = [], [], []
    counts = Counter()
    consumed = 0
    image_total = 0
    for source in files:
        if source.resolve().parent != root:
            raise ValueError("Outcome file escapes report directory")
        raw = source.read_bytes()
        consumed += len(raw)
        if len(raw) > LIMIT or consumed > 100_000_000:
            raise ValueError("Outcome data limit exceeded")
        obj = json.loads(raw)
        result = str(obj.get("result", "")).upper()
        if result not in OUTCOMES:
            raise ValueError("Unsupported outcome")
        case = str(obj.get("testCaseName") or "").strip()
        name = str(obj.get("methodName") or obj.get("name") or obj.get("title") or "").strip()
        if not name:
            raise ValueError("Missing test identity")
        duration = obj.get("duration")
        duration = duration if type(duration) in (int, float) and 0 <= duration < 1e12 else None
        identity = digest(json.dumps([case, name], ensure_ascii=False))
        all_steps = list(steps(obj.get("testSteps") or []))
        if len(all_steps) > 10000:
            raise ValueError("Step count limit exceeded")
        failed = next((s for s in reversed(all_steps) if str(s.get("result", "")).upper() in FAILED), {})
        rest = failed.get("restQuery") or {}
        error = failed.get("exception") or {}
        # Persist only recognized signals and hashes. No request, response, log or URL text.
        row = dict(result=result, story_class=case or None, test_name=name,
                   failing_step=failed.get("description"), api_method=rest.get("method"),
                   api_status_code=rest.get("statusCode"),
                   error_type=error.get("errorType"), response_body=rest.get("responseBody"))
        rows.append(row)
        compact.append(dict(identity=identity, result=result, duration=duration,
                            failed_step=digest(str(failed.get("description", ""))) if failed else None))
        counts[result] += 1
        if result in FAILED and max_images:
            # Most recent screenshot before failure plus the first on the failing step.
            idx = all_steps.index(failed) if failed else -1
            before = [r for s in all_steps[:idx] for r in refs(s)] if idx >= 0 else []
            during = refs(failed)
            candidates = (before[-1:] + during[:1])[-max_images:]
            for ref in candidates:
                if not isinstance(ref, str) or not ref or Path(ref).is_absolute():
                    continue
                image = (root / ref).resolve()
                if not image.is_relative_to(root) or not image.is_file() or image.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
                    continue
                size = image.stat().st_size
                if size > max_image_bytes:
                    continue
                data = image.read_bytes()
                if len(data) > max_image_bytes:
                    continue
                valid = (data.startswith(b"\x89PNG\r\n\x1a\n") if image.suffix.lower() == ".png"
                         else data.startswith(b"\xff\xd8\xff"))
                if valid:
                    if masks:
                        from image_privacy import process
                        data = process(data, masks)
                        suffix = ".jpg"
                    else:
                        suffix = image.suffix.lower()
                    image_total += len(data)
                    if image_total > 20_000_000:
                        raise ValueError("Screenshot budget exceeded")
                    selected.append((identity, digest(data.hex()), suffix, data))
    payload = json.dumps(rows, ensure_ascii=False).encode()
    if len(payload) > LIMIT:
        raise ValueError("Normalized data exceeds ingestion limit")
    run = ingest(db, payload, ".json", scope, batch=batch, service=service, jenkins=jenkins)
    db.execute("""CREATE TABLE IF NOT EXISTS compact_results(
        run INTEGER, position INTEGER, identity TEXT, result TEXT, duration REAL,
        failed_step TEXT, PRIMARY KEY(run, position))""")
    db.execute("""CREATE TABLE IF NOT EXISTS compact_images(
        run INTEGER, identity TEXT, content TEXT, suffix TEXT,
        PRIMARY KEY(run, identity, content))""")
    folder = Path(bundle_dir)
    if selected:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        for _, content, suffix, data in selected:
            target = folder / (content + suffix)
            if target.exists() and (target.is_symlink() or not target.is_file()):
                raise ValueError("Invalid bundle target")
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as stream:
                temp = Path(stream.name)
                try:
                    stream.write(data)
                    stream.close()
                    os.replace(temp, target)
                finally:
                    temp.unlink(missing_ok=True)
    with db:
        db.executemany("INSERT OR REPLACE INTO compact_results VALUES(?,?,?,?,?,?)",
            [(run, i, x["identity"], x["result"], x["duration"], x["failed_step"])
             for i, x in enumerate(compact)])
        db.executemany("INSERT OR IGNORE INTO compact_images VALUES(?,?,?,?)",
            [(run, ident, content, suffix) for ident, content, suffix, _ in selected])
    return dict(run=run, tests=len(rows), outcomes=dict(counts), screenshots=len(selected),
                screenshot_bytes=sum(len(x[3]) for x in selected))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("directory")
    for key in ("scope", "service", "batch"):
        p.add_argument("--"+key, required=True)
    p.add_argument("--db", default=".triage.db")
    p.add_argument("--bundle-dir", default=".failure-bundles")
    p.add_argument("--max-images", type=int, choices=[0, 1, 2], default=0)
    p.add_argument("--mask", action="append", default=[], help="Pixel rectangle x1,y1,x2,y2; required to process images")
    p.add_argument("--max-image-bytes", type=int, default=1_000_000)
    a = vars(p.parse_args())
    a["masks"] = [list(map(int, mask.split(","))) for mask in a.pop("mask")]
    db = connect(a.pop("db"))
    print(json.dumps(import_directory(db, **a), indent=2))
