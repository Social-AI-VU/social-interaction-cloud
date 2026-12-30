"""
message_python2.py

This module contains the SICMessage class, which is the base class for all messages in the SIC framework.
"""

import io
import os
import random
import re
import time

import numpy as np
import six

from . import utils

if not six.PY3:
    import cPickle as pickle

    # Set path manually on pepper and nao
    lib_turbo_jpeg_path = (
        "/"
        + os.path.join(*__file__.split(os.sep)[:-3])
        + "/lib/libturbojpeg/lib32/libturbojpeg.so.0"
    )
else:
    lib_turbo_jpeg_path = None
    import pickle


# Names of fields that hold a secret, such as api_key, keyfile_json, password or token. The words are between
# underscores, so max_tokens, keys and bypass_install do not match.
SECRET_FIELD_REGEX = re.compile(
    r"(^|_)([a-z0-9]*(key|keyfile|passwords?|passwd|passphrase|token|secrets?|credentials?)|pass)(_|$)", re.IGNORECASE
)
HIDDEN_VALUE = "[hidden]"


class FakeTurboJpeg(object):
    """
    Replacement for TurboJPEG that uses PIL.

    It gives the same images as TurboJPEG, so one side of a connection can use TurboJPEG and the other side this class.
    Like TurboJPEG, it reads and returns the colors in the order blue, green, red. Services and cameras that use
    another order get their own order back, because encoding and decoding both swap the colors.
    """

    def __init__(self):
        # Only needed without TurboJPEG
        from PIL import Image

        self._image = Image

    def encode(self, array):
        """
        Convert an image to JPEG bytes.

        :param array: The image, with the shape (height, width, 3), or (height, width) for a gray image
        :type array: np.ndarray
        :return: The JPEG bytes
        :rtype: bytes
        """
        if array.ndim == 3:
            array = np.ascontiguousarray(array[:, :, ::-1])
        output = io.BytesIO()
        # 85 is the default quality of TurboJPEG
        self._image.fromarray(array).save(output, format="JPEG", quality=85)
        return output.getvalue()

    def decode(self, jpeg):
        """
        Convert JPEG bytes to an image.

        :param jpeg: The JPEG bytes
        :type jpeg: bytes
        :return: The image, with the shape (height, width, 3)
        :rtype: np.ndarray
        """
        image = np.array(self._image.open(io.BytesIO(jpeg)).convert("RGB"))
        return image[:, :, ::-1]


try:
    from turbojpeg import TurboJPEG

    turbojpeg = TurboJPEG(lib_turbo_jpeg_path)
except (RuntimeError, ImportError):
    # fall back to PIL in case TurboJPEG is not installed
    # PIL _can_ use turbojpeg, but can also fall back to a slower libjpeg
    # it is recommended to install turbojpeg
    print("Turbojpeg not found, falling back to PIL")
    turbojpeg = FakeTurboJpeg()


