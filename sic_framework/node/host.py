"""
The host of the local node, started with 'run-local-node'.

One process serves the services in node.yaml to every user of a shared machine. It runs one component manager per
component group, so applications connect to it with the normal connectors, with ip= set to the SIC_IP of the node.

A watchdog checks the managers as long as the node runs. It replaces a manager that stops answering, and writes a
health file for the health check of Docker. The node can only be stopped on the machine itself, never over Redis.

Exit codes:

- 0: stopped on request
- 1: a problem that the node could not repair. Docker can start it again.
- 2: an invalid configuration or a missing SIC_IP. Starting it again does not help.

With --healthcheck, 0 means healthy and 1 means not healthy.
"""

import argparse
import logging
import os
import signal
import sys
import threading
import time
from importlib.metadata import PackageNotFoundError, version

from sic_framework.core.commands import get_env_file_hint, read_arguments
from sic_framework.core.component_manager_python2 import SICComponentManager
from sic_framework.core.message_python2 import SICPingRequest, SICPongMessage
from sic_framework.core.sic_redis import SICRedisConnection, SICRedisConnectionError, get_redis_db_ip_password
from sic_framework.core.utils import create_component_manager_channel, is_sic_instance
from sic_framework.node.config import ConfigurationError, read_config
from sic_framework.node.health import HEALTH_FILE, is_healthy, remove_health_file, write_health_file
from sic_framework.node.registry import load_groups

STOPPED = 0
FAILED = 1
INVALID_CONFIGURATION = 2


class NodeError(Exception):
    """A problem that the node cannot repair."""


