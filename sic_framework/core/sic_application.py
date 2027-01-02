"""
SIC application runtime: process-wide lifecycle and infrastructure.

Provides a singleton for:
- Centralized logging setup and configuration
- Shared Redis connection management
- Graceful shutdown (signal and atexit) with device and connector cleanup
- Registration of connectors/devices and an app-wide shutdown event
"""

from sic_framework.core import utils
from sic_framework.core import sic_logging
import signal, sys, atexit, threading
import tempfile
import os
import weakref
import time
import inspect

try:
    import queue  # Python 3
except ImportError:  # pragma: no cover
    import Queue as queue  # Python 2
from sic_framework.core.sic_redis import DEFAULT_PASSWORD, SICRedisConnection, get_redis_settings, is_this_computer

if sys.version_info[0] >= 3:
    from sic_framework.core import sic_compose
else:

    class _ComposeStub(object):
        """Docker compose helpers are Python 3+ only (not used on NAO/robot runtimes)."""

        @staticmethod
        def resolve_compose_path(path, caller_file=None):
            raise RuntimeError(
                "services_compose requires Python 3 (not available on this device)."
            )

        @staticmethod
        def compose_project_name(compose_path, override=None):
            return ""

        @staticmethod
        def start(*args, **kwargs):
            pass

        @staticmethod
        def start_service_monitor(*args, **kwargs):
            return None

        @staticmethod
        def stop_running():
            pass

    sic_compose = _ComposeStub()

