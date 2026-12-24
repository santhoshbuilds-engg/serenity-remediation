"""Inspect and export retained screenshots for local review."""
import argparse
import hashlib
import json
import os
import re
import tempfile
from contextlib import closing
from pathlib import Path
import sqlite3


def list_images(db, run):
    return [dict(row) for row in db.execute(
        "SELECT identity,content,suffix FROM compact_images WHERE run=? ORDER BY identity,content",
        (run,))]


def export_image(db, run, identity, content, bundle, output):
    row = db.execute("SELECT suffix FROM compact_images WHERE run=? AND identity=? AND content=?",
                     (run, identity, content)).fetchone()
    if not row or not re.fullmatch("[0-9a-f]{64}", content) or row["suffix"] not in (".png", ".jpg", ".jpeg"):
        raise ValueError("Screenshot not found")
    path = Path(bundle) / (content + row["suffix"])
    if path.is_symlink() or not path.is_file():
        raise ValueError("Screenshot unavailable")
    data = path.read_bytes()
    if hashlib.sha256(data.hex().encode()).hexdigest() != content:
        raise ValueError("Screenshot integrity check failed")
    target = Path(output)
    # Exclusive creation prevents replacing an existing user file.
    with target.open("xb") as stream:
        os.chmod(target, 0o600)
        stream.write(data)
    return len(data)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=int)
    parser.add_argument("--db", default=".triage.db")
    parser.add_argument("--bundle-dir", default=".failure-bundles")
    parser.add_argument("--identity")
    parser.add_argument("--content")
    parser.add_argument("--output")
    args = parser.parse_args()
    with closing(sqlite3.connect(Path(args.db).resolve().as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if not any((args.identity, args.content, args.output)):
            print(json.dumps(list_images(db, args.run), indent=2))
        elif all((args.identity, args.content, args.output)):
            print("Exported", export_image(db, args.run, args.identity, args.content,
                                           args.bundle_dir, args.output), "bytes")
        else:
            parser.error("Provide identity, content and output together")


if __name__ == "__main__":
    main()