class SICMessage(object):
    """
    The abstract message structure to pass messages around the SIC framework. Supports python types, numpy arrays
    and JPEG compression using libturbo-jpeg.

    :param _compress_images: Whether to compress images.
    :type _compress_images: bool
    :param _request_id: The request id of the message.
    :type _request_id: int
    :param _timestamp: The timestamp of the message.
    :type _timestamp: float
    :param _previous_component_name: The name of the previous component that created the message.
    :type _previous_component_name: str
    """

    # timestamp of the creation date of the data at its origin, e.g. camera, but not face detection (as it uses the
    # camera data, and should be aligned with data from the same creation time.
    _timestamp = None
    # A string with the name of the previous component that created it, used to differentiate messages of the same type.
    _previous_component_name = ""
    __NP_VALUES = []
    __JPEG_VALUES = []
    __SIC_MESSAGES = []
    _compress_images = False
    # this request id must be set when the message is sent as a reply to a SICRequest
    _request_id = None

    @classmethod
    def get_message_name(cls):
        """
        The pretty name of this message class.

        :return: The name of the message class.
        :rtype: str
        """
        return cls.__name__

    @classmethod
    def deserialize(cls, byte_string):
        """
        Convert object from its bytes representation, compatible between python2 and python3 and
        with support for numpy arrays.

        :param byte_string: The byte string to deserialize.
        :type byte_string: bytes
        :return: The deserialized object.
        :rtype: object
        """
        # Read pickle object
        obj = cls._pickle_load(byte_string)

        # Decompress SICMessage bytes to SICMessage
        for field in obj.__SIC_MESSAGES:
            field_val = getattr(obj, field)
            if not isinstance(field_val, bytes):
                field_val = field_val.encode("latin1")
            setattr(obj, field, SICMessage.deserialize(field_val))

        # Decompress numpy bytes to numpy arrays
        for field in obj.__NP_VALUES:
            field_val = getattr(obj, field)
            if not isinstance(field_val, bytes):
                field_val = field_val.encode("latin1")
            setattr(obj, field, obj._base2np(field_val))

        # Decompress JPEG images to numpy arrays
        for field in obj.__JPEG_VALUES:
            field_val = getattr(obj, field)
            if not isinstance(field_val, bytes):
                field_val = field_val.encode("latin1")
            setattr(obj, field, obj.jpeg2np(field_val))

        return obj

    @staticmethod
    def _np2base(inp):
        """
        Convert numpy arrays to byte arrays.

        :param inp: a numpy array
        :type inp: np.ndarray
        :return: the byte string
        """
        mem_stream = io.BytesIO()
        np.save(mem_stream, inp)
        return mem_stream.getvalue()

    @staticmethod
    def _base2np(inp):
        """
        Convert back from byte arrays to numpy arrays.

        :param inp: a byte string
        :type inp: bytes
        :return: the numpy array
        """
        memfile = io.BytesIO()
        memfile.write(inp)
        memfile.seek(0)
        return np.load(memfile)

    @staticmethod
    def np2jpeg(inp):
        """
        Convert numpy array to JPEG bytes.

        :param inp: a numpy array
        :type inp: np.ndarray
        :return: the JPEG bytes
        """
        return turbojpeg.encode(inp)

    @staticmethod
    def jpeg2np(inp):
        """
        Convert JPEG bytes to numpy array.

        :param inp: a JPEG bytes
        :type inp: bytes
        :return: the numpy array
        """
        # takes about 15 ms for 1280x960px
        img = turbojpeg.decode(inp)

        # the img np array now has the following flags:
        # C_CONTIGUOUS : False
        # OWNDATA: False

        # cv2 drawing functions fail, with cryptic type errors (but cv2.imShow does not)
        # the np.array() sets these flags to true
        # takes about 1 ms for 1280x960px
        img = np.array(img)

        return img

    def get_previous_component_name(self):
        """
        Get the name of the previous component that created the message.

        :return: The name of the previous component.
        :rtype: str
        """
        return self._previous_component_name


    def serialize(self):
        """
        Convert this object to its bytes representation, compatible between python2 and python3 and
        with support for numpy arrays.

        :return: 'bytes' in python3, 'str' in python2 (which are roughly the same)
        :rtype: bytes or str
        """
        self.__NP_VALUES = []
        self.__JPEG_VALUES = []
        self.__SIC_MESSAGES = []

        # Compress np arrays with np.save
        for attr in vars(self):
            attr_value = getattr(self, attr)

            if isinstance(attr_value, SICMessage):
                setattr(self, attr, attr_value.serialize())
                self.__SIC_MESSAGES.append(attr)
            elif isinstance(attr_value, np.ndarray):
                if (
                    self._compress_images
                    and attr_value.ndim == 3
                    and attr_value.shape[-1] == 3
                ):
                    setattr(self, attr, self.np2jpeg(attr_value))
                    self.__JPEG_VALUES.append(attr)
                else:
                    setattr(self, attr, self._np2base(attr_value))
                    self.__NP_VALUES.append(attr)

        # Pickle dataclass
        return pickle.dumps(self, protocol=2)

    @staticmethod
    def _pickle_load(byte_string):
        """
        Load a pickle object from a byte string.

        The pickle loads call is different between python versions. To reduce code duplication, this
        function is created to contain only the difference.

        :param byte_string: The byte string to load.
        :type byte_string: bytes
        :return: The loaded object.
        :rtype: object
        """

        # Not everything is a pickle object...
        # If byte_string starts with 'text:<channel_name>' some alien (non-SIC) agent is trying to tell us something...
        # Otherwise, the EISComponent has been doing the talking (sending messages of the form 'text:' and the logger
        # is listening to this talk too...
        try:
            # If decoding works, we have a string that was sent by someone...
            message = byte_string.decode("utf-8")
            if message.startswith("text:"):
                print("Communication with agent alien to SIC: sending or receiving message " + message)
                # We need to accommodate SIC and turn a string into a SIC message. So, let's give SIC what it needs...
                # If message was received from an alien agent on a reqreply channel, create a TextRequest object
                if message.startswith("text:reqreply:"):
                    byte_string = TextRequest(byte_string.decode("utf-8")).serialize()
                else:
                    # Whether the message was sent by a SIC component or received from an agent alien to SIC, create a
                    # TextMessage object
                    byte_string = TextMessage(byte_string.decode("utf-8")).serialize()

        except UnicodeError as e:
            # Pickle serialised objects will give a decoding exception; in that case we silently fail and assume we
            # have a Pickle object we need to deal with...
            pass

        try:
            if utils.PYTHON_VERSION_IS_2:
                byte_string = utils.ensure_binary(byte_string)
                return pickle.loads(byte_string)
            else:
                return pickle.loads(byte_string, encoding="latin1")

        except pickle.UnpicklingError as e:
            raise pickle.UnpicklingError(
                "Byte string is likely not a SICMessage ({}). It starts with: {!r}".format(e, byte_string[:50])
            )

        except AttributeError as e:
            raise AttributeError(
                "You likely haven't imported the class that caused the original error in your SICApplication.\n--> Original error: {}".format(
                    e
                )
            )
        except TypeError as e:
            raise TypeError(
                "You tried to deserialize a wrong type of message, or sent unpickleable types such as numpy arrays nested in objects. \n The message starts with: {!r}\n(original error: {})".format(
                    byte_string[:50], e
                )
            )

    def __eq__(self, other):
        """
        Loose check to compare if messages are the same type. type(a) == type(b) might not work because the messages
        might have been created on different machines.

        :param other: The other message to compare to.
        :type other: SICMessage
        :return: Whether the messages are the same type.
        :rtype: bool
        """
        if hasattr(other, "get_message_name"):
            return self.get_message_name() == other.get_message_name()
        else:
            return False

    def __repr__(self):
        """
        Get a string representation of this message, for example for the logs.

        Long values are cut off. The value of a field with a name such as ``api_key``, ``keyfile_json``, ``password``
        or ``token`` is replaced by ``[hidden]``, unless it is empty.

        :return: The string representation of this message.
        :rtype: str
        """
        max_len = 20
        out = str(self.__class__.__name__) + "\n"

        for attr in sorted(vars(self)):
            if attr.startswith("__"):
                continue

            attr_value = str(getattr(self, attr))
            # An empty value stays visible, to show that a key is missing
            if attr_value not in ("", "None") and SECRET_FIELD_REGEX.search(attr):
                attr_value = HIDDEN_VALUE
            out += " " + attr + ":" + attr_value[:max_len]

            if len(attr_value) > max_len:
                out += "[...]"

            out += "\n"

        return out


