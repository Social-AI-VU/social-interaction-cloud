"""The compiled LocalVQE library. It has no Python code of its own: SIC loads it with ctypes."""

import os
import sys


def library_path():
    """
    :return: The path of the LocalVQE library for this platform
    :rtype: str
    """
    name = {"win32": "localvqe.dll", "darwin": "liblocalvqe.dylib"}.get(sys.platform, "liblocalvqe.so")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
