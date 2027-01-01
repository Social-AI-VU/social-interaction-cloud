"""
The messages of the TTS service.

The pieces of a stream are normal ``AudioChunkMessage`` objects, and a ``StopAudioMessage`` stops a request. Both are in
``core/message_python2.py``. The fields here are plain text, numbers, booleans and bytes.
"""

import uuid

from sic_framework import SICConfMessage, SICMessage, SICRequest
from sic_framework.core.message_python2 import AudioMessage


class TTSConf(SICConfMessage):
    """
    Configuration of the TTS service. A request can name other settings for itself.

    :param provider: Where requests go. The service does not start without it. 'local' is a speech server that the
                     machine running the service knows.
    :type provider: str
    :param voice: The voice to use, by the name in its RegisterVoiceRequest
    :type voice: str
    :param model: Name of the model. None lets the server use its own model.
    :type model: str
    :param sample_rate: Ask the server for audio with this sample rate. None uses the rate of the model.
        Not every model can make audio with another sample rate. Higgs Audio v3 always gives 24,000 Hz. vLLM-Omni then
        refuses the request, and the reply has an error. Leave sample_rate out for that model.
    :type sample_rate: int
    """

    provider = None
    voice = None
    model = None
    sample_rate = None

    def __init__(self, provider=None, voice=None, model=None, sample_rate=None):
        super().__init__()
        self.provider = provider
        self.voice = voice
        self.model = model
        self.sample_rate = sample_rate


class TTSRequest(SICRequest):
    """
    Ask for the speech of a text. The reply is a TTSResponse.

    Make a new request for every sentence. Speakers remember which streams were stopped, so they do not play a request
    that is sent again after a stop.

    :param text: One sentence, or a few
    :type text: str
    :param voice: The voice, or None for the one in the configuration
    :type voice: str
    :param stream: True also sends every piece of audio as an AudioChunkMessage, as soon as it arrives
    :type stream: bool
    :param provider: The provider, or None for the one in the configuration
    :type provider: str
    :param model: The model, or None for the one in the configuration
    :type model: str
    :param sample_rate: The sample rate, or None for the one in the configuration.
        Not every model can make audio with another sample rate. Higgs Audio v3 always gives 24,000 Hz. vLLM-Omni then
        refuses the request, and the reply has an error. Leave sample_rate out for that model.
    :type sample_rate: int
    :param seed: Another seed gives another reading of the same text
    :type seed: int
    :param stream_id: The ID in the chunks, and the ID to stop. None makes a new one.
    :type stream_id: str
    """

    text = ""
    voice = None
    stream = False
    provider = None
    model = None
    sample_rate = None
    seed = None
    stream_id = None

    def __init__(
        self,
        text,
        voice=None,
        stream=False,
        provider=None,
        model=None,
        sample_rate=None,
        seed=None,
        stream_id=None,
    ):
        super().__init__()
        self.text = text
        self.voice = voice
        self.stream = stream
        self.provider = provider
        self.model = model
        self.sample_rate = sample_rate
        self.seed = seed
        self.stream_id = str(uuid.uuid4()) if stream_id is None else stream_id


class TTSResponse(AudioMessage):
    """
    All audio of a TTSRequest, also when it was streamed.

    :param waveform: 16-bit mono audio. Not complete if the request was stopped or has an error.
    :type waveform: bytes
    :param sample_rate: The sample rate of the audio. Can be None if there is no audio.
    :type sample_rate: int
    :param stream_id: The ID of the request
    :type stream_id: str
    :param stopped: True if the request was stopped
    :type stopped: bool
    :param error: Why there is no complete audio, or None if nothing went wrong
    :type error: str
    """

    stream_id = None
    stopped = False
    error = None

    def __init__(self, waveform, sample_rate, stream_id=None, stopped=False, error=None):
        super().__init__(waveform, sample_rate)
        self.stream_id = stream_id
        self.stopped = stopped
        self.error = error


class RegisterVoiceRequest(SICRequest):
    """
    Make a voice from a recording. The reply is a RegisteredVoice.

    The service keeps the voice until the application stops. A new registration with the same name replaces it.

    :param name: The name to use for this voice in TTSConf and TTSRequest
    :type name: str
    :param waveform: 16-bit mono audio of 1 to 30 seconds. About 10 seconds works well.
    :type waveform: bytes
    :param sample_rate: The sample rate of the recording
    :type sample_rate: int
    :param transcript: The exact text that is spoken in the recording
    :type transcript: str
    :param provider: The provider, or None for the one in the configuration. A voice belongs to one provider.
    :type provider: str
    """

    name = None
    waveform = b""
    sample_rate = None
    transcript = ""
    provider = None

    def __init__(self, name, waveform, sample_rate, transcript, provider=None):
        super().__init__()
        self.name = name
        self.waveform = waveform
        self.sample_rate = sample_rate
        self.transcript = transcript
        self.provider = provider


class RegisteredVoice(SICMessage):
    """
    The result of a RegisterVoiceRequest.

    :param name: The name of the voice
    :type name: str
    :param error: Why the voice cannot be used, or None if it is ready
    :type error: str
    """

    name = None
    error = None

    def __init__(self, name, error=None):
        super().__init__()
        self.name = name
        self.error = error
