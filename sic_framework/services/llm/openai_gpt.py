"""
OpenAI GPT service.

Deprecated: will be removed in SIC 3.0. Use LLM with LLMConf(provider="openai") instead.
"""

import sys

from sic_framework import SICComponentManager
from sic_framework.core.commands import service_command
from sic_framework.core.connector import SICConnector
from sic_framework.services.llm.llm_messages import GPTConf, GPTRequest, GPTResponse
from sic_framework.services.llm.llm_service import LLMComponent

DEPRECATED = (
    "GPT and run-gpt are deprecated and will be removed in SIC 3.0. Use LLM with "
    'LLMConf(provider="openai", model=...) and start run-llm. '
    "What to change: https://social-ai-vu.github.io/social-interaction-cloud/api/llm.html#gpt-and-nebula"
)


class GPTComponent(LLMComponent):
    """
    The LLM component with OpenAI as its provider.

    Deprecated: will be removed in SIC 3.0. Use LLM with LLMConf(provider="openai") instead.
    """

    response_class = GPTResponse
    default_provider = "openai"
    # Existing applications may depend on the two settings below
    system_message_first = False
    send_raw_response = True

    @staticmethod
    def get_inputs():
        return [GPTRequest]

    @staticmethod
    def get_conf():
        return GPTConf()


class GPT(SICConnector):
    """
    Connector for the SIC OpenAI GPT Component.
    """
    component_class = GPTComponent
    component_group = "GPT"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.logger.warning(DEPRECATED)


@service_command
def main():
    """
    Run a ComponentManager that can start the OpenAI GPT Component, called by 'run-gpt'
    """
    # The log of a service goes to the application, so print this for who starts the service
    print(DEPRECATED, file=sys.stderr, flush=True)
    SICComponentManager([GPTComponent], component_group="GPT")


if __name__ == "__main__":
    main()
