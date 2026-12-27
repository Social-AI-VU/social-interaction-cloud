"""
The health file of the local node.

The node writes the current time to this file after every round of checks in which all was well. The health check
of Docker runs in a process of its own, and only has to look at how old that time is.
"""

import os
import time

HEALTH_FILE = "/tmp/sic-node-healthy"
MAX_AGE = 30  # seconds


def write_health_file(path):
    """
    Write the current time to the health file.

    The file is replaced in one step, so that a health check never reads a file that is half written.
    """
    temporary_path = path + ".tmp"
    with open(temporary_path, "w", encoding="utf-8") as file:
        file.write(str(time.time()))
    os.replace(temporary_path, path)


def remove_health_file(path):
    """Remove the health file, if there is one. If that fails, it still becomes too old by itself."""
    try:
        os.remove(path)
    except OSError:
        pass


def is_healthy(path, max_age=MAX_AGE):
    """
    :return: True if the node wrote its health file less than max_age seconds ago
    :rtype: bool
    """
    try:
        with open(path, encoding="utf-8") as file:
            written = float(file.read())
    except (OSError, ValueError):
        return False
    # A time in the future means that the clock was set back, so it says nothing about the node
    return abs(time.time() - written) < max_age
