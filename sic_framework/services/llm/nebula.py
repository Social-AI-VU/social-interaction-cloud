"""
Nebula service, for the generative AI models on the Nebula platform of the VU / Network Institute.

Requests go to the server for Pro accounts. For a trial account, use LLMConf(provider="nebula-try").

Kept for existing applications. New code uses LLM with LLMConf(provider="nebula").
"""

from sic_framework import SICComponentManager
from sic_framework.core.connector import SICConnector
from sic_framework.services.llm.llm_service import LLMComponent


class NebulaComponent(LLMComponent):
    """
    The LLM component with Nebula as its provider.

    Kept for existing applications. New code uses LLM with LLMConf(provider="nebula").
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


def main():
    """
    Run a ComponentManager that can start the Nebula Component, called by 'run-nebula'
    """
    SICComponentManager([NebulaComponent], component_group="Nebula")


if __name__ == "__main__":
    main()
