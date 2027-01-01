import os
import subprocess
import tempfile
import threading
import time
import wave

from sic_framework import SICActuator, SICComponentManager, utils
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

if utils.PYTHON_VERSION_IS_2:
    import qi

# Python 2.7 has no monotonic clock
_now = getattr(time, "monotonic", time.time)


class NaoqiSpeakersConf(SICConfMessage):
    """
    Configuration for the NAOqi speaker component.
    """
    def __init__(self):
        """
        Initialize default audio configuration values for the NAOqi speaker component.
        """
        self.no_channels = 1
        self.sample_rate = 16000
        self.index = -1


class PulseOutput(object):
    """
    Plays audio with pacat, a program of PulseAudio, the sound system of the robot.

    NAOqi can play a stream too, but it starts and stops about 0.8 seconds later. Every sound gets its own pacat,
    because pacat only plays the last part of a sound when its input is closed.

    :param signal_to_stop: The component stops when this event is set, so do not wait any longer
    :type signal_to_stop: threading.Event
    :param logger: The logger of the speaker
    :type logger: logging.Logger
    """

    START_SECONDS = 0.1
    """How long it takes before a new pacat is heard. Measured on a NAO with NAOqi 2.8."""

    MAX_AHEAD = 0.1
    """How many seconds of audio to give to pacat in advance. Less gives gaps when the robot is busy."""

    def __init__(self, signal_to_stop, logger):
        self._signal_to_stop = signal_to_stop
        self._logger = logger
        self._process = None
        self._format = None
        self._audio_until = 0.0  # when pacat needs more audio. What is heard is START_SECONDS later

    def works(self):
        """
        Check if this robot can play audio with pacat, by playing a short silence.

        :rtype: bool
        """
        try:
            self._open(16000, 1)
            self._process.stdin.write(b"\x00\x00" * 1600)
            self._process.stdin.close()
            self._wait_for_exit(5)
            works = self._process.poll() == 0
            if not works:
                self._logger.warning("pacat does not work: {}".format(self._explain()))
            return works
        except (IOError, OSError) as e:
            self._logger.warning("pacat does not work: {}".format(e))
            return False
        finally:
            self.clear()

    def get_delay(self):
        """Return how many seconds it takes until all audio has been heard."""
        return max(0.0, self._audio_until + self.START_SECONDS - _now())

    def write(self, waveform, sample_rate, channels):
        """
        Play a block of audio. Waits while pacat has enough audio.

        :param waveform: 16-bit audio, with interleaved channels
        :type waveform: bytes
        :param sample_rate: The sample rate of the audio. PulseAudio converts it if needed.
        :type sample_rate: int
        :param channels: The number of channels in the audio
        :type channels: int
        """
        if self._process is not None and self._format != (sample_rate, channels):
            self.finish()
        if self._process is None or self._process.stdin.closed:
            self._end_previous()
            self._open(sample_rate, channels)
            self._audio_until = _now()

        self._signal_to_stop.wait(max(0.0, self._audio_until - _now() - self.MAX_AHEAD))
        try:
            self._process.stdin.write(waveform)
        except (IOError, OSError) as e:
            explanation = self._explain()
            self.clear()
            raise IOError("pacat stopped: {} {}".format(e, explanation))
        # If the audio came too late, there was a silence
        self._audio_until = max(self._audio_until, _now()) + float(len(waveform)) / (2 * channels * sample_rate)

    def finish(self):
        """Tell pacat that it has all audio. It plays what it has, and then ends by itself."""
        if self._process is not None and not self._process.stdin.closed:
            self._process.stdin.close()

    def clear(self):
        """Stop the sound at once."""
        self._audio_until = 0.0
        process, self._process = self._process, None
        if process is None:
            return
        if process.poll() is None:
            process.kill()
        process.wait()
        for pipe in (process.stdin, process.stdout):
            try:
                pipe.close()
            except (IOError, OSError):
                pass

    def _open(self, sample_rate, channels):
        environment = dict(os.environ)
        if hasattr(os, "getuid"):
            # SSH does not always set this, and pacat needs it to find PulseAudio
            environment.setdefault("XDG_RUNTIME_DIR", "/run/user/{}".format(os.getuid()))
        self._process = subprocess.Popen(
            [
                "pacat",
                "--playback",
                "--raw",
                "--format=s16le",
                "--latency-msec=40",
                "--rate={}".format(sample_rate),
                "--channels={}".format(channels),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
            close_fds=True,  # another program that keeps the input open would stop pacat from ending
            env=environment,
        )
        self._format = (sample_rate, channels)

    def _end_previous(self):
        """Wait until the previous sound has ended, or the two sounds would play at the same time."""
        if self._process is None:
            return
        self._wait_for_exit(self.get_delay() + 1)
        if self._process.poll() not in (0, None):
            self._logger.error("pacat could not play all audio: {}".format(self._explain()))
        self.clear()

    def _wait_for_exit(self, seconds):
        end = _now() + seconds
        while self._process.poll() is None and _now() < end and not self._signal_to_stop.is_set():
            time.sleep(0.005)

    def _explain(self):
        """Return what pacat printed. Only waits for a pacat that still runs by ending it."""
        if self._process.poll() is None:
            self._process.kill()
        return self._process.stdout.read().decode("utf-8", "replace").strip().encode("ascii", "replace").decode("ascii")


class FilePlayback(AudioPlayback):
    """Gives each sound to the speaker as one block, because NAOqi plays a file as a whole."""

    BLOCK_SECONDS = 24 * 60 * 60


class NaoqiSpeakerComponent(SICActuator):
    """
    Plays audio on the speakers of the robot, in the order in which it arrives. The audio is 16-bit mono.

    - An AudioRequest gives a reply when its audio has been played or was stopped.
    - An AudioMessage is played without a reply.
    - AudioChunkMessages are played while the rest of the stream is still arriving. An AudioPlaybackMessage tells when
      the stream starts and ends. It says ``started`` about 0.1 seconds before you hear the sound.
    - A StopAudioMessage stops one stream or all audio.

    An ``AudioRequest(..., is_stream=True)`` is different. Its audio is 16-bit stereo, and NAOqi plays it outside the
    queue. NAOqi starts when it has about a second of audio, so audio that is sent in small parts starts about a second
    late. The reply comes when NAOqi has all audio, which is up to a second before the sound ends. A StopAudioMessage
    without an ID also stops this audio, but that takes about 0.8 seconds.

    The other audio is played with PulseAudio. On a robot where that does not work, a sound is played as a file, and
    AudioChunkMessages are not supported.
    """

    HAS_OWN_LOOP = True

    MAX_FRAMES_PER_CALL = 16384
    """How much audio NAOqi accepts in one call."""

    def __init__(self, *args, **kwargs):
        """
        Initialize the NAOqi speaker component and connect to ALAudioDevice and ALAudioPlayer.
        """
        super(NaoqiSpeakerComponent, self).__init__(*args, **kwargs)

        self.session = qi.Session()
        self.session.connect("tcp://127.0.0.1:9559")

        self.audio_service = self.session.service("ALAudioDevice")
        self.audio_player_service = self.session.service("ALAudioPlayer")

        self._stop_stream = threading.Event()  # stops an is_stream request
        self._stop_file = threading.Event()
        self._refused_stream = None

        self._pulse = PulseOutput(self._signal_to_stop, self.logger)
        self._can_stream = self._pulse.works()
        if self._can_stream:
            self._playback = self._make_playback(
                AudioPlayback, self._pulse.write, self._pulse.clear, self._pulse.get_delay, self._pulse.finish
            )
        else:
            self.logger.warning("Audio is played as files, so this robot cannot play audio streams")
            self._playback = self._make_playback(FilePlayback, self._play_file, lambda: None, lambda: 0.0)
        self._playback.start()

    def _make_playback(self, playback_class, write, clear, get_delay, finish=None):
        return playback_class(
            write=write,
            clear=clear,
            get_delay=get_delay,
            output_message=self.output_message,
            signal_to_stop=self._signal_to_stop,
            stopped=self._stopped,
            logger=self.logger,
            finish=finish,
        )

    @staticmethod
    def get_conf():
        """
        Return the default configuration for this component.

        :returns: Default speaker configuration.
        :rtype: NaoqiSpeakersConf
        """
        return NaoqiSpeakersConf()

    @staticmethod
    def get_inputs():
        return [AudioMessage, AudioChunkMessage, StopAudioMessage]

    @staticmethod
    def get_output():
        return AudioPlaybackMessage

    def execute(self, request):
        if request.is_stream:
            self.stream_sound(request)
        else:
            self.play_sound(request)
        return SICMessage()

    def on_message(self, message):
        # Never wait for audio here. Messages are handled one by one, so a stop would have to wait too.
        if is_sic_instance(message, StopAudioMessage):
            self._playback.stop(message.stream_id)
            if message.stream_id is None:
                self._stop_stream.set()
                self._stop_file.set()
                self.audio_service.flushAudioOutputs()
        elif is_sic_instance(message, AudioChunkMessage):
            if self._can_stream:
                self._playback.play_chunk(message)
            else:
                self._refuse_chunk(message)
        else:
            self._playback.play(message.waveform, message.sample_rate)

    def play_sound(self, message):
        """
        Play audio, and wait until it has been heard or was stopped.

        :param message: 16-bit mono audio
        :type message: AudioRequest
        """
        sound = self._playback.play(message.waveform, message.sample_rate)
        sound.done.wait()
        if sound.error is not None:
            raise sound.error
        # The last part is still playing. A stop sets the delay to 0.
        end = _now() + self._pulse.get_delay()
        while _now() < end and self._pulse.get_delay() and not self._signal_to_stop.is_set():
            time.sleep(0.005)

    def stream_sound(self, message):
        """
        Give audio to NAOqi, without waiting until all of it has been heard.

        NAOqi holds about a second of audio. With more audio, this waits until the rest fits.

        :param message: 16-bit stereo audio. NAOqi supports sample rates of 16000, 22050, 44100 and 48000.
        :type message: AudioRequest
        """
        self._stop_stream.clear()
        self.audio_service.setParameter("outputSampleRate", message.sample_rate)
        bytes_per_frame = 4
        size = self.MAX_FRAMES_PER_CALL * bytes_per_frame
        for start in range(0, len(message.waveform), size):
            if self._stop_stream.is_set() or self._signal_to_stop.is_set():
                return
            pcm = message.waveform[start : start + size]
            if not self.audio_service.sendRemoteBufferToOutput(len(pcm) // bytes_per_frame, pcm):
                self.logger.error("NAOqi rejected a part of the audio")

    def _refuse_chunk(self, chunk):
        """Tell the application once per stream that it does not play, so that it does not wait for the end."""
        if chunk.stream_id == self._refused_stream:
            return
        self._refused_stream = chunk.stream_id
        self.logger.error("This robot cannot play audio streams, because pacat does not work. Use an AudioRequest")
        self.output_message(AudioPlaybackMessage(chunk.stream_id, AudioPlaybackMessage.STOPPED))

    def _play_file(self, waveform, sample_rate, channels):
        """Play a sound as a file, and wait until it ends. Only called by the thread of the playback."""
        self._stop_file.clear()
        handle, path = tempfile.mkstemp(suffix=".wav")
        os.close(handle)
        errors = []

        def play():
            try:
                self.audio_player_service.playFile(path)
            except Exception as e:
                errors.append(e)

        try:
            wav_file = wave.open(path, "wb")
            wav_file.setnchannels(channels)
            wav_file.setsampwidth(2)
            wav_file.setframerate(sample_rate)
            wav_file.writeframes(waveform)
            wav_file.close()

            thread = threading.Thread(target=play)
            thread.daemon = True
            thread.start()
            while thread.is_alive():
                thread.join(0.02)
                if self._stop_file.is_set() or self._signal_to_stop.is_set():
                    # Repeated, because the file may not have started yet
                    self.audio_player_service.stopAll()
        finally:
            os.remove(path)
        if errors:
            raise errors[0]

    def _cleanup(self):
        self._pulse.clear()
        try:
            self.session.close()
        except Exception:
            pass


class NaoqiSpeaker(SICConnector):
    component_class = NaoqiSpeakerComponent
    component_group = "Naoqi"


if __name__ == "__main__":
    SICComponentManager([NaoqiSpeakerComponent], component_group="Naoqi")
