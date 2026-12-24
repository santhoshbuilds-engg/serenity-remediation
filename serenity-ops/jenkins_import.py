"""Read a configured report from a completed build or its Jenkins queue ID."""
import argparse
import json
import os
import ssl
import time
from urllib.parse import quote, urlsplit

import httpx

from correlation import add_options
from verification import verify
from triage import LIMIT, connect, ingest


def path(value):
    parts = value.split("/")
    if any(p in ("", ".", "..") or "\\" in p for p in parts):
        raise ValueError("Invalid path")
    return [quote(p, safe="") for p in parts]


def positive(value):
    if type(value) is not int or value < 1:
        raise ValueError("Expected a positive integer identifier")
    return value


def check_result(info):
    if info["result"] not in {"SUCCESS", "UNSTABLE", "FAILURE"}:
        raise ValueError("Unusable build result")


def wait_for_build(fetch, job, queue_id, timeout):
    """Resolve one immutable queue item, then check ownership on the configured job."""
    deadline = time.monotonic() + positive(timeout)
    build = None
    while True:
        if build is None:
            item = json.loads(fetch(f"/queue/item/{queue_id}/api/json?tree=id,cancelled,executable[number]"))
            if positive(item.get("id")) != queue_id:
                raise ValueError("Unexpected queue item")
            if item.get("cancelled"):
                raise RuntimeError("Queue item cancelled")
            if item.get("executable") is not None:
                build = positive(item["executable"].get("number"))
        if build is not None:
            info = json.loads(fetch(f"{job}/{build}/api/json?tree=number,queueId,building,result"))
            if positive(info.get("number")) != build or positive(info.get("queueId")) != queue_id:
                raise ValueError("Build does not belong to requested queue item")
            if info.get("building") is False and info.get("result"):
                check_result(info)
                return build
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Jenkins polling expired")
        time.sleep(min(5, remaining))
        if time.monotonic() >= deadline:
            raise TimeoutError("Jenkins polling expired")


class MissingResource(RuntimeError):
    pass


def connection(get=httpx.stream):
    base = os.environ["JENKINS_URL"].rstrip("/")
    uri = urlsplit(base)
    if (uri.scheme != "https" or not uri.hostname or uri.username is not None
            or uri.query or uri.fragment):
        raise ValueError("Invalid endpoint")
    job = "/job/" + "/job/".join(path(os.environ["JENKINS_JOB"]))
    auth = os.environ["JENKINS_USER"], os.environ["JENKINS_TOKEN"]
    context = ssl.create_default_context(cafile=os.getenv("JENKINS_CA"))

    def fetch(relative):
        with get("GET", base+relative, auth=auth, timeout=30,
                 verify=context, follow_redirects=False) as response:
            if response.status_code == 404:
                raise MissingResource("Jenkins resource unavailable")
            if response.status_code != 200:
                raise RuntimeError(f"Jenkins request failed ({response.status_code})")
            data = bytearray()
            for chunk in response.iter_bytes(65536):
                data.extend(chunk)
                if len(data) > LIMIT:
                    raise ValueError("Artifact too large")
            return bytes(data)

    return base, job, fetch


def collect(build=None, get=httpx.stream, *, queue_id=None, timeout=300):
    if (build is None) == (queue_id is None):
        raise ValueError("Supply exactly one build number or queue ID")
    base, job, fetch = connection(get)
    artifact = os.environ["REPORT_ARTIFACT"]
    if queue_id is not None:
        build = wait_for_build(fetch, job, positive(queue_id), timeout)
    else:
        info = json.loads(fetch(f"{job}/{positive(build)}/api/json?tree=number,building,result"))
        if positive(info.get("number")) != build or info.get("building") is not False or not info.get("result"):
            raise ValueError("Expected completed build")
        check_result(info)
    root = f"{job}/{build}"
    return fetch(root+"/artifact/"+"/".join(path(artifact))), base+root, artifact


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("build", type=int, nargs="?")
    parser.add_argument("--queue-id", type=int)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--verify", type=int, action="append", default=[])
    parser.add_argument("--compact-zip", action="store_true", help="Import a Serenity outcome ZIP")
    parser.add_argument("--max-images", type=int, choices=[0,1,2], default=0)
    parser.add_argument("--bundle-dir", default=".failure-bundles")
    parser.add_argument("--investigate", action="store_true", default=os.getenv("TRIAGE_AUTO") == "1")
    add_options(parser)
    args = parser.parse_args()
    if (args.build is None) == (args.queue_id is None):
        parser.error("Supply a build number or --queue-id")
    if (args.verify or args.investigate or args.compact_zip) and not (args.batch and args.service):
        parser.error("Verification and investigation require --batch and --service")
    data, scope, name = collect(args.build, queue_id=args.queue_id, timeout=args.timeout)
    db = connect(os.getenv("TRIAGE_DB", ".triage.db"))
    if args.compact_zip:
        from compact_archive import import_archive
        run = import_archive(db, data, scope=scope, batch=args.batch, service=args.service,
                             bundle_dir=args.bundle_dir, max_images=args.max_images)["run"]
    else:
        run = ingest(db, data, "."+name.split(".")[-1].lower(), scope,
                     batch=args.batch, service=args.service, jenkins=True)
    print("Imported run", run)
    for failure in args.verify:
        print("Failure", failure, verify(db, failure, run))
    if args.investigate:
        from orchestration import automate
        status, output = (automate(db, run, args.service, directory=os.getenv("TRIAGE_REPORTS", "reports"), runtime=False)
                          if args.compact_zip else automate(db, run, args.service, os.getenv("TRIAGE_TARGETS"),
                                                            os.getenv("TRIAGE_REPORTS", "reports")))
        print("Evidence", status, "Report", output)
