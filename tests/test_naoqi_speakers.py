"""Check how NAO and Pepper play audio, with a fake NAOqi and a fake pacat, so without a robot or Redis."""

import os
import threading
import time
import unittest
import wave
from unittest import mock

from sic_framework.core import component_python2
from sic_framework.core.message_python2 import (
    AudioChunkMessage,
    AudioMessage,
    AudioPlaybackMessage,
    AudioRequest,
    StopAudioMessage,
)
from sic_framework.devices.common_naoqi import naoqi_speakers
from sic_framework.devices.naoqi_shared import shared_naoqi_components

RATE = 16000


class FakePacat:
    """A pacat that plays in real time, and ends after the sound when its input is closed."""

    def __init__(self, system, command):
        self.system = system
        self.command = command
        self.rate = next(int(part[7:]) for part in command if part.startswith("--rate="))
        self.audio = b""
        self.ends = time.monotonic()
        self.killed = False
        self.stdin = mock.Mock(closed=False)
        self.stdin.write.side_effect = self.write
        self.stdin.close.side_effect = lambda: setattr(self.stdin, "closed", True)
        self.stdout = mock.Mock()
        self.stdout.read.return_value = b"Connection refused"

    def write(self, waveform):
        if self.system.error:
            raise self.system.error
        self.audio += waveform
        self.ends = max(self.ends, time.monotonic()) + len(waveform) / 2 / self.rate

    def poll(self):
        if self.killed:
            return -9
        if self.system.is_broken:
            return 1
        return 0 if self.stdin.closed and time.monotonic() >= self.ends else None

    def kill(self):
        self.killed = True

    def wait(self):
        return self.poll()


class FakeSystem:
    """The programs and the NAOqi services of a robot."""

    def __init__(self):
        self.pacats = []
        self.is_broken = False
        self.error = None
        self.files = []
        self.file_stopped = threading.Event()
        self.device = mock.Mock()
        self.device.sendRemoteBufferToOutput.return_value = True
        self.player = mock.Mock()
        self.player.playFile.side_effect = self.play_file
        self.player.stopAll.side_effect = self.file_stopped.set

    def popen(self, command, **options):
        previous = self.pacats[-1] if self.pacats else None
        assert previous is None or previous.poll() is not None, "two sounds play at the same time"
        self.pacats.append(FakePacat(self, command))
        return self.pacats[-1]

    def play_file(self, path):
        with wave.open(path) as wav:
            self.files.append((path, wav.getnchannels(), wav.getframerate(), wav.readframes(wav.getnframes())))
            self.file_stopped.wait(wav.getnframes() / wav.getframerate())

    def service(self, name):
        return {"ALAudioDevice": self.device, "ALAudioPlayer": self.player}[name]


def sound(value, seconds, rate=RATE):
    return bytes([value, 0]) * int(seconds * rate)


class SpeakersTestCase(unittest.TestCase):
    is_broken = False

    def setUp(self):
        self.system = FakeSystem()
        self.system.is_broken = self.is_broken
        qi = mock.Mock()
        qi.Session.return_value.service.side_effect = self.system.service
        for patcher in (
            mock.patch.object(component_python2.sic_logging, "get_sic_logger"),
            mock.patch.object(naoqi_speakers, "qi", qi, create=True),
            mock.patch.object(naoqi_speakers.subprocess, "Popen", self.system.popen),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.speakers = naoqi_speakers.NaoqiSpeakerComponent(redis=mock.Mock())
        self.addCleanup(self.speakers.stop)
        self.system.pacats.clear()  # the check at the start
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
            target=self.speakers.on_request, args=(AudioRequest(sound(1, seconds), RATE),), daemon=True
        )
        thread.start()
        deadline = time.time() + 5
        while not self.system.pacats and not self.system.files and time.time() < deadline:
            time.sleep(0.005)
        return thread

    def check_ends(self, thread):
        thread.join(1)
        self.assertFalse(thread.is_alive())


class Python2Tests(unittest.TestCase):
    def test_components_have_all_abstract_methods(self):
        """Python 2.7 on the robot refuses to start a component that misses one. Python 3 does not notice it."""
        for component in shared_naoqi_components:
            missing = [name for name in dir(component) if getattr(getattr(component, name), "__isabstractmethod__", False)]
            self.assertEqual([], missing, component.__name__)


