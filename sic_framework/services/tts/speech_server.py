"""
One request to a speech server, which another thread can stop at any moment.

The server must have the address ``/audio/speech`` of the API of OpenAI, and accept a recording of the voice in
``ref_audio`` and ``ref_text``. vLLM-Omni does.
"""

import http.client
import json
import re
import socket
import ssl
import threading
import time
from urllib.parse import urlsplit

# The longest wait for the next piece, after the first audio
PIECE_LIMIT = 10  # seconds
READ_SIZE = 65536  # bytes
MAX_ERROR_LENGTH = 300  # characters

TIME_LIMIT_PASSED = "The application stopped waiting before the speech was complete"


class SpeechError(Exception):
    """The server gave no complete audio. The text is meant for the application."""


class SpeechStopped(Exception):
    """The request was stopped before the audio was complete."""


class SpeechStream:
    """
    The audio of one request, in pieces.

    :param base_url: The address of the server, which ends in /v1
    :type base_url: str
    :param api_key: The key, or None if the server needs none
    :type api_key: str
    :param first_audio_limit: How many seconds connecting and waiting for the first audio can take together
    :type first_audio_limit: float
    :param deadline: When the application stops waiting, as a value of time.monotonic(). None if there is no limit.
    :type deadline: float
    """

    def __init__(self, base_url, api_key, first_audio_limit, deadline=None):
        self.sample_rate = None  # known when the first piece arrives
        self.closed = False
        self._url = urlsplit(base_url)
        self._api_key = api_key
        self._first_audio_limit = first_audio_limit
        self._deadline = deadline
        self._timeout_text = None
        self._lock = threading.Lock()
        self._socket = None

    def close(self):
        """
        Stop the request. Can be called from another thread, before and during the audio.

        While the connection is being made there is nothing to close yet. The request then ends right after that.
        """
        with self._lock:
            self.closed = True
            if self._socket is not None:
                try:
                    # Closing a socket does not wake a thread that is reading from it, but this does. The method of
                    # SSLSocket also changes the object, which is not safe while another thread uses it.
                    socket.socket.shutdown(self._socket, socket.SHUT_RDWR)
                except OSError:
                    pass  # already closed

    def read(self, body):
        """
        Send the request and give every piece of audio as soon as it arrives.

        :param body: The fields of the request
        :type body: dict
        :return: Pieces of 16-bit mono audio, always with whole samples
        :rtype: Iterator[bytes]
        :raises SpeechStopped: If close() was called before the audio was complete
        :raises SpeechError: If the audio is not complete for another reason
        """
        connection = None
        response = None
        try:
            first_audio_end = time.monotonic() + self._first_audio_limit
            connection = self._connect(first_audio_end)
            response = self._send(connection, body, first_audio_end)
            yield from self._read_pieces(response, first_audio_end)
        except (OSError, http.client.HTTPException) as e:
            if self.closed:  # an error is normal then
                raise SpeechStopped() from None
            raise SpeechError(self._describe_connection_error(e)) from e
        finally:
            if response is not None:
                response.close()
            if connection is not None:
                connection.close()

    def _connect(self, end):
        """Connect before the request is sent, so that there is a socket to shut down while the server is thinking."""
        port = self._url.port or (443 if self._url.scheme == "https" else 80)
        connection = http.client.HTTPConnection(self._url.hostname, port)
        sock = self._open_socket(port, end)
        # From here on the connection closes the socket
        connection.sock = sock
        try:
            if self._url.scheme == "https":
                connection.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self._url.hostname)
            with self._lock:
                self._socket = connection.sock
                if self.closed:  # stopped while connecting
                    raise SpeechStopped()
        except BaseException:
            connection.close()
            raise
        return connection

    def _open_socket(self, port, end):
        """Try every address of the server. Unlike socket.create_connection(), they share one time limit."""
        error = None
        for family, kind, protocol, _, address in socket.getaddrinfo(
            self._url.hostname, port, type=socket.SOCK_STREAM
        ):
            sock = None
            try:
                sock = socket.socket(family, kind, protocol)
                sock.settimeout(self._get_timeout(end))
                sock.connect(address)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                return sock
            except OSError as e:
                error = e
                if sock is not None:
                    sock.close()
        raise error

    def _send(self, connection, body, end):
        """Send the request, and wait for the headers. The server sends them together with the first audio."""
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = "Bearer " + self._api_key

        self._socket.settimeout(self._get_timeout(end))
        try:
            connection.request("POST", self._url.path.rstrip("/") + "/audio/speech", json.dumps(body), headers)
        except ValueError:
            # Leave out the text of this error, because it has the key in it
            raise SpeechError("The key or the address of the speech server has a character that is not allowed") from None
        self._socket.settimeout(self._get_timeout(end))
        response = connection.getresponse()
        try:
            self._check_response(response, body)
        except BaseException:
            response.close()
            raise
        return response

    def _check_response(self, response, body):
        """Refuse an answer that is not audio, or that can break off without anyone noticing."""
        if response.status in (401, 403):
            # The text of the server can have a part of the key in it
            raise SpeechError("The speech server does not accept the key (HTTP {})".format(response.status))
        if response.status != 200:
            raise SpeechError(
                "The speech server gave an error (HTTP {}): {}".format(
                    response.status, self._describe_answer(response, body)
                )
            )

        content_type = (response.getheader("Content-Type") or "").lower()
        if content_type.startswith("text/") or "json" in content_type:
            raise SpeechError("The speech server sent {} instead of audio".format(content_type))

        if not response.chunked and response.length is None:
            raise SpeechError("The speech server does not tell where the audio ends, so a part could be missing")

        try:
            self.sample_rate = int(response.getheader("x-audio-sample-rate"))
        except (TypeError, ValueError):
            raise SpeechError("The speech server does not tell the sample rate in x-audio-sample-rate") from None

    def _read_pieces(self, response, end):
        """Read until the end of the answer."""
        rest = b""
        has_audio = False
        # Python closes the answer, and maybe the socket, right after the last byte of a Content-Length
        while not response.isclosed():
            self._socket.settimeout(self._get_timeout(end))
            # read() would wait until it has READ_SIZE bytes
            data = response.read1(READ_SIZE)
            if not data:
                break
            if self.closed:
                raise SpeechStopped()
            end = time.monotonic() + PIECE_LIMIT

            data = rest + data
            whole = len(data) - len(data) % 2
            piece, rest = data[:whole], data[whole:]
            if piece:
                has_audio = True
                yield piece

        # Python only notices a broken connection by itself if the answer came in chunks
        if response.length:
            raise http.client.IncompleteRead(b"", response.length)
        if not has_audio:
            raise SpeechError("The speech server sent no audio")

    def _get_timeout(self, end):
        """
        Find how long the next wait can take, and remember what to tell if that is not enough.

        :param end: When the limit of the service ends, as a value of time.monotonic()
        :type end: float
        :return: The number of seconds
        :rtype: float
        :raises TimeoutError: If the time has already passed
        """
        if self._deadline is not None and self._deadline < end:
            end = self._deadline
            self._timeout_text = TIME_LIMIT_PASSED
        elif self.sample_rate is None:
            self._timeout_text = "The speech server sent no audio within {} seconds".format(self._first_audio_limit)
        else:
            self._timeout_text = "The speech server stopped sending audio for {} seconds".format(PIECE_LIMIT)

        time_left = end - time.monotonic()
        if time_left <= 0:
            raise TimeoutError()
        return time_left

    def _describe_connection_error(self, error):
        if isinstance(error, TimeoutError):
            return self._timeout_text
        if self.sample_rate is not None:
            return "The connection to the speech server broke before the speech was complete"
        return "No answer from the speech server ({}: {})".format(type(error).__name__, error)

    def _describe_answer(self, response, body):
        """Find the reason in an error of the server, without the key and the texts of the application."""
        text = response.read(READ_SIZE).decode("utf-8", errors="replace")
        try:
            answer = json.loads(text)
            text = str(answer.get("error", answer).get("message", text))
        except (ValueError, AttributeError):
            pass  # not in the format of OpenAI

        if self._api_key:
            text = text.replace(self._api_key, "<key>")
        for field in ("ref_audio", "ref_text", "input"):
            if body.get(field):
                # The text can have the name of a child in it, and this error goes into the log
                text = re.sub(r"(?<!\w){}(?!\w)".format(re.escape(body[field])), "<{}>".format(field), text)
        return " ".join(text.split())[:MAX_ERROR_LENGTH]
