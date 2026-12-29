"""
Nebula service, for the generative AI models on the Nebula platform of the VU / Network Institute.

Requests go to the server for Pro accounts. For a trial account, use LLMConf(provider="nebula-try").

Deprecated: will be removed in SIC 3.0. Use LLM with LLMConf(provider="nebula") instead.
"""

import sys

from sic_framework import SICComponentManager
from sic_framework.core.commands import service_command
from sic_framework.core.connector import SICConnector
from sic_framework.services.llm.llm_service import LLMComponent

DEPRECATED = (
    "Nebula and run-nebula are deprecated and will be removed in SIC 3.0. Use LLM with "
    'LLMConf(provider="nebula", model=...) and start run-llm. '
    "What to change: https://social-ai-vu.github.io/social-interaction-cloud/api/llm.html#gpt-and-nebula"
)


class NebulaComponent(LLMComponent):
    """
    The LLM component with Nebula as its provider.

    Deprecated: will be removed in SIC 3.0. Use LLM with LLMConf(provider="nebula") instead.
    """

    default_provider = "nebula"
    other_providers = ("nebula-try",)
    # Existing applications may depend on the temperature that LLMConf used to have
    default_temp = 0.7


class Nebula(SICConnector):
    """
    Connector for the SIC Nebula Component.
    """
    component_class = NebulaComponent
    component_group = "Nebula"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.logger.warning(DEPRECATED)


@service_command
def main():
    """
    Run a ComponentManager that can start the Nebula Component, called by 'run-nebula'
    """
    # The log of a service goes to the application, so print this for who starts the service
    print(DEPRECATED, file=sys.stderr, flush=True)
    SICComponentManager([NebulaComponent], component_group="Nebula")


if __name__ == "__main__":
    main()
