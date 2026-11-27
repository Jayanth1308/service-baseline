#!/usr/bin/env python3
"""One service with a health check and Prometheus metrics. Standard library only."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

PORT = 8080
BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5)

_lock = threading.Lock()
_requests: dict[tuple[str, str, str], int] = {}
_bucket_counts: dict[float, int] = {bound: 0 for bound in BUCKETS}
_bucket_counts[float("inf")] = 0
_latency_sum = 0.0
_latency_count = 0


def record(method: str, path: str, status: int, elapsed: float) -> None:
    global _latency_sum, _latency_count
    with _lock:
        key = (method, path, str(status))
        _requests[key] = _requests.get(key, 0) + 1
        for bound in BUCKETS:
            if elapsed <= bound:
                _bucket_counts[bound] += 1
        _bucket_counts[float("inf")] += 1
        _latency_sum += elapsed
        _latency_count += 1


def render_metrics() -> str:
    lines = [
        "# HELP http_requests_total HTTP requests processed.",
        "# TYPE http_requests_total counter",
    ]
    with _lock:
        items = sorted(_requests.items())
        buckets = dict(_bucket_counts)
        latency_sum = _latency_sum
        latency_count = _latency_count
    for (method, path, status), count in items:
        lines.append(
            f'http_requests_total{{method="{method}",path="{path}",status="{status}"}} {count}'
        )
    lines.append("# HELP http_request_duration_seconds Request latency.")
    lines.append("# TYPE http_request_duration_seconds histogram")
    for bound in BUCKETS:
        label = f"{bound:.3f}".rstrip("0").rstrip(".")
        lines.append(
            f'http_request_duration_seconds_bucket{{le="{label}"}} {buckets[bound]}'
        )
    lines.append(
        f'http_request_duration_seconds_bucket{{le="+Inf"}} {buckets[float("inf")]}'
    )
    lines.append(f"http_request_duration_seconds_sum {latency_sum}")
    lines.append(f"http_request_duration_seconds_count {latency_count}")
    return "\n".join(lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:  # noqa: N802
        started = time.perf_counter()
        path = urlparse(self.path).path
        if path == "/health":
            body, status, content_type = b'{"status":"ok"}\n', 200, "application/json"
        elif path == "/metrics":
            body, status, content_type = (
                render_metrics().encode(),
                200,
                "text/plain; version=0.0.4",
            )
        elif path == "/":
            payload = json.dumps({"service": "service-baseline"}).encode() + b"\n"
            body, status, content_type = payload, 200, "application/json"
        else:
            body, status, content_type = b'{"error":"not found"}\n', 404, "application/json"
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        if path != "/metrics":
            record(self.command, path, status, time.perf_counter() - started)

    def log_message(self, fmt: str, *args: object) -> None:
        return


def main() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
