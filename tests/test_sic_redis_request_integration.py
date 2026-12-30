"""Exercise request cleanup with an owned, temporary, loopback Redis server."""

import os
from pathlib import Path
import pickle
import queue
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
import uuid

import redis

from sic_framework.core.message_python2 import SICFailureMessage, SICMessage, SICRequest
from sic_framework.core.sic_redis import SICRedisConnection


class EchoRequest(SICRequest):
    def __init__(self, payload):
        super(EchoRequest, self).__init__()
        self.payload = payload


class EchoReply(SICMessage):
    def __init__(self, payload):
        self.payload = payload


class RequestLifecycleIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        executable = os.environ.get("SIC_TEST_REDIS_EXECUTABLE") or shutil.which("redis-server")
        if not executable:
            raise unittest.SkipTest("Set SIC_TEST_REDIS_EXECUTABLE or install redis-server to run integration tests")
        # The server picks its role from the name it was started with, so do not follow the symlink.
        executable = str(Path(executable).absolute())
        if not Path(executable).is_file():
            raise RuntimeError("Redis executable does not exist: " + executable)

        # Select an unused port and never attach to an existing/shared server.
        with socket.socket() as probe:
            if sys.platform == "win32":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]

        temporary_directory = tempfile.TemporaryDirectory(prefix="sic-request-tests-")
        cls.addClassCleanup(temporary_directory.cleanup)
        password = uuid.uuid4().hex
        creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        process = subprocess.Popen(
            [executable, "--bind", "127.0.0.1", "--port", str(port), "--save", "", "--appendonly", "no",
             "--requirepass", password],
            cwd=temporary_directory.name,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )

        def stop_owned_server():
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)

        cls.addClassCleanup(stop_owned_server)
        probe_client = redis.Redis(host="127.0.0.1", port=port, password=password,
                                   socket_connect_timeout=0.2, socket_timeout=0.2)
        cls.addClassCleanup(probe_client.close)
        for _ in range(50):
            if process.poll() is not None:
                raise RuntimeError("Temporary Redis exited during startup")
            try:
                # The unique password also prevents using a different server
                # if another process happened to bind the selected port first.
                if probe_client.ping():
                    break
            except (redis.exceptions.ConnectionError, redis.exceptions.TimeoutError):
                time.sleep(0.1)
        else:
            raise RuntimeError("Temporary Redis did not become ready")

        environment = patch.dict(os.environ, {"DB_IP": "127.0.0.1", "DB_PORT": str(port), "DB_PASS": password})
        environment.start()
        cls.addClassCleanup(environment.stop)

    def setUp(self):
        self.client = SICRedisConnection()
        self.addCleanup(self.client.close)
        self.server = SICRedisConnection()
        self.addCleanup(self.server.close)
        self.listeners = []
        original_register = self.client.register_message_handler

        def record_listener(*args, **kwargs):
            listener = original_register(*args, **kwargs)
            self.listeners.append(listener)
            return listener

        self.client.register_message_handler = record_listener
        self.channel = "test:request-lifecycle:" + uuid.uuid4().hex
        self.addCleanup(self.release_test_listeners)

    def release_test_listeners(self):
        # Also clean up on the pre-fix failure path, keeping this test isolated.
        for listener in self.listeners:
            self.client.unregister_callback(listener)
            listener.pubsub.close()

    def assert_no_reply_listeners(self):
        self.assertEqual([], self.client._running_callbacks)
        self.assertTrue(all(not listener.is_alive() for listener in self.listeners))

    def start_echo_server(self):
        listener = self.server.register_request_handler(self.channel, lambda request: EchoReply(request.payload))
        self.addCleanup(listener.pubsub.close)
        self.addCleanup(self.server.unregister_callback, listener)

    def test_success_cleans_up_and_matches_reply(self):
        self.start_echo_server()
        request = EchoRequest(b"hello")
        reply = self.client.request(self.channel, request, timeout=5)

        self.assertEqual(b"hello", reply.payload)
        self.assertEqual(request._request_id, reply._request_id)
        self.assert_no_reply_listeners()

    def test_twenty_timeouts_do_not_accumulate_reply_listeners(self):
        for attempt in range(20):
            with self.subTest(attempt=attempt + 1):
                with self.assertRaises(TimeoutError):
                    self.client.request(self.channel, EchoRequest(b"no server"), timeout=0.01)
                self.assert_no_reply_listeners()

    def test_success_after_timeout_on_the_same_connection(self):
        with self.assertRaises(TimeoutError):
            self.client.request(self.channel, EchoRequest(b"first"), timeout=0.01)
        self.assert_no_reply_listeners()

        self.start_echo_server()
        reply = self.client.request(self.channel, EchoRequest(b"second"), timeout=5)

        self.assertEqual(b"second", reply.payload)
        self.assert_no_reply_listeners()

    def test_handler_exception_gives_a_failure_reply_and_the_next_request_succeeds(self):
        def handler(request):
            if request.payload == b"fail":
                raise ValueError("429 Too Many Requests")
            return EchoReply(request.payload)

        logger = Mock()
        listener = self.server.register_request_handler(self.channel, handler, logger=logger)
        self.addCleanup(listener.pubsub.close)
        self.addCleanup(self.server.unregister_callback, listener)

        reply = self.client.request(self.channel, EchoRequest(b"fail"), timeout=5)
        self.assertIsInstance(reply, SICFailureMessage)
        self.assertEqual("ValueError: 429 Too Many Requests", reply.message)
        logger.exception.assert_called_once()

        reply = self.client.request(self.channel, EchoRequest(b"hello"), timeout=5)
        self.assertEqual(b"hello", reply.payload)

    def test_unreadable_messages_are_skipped_and_reported_once(self):
        unreadable = [
            b"\x80\x02cno_such_module\nUnknownMessage\n)\x81.",  # a class that this program does not have
            b"\x0a\x05\xff not a pickle",
            pickle.dumps({"not": "a SICMessage"}, protocol=2),
        ]
        received = queue.Queue()
        logger = Mock()
        messages = self.server.register_message_handler(self.channel, received.put, logger=logger)
        requests = self.server.register_request_handler(
            self.channel, lambda request: EchoReply(request.payload), logger=Mock()
        )
        for listener in (messages, requests):
            self.addCleanup(listener.pubsub.close)
            self.addCleanup(self.server.unregister_callback, listener)

        for data in unreadable:
            self.client._redis.publish(self.channel, data)
        self.client.send_message(self.channel, EchoReply(b"hello"))

        self.assertEqual(b"hello", received.get(timeout=5).payload)
        self.assertEqual(b"again", self.client.request(self.channel, EchoRequest(b"again"), timeout=5).payload)
        logger.error.assert_called_once()
        self.assertIn(self.channel, logger.error.call_args[0][0])
        self.assertIn("no_such_module", logger.error.call_args[0][0])

    def test_send_exception_cleans_up_a_real_listener(self):
        with patch.object(self.client, "send_message", side_effect=RuntimeError("publish failed")):
            with self.assertRaises(RuntimeError):
                self.client.request(self.channel, EchoRequest(b"hello"))
        self.assert_no_reply_listeners()

    def test_nonblocking_request_creates_no_reply_listener(self):
        reply = self.client.request(self.channel, EchoRequest(b"fire and forget"), block=False)

        self.assertIsNone(reply)
        self.assertEqual([], self.listeners)
        self.assert_no_reply_listeners()


if __name__ == "__main__":
    unittest.main()
