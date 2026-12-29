"""Check the exit code and the cleanup of programs that end in different ways, without Redis."""

import os
from pathlib import Path
import subprocess
import sys
import unittest

REPOSITORY = Path(__file__).resolve().parents[1]

# Each program needs a process of its own, because this is about the end of the process.
START = """
import signal
import sys
from sic_framework.core.sic_application import SICApplication

app = SICApplication()
print("BUFFERED OUTPUT")
"""

# A device with a real SSH connection. paramiko is imported after the application starts, as for a robot.
SSH_DEVICE = """
import subprocess
import paramiko

server = subprocess.Popen([sys.executable, "-c", {server!r}], stdout=subprocess.PIPE, text=True)
port = int(server.stdout.readline())
client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect("127.0.0.1", port, "user", "password", look_for_keys=False, allow_agent=False, timeout=20)


class Robot:
    name = "Robot"
    connectors = {{}}

    def stop_device(self):
        _, stdout, _ = client.exec_command("stop the robot", timeout=20)
        stdout.read()
        client.close()
        print("SERVER GOT: " + server.communicate(timeout=20)[0])


robot = Robot()
app.register_device(robot)
"""

SSH_SERVER = """
import socket
import threading
import paramiko

done = threading.Event()


class Server(paramiko.ServerInterface):
    def check_auth_password(self, username, password):
        return paramiko.AUTH_SUCCESSFUL

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED

    def check_channel_exec_request(self, channel, command):
        print(command.decode(), flush=True)
        threading.Timer(0.1, channel.close).start()
        return True


listener = socket.socket()
listener.bind(("127.0.0.1", 0))
listener.listen(1)
listener.settimeout(20)
print(listener.getsockname()[1], flush=True)
transport = paramiko.Transport(listener.accept()[0])
transport.add_server_key(paramiko.RSAKey.generate(2048))
transport.start_server(server=Server())
transport.join(30)
"""


class ExitCodeTests(unittest.TestCase):
    def check(self, end, code, traceback=False, start=START):
        """Run a program that ends with this code, and return its output."""
        path = os.pathsep.join(filter(None, [str(REPOSITORY), os.environ.get("PYTHONPATH")]))
        # Port 1 has no Redis server. The output must be buffered, because SIC has to write that at the end.
        environment = dict(os.environ, DB_IP="127.0.0.1", DB_PORT="1", PYTHONPATH=path, PYTHONIOENCODING="utf-8")
        environment.pop("PYTHONUNBUFFERED", None)
        result = subprocess.run(
            [sys.executable, "-c", start + end], env=environment,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", timeout=60,
        )
        self.assertEqual(code, result.returncode, result.stdout)
        self.assertEqual(1 if traceback else 0, result.stdout.count("Traceback"), result.stdout)
        self.assertIn("BUFFERED OUTPUT", result.stdout)
        self.assertEqual(1, result.stdout.count("All components stopped"), result.stdout)
        return result.stdout

    def test_end_of_the_program(self):
        self.check("", 0)

    def test_sys_exit_keeps_its_code(self):
        self.check("sys.exit(3)", 3)

    def test_uncaught_exception(self):
        self.check("raise ValueError('broken')", 1, traceback=True)

    def test_shutdown(self):
        self.check("app.shutdown()", 0)

    def test_shutdown_after_a_handled_error(self):
        self.check("try:\n    1 / 0\nexcept Exception:\n    pass\nfinally:\n    app.shutdown()", 0)

    def test_shutdown_in_finally_shows_the_error(self):
        output = self.check("try:\n    1 / 0\nfinally:\n    app.shutdown()", 1, traceback=True)
        self.assertIn("ZeroDivisionError", output)

    def test_shutdown_in_finally_keeps_the_code_of_sys_exit(self):
        self.check("try:\n    sys.exit(3)\nfinally:\n    app.shutdown()", 3)

    def test_shutdown_in_finally_shows_the_message_of_sys_exit(self):
        self.assertIn("no robot", self.check("try:\n    sys.exit('no robot')\nfinally:\n    app.shutdown()", 1))

    def test_ctrl_c_while_the_program_handles_an_error(self):
        self.check("try:\n    1 / 0\nexcept Exception:\n    signal.raise_signal(signal.SIGINT)", 0)

    def test_failed_redis_connection(self):
        self.check("app.get_redis_instance()", 1, traceback=True)

    def test_shutdown_after_a_failed_redis_connection(self):
        self.check("try:\n    app.get_redis_instance()\nexcept Exception:\n    pass\napp.shutdown()", 1)

    def test_shutdown_after_a_background_error(self):
        end = (
            "import threading\n"
            "threading.Timer(0.1, app.report_background_exception, [RuntimeError('robot stopped')]).start()\n"
            "app.shutdown_event.wait(20)\n"
            "app.shutdown()"
        )
        self.assertIn("robot stopped", self.check(end, 1))

    def test_shutdown_after_a_handled_background_error(self):
        end = (
            "app.report_background_exception(RuntimeError('robot stopped'))\n"
            "try:\n    app.check_health()\nexcept RuntimeError:\n    print('HANDLED')\n"
            "app.shutdown()"
        )
        self.assertIn("HANDLED", self.check(end, 0))

    def test_shutdown_after_a_background_error_keeps_the_code_of_sys_exit(self):
        end = (
            "app.report_background_exception(RuntimeError('robot stopped'))\n"
            "try:\n    sys.exit(3)\nfinally:\n    app.shutdown()"
        )
        self.check(end, 3)

    def test_robot_is_stopped_before_ssh_closes(self):
        start = START + SSH_DEVICE.format(server=SSH_SERVER)
        self.assertIn("SERVER GOT: stop the robot", self.check("sys.exit(3)", 3, start=start))


if __name__ == "__main__":
    unittest.main()