class SICNodeHost:
    """
    Runs the component managers of the local node, and keeps them running.

    :param config_path: The path of node.yaml
    :type config_path: str
    :param health_file: The path of the health file
    :type health_file: str
    :param manager_class: The class of the component managers
    :type manager_class: type[SICComponentManager]
    :param clock: Function that returns a time in seconds that never goes back
    :type clock: function
    :param check_interval: Seconds between two rounds of the watchdog
    :type check_interval: float
    :param ping_timeout: Seconds to wait for the answer of a manager
    :type ping_timeout: float
    :param unhealthy_after: Seconds without an answer after which a manager is replaced. A manager answers nothing
                            while it starts a component, so this must be longer than a slow start (30 seconds).
    :type unhealthy_after: float
    :param stop_timeout: Seconds that a manager gets to stop
    :type stop_timeout: float
    """

    def __init__(
        self,
        config_path,
        health_file=HEALTH_FILE,
        manager_class=SICComponentManager,
        clock=time.monotonic,
        check_interval=10,
        ping_timeout=5,
        unhealthy_after=120,
        stop_timeout=30,
    ):
        self.config_path = config_path
        self.health_file = health_file
        self.manager_class = manager_class
        self.clock = clock
        self.check_interval = check_interval
        self.ping_timeout = ping_timeout
        self.unhealthy_after = unhealthy_after
        self.stop_timeout = stop_timeout

        self.log_handler = logging.StreamHandler(sys.stdout)
        self.log_handler.setLevel(logging.INFO)
        self.log_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        self.logger = logging.Logger("SICNodeHost")
        self.logger.addHandler(self.log_handler)

        self.redis = None
        self.sic_ip = None
        self.groups = {}  # component group -> component classes
        self.managers = {}  # component group -> component manager
        self.last_answer = {}  # component group -> time of its last answer
        self.last_redis_answer = None

        # A plain attribute and not a threading.Event, because a signal handler sets it. Event.set() can wait forever
        # in a signal handler that interrupts Event.wait() in the same thread.
        self.stop_requested = False

    def run(self):
        """
        Run the node until stop() is called or a problem cannot be repaired.

        :return: The exit code for the process
        :rtype: int
        """
        try:
            self._start()
            self._watch()
            self.logger.info("Stopping the node on request")
            return STOPPED
        except ConfigurationError as e:
            self.logger.error("%s", e)
            return INVALID_CONFIGURATION
        except NodeError as e:
            self.logger.error("Stopping the node: %s", e)
            return FAILED
        except Exception:
            self.logger.exception("Stopping the node after an unexpected error")
            return FAILED
        finally:
            self._shut_down()

    def stop(self):
        """Ask the node to stop. Returns immediately, and run() returns when everything has stopped."""
        self.stop_requested = True

    # ------------ Start ------------

    def _start(self):
        """Start everything, in an order that finds the simplest mistakes first."""
        services = read_config(self.config_path)["services"]
        self.logger.info("Read %s, services: %s", self.config_path, ", ".join(services))
        self.sic_ip = self._read_sic_ip()
        self.logger.info("SIC_IP is %s", self.sic_ip)
        self._connect_to_redis()

        self.logger.info("Loading the services")
        self.groups = load_groups(services)
        self._preload()
        for group in self.groups:
            self._start_manager(group)

        self._log_summary(services)
        write_health_file(self.health_file)

    @staticmethod
    def _read_sic_ip():
        """
        Get the name under which applications find this node.

        It is only a label. The names of the Redis channels are made with it, and SIC never opens a connection to it.
        """
        sic_ip = os.environ.get("SIC_IP", "")
        if not sic_ip.strip():
            raise ConfigurationError("SIC_IP is not set. Set it to the name that applications use in ip=...")
        if sic_ip.strip().lower() in ("localhost", "127.0.0.1"):
            # A connector replaces these by the address of the machine of the user
            raise ConfigurationError("SIC_IP is {}, so applications could never reach this node".format(sic_ip))
        return sic_ip

    def _connect_to_redis(self):
        """Open the connection of the host itself. Every manager opens its own."""
        address = "{}:{}".format(get_redis_db_ip_password()[0], os.getenv("DB_PORT", "6379"))
        try:
            self.redis = SICRedisConnection()
            self.redis.time()
        except SICRedisConnectionError as e:
            raise NodeError(" ".join(filter(None, [str(e), get_env_file_hint()]))) from e
        except Exception as e:
            raise NodeError("cannot connect to Redis at {} ({})".format(address, e)) from e
        self.redis.parent_logger = self.logger
        self.last_redis_answer = self.clock()
        self.logger.info("Connected to Redis at %s", address)

    def _preload(self):
        """Let every service that has a preload() do its slow work now, and not when the first user connects."""
        for classes in self.groups.values():
            for component_class in classes:
                preload = getattr(component_class, "preload", None)
                if preload is not None:
                    self.logger.info("Preloading %s", component_class.get_component_name())
                    preload()

    def _start_manager(self, group):
        """Create the component manager of a group."""
        manager = self.manager_class(
            self.groups[group], component_group=group, auto_serve=False, hosted=True
        )
        # A manager only logs to Redis. Add this, so that its lines are in the log of Docker too.
        manager.logger.addHandler(self.log_handler)
        self.managers[group] = manager
        self.last_answer[group] = self.clock()

    def _log_summary(self, services):
        """Log what this node serves, and where."""
        try:
            sic_version = version("social-interaction-cloud")
        except PackageNotFoundError:
            sic_version = "unknown version"
        self.logger.info("The node is ready. SIC %s, SIC_IP %s", sic_version, self.sic_ip)
        for group, classes in self.groups.items():
            names = ", ".join(component_class.get_component_name() for component_class in classes)
            self.logger.info("Group %s: %s on channel %s", group, names, self._get_channel(group))

    def _get_channel(self, group):
        return create_component_manager_channel(group, self.sic_ip)

    # ------------ Watchdog ------------

    def _watch(self):
        """Check the managers until the node has to stop."""
        while True:
            self._wait_for_next_round()
            if self.stop_requested:
                return
            self._check()

    def _wait_for_next_round(self):
        """Wait in short steps, so that a stop request does not have to wait for the next round."""
        next_round = self.clock() + self.check_interval
        while not self.stop_requested and self.clock() < next_round:
            time.sleep(0.1)

    def _check(self):
        """
        Do one round of the watchdog.

        :raises NodeError: If the node cannot repair a problem
        """
        # Without Redis no manager can answer, so replacing them would not help
        if not self._check_redis():
            return

        for group in self.managers:
            if self._ping(group):
                self.last_answer[group] = self.clock()

        unhealthy_groups = [group for group in self.managers if self._is_overdue(self.last_answer[group])]
        for group in unhealthy_groups:
            self._replace_manager(group)
        if not unhealthy_groups:
            self._report_healthy()

    def _report_healthy(self):
        """Write the health file. If that fails once, for example because it is being read, the next round follows."""
        try:
            write_health_file(self.health_file)
        except OSError as e:
            self.logger.warning("Cannot write the health file (%s)", e)

    def _is_overdue(self, last_answer):
        return self.clock() - last_answer >= self.unhealthy_after

    def _check_redis(self):
        """
        :return: True if Redis answers
        :rtype: bool
        :raises NodeError: If Redis has not answered for too long
        """
        try:
            self.redis.time()
        except Exception as e:
            if self._is_overdue(self.last_redis_answer):
                raise NodeError("Redis has not answered for {} seconds".format(self.unhealthy_after)) from e
            self.logger.warning("Redis does not answer (%s)", e)
            return False
        self.last_redis_answer = self.clock()
        return True

    def _ping(self, group):
        """
        :return: True if the manager of the group answers
        :rtype: bool
        """
        try:
            reply = self.redis.request(self._get_channel(group), SICPingRequest(), timeout=self.ping_timeout)
        except Exception as e:
            self.logger.warning(
                "No answer from the manager of group %s. It may be busy starting a component. (%s)", group, e
            )
            return False
        return is_sic_instance(reply, SICPongMessage)

    def _replace_manager(self, group):
        """Stop a manager that does not answer anymore, and create a new one."""
        self.logger.warning(
            "Replacing the manager of group %s, because it has not answered for %s seconds. "
            "Its open components are lost, so applications that use them must connect again.",
            group, self.unhealthy_after,
        )
        if not self._stop_manager(group):
            # The old manager could start answering again, next to the new one
            raise NodeError("the old manager of group {} did not stop".format(group))
        self._start_manager(group)
        self.logger.info("The manager of group %s is replaced", group)

    # ------------ Stop ------------

    def _stop_manager(self, group):
        """
        Stop the manager of a group. A component that hangs can keep a manager from stopping, so do not wait forever.

        :return: True if the manager stopped in time
        :rtype: bool
        """
        manager = self.managers.pop(group)

        def stop():
            manager.stop_component_manager()
            # The manager does not report an error while stopping. Make sure that it does not listen anymore.
            manager.redis.close()

        thread = threading.Thread(target=stop, name="stop {}".format(group), daemon=True)
        thread.start()
        thread.join(self.stop_timeout)
        if thread.is_alive():
            self.logger.warning("The manager of group %s did not stop in %s seconds", group, self.stop_timeout)
            return False
        return True

    def _shut_down(self):
        """Stop all managers and close the connection of the host."""
        # First, because from now on the node does not serve anyone
        remove_health_file(self.health_file)
        for group in list(self.managers):
            self._stop_manager(group)
        if self.redis is not None:
            self.redis.close()
        self.logger.info("The node has stopped")


