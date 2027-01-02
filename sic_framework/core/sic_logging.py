"""
sic_logging.py

This module contains the SICLogging class, which is used to log messages to the Redis log channel and a local logfile.
"""

from __future__ import print_function

import io
import logging
import re
import sys
import threading
import time
from collections import deque
from datetime import datetime
import os

from . import utils
from .message_python2 import SICMessage
from sic_framework.core.exceptions import SICRemoteError

try:
    BrokenPipeError
except NameError:
    # Python 2 doesn't define BrokenPipeError; treat it as an IOError.
    BrokenPipeError = IOError

# The most seconds that a stop waits for log messages that were already sent but are not shown yet
LAST_MESSAGES_TIMEOUT = 2.0

# The most seconds to wait until another thread is done with the log file
FILE_LOCK_TIMEOUT = 0.5

# Every log message can fail for the same reason, so report this at most once in this many seconds
ERROR_REPORT_INTERVAL = 10

ANSI_CODE_REGEX = re.compile(r'\033\[[0-9;]*m')

# loglevel interpretation, mostly follows python's defaults
CRITICAL = 50
ERROR = 40
WARNING = 30
INFO = 20 
DEBUG = 10 
NOTSET = 0


def get_log_channel(client_id=""):
    """
    Get the global log channel. All components on any device should log to this channel.
    """
    return "sic:logging:{client_id}".format(client_id=client_id)


class SICLogMessage(SICMessage):
    def __init__(self, msg, client_id=""):
        """
        A wrapper for log messages to be sent over the SIC SICRedisConnection pubsub framework.
        :param msg: The log message to send to the user
        """
        self.msg = msg
        self.client_id = client_id
        super(SICLogMessage, self).__init__()


