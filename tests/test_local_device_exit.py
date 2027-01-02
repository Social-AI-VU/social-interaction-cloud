"""Check that local devices stop without errors and can start again, on an owned, temporary Redis server."""

import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

import redis

REPOSITORY = Path(__file__).resolve().parents[1]

# It needs a process of its own, because SICApplication ends its process. The fake sounddevice makes it work on a
# computer without audio.
PROGRAM = """
import atexit
import sys
import time
from unittest.mock import MagicMock

sounddevice = sys.modules["sounddevice"] = MagicMock()
sounddevice.RawOutputStream.return_value.close.side_effect = lambda: print("STREAM CLOSED", flush=True)


def open_microphone(**kwargs):
    # The real sounddevice is imported at this moment, and closes all audio when Python ends
    closed = []

    def close_audio():
        closed.append(True)
        time.sleep(0.3)

    def read(frames):
        time.sleep(0.02)
        if closed:
            raise RuntimeError("PortAudio not initialized")
        return bytes(2 * frames), False

    atexit.register(close_audio)
    stream = MagicMock()
    stream.read.side_effect = read
    return stream


sounddevice.RawInputStream.side_effect = open_microphone

from sic_framework.devices.{module} import {device}


def main():
    # A local variable, because SICApplication must also stop a device that the program no longer uses
    device = {device}()
    device.{component}
    print("STOPPING {{}}".format(time.time()), flush=True)
    sys.exit()


main()
"""

RESTART_PROGRAM = """
import sys
import time
from unittest.mock import MagicMock

sounddevice = sys.modules["sounddevice"] = MagicMock()
stream = sounddevice.RawOutputStream.return_value
stream.latency = 0

from sic_framework.core.message_python2 import AudioRequest
from sic_framework.core.sic_application import SICApplication
from sic_framework.devices.{module} import {device}


def check_one_listener(channel):
    # A component that was replaced must not answer requests anymore. Redis can need a moment to remove a listener.
    for _ in range(40):
        ((_, listeners),) = SICApplication().get_redis_instance()._redis.pubsub_numsub(channel)
        if listeners == 1:
            return
        time.sleep(0.05)
    raise AssertionError("{{}} components listen to the same requests".format(listeners))


def play(device):
    check_one_listener(device.{component}.request_reply_channel)
    stream.write.reset_mock()
    device.{component}.request(AudioRequest(bytes(8000), 44100), timeout=10)
    assert stream.write.called, "No audio was played"


first = {device}()
second = {device}()
play(second)
second.stop_device()
play(first)
print("FIRST STILL WORKS", flush=True)
first.stop_device()
new = {device}()
play(new)
print("NEW DEVICE WORKS", flush=True)
first.stop_device()
assert {device}().manager is None, "A second manager was started"
play(new)
print("STOPPING {{}}".format(time.time()), flush=True)
"""


class LocalDeviceExitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        executable = os.environ.get("SIC_TEST_REDIS_EXECUTABLE") or shutil.which("redis-server")
        if not executable:
            raise unittest.SkipTest("Set SIC_TEST_REDIS_EXECUTABLE or install redis-server to run integration tests")
        folder = tempfile.TemporaryDirectory(prefix="sic-device-exit-tests-")
        cls.addClassCleanup(folder.cleanup)
        # Select an unused port and never attach to an existing/shared server.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        password = uuid.uuid4().hex
        process = subprocess.Popen(
            # The server picks its role from the name it was started with, so do not follow the symlink.
            [str(Path(executable).absolute()), "--bind", "127.0.0.1", "--port", str(port), "--save", "",
             "--appendonly", "no", "--requirepass", password],
            cwd=folder.name,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        cls.addClassCleanup(process.wait, 10)
        cls.addClassCleanup(process.terminate)

        path = os.pathsep.join(filter(None, [str(REPOSITORY), os.environ.get("PYTHONPATH")]))
        cls.environment = dict(os.environ, DB_IP="127.0.0.1", DB_PORT=str(port), DB_PASS=password, PYTHONPATH=path,
                               PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        with redis.Redis(port=port, password=password, socket_connect_timeout=0.2) as client:
            for _ in range(50):
                try:
                    client.ping()
                    return
                except redis.exceptions.RedisError:
                    time.sleep(0.1)
        raise RuntimeError("Temporary Redis did not become ready")

    def check_exit(self, **program):
        result = subprocess.run(
            [sys.executable, "-c", PROGRAM.format(**program)], env=self.environment,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", timeout=60,
        )
        end = time.time()

        self.assertEqual(0, result.returncode, result.stdout)
        output = self.check_stop(result.stdout, end)
        self.assertIn("Stopping device " + program["device"], output)
        self.assertRegex(output, "Component .* stopped successfully")
        return output

    def check_stop(self, output, end):
        begin = re.search(r"STOPPING ([\d.]+)", output)
        self.assertIsNotNone(begin, output)
        output = output[begin.end():]
        self.assertNotRegex(output, "WARNING|ERROR|CRITICAL|Traceback")
        # One request without an answer already takes 5 seconds
        self.assertLess(end - float(begin.group(1)), 4, output)
        # The application stops everything itself. A manager that ends the process prevents that.
        self.assertIn("All components stopped", output)
        return output

    def test_desktop(self):
        output = self.check_exit(module="desktop", device="Desktop", component="speakers")
        self.assertIn("STREAM CLOSED", output)

    def test_microphone(self):
        # The microphone must stop before sounddevice closes the audio, or it logs an error for every read
        self.check_exit(module="desktop", device="Desktop", component="mic")

    def test_nao_stub(self):
        self.check_exit(module="nao_stub", device="NaoStub", component="motion")

    def check_restart(self, **program):
        result = subprocess.run(
            [sys.executable, "-c", RESTART_PROGRAM.format(**program)], env=self.environment,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", timeout=100,
        )
        end = time.time()
        self.assertEqual(0, result.returncode, result.stdout)
        self.assertIn("FIRST STILL WORKS", result.stdout)
        self.assertIn("NEW DEVICE WORKS", result.stdout)
        self.check_stop(result.stdout, end)

    def test_restart_desktop(self):
        self.check_restart(module="desktop", device="Desktop", component="speakers")

    def test_restart_nao_stub(self):
        self.check_restart(module="nao_stub", device="NaoStub", component="speaker")


if __name__ == "__main__":
    unittest.main()
