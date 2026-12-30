"""Check what the Reachy Mini speakers send to the SDK, without the SDK, a robot or Redis."""

import importlib
import sys
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from sic_framework.core import component_python2
from sic_framework.core.message_python2 import (
    AudioChunkMessage,
    AudioPlaybackMessage,
    AudioRequest,
    StopAudioMessage,
)

RATE = 16000
autonomous = mock.Mock()
device = SimpleNamespace(_mini_instance=None)

# The real modules need the SDK, which is not installed on GitHub
with mock.patch.dict(
    sys.modules,
    {
        "sic_framework.devices.common_reachy_mini.reachy_mini_autonomous": SimpleNamespace(
            ReachyMiniAutonomousActuator=SimpleNamespace(get_instance=lambda: autonomous)
        ),
    },
):
    reachy_mini_speakers = importlib.import_module("sic_framework.devices.common_reachy_mini.reachy_mini_speakers")


class FakeMedia:
    """Queues audio and returns at once, as the SDK does."""

    def __init__(self):
        self.audio = mock.Mock()  # only this part of the SDK has clear_player()
        self.audio.clear_player.side_effect = self.clear
        self.stop_playing = mock.Mock()
        self.pushed = []
        self.ends = 0.0
        self.longest_queue = 0.0
        self.error = None

    def get_output_audio_samplerate(self):
        return RATE

    def start_playing(self):
        pass

    def push_audio_sample(self, samples):
        if self.error:
            raise self.error
        now = time.monotonic()
        self.pushed.append(samples)
        self.ends = max(self.ends, now) + len(samples) / RATE
        self.longest_queue = max(self.longest_queue, self.ends - now)

    def clear(self):
        self.ends = 0.0

    def samples(self):
        return np.concatenate(self.pushed)[:, 0]


def sound(value, seconds, rate=RATE):
    return np.full(int(seconds * rate), value, dtype=np.int16).tobytes()


class SpeakersTests(unittest.TestCase):
    def setUp(self):
        autonomous.reset_mock()
        self.media = FakeMedia()
        device._mini_instance = SimpleNamespace(media=self.media)
        for patcher in (
            mock.patch.object(component_python2.sic_logging, "get_sic_logger"),
            mock.patch.dict(
                sys.modules, {"sic_framework.devices.reachy_mini": SimpleNamespace(ReachyMiniDevice=device)}
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.speakers = reachy_mini_speakers.ReachyMiniSpeakersActuator(redis=mock.Mock())
        self.addCleanup(self.speakers.stop)
        self.reports = []
        self.reported = threading.Condition()
        self.speakers._redis.send_message.side_effect = self.add_report

    def add_report(self, channel, message):
        with self.reported:
            self.reports.append(message)
            self.reported.notify_all()

    def wait_for(self, stream_id, state):
        def find():
            return next((r for r in self.reports if (r.stream_id, r.state) == (stream_id, state)), None)

        with self.reported:
            self.assertTrue(self.reported.wait_for(find, timeout=5), "{} was not {}".format(stream_id, state))
            return find()

    def start_request(self, seconds):
        thread = threading.Thread(
            target=self.speakers.on_request, args=(AudioRequest(sound(1000, seconds), RATE),), daemon=True
        )
        thread.start()
        deadline = time.time() + 5
        while not self.media.pushed and time.time() < deadline:
            time.sleep(0.005)
        return thread

    def test_request_returns_after_the_sound(self):
        self.speakers.on_request(AudioRequest(sound(1000, 0.4), RATE))
        self.assertGreaterEqual(time.monotonic(), self.media.ends - 0.02)
        self.assertEqual(int(0.4 * RATE), len(self.media.samples()))

    def test_the_sdk_never_gets_much_audio_in_advance(self):
        """A stop is only quick on the robot when little audio is on its way."""
        self.speakers.on_request(AudioRequest(sound(1000, 0.5), RATE))
        self.assertLess(self.media.longest_queue, 0.2)

    def test_stop_ends_a_request(self):
        thread = self.start_request(5)
        self.speakers.on_message(StopAudioMessage())
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.media.audio.clear_player.assert_called_once()
        autonomous.stop_speech.assert_called_once()

    def test_next_stream_plays_after_a_stop(self):
        self.speakers.on_message(AudioChunkMessage(sound(1000, 5), RATE, "a"))
        self.speakers.on_message(AudioChunkMessage(sound(2000, 0.1), RATE, "b", is_last=True))
        self.wait_for("a", AudioPlaybackMessage.STARTED)
        self.speakers.on_message(StopAudioMessage("a"))
        self.assertLess(self.wait_for("a", AudioPlaybackMessage.STOPPED).seconds, 1)
        self.wait_for("b", AudioPlaybackMessage.FINISHED)
        self.assertEqual(int(0.1 * RATE), np.isclose(self.media.samples(), 2000 / 32767).sum())

    def test_sdk_error_reaches_the_application(self):
        """The speakers can still play after the error."""
        self.media.error = OSError("connection lost")
        with self.assertRaisesRegex(OSError, "connection lost"):
            self.speakers.on_request(AudioRequest(sound(1000, 0.05), RATE))
        self.media.error = None
        self.speakers.on_request(AudioRequest(sound(1000, 0.05), RATE))
        self.assertEqual(int(0.05 * RATE), len(self.media.samples()))

    def test_stopping_the_component_during_playback(self):
        thread = self.start_request(5)
        self.speakers.stop()
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.media.stop_playing.assert_called_once()

    def test_no_clicks_between_blocks_with_another_sample_rate(self):
        """Resampling each block separately gives clicks, and makes the audio longer or shorter."""
        for rate in (8000, 22050, 24000, 44100, 48000):
            with self.subTest(rate=rate):
                self.media.pushed.clear()
                tone = np.sin(2 * np.pi * 440 * np.arange(int(rate * 0.3)) / rate) * 10000
                self.speakers.on_request(AudioRequest(tone.astype(np.int16).tobytes(), rate))
                time.sleep(0.02)  # The next rate starts after a silence
                samples = self.media.samples()
                self.assertAlmostEqual(0.3, len(samples) / RATE, delta=0.002)
                expected = np.sin(2 * np.pi * 440 * np.arange(len(samples)) / RATE) * 10000 / 32767
                # The start and end are different, because there is silence next to them
                np.testing.assert_allclose(samples[50:-50], expected[50:-50], atol=0.002)


if __name__ == "__main__":
    unittest.main()
