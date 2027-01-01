"""
TTS service.

This service turns text into speech. It sends the audio in pieces while it is being made, and can be stopped at any
moment. Where the requests go is a setting in the configuration, the provider. See providers.py for the possible ones.
"""

import base64
import collections
import io
import threading
import time
import traceback
import wave
from contextlib import closing

from sic_framework import SICComponentManager
from sic_framework.core.commands import service_command
from sic_framework.core.connector import SICConnector
from sic_framework.core.message_python2 import AudioChunkMessage, SICFailureMessage, StopAudioMessage
from sic_framework.core.service_python2 import SICService
from sic_framework.core.utils import is_sic_instance
from sic_framework.services.tts.providers import PROVIDERS, resolve_endpoint
from sic_framework.services.tts.speech_server import SpeechError, SpeechStopped, SpeechStream
from sic_framework.services.tts.speech_text import clean_text
from sic_framework.services.tts.tts_messages import (
    RegisteredVoice,
    RegisterVoiceRequest,
    TTSConf,
    TTSRequest,
    TTSResponse,
)

# The longest wait for the first audio, including the time to connect
FIRST_AUDIO_LIMIT = 10  # seconds
# The server prepares a new recording at its first use, which is slower
REGISTRATION_LIMIT = 30  # seconds
# The speech server has the same limits
MIN_CLIP_LENGTH = 1  # seconds
MAX_CLIP_LENGTH = 30  # seconds
# How many stopped requests to remember, for those that are still waiting for their turn
MAX_STOPPED_IDS = 100

# What the server says to prepare a new voice. Nobody hears it.
REGISTRATION_TEXT = "Hallo."

Voice = collections.namedtuple("Voice", ["audio_url", "transcript"])


