"""
LLM service.

This service sends text prompts to a large language model and returns the generated responses. Where the
requests go is a setting in the configuration, the provider. See providers.py for the possible providers.
"""

from openai import OpenAI
from sic_framework import SICComponentManager
from sic_framework.core.connector import SICConnector
from sic_framework.core.message_python2 import SICFailureMessage
from sic_framework.core.service_python2 import SICService
from sic_framework.core.utils import is_sic_instance
from sic_framework.services.llm.llm_messages import (
    AvailableModels,
    AvailableModelsRequest,
    LLMConf,
    LLMRequest,
    LLMResponse,
)
from sic_framework.services.llm.providers import resolve_endpoint


class LLMComponent(SICService):
    """
    LLM service component for natural language generation.

    The component keeps one client connection to the server of the provider in its LLMConf. It answers an
    LLMRequest with an LLMResponse, in one piece or streamed, and an AvailableModelsRequest with the names
    of the models on the server.

    GPT and Nebula are aliases of this component. They override the class attributes below.
    """

    # The class of all responses and stream chunks.
    response_class = LLMResponse
    # An alias always uses this provider. None means that the configuration must name one.
    default_provider = None
    # Many models only accept a system message at the start of the conversation.
    system_message_first = True
    # True adds the usage data and the complete server response to every response, also when not asked for.
    send_raw_response = False

    def __init__(self, *args, **kwargs):
        super(LLMComponent, self).__init__(*args, **kwargs)
        base_url, api_key = resolve_endpoint(
            self._choose_provider(),
            base_url=self._get_param("base_url"),
            api_key=self.params.api_key,
        )
        self.client = OpenAI(base_url=base_url, api_key=api_key)

    @staticmethod
    def get_inputs():
        # AvailableModelsRequest is not listed here, because a service waits for a message of every input
        # type it lists. Requests reach on_request without being listed.
        return [LLMRequest]

    @classmethod
    def get_output(cls):
        return cls.response_class

    # This function is optional
    @staticmethod
    def get_conf():
        return LLMConf()

    def _get_param(self, name):
        """Read a setting that a configuration made by an older SIC version does not have."""
        return getattr(self.params, name, None)

    def _choose_provider(self):
        """Take the provider from the configuration, except for an alias, which has its own."""
        provider = self._get_param("provider")
        if self.default_provider is None:
            return provider
        if provider not in (None, self.default_provider):
            self.logger.warning(
                "%s always uses provider '%s' and ignores provider '%s'. Use LLM to choose a provider.",
                self.get_component_name(), self.default_provider, provider,
            )
        return self.default_provider

    def _build_messages(self, request):
        """
        Construct the chat messages list from a request and the system message in the configuration.
        """
        role_messages = [
            msg for msg in getattr(request, "role_messages", None) or [] if self._is_chat_message(msg)
        ]
        system_messages = [
            {"role": "system", "content": text}
            for text in (self.params.system_message, request.system_message)
            if text
        ]

        if self.system_message_first:
            messages = system_messages + role_messages
        else:
            messages = role_messages + system_messages

        for context_message in request.context_messages or []:
            if self._is_chat_message(context_message):
                messages.append(context_message)
            else:
                messages.append({"role": "user", "content": context_message})

        if request.prompt:
            messages.append({"role": "user", "content": request.prompt})

        return messages

    @staticmethod
    def _is_chat_message(message):
        """True for a dict in the format of the API, such as {"role": "user", "content": "Hello"}."""
        return isinstance(message, dict) and "role" in message and "content" in message

    def _build_completion_kwargs(self, request):
        """
        Construct the arguments of the API call. Settings in the request go before those in the configuration.
        """

        def setting(name):
            # Compare with None, because 0 is a valid temperature
            value = getattr(request, name, None)
            return value if value is not None else self._get_param(name)

        kwargs = {
            "model": setting("model"),
            "messages": self._build_messages(request),
            "temperature": setting("temp"),
            "max_tokens": setting("max_tokens"),
        }
        if setting("response_format") is not None:
            kwargs["response_format"] = setting("response_format")
        if self._get_param("extra_body") is not None:
            kwargs["extra_body"] = self._get_param("extra_body")
        return kwargs

    def _get_response(self, request):
        """
        Generate a response in one piece.

        :param request: The request to answer
        :type request: LLMRequest
        :return: The complete response
        """
        response = self.client.chat.completions.create(**self._build_completion_kwargs(request))

        num_tokens = response.usage.total_tokens if response.usage else 0
        output = self.response_class(response.choices[0].message.content, num_tokens)
        if self.send_raw_response:
            output.raw_response = response
        if self._send_usage_data():
            output.usage_data = response.usage
        return output

    def _stream_response(self, request):
        """
        Generate a response and send every piece over the output channel as soon as it arrives.

        :param request: The request to answer
        :type request: LLMRequest
        :return: The complete response, so that a caller of request() does not have to collect the pieces
        """
        stream = self.client.chat.completions.create(
            stream=True, **self._build_completion_kwargs(request)
        )

        full_content = ""
        usage = None
        for chunk in stream:
            choice = chunk.choices[0]
            content = getattr(choice.delta, "content", None)
            if content:
                full_content += content
                usage = getattr(chunk, "usage", None)
                self.output_message(
                    self._make_stream_message(
                        content, full_content, usage, is_chunk=True, finish_reason=choice.finish_reason
                    )
                )

        # If no content was produced, fall back to an empty response
        if not full_content:
            return self.response_class("", 0)

        final_response = self._make_stream_message(full_content, full_content, usage, is_chunk=False)
        # Also send the final response over the output channel, so that subscribers know the stream has ended
        self.output_message(final_response)
        return final_response

    def _make_stream_message(self, content, full_content, usage, is_chunk, finish_reason=None):
        """Create the message for one piece of a streamed response, or for the complete response at the end."""
        num_tokens = usage.total_tokens if usage and not is_chunk else 0
        message = self.response_class(content, num_tokens)
        message.is_stream_chunk = is_chunk
        message.full_response = full_content
        if is_chunk:
            message.finish_reason = finish_reason
        if self._send_usage_data():
            message.usage_data = usage
        return message

    def _send_usage_data(self):
        return self.send_raw_response or self.params.return_usage_data

    def on_message(self, message):
        """
        Handle input messages.

        :param message: The message to handle
        :type message: SICMessage
        """
        # Use the request handler, so that request() and send_message() share the same streaming logic.
        if is_sic_instance(message, self.get_inputs()[0]):
            self.on_request(message)

    def on_request(self, request):
        """
        Handle requests for text generation and for the available models.

        :param request: The request to handle
        :type request: SICRequest
        :return: The response, or an error message for an invalid request
        :rtype: SICMessage
        """
        # Use is_sic_instance because messages are deserialized across processes
        if is_sic_instance(request, AvailableModelsRequest):
            return AvailableModels([model.id for model in self.client.models.list().data])

        if not is_sic_instance(request, self.get_inputs()[0]):
            error = "Invalid request type: {}".format(type(request))
            self.logger.error(error)
            return SICFailureMessage(error)

        if getattr(request, "stream", False):
            return self._stream_response(request)
        return self._get_response(request)

    def _cleanup(self):
        try:
            client = getattr(self, "client", None)
            if client is not None and hasattr(client, "close"):
                client.close()
        except Exception:
            pass


class LLM(SICConnector):
    """
    Connector for the SIC LLM Component.
    """
    component_class = LLMComponent
    component_group = "LLM"


def main():
    """
    Run a ComponentManager that can start the LLM Component, called by 'run-llm'
    """
    SICComponentManager([LLMComponent], component_group="LLM")


if __name__ == "__main__":
    main()