class SICClientLog(object):
    """
    A class to subscribe to a Redis log channel and write all log messages to a logfile.

    Pseudo singleton object. Does nothing when this file is executed during the import, but can subscribe to the log
    channel for the user with subscribe_to_redis_log once.

    :param redis: The Redis instance to use for logging.
    :type redis: SICRedisConnection
    :param logfile: The file path to write the log to.
    :type logfile: str
    """
    def __init__(self):
        self.redis = None
        self.running = False
        self.logfile = None
        self.log_dir = None
        self.write_to_logfile = False
        self.lock = threading.Lock()
        # Only for the logfile and log_dir, so that a slow disk does not block the start or stop of the listener
        self.file_lock = threading.Lock()
        self._waiting_lines = deque()  # lines that are not in the logfile yet
        self._error_reported_at = None
        self.threshold = DEBUG
        self.file_log_threshold = DEBUG
        self.callback_thread = None

    def subscribe_to_redis_log(self, client_id=""):
        """
        Subscribe to the Redis log channel and display any messages on the terminal. 
        This function may be called multiple times but will only subscribe once.

        :return: None
        """
        with self.lock:  # Ensure thread-safe access
            if not self.running:
                self.running = True
                self.callback_thread = self.redis.register_message_handler(
                    get_log_channel(client_id), self._handle_redis_log_message, name="SICClientLog"
                )

    def stop(self):
        """
        Stop the logging and unregister the callback thread.

        Messages that were sent before this call are still shown and written to the logfile, unless that takes longer
        than ``LAST_MESSAGES_TIMEOUT``.
        """
        with self.lock:  # Ensure thread-safe access
            self.running = False
            redis, callback_thread = self.redis, self.callback_thread
            self.callback_thread = None

        if callback_thread and redis:
            try:
                redis.unregister_callback(callback_thread, drain_timeout=LAST_MESSAGES_TIMEOUT)
            except Exception:
                # Ignore errors during shutdown (Redis might already be closed)
                pass

        if self._acquire_file_lock():
            try:
                self._close_logfile()
            finally:
                self.file_lock.release()
        else:
            self._report_error("close the log file", "it is still in use, so the last lines can be missing")

    def set_log_file_path(self, path):
        """
        Set the path to the log file.

        :param path: The path to the log file.
        :type path: str
        """
        with self.file_lock:
            self._close_logfile()
            self.log_dir = os.path.normpath(path)
            if not os.path.exists(self.log_dir):
                os.makedirs(self.log_dir)


    def _handle_redis_log_message(self, message):
        """
        Handle a message sent on the Redis stream.

        If it surpasses the threshold, it will be printed to the terminal and written to the logfile (if enabled).

        An error is reported on stderr and not raised, because it would end the listener and lose all later messages.

        :param message: The message to handle.
        :type message: SICLogMessage
        """
        level = getattr(message, "level", logging.INFO)
        file_threshold = getattr(self, "file_log_threshold", self.threshold)
        if self.write_to_logfile and level >= file_threshold:
            try:
                self._write_to_logfile(message.msg)
            except Exception as e:
                self._report_error("write to the log file", e)
        if level >= self.threshold:
            try:
                self._show(message.msg)
            except BrokenPipeError:
                pass
            except Exception as e:
                self._report_error("show a log message", e)

    @staticmethod
    def _show(text):
        """
        Print a message. Characters that the terminal does not support are replaced.

        :param text: The message
        :type text: str
        """
        try:
            print(text, end="\n")
        except UnicodeEncodeError:
            encoding = getattr(sys.stdout, "encoding", None) or "ascii"
            print(text.encode(encoding, "replace").decode(encoding), end="\n")

    def _write_to_logfile(self, message):
        """
        Write a message to the logfile.

        If another thread uses the file for too long, the message waits. It is written before the next message, or when
        the file is closed.

        :param message: The message to write to the logfile.
        :type message: str
        """
        if self.log_dir is None:
            # on remote devices the log_dir is set to None. We don't want to write to a logfile on remote devices
            return

        if isinstance(message, bytes):  # a normal string in Python 2
            message = message.decode("utf-8", "replace")
        # strip ANSI codes and add a timestamp before writing to logfile
        clean_message = u"[{}] {}".format(datetime.now().strftime("%H:%M:%S"), ANSI_CODE_REGEX.sub("", message))
        if clean_message[-1] != "\n":
            clean_message += "\n"

        self._waiting_lines.append(clean_message)
        if not self._acquire_file_lock():
            return  # the next message or the stop writes this line
        try:
            self._write_waiting_lines()
        finally:
            self.file_lock.release()

    def _acquire_file_lock(self):
        """
        Wait a limited time for the lock of the logfile, so that a slow disk cannot hang a stop.

        :return: True if this thread now has the lock
        :rtype: bool
        """
        start = time.time()
        # Python 2 has no timeout for acquire()
        while not self.file_lock.acquire(False):
            # abs() because the clock of a robot can be set back
            if abs(time.time() - start) >= FILE_LOCK_TIMEOUT:
                return False
            time.sleep(0.01)
        return True

    def _write_waiting_lines(self):
        """
        Write all waiting lines to the logfile, and open it if needed. The caller must have the lock of the file.
        """
        while self._waiting_lines:
            line = self._waiting_lines.popleft()
            if self.logfile is None:
                if not os.path.exists(self.log_dir):
                    os.makedirs(self.log_dir)
                current_date = datetime.now().strftime("%Y-%m-%d")
                log_path = os.path.join(self.log_dir, "sic_{current_date}.log".format(current_date=current_date))
                # Without an encoding, Windows cannot write all characters
                self.logfile = io.open(log_path, "a", encoding="utf-8", errors="replace")
            self.logfile.write(line)
            self.logfile.flush()

    def _close_logfile(self):
        """
        Write the waiting lines and close the logfile. The caller must have the lock of the file.
        """
        try:
            self._write_waiting_lines()
            if self.logfile:
                self.logfile.close()
        except Exception as e:
            self._report_error("write to the log file", e)
        finally:
            self.logfile = None

    def _report_error(self, action, error):
        """
        Report on stderr that a log message was not handled, but not too often. Logging it could fail in the same way.

        :param action: What did not work
        :type action: str
        :param error: The reason
        :type error: Exception or str
        """
        now = time.time()
        # abs() because the clock of a robot can be set back
        if self._error_reported_at is not None and abs(now - self._error_reported_at) < ERROR_REPORT_INTERVAL:
            return
        self._error_reported_at = now
        try:
            sys.stderr.write("WARNING: SIC could not {}: {!r}\n".format(action, error))
            sys.stderr.flush()
        except Exception:  # there is no stderr, or it is closed
            pass