class SICApplication(object):
    """
    Process-wide SIC app infrastructure.

    All instances in a process share one state, also instances of subclasses. A device or connector that
    calls ``SICApplication()`` therefore registers with the running app, such as a ``NaoMotionDemo``.

    Responsibilities:
    - Expose a shared Redis connection, made at first use, and app logger
    - Register and gracefully stop connectors on exit
    - Provide an application shutdown event for main loops
    - Auto-register a SIGINT/SIGTERM/atexit handler on first creation
    """

    _shared_state = {}

    # Two threads must not both connect. Reentrant, because a signal handler can interrupt the thread that connects.
    _redis_lock = threading.RLock()

    def __new__(cls, *args, **kwargs):
        """
        Create an instance that uses the shared state.

        Do not return an existing subclass instance here. Python would then run the ``__init__`` of that
        subclass again, which usually creates the devices that called ``SICApplication()`` in the first place.
        """
        instance = super(SICApplication, cls).__new__(cls)
        instance.__dict__ = SICApplication._shared_state
        return instance

    def __init__(self, services_compose=None):
        """
        Initialize runtime state and register exit handler once.

        This does not connect to Redis yet. The first device, connector or other call of
        :meth:`get_redis_instance` does, so that :meth:`load_env` can set the address and password.

        :param services_compose: Optional path to a docker-compose.yml (relative to the
            caller's source file). When set, the stack is started before Redis connects
            and stopped during cleanup.
        """
        # Only initialize the shared state once
        if getattr(self, "_initialized", False):
            if services_compose and not self._services_compose_path:
                frame = inspect.currentframe()
                try:
                    caller = frame.f_back
                    caller_file = caller.f_globals.get("__file__") if caller else None
                finally:
                    del frame
                self._start_services_compose(services_compose, caller_file)
            return

        # Runtime state
        self._redis = None
        self._redis_settings = None
        self._warned_about_default_password = False
        self._exit_code = 0
        self._cleanup_in_progress = False
        # All connectors, also those that were replaced by a newer one, as long as the program has them
        self._active_connectors = weakref.WeakSet()
        # The newest connector of each component channel. These are normal references, so that we can also stop a
        # component when the program no longer has its connector, such as a local variable of main()
        self._connectors_to_stop = {}
        self._active_devices = weakref.WeakSet()
        self._shutdown_handler_registered = False
        self._atexit_registered = False
        self._services_compose_path = None
        self._services_compose_project = None
        self._services_compose_started = False
        self._services_compose_monitor = None

        self.client_ip = utils.get_ip_adress()

        if services_compose:
            frame = inspect.currentframe()
            try:
                caller = frame.f_back
                caller_file = caller.f_globals.get("__file__") if caller else None
            finally:
                del frame
            self._start_services_compose(services_compose, caller_file)

        self.shutdown_event = threading.Event()

        # Background exception handling
        self._background_exception_queue = queue.Queue()
        self._background_exception_event = threading.Event()

        # Initialize logger (will be available immediately). It shows messages directly until we connect to Redis.
        self.logger = sic_logging.get_sic_logger("SICApplication", client_id=self.client_ip)

        # Automatically register exit handler once per process
        self.register_exit_handler()

        self._initialized = True

    def _start_services_compose(self, services_compose, caller_file):
        """Resolve, start, and monitor the demo docker-compose stack."""
        if sys.version_info[0] < 3:
            raise RuntimeError(
                "services_compose requires Python 3 (not available on this device)."
            )
        compose_path = sic_compose.resolve_compose_path(
            services_compose, caller_file=caller_file
        )
        self._services_compose_path = compose_path
        self._services_compose_project = sic_compose.compose_project_name(compose_path)
        sic_compose.start(
            compose_path, self.client_ip, project_name=self._services_compose_project
        )
        self._services_compose_started = True

        # The stack has its own Redis password in the compose file. Keep the current settings, so that a .env file
        # with other ones, which is loaded later, does not make the application miss its own stack.
        host, port, password = get_redis_settings()
        os.environ.setdefault("DB_IP", host)
        os.environ.setdefault("DB_PORT", str(port))
        os.environ.setdefault("DB_PASS", password)

        self._services_compose_monitor = sic_compose.start_service_monitor(
            compose_path,
            self._services_compose_project,
            self.client_ip,
            self.report_background_exception,
        )

    def _stop_services_compose(self, log_shutdown=True):
        """Tear down the docker-compose stack (after connectors and Redis are closed)."""
        sic_compose.stop_running()
        self._services_compose_path = None
        self._services_compose_started = False

    # ------------ Public API (instance methods) ------------
    def register_connector(self, connector):
        """
        Track a connector for cleanup during shutdown.

        The application keeps the connector until its component is stopped, also if the program no longer uses it. A
        newer connector with the same component channel takes its place, because its component did that too.

        :param connector: The connector, of which the component has started.
        :type connector: SICConnector
        """
        # don't register connectors if cleanup is in progress (maybe there was an error during startup)
        if self._cleanup_in_progress:
            return
        self._active_connectors.add(connector)
        # Let go of the connectors that the program stopped itself
        for channel, other in list(self._connectors_to_stop.items()):
            if getattr(other, "_stopped", False):
                self._connectors_to_stop.pop(channel, None)
        self._connectors_to_stop[connector.component_channel] = connector
        # A component in this process can also import such a library when it starts, as in register_device(). An
        # example is sounddevice, which closes the audio system while the microphone still uses it.
        if self._atexit_registered:
            self._register_atexit()

    def mark_connectors_stopped(self, component_manager_channel):
        """
        Mark all connectors of a component manager in this process as stopped.

        A device calls this after it stopped its manager. Otherwise, the cleanup waits for an answer of a manager
        that is gone.

        :param component_manager_channel: The channel of the manager that was stopped.
        :type component_manager_channel: str
        """
        for connector in list(self._active_connectors):
            if connector.component_manager_channel == component_manager_channel:
                connector.mark_stopped()

    def register_device(self, device):
        """Track a device manager."""
        # don't register devices if cleanup is in progress (maybe there was an error during startup)
        if self._cleanup_in_progress:
            return
        self._active_devices.add(device)
        # Python runs the newest atexit handler first. A device can import a library with its own handler, such as
        # paramiko, which closes all SSH connections. Register again, so that the device is stopped before that.
        if self._atexit_registered:
            self._register_atexit()

    def set_log_level(self, level):
        """Set global log level for the application runtime."""
        sic_logging.set_log_level(level)

    def set_log_file_path(self, path):
        """Write logs to directory at ``path`` (created if missing)."""
        # Python 2 compatibility: exist_ok is not supported.
        try:
            os.makedirs(path)
        except OSError:
            if not os.path.isdir(path):
                raise
        sic_logging.set_log_file(path)

    def get_log_file_path(self):
        """Return the directory used for SIC file logs, or None if not configured."""
        return sic_logging.SIC_CLIENT_LOG.log_dir

    def load_env(self, path):
        """
        Load environment variables from a dotenv file.

        ``path`` is resolved relative to the directory of the calling source file
        (e.g. the demo script that invokes this method).

        Variables that are already in the environment keep their value. Call this before creating devices and
        connectors, because the first one connects to Redis with the settings of that moment.
        """
        from pathlib import Path
        from dotenv import load_dotenv

        frame = inspect.currentframe()
        try:
            caller = frame.f_back
            caller_file = caller.f_globals.get("__file__") if caller else None
        finally:
            del frame
        if not caller_file:
            raise RuntimeError(
                "load_env() could not determine caller __file__; call it from demo or app module code."
            )
        base = Path(caller_file).resolve().parent
        env_path = (base / path).resolve()
        if not env_path.is_file():
            raise IOError("Environment file not found: {}".format(env_path))
        load_dotenv(env_path)
        self._warn_about_late_redis_settings(env_path)

    def _warn_about_late_redis_settings(self, env_path):
        """Warn if a file has other settings for Redis than the connection that we already have."""
        if self._redis is None:
            return

        def comparable(settings):
            host, port, password = settings
            return ("127.0.0.1" if host == "localhost" else host, port, password)

        names = ("DB_IP", "DB_PORT", "DB_PASS")
        used, wanted = comparable(self._redis_settings), comparable(get_redis_settings())
        changed = [name for name, old, new in zip(names, used, wanted) if old != new]
        if changed:
            self.logger.warning(
                "{} in {} came too late, because the application is already connected to Redis at {}:{}. "
                "Call load_env() before creating devices and connectors.".format(
                    ", ".join(changed), env_path, self._redis_settings[0], self._redis_settings[1]
                )
            )

    def get_app_logger(self):
        """Return the shared application logger (backward compatibility wrapper)."""
        return self.logger

    def get_shutdown_event(self):
        """Return the app-wide shutdown event (backward compatibility wrapper)."""
        return self.shutdown_event

    def get_redis_instance(self):
        """
        Return the shared Redis connection for this process. The first call connects.

        :raises SICRedisConnectionError: If the connection fails. The message says why.
        """
        self.check_health()
        with SICApplication._redis_lock:
            if self._redis is None:
                # If the program calls shutdown() after this error, do not report success.
                self._exit_code = 1
                settings = get_redis_settings()
                connection = SICRedisConnection()
                self._exit_code = 0
                self._redis_settings = settings
                self._redis = connection
                sic_logging.connect_client_logger(self.logger, connection, self.client_ip)
                if not is_this_computer(settings[0]):
                    self.warn_about_default_password()
            return self._redis

    def get_connected_redis_settings(self):
        """
        Return the settings of the connection that this process uses. Connects if that did not happen yet.

        They can differ from the environment, when :meth:`load_env` came after the connection.

        :return: The host, port and password.
        :rtype: tuple[str, int, str]
        """
        self.get_redis_instance()
        return self._redis_settings

    def warn_about_default_password(self):
        """Warn once if Redis is used over the network with the default password of SIC."""
        if self._warned_about_default_password or self._redis_settings[2] != DEFAULT_PASSWORD:
            return
        self._warned_about_default_password = True
        self.logger.warning(
            "Redis is used over the network with the default password of SIC, which is public. Choose your own "
            "password. Put it after requirepass in conf/redis/redis.conf and after DB_PASS in conf/.env."
        )

    def report_background_exception(self, exception):
        """
        Report an exception that occurred in a background thread (e.g. device monitor).
        This signals the main thread to stop.

        If the program then calls :meth:`shutdown`, the exit code is 1. This does not happen when
        :meth:`check_health` raised the exception before, because the program could then handle it.

        :param exception: The exception. :meth:`check_health` raises it in the main program.
        """
        self.logger.error("Background exception reported: {}".format(exception))
        self._background_exception_queue.put(exception)
        self._background_exception_event.set()
        # Trigger shutdown immediately
        self.shutdown_event.set()

    def check_health(self):
        """
        Check if any background errors have occurred. 
        Should be called periodically by the main loop or blocking calls.
        """
        if self._background_exception_event.is_set():
            if not self._background_exception_queue.empty():
                exc = self._background_exception_queue.get()
                raise exc

    def setup(self):
        """
        Hook for application-specific setup (devices, connectors, etc.).
        
        Override this method in subclasses to initialize your application
        components before the main loop runs.
        """
        pass

    def shutdown(self):
        """
        Gracefully stop connectors and close Redis, then end the process.

        The exit code is 0, or 1 after an error in the background that :meth:`check_health` did not raise yet.
        If this is called while an exception is on its way, as in ``finally: app.shutdown()``, the exit code is the
        one of that exception: 1 with a traceback for an error, or the code of ``sys.exit()``.
        """
        if self._cleanup_in_progress:
            return
        # Nobody handled this error, or check_health() would have taken it out of the queue. It is already in the log.
        if not self._background_exception_queue.empty():
            self._exit_code = 1
        self._use_exit_code_of_current_exception()
        self.exit_handler()

    def _use_exit_code_of_current_exception(self):
        """Do what Python does at the end of a program with an exception, because exit_handler() prevents that."""
        # Python 2 also remembers exceptions that are already handled
        if sys.version_info[0] < 3:
            return
        exc_type, exc, traceback = sys.exc_info()
        if isinstance(exc, SystemExit):
            if exc.code is None or isinstance(exc.code, int):
                self._exit_code = exc.code or 0
            else:
                sys.stderr.write("{}\n".format(exc.code))
                self._exit_code = 1
        elif isinstance(exc, Exception):  # not KeyboardInterrupt, because Ctrl+C is a normal way to stop
            sys.excepthook(exc_type, exc, traceback)
            self._exit_code = 1

    def cleanup_resources(self, log_shutdown=True):
        """
        Stop devices, connectors, logging, and Redis without exiting the process.

        Idempotent: returns immediately if cleanup already ran.
        """
        if self._cleanup_in_progress:
            return

        self._cleanup_in_progress = True

        if self._services_compose_monitor is not None:
            self._services_compose_monitor.stop()
            self._services_compose_monitor = None

        try:
            if log_shutdown:
                self.logger.info("signal interrupt received, exiting...")

            if self.shutdown_event is not None:
                if log_shutdown:
                    self.logger.info("Setting shutdown event")
                self.shutdown_event.set()

            devices_to_stop = list(self._active_devices)
            if log_shutdown:
                self.logger.info("Stopping devices")
            for device in devices_to_stop:
                try:
                    if log_shutdown:
                        self.logger.info("Stopping device {}".format(device.name))
                    for connector in device.connectors.values():
                        connector_name = getattr(
                            connector, "component_endpoint", "unknown"
                        )
                        if log_shutdown:
                            self.logger.info(
                                "Stopping component {} from device {}".format(
                                    connector_name, device.name
                                )
                            )
                        # Go on after an error, because stop_device() must always run
                        try:
                            connector.stop_component()
                        except Exception as e:
                            self.logger.error(
                                "Error stopping component {} from device {}: {}".format(
                                    connector_name, device.name, e
                                )
                            )
                    device.stop_device()
                except Exception as e:
                    self.logger.error(
                        "Error stopping device {}: {}".format(device.name, e)
                    )

            connectors_to_stop = [
                c
                for c in list(self._connectors_to_stop.values())
                if not getattr(c, "_stopped", False)
            ]
            if log_shutdown:
                self.logger.info(
                    "Stopping remaining non-device components (found {count})".format(
                        count=len(connectors_to_stop)
                    )
                )
            for i, connector in enumerate(connectors_to_stop):
                connector_name = getattr(connector, "component_endpoint", "unknown")
                if log_shutdown:
                    self.logger.info(
                        "Stopping component {i}/{total}: {name}".format(
                            i=i + 1, total=len(connectors_to_stop), name=connector_name
                        )
                    )
                try:
                    connector.stop_component()
                except Exception as e:
                    self.logger.warning(
                        "Warning: Error stopping component {name}: {e}".format(
                            name=connector_name, e=e
                        )
                    )

            if self._redis is not None:
                try:
                    self.logger.info(
                        "Removing lingering reservations/data streams for client {}".format(
                            self.client_ip
                        )
                    )
                    self._redis.remove_client(self.client_ip)
                except Exception as e:
                    self.logger.warning(
                        "Warning: Could not fully cleanup client reservation state: {}".format(
                            e
                        )
                    )

            self.logger.info("All components stopped, stopping logging thread")
            sic_logging.SIC_CLIENT_LOG.stop()

            if self._redis is not None:
                self._redis.close()
                self._redis = None
        finally:
            self._stop_services_compose(log_shutdown=log_shutdown)

    def exit_handler(self, signum=None, frame=None):
        """Gracefully stop connectors and close Redis, then end the process.

        Called on SIGINT/SIGTERM and by :meth:`shutdown`.
        """
        if self._cleanup_in_progress:
            return

        self.cleanup_resources(log_shutdown=True)

        # os._exit() does not write what is still in the buffers
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.flush()
            except Exception:  # there is no stream, or it is closed
                pass
        os._exit(self._exit_code)

    def register_exit_handler(self):
        """Idempotently register signal and atexit shutdown handlers."""
        if self._shutdown_handler_registered:
            return
        self._shutdown_handler_registered = True
        self._atexit_registered = True
        self._register_atexit()
        signal.signal(signal.SIGINT, self.exit_handler)
        signal.signal(signal.SIGTERM, self.exit_handler)

    def _register_atexit(self):
        """
        Clean up at the end of the program. This can be registered more than once, because the cleanup runs once.

        Only clean up and do not end the process here. Python then ends it with the exit code of the program, which
        an atexit handler cannot know.
        """
        atexit.register(self.cleanup_resources)
