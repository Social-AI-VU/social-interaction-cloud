"""Run the local node on an owned, temporary, loopback Redis server, and use it like a lab user would."""

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid

import redis

try:
    import openai  # noqa: F401, the LLM service needs it
    from sic_framework.node import host
except ImportError as e:  # pragma: no cover
    raise unittest.SkipTest("local-node extra not installed: {}".format(e))

from sic_framework.core.message_python2 import (
    SICFailureMessage,
    SICPingRequest,
    SICPongMessage,
    SICStopServerRequest,
)
from sic_framework.core.sic_redis import SICRedisConnection
from sic_framework.core.utils import is_sic_instance

# A name that never resolves to an address. So these tests also show that SIC uses SIC_IP only as a label.
SIC_IP = "gx10-lab-test.invalid"
CHANNEL = "sic:cm:LLM:" + SIC_IP

# What a lab user runs. It needs a process of its own, because SICApplication handles the signals and the exit of
# its process, and because a user does not share the environment of the node.
USER_PROGRAM = """
import json
from sic_framework.services.llm import LLM, LLMConf, LLMRequest

llm = LLM(ip={ip!r}, conf=LLMConf(provider="local", model="test"))
reply = llm.request(LLMRequest("Hello"), timeout=30)
print("RESULT " + json.dumps([type(reply).__name__, reply.response, reply.error]), flush=True)
""".format(ip=SIC_IP)


class LocalNodeIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        executable = os.environ.get("SIC_TEST_REDIS_EXECUTABLE") or shutil.which("redis-server")
        if not executable:
            raise unittest.SkipTest("Set SIC_TEST_REDIS_EXECUTABLE or install redis-server to run integration tests")
        folder = tempfile.TemporaryDirectory(prefix="sic-node-tests-")
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        port, password = cls.start_redis(executable)

        environment = patch.dict(os.environ, {
            "DB_IP": "127.0.0.1", "DB_PORT": str(port), "DB_PASS": password, "SIC_IP": SIC_IP,
            "LOCAL_LLM_URL": "http://127.0.0.1:9/v1",  # Nothing listens on this port
            "LOCAL_MODEL_KEY": "dummy",
        })
        environment.start()
        cls.addClassCleanup(environment.stop)

    @classmethod
    def start_redis(cls, executable):
        """
        Start a Redis server for these tests only.

        :return: Tuple of (port, password)
        """
        # Select an unused port and never attach to an existing/shared server.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        password = uuid.uuid4().hex
        # The server picks its role from the name it was started with, so do not follow the symlink.
        process = subprocess.Popen(
            [str(Path(executable).absolute()), "--bind", "127.0.0.1", "--port", str(port), "--save", "",
             "--appendonly", "no", "--requirepass", password],
            cwd=cls.folder,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        cls.addClassCleanup(process.wait, 5)
        cls.addClassCleanup(process.kill)

        with redis.Redis(host="127.0.0.1", port=port, password=password, socket_connect_timeout=0.2) as client:
            for _ in range(50):
                if process.poll() is not None:
                    raise RuntimeError("Temporary Redis exited during startup")
                try:
                    # The unique password prevents using a different server on the same port
                    client.ping()
                    return port, password
                except (redis.exceptions.ConnectionError, redis.exceptions.TimeoutError):
                    time.sleep(0.1)
        raise RuntimeError("Temporary Redis did not become ready")

    def setUp(self):
        config = self.folder / "node.yaml"
        config.write_text("services:\n  - llm\n", encoding="utf-8")
        self.health_file = self.folder / "healthy"
        self.node = host.SICNodeHost(str(config), health_file=str(self.health_file), check_interval=0.5)
        self.exit_codes = []
        self.thread = threading.Thread(target=lambda: self.exit_codes.append(self.node.run()), daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_node)

        # The node writes the health file when everything has started
        deadline = time.monotonic() + 60
        while not self.health_file.exists():
            if not self.thread.is_alive() or time.monotonic() > deadline:
                self.fail("The node did not start")
            time.sleep(0.05)

        self.client = SICRedisConnection()
        self.addCleanup(self.client.close)

    def stop_node(self):
        self.node.stop()
        self.thread.join(30)

    def assert_node_answers(self):
        reply = self.client.request(CHANNEL, SICPingRequest(), timeout=5)
        self.assertTrue(is_sic_instance(reply, SICPongMessage))

    def test_a_user_cannot_stop_the_node(self):
        self.assert_node_answers()
        reply = self.client.request(SIC_IP, SICStopServerRequest(), timeout=5)
        self.assertTrue(is_sic_instance(reply, SICFailureMessage))
        self.assert_node_answers()

    def test_a_user_gets_an_error_when_the_model_server_is_down(self):
        environment = {name: value for name, value in os.environ.items() if name != "SIC_IP"}
        environment["PYTHONPATH"] = os.pathsep.join(filter(None, [os.getcwd(), environment.get("PYTHONPATH")]))
        # Run it in the temporary folder, because the application can write files
        program = subprocess.run(
            [sys.executable, "-c", USER_PROGRAM], env=environment, cwd=self.folder, timeout=90,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
        )

        results = [line for line in program.stdout.splitlines() if line.startswith("RESULT ")]
        self.assertEqual(1, len(results), program.stdout)
        name, response, error = json.loads(results[0][len("RESULT "):])
        self.assertEqual(("LLMResponse", ""), (name, response))
        self.assertIn("APIConnectionError", error)
        self.assert_node_answers()

    def test_stopping_the_node_does_not_end_the_process(self):
        self.stop_node()

        self.assertFalse(self.thread.is_alive())
        self.assertEqual([host.STOPPED], self.exit_codes)
        self.assertFalse(self.health_file.exists())
        with self.assertRaises(TimeoutError):
            self.client.request(CHANNEL, SICPingRequest(), timeout=0.5)


if __name__ == "__main__":
    unittest.main()
