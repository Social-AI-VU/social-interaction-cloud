"""
sic_redis.py

A wrapper around Redis to provide a simpler interface for sending SICMessages, using two different APIs. 
The non-blocking (asynchronous) API is used for messages which are simply broadcasted and do not require a reply.
The blocking (synchronous) API is used for requests, from which a reply is expected when the action is completed.

Example Usage:

Non-blocking (asynchronous)::

    ## DEVICE A
    r.register_message_handler("my_channel", do_something_fn)

    ## DEVICE B
    r.send_message("my_channel", SICMessage("abc"))


Blocking (synchronous)::

    ## DEVICE A
    def do_reply(channel, request):
        return SICMessage()

    r.register_request_handler("my_channel", do_reply)

    ## DEVICE B
    reply = r.request("my_channel", NamedRequest("req_handling"), timeout=5)
    
    # here the reply is received and stored in the variable 'reply'.
"""

import atexit
import errno
import os
import socket
import threading
import time
import sys
import traceback

import redis
import six
import json
from six.moves import queue

from sic_framework.core import utils
from sic_framework.core.message_python2 import SICFailureMessage, SICMessage, SICRequest
from sic_framework.core.utils import is_sic_instance

class CallbackThread:
    """
    A thread that is used to listen to a channel and call a function when a message is received.

    :param function: The function to call when a message is received.
    :type function: function
    :param pubsub: The pubsub object to listen to.
    :type pubsub: redis.pubsub.PubSub
    :param thread: The thread itself
    :type thread: threading.Thread
    """

    def __init__(self, function, pubsub, thread):
        self.function = function
        self.pubsub = pubsub
        self.thread = thread

    def join(self, timeout=5):
        """
        Join the thread.
        """
        self.thread.join(timeout=timeout)

    def stop(self, timeout):
        """
        Ask the thread to stop, and wait a limited time for its end. It first finishes the message that it handles.

        :param timeout: The most seconds to wait.
        :type timeout: float
        """
        try:
            # New versions of redis-py wait here, and without a timeout they never give up
            self.thread.stop(timeout=timeout)
        except TypeError:
            # Older versions have no timeout and do not wait
            self.thread.stop()
            self.join(timeout=timeout)

    def is_alive(self):
        """
        Check if the underlying thread is still alive.
        
        :return: True if the thread is still alive, False otherwise
        :rtype: bool
        """
        return self.thread.is_alive()

    @property
    def name(self):
        return self.thread.name

    @name.setter
    def name(self, value):
        self.thread.name = value

# keep track of all redis instances, so we can close them on exit
_sic_redis_instances = []

# The settings of a Redis server that was started with conf/redis/redis.conf
DEFAULT_PORT = 6379
DEFAULT_PASSWORD = "changemeplease"

# A camera can send 30 unreadable messages per second, so a listener reports them at most once in this many seconds
UNREADABLE_MESSAGE_LOG_INTERVAL = 10


def get_redis_db_ip_password():
    """
    Get the Redis database IP and password from environment variables. If not set, use default values.

    :return: The Redis database IP and password.
    :rtype: tuple[str, str]
    """
    host = os.getenv("DB_IP", "127.0.0.1")
    password = os.getenv("DB_PASS", DEFAULT_PASSWORD)
    return host, password


def get_redis_settings():
    """
    Get the settings of the Redis server from environment variables. If not set, use default values.

    :return: The host, port and password.
    :rtype: tuple[str, int, str]
    """
    host, password = get_redis_db_ip_password()
    return host, int(os.getenv("DB_PORT", str(DEFAULT_PORT))), password


def is_this_computer(host):
    """
    :param host: The host of a Redis server
    :type host: str
    :return: True if the host is an address that only works on this computer itself
    :rtype: bool
    """
    return host == "localhost" or host.startswith("127.")


class SICRedisConnectionError(redis.exceptions.ConnectionError):
    """
    SIC cannot connect to Redis. The message says at which address, the likely cause and what to do.

    It never contains the password.
    """


_NO_ANSWER = "There is no answer. Check DB_IP and DB_PORT, the network and the firewall."

_NOT_RUNNING = (
    "Redis is not running at this address. Start it with: redis-server conf/redis/redis.conf. "
    "If Redis runs somewhere else, check DB_IP and DB_PORT."
)

