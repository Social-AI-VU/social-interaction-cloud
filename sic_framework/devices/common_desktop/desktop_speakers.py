import numpy as np

from sic_framework import SICActuator, SICComponentManager
from sic_framework.core.connector import SICConnector
from sic_framework.core.message_python2 import (
    AudioChunkMessage,
    AudioMessage,
    AudioPlaybackMessage,
    SICConfMessage,
    SICMessage,
    StopAudioMessage,
)
from sic_framework.core.utils import is_sic_instance
from sic_framework.devices.audio_playback import AudioPlayback


class SpeakersConf(SICConfMessage):
    """
    Settings of the desktop speakers.

    :param sample_rate: The sample rate at the start. Audio with another rate opens the output again, which takes a
        moment, so give the rate that you will use.
    :type sample_rate: int
    :param channels: The number of channels in the audio of an AudioRequest or AudioMessage
    :type channels: int
    :param device_index: The PortAudio index of the output device. None selects the default device.
    :type device_index: int
    """

    def __init__(self, sample_rate=44100, channels=1, device_index=None):
        self.sample_rate = sample_rate
        self.channels = channels
        self.device_index = device_index


class DesktopSpeakersActuator(SICActuator):
    """
    Plays audio on the speakers of the computer, in the order in which it arrives.

    - An AudioRequest gives a reply when its audio has been played or was stopped.
    - An AudioMessage is played without a reply.
    - AudioChunkMessages are played while the rest of the stream is still arriving. An AudioPlaybackMessage tells when
      the stream starts and ends.
    - A StopAudioMessage stops one stream or all audio.
    """

    HAS_OWN_LOOP = True

    def __init__(self, *args, **kwargs):
        super(DesktopSpeakersActuator, self).__init__(*args, **kwargs)

        self.stream = None
        self._stream_rate = None
        self._open_stream(self.params.sample_rate)

        self._playback = AudioPlayback(
            write=self._write,
            clear=self._clear,
            get_delay=lambda: self.stream.latency if self.stream else 0,
            output_message=self.output_message,
            signal_to_stop=self._signal_to_stop,
            stopped=self._stopped,
            logger=self.logger,
        )
        self._playback.start()

    def _open_stream(self, sample_rate):
        # Importing sounddevice starts the audio system, and fails on a computer without audio.
        # So import it here: then the rest of the desktop, such as the camera, still works there.
        import sounddevice as sd

        # device_index is a PortAudio device index (same numbering as PyAudio);
        # None selects the default output device.
        self.stream = sd.RawOutputStream(
            samplerate=sample_rate,
            channels=self.params.channels,
            dtype="int16",
            device=self.params.device_index,
            latency="low",  # the default of sounddevice doubles the delay
        )
        self.stream.start()
        self._stream_rate = sample_rate

    @staticmethod
    def get_conf():
        return SpeakersConf()

    @staticmethod
    def get_inputs():
        return [AudioMessage, AudioChunkMessage, StopAudioMessage]

    @staticmethod
    def get_output():
        return AudioPlaybackMessage

    def _write(self, waveform, sample_rate, channels):
        """
        Write a block of audio to the speakers. Only called by the thread of the playback.

        :param waveform: 16-bit audio, with interleaved channels
        :type waveform: bytes
        :param sample_rate: The sample rate of the audio
        :type sample_rate: int
        :param channels: The number of channels in the audio
        :type channels: int
        """
        if self.stream is None or sample_rate != self._stream_rate:
            self._close_stream()
            self._open_stream(sample_rate)
        if channels == 1 and self.params.channels > 1:
            waveform = np.repeat(np.frombuffer(waveform, dtype=np.int16), self.params.channels).tobytes()
        self.stream.write(waveform)

    def _clear(self):
        """Drop the audio that sounddevice has received but not played yet."""
        if self.stream is not None:
            self.stream.abort()
            self.stream.start()

    def _close_stream(self):
        """Close the output, after it has played the audio that it has."""
        stream, self.stream = self.stream, None
        if stream is not None:
            stream.stop()
            stream.close()

    def _play(self, audio):
        return self._playback.play(
            audio.waveform, audio.sample_rate or self.params.sample_rate, self.params.channels
        )

    def on_request(self, request):
        sound = self._play(request)
        sound.done.wait()
        if sound.error is not None:
            raise sound.error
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
        self.logger.info("Stopped speakers")
        try:
            self._close_stream()
        except Exception:
            pass


class DesktopSpeakers(SICConnector):
    component_class = DesktopSpeakersActuator
    component_group = "Desktop"


if __name__ == "__main__":
    SICComponentManager([DesktopSpeakersActuator], component_group="Desktop")
