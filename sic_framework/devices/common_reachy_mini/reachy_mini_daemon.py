"""Wait for the Reachy Mini daemon. Uses only the standard library, so that it can be tested without the Reachy SDK."""
import json
import time
import urllib.request

DAEMON_PORT = 8000
STATUS_URL = "http://127.0.0.1:{}/api/daemon/status".format(DAEMON_PORT)

# The daemon runs on this computer, so never use the proxy of the system
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get_daemon_status(url=STATUS_URL):
    """
    Ask the daemon for its status.

    :param url: Address of the status of the daemon.
    :type url: str
    :return: The status, or an empty dictionary if the daemon does not answer yet.
    :rtype: dict
    """
    try:
        with _opener.open(url, timeout=2) as response:
            status = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError):
        return {}
    return status if isinstance(status, dict) else {}


def wait_for_daemon(process, timeout, logger, url=STATUS_URL, interval=0.5, log_interval=10):
    """
    Wait until the daemon is ready for connections.

    :param process: The process of the daemon.
    :type process: subprocess.Popen
    :param timeout: Maximum time to wait in seconds.
    :type timeout: float
    :param logger: Logger for the progress.
    :param url: Address of the status of the daemon.
    :type url: str
    :param interval: Seconds between two checks.
    :type interval: float
    :param log_interval: Seconds between two log messages.
    :type log_interval: float
    :raises ConnectionError: If the daemon reports an error, stops by itself or is not ready in time. The message says
        what the user can do.
    """
    begin = time.monotonic()
    next_log = log_interval
    logger.info("Waiting for the Reachy Mini daemon. This can take more than a minute.")
    while True:
        # Read this before the status, so that a daemon that just stopped gets one last check
        exit_code = process.poll()
        status = get_daemon_status(url)
        if status.get("state") == "running":
            return
        if status.get("state") == "error":
            raise ConnectionError(
                "The Reachy Mini daemon could not start: {} Check that the robot is on and that its USB cable is "
                "connected.".format(status.get("error") or "it gave no reason.")
            )
        if exit_code is not None:
            raise ConnectionError(
                "The Reachy Mini daemon stopped by itself with exit code {}. Check that no other program uses port {}, "
                "such as the Reachy Mini app or another daemon. Run reachy-mini-daemon in a terminal to see its "
                "output.".format(exit_code, DAEMON_PORT)
            )
        waited = time.monotonic() - begin
        if waited >= timeout:
            raise ConnectionError(
                "The Reachy Mini daemon was not ready after {:.0f} seconds. Try again, because the first start is the "
                "slowest. To wait longer, set ReachyMiniDevice.DAEMON_START_TIMEOUT. Run reachy-mini-daemon in a "
                "terminal to see its output.".format(waited)
            )
        if waited >= next_log:
            logger.info("Still waiting for the Reachy Mini daemon ({:.0f} of at most {} seconds)".format(waited, timeout))
            next_log += log_interval
        time.sleep(interval)
