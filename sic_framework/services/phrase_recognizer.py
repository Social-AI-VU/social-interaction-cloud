"""
Recording of one spoken phrase, shared by the Whisper services.
"""

import collections

import numpy as np
import speech_recognition as sr


class PhraseRecognizer(sr.Recognizer):
    """
    A speech_recognition Recognizer that does not mistake a speaker's own voice for background noise.

    With its dynamic energy threshold, ``sr.Recognizer`` moves the threshold towards 1.5 times the
    volume of everything it hears. While someone keeps talking, that is 1.5 times their own voice, so
    after a few seconds the speech counts as silence and the recording stops mid-sentence.

    This class adapts to all sound only until speech starts. After that it only follows the background
    noise, estimated from the quietest moments (``NOISE_PERCENTILE``) of the last ``NOISE_WINDOW``
    seconds: speech has short gaps, steady noise does not. The threshold never drops below its value
    at the start of speech. Without this estimate, a listen in a room louder than the threshold would
    never end.
    """

    NOISE_WINDOW = 3.0
    NOISE_PERCENTILE = 10

    def listen(self, source, *args, **kwargs):
        dynamic = self.dynamic_energy_threshold
        if dynamic:
            source = _MonitoredSource(source, self)
        try:
            return super().listen(source, *args, **kwargs)
        finally:
            self.dynamic_energy_threshold = dynamic


class _MonitoredSource(sr.AudioSource):
    """Passes audio on to the recognizer, and sets its threshold once speech has started."""

    FRAME_SECONDS = 0.05

    def __init__(self, source, recognizer):
        self._source = source
        self._recognizer = recognizer
        self._start_threshold = None  # threshold when speech started; None before that
        self._energies = collections.deque()
        self.stream = self

    def __getattr__(self, name):
        return getattr(self._source, name)  # SAMPLE_RATE and CHUNK can still change during the listen

    def read(self, n_bytes):
        data = self._source.stream.read(n_bytes)
        if not data:
            return data
        samples = np.frombuffer(data, dtype=np.int16).astype(np.float64)
        energy = int(np.sqrt(np.mean(samples ** 2)))  # whole number, as speech_recognition computes it
        recognizer = self._recognizer
        if self._start_threshold is None:
            if energy <= recognizer.energy_threshold:
                return data
            self._start_threshold = recognizer.energy_threshold
            recognizer.dynamic_energy_threshold = False  # listen() no longer changes the threshold

        # Short frames, so that the gaps between words are not averaged away in large chunks
        frame = max(1, int(self._source.SAMPLE_RATE * self.FRAME_SECONDS))
        for i in range(0, len(samples) - frame + 1, frame):
            self._energies.append(np.sqrt(np.mean(samples[i : i + frame] ** 2)))
        window = int(recognizer.NOISE_WINDOW / self.FRAME_SECONDS)
        while len(self._energies) > window:
            self._energies.popleft()
        if len(self._energies) == window:
            background = np.percentile(self._energies, recognizer.NOISE_PERCENTILE)
            recognizer.energy_threshold = max(self._start_threshold, background * recognizer.dynamic_energy_ratio)
        return data
