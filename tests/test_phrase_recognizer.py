"""
Tests for the speech detection of the Whisper services, with generated sound and without a model.

Requires SpeechRecognition; skipped without it.
"""

import unittest

import numpy as np

try:
    import speech_recognition as sr

    from sic_framework.services.phrase_recognizer import PhraseRecognizer
except ImportError as e:  # pragma: no cover
    raise unittest.SkipTest("SpeechRecognition not installed: {}".format(e))

RATE = 16000
LOUD = 1000  # louder than the noise, softer than the speech and clicks


class FakeMicrophone(sr.AudioSource):
    """Gives audio in the given messages. The sample rate is only right after the first one, as in the services."""

    SAMPLE_WIDTH = 2

    def __init__(self, messages, sample_rate=RATE, first_sample_rate=None):
        self.SAMPLE_RATE = first_sample_rate or sample_rate
        self.CHUNK = 2730
        self._sample_rate = sample_rate
        self._messages = iter(messages)
        self.stream = self

    def read(self, n_bytes):
        self.SAMPLE_RATE = self._sample_rate
        return next(self._messages, b"")


def tone(seconds, rate=RATE):
    return 5000 * np.sin(2 * np.pi * 200 * np.arange(int(seconds * rate)) / rate)


def recording(sound, before=1.0, after=3.0, rate=RATE, noise=10):
    """The sound with silence around it and noise everywhere."""
    samples = np.concatenate([np.zeros(int(before * rate)), sound, np.zeros(int(after * rate))])
    samples += np.random.default_rng(1).normal(0, noise, len(samples))
    return samples.astype(np.int16).tobytes()


def split(audio, sizes, rate=RATE):
    """Cut audio into messages. ``sizes`` are durations in ms, which are used in turn."""
    messages, start = [], 0
    while start < len(audio):
        size = int(rate * sizes[len(messages) % len(sizes)] / 1000) * 2
        messages.append(audio[start : start + size])
        start += size
    return messages


def listen(microphone, recognizer=None, **kwargs):
    """Return the recorded samples, or None when no speech was noticed."""
    kwargs.setdefault("timeout", 3)
    try:
        audio = (recognizer or PhraseRecognizer()).listen(microphone, **kwargs)
    except sr.WaitTimeoutError:
        return None
    return np.frombuffer(audio.get_raw_data(), np.int16)


def is_heard(samples):
    return samples is not None and len(samples) > 0 and np.abs(samples).max() > LOUD


class TestPhraseRecognizer(unittest.TestCase):
    def test_short_word_is_noticed_at_every_start_moment(self):
        for sizes in ([250], [100], [85], [20], [10, 130, 40]):
            missed = [
                ms
                for ms in range(0, 250, 10)
                if not is_heard(listen(FakeMicrophone(split(recording(tone(0.26), before=1 + ms / 1000), sizes))))
            ]
            with self.subTest(message_ms=sizes):
                self.assertEqual(missed, [])

    def test_clicks_are_ignored(self):
        for click_ms in (5, 20, 50, 100):
            heard = [
                ms
                for ms in range(0, 250, 10)
                if is_heard(
                    listen(FakeMicrophone(split(recording(tone(click_ms / 1000), before=1 + ms / 1000), [250])))
                )
            ]
            with self.subTest(click_ms=click_ms):
                self.assertEqual(heard, [])

    def test_long_sentence_is_not_cut_off_and_stops_after_the_pause(self):
        # Words of 0.4 seconds with short gaps, 12 seconds in total
        sentence = np.tile(np.concatenate([tone(0.4), np.zeros(int(0.1 * RATE))]), 24)
        for noise in (10, 200):
            with self.subTest(noise=noise):
                samples = listen(FakeMicrophone(split(recording(sentence, noise=noise), [250])))
                loud = np.flatnonzero(np.abs(samples) > LOUD)
                self.assertAlmostEqual((loud[-1] - loud[0]) / RATE, 11.9, delta=0.1)
                self.assertLess(len(samples) / RATE, 13.2)

    def test_recording_ends_soon_after_the_word(self):
        messages = iter(split(recording(tone(0.5), before=1, after=10), [250]))
        self.assertTrue(is_heard(listen(FakeMicrophone(messages))))
        # 1.5 seconds until the end of the word and a pause of 0.8 seconds, so more than 8 seconds are left
        self.assertGreater(len(list(messages)) * 0.25, 8)

    def test_sample_rate_that_is_only_known_after_the_first_audio(self):
        audio = recording(tone(0.5, 44100), rate=44100, after=10)
        messages = iter(split(audio, [250], 44100))
        microphone = FakeMicrophone(messages, sample_rate=44100, first_sample_rate=16000)
        self.assertTrue(is_heard(listen(microphone)))
        self.assertGreater(len(list(messages)) * 0.25, 8)

    def test_half_samples_do_not_damage_the_audio(self):
        messages = [b"\x00"] * 3 + split(recording(tone(0.5)), [250])
        samples = listen(FakeMicrophone(messages))
        self.assertTrue(is_heard(samples))
        self.assertLess(np.abs(samples).max(), 5100)  # shifted by one byte, this is noise at full volume

    def test_earlier_silence_does_not_make_it_too_sensitive(self):
        # A microphone that is almost silent. The services use one recognizer for all requests
        recognizer = PhraseRecognizer()
        for _ in range(3):
            self.assertIsNone(listen(FakeMicrophone(split(recording([], after=5, noise=3), [250])), recognizer))

        faint = recording(tone(0.5) / 100, noise=3)  # such as a rustle
        self.assertIsNone(listen(FakeMicrophone(split(faint, [250])), recognizer))

        soft_voice = recording(tone(0.26) / 20, noise=3)
        samples = listen(FakeMicrophone(split(soft_voice, [250])), recognizer)
        self.assertIsNotNone(samples)
        self.assertGreater(np.abs(samples).max(), 200)

    def test_short_word_with_a_fixed_threshold(self):
        recognizer = PhraseRecognizer()
        recognizer.dynamic_energy_threshold = False
        audio = recognizer.listen(FakeMicrophone(split(recording(tone(0.26)), [250])), timeout=3)
        self.assertTrue(is_heard(np.frombuffer(audio.get_raw_data(), np.int16)))


if __name__ == "__main__":
    unittest.main()
