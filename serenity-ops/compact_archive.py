"""Safely extract a bounded Serenity archive into temporary local storage."""
import io
import stat
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

from compact_serenity import import_directory

MAX_TOTAL = 120_000_000
MAX_ENTRY = 16_000_000
MAX_FILES = 51000


def import_archive(db, data, *, scope, service, batch, bundle_dir,
                   max_images=0, max_image_bytes=1_000_000):
    with tempfile.TemporaryDirectory(prefix="serenity-") as temp:
        root = Path(temp)
        with ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_FILES or sum(e.file_size for e in entries) > MAX_TOTAL:
                raise ValueError("Archive exceeds limits")
            seen = set()
            for entry in entries:
                name = entry.filename
                relative = PurePosixPath(name)
                if (not name or "\\" in name or relative.is_absolute() or
                    any(x in ("", ".", "..") for x in name.rstrip("/").split("/")) or
                    ":" in relative.parts[0] or stat.S_ISLNK(entry.external_attr >> 16)):
                    raise ValueError("Unsafe archive path")
                if entry.is_dir():
                    continue
                if name in seen or entry.file_size > MAX_ENTRY:
                    raise ValueError("Duplicate or oversized archive entry")
                seen.add(name)
                dest = root.joinpath(*relative.parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, dest.open("xb") as target:
                    copied = 0
                    while chunk := source.read(65536):
                        copied += len(chunk)
                        if copied > MAX_ENTRY or copied > entry.file_size:
                            raise ValueError("Archive entry exceeds declared size")
                        target.write(chunk)
            candidates = {p.parent for p in root.rglob("*.json")
                          if len(p.stem) == 64 and all(c in "0123456789abcdefABCDEF" for c in p.stem)}
            if len(candidates) != 1:
                raise ValueError("Archive must contain one outcome directory")
            return import_directory(db, candidates.pop(), scope, service, batch, bundle_dir,
                                    max_images, max_image_bytes, jenkins=True)