def install_signal_handlers(host):
    """
    Stop the node on SIGTERM (docker stop) and SIGINT (Ctrl+C). A second signal ends the process at once.

    :param host: The host to stop
    :type host: SICNodeHost
    """

    def handle_signal(signum, frame):
        # Do not log here, because the signal can interrupt a log line that is being written
        if host.stop_requested:
            os._exit(FAILED)
        host.stop()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)


def parse_arguments(arguments=None):
    """Read the command line."""
    parser = argparse.ArgumentParser(
        prog="run-local-node", description="Host the SIC services in a configuration file for all users of this machine."
    )
    parser.add_argument("--config", default="/conf/node.yaml", help="the configuration file (default: %(default)s)")
    parser.add_argument("--health-file", default=HEALTH_FILE, help="the health file (default: %(default)s)")
    parser.add_argument(
        "--healthcheck", action="store_true", help="only check if a running node is healthy, for Docker"
    )
    return read_arguments(parser, arguments)


def main():
    """
    Run the local node, called by 'run-local-node'
    """
    arguments = parse_arguments()
    if arguments.healthcheck:
        sys.exit(0 if is_healthy(arguments.health_file) else 1)

    host = SICNodeHost(arguments.config, health_file=arguments.health_file)
    install_signal_handlers(host)
    exit_code = host.run()
    sys.stdout.flush()
    sys.stderr.flush()
    # Not sys.exit(), because that waits for the thread of a component that hangs
    os._exit(exit_code)


if __name__ == "__main__":
    main()