class SICRedisLogHandler(logging.Handler):
    """
    Facilities to log to Redis as a file-like object, to integrate with standard python logging facilities.

    Without a Redis instance, messages go directly to ``SIC_CLIENT_LOG`` of this process. An application uses this
    until it connects to Redis, see ``connect_client_logger``.

    :param redis: The Redis instance to use for logging, or None.
    :type redis: SICRedisConnection
    :param client_id: The client id of the device that is logging
    :type client_id: str
    """
    def __init__(self, redis, client_id):
        super(SICRedisLogHandler, self).__init__()
        self.redis = redis
        self.client_id = client_id
        self.logging_channel = get_log_channel(client_id)

    def emit(self, record):
        """
        Emit a log message to the Redis log channel.

        :param record: The log record to emit.
        :type record: logging.LogRecord
        """
        redis = self.redis  # another thread can set it while we are busy
        try:
            if redis is not None and redis.stopping:
                return # silently ignore messages if the application is stopping

            # Get the formatted message
            msg = self.format(record)
            
            # Create the log message with client_id if it exists
            log_message = SICLogMessage(msg)

            if redis is None:
                log_message.level = record.levelno
                SIC_CLIENT_LOG._handle_redis_log_message(log_message)
                return

            # If additional client id is provided (as with the ComponentManager), use it to send the log message to the correct channel
            if hasattr(record, 'client_id') and self.client_id == "":
                log_message.client_id = record.client_id
                log_channel = get_log_channel(log_message.client_id)
            else:
                log_channel = self.logging_channel

            log_message.level = record.levelno

            # Send over Redis
            redis.send_message(log_channel, log_message)
        except Exception:
            if redis is None or not redis.stopping:
                self.handleError(record)

    def readable(self):
        """
        Check if the stream is readable.

        :return: False
        :rtype: bool
        """
        return False

    def writable(self):
        """
        Check if the stream is writable.

        :return: True
        :rtype: bool
        """
        return True

    def write(self, msg):
        """
        Write a message to the Redis log channel.

        :param msg: The message to write to the Redis log channel.
        :type msg: str
        """
        # only send logs to redis if a redis instance is associated with this logger
        if self.redis != None:
            message = SICLogMessage(msg)
            self.redis.send_message(self.logging_channel, message)

    def flush(self):
        """
        Flush the stream.
        """
        return

