"""
Python interface to the C API of LocalVQE (ggml/localvqe_api.h), with ctypes.

The compiled library comes from the package sic-localvqe-native. Audio is 16 kHz mono float32 in [-1, 1].
"""

import ctypes
import os
from ctypes import POINTER, c_char_p, c_float, c_int, c_size_t

import numpy as np

from sic_framework.services.localvqe.localvqe_models import get_model_path

_handle = c_size_t  # contexts and options are integers with the size of a pointer
_samples = POINTER(c_float)

_FUNCTIONS = {
    # name: (argument types, return type)
    "localvqe_options_new": ([], _handle),
    "localvqe_options_free": ([_handle], None),
    "localvqe_options_set_model_path": ([_handle, c_char_p], c_int),
    "localvqe_options_set_threads": ([_handle, c_int], c_int),
    "localvqe_new_with_options": ([_handle], _handle),
    "localvqe_free": ([_handle], None),
    "localvqe_last_error": ([_handle], c_char_p),
    "localvqe_sample_rate": ([_handle], c_int),
    "localvqe_hop_length": ([_handle], c_int),
    "localvqe_process_frame_f32": ([_handle, _samples, _samples, c_int, _samples], c_int),
    "localvqe_reset": ([_handle], None),
    "localvqe_set_noise_gate": ([_handle, c_int, c_float], c_int),
}


class LocalVQEError(RuntimeError):
    """The LocalVQE library is missing or reports an error."""


def load_library():
    """
    Load the LocalVQE library: the file in $LOCALVQE_LIBRARY, or else the one in sic-localvqe-native.

    :return: The library
    :rtype: ctypes.CDLL
    """
    path = os.environ.get("LOCALVQE_LIBRARY")
    if not path:
        try:
            from sic_localvqe_native import library_path
        except ImportError as e:
            raise LocalVQEError(
                'The LocalVQE library is not installed. Run: pip install "social-interaction-cloud[localvqe]"'
            ) from e
        path = library_path()

    try:
        library = ctypes.CDLL(os.path.abspath(os.path.expanduser(path)))
        for name, (argument_types, return_type) in _FUNCTIONS.items():
            function = getattr(library, name)
            function.argtypes = argument_types
            function.restype = return_type
    except (OSError, AttributeError) as e:
        raise LocalVQEError("Cannot use the LocalVQE library {}: {}".format(path, e)) from e
    return library


def _encode_path(path):
    """
    Encode a path for LocalVQE. On Windows it can only open a path with other characters than ASCII, such as the name
    of a user, by its short form ("C:\\Users\\MLLER~1").
    """
    if os.name == "nt" and not path.isascii():
        short_path = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.kernel32.GetShortPathNameW(path, short_path, len(short_path)):
            path = short_path.value
    return path.encode("utf-8")


class LocalVQE:
    """
    Removes echo from a stream of audio, one hop at a time.

    :param model: A model name or path, see get_model_path()
    :type model: str
    :param threads: Number of CPU threads. Default: at most 4
    :type threads: int
    :param noise_gate_dbfs: Replace output below this level by silence. None turns it off.
    :type noise_gate_dbfs: float
    """

    def __init__(self, model=None, threads=None, noise_gate_dbfs=None):
        self._context = 0
        self._library = load_library()
        self.model_path = get_model_path(model)

        options = self._library.localvqe_options_new()
        try:
            self._check(self._library.localvqe_options_set_model_path(options, _encode_path(self.model_path)))
            self._check(self._library.localvqe_options_set_threads(options, threads or 0))
            self._context = self._library.localvqe_new_with_options(options)
        finally:
            self._library.localvqe_options_free(options)
        if not self._context:
            raise LocalVQEError("LocalVQE cannot load the model {}".format(self.model_path))

        self.sample_rate = self._library.localvqe_sample_rate(self._context)
        self.hop_length = self._library.localvqe_hop_length(self._context)
        if noise_gate_dbfs is not None:
            self._check(self._library.localvqe_set_noise_gate(self._context, 1, noise_gate_dbfs))

    def process_hop(self, mic, ref):
        """
        Remove the echo of ref from mic.

        :param mic: hop_length samples of the microphone
        :type mic: numpy.ndarray
        :param ref: hop_length samples of what the speakers play
        :type ref: numpy.ndarray
        :return: hop_length samples without echo
        :rtype: numpy.ndarray
        """
        if not self._context:
            raise LocalVQEError("LocalVQE is closed")
        mic = np.ascontiguousarray(mic, dtype=np.float32)
        ref = np.ascontiguousarray(ref, dtype=np.float32)
        if mic.shape != (self.hop_length,) or ref.shape != (self.hop_length,):
            raise ValueError("LocalVQE needs {} samples at a time".format(self.hop_length))
        out = np.empty(self.hop_length, dtype=np.float32)
        self._check(
            self._library.localvqe_process_frame_f32(
                self._context,
                mic.ctypes.data_as(_samples),
                ref.ctypes.data_as(_samples),
                self.hop_length,
                out.ctypes.data_as(_samples),
            )
        )
        return out

    def reset(self):
        """Forget all audio so far."""
        self._library.localvqe_reset(self._context)

    def close(self):
        """Release the memory of the model."""
        if self._context:
            self._library.localvqe_free(self._context)
            self._context = 0

    def _check(self, code):
        if code != 0:
            reason = self._library.localvqe_last_error(self._context) if self._context else None
            raise LocalVQEError("LocalVQE error {}: {}".format(code, (reason or b"").decode("utf-8", "replace")))
