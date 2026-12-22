import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import httpx

from jenkins_import import collect, wait_for_build


class QueueTests(unittest.TestCase):
    @patch.dict(os.environ, JENKINS_URL="https://example.invalid/ci", JENKINS_JOB="folder/job",
                REPORT_ARTIFACT="report.csv", JENKINS_USER="demo", JENKINS_TOKEN="demo")
    def test_concurrent_imports(self):
        barrier = Barrier(2)
        assignments = {101: 42, 102: 41}

        def serve(request):
            self.assertEqual(request.method, "GET")
            parts = request.url.path.split("/")
            if "queue" in parts:
                q = int(parts[-3])
                barrier.wait(timeout=5)
                return httpx.Response(200, json=dict(id=q, executable=dict(number=assignments[q])))
            build = int(parts[-3])
            if "artifact" in parts:
                return httpx.Response(200, content=str(build).encode())
            q = next(k for k, v in assignments.items() if v == build)
            return httpx.Response(200, json=dict(number=build, queueId=q, building=False, result="FAILURE"))

        with httpx.Client(transport=httpx.MockTransport(serve)) as client:
            def get(method, url, **kwargs):
                self.assertFalse(kwargs["follow_redirects"])
                return client.stream(method, url)

            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(lambda q: collect(get=get, queue_id=q), assignments))
            self.assertEqual([r[0] for r in results], [b"42", b"41"])
            self.assertEqual(collect(42, get)[1], results[0][1])

    def test_mismatch(self):
        for queue in [None, 8, True]:
            replies = iter([dict(id=7, executable=dict(number=4)),
                            dict(number=4, queueId=queue, building=False, result="SUCCESS")])
            with self.assertRaises(ValueError):
                wait_for_build(lambda _: json.dumps(next(replies)), "/job/test", 7, 10)

    def test_cancel(self):
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            wait_for_build(lambda _: '{"id":7,"cancelled":true}', "/job/test", 7, 10)

    @patch("jenkins_import.time.sleep")
    @patch("jenkins_import.time.monotonic", side_effect=[0, 0, 5])
    def test_timeout(self, clock, sleep):
        with self.assertRaises(TimeoutError):
            wait_for_build(lambda _: '{"id":7}', "/job/test", 7, 5)

    @patch("jenkins_import.time.sleep")
    def test_pending_then_running(self, sleep):
        replies = iter([dict(id=7), dict(id=7, executable=dict(number=4)),
                        dict(number=4, queueId=7, building=True),
                        dict(number=4, queueId=7, building=False, result="SUCCESS")])
        self.assertEqual(wait_for_build(lambda _: json.dumps(next(replies)), "/job/test", 7, 60), 4)
