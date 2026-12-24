"""Locate a supplied Java stack frame in a local checkout without reading source text."""
import argparse
import json
import os
import re
from pathlib import Path

FRAME = re.compile(
    r"^(?:at\s+)?(?P<class>[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+)"
    r"\.(?P<method>[A-Za-z_$][\w$]*)\((?P<file>[A-Za-z_$][\w$]*\.java):(?P<line>[1-9][0-9]*)\)$"
)
SKIP = {".git", "target", "build", ".gradle", "node_modules"}


def locate(root, frame, max_files=100000):
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Checkout must be a directory")
    match = FRAME.fullmatch(frame.strip())
    if not match:
        raise ValueError("Expected Java stack frame with source filename and line")
    filename = match["file"]
    class_path = match["class"].split(".")
    # Inner class names still use the enclosing source file.
    package = class_path[:-1]
    expected = "/".join([*package, filename])
    candidates = []
    scanned = 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not (Path(directory)/d).is_symlink())
        scanned += len(files)
        if scanned > max_files:
            return {"status": "scan_limit", "candidates": candidates, "truncated": True}
        if filename not in files:
            continue
        item = Path(directory) / filename
        if item.is_symlink() or not item.is_file():
            continue
        rel = item.relative_to(root).as_posix()
        score = "package_path" if rel == expected or rel.endswith("/"+expected) else "filename"
        # Return actual line count separately so stale reports remain visible.
        try:
            if item.stat().st_size > 2_000_000:
                continue
            with item.open(encoding="utf-8", errors="replace") as stream:
                total = sum(1 for _ in stream)
        except OSError:
            continue
        candidates.append(dict(path=rel, line=int(match["line"]), lines=total,
                               line_exists=int(match["line"]) <= total, match=score))
    candidates.sort(key=lambda x: (x["match"] != "package_path", x["path"]))
    return dict(status="found" if candidates else "not_found", candidates=candidates[:50],
                truncated=len(candidates)>50, method=match["method"],
                note="Candidate location only. Verify the checkout revision and method before diagnosis.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("checkout")
    parser.add_argument("--frame", required=True,
                        help="Java frame such as com.example.Example.test(Example.java:12)")
    args = parser.parse_args()
    print(json.dumps(locate(args.checkout, args.frame), indent=2))


if __name__ == "__main__":
    main()
