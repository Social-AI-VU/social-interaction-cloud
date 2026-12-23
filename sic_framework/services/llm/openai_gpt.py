"""
OpenAI GPT service.

Kept for existing applications. New code uses LLM with LLMConf(provider="openai").
"""

from sic_framework import SICComponentManager
from sic_framework.core.connector import SICConnector
from sic_framework.services.llm.llm_messages import GPTConf, GPTRequest, GPTResponse
from sic_framework.services.llm.llm_service import LLMComponent


class GPTComponent(LLMComponent):
    """
    The LLM component with OpenAI as its provider.

    Kept for existing applications. New code uses LLM with LLMConf(provider="openai").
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


def main():
    """
    Run a ComponentManager that can start the OpenAI GPT Component, called by 'run-gpt'
    """
    SICComponentManager([GPTComponent], component_group="GPT")


if __name__ == "__main__":
    main()
