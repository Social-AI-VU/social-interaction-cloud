"""Check that log messages are not lost and that a stop does not hang, on an owned, temporary Redis server."""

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

# Each message before "MESSAGE 2." gives a problem. The messages after it must still arrive.
PROBLEMS_PROGRAM = """
import sys
import time
from sic_framework.core import sic_logging
from sic_framework.core.sic_application import SICApplication

problem, log_dir = sys.argv[1:]
client_log = sic_logging.SIC_CLIENT_LOG
app = SICApplication()
app.set_log_file_path(log_dir)
app.get_redis_instance()
app.logger.info("MESSAGE 0.")
time.sleep(0.5)
if problem == "characters":
    app.logger.info("MESSAGE 1. \\u4f60\\u597d")
elif problem == "error":
    client_log.logfile.close()  # the next write raises an error
    app.logger.info("MESSAGE 1.")
    time.sleep(0.5)
    client_log.logfile = None
elif problem == "busy":
    with client_log.file_lock:
        app.logger.info("MESSAGE 1.")
        time.sleep(1)
for i in range(2, 5):
    app.logger.info("MESSAGE {}.".format(i))
app.cleanup_resources()
"""


class LastLogMessagesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Start a temporary Redis server and set cls.environment
        test_local_device_exit.LocalDeviceExitTests.setUpClass.__func__(cls)

    def run_process(self, program, argument, **environment):
        """Return the output and the text of the log file."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as log_dir:
            result = subprocess.run(
                [sys.executable, "-c", program, str(argument), log_dir], env=dict(self.environment, **environment),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", timeout=20,
            )
            log = "".join(path.read_text(encoding="utf-8") for path in Path(log_dir).glob("*.log"))
        self.assertEqual(0, result.returncode, result.stdout)
        return result.stdout, log

    def run_program(self, seconds_per_message):
        """Return the output, the text of the log file and how long the stop took."""
        output, log = self.run_process(PROGRAM, seconds_per_message)
        stopped = re.search(r"STOPPED AFTER ([\d.]+)", output)
        self.assertIsNotNone(stopped, output)
        return output, log, float(stopped.group(1))

    def check_messages(self, text, expected):
        self.assertEqual(expected, re.findall(r"MESSAGE (\d+)\.", text), text)

    def test_slow_listener_shows_all_messages(self):
        output, log, _ = self.run_program(seconds_per_message=0.02)
        for text in (output, log):
            self.assertEqual([str(i) for i in range(20)], re.findall(r"MESSAGE (\d+)\.", text), text)
            self.assertIn("All components stopped", text)

    def test_blocked_listener_does_not_hang_the_stop(self):
        output, _, seconds = self.run_program(seconds_per_message=60)
        self.assertLess(seconds, 5, output)

    def test_characters_that_the_terminal_does_not_support(self):
        # ASCII gives the same problem on every computer as the default encoding on Windows
        output, log = self.run_process(PROBLEMS_PROGRAM, "characters", PYTHONIOENCODING="ascii")
        self.check_messages(output, list("01234"))
        self.check_messages(log, list("01234"))
        self.assertIn("MESSAGE 1. ??", output)
        self.assertIn("MESSAGE 1. \u4f60\u597d", log)

    def test_error_in_the_log_file_does_not_stop_later_messages(self):
        output, log = self.run_process(PROBLEMS_PROGRAM, "error")
        self.check_messages(output, list("01234"))
        self.check_messages(log, list("0234"))
        self.assertEqual(1, output.count("could not write to the log file"), output)

    def test_busy_log_file_loses_no_messages(self):
        output, log = self.run_process(PROBLEMS_PROGRAM, "busy")
        self.check_messages(output, list("01234"))
        self.check_messages(log, list("01234"))


if __name__ == "__main__":
    unittest.main()
