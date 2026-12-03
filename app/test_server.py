import json
import logging
import os
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path

import server

logging.disable(logging.CRITICAL)


class ServerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.config = self.dir / "config.json"
        self.httpd = server.make_server("127.0.0.1", 0, self.config)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.port = self.httpd.server_address[1]
        self.writes = 0

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def get(self, path: str) -> tuple[int, str]:
        conn = HTTPConnection("127.0.0.1", self.port, timeout=2)
        try:
            conn.request("GET", path)
            resp = conn.getresponse()
            return resp.status, resp.read().decode()
        finally:
            conn.close()

    def write_config(self, values: dict) -> None:
        self.config.write_text(json.dumps(values))
        # Distinct mtimes even on filesystems with coarse timestamps.
        self.writes += 1
        stamp = time.time() + self.writes
        os.utime(self.config, (stamp, stamp))

    def test_health_is_independent_of_config(self) -> None:
        self.assertEqual(self.get("/health")[0], 200)

    def test_not_ready_without_config(self) -> None:
        status, body = self.get("/ready")
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(body)["reason"], "file missing")
        self.assertEqual(self.get("/")[0], 503)
        self.assertIn("config_loaded 0", self.get("/metrics")[1])

    def test_becomes_ready_when_vault_agent_writes_the_file(self) -> None:
        self.write_config({"upstream_url": "https://rpc.example.internal", "upstream_token": "s3cr3t-v1"})
        self.assertEqual(self.get("/ready")[0], 200)
        status, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertNotIn("s3cr3t", body)
        self.assertEqual(json.loads(body)["token"], server.fingerprint("s3cr3t-v1"))

    def test_rotation_is_picked_up_without_restart(self) -> None:
        self.write_config({"upstream_url": "u", "upstream_token": "v1"})
        self.get("/ready")
        self.write_config({"upstream_url": "u", "upstream_token": "v2-rotated"})
        self.assertEqual(json.loads(self.get("/")[1])["token"], server.fingerprint("v2-rotated"))
        self.assertIn('config_loads_total{result="success"} 2', self.get("/metrics")[1])

    def test_bad_rotation_keeps_last_good_values(self) -> None:
        self.write_config({"upstream_url": "u", "upstream_token": "v1"})
        self.get("/ready")
        self.write_config({"upstream_url": "u"})  # token missing
        status, body = self.get("/ready")
        self.assertEqual(status, 200)
        self.assertIn("serving last good config", json.loads(body)["reason"])
        self.assertEqual(json.loads(self.get("/")[1])["token"], server.fingerprint("v1"))
        self.assertIn('config_loads_total{result="failure"} 1', self.get("/metrics")[1])

    def test_invalid_first_config_is_not_ready(self) -> None:
        self.config.write_text("{not json")
        status, body = self.get("/ready")
        self.assertEqual(status, 503)
        self.assertIn("invalid config", json.loads(body)["reason"])

    def test_metrics_format(self) -> None:
        self.write_config({"upstream_url": "u", "upstream_token": "t"})
        self.get("/")
        self.get("/nope")
        body = self.get("/metrics")[1]
        self.assertIn('http_requests_total{method="GET",path="/",status="200"} 1', body)
        self.assertIn('http_requests_total{method="GET",path="other",status="404"} 1', body)
        self.assertIn('http_request_duration_seconds_bucket{le="+Inf"} 2', body)
        self.assertIn("config_loaded 1", body)
        self.assertNotIn('path="/health"', body)


if __name__ == "__main__":
    unittest.main()