######################################################################################
#                             Message types                                          #
######################################################################################


class SICConfMessage(SICMessage):
    """
    A type of message that carries configuration information for services.
    """

    def __init__(self):
        # Plain configuration message; lifecycle is managed by the application.
        pass


class SICRequest(SICMessage):
    """
    A type of message that must be met with a reply, a SICMessage with the same request id, on the same channel.
    """

    _request_id = None
    # How many seconds the application waits for the reply, counted from _timestamp. None if it does not wait, or if
    # an older SIC version sent the request. A component can use it to stop work that nobody waits for anymore.
    _timeout = None

    def __init__(self, request_id=None):
        if request_id:
            self._request_id = request_id
        else:
            # TODO https://softwareengineering.stackexchange.com/questions/339125/acceptable-to-rely-on-random-ints-being-unique
            # should be a global that gets incremented, or 512
            self._request_id = random.getrandbits(128)


class SICControlMessage(SICMessage):
    """
    Superclass for all messages that are related to component control
    """


class SICControlRequest(SICRequest):
    """
    Superclass for all requests that are related to component control
    """


class SICPingRequest(SICControlRequest):
    """
    A request for a ping to check if alive.
    """


class SICPongMessage(SICControlMessage):
    """
    A pong to reply to a ping request.;
    """


