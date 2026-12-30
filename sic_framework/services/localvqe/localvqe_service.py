"""
Echo cancellation: removes what the speakers play from the audio of the microphone, so that voice detection hears
the user and not the robot itself. Start it with 'run-localvqe'.

The output is made for detecting that someone speaks. Use the audio of the microphone itself for speech recognition.
"""

import collections
import threading

import numpy as np

from sic_framework import SICComponentManager
from sic_framework.core.commands import service_command
from sic_framework.core.connector import SICConnector
from sic_framework.core.message_python2 import AudioMessage, SICSuccessMessage
from sic_framework.core.service_python2 import SICService
from sic_framework.core.utils import is_sic_instance
from sic_framework.services.localvqe.localvqe_binding import LocalVQE
from sic_framework.services.localvqe.localvqe_messages import (
    LocalVQEConf,
    LocalVQEResetRequest,
    RefAudioMessage,
)


def get_reference_channel(component_channel):
    return component_channel + ":reference"


class ReferenceTrack:
    """
    What the speakers play, on a timeline in samples.

    Audio that arrives before the previous audio has ended is placed after it, just like speakers play it.
    """

    def __init__(self):
        self._chunks = collections.deque()  # (position of the first sample, samples)
        self._end = None

    def add(self, position, samples, tolerance):
        """
        Add audio that starts at a position. A gap shorter than tolerance is the jitter of the messages, not a pause.
        """
        if self._end is not None and position <= self._end + tolerance:
            position = self._end
        self._chunks.append((position, samples))
        self._end = position + len(samples)

    def read(self, position, length):
        """Get the samples from a position on, with zeros where nothing played, and forget everything before it."""
        out = np.zeros(length, dtype=np.float32)
        while self._chunks and self._chunks[0][0] + len(self._chunks[0][1]) <= position:
            self._chunks.popleft()
        for start, samples in self._chunks:
            first, last = max(start, position), min(start + len(samples), position + length)
            if first < last:
                out[first - position : last - position] = samples[first - start : last - start]
        return out


class LocalVQEComponent(SICService):
    """
    Removes the audio in RefAudioMessage from the AudioMessages of a microphone, and outputs the result.

    Both must be 16 kHz mono. The microphone sets the pace: there is output for all its audio, also if there is no
    reference.
    """

    COMPONENT_STARTUP_TIMEOUT = 60  # the first start downloads the model
    PROCESS_ALL_MESSAGES = True
    # Messages arrive a bit early or late. Up to this difference (seconds), a stream is taken to be continuous.
    JITTER = 0.1

    def __init__(self, *args, **kwargs):
        super(LocalVQEComponent, self).__init__(*args, **kwargs)
        self.vqe = LocalVQE(self.params.model, self.params.threads, self.params.noise_gate_dbfs)
        self._lock = threading.Lock()  # the reference and requests come in on another thread than the microphone
        self._warned = set()
        self._clear()
        self.logger.info("LocalVQE is ready, model: {}".format(self.vqe.model_path))

    def _clear(self):
        self._reference = ReferenceTrack()
        self._mic = np.zeros(0, dtype=np.float32)  # samples that do not fill a hop yet
        self._mic_end = None  # position of the end of the microphone audio so far

    @staticmethod
    def get_inputs():
        # The reference comes in on its own channel. It is not listed as a second input, because then the service would
        # wait for a reference before it processes the microphone.
        return [AudioMessage]

    @staticmethod
    def get_output():
        return AudioMessage

    @staticmethod
    def get_conf():
        return LocalVQEConf()

    def start(self):
        self._reference_thread = self._redis.register_message_handler(
            get_reference_channel(self.component_channel),
            self.on_reference,
            name="{}_reference_handler".format(self.component_endpoint),
            logger=self.logger,
        )
        super(LocalVQEComponent, self).start()

    def on_message(self, message):
        self._convert_timestamp(message)
        super(LocalVQEComponent, self).on_message(message)

    def on_reference(self, message):
        self._convert_timestamp(message)
        samples = self._get_samples(message, "reference")
        if samples is not None:
            position = self._to_position(message._timestamp + self.params.reference_delay)
            with self._lock:
                self._reference.add(position, samples, self._to_position(self.JITTER))

    def on_request(self, request):
        if is_sic_instance(request, LocalVQEResetRequest):
            with self._lock:
                self.vqe.reset()
                self._clear()
            return SICSuccessMessage()
        raise NotImplementedError("Unknown request type {}".format(type(request)))

    def execute(self, inputs):
        message = inputs.get(AudioMessage)
        samples = self._get_samples(message, "microphone")
        if samples is None:
            return None

        with self._lock:
            # A microphone sends audio when it has been recorded, so the timestamp is the end of the audio
            end = self._to_position(message._timestamp)
            if self._mic_end is None or abs(end - self._mic_end - len(samples)) > self._to_position(self.JITTER):
                self._mic_end = end - len(samples)
            self._mic_end += len(samples)
            self._mic = np.concatenate([self._mic, samples])

            hop = self.vqe.hop_length
            length = len(self._mic) // hop * hop
            if length == 0:
                return None
            mic, self._mic = self._mic[:length], self._mic[length:]
            ref = self._reference.read(self._mic_end - len(self._mic) - length, length)
            out = np.concatenate(
                [self.vqe.process_hop(mic[i : i + hop], ref[i : i + hop]) for i in range(0, length, hop)]
            )

        pcm = np.round(np.clip(out, -1.0, 1.0) * 32767).astype("<i2").tobytes()
        return AudioMessage(pcm, sample_rate=self.vqe.sample_rate, is_stream=True)

    @staticmethod
    def _convert_timestamp(message):
        if isinstance(message._timestamp, (tuple, list)):  # Redis gives (seconds, microseconds)
            message._timestamp = message._timestamp[0] + message._timestamp[1] / 1e6

    def _to_position(self, seconds):
        return int(round(seconds * self.vqe.sample_rate))

    def _get_samples(self, message, name):
        """
        :return: The audio of a message as float32 in [-1, 1], or None if its sample rate is wrong
        """
        if message.sample_rate != self.vqe.sample_rate:
            if name not in self._warned:
                self._warned.add(name)
                self.logger.error(
                    "Ignoring the {} audio: it is {} Hz and must be {} Hz, for example with "
                    "MicrophoneConf(sample_rate={})".format(
                        name, message.sample_rate, self.vqe.sample_rate, self.vqe.sample_rate
                    )
                )
            return None
        return np.frombuffer(message.waveform, dtype="<i2").astype(np.float32) / 32768

    def _cleanup(self):
        self._redis.unregister_callback(self._reference_thread)
        with self._lock:
            self.vqe.close()


class SICLocalVQE(SICConnector):
    """Connector for the LocalVQE echo cancellation service."""

    component_class = LocalVQEComponent
    component_group = "LocalVQE"

    def send_message(self, message):
        """
        Send a message to the service. A RefAudioMessage goes over a channel of its own: the input channel is the
        output of the microphone, so other services that use the microphone would take the reference for its audio.
        """
        if not is_sic_instance(message, RefAudioMessage):
            super(SICLocalVQE, self).send_message(message)
            return
        message._timestamp = self._get_timestamp()
        self._redis.send_message(get_reference_channel(self.component_channel), message)


@service_command
def main():
    """Run a ComponentManager that can start the LocalVQE service."""
    SICComponentManager([LocalVQEComponent], component_group="LocalVQE")


if __name__ == "__main__":
    main()
