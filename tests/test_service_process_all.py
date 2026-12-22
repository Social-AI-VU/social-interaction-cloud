"""
Tests for SICService.PROCESS_ALL_MESSAGES.

By default a service processes only the newest message per wake-up. With PROCESS_ALL_MESSAGES,
a single-input service processes every waiting message in order, so a burst of audio chunks is
not partly dropped. No Redis is needed.
"""

import threading
import time
import unittest
from unittest import mock

from sic_framework.core.message_python2 import AudioMessage, SICMessage, TextMessage
from sic_framework.core.service_python2 import SICService


class AudioService(SICService):
    @staticmethod
    def get_inputs():
        return [AudioMessage]

    def execute(self, inputs):
        self.processed.append(inputs.get(AudioMessage).n)


class AudioServiceAll(AudioService):
    PROCESS_ALL_MESSAGES = True


class TwoInputServiceAll(SICService):
    PROCESS_ALL_MESSAGES = True

    @staticmethod
    def get_inputs():
        return [AudioMessage, TextMessage]

    def execute(self, inputs):
        self.processed.append((inputs.get(AudioMessage).n, inputs.get(TextMessage).text))


def make_service(cls):
    """Create a service without Redis, with the state the listen loop uses."""
    service = cls.__new__(cls)
    service.logger = mock.Mock()
    service.logger.isEnabledFor.return_value = False
    service._new_data_event = threading.Event()
    service._input_buffers = {}
    service._signal_to_stop = threading.Event()
    service._stopped = threading.Event()
    service._last_buffer_state_log_time = 0.0
    service.output_message = mock.Mock()
    service.processed = []
    return service


def send(service, message, n=None):
    message._timestamp = time.time()
    if n is not None:
        message.n = n
    service.on_message(message)


def run_listen_loop(service, expected_count, timeout=2.0):
    """Run the service's listen loop until it processed expected_count messages (or timeout)."""
    thread = threading.Thread(target=service._listen)
    thread.daemon = True
    thread.start()
    deadline = time.time() + timeout
    while len(service.processed) < expected_count and time.time() < deadline:
        time.sleep(0.01)
    time.sleep(0.05)  # give it the chance to process more than expected
    service._signal_to_stop.set()
    thread.join(1.0)


class TestProcessAllMessages(unittest.TestCase):
    def test_burst_is_processed_completely_and_in_order(self):
        service = make_service(AudioServiceAll)
        for n in range(5):
            send(service, AudioMessage(b"\x00\x00", 16000), n)

        run_listen_loop(service, expected_count=5)

        self.assertEqual(service.processed, [0, 1, 2, 3, 4])
        service.logger.warning.assert_not_called()

    def test_default_processes_only_the_newest_message(self):
        # Unchanged default, which suits video: skip stale frames when falling behind.
        service = make_service(AudioService)
        for n in range(5):
            send(service, AudioMessage(b"\x00\x00", 16000), n)

        run_listen_loop(service, expected_count=1)

        self.assertEqual(service.processed, [4])

    def test_bursts_during_processing_are_not_dropped(self):
        service = make_service(AudioServiceAll)
        service.MAX_MESSAGE_BUFFER_SIZE = 10
        thread = threading.Thread(target=service._listen)
        thread.daemon = True
        thread.start()
        n = 0
        for _ in range(30):  # 90 messages in bursts of 3
            for _ in range(3):
                send(service, AudioMessage(b"\x00\x00", 16000), n)
                n += 1
            time.sleep(0.005)
        deadline = time.time() + 2.0
        while len(service.processed) < n and time.time() < deadline:
            time.sleep(0.01)
        service._signal_to_stop.set()
        thread.join(1.0)

        self.assertEqual(service.processed, list(range(n)))

    def test_services_with_several_inputs_still_align(self):
        service = make_service(TwoInputServiceAll)
        send(service, AudioMessage(b"\x00\x00", 16000), 7)
        send(service, TextMessage("hello"))

        run_listen_loop(service, expected_count=1)

        self.assertEqual(service.processed, [(7, "hello")])


if __name__ == "__main__":
    unittest.main()