class SICSuccessMessage(SICControlMessage):
    """
    Special type of message to signal a request was successfully completed.
    """

class SICFailureMessage(SICControlMessage):
    """
    Special type of message to signal a request was not successfully completed.
    """
    def __init__(self, message=""):
        self.message = message

class SICStopServerRequest(SICControlRequest):
    """
    Special type of message to signal a ComponentManager it should stop as the user no longer needs it.
    """

class SICIgnoreRequestMessage(SICControlMessage):
    """
    Special type of message with the request_response_id set to -1. This means it will not
    be automatically set to the id of the request this is a reply to, and in effect will
    not reply to the request as the user will ignore this reply.
    """

    _request_id = -1


######################################################################################
#                             Common data formats                                    #
######################################################################################


class CompressedImage(object):
    """
    Compress WxHx3 np arrays using libturbo-jpeg to speed up network transfer of
    images. This is LOSSY JPEG compression, which means the image is not exactly the same.
    Non-image array content will be destroyed by this compression.

    Color images have the channels in the order blue, green, red (BGR), like OpenCV. All cameras in SIC send this
    order by default. Use ``image[:, :, ::-1]`` to convert between BGR and RGB, for example for PIL.

    :param image: The image, with the shape (height, width, 3) in BGR, or (height, width) for a gray image
    :type image: np.ndarray
    """

    _compress_images = True

    def __init__(self, image):
        self.image = image


class CompressedImageMessage(CompressedImage, SICMessage):
    """
    See CompressedImage
    """

    def __init__(self, *args, **kwargs):
        CompressedImage.__init__(self, *args, **kwargs)
        SICMessage.__init__(self)


class CompressedImageRequest(CompressedImage, SICRequest):
    """
    See CompressedImage
    """

    def __init__(self, *args, **kwargs):
        CompressedImage.__init__(self, *args, **kwargs)
        SICRequest.__init__(self)


class UncompressedImageMessage(SICMessage):
    """
    Message class to send images/np array without JPEG compression. The data is
    compressed using default np.save lossless compression. In other words: the
    data does not change after compression, but this is much slower than JPEGCompressedImageMessage

    Color images have the channels in the order blue, green, red (BGR), as in CompressedImage.
    """

    _compress_images = False

    def __init__(self, image):
        self.image = image


class Audio(object):
    """
    A message that containes a byte representation of pulse-code modulated (PCM) 16-bit signed little endian
    integer waveform audio data. 
    
    Integers are represented as a python byte array because this is the expected and provided data format of 
    common hardware audio hardware and libraries. For compatibility with other services ensure that your data follows 
    EXACTLY this data type. This should be the most common format, but please check your data format.

    You can convert to and from .wav files using the built-in module https://docs.python.org/2/library/wave.html
    """

    def __init__(self, waveform, sample_rate, is_stream=False):
        self.sample_rate = sample_rate
        assert isinstance(waveform, bytes) or isinstance(
            waveform, bytearray
        ), "Waveform must be a byte array"
        self.waveform = waveform
        self.is_stream = is_stream


class AudioMessage(Audio, SICMessage):
    """
    Message class to send audio data.
    """

    def __init__(self, *args, **kwargs):
        Audio.__init__(self, *args, **kwargs)
        SICMessage.__init__(self)


