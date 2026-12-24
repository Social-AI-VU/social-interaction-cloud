#!/usr/bin/env python3
"""HTTP bridge so other computers can control Reachy Mini's LED eyes.

Run ON THE ROBOT from inside ~/reachy-eyes:
    source .venv/bin/activate
    python eyes_server.py

Then from any computer on the same network:
    http://<robot-ip>:8100/color?c=RED
    http://<robot-ip>:8100/color?c=BLUE&eye=LEFT&duration=1.5
    http://<robot-ip>:8100/blink        (also /ack, /startle, /off)
    http://<robot-ip>:8100/intensity?v=0.4
    http://<robot-ip>:8100/energy?v=0.6
    http://<robot-ip>:8100/blinking?on=1   (on=0 to stop)
    http://<robot-ip>:8100/status       (never needs the token)

Colors: WHITE, RED, GREEN, BLUE, AMBER, CYAN, MAGENTA
Eyes:   LEFT, RIGHT (leave out for both)

Settings (environment variables, all optional):
    EYES_PORT   port to listen on (default 8100)
    EYES_HOST   address to listen on (default 0.0.0.0 = all interfaces)
    EYES_TOKEN  if set, every command must include it, either as
                ?token=... or as an X-Eyes-Token header

Responses are JSON: 200 ok, 400 bad input, 401 wrong/missing token,
404 unknown command, 503 eyes not connected or busy.

Example systemd unit (/etc/systemd/system/reachy-eyes.service):

    [Unit]
    Description=Reachy Mini LED eyes HTTP server
    After=network-online.target

    [Service]
    User=pollen
    WorkingDirectory=/home/pollen/reachy-eyes
    ExecStart=/home/pollen/reachy-eyes/.venv/bin/python eyes_server.py
    Environment=EYES_TOKEN=change-me
    Restart=always
    RestartSec=5

    [Install]
    WantedBy=multi-user.target
"""
import hmac
import json
import logging
import math
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import serial

PORT = int(os.environ.get("EYES_PORT", "8100"))
HOST = os.environ.get("EYES_HOST", "0.0.0.0")
TOKEN = os.environ.get("EYES_TOKEN") or None

WRITE_TIMEOUT = 1.0   # seconds a single serial write may take
LOCK_TIMEOUT = 2.0    # seconds a request waits for another one to finish
RETRY_DELAY = 5.0     # seconds between reconnect attempts

COLORS = {"WHITE", "RED", "GREEN", "BLUE", "AMBER", "CYAN", "MAGENTA"}
EYES = {"LEFT", "RIGHT"}
EFFECTS = {"blink", "ack", "startle", "off"}

log = logging.getLogger("eyes_server")


# reachy_eyes opens the serial port without a write timeout, so a device that
# stops accepting data blocks a write (and with it the server) forever. Give
# every port opened in this process a write timeout instead.
#
# reachy_eyes also ignores write errors, so the port itself remembers whether a
# write failed; that is how EyesConnection notices that the eyes are gone.
#
# This has to run before reachy_eyes is imported.
class _MonitoredSerial(serial.Serial):
    latest = None  # the port opened most recently, i.e. the one in use

    def __init__(self, *args, **kwargs):
        self.write_error = None
        if kwargs.get("write_timeout") is None:
            kwargs["write_timeout"] = WRITE_TIMEOUT
        super().__init__(*args, **kwargs)
        _MonitoredSerial.latest = self

    def write(self, data):
        try:
            return super().write(data)
        except Exception as e:
            self.write_error = e
            raise

    def problem(self):
        """Return why this port no longer works, or None if it does."""
        if self.write_error is not None:
            return self.write_error
        try:
            self.in_waiting  # fails once the USB device has been unplugged
        except Exception as e:
            return e
        return None


serial.Serial = _MonitoredSerial

import reachy_eyes  # noqa: E402


class BadRequest(Exception):
    pass


class Unavailable(Exception):
    pass


