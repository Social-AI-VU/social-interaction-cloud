"""Check what the desktop speakers send to the audio device, without audio hardware or Redis."""

import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from sic_framework.core import component_python2
from sic_framework.core.message_python2 import (
    AudioChunkMessage,
    AudioMessage,
    AudioPlaybackMessage,
    AudioRequest,
    StopAudioMessage,
)
from sic_framework.devices.audio_playback import AudioPlayback
from sic_framework.devices.common_desktop import desktop_speakers


RATE = 16000


class FakeStream:
    """An audio device that takes as long as real audio, and remembers what it played."""

    latency = 0.05

    def __init__(self, sounddevice, samplerate):
        self.sounddevice = sounddevice
        self.rate = samplerate
        self.write = mock.Mock(side_effect=self.play)
        self.start = mock.Mock()
        self.stop = mock.Mock()
        self.abort = mock.Mock()
        self.close = mock.Mock()

    def play(self, waveform):
        if self.sounddevice.error:
            raise self.sounddevice.error
        time.sleep(len(waveform) / 2 / self.rate)
        self.sounddevice.played.append((bytes(waveform), self.rate))


class FakeSounddevice:
    def __init__(self):
        self.played = []
        self.streams = []
        self.error = None

    def RawOutputStream(self, samplerate, **kwargs):
        self.streams.append(FakeStream(self, samplerate))
        return self.streams[-1]

    def audio(self):
        return b"".join(waveform for waveform, _ in self.played)

    def seconds(self):
        return sum(len(waveform) / 2 / rate for waveform, rate in self.played)


def sound(value, seconds, rate=RATE):
    return bytes([value, 0]) * int(seconds * rate)


