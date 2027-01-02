"""
The services that the local node can host.

The node reads the component class and the group from the connector. So it always uses the same group as the
connector that applications import, and applications can find the service.
"""

from importlib import import_module

# To add a service, add its name in node.yaml and the import path of its connector.
SERVICES = {
    "llm": "sic_framework.services.llm.llm_service:LLM",
    "nlu": "sic_framework.services.nlu.nlu_service:NLU",
    "tts": "sic_framework.services.tts.tts_service:TTS",
}


def load_connector(name):
    """
    Import the connector of a service. Only services in the configuration are imported, because the packages of
    the others may not be installed.

    :param name: One of the names in SERVICES
    :type name: str
    :return: The connector class
    :rtype: type[SICConnector]
    """
    module_name, class_name = SERVICES[name].split(":")
    return getattr(import_module(module_name), class_name)


def load_groups(names):
    """
    Find the component classes of the services, sorted by component group.

    Services that share a group go into one component manager, because they share its channel.

    :param names: Names of services in SERVICES
    :type names: list[str]
    :return: The component classes of every group
    :rtype: dict[str, list[type[SICComponent]]]
    """
    groups = {}
    for name in names:
        connector = load_connector(name)
        classes = groups.setdefault(connector.component_group, [])
        if connector.component_class not in classes:
            classes.append(connector.component_class)
    return groups
