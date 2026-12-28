"""Check what the desktop speakers send to the audio device, without audio hardware or Redis."""

import unittest
from unittest import mock

try:
    from sic_framework.core.message_python2 import AudioMessage, AudioRequest
    from sic_framework.devices.common_desktop import desktop_speakers
except (ImportError, OSError) as e:  # OSError: the PortAudio library is not installed
    raise unittest.SkipTest("sounddevice is not usable: {}".format(e))


def make_speakers(channels):
    def fake_init(self, *args, **kwargs):
        self.params = desktop_speakers.SpeakersConf(channels=channels)
        self.logger = mock.Mock()

    with mock.patch.object(desktop_speakers.SICActuator, "__init__", fake_init), mock.patch.object(
        desktop_speakers.sd, "RawOutputStream"
    ):
        return desktop_speakers.DesktopSpeakersActuator()


class IncompleteFrameTests(unittest.TestCase):
    """sounddevice raises a ValueError for a chunk that ends halfway a frame."""

    def check(self, channels, waveform, expected):
        speakers = make_speakers(channels)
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


if __name__ == "__main__":
    unittest.main()
