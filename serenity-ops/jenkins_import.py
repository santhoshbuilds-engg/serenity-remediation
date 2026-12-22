"""Import one configured archived report from a completed, numbered build."""
import argparse
import os
from urllib.parse import quote, urlsplit

import httpx
import ssl
from triage import LIMIT, connect, ingest


def path(value):
    parts = value.split("/")
    if any(p in ("", ".", "..") or "\\" in p for p in parts):
        raise ValueError("Invalid path")
    return [quote(p, safe="") for p in parts]


def collect(build, get=httpx.stream):
    base = os.environ["JENKINS_URL"].rstrip("/")
    uri = urlsplit(base)
    if (uri.scheme != "https" or not uri.hostname or uri.username is not None
            or uri.query or uri.fragment or build < 1):
        raise ValueError("Invalid endpoint or build")
    job = "/job/".join(path(os.environ["JENKINS_JOB"]))
    artifact = os.environ["REPORT_ARTIFACT"]
    root = f"{base}/job/{job}/{build}"

    def fetch(relative):
        auth = os.environ["JENKINS_USER"], os.environ["JENKINS_TOKEN"]
        with get("GET", root+relative, auth=auth, timeout=30,
                 verify=ssl.create_default_context(cafile=os.getenv("JENKINS_CA")), follow_redirects=False) as response:
            if response.status_code != 200:
                raise RuntimeError(f"Archive request failed ({response.status_code})")
            data = bytearray()
            for chunk in response.iter_bytes(65536):
                data.extend(chunk)
                if len(data) > LIMIT:
                    raise ValueError("Artifact too large")
            return bytes(data)

    import json
    info = json.loads(fetch("/api/json?tree=number,building,result"))
    if info.get("number") != build or info.get("building") is not False or not info.get("result"):
        raise ValueError("Expected completed build")
    return fetch("/artifact/"+"/".join(path(artifact))), root, artifact


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("build", type=int)
    args = parser.parse_args()
    data, scope, name = collect(args.build)
    print("Imported run", ingest(connect(), data, "."+name.split(".")[-1].lower(), scope))
