"""Request lifecycle regression tests that do not require a Redis server."""

import unittest
from unittest.mock import Mock, patch

from sic_framework.core.message_python2 import SICMessage, SICRequest
from sic_framework.core.sic_redis import SICRedisConnection


class RequestLifecycleTests(unittest.TestCase):
    def setUp(self):
        # Avoid connecting to Redis while exercising the real request() method.
        self.connection = SICRedisConnection.__new__(SICRedisConnection)
        self.connection._running_callbacks = []  # Keep __del__ harmless for this stub.
        self.listener = object()
        self.connection.register_message_handler = Mock(return_value=self.listener)
        self.connection.unregister_callback = Mock()
        self.connection.send_message = Mock()
        self.channel = "test:request-lifecycle"
        self.request = SICRequest()

    def test_success_returns_matching_reply_and_cleans_up(self):
        expected_reply = SICMessage()
        expected_reply._request_id = self.request._request_id

        def send_reply(channel, request):
            self.assertEqual(channel, self.channel)
            self.connection.register_message_handler.assert_called_once()
            callback = self.connection.register_message_handler.call_args[0][1]
            # The request itself and another request's reply must be ignored.
            callback(request)
            unrelated_reply = SICMessage()
            unrelated_reply._request_id = request._request_id + 1
            callback(unrelated_reply)
            callback(expected_reply)

        self.connection.send_message.side_effect = send_reply
        reply = self.connection.request(self.channel, self.request, timeout=0.01)

        self.assertIs(reply, expected_reply)
        self.connection.unregister_callback.assert_called_once_with(self.listener)

    def test_timeout_cleans_up_before_raising(self):
        with self.assertRaisesRegex(TimeoutError, "Waiting for reply.*timed out"):
            self.connection.request(self.channel, self.request, timeout=0)

        self.connection.send_message.assert_called_once_with(self.channel, self.request)
        self.connection.unregister_callback.assert_called_once_with(self.listener)

    def test_send_exception_cleans_up_and_propagates(self):
        error = RuntimeError("publish failed")
        self.connection.send_message.side_effect = error

        with self.assertRaises(RuntimeError) as caught:
            self.connection.request(self.channel, self.request)

        self.assertIs(caught.exception, error)
        self.connection.unregister_callback.assert_called_once_with(self.listener)

    def test_wait_exception_cleans_up_and_propagates(self):
        error = RuntimeError("wait failed")
        with patch("sic_framework.core.sic_redis.threading.Event") as event_factory:
            event_factory.return_value.wait.side_effect = error
            with self.assertRaises(RuntimeError) as caught:
                self.connection.request(self.channel, self.request)

        self.assertIs(caught.exception, error)
        self.connection.unregister_callback.assert_called_once_with(self.listener)

    def test_keyboard_interrupt_during_wait_cleans_up(self):
        with patch("sic_framework.core.sic_redis.threading.Event") as event_factory:
            event_factory.return_value.wait.side_effect = KeyboardInterrupt()
            with self.assertRaises(KeyboardInterrupt):
                self.connection.request(self.channel, self.request)

        self.connection.unregister_callback.assert_called_once_with(self.listener)

    def test_nonblocking_request_does_not_register_or_wait(self):
        with patch("sic_framework.core.sic_redis.threading.Event") as event_factory:
            reply = self.connection.request(self.channel, self.request, block=False)
            event_factory.return_value.wait.assert_not_called()

        self.assertIsNone(reply)
        self.connection.send_message.assert_called_once_with(self.channel, self.request)
        self.connection.register_message_handler.assert_not_called()
        self.connection.unregister_callback.assert_not_called()

    def test_nonblocking_send_exception_does_not_clean_up_a_listener(self):
        self.connection.send_message.side_effect = RuntimeError("publish failed")
        with self.assertRaises(RuntimeError):
            self.connection.request(self.channel, self.request, block=False)

        self.connection.register_message_handler.assert_not_called()
        self.connection.unregister_callback.assert_not_called()

    def test_registration_exception_does_not_send_request(self):
        self.connection.register_message_handler.side_effect = RuntimeError("subscribe failed")
        with self.assertRaises(RuntimeError):
            self.connection.request(self.channel, self.request)

        self.connection.send_message.assert_not_called()
        self.connection.unregister_callback.assert_not_called()

    def test_invalid_request_id_does_not_allocate_a_listener(self):
        self.request._request_id = None
        with self.assertRaisesRegex(ValueError, "Invalid request id"):
            self.connection.request(self.channel, self.request)

        self.connection.send_message.assert_not_called()
        self.connection.register_message_handler.assert_not_called()
        self.connection.unregister_callback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
