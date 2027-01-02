"""
Recording of one spoken phrase, shared by the Whisper services.
"""

import collections

import numpy as np
import speech_recognition as sr


class PhraseRecognizer(sr.Recognizer):
    """
    A speech_recognition Recognizer that notices short words, and does not mistake a speaker's own voice
    for background noise.

    ``sr.Recognizer`` measures time in whole blocks of audio. With the blocks of 250 ms of some
    microphones, it depends on the moment when a short word starts if it is noticed. So this class cuts
    all audio into blocks of ``BLOCK_SECONDS``, whatever the microphone sends. Sound shorter than
    ``phrase_threshold`` seconds is ignored, such as a click. The default of ``sr.Recognizer``, 0.3, also
    ignores words such as "no".

    With its dynamic energy threshold, ``sr.Recognizer`` moves the threshold towards 1.5 times the
    volume of everything it hears. While someone keeps talking, that is 1.5 times their own voice, so
    after a few seconds the speech counts as silence and the recording stops mid-sentence.

    This class adapts to all sound only until speech starts. After that it only follows the background
    noise, estimated from the quietest moments (``NOISE_PERCENTILE``) of the last ``NOISE_WINDOW``
    seconds: speech has short gaps, steady noise does not. The threshold never drops below its value
    at the start of speech. Without this estimate, a listen in a room louder than the threshold would
    never end.

    The dynamic threshold also never drops below ``MIN_ENERGY_THRESHOLD``. Some microphones are almost
    silent between sounds. The threshold would then become so low that any sound counts as speech, and it
    keeps that value for the next listen. Lower the minimum for a microphone that gives very soft speech.
    """

    BLOCK_SECONDS = 0.05
    NOISE_WINDOW = 3.0
    NOISE_PERCENTILE = 10
    MIN_ENERGY_THRESHOLD = 100

    def __init__(self):
        super().__init__()
        self.phrase_threshold = 0.2

    def listen(self, source, *args, **kwargs):
        source = _BlockSource(source, self.BLOCK_SECONDS)
        dynamic = self.dynamic_energy_threshold
        if dynamic:
            source = _MonitoredSource(source, self)
        try:
            return super().listen(source, *args, **kwargs)
        finally:
            self.dynamic_energy_threshold = dynamic


class _BlockSource(sr.AudioSource):
    """Passes audio on in blocks of a fixed duration. Only the last block before the end can be shorter."""

    def __init__(self, source, seconds):
        self._source = source
        self._seconds = seconds
        self._buffer = b""
        self.stream = self

    def __getattr__(self, name):
        return getattr(self._source, name)

    @property
    def CHUNK(self):
        return max(1, int(self._source.SAMPLE_RATE * self._seconds))

    def read(self, n_bytes):
        # Not n_bytes: the sample rate can be corrected by the first audio, after listen() has started
        while len(self._buffer) < self.CHUNK * self._source.SAMPLE_WIDTH:
            data = self._source.stream.read(n_bytes)
            if not data:  # the end of the audio
                block, self._buffer = self._buffer, b""
                return block
            # Half a sample would shift all audio after it. The AlphaMini sends one byte while it waits
            self._buffer += data[: len(data) - len(data) % self._source.SAMPLE_WIDTH]
        size = self.CHUNK * self._source.SAMPLE_WIDTH
        block, self._buffer = self._buffer[:size], self._buffer[size:]
        return block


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
        return getattr(self._source, name)  # SAMPLE_RATE can still change during the listen

    def read(self, n_bytes):
        data = self._source.stream.read(n_bytes)
        if not data:
            return data
        samples = np.frombuffer(data, dtype=np.int16).astype(np.float64)
        energy = int(np.sqrt(np.mean(samples ** 2)))  # whole number, as speech_recognition computes it
        recognizer = self._recognizer
        if self._start_threshold is None:
            recognizer.energy_threshold = max(recognizer.energy_threshold, recognizer.MIN_ENERGY_THRESHOLD)
            if energy <= recognizer.energy_threshold:
                return data
            self._start_threshold = recognizer.energy_threshold
            recognizer.dynamic_energy_threshold = False  # listen() no longer changes the threshold

        # Short frames, so that the gaps between words are not averaged away in larger blocks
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
