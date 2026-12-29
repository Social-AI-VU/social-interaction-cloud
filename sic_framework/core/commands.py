"""
Shared start of the ``run-*`` commands: the ``--env-file`` option and clear errors about Redis.

A command without options of its own only needs the decorator::

    @service_command
    def main():
        SICComponentManager([MyComponent], component_group="MyService")

A command with its own options makes a parser, and reads it with :func:`read_arguments`.
"""

import argparse
import functools
import os
import sys

from sic_framework.core.sic_redis import SICRedisConnectionError

DEFAULT_ENV_FILE = "conf/.env"

# Whether this process loaded a file with --env-file
_env_file_loaded = False


def read_arguments(parser=None, arguments=None):
    """
    Read the command line, with ``--env-file`` as an extra option, and load that file.

    Call this before anything connects to Redis or reads the environment.

    :param parser: A parser with the options of the command itself, if it has any
    :type parser: argparse.ArgumentParser
    :param arguments: The arguments, by default those of the process
    :type arguments: list[str]
    :return: The arguments
    :rtype: argparse.Namespace
    """
    if parser is None:
        parser = argparse.ArgumentParser(description="Start this service of the Social Interaction Cloud.")
    parser.add_argument(
        "--env-file",
        metavar="PATH",
        help="load settings such as DB_IP, DB_PORT, DB_PASS and keys from this file, for example {}. "
        "Variables that are already set in the environment keep their value.".format(DEFAULT_ENV_FILE),
    )
    parsed = parser.parse_args(arguments)
    if parsed.env_file is not None:
        if not os.path.isfile(parsed.env_file):
            parser.error("the file of --env-file does not exist: {}".format(os.path.abspath(parsed.env_file)))
        load_env_file(parsed.env_file)
    return parsed


def load_env_file(path):
    """
    Load a file with settings, and print its full path. The environment wins over the file.

    :param path: The path of the file
    :type path: str
    """
    global _env_file_loaded
    from dotenv import load_dotenv

    path = os.path.abspath(path)
    load_dotenv(path)
    _env_file_loaded = True
    # Not to stdout, because an MCP server uses that for its messages
    sys.stderr.write("Loaded the settings in {}\n".format(path))


def get_env_file_hint():
    """
    Get a hint for an error about Redis, for when the user has a file with settings that was not loaded.

    :return: The hint, or an empty string if it does not apply
    :rtype: str
    """
    if _env_file_loaded or not os.path.isfile(DEFAULT_ENV_FILE):
        return ""
    return "The settings in {0} were not used. To use them, add: --env-file {0}".format(DEFAULT_ENV_FILE)


def report_connection_error(main):
    """
    Decorator for a command. If it cannot connect to Redis, it ends with a clear message instead of a traceback.

    :param main: The function of the command
    :type main: function
    :return: The decorated function
    :rtype: function
    """

    @functools.wraps(main)
    def wrapper():
        try:
            return main()
        except SICRedisConnectionError as e:
            lines = [str(e), get_env_file_hint()]
            sys.stderr.write("\n".join(line for line in lines if line) + "\n")
            sys.exit(1)

    return wrapper


def service_command(main):
    """
    Decorator for a command without options of its own. Adds ``--env-file`` and clear errors about Redis.

    :param main: The function of the command, without parameters
    :type main: function
    :return: The decorated function
    :rtype: function
    """

    @functools.wraps(main)
    def with_arguments():
        read_arguments()
        return main()

    return report_connection_error(with_arguments)