_ONLY_THIS_COMPUTER = (
    "Redis only accepts connections from this computer, so the robot cannot use it. Stop Redis and start it with: "
    "redis-server conf/redis/redis.conf --bind 0.0.0.0. For Redis in Docker, use: run-redis --expose-to-network. "
    "Choose your own password first, because then everyone on your network can reach Redis."
)


def _connection_error(host, port, explanation, cause):
    """
    Create the error for a first connection that failed.

    :param host: The host of the Redis server
    :type host: str
    :param port: The port of the Redis server
    :type port: int
    :param explanation: The likely cause and what to do about it
    :type explanation: str
    :param cause: The original error
    :type cause: Exception
    :return: The error to raise
    :rtype: SICRedisConnectionError
    """
    return SICRedisConnectionError(
        "Cannot connect to Redis at {}:{}. {} (Original error: {})".format(host, port, explanation, cause)
    )


def _check_address(host, port, timeout=5.0, refused=_NOT_RUNNING):
    """
    Check that something accepts connections at an address.

    The errors of a plain socket are the same for every version of redis-py, and tell the causes apart.

    :param host: The host of the Redis server
    :type host: str
    :param port: The port of the Redis server
    :type port: int
    :param timeout: Seconds to wait for an answer
    :type timeout: float
    :param refused: The explanation when nothing listens at the address
    :type refused: str
    :return: None if the address accepts connections, otherwise the error to raise
    :rtype: SICRedisConnectionError
    """
    try:
        socket.create_connection((host, port), timeout=timeout).close()
    except socket.gaierror as e:
        return _connection_error(host, port, "This host name is unknown. Check DB_IP.", e)
    except (socket.error, socket.timeout) as e:
        if e.errno == errno.ECONNREFUSED:
            return _connection_error(host, port, refused, e)
        return _connection_error(host, port, _NO_ANSWER, e)
    return None


def check_network_address(host, port):
    """
    Check that Redis on this computer also listens on the address that a robot uses.

    This does not find a firewall that blocks the robot, because the check comes from this computer itself.

    :param host: The address of this computer in the network
    :type host: str
    :param port: The port of the Redis server
    :type port: int
    :raises SICRedisConnectionError: If nothing listens there. The message says how to start Redis for a robot.
    """
    error = _check_address(host, port, refused=_ONLY_THIS_COMPUTER)
    if error is not None:
        raise error


def _is_password_error(error):
    """
    :param error: The error of redis-py
    :type error: Exception
    :return: True if Redis wants another password, or a password at all
    :rtype: bool
    """
    # Depending on the version of redis-py, these are errors of another type
    return isinstance(error, redis.exceptions.AuthenticationError) or str(error).startswith(("NOAUTH", "WRONGPASS"))


def _single_attempt():
    """
    Get the options of redis-py to try once, because it retries for a long time by default.

    :return: Keyword arguments for redis.Redis
    :rtype: dict
    """
    try:
        from redis.backoff import NoBackoff
        from redis.retry import Retry
    except ImportError:
        # Old versions, such as the one on Pepper, do not retry
        return {}
    return {"retry": Retry(NoBackoff(), 0)}


def connect_to_redis(host, port, password):
    """
    Connect to Redis. Tries each way to connect once, so that a mistake in the settings is reported quickly.

    A connection that is lost later is tried again, as redis-py does by default.

    :param host: The host of the Redis server
    :type host: str
    :param port: The port of the Redis server
    :type port: int
    :param password: The password of the Redis server
    :type password: str
    :return: The connected client
    :rtype: redis.Redis
    :raises SICRedisConnectionError: If the connection fails
    """
    # The errors are returned and raised here, so that the traceback does not show the attempts before it
    client, error = _try_to_connect(host, port, password)
    if error is not None:
        raise error
    return client


