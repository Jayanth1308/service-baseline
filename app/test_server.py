import threading
import unittest
from http.client import HTTPConnection

import server


class MetricsTest(unittest.TestCase):
    def test_health_and_metrics(self) -> None:
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            connection = HTTPConnection("127.0.0.1", port, timeout=2)
            connection.request("GET", "/health")
            health = connection.getresponse()
            self.assertEqual(health.status, 200)
            health.read()

            connection.request("GET", "/metrics")
            metrics = connection.getresponse()
            body = metrics.read().decode()
            self.assertIn("http_requests_total", body)
            self.assertIn('path="/health"', body)
            self.assertIn('status="200"', body)
            connection.close()
        finally:
            httpd.shutdown()


if __name__ == "__main__":
    unittest.main()