class EyesConnection:
    """Owns the eyes, runs one command at a time and reconnects after errors."""

    def __init__(self):
        self._eyes = None
        self._port = None
        self._lock = threading.Lock()
        self._last_attempt = 0.0

    def connect(self):
        with self._lock:
            self._connect()

    def check(self):
        """Return whether the eyes are connected, reconnecting first if needed."""
        if not self._lock.acquire(timeout=LOCK_TIMEOUT):
            return False
        try:
            return self._ensure_connected()
        finally:
            self._lock.release()

    def run(self, method, *args, **kwargs):
        if not self._lock.acquire(timeout=LOCK_TIMEOUT):
            raise Unavailable("eyes are busy")
        try:
            if not self._ensure_connected():
                raise Unavailable("eyes not connected")
            getattr(self._eyes, method)(*args, **kwargs)
            problem = self._drop_if_broken()
            if problem is not None:
                raise Unavailable("lost connection to the eyes: {}".format(problem))
        finally:
            self._lock.release()

    def shutdown(self):
        if not self._lock.acquire(timeout=LOCK_TIMEOUT):
            return
        try:
            if self._eyes is not None:
                self._drop()
        finally:
            self._lock.release()

    # The methods below expect the caller to hold the lock.

    def _ensure_connected(self):
        self._drop_if_broken()
        if self._eyes is None and time.monotonic() - self._last_attempt >= RETRY_DELAY:
            self._connect()
        return self._eyes is not None

    def _drop_if_broken(self):
        """Drop the connection if its port stopped working; return the reason."""
        if self._eyes is None:
            return None
        problem = self._port.problem()
        if problem is not None:
            log.error("Lost connection to the eyes: %s", problem)
            self._drop()
        return problem

    def _connect(self):
        self._last_attempt = time.monotonic()
        try:
            self._eyes = reachy_eyes.create()
        except Exception as e:
            log.warning("Connecting to the eyes failed: %s", e)
            self._eyes = None
        if self._eyes is None:
            log.warning("Eyes not found - check the USB connection on the robot")
        else:
            self._port = _MonitoredSerial.latest
            log.info("Eyes connected")

    def _drop(self):
        eyes, self._eyes, self._port = self._eyes, None, None
        try:
            eyes.cleanup()  # stops automatic blinking, turns off, closes the port
        except Exception as e:
            log.warning("Closing the eyes failed: %s", e)


eyes = EyesConnection()


def _get(query, key, default=None):
    return query.get(key, [default])[0]


def _float(query, key, low, high):
    raw = _get(query, key)
    if raw is None:
        raise BadRequest("missing parameter '{}'".format(key))
    try:
        value = float(raw)
    except ValueError:
        raise BadRequest("'{}' must be a number".format(key))
    if not math.isfinite(value) or not low <= value <= high:
        raise BadRequest("'{}' must be between {} and {}".format(key, low, high))
    return value


def run_command(path, query):
    if path == "/status":
        return {"ok": True, "connected": eyes.check()}

    if path == "/color":
        color = _get(query, "c", "WHITE").upper()
        if color not in COLORS:
            raise BadRequest("unknown color '{}'".format(color))
        kwargs = {}
        if _get(query, "eye"):
            eye = _get(query, "eye").upper()
            if eye not in EYES:
                raise BadRequest("unknown eye '{}'".format(eye))
            kwargs["eye"] = eye
        if _get(query, "duration"):
            kwargs["duration"] = _float(query, "duration", 0.0, 60.0)
        eyes.run("set_color", color, **kwargs)
    elif path[1:] in EFFECTS:
        eyes.run(path[1:])
    elif path == "/intensity":
        eyes.run("set_intensity", _float(query, "v", 0.0, 1.0))
    elif path == "/energy":
        eyes.run("set_energy", _float(query, "v", 0.0, 1.0))
    elif path == "/blinking":
        on = _get(query, "on", "1").lower()
        if on in ("1", "true", "on"):
            eyes.run("enable_blinking")
        elif on in ("0", "false", "off"):
            eyes.run("disable_blinking")
        else:
            raise BadRequest("'on' must be 1 or 0")
    else:
        return None
    return {"ok": True}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        query = parse_qs(url.query)

        if url.path != "/status" and not self._authorized(query):
            return self._reply(401, {"error": "missing or wrong token"})

        try:
            body = run_command(url.path, query)
            if body is None:
                return self._reply(404, {"error": "unknown command {}".format(url.path)})
            log.debug("%s %s", self.client_address[0], url.path)
            self._reply(200, body)
        except BadRequest as e:
            self._reply(400, {"error": str(e)})
        except Unavailable as e:
            self._reply(503, {"error": str(e)})
        except Exception as e:
            log.exception("Command %s failed", url.path)
            self._reply(500, {"error": str(e)})

    def _authorized(self, query):
        if TOKEN is None:
            return True
        given = self.headers.get("X-Eyes-Token") or _get(query, "token") or ""
        return hmac.compare_digest(given.encode(), TOKEN.encode())

    def _reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format, *args):
        # The default logs every request line, token included. Commands are
        # logged in do_GET instead.
        pass


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    # Not fatal: if the eyes are missing, requests retry the connection, so
    # plugging them in later works without a restart.
    eyes.connect()

    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True

    # systemd stops the service with SIGTERM; turn it into a normal exit so the
    # eyes are switched off below.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    log.info("Reachy eyes server listening on %s:%d%s (Ctrl+C to stop)",
             HOST, PORT, "" if TOKEN else " - no token set, anyone on the network can use it")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        eyes.shutdown()


if __name__ == "__main__":
    main()