class AudioChunkMessage(AudioMessage):
    """
    A part of an audio stream. A speaker starts to play the stream before all chunks have arrived.

    The audio is always mono. Send the chunks of a stream in the right order, and mark the last one with is_last.

    :param waveform: 16-bit mono audio. The last chunk can be empty.
    :type waveform: bytes
    :param sample_rate: The sample rate of the audio
    :type sample_rate: int
    :param stream_id: The ID of the stream. Use a new one for every stream, such as ``str(uuid.uuid4())``.
    :type stream_id: str
    :param is_last: Whether this is the last chunk of the stream
    :type is_last: bool
    """

    stream_id = None
    is_last = False

    def __init__(self, waveform, sample_rate, stream_id, is_last=False):
        AudioMessage.__init__(self, waveform, sample_rate, is_stream=True)
        self.stream_id = stream_id
        self.is_last = is_last


class StopAudioMessage(SICMessage):
    """
    Tells a speaker to stop playing, and to drop the audio that is waiting.

    :param stream_id: The stream to stop. None stops all audio, including audio from a request.
    :type stream_id: str
    """

    stream_id = None

    def __init__(self, stream_id=None):
        super(StopAudioMessage, self).__init__()
        self.stream_id = stream_id


class AudioPlaybackMessage(SICMessage):
    """
    Sent by a speaker when an audio stream starts and ends.

    :param stream_id: The ID of the stream
    :type stream_id: str
    :param state: STARTED, FINISHED (everything was played) or STOPPED (it ended early)
    :type state: str
    :param seconds: How many seconds of the stream were played
    :type seconds: float
    """

    STARTED = "started"
    FINISHED = "finished"
    STOPPED = "stopped"

    stream_id = None
    state = None
    seconds = 0.0

    def __init__(self, stream_id, state, seconds=0.0):
        super(AudioPlaybackMessage, self).__init__()
        self.stream_id = stream_id
        self.state = state
        self.seconds = seconds


class AudioRequest(Audio, SICRequest):
    """
    Request class to send audio data.
    """

    def __init__(self, *args, **kwargs):
        Audio.__init__(self, *args, **kwargs)
        SICRequest.__init__(self)


class Text(object):
    """
    A simple object with a string as text.
    """

    def __init__(self, text):
        self.text = text


class TextMessage(Text, SICMessage):
    """
    Message class to send text data.
    """

    def __init__(self, *args, **kwargs):
        Text.__init__(self, *args, **kwargs)
        SICMessage.__init__(self)


class TextRequest(Text, SICRequest):
    """
    Request class to send text data.
    """

    def __init__(self, *args, **kwargs):
        Text.__init__(self, *args, **kwargs)
        SICRequest.__init__(self)


class BoundingBox(object):
    """
    Bounding box for identifying an object in an image.
    
    (x,y) represents the top-left pixel of the bounding box, and (w,h) indicates the width and height.
    Identifier can be used implementation specific to for example indicate a specific object type or detected person.
    Confidence indicates the confidence of the detection mechanism.
    """

    def __init__(self, x, y, w, h, identifier=None, confidence=None):
        self.x = x
        self.y = y
        self.w = w
        self.h = h
        self.identifier = identifier
        self.confidence = confidence

    def xywh(self):
        """
        Get the coordinates as a numpy array.
        
        :return: The coordinates as a numpy array.
        :rtype: np.ndarray
        """
        return np.array([self.x, self.y, self.w, self.h])

    def __str__(self):
        """
        Get a string representation of this bounding box.
        
        :return: The string representation of this bounding box.
        :rtype: str
        """
        return "BoundingBox\nxywh: {}\nidentifier: {}\nconfidence: {}".format(
            self.xywh(), self.identifier, self.confidence
        )


class BoundingBoxesMessage(SICMessage):
    """
    Message class to send multiple bounding boxes.
    """

    def __init__(self, bboxes):
        self.bboxes = bboxes
