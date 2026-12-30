import time
from math import ceil, gcd

import numpy as np

from sic_framework.core.component_manager_python2 import SICComponentManager
from sic_framework.core.connector import SICConnector
from sic_framework.core.message_python2 import (
    AudioChunkMessage,
    AudioMessage,
    AudioPlaybackMessage,
    SICConfMessage,
    SICMessage,
    StopAudioMessage,
)
from sic_framework.core.actuator_python2 import SICActuator
from sic_framework.core.utils import is_sic_instance
from sic_framework.devices.audio_playback import AudioPlayback
from sic_framework.devices.common_reachy_mini.reachy_mini_autonomous import (
    ReachyMiniAutonomousActuator,
)


class ReachyMiniSpeakersConf(SICConfMessage):
    def __init__(self, sample_rate=16000):
        self.sample_rate = sample_rate


class StreamResampler(object):
    """
    Changes the sample rate of audio that arrives in blocks.

    It remembers the end of the previous block. Resampling each block separately gives clicks at the borders.
    Less than a millisecond at the end is kept until the next block.

    :param source_rate: The sample rate of the audio
    :type source_rate: int
    :param target_rate: The sample rate that the device needs
    :type target_rate: int
    """

    def __init__(self, source_rate, target_rate):
        divisor = gcd(source_rate, target_rate)
        self.source_rate = source_rate
        self._up = target_rate // divisor
        self._down = source_rate // divisor

        # Each output sample is a weighted sum of the input samples around it. The weights are a low-pass filter,
        # and depend on where the output sample falls between two input samples: its phase.
        cutoff = min(1.0, target_rate / source_rate)
        self._width = ceil(10 / cutoff)  # input samples on each side
        phases = np.arange(self._up)[:, None] / self._up
        distance = np.arange(1 - self._width, self._width + 1)[None, :] - phases
        window = np.i0(5.0 * np.sqrt(np.clip(1 - (distance / self._width) ** 2, 0, None)))
        weights = np.sinc(distance * cutoff) * window
        self._weights = weights / weights.sum(axis=1, keepdims=True)

        self._samples = np.zeros(self._width - 1)  # silence before the first sample
        self._position = 0  # of the next output sample, in steps of 1 / up input samples

    def process(self, samples):
        """
        Resample the next block.

        :param samples: Mono audio
        :type samples: numpy.ndarray
        :return: The audio with the new sample rate. It can be empty if the block is very short.
        :rtype: numpy.ndarray
        """
        samples = np.concatenate((self._samples, samples))
        taps = 2 * self._width
        last_start = len(samples) - taps
        count = max(0, ((last_start + 1) * self._up - 1 - self._position) // self._down + 1)
        positions = self._position + self._down * np.arange(count)
        starts, phases = positions // self._up, positions % self._up
        output = np.einsum("ij,ij->i", samples[starts[:, None] + np.arange(taps)], self._weights[phases])

        next_position = self._position + self._down * count
        used = min(next_position // self._up, len(samples))
        self._samples = samples[used:]
        self._position = next_position - used * self._up
        return output


class ReachyMiniSpeakersActuator(SICActuator):
    """
    Plays audio through Reachy Mini's speaker, in the order in which it arrives. The audio is 16-bit mono.

    - An AudioRequest gives a reply when its audio has been played or was stopped.
    - An AudioMessage is played without a reply.
    - AudioChunkMessages are played while the rest of the stream is still arriving. An AudioPlaybackMessage tells when
      the stream starts and ends.
    - A StopAudioMessage stops one stream or all audio.

    On a wireless robot, the sound starts and stops about half a second later than the AudioPlaybackMessage says. The
    audio that is already on its way to the robot still plays after a stop.
    """

    HAS_OWN_LOOP = True

    MAX_AHEAD = 0.1
    """
    How many seconds of audio to give to the SDK in advance. More makes a stop slower to handle, and less gives gaps when
    the computer is busy.
    """

    def __init__(self, *args, **kwargs):
        super(ReachyMiniSpeakersActuator, self).__init__(*args, **kwargs)
        from sic_framework.devices.reachy_mini import ReachyMiniDevice

        self.mini = ReachyMiniDevice._mini_instance
        self._sdk_rate = self.mini.media.get_output_audio_samplerate()
        self._resampler = None
        self._play_until = 0.0  # when the audio that the SDK has will end
        self.mini.media.start_playing()

        self._playback = AudioPlayback(
            write=self._write,
            clear=self._clear,
            get_delay=self._get_delay,
            output_message=self.output_message,
            signal_to_stop=self._signal_to_stop,
            stopped=self._stopped,
            logger=self.logger,
        )
        self._playback.start()

    @staticmethod
    def get_conf():
        return ReachyMiniSpeakersConf()

    @staticmethod
    def get_inputs():
        return [AudioMessage, AudioChunkMessage, StopAudioMessage]

    @staticmethod
    def get_output():
        return AudioPlaybackMessage

    def _get_delay(self):
        return max(0.0, self._play_until - time.monotonic())

    def _write(self, waveform, sample_rate, channels):
        """
        Give a block of audio to the SDK. Only called by the thread of the playback.

        The SDK puts audio in a queue and returns at once. So wait here until the queue is almost empty.

        :param waveform: 16-bit mono audio
        :type waveform: bytes
        :param sample_rate: The sample rate of the audio
        :type sample_rate: int
        :param channels: Always 1
        :type channels: int
        """
        self._signal_to_stop.wait(max(0.0, self._get_delay() - self.MAX_AHEAD))

        now = time.monotonic()
        if self._play_until < now:  # it was silent
            self._play_until = now
            self._resampler = None

        samples = np.frombuffer(waveform, dtype=np.int16) / 32767.0
        if sample_rate != self._sdk_rate:
            if self._resampler is None or self._resampler.source_rate != sample_rate:
                self._resampler = StreamResampler(sample_rate, self._sdk_rate)
            samples = self._resampler.process(samples)
        else:
            self._resampler = None
        if not len(samples):
            return

        self.mini.media.push_audio_sample(samples.astype(np.float32).reshape(-1, 1))
        duration = float(len(samples)) / self._sdk_rate
        self._play_until += duration
        autonomous = ReachyMiniAutonomousActuator.get_instance()
        if autonomous is not None:
            autonomous.notify_speech(duration)

    def _clear(self):
        """Drop the audio that the SDK has not played yet. A wireless robot still plays what is on its way."""
        self._play_until = 0.0
        self._resampler = None
        autonomous = ReachyMiniAutonomousActuator.get_instance()
        if autonomous is not None:
            autonomous.stop_speech()
        self.mini.media.audio.clear_player()  # the media manager itself does not have this method

    def _play(self, audio):
        return self._playback.play(audio.waveform, audio.sample_rate or self.params.sample_rate)

    def on_request(self, request):
        sound = self._play(request)
        sound.done.wait()
        if sound.error is not None:
            raise sound.error
        # The SDK now has all audio, but still plays the last part. A stop sets _play_until to 0.
        end = self._play_until
        while time.monotonic() < min(end, self._play_until) and not self._signal_to_stop.is_set():
            time.sleep(0.005)
        return SICMessage()

    def on_message(self, message):
        # Never wait for audio here. Messages are handled one by one, so a stop would have to wait too.
        if is_sic_instance(message, StopAudioMessage):
            self._playback.stop(message.stream_id)
        elif is_sic_instance(message, AudioChunkMessage):
            self._playback.play_chunk(message)
        else:
            self._play(message)

    def _cleanup(self):
        try:
            self.mini.media.stop_playing()
        except Exception:
            pass


class ReachyMiniSpeakers(SICConnector):
    component_class = ReachyMiniSpeakersActuator
    component_group = "ReachyMini"


if __name__ == "__main__":
    SICComponentManager([ReachyMiniSpeakersActuator], component_group="ReachyMini")
