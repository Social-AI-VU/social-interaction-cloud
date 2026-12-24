"""
One shared copy of every model in this process.

A service creates a new component for every application that connects. Without this cache each of those
components would load its own copy of the model. Services that run a model inside the local node, such as voice
detection or language understanding, get it from here instead.
"""

import threading


class _Entry:
    """A model, and the lock that makes other callers wait while it loads."""

    def __init__(self):
        self.lock = threading.Lock()
        self.loaded = False
        self.model = None


_entries = {}
_entries_lock = threading.Lock()


def get_model(name, loader):
    """
    Get a model, and load it if this is the first time that anyone asks for it.

    Callers that ask for the same name at the same time wait for the first load. Different models can load at the
    same time. If the loader raises, nothing is stored, so the next caller tries again.

    All callers share the returned object, so it must be safe to use from several threads.

    :param name: The name of the model. Include every setting that changes what the loader returns.
    :type name: str
    :param loader: Function without arguments that loads and returns the model
    :type loader: function
    :return: The model
    """
    with _entries_lock:
        entry = _entries.setdefault(name, _Entry())
    with entry.lock:
        if not entry.loaded:
            entry.model = loader()
            entry.loaded = True
        return entry.model