class SpeakersTestCase(unittest.TestCase):
    def make_speakers(self, channels=1):
        self.device = FakeSounddevice()
        for patcher in (
            mock.patch.object(component_python2.sic_logging, "get_sic_logger"),
            mock.patch.dict(sys.modules, {"sounddevice": self.device}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        conf = desktop_speakers.SpeakersConf(sample_rate=RATE, channels=channels)
        speakers = desktop_speakers.DesktopSpeakersActuator(redis=mock.Mock(), conf=conf)
        self.addCleanup(speakers.stop)
        self.reports = []
        self.reported = threading.Condition()
        speakers._redis.send_message.side_effect = self.add_report
        return speakers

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

    def start_request(self, speakers, request):
        thread = threading.Thread(target=speakers.on_request, args=(request,), daemon=True)
        thread.start()
        deadline = time.time() + 5
        while not self.device.played and time.time() < deadline:
            time.sleep(0.005)
        return thread


class IncompleteFrameTests(SpeakersTestCase):
    """sounddevice raises a ValueError for a chunk that ends halfway a frame."""

    def check(self, channels, waveform, expected):
        speakers = self.make_speakers(channels)
        speakers.on_message(AudioMessage(waveform, sample_rate=44100))
        speakers.on_request(AudioRequest(waveform, sample_rate=44100))
        self.assertEqual(speakers.stream.write.mock_calls, [mock.call(expected)] * 2)

    def test_complete_frames_are_unchanged(self):
        self.check(1, b"abcd", b"abcd")
        self.check(2, b"abcdefgh", b"abcdefgh")

    def test_half_sample_is_dropped(self):
        self.check(1, b"abcde", b"abcd")

    def test_incomplete_stereo_frame_is_dropped(self):
        self.check(2, b"abcdef", b"abcd")


class StreamTests(SpeakersTestCase):
    def test_stream_starts_before_the_last_chunk(self):
        speakers = self.make_speakers()
        speakers.on_message(AudioChunkMessage(sound(1, 0.05), RATE, "a"))
        self.wait_for("a", AudioPlaybackMessage.STARTED)
        time.sleep(0.15)  # The next chunk is late. That does not end the stream
        speakers.on_message(AudioChunkMessage(sound(2, 0.05), RATE, "a"))
        speakers.on_message(AudioChunkMessage(b"", RATE, "a", is_last=True))
        report = self.wait_for("a", AudioPlaybackMessage.FINISHED)
        self.assertAlmostEqual(0.1, report.seconds, places=3)
        self.assertEqual(sound(1, 0.05) + sound(2, 0.05), self.device.audio())

    def test_chunk_that_ends_halfway_a_sample(self):
        """Dropping the half sample would turn the rest of the stream into noise."""
        speakers = self.make_speakers()
        speakers.on_message(AudioChunkMessage(b"abc", RATE, "a"))
        speakers.on_message(AudioChunkMessage(b"defgh", RATE, "a", is_last=True))
        self.wait_for("a", AudioPlaybackMessage.FINISHED)
        self.assertEqual(b"abcdefgh", self.device.audio())

    def test_mono_stream_on_stereo_speakers(self):
        speakers = self.make_speakers(channels=2)
        speakers.on_message(AudioChunkMessage(b"abcd", RATE, "a", is_last=True))
        self.wait_for("a", AudioPlaybackMessage.FINISHED)
        self.assertEqual(b"ababcdcd", self.device.audio())

    def test_stop_during_a_stream(self):
        """The late chunks of the stopped stream are ignored, and the next stream plays."""
        speakers = self.make_speakers()
        speakers.on_message(AudioChunkMessage(sound(1, 5), RATE, "a"))
        speakers.on_message(AudioChunkMessage(sound(2, 0.05), RATE, "b", is_last=True))
        self.wait_for("a", AudioPlaybackMessage.STARTED)
        speakers.on_message(StopAudioMessage("a"))
        speakers.on_message(AudioChunkMessage(sound(3, 0.05), RATE, "a", is_last=True))
        self.assertLess(self.wait_for("a", AudioPlaybackMessage.STOPPED).seconds, 1)
        self.device.streams[0].abort.assert_called_once()
        self.wait_for("b", AudioPlaybackMessage.FINISHED)
        self.assertTrue(self.device.audio().endswith(sound(2, 0.05)))
        self.assertNotIn(sound(3, 0.01), self.device.audio())

    def test_stream_without_an_end_does_not_block_the_speakers(self):
        with mock.patch.object(AudioPlayback, "CHUNK_TIMEOUT", 0.1):
            speakers = self.make_speakers()
            speakers.on_message(AudioChunkMessage(sound(1, 0.05), RATE, "a"))
            speakers.on_request(AudioRequest(sound(2, 0.05), RATE))
        self.wait_for("a", AudioPlaybackMessage.STOPPED)
        self.assertEqual(sound(1, 0.05) + sound(2, 0.05), self.device.audio())


class RequestTests(SpeakersTestCase):
    def test_request_returns_after_playback(self):
        speakers = self.make_speakers()
        speakers.on_request(AudioRequest(sound(1, 0.2), RATE))
        self.assertEqual(sound(1, 0.2), self.device.audio())

    def test_stop_ends_a_request(self):
        speakers = self.make_speakers()
        thread = self.start_request(speakers, AudioRequest(sound(1, 5), RATE))
        speakers.on_message(StopAudioMessage())
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.device.streams[0].abort.assert_called_once()

    def test_other_sample_rate_keeps_the_duration(self):
        speakers = self.make_speakers()
        speakers.on_request(AudioRequest(sound(1, 0.1), RATE))
        speakers.on_request(AudioRequest(sound(1, 0.1, 44100), 44100))
        self.assertEqual([RATE, 44100], [stream.rate for stream in self.device.streams])
        self.assertAlmostEqual(0.2, self.device.seconds(), places=3)
        self.device.streams[0].close.assert_called_once()

    def test_audio_error_reaches_the_application(self):
        """The speakers can still play after the error."""
        speakers = self.make_speakers()
        self.device.error = OSError("device is gone")
        with self.assertRaisesRegex(OSError, "device is gone"):
            speakers.on_request(AudioRequest(sound(1, 0.05), RATE))
        self.device.error = None
        speakers.on_request(AudioRequest(sound(2, 0.05), RATE))
        self.assertEqual(sound(2, 0.05), self.device.audio())

    def test_stopping_the_component_during_playback(self):
        speakers = self.make_speakers()
        thread = self.start_request(speakers, AudioRequest(sound(1, 5), RATE))
        speakers.stop()
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertFalse(speakers._playback._thread.is_alive())
        self.device.streams[0].close.assert_called_once()


class ComputerWithoutAudioTests(unittest.TestCase):
    def test_desktop_can_be_imported(self):
        """Importing sounddevice fails on a computer without audio, but the camera must still work."""
        # In a new process, because this one can have imported the modules already. None makes an import fail
        code = "import sys; sys.modules['sounddevice'] = None; import sic_framework.devices.desktop"
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, encoding="utf-8", errors="replace")
        self.assertEqual(0, result.returncode, result.stderr)


if __name__ == "__main__":
    unittest.main()