def _try_to_connect(host, port, password):
    """
    Do the work of connect_to_redis().

    :return: The client and None, or None and the error
    :rtype: tuple[redis.Redis, SICRedisConnectionError]
    """
    error = _check_address(host, port)
    if error is not None:
        return None, error

    def attempt(**options):
        options.update(
            host=host,
            port=port,
            socket_timeout=3.0,  # tolerate brief Redis load from high-rate sensors (e.g. NAO mic)
            socket_connect_timeout=5.0,
        )
        test_options = dict(options, **_single_attempt())
        test_client = redis.Redis(**test_options)
        try:
            test_client.ping()
        except (redis.exceptions.RedisError, socket.error, ValueError) as e:
            return None, e
        finally:
            test_client.connection_pool.disconnect()
        # Retry on timeout errors, now that we know that Redis works
        return redis.Redis(retry_on_timeout=True, **options), None

    # First without TLS, because that facilitates simple use of redis-cli
    client, cause = attempt(password=password, ssl=False)
    if client is not None:
        return client, None

    if _is_password_error(cause):
        # Some versions of Redis refuse a password when they do not need one
        client, _ = attempt(ssl=False)
        if client is not None:
            sys.stderr.write("Redis is running without a password, connected without it\n")
            return client, None
        return None, _connection_error(
            host, port, "The password in DB_PASS is not the password of this Redis server.", cause
        )

    if isinstance(cause, (redis.exceptions.TimeoutError, socket.timeout)):
        return None, _connection_error(host, port, _NO_ANSWER, cause)

    if isinstance(cause, redis.exceptions.BusyLoadingError):
        return None, _connection_error(host, port, "Redis is still starting. Try again in a moment.", cause)

    if isinstance(cause, redis.exceptions.ResponseError):
        # This is Redis, but it refuses us. For example in protected mode, or without the needed permission.
        return None, _connection_error(host, port, "Redis refuses the connection.", cause)

    # Something accepts the connection, but it does not speak plain Redis
    ssl_ca_certs = os.path.join(os.path.dirname(__file__), "cert.pem")
    client, tls_cause = attempt(password=password, ssl=True, ssl_ca_certs=ssl_ca_certs)
    if client is not None:
        return client, None
    if _is_password_error(tls_cause):
        return None, _connection_error(
            host, port, "The password in DB_PASS is not the password of this Redis server.", tls_cause
        )
    return None, _connection_error(
        host,
        port,
        "The server closes the connection. If Redis runs in Docker, it can still be starting, or it only listens "
        "inside its container. In that case, start it with --bind 0.0.0.0. If Redis uses TLS, SIC cannot use its "
        "certificate ({}).".format(tls_cause),
        cause,
    )


