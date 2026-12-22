"""
Tests for log noise in services.

- SICService logs "Input buffer sizes" at most once per BUFFER_STATE_LOG_INTERVAL_SECONDS.
- The voice detection component ignores StopListeningMessage without a warning, but still warns
  about other unexpected message types. These tests need the voice-detection extra and are skipped
  without it.
"""

import unittest
from unittest import mock

from sic_framework.core.message_python2 import AudioMessage, SICMessage
from sic_framework.core.service_python2 import SICService


class StopListeningMessage(SICMessage):
    """Same class name as the Dialogflow message; components match messages by class name."""


class UnexpectedMessage(SICMessage):
    pass


def make_logger():
    logger = mock.Mock()
    logger.isEnabledFor.return_value = True
    return logger


class TestBufferStateLogRateLimit(unittest.TestCase):
    def setUp(self):
        self.service = SICService.__new__(SICService)
        self.service.logger = make_logger()
        self.service._input_buffers = {}
        self.service._last_buffer_state_log_time = 0.0

    def log_at(self, timestamp):
        with mock.patch("sic_framework.core.service_python2.time.time", return_value=timestamp):
            self.service._log_buffer_state()

    def test_logs_at_most_once_per_interval(self):
        interval = SICService.BUFFER_STATE_LOG_INTERVAL_SECONDS
        self.log_at(1000.0)
        for i in range(50):
            self.log_at(1000.0 + i * 0.02)
        self.assertEqual(self.service.logger.debug.call_count, 1)

        self.log_at(1000.0 + interval)
        self.assertEqual(self.service.logger.debug.call_count, 2)

    def test_does_not_log_when_debug_is_disabled(self):
        self.service.logger.isEnabledFor.return_value = False
        self.log_at(1000.0)
        self.service.logger.debug.assert_not_called()


class TestVoiceDetectionIgnoresStopListening(unittest.TestCase):
    def setUp(self):
        try:
            from sic_framework.services.voice_detection.voice_detection import (
                VoiceDetectionComponent,
            )
        except ImportError as e:
            self.skipTest("voice-detection extra not installed: {}".format(e))

        self.component = VoiceDetectionComponent.__new__(VoiceDetectionComponent)
        self.component.logger = make_logger()
        self.component.on_message = mock.Mock()

    def test_stop_listening_message_is_ignored_quietly(self):
        result = self.component._handle_message(StopListeningMessage())

        self.assertIsNone(result)
        self.component.logger.warning.assert_not_called()
        self.component.on_message.assert_not_called()

    def test_other_unexpected_messages_still_warn(self):
        self.component._handle_message(UnexpectedMessage())

        self.component.logger.warning.assert_called_once()
        self.component.on_message.assert_not_called()

    def test_audio_messages_are_still_handled(self):
        message = AudioMessage(b"\x00\x00", sample_rate=16000)
        self.component._handle_message(message)

        self.component.on_message.assert_called_once_with(message)


if __name__ == "__main__":
    unittest.main()
