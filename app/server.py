#!/usr/bin/env python3
"""One service with health, readiness, Prometheus metrics, and secrets read from a file.

Secrets are never passed as environment variables or baked into the image. In
Kubernetes, Vault Agent renders them to /vault/secrets/config.json (see
deploy/kubernetes/base/deployment.yaml); locally, compose mounts a dev file at the
same path. The file is re-read when it changes, so a rotated secret is picked up
without a restart.

    /health   liveness: the process is serving
    /ready    readiness: the config file is present and valid (503 otherwise)
    /metrics  Prometheus text format
    /         a stand-in for real work; uses the secret without revealing it

Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

PORT = int(os.environ.get("PORT", "8080"))
CONFIG_FILE = Path(os.environ.get("CONFIG_FILE", "/vault/secrets/config.json"))
REQUIRED_KEYS = ("upstream_url", "upstream_token")
BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5)

LOG = logging.getLogger("service-baseline")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"), "level": record.levelname.lower(), "msg": record.getMessage()}
        entry.update(getattr(record, "fields", {}))
        return json.dumps(entry)


class Metrics:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests: dict[tuple[str, str, str], int] = {}
        self.buckets = {bound: 0 for bound in (*BUCKETS, float("inf"))}
        self.latency_sum = 0.0
        self.latency_count = 0
        self.config_loads = {"success": 0, "failure": 0}

    def record(self, method: str, path: str, status: int, elapsed: float) -> None:
        with self.lock:
            key = (method, path, str(status))
            self.requests[key] = self.requests.get(key, 0) + 1
            for bound in self.buckets:
                if elapsed <= bound:
                    self.buckets[bound] += 1
            self.latency_sum += elapsed
            self.latency_count += 1

    def render(self, config: Config) -> str:
        with self.lock:
            requests = sorted(self.requests.items())
            buckets = dict(self.buckets)
            latency_sum, latency_count = self.latency_sum, self.latency_count
            loads = dict(self.config_loads)
        lines = ["# HELP http_requests_total HTTP requests processed.", "# TYPE http_requests_total counter"]
        lines += [f'http_requests_total{{method="{m}",path="{p}",status="{s}"}} {n}' for (m, p, s), n in requests]
        lines += ["# HELP http_request_duration_seconds Request latency.", "# TYPE http_request_duration_seconds histogram"]
        for bound, count in buckets.items():
            label = "+Inf" if bound == float("inf") else f"{bound:.3f}".rstrip("0").rstrip(".")
            lines.append(f'http_request_duration_seconds_bucket{{le="{label}"}} {count}')
        lines += [f"http_request_duration_seconds_sum {latency_sum}", f"http_request_duration_seconds_count {latency_count}"]
        lines += [
            "# HELP config_loaded Whether a valid config file is loaded (1) or not (0).",
            "# TYPE config_loaded gauge",
            f"config_loaded {1 if config.values else 0}",
            "# HELP config_last_load_timestamp_seconds When the config file was last loaded successfully.",
            "# TYPE config_last_load_timestamp_seconds gauge",
            f"config_last_load_timestamp_seconds {config.loaded_at}",
            "# HELP config_loads_total Attempts to load the config file.",
            "# TYPE config_loads_total counter",
            *(f'config_loads_total{{result="{result}"}} {n}' for result, n in sorted(loads.items())),
        ]
        return "\n".join(lines) + "\n"


class Config:
    """The secrets file, re-read when its modification time or size changes."""

    def __init__(self, path: Path, metrics: Metrics) -> None:
        self.path, self.metrics = path, metrics
        self.lock = threading.Lock()
        self.values: dict[str, str] | None = None
        self.stamp: tuple[float, int] | None = None
        self.loaded_at = 0.0
        self.error = "not loaded yet"

    def refresh(self) -> None:
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            with self.lock:
                if self.error != "file missing":
                    LOG.warning("config file missing", extra={"fields": {"path": str(self.path)}})
                self.values, self.stamp, self.error = None, None, "file missing"
            return
        stamp = (stat.st_mtime, stat.st_size)
        with self.lock:
            if stamp == self.stamp:
                return
            self.stamp = stamp
            try:
                raw = json.loads(self.path.read_text())
                missing = [k for k in REQUIRED_KEYS if not raw.get(k)]
                if missing:
                    raise ValueError(f"missing keys: {', '.join(missing)}")
            except (OSError, ValueError) as exc:
                # Keep serving with the last good values if there were any; readiness reports the problem.
                self.error = f"invalid config: {exc}"
                self.metrics.config_loads["failure"] += 1
                LOG.error("config file rejected", extra={"fields": {"path": str(self.path), "reason": str(exc)}})
                return
            self.values = {k: str(v) for k, v in raw.items()}
            self.loaded_at = time.time()
            self.error = ""
            self.metrics.config_loads["success"] += 1
            # Log which secret version is in use, never the value.
            LOG.info("config loaded", extra={"fields": {"token_sha256_prefix": fingerprint(self.values["upstream_token"])}})

    def ready(self) -> tuple[bool, str]:
        self.refresh()
        with self.lock:
            if self.values is None:
                return False, self.error
            return (True, "ok") if not self.error else (True, f"serving last good config; {self.error}")


def fingerprint(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()[:8]


def make_handler(config: Config, metrics: Metrics) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "service-baseline"
        sys_version = ""

        def do_GET(self) -> None:
            started = time.perf_counter()
            path = urlparse(self.path).path
            content_type = "application/json"
            text = ""
            body: dict = {}
            if path == "/health":
                status, body = 200, {"status": "ok"}
            elif path == "/ready":
                ok, reason = config.ready()
                status, body = (200 if ok else 503), {"ready": ok, "reason": reason}
            elif path == "/metrics":
                status, text, content_type = 200, metrics.render(config), "text/plain; version=0.0.4"
            elif path == "/":
                ok, _ = config.ready()
                if ok:
                    with config.lock:
                        upstream = config.values["upstream_url"]
                        token = config.values["upstream_token"]
                    status, body = 200, {"service": "service-baseline", "upstream": upstream, "token": fingerprint(token)}
                else:
                    status, body = 503, {"error": "not configured"}
            else:
                status, body = 404, {"error": "not found"}
            payload = text.encode() if path == "/metrics" else (json.dumps(body) + "\n").encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(payload)
            if path not in ("/metrics", "/health", "/ready"):
                # Unknown paths share one label so a scanner cannot blow up metric cardinality.
                metrics.record(self.command, path if status != 404 else "other", status, time.perf_counter() - started)

        def log_message(self, fmt: str, *args: object) -> None:
            return

    return Handler


def make_server(host: str = "0.0.0.0", port: int = PORT, config_file: Path = CONFIG_FILE) -> ThreadingHTTPServer:
    metrics = Metrics()
    config = Config(config_file, metrics)
    config.refresh()
    server = ThreadingHTTPServer((host, port), make_handler(config, metrics))
    server.daemon_threads = True
    return server


def main() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    server = make_server()

    def stop(signum: int, _frame: object) -> None:
        # Kubernetes sends SIGTERM after the preStop hook. Finish in-flight requests, then exit.
        LOG.info("shutting down", extra={"fields": {"signal": signal.Signals(signum).name}})
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    LOG.info("listening", extra={"fields": {"port": PORT, "config_file": str(CONFIG_FILE)}})
    server.serve_forever()
    server.server_close()


if __name__ == "__main__":
    main()