class PulseTests(SpeakersTestCase):
    def test_stream_starts_before_the_last_chunk(self):
        self.speakers.on_message(AudioChunkMessage(sound(1, 0.1, 24000), 24000, "a"))
        self.wait_for("a", AudioPlaybackMessage.STARTED)
        self.speakers.on_message(AudioChunkMessage(sound(2, 0.1, 24000), 24000, "a", is_last=True))
        self.assertAlmostEqual(0.2, self.wait_for("a", AudioPlaybackMessage.FINISHED).seconds, places=3)
        (pacat,) = self.system.pacats
        self.assertEqual(sound(1, 0.1, 24000) + sound(2, 0.1, 24000), pacat.audio)
        self.assertEqual(24000, pacat.rate)
        self.assertIn("--channels=1", pacat.command)

    def test_request_returns_after_the_sound(self):
        """pacat only plays the last part of a sound when its input is closed."""
        self.speakers.on_request(AudioRequest(sound(1, 0.3), RATE))
        (pacat,) = self.system.pacats
        self.assertEqual(sound(1, 0.3), pacat.audio)
        self.assertEqual(0, pacat.poll())
        self.assertFalse(pacat.killed)

    def test_sounds_do_not_overlap(self):
        """The fake raises an error when a sound starts before the previous one has ended."""
        for value in (1, 2, 3):
            self.speakers.on_message(AudioMessage(sound(value, 0.15), RATE))
        self.speakers.on_request(AudioRequest(sound(4, 0.1), RATE))
        self.assertEqual([1, 2, 3, 4], [pacat.audio[0] for pacat in self.system.pacats])
        self.assertFalse(any(pacat.killed for pacat in self.system.pacats))

    def test_stop_ends_a_request(self):
        thread = self.start_request(5)
        self.speakers.on_message(StopAudioMessage())
        self.check_ends(thread)
        self.assertTrue(self.system.pacats[0].killed)

    def test_next_stream_plays_after_a_stop(self):
        self.speakers.on_message(AudioChunkMessage(sound(1, 5), RATE, "a"))
        self.speakers.on_message(AudioChunkMessage(sound(2, 0.1), RATE, "b", is_last=True))
        self.wait_for("a", AudioPlaybackMessage.STARTED)
        self.speakers.on_message(StopAudioMessage("a"))
        self.assertLess(self.wait_for("a", AudioPlaybackMessage.STOPPED).seconds, 1)
        self.wait_for("b", AudioPlaybackMessage.FINISHED)
        self.assertEqual([True, False], [pacat.killed for pacat in self.system.pacats])
        self.assertEqual(sound(2, 0.1), self.system.pacats[1].audio)

    def test_error_reaches_the_application(self):
        """The speakers can still play after the error."""
        self.system.error = BrokenPipeError("broken pipe")
        with self.assertRaisesRegex(IOError, "Connection refused"):
            self.speakers.on_request(AudioRequest(sound(1, 0.05), RATE))
        self.system.error = None
        self.speakers.on_request(AudioRequest(sound(2, 0.05), RATE))
        self.assertEqual(sound(2, 0.05), self.system.pacats[-1].audio)

    def test_stopping_the_component_during_playback(self):
        thread = self.start_request(5)
        self.speakers.stop()
        self.check_ends(thread)
        self.assertTrue(self.system.pacats[0].killed)


class NaoqiStreamTests(SpeakersTestCase):
    """Demos send stereo audio with is_stream=True. They depend on the timing of NAOqi."""

    def test_stereo_audio_goes_to_naoqi_at_once(self):
        """Large audio was played at half speed, because it was seen as mono."""
        pcm = os.urandom(4 * 40000)
        start = time.monotonic()
        self.speakers.on_request(AudioRequest(pcm, 48000, is_stream=True))
        self.assertLess(time.monotonic() - start, 0.5)
        self.system.device.setParameter.assert_called_once_with("outputSampleRate", 48000)
        calls = [call.args for call in self.system.device.sendRemoteBufferToOutput.call_args_list]
        self.assertEqual([16384, 16384, 7232], [frames for frames, _ in calls])
        self.assertEqual(pcm, b"".join(part for _, part in calls))
        self.assertEqual([], self.system.pacats + self.system.files)

    def test_only_a_stop_of_everything_stops_it(self):
        self.speakers.on_message(StopAudioMessage("a"))
        self.system.device.flushAudioOutputs.assert_not_called()
        self.speakers.on_message(StopAudioMessage())
        self.system.device.flushAudioOutputs.assert_called_once()


class WithoutPulseTests(SpeakersTestCase):
    is_broken = True

    def test_request_is_played_as_a_file(self):
        self.speakers.on_request(AudioRequest(sound(1, 0.1), RATE))
        ((path, channels, rate, audio),) = self.system.files
        self.assertEqual((1, RATE, sound(1, 0.1)), (channels, rate, audio))
        self.assertFalse(os.path.exists(path))

    def test_stop_ends_a_request(self):
        thread = self.start_request(5)
        self.speakers.on_message(StopAudioMessage())
        self.check_ends(thread)
        self.assertFalse(os.path.exists(self.system.files[0][0]))

    def test_stopping_the_component_during_playback(self):
        thread = self.start_request(5)
        self.speakers.stop()
        self.check_ends(thread)
        self.system.player.stopAll.assert_called()

    def test_stream_is_refused_once(self):
        """An application that waits for the end of the stream must not wait forever."""
        for value in (1, 2):
            self.speakers.on_message(AudioChunkMessage(sound(value, 0.05), RATE, "a"))
        self.assertEqual([("a", "stopped")], [(r.stream_id, r.state) for r in self.reports])


if __name__ == "__main__":
    unittest.main()
