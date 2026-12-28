"""
The configuration file of the local node, node.yaml.

Example::

    # Which SIC services this node runs. Addresses, keys and SIC_IP come from the
    # environment of the node, so this file holds no secrets.
    services:
      - llm
"""

import yaml

from sic_framework.node.registry import SERVICES

KEYS = ("services",)


class ConfigurationError(ValueError):
    """The node cannot start with these settings. Starting it again does not help."""


def read_config(path):
    """
    Read and check the configuration file.

    :param path: The path of node.yaml
    :type path: str
    :return: The configuration, with the names of the services in "services"
    :rtype: dict
    :raises ConfigurationError: If the file cannot be read or something in it is wrong
    """
    try:
        with open(path, encoding="utf-8") as file:
            config = yaml.safe_load(file)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise ConfigurationError("Cannot read {}: {}".format(path, e)) from e

    problem = _find_problem(config)
    if problem:
        raise ConfigurationError("{}: {}".format(path, problem))
    # A service that is listed twice still runs once
    config["services"] = list(dict.fromkeys(config["services"]))
    return config


def _find_problem(config):
    """
    :return: A description of the first problem in the configuration, or None
    """
    valid_names = "Valid names: {}".format(", ".join(SERVICES))
    if not isinstance(config, dict):
        return "the file must have a list of services under the key 'services'. {}".format(valid_names)

    # Do not ignore an unknown key, because it can be a typo
    unknown_keys = [str(key) for key in config if key not in KEYS]
    if unknown_keys:
        return "unknown key {}. Valid keys: {}".format(", ".join(unknown_keys), ", ".join(KEYS))

    services = config.get("services")
    if not isinstance(services, list) or not services:
        return "'services' must be a list with at least one service. {}".format(valid_names)

    unknown_services = [str(name) for name in services if not isinstance(name, str) or name not in SERVICES]
    if unknown_services:
        return "unknown service {}. {}".format(", ".join(unknown_services), valid_names)
    return None