class TTSComponent(SICService):
    """
    Service component that makes speech.

    It answers a TTSRequest with a TTSResponse, and a RegisterVoiceRequest with a RegisteredVoice. Requests are handled
    one by one. A StopAudioMessage arrives on another thread, so it can stop a request that is running.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Give the error about a wrong setting when the application starts, and not at its first sentence
        resolve_endpoint(self.params.provider)
        # Only in memory, and only for this application. The keys are (provider, name).
        self._voices = {}
        # Protects the fields below, which the threads for requests and messages share
        self._lock = threading.Lock()
        self._running_request = None
        self._running_stream = None
        self._stopped_ids = collections.deque(maxlen=MAX_STOPPED_IDS)
        self._stopped_until = None  # all requests that were sent before this moment are stopped

    @staticmethod
    def get_inputs():
        # Requests reach on_request without being listed
        return [StopAudioMessage]

    @staticmethod
    def get_output():
        return AudioChunkMessage

    @staticmethod
    def get_conf():
        return TTSConf()

    def stop(self, *args):
        """
        Stop the component, and the request that is running.

        :param args: Passed on to the normal stop()
        """
        # Resources normally belong in _cleanup(). But that waits until the running request has ended, and is skipped
        # if it takes too long. The request can be waiting for the server for up to 30 seconds, and only closing its
        # connection ends that wait. So this only ends the request, and releases nothing that a thread still needs.
        # The signal comes first, so that a request that was waiting for its turn does not start after this.
        self._signal_to_stop.set()
        with self._lock:
            if self._running_stream is not None:
                self._running_stream.close()
        super().stop(*args)

    def on_message(self, message):
        """
        Stop one request, or all requests that were sent before this message. A registration always continues.

        :param message: The message to handle
        :type message: StopAudioMessage
        """
        if not is_sic_instance(message, StopAudioMessage):
            return

        # A component that passes the message on does not set the time
        sent = message._timestamp or self._get_timestamp()
        with self._lock:
            if message.stream_id is None:
                self._stopped_until = max(sent, self._stopped_until or sent)
            else:
                self._stopped_ids.append(message.stream_id)
            if self._running_stream is not None and self._is_stopped(self._running_request):
                self._running_stream.close()

    def on_request(self, request):
        """
        Handle a request for speech or for a new voice.

        :param request: The request to handle
        :type request: SICRequest
        :return: The reply. Errors are in its error field.
        :rtype: SICMessage
        """
        if is_sic_instance(request, TTSRequest):
            return self._speak(request)
        if is_sic_instance(request, RegisterVoiceRequest):
            return self._register_voice(request)

        error = "Invalid request type: {}".format(type(request))
        self.logger.error(error)
        return SICFailureMessage(error)

    def _speak(self, request):
        """
        Make the speech of a text, and send every piece as soon as it arrives if the request asks for that.

        :param request: The request to answer
        :type request: TTSRequest
        :return: All audio together
        :rtype: TTSResponse
        """
        start = time.monotonic()
        audio = bytearray()
        sample_rate = self._get_setting(request, "sample_rate")
        stopped = False
        error = None
        try:
            with closing(self._make_speech(request)) as pieces:
                for piece, sample_rate in pieces:
                    if not audio:
                        # Do not log the text, because it can have the name of a child in it
                        self.logger.info(
                            "First audio after {:.2f} seconds, for {} characters".format(
                                time.monotonic() - start, len(request.text)
                            )
                        )
                    audio += piece
                    if request.stream:
                        self.output_message(AudioChunkMessage(piece, sample_rate, request.stream_id))
        except SpeechStopped:
            stopped = True
            self.logger.info("The speech was stopped")
        except Exception as e:
            error = self._report_error(e)

        if request.stream:
            # Always, because a speaker waits for it
            self.output_message(AudioChunkMessage(b"", sample_rate, request.stream_id, is_last=True))
        return TTSResponse(bytes(audio), sample_rate, request.stream_id, stopped=stopped, error=error)

    def _make_speech(self, request):
        """
        Find the settings of a request and send it to the server.

        :return: Tuples of (audio, sample rate). None if there is nothing to say.
        :rtype: Iterator[tuple[bytes, int]]
        """
        provider, endpoint = self._find_provider(request)
        name = self._get_setting(request, "voice")
        voice = self._voices.get((provider, name))
        if voice is None:
            # Without a recording, the server would use another voice for every request
            raise SpeechError(
                "Voice {!r} is not registered. Send a RegisterVoiceRequest first, and again after every new "
                "connection".format(name)
                if name
                else "No voice is set. Set voice in the configuration or in the request"
            )

        text = clean_text(request.text, keep_tags=PROVIDERS[provider]["speech_tags"])
        if not text.strip():
            return
        body = self._build_body(
            text,
            voice,
            model=self._get_setting(request, "model"),
            seed=request.seed,
            sample_rate=self._get_setting(request, "sample_rate"),
        )
        yield from self._read_audio(request, endpoint, body, FIRST_AUDIO_LIMIT)

    def _register_voice(self, request):
        """
        Keep a new voice, if the server can speak with it.

        :param request: The request to answer
        :type request: RegisterVoiceRequest
        :return: The name of the voice, with an error if it cannot be used
        :rtype: RegisteredVoice
        """
        start = time.monotonic()
        try:
            provider, endpoint = self._find_provider(request)
            voice = self._make_voice(request)
            body = self._build_body(REGISTRATION_TEXT, voice, model=self.params.model)
            with closing(self._read_audio(request, endpoint, body, REGISTRATION_LIMIT)) as pieces:
                next(pieces)  # the first audio is enough
        except SpeechStopped:
            return RegisteredVoice(request.name, error="The service stopped before the voice was ready")
        except Exception as e:
            return RegisteredVoice(request.name, error=self._report_error(e))

        self._voices[(provider, request.name)] = voice
        self.logger.info("A new voice is ready after {:.2f} seconds".format(time.monotonic() - start))
        return RegisteredVoice(request.name)

    @staticmethod
    def _make_voice(request):
        """
        Check a recording and turn it into what the server needs.

        :raises SpeechError: If the recording or its description cannot be used
        """
        if not request.name:
            raise SpeechError("The voice has no name")
        if not request.transcript or not request.transcript.strip():
            raise SpeechError("The transcript is empty. Give the exact text of the recording")
        if not request.sample_rate or request.sample_rate <= 0:
            raise SpeechError("The recording has no valid sample rate")
        if len(request.waveform) % 2:
            raise SpeechError("The recording is not 16-bit audio, because it has an odd number of bytes")
        seconds = len(request.waveform) / 2 / request.sample_rate
        if not MIN_CLIP_LENGTH <= seconds <= MAX_CLIP_LENGTH:
            raise SpeechError(
                "The recording takes {:.1f} seconds. It must be 16-bit mono audio of {} to {} seconds".format(
                    seconds, MIN_CLIP_LENGTH, MAX_CLIP_LENGTH
                )
            )

        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as clip:
            clip.setnchannels(1)
            clip.setsampwidth(2)
            clip.setframerate(request.sample_rate)
            clip.writeframes(request.waveform)
        audio_url = "data:audio/wav;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
        return Voice(audio_url, request.transcript)

    @staticmethod
    def _build_body(text, voice, **options):
        """Make the fields for the server. It uses its own default for an option that is None."""
        body = {
            "input": text,
            "ref_audio": voice.audio_url,
            "ref_text": voice.transcript,
            "stream": True,
            "stream_format": "audio",  # without this, the server does not send plain audio
            "response_format": "pcm",
        }
        body.update((name, value) for name, value in options.items() if value is not None)
        return body

    def _read_audio(self, request, endpoint, body, first_audio_limit):
        """
        Send a request to the server, in such a way that on_message() and stop() can end it.

        :return: Tuples of (audio, sample rate)
        :rtype: Iterator[tuple[bytes, int]]
        :raises SpeechStopped: If the request was stopped, also if that was before its turn
        """
        base_url, api_key = endpoint
        stream = SpeechStream(base_url, api_key, first_audio_limit, self._get_deadline(request))
        with self._lock:
            # Check this under the lock. Otherwise a stop can come after the check and before there is a stream to close.
            if self._signal_to_stop.is_set() or self._is_stopped(request):
                raise SpeechStopped()
            self._running_request = request
            self._running_stream = stream
        try:
            with closing(stream.read(body)) as pieces:
                for piece in pieces:
                    if self._signal_to_stop.is_set():
                        raise SpeechStopped()
                    yield piece, stream.sample_rate
        finally:
            with self._lock:
                self._running_request = None
                self._running_stream = None

    def _is_stopped(self, request):
        """Whether a StopAudioMessage was meant for this request. Only call this with the lock."""
        if not is_sic_instance(request, TTSRequest):
            return False
        if request.stream_id in self._stopped_ids:
            return True
        # Both times come from Redis, so the clocks of the machines do not have to be equal
        return (
            self._stopped_until is not None
            and request._timestamp is not None
            and request._timestamp < self._stopped_until
        )

    def _find_provider(self, request):
        """
        :return: Tuple of (name of the provider, (address, key))
        :raises SpeechError: If the provider cannot be used
        """
        provider = self._get_setting(request, "provider")
        try:
            return provider, resolve_endpoint(provider)
        except ValueError as e:
            raise SpeechError(str(e)) from None

    def _get_setting(self, request, name):
        """Take a setting from the request, or else from the configuration."""
        value = getattr(request, name)
        return value if value is not None else getattr(self.params, name)

    def _get_deadline(self, request):
        """
        Find the moment at which the application stops waiting for the reply.

        The time that the request waited behind another one counts too.

        :return: A value of time.monotonic(), or None if there is no limit
        :rtype: float
        """
        if request._timeout is None:
            return None
        now, sent = self._get_timestamp(), request._timestamp  # tuples of (seconds, microseconds)
        waited = now[0] - sent[0] + (now[1] - sent[1]) / 1e6
        return time.monotonic() + request._timeout - waited

    def _report_error(self, error):
        """
        Log why a request failed, and describe it for the application.

        :param error: The error
        :type error: Exception
        :return: The text for the application
        :rtype: str
        """
        if isinstance(error, SpeechError):
            text = str(error)
            self.logger.error("No complete speech. {}".format(text))
            return text

        # A mistake in the request or in this service. Leave out the text of the error, because it can have a part of
        # the request in it.
        text = "Unexpected error in the TTS service: {}".format(type(error).__name__)
        self.logger.error("{}\n{}".format(text, "".join(traceback.format_tb(error.__traceback__))))
        return text


class TTS(SICConnector):
    """
    Connector for the SIC TTS Component.
    """

    component_class = TTSComponent
    component_group = "TTS"


@service_command
def main():
    """
    Run a ComponentManager that can start the TTS Component, called by 'run-tts'
    """
    SICComponentManager([TTSComponent], component_group="TTS")


if __name__ == "__main__":
    main()
