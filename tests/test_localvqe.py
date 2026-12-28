"""
Tests for the timing of the LocalVQE service. No Redis, model or compiled library is needed: the fake LocalVQE
subtracts the reference from the microphone, so the output is only silent if the two are lined up.
"""

import unittest
from unittest import mock

import numpy as np

from sic_framework.core.message_python2 import AudioMessage
from sic_framework.core.service_python2 import SICMessageDictionary, SICService
from sic_framework.services.localvqe import localvqe_service
from sic_framework.services.localvqe.localvqe_messages import (
    LocalVQEConf,
    LocalVQEResetRequest,
    RefAudioMessage,
)

RATE = 16000
CHUNK = 4000  # 250 ms, like the desktop microphone


class FakeLocalVQE:
    sample_rate = RATE
    hop_length = 256
    model_path = "fake"

    def __init__(self, *args):
        pass

    def process_hop(self, mic, ref):
        return mic - ref

    def reset(self):
        pass


def make_service():
    def fake_init(self, *args, **kwargs):
        self.params = LocalVQEConf()
        self.logger = mock.Mock()

    with mock.patch.object(SICService, "__init__", fake_init):
        with mock.patch.object(localvqe_service, "LocalVQE", FakeLocalVQE):
            return localvqe_service.LocalVQEComponent()


class TestLocalVQEService(unittest.TestCase):
    def setUp(self):
        self.service = make_service()
        self.speech = np.random.default_rng(0).integers(-9000, 9000, 4 * CHUNK).astype("<i2")

    def send_reference(self, samples, seconds):
        message = RefAudioMessage(samples.tobytes(), RATE)
        message._timestamp = (int(seconds), int(round(seconds % 1 * 1e6)))  # as Redis gives it
        self.service.on_reference(message)

    def hear(self, samples, start):
        """Send microphone audio that was recorded from start on, and return the output."""
        out = b""
        for i in range(0, len(samples), CHUNK):
            chunk = samples[i : i + CHUNK]
            message = AudioMessage(chunk.tobytes(), RATE)
            message._timestamp = start + (i + len(chunk)) / RATE
            inputs = SICMessageDictionary()
            inputs.add(message)
            output = self.service.execute(inputs)
            out += output.waveform if output else b""
        return np.frombuffer(out, "<i2")

    def test_microphone_is_processed_without_reference(self):
        out = self.hear(self.speech, start=100.0)

        self.assertGreater(len(out), len(self.speech) - 256)
        self.assertLessEqual(np.abs(out - self.speech[: len(out)]).max(), 1)

    def test_reference_in_one_burst_is_lined_up_with_the_microphone(self):
        # All audio is sent at once and starts to play at 100.5, halfway the second microphone chunk
        for i in range(0, len(self.speech), CHUNK):
            self.send_reference(self.speech[i : i + CHUNK], 100.5 + i * 1e-6)

        silence = np.zeros(CHUNK * 2, dtype="<i2")
        out = self.hear(np.concatenate([silence, self.speech, silence]), start=100.0)

        self.assertLessEqual(np.abs(out).max(), 1)

    def test_jitter_does_not_make_holes_in_the_reference(self):
        for i, jitter in enumerate((0.0, 0.03, 0.01, 0.04)):
            self.send_reference(self.speech[i * CHUNK : (i + 1) * CHUNK], 100.0 + i * 0.25 + jitter)

        out = self.hear(self.speech, start=100.0)

        self.assertLessEqual(np.abs(out).max(), 1)

    def test_reference_delay_lines_up_speakers_that_play_late(self):
        self.service.params.reference_delay = 0.5
        self.send_reference(self.speech, 100.0)

        silence = np.zeros(CHUNK * 2, dtype="<i2")
        out = self.hear(np.concatenate([silence, self.speech]), start=100.0)

        self.assertLessEqual(np.abs(out).max(), 1)

    def test_reset_forgets_reference_that_was_not_played(self):
        self.send_reference(self.speech, 100.0)
        self.service.on_request(LocalVQEResetRequest())

        out = self.hear(self.speech, start=100.0)

        self.assertLessEqual(np.abs(out - self.speech[: len(out)]).max(), 1)

    def test_reference_is_not_sent_on_the_channel_of_the_microphone(self):
        # Other services that listen to the microphone would take it for microphone audio
        connector = object.__new__(localvqe_service.SICLocalVQE)
        connector.input_channel = "microphone"
        connector.component_channel = "localvqe"
        connector._redis = mock.Mock()

        connector.send_message(RefAudioMessage(self.speech.tobytes(), RATE))

        channel = connector._redis.send_message.call_args[0][0]
        self.assertEqual(channel, localvqe_service.get_reference_channel("localvqe"))
        self.assertNotEqual(channel, "microphone")


if __name__ == "__main__":
    unittest.main()
