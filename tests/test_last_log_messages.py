"""Check that a stop shows the last log messages and does not hang, on an owned, temporary Redis server."""

from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

import test_local_device_exit

# It needs a process of its own, because SICApplication is shared by the whole process
PROGRAM = """
import sys
import time
from sic_framework.core import sic_logging
from sic_framework.core.sic_application import SICApplication

seconds_per_message, log_dir = float(sys.argv[1]), sys.argv[2]
client_log = sic_logging.SIC_CLIENT_LOG
handle = client_log._handle_redis_log_message


def handle_slowly(message):
    time.sleep(seconds_per_message)
    handle(message)


client_log._handle_redis_log_message = handle_slowly
app = SICApplication()
app.set_log_file_path(log_dir)
app.get_redis_instance()
for i in range(20):
    app.logger.info("MESSAGE {}.".format(i))
start = time.time()
app.cleanup_resources()
print("STOPPED AFTER {}".format(time.time() - start), flush=True)
"""


class LastLogMessagesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Start a temporary Redis server and set cls.environment
        test_local_device_exit.LocalDeviceExitTests.setUpClass.__func__(cls)

    def run_program(self, seconds_per_message):
        """Return the output, the text of the log file and how long the stop took."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as log_dir:
            result = subprocess.run(
                [sys.executable, "-c", PROGRAM, str(seconds_per_message), log_dir], env=self.environment,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", timeout=20,
            )
            log = "".join(path.read_text() for path in Path(log_dir).glob("*.log"))
        self.assertEqual(0, result.returncode, result.stdout)
        stopped = re.search(r"STOPPED AFTER ([\d.]+)", result.stdout)
        self.assertIsNotNone(stopped, result.stdout)
        return result.stdout, log, float(stopped.group(1))

    def test_slow_listener_shows_all_messages(self):
        output, log, _ = self.run_program(seconds_per_message=0.02)
        for text in (output, log):
            self.assertEqual([str(i) for i in range(20)], re.findall(r"MESSAGE (\d+)\.", text), text)
            self.assertIn("All components stopped", text)

    def test_blocked_listener_does_not_hang_the_stop(self):
        output, _, seconds = self.run_program(seconds_per_message=60)
        self.assertLess(seconds, 5, output)


if __name__ == "__main__":
    unittest.main()