class SICRedisConnection:
    """
    A custom version of Redis that provides a clear blocking and non-blocking API.

    :param parent_name: The name of the module that uses this Redis connection, for easier debugging.
    :type parent_name: str
    """

    def __init__(self):

        self.stopping = False
        self._running_callbacks = []

        # Multi-user shared Redis: component_channel -> JSON(client_id, endpoint, input_channel).
        # See docs: architecture/redis_registries.rst
        self.data_stream_map = "cache:data_streams"

        # Multi-user shared Redis: device_id (e.g. IP) -> client_id. See architecture/redis_registries.rst
        self.reservation_map = "cache:reservations"

        host, port, password = get_redis_settings()
        self._redis = connect_to_redis(host, port, password)

        # To be set by any component that requires exceptions in the callback threads to be logged to somewhere
        self.parent_logger = None

        _sic_redis_instances.append(self)

    @staticmethod
    def parse_pubsub_message(pubsub_msg):
        """
        Convert a Redis pub/sub message to a SICMessage (sub)class.

        :param pubsub_msg: The Redis pubsub message to convert.
        :type pubsub_msg: dict
        :return: The SICMessage (sub)class.
        :rtype: SICMessage
        """
        type_, channel, data = (
            pubsub_msg["type"],
            pubsub_msg["channel"],
            pubsub_msg["data"],
        )

        if type_ == "message":
            message = SICMessage.deserialize(data)
            return message

        return None

    def register_message_handler(self, channels, callback, name="", ignore_requests=True, logger=None):
        """
        Subscribe a callback function to one or more channels, start a thread to monitor for new messages.
        
        By default, ignores SICRequests. Registering request handlers calls this function but sets ignore_requests to False.

        A message that cannot be read is logged and skipped. The handler then continues with the next message.

        :param callback: a function expecting a SICMessage and a channel argument to process the messages received on `channel`
        :type callback: function
        :param channels: channel or channels to listen to.
        :type channels: str or list[str]
        :param ignore_requests: Flag to control whether the message handler should also trigger the callback if the
                                message is a SICRequest
        :type ignore_requests: bool
        :param logger: logs the messages that cannot be read. By default the parent_logger of this connection, or
                       stderr if there is none.
        :type logger: logging.Logger
        :return: The CallbackThread object containing the the thread that is listening to the channel.
        """

        # convert single channel case to list of channels case
        channels = utils.str_if_bytes(channels)
        if isinstance(channels, six.string_types):
            channels = [channels]

        assert len(channels), "Must provide at least one channel"

        # ignore subscribers messages as to not trigger the callback with useless information
        pubsub = self._redis.pubsub(ignore_subscribe_messages=True)

        # when this listener last reported an unreadable message, and how many it skipped since then
        unreadable = {"reported_at": None, "skipped": 0}

        # unpack pubsub message to SICMessage
        def wrapped_callback(pubsub_msg):
            try:
                sic_message = self.parse_pubsub_message(pubsub_msg)
            except Exception as e:
                # An exception that leaves this function ends the thread, and then no message is received anymore.
                self._report_unreadable_message(pubsub_msg["channel"], e, logger or self.parent_logger, unreadable)
                return

            try:
                if ignore_requests and is_sic_instance(sic_message, SICRequest):
                    return

                return callback(sic_message)
            except Exception as e:
                # Errors in a remote thread fail silently, so explicitly catch anything and log to the user.
                if self.parent_logger:
                    self.parent_logger.exception(e)
                raise e

        channels = [utils.str_if_bytes(c) for c in channels]

        pubsub.subscribe(**{c: wrapped_callback for c in channels})

        def exception_handler(e, pubsub, thread):
            # Ignore the exception if the main program is already stopping (which trigger ValueErrors)
            if not self.stopping:
                raise e

        # sleep_time is how often the thread checks if the connection is still alive (and checks the stop condition),
        # if it is 0.0 it can never time out. It can receive messages much faster, so lets be nice to the CPU with 0.1.
        if six.PY3:
            thread = pubsub.run_in_thread(
                sleep_time=0.1, daemon=True, exception_handler=exception_handler
            )
        else:
            # python2 does not support the exception_handler parameter, but it's not as important to provide a clean exit on the robots
            thread = pubsub.run_in_thread(sleep_time=0.1, daemon=True)

        thread.name = name

        c = CallbackThread(callback, pubsub=pubsub, thread=thread)
        self._running_callbacks.append(c)

        return c

    def _report_unreadable_message(self, channel, error, logger, unreadable):
        """
        Report a message that was skipped because it cannot be read, but not too often.

        :param channel: The channel of the message
        :type channel: str or bytes
        :param error: Why the message cannot be read
        :type error: Exception
        :param logger: The logger to use, or None for stderr
        :type logger: logging.Logger
        :param unreadable: What the listener reported before. This function updates it.
        :type unreadable: dict
        """
        if self.stopping:
            return

        now = time.time()
        reported_at = unreadable["reported_at"]
        # abs() because the clock of a robot can be set back
        if reported_at is not None and abs(now - reported_at) < UNREADABLE_MESSAGE_LOG_INTERVAL:
            unreadable["skipped"] += 1
            return

        text = (
            "Skipped a message on channel {} because it cannot be read. The sender may use another version of SIC, "
            "or this program must import the class of the message. Original error: {}".format(
                utils.str_if_bytes(channel), "".join(traceback.format_exception_only(type(error), error)).strip()
            )
        )
        if unreadable["skipped"]:
            text += " ({} more were skipped since the last report)".format(unreadable["skipped"])
        unreadable["reported_at"] = now
        unreadable["skipped"] = 0

        if logger:
            logger.error(text)
        else:
            sys.stderr.write(text + "\n")

    def unregister_callback(self, callback_thread, drain_timeout=0):
        """
        Unhook a callback by unsubscribing from Redis and stopping the thread.

        By default, messages that the callback did not handle yet are dropped.

        :param callback_thread: The CallbackThread to unregister.
        :type callback_thread: CallbackThread
        :param drain_timeout: The most seconds to wait until the callback has handled all messages that were sent before
                              this call.
        :type drain_timeout: float
        """
        if callback_thread is None:
            return
            
        try:
            # Only try to stop the thread if it's still alive
            # (Calling stop() on an already-stopped thread can hang)
            if callback_thread.thread.is_alive():
                # Unsubscribe first to wake up the thread
                callback_thread.pubsub.unsubscribe()

                # Redis confirms this after all earlier messages, so the thread reads the confirmation last
                stop_timeout = 1.0
                if drain_timeout and not self._wait_until_unsubscribed(callback_thread, drain_timeout):
                    stop_timeout = 0.2  # we already waited long enough

                # Stop the thread, with a timeout to prevent indefinite blocking
                callback_thread.stop(timeout=stop_timeout)
                
                # Check if thread is still alive
                if callback_thread.is_alive():
                    # Log warning but continue - don't block shutdown
                    import sys
                    sys.stderr.write("WARNING: Callback thread {} did not stop within timeout\n".format(callback_thread.name))
                    sys.stderr.flush()
            
            # Remove from running callbacks
            if callback_thread in self._running_callbacks:
                self._running_callbacks.remove(callback_thread)
                
        except Exception as e:
            raise e

    @staticmethod
    def _wait_until_unsubscribed(callback_thread, timeout):
        """
        Wait until a listener has read the confirmation of Redis that it is unsubscribed.

        :param callback_thread: The listener, that already asked Redis to unsubscribe
        :type callback_thread: CallbackThread
        :param timeout: The most seconds to wait
        :type timeout: float
        :return: False if it took too long
        :rtype: bool
        """
        start = time.time()
        while callback_thread.pubsub.subscribed and callback_thread.is_alive():
            # abs() because the clock of a robot can be set back
            if abs(time.time() - start) >= timeout:
                return False
            time.sleep(0.01)
        return True

    def send_message(self, channel, message):
        """
        Send a SICMessage on the provided channel to any subscribers.

        :param channel: The Redis pubsub channel to communicate on.
        :type channel: str
        :param message: The message to send.
        :type message: SICMessage
        :return: The number of subscribers that received the message.
        :rtype: int
        """
        if self.stopping:
            return 0 # silently ignore messages if the application is stopping
        
        assert isinstance(
            message, SICMessage
        ), "Message must inherit from SICMessage (got {})".format(type(message))

        try:
            # Let's check if we should serialize; we don't if the message is from EISComponent and needs to be sent to an
            # agent alien to SIC (who presumably does not understand Pickle objects)...
            if message.get_previous_component_name() == "EISComponent":
                return self._redis.publish(channel, message.text)
            else:
                return self._redis.publish(channel, message.serialize())
        except redis.exceptions.TimeoutError as e:
            # Log timeout but don't crash the audio stream
            if self.parent_logger:
                self.parent_logger.warning("Redis publish timeout for channel {channel}: {e}".format(channel=channel, e=e))
            return 0
        except Exception as e:
            # Log other errors but don't crash the audio stream
            if self.parent_logger:
                self.parent_logger.error("Redis publish error for channel {channel}: {e}".format(channel=channel, e=e))
            return 0

    def request(self, channel, request, timeout=5, block=True):
        """
        Send a request, and wait for the reply on the same channel. If the reply takes longer than
        `timeout` seconds to arrive, a TimeoutError is raised. If block is set to false, the reply is
        ignored and the function returns immediately.

        :param channel: The Redis pubsub channel to communicate on.
        :type channel: str
        :param request: The SICRequest
        :type request: SICRequest
        :param timeout: Timeout in seconds in case the reply takes too long.
        :type timeout: float
        :param block: If false, immediately returns None after sending the request.
        :type block: bool
        :return: the SICMessage reply
        """

        if request._request_id is None:
            raise ValueError(
                "Invalid request id for request {}".format(request.get_message_name())
            )

        # Set up a callback to listen to the same channel, where we expect the reply.
        # Once we have the reply the queue passes the data back to this thread and the
        # event signals we have received the reply. Subscribe first, as to not miss it
        # if the reply is faster than our subscription.
        done = threading.Event()
        q = queue.Queue(1)

        def await_reply(reply):
            # If not our own request but is a SICMessage with the right id, then it is the reply
            # we are waiting for
            if (
                not is_sic_instance(reply, SICRequest)
                and reply._request_id == request._request_id
            ):
                q.put(reply)
                done.set()

        if block:
            callback_thread = self.register_message_handler(channel, await_reply, name="SICRedisConnection_request_await_reply")

        try:
            self.send_message(channel, request)

            if not block:
                return None

            done.wait(timeout)

            if not done.is_set():
                raise TimeoutError(
                    "Waiting for reply to {} timed out. If the other side could not read the request, its log says why.".format(
                        request.get_message_name()
                    )
                )

            return q.get()
        finally:
            # Release the temporary listener on success, timeout, or an error
            # while sending/waiting. Non-blocking calls do not own a listener.
            if block:
                self.unregister_callback(callback_thread)

    def register_request_handler(self, channel, callback, name="", logger=None):
        """
        Register a function to listen to SICRequest's (and ignore SICMessages). Handler must return a SICMessage as a reply.
        Will block receiving new messages until the callback is finished.

        If the callback raises an exception, the error is logged and the reply is a SICFailureMessage with the type
        and text of the error. The handler then continues with the next request.

        :param channel: The Redis pubsub channel to communicate on.
        :type channel: str
        :param callback: function to run upon receiving a SICRequest. Must return a SICMessage reply
        :type callback: function
        :param logger: logs the errors of the callback and requests that cannot be read. By default the parent_logger of this connection. A component
                       gives its own, because only that one reaches the application that uses the component.
        :type logger: logging.Logger
        """

        def wrapped_callback(request):
            if is_sic_instance(request, SICRequest):
                try:
                    reply = callback(request)
                    # None means "no reply" (e.g. another manager will handle it when multiple managers share a channel).
                    if reply is None:
                        return
                    assert not is_sic_instance(reply, SICRequest) and is_sic_instance(
                        reply, SICMessage
                    ), (
                        "Request handler callback must return a SICMessage but not SICRequest, "
                        "received: {}".format(type(reply))
                    )
                except Exception as e:
                    # An exception that leaves this function ends the thread, and then no request is answered anymore.
                    error_logger = logger or self.parent_logger
                    if error_logger:
                        error_logger.exception(e)
                    # Unlike str(e), this also works in Python 2 when the text has special characters
                    reply = SICFailureMessage("".join(traceback.format_exception_only(type(e), e)).strip())
                self._reply(channel, request, reply)

        return self.register_message_handler(
            channel, wrapped_callback, name=name, ignore_requests=False, logger=logger
        )

    def time(self):
        """
        Get the current time from the Redis server.

        :return: The current time in seconds since the Unix epoch.
        :rtype: tuple[int, int]
        """
        return self._redis.time()

    def close(self):
        """
        Cleanup function to stop listening to all callback channels and disconnect Redis.
        """
        # prevent closing the Redis connection if already stopping
        if self.stopping:
            return
        self.stopping = True
        for c in self._running_callbacks:
            try:
                if c.thread.is_alive():
                    # print("REDIS SHUTDOWN: Unsubscribing callback thread {}".format(c.name))
                    c.pubsub.unsubscribe()
                    c.stop(timeout=0.2)
            except Exception as e:
                sys.stderr.write("REDIS SHUTDOWN: Error stopping callback thread {}: {}\n".format(c.name, e))
                sys.stderr.flush()
        # print("REDIS SHUTDOWN: Closing Redis connection")
        self._redis.close()

    def _reply(self, channel, request, reply):
        """
        Send a reply to a specific request. This is done by sending a SICMessage to the same channel, where
        the requesting thread/client is waiting for the reply.

        Called by request handlers.

        :param channel: The Redis pubsub channel to communicate on.
        :type channel: str
        :param request: The SICRequest
        :type request: SICRequest
        :param reply: The SICMessage reply to send back to the requesting client.
        :type reply: SICMessage
        """
        # auto-reply to the request if the request id is not set. Used for example when a service manager
        # does not want to reply to a request, so a reply is returned but its not a reply to the request
        if reply._request_id is None:
            reply._request_id = request._request_id
        self.send_message(channel, reply)

    def __del__(self):
        """
        Cleanup function to stop listening to all callback channels and disconnect Redis.
        """
        # we can no longer unregister_message_handler as python is shutting down, but we can still stop
        # any remaining threads.
        for c in self._running_callbacks:
            c.stop(timeout=0.2)

    @staticmethod
    def parse_pubsub_message(pubsub_msg):
        """
        Convert a redis pub/sub message to a SICMessage (sub)class.
        :param pubsub_msg:
        :return:
        """
        type_, channel, data = (
            pubsub_msg["type"],
            pubsub_msg["channel"],
            pubsub_msg["data"],
        )

        if type_ == "message":
            message = SICMessage.deserialize(data)
            return message

        return None
    
    def get_data_stream_map(self):
        """
        Get the data stream map from redis.

        Returns a dictionary of data stream id to data stream information.
        """
        return self._redis.hgetall(self.data_stream_map)
    
    def get_reservation_map(self):
        """
        Get the reservation map from redis.

        Returns a dictionary of component id to client id.
        """
        return self._redis.hgetall(self.reservation_map)
    
    def get_data_stream(self, data_stream_id):
        """
        Get a specific data stream from redis.

        Returns the data stream as a dictionary.
        """
        # Since the data stream is stored as a string in redis, we need to convert it back to a dictionary
        raw_data_stream = self._redis.hget(self.data_stream_map, key=data_stream_id)
        return json.loads(raw_data_stream)
    
    def get_reservation(self, device_id):
        """
        Get a specific reservation from redis.

        Returns the client id that has reserved the device, or None if nobody has.
        """
        client_id = self._redis.hget(self.reservation_map, key=device_id)
        # str_if_bytes would turn None into the text "None", which looks like a client
        return None if client_id is None else utils.str_if_bytes(client_id)
    
    def set_data_stream(self, data_stream_id, data_stream_info):
        """
        Add a data stream in redis.

        :param data_stream_id: The id of the data stream
        :param data_stream_info: A dictionary containing the component id, input channel, and the client id its associated with
        """
        # Redis hashes are flat (only key-value pairs), so we need to convert the data stream to a string
        data_stream_info = {
            data_stream_id: json.dumps(data_stream_info)
        }
        return self._redis.hset(self.data_stream_map, mapping=data_stream_info)
    
    def unset_data_stream(self, data_stream_id):
        """
        Remove a data stream in redis.

        :param data_stream_id: The id of the data stream
        """
        return self._redis.hdel(self.data_stream_map, data_stream_id)
    
    def set_reservation(self, device_id, client_id):
        """
        Add a reservation for a component in redis.

        :param device_id: The id of the device
        :param client_id: The id of the client reserving the component
        :return: The number of keys set
        """
        reservation = {
            device_id: client_id
        }
        return self._redis.hset(self.reservation_map, mapping=reservation)

        
    def unset_reservation(self, device_id):
        """
        Remove a reservation for a device in redis.
        """
        return self._redis.hdel(self.reservation_map, device_id)
    
    def remove_client(self, client_id):
        """
        Remove a client's reservations and data streams from redis.

        Used if a client disconnects from the SIC server and their reservations and data streams are not removed properly.

        :param client_id: The id of the client
        """
        # delete all the reservations for the client
        reservations = self.get_reservation_map()
        for cur_device_id, cur_client_id in reservations.items():
            cur_device_id = utils.str_if_bytes(cur_device_id)
            cur_client_id = utils.str_if_bytes(cur_client_id)
            if cur_client_id == client_id:
                self.unset_reservation(cur_device_id)
        
        # delete all the data streams for the client
        data_streams = self.get_data_stream_map()
        for data_stream_id in data_streams.keys():
            data_stream_info = self.get_data_stream(data_stream_id)
            if data_stream_info["client_id"] == client_id:
                self.unset_data_stream(data_stream_id)
        
        return True
    
    def ping_client(self, client_id):
        """
        Ping a client to see if they are still connected.

        :param client_id: The id of the client
        :return: True if the client is connected, False otherwise
        """
        # every connected client listens to its own logging channel
        logging_channel = "sic:logging:{}".format(client_id)
        # get list of all clients connected to the SIC server
        all_channels = self._redis.execute_command("PUBSUB", "CHANNELS")

        for channel in all_channels:
            # compare the whole name, because 192.168.0.1 is also a part of 192.168.0.10
            if utils.str_if_bytes(channel) == logging_channel:
                return True
        return False

if __name__ == "__main__":
    pass