class SICLogFormatter(logging.Formatter):
    """
    A formatter for SIC log messages.
    """
    # Define ANSI escape codes for colors
    LOG_COLORS = {
        logging.DEBUG: "\033[92m",  # Green
        logging.INFO: "\033[94m",   # Blue
        logging.WARNING: "\033[93m",  # Yellow
        logging.ERROR: "\033[91m",  # Deep Red
        logging.CRITICAL: "\033[101m\033[97m",  # Bright Red (White on Red Background)
    }
    RESET_COLOR = "\033[0m"  # Reset color

    def format(self, record):
        """
        Format a log message.

        :param record: The log record to format.
        :type record: logging.LogRecord
        """
        # Get the color for the current log level
        color = self.LOG_COLORS.get(record.levelno, self.RESET_COLOR)

        # Create the prefix part
        # Highlight and bold "SICApplication" in the logger name if present
        name = record.name
        pad_amount = 45
        if "SICApplication" in name:
            pad_amount = 58
            # ANSI escape codes: bold (\033[1m), yellow (\033[93m), reset (\033[0m)
            highlighted = "\033[1m\033[93mSICApplication\033[0m"
            name = name.replace("SICApplication", highlighted)
        name_ip = "[{name} {ip}]".format(
            name=name,
            ip=utils.get_ip_adress()
        )
        name_ip_padded = name_ip.ljust(pad_amount, '-')
        prefix = "{name_ip_padded}{color}{record_level}{reset_color}: ".format(name_ip_padded=name_ip_padded, color=color, record_level=record.levelname, reset_color=self.RESET_COLOR)

        # Split message into lines and handle each line
        try:
            message_lines = str(record.getMessage()).splitlines()
        except Exception as e:
            message_lines = ["ERROR: Could not get message from record: {}".format(record), "Exception: {e}".format(e=e)]
        if not message_lines:
            return prefix

        # Format first line with full prefix
        formatted_lines = ["{prefix}{message_lines}".format(prefix=prefix, message_lines=message_lines[0])]

        # For subsequent lines, indent to align with first line's content
        if len(message_lines) > 1:
            indent = ' ' * len(prefix)
            formatted_lines.extend("{indent}{line}".format(indent=indent, line=line.strip()) for line in message_lines[1:])

        # If an exception was attached (e.g., logger.exception), append formatted exception text
        if record.exc_info:
            try:
                exc_text = self.formatException(record.exc_info)
            except Exception:
                exc_text = None
            if exc_text:
                indent = ' ' * len(prefix)
                for line in str(exc_text).splitlines():
                    formatted_lines.append("{indent}{line}".format(indent=indent, line=line))

        # Join all lines with newlines
        return '\n'.join(formatted_lines)

    def formatException(self, exec_info):
        """
        Prepend every exception with a | to indicate it is not local.

        :param exec_info: The exception information.
        :type exec_info: tuple
        :return: The formatted exception.
        :rtype: str
        """
        text = super(SICLogFormatter, self).formatException(exec_info)
        text = "| " + text.replace("\n", "\n| ")
        text += "\n| NOTE: Exception occurred in SIC framework, not application"
        return text


def get_sic_logger(name="", client_id="", redis=None, client_logger=False):
    """
    Set up logging to the log output channel to be able to report messages to users.

    :param name: A readable and identifiable name to indicate to the user where the log originated
    :type name: str
    :param client_id: The client id of the device that is logging
    :type client_id: str
    :param redis: The SICRedisConnection object. Without it, messages are shown directly by this process.
    :type redis: SICRedisConnection
    :param client_logger: Whether this process shows the messages of all components of this client
    :type client_logger: bool
    :return: The logger.
    :rtype: logging.Logger
    """
    # logging initialisation
    # Always set logger to DEBUG so it logs everything - SICClientLog will filter what to display
    logger = logging.Logger(name)
    logger.setLevel(DEBUG)
    log_format = SICLogFormatter()

    handler_redis = SICRedisLogHandler(redis, client_id)
    handler_redis.setFormatter(log_format)
    logger.addHandler(handler_redis)

    if client_logger and redis is not None:
        connect_client_logger(logger, redis, client_id)

    return logger

def connect_client_logger(logger, redis, client_id=""):
    """
    Show the log messages of all components of this client, and send the messages of a logger over Redis from now on.

    :param logger: A logger of get_sic_logger, that can be made without Redis
    :type logger: logging.Logger
    :param redis: The SICRedisConnection object
    :type redis: SICRedisConnection
    :param client_id: The client id of the device that is logging
    :type client_id: str
    """
    # Subscribe first. A message that is sent before that would be lost.
    SIC_CLIENT_LOG.redis = redis
    SIC_CLIENT_LOG.subscribe_to_redis_log(client_id)
    for handler in logger.handlers:
        if isinstance(handler, SICRedisLogHandler):
            handler.redis = redis

# pseudo singleton object. Does nothing when this file is executed during the import, but can subscribe to the log
# channel for the user with subscribe_to_redis_log once
SIC_CLIENT_LOG = SICClientLog()

def set_log_level(level):
    """
    Set the log level threshold for SICClientLog, for both the terminal and the log file.
    This filters which messages are displayed/written, but all messages are still logged.
    
    :param level: The log level threshold (DEBUG, INFO, WARNING, ERROR, CRITICAL)
    :type level: int
    """
    SIC_CLIENT_LOG.threshold = level
    SIC_CLIENT_LOG.file_log_threshold = level

def set_log_file(path):
    SIC_CLIENT_LOG.write_to_logfile = True
    SIC_CLIENT_LOG.set_log_file_path(path)