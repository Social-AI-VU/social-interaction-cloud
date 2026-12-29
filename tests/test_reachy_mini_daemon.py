"""Check how SIC waits for the Reachy Mini daemon, with a fake daemon and without the Reachy SDK."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading
import time
import unittest
from unittest.mock import MagicMock

from sic_framework.devices.common_reachy_mini.reachy_mini_daemon import wait_for_daemon


class WaitForDaemonTests(unittest.TestCase):
    def setUp(self):
        self.statuses = []  # the answers of the daemon. None is an answer that is not a status. The last one stays
        test = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                status = test.statuses.pop(0) if len(test.statuses) > 1 else test.statuses[0]
                self.send_response(200 if status else 503)
                self.end_headers()
                self.wfile.write(json.dumps(status).encode())

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.url = "http://127.0.0.1:{}/api/daemon/status".format(server.server_port)
        self.process = MagicMock()
        self.process.poll.return_value = None

    def wait(self, timeout=10):
        wait_for_daemon(self.process, timeout, MagicMock(), url=self.url, interval=0.01)

    def test_waits_until_a_slow_daemon_is_running(self):
        self.statuses = [None, {"state": "starting"}, {"state": "starting"}, {"state": "running"}]
        self.wait()
        self.assertEqual([{"state": "running"}], self.statuses)

    def test_reports_the_error_of_a_daemon_that_keeps_running(self):
        self.statuses = [{"state": "starting"}, {"state": "error", "error": "No serial port found."}]
        with self.assertRaisesRegex(ConnectionError, "No serial port found.*USB cable"):
            self.wait()

    def test_reports_at_once_that_the_daemon_stopped(self):
        self.statuses = [None]
        self.process.poll.side_effect = [None, 3]
        begin = time.monotonic()
        with self.assertRaisesRegex(ConnectionError, "exit code 3.*port 8000"):
            self.wait(timeout=60)
        self.assertLess(time.monotonic() - begin, 10)

    def test_stops_waiting_after_the_maximum_time(self):
        self.statuses = [{"state": "starting"}]
        with self.assertRaisesRegex(ConnectionError, "not ready after .*DAEMON_START_TIMEOUT"):
            self.wait(timeout=0.2)


if __name__ == "__main__":
    unittest.main()
