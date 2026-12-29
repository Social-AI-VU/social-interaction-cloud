"""
LLM service.

This service sends text prompts to a large language model and returns the generated responses. Where the
requests go is a setting in the configuration, the provider. See providers.py for the possible providers.
"""

import time

from sic_framework import SICComponentManager
from sic_framework.core.commands import service_command
from sic_framework.core.connector import SICConnector
from sic_framework.core.message_python2 import SICFailureMessage
from sic_framework.core.service_python2 import SICService
from sic_framework.core.utils import is_sic_instance
from sic_framework.services.llm.adapter import INVALID_ANSWER, NoAnswerError
from sic_framework.services.llm.llm_messages import (
    AvailableModels,
    AvailableModelsRequest,
    LLMConf,
    LLMRequest,
    LLMResponse,
)
from sic_framework.services.llm.openai_adapter import OpenAIAdapter
from sic_framework.services.llm.providers import PROVIDERS, resolve_endpoint

# An application waits 100 seconds for a reply by default. The client would wait 10 minutes, and the service cannot
# answer another request in the meantime.
SERVER_TIMEOUT = 90  # seconds
MAX_RETRIES = 1
RETRY_DELAY = 0.5  # seconds


class TimeLimitError(Exception):
    """The application does not wait for the answer anymore."""


TIME_LIMIT_PASSED = "The application stopped waiting before the answer was complete"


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
    # The provider of an alias. None means that the configuration must name one.
    default_provider = None
    # Other providers that the configuration of an alias may name.
    other_providers = ()
    # The temperature if the application does not give one. None leaves it to the model.
    default_temp = None
    # Many models only accept a system message at the start of the conversation.
    system_message_first = True
    # True adds the usage data and the complete server response to every response, also when not asked for.
    send_raw_response = False

    def __init__(self, *args, **kwargs):
        super(LLMComponent, self).__init__(*args, **kwargs)
        provider = self._choose_provider()
        base_url, api_key = resolve_endpoint(
            provider,
            base_url=self._get_param("base_url"),
            api_key=self.params.api_key,
        )
        adapter_class = self._load_adapter_class(provider)
        self.adapter = adapter_class(PROVIDERS[provider], base_url, api_key, timeout=SERVER_TIMEOUT)
        # What can go wrong with a request
        self.request_errors = self.adapter.request_errors + (NoAnswerError, TimeLimitError)

    @classmethod
    def preload(cls):
        """
        Load whatever is slow once per process, before any application connects.

        The process that runs the service calls this before it starts a component manager. A service that has
        nothing slow to load does not need this method.
        """
        try:
            # Importing the package of Anthropic can take longer than an application waits for the component to start.
            cls._load_adapter_class("anthropic")
        except ImportError:
            pass  # The extra is not installed. Only an application that needs it gets the error.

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
        if provider in self.other_providers:
            return provider
        if provider not in (None, self.default_provider):
            self.logger.warning(
                "%s always uses provider '%s' and ignores provider '%s'. Use LLM to choose a provider.",
                self.get_component_name(), self.default_provider, provider,
            )
        return self.default_provider

    @staticmethod
    def _load_adapter_class(provider):
        """Import the adapter of Anthropic only when it is used, because its package is an optional extra."""
        if PROVIDERS[provider].get("adapter") != "anthropic":
            return OpenAIAdapter
        try:
            from sic_framework.services.llm.anthropic_adapter import AnthropicAdapter
        except ImportError as e:
            raise ImportError(
                "provider '{}' needs an extra package on the machine that runs the service. Install it with: "
                "pip install social-interaction-cloud[llm-anthropic] ({})".format(provider, e)
            )
        return AnthropicAdapter

    def _build_messages(self, request):
        """
        Construct the chat messages list from a request and the system message in the configuration.

        A server can only use its cache for the part at the start that is the same as in an earlier request. So
        what changes with every request comes last, and nothing that changes, such as the time, is added here.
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

    def _build_arguments(self, request):
        """
        Construct the arguments of the API call. Settings in the request go before those in the configuration.
        """

        def setting(name):
            # Compare with None, because 0 is a valid temperature
            value = getattr(request, name, None)
            return value if value is not None else self._get_param(name)

        if not setting("model"):
            raise NoAnswerError("No model is set. Set model in the configuration or in the request")

        temp = setting("temp")
        reasoning_effort = setting("reasoning_effort")
        if setting("model") != self.params.model:
            # The effort in the configuration was chosen for its own model. Another model may reject it.
            reasoning_effort = getattr(request, "reasoning_effort", None)

        return self.adapter.build_arguments(self._build_messages(request), {
            "model": setting("model"),
            "temp": temp if temp is not None else self.default_temp,
            "max_tokens": setting("max_tokens"),
            "reasoning_effort": reasoning_effort,
            "response_format": setting("response_format"),
            "extra_body": self._get_param("extra_body"),
            "cache_prompt": self._get_param("cache_prompt"),
        })

    def _get_deadline(self, request):
        """
        Find the moment at which the application stops waiting for the reply.

        The time that the request waited behind another one counts too. Both timestamps come from Redis, so the clocks
        of the two machines do not have to be equal.

        :return: A value of time.monotonic(), or None if there is no limit
        """
        timeout = getattr(request, "_timeout", None)
        if timeout is None:
            return None
        now, sent = self._get_timestamp(), request._timestamp  # tuples of (seconds, microseconds)
        waited = now[0] - sent[0] + (now[1] - sent[1]) / 1e6
        return time.monotonic() + timeout - waited

    @staticmethod
    def _get_time_left(deadline):
        """
        :return: The seconds until the deadline
        :raises TimeLimitError: If the deadline has passed
        """
        time_left = deadline - time.monotonic()
        if time_left <= 0:
            raise TimeLimitError(TIME_LIMIT_PASSED)
        return time_left

    def _call_server(self, function, deadline, **kwargs):
        """
        Call a function of the adapter, and try again after an error that can be temporary.

        :param function: The function to call, such as self.adapter.create
        :param deadline: When all attempts together must be finished, or None
        :param kwargs: The arguments of the function
        """
        for retries_left in range(MAX_RETRIES, -1, -1):
            if deadline is not None:
                kwargs["timeout"] = min(SERVER_TIMEOUT, self._get_time_left(deadline))
            try:
                return function(**kwargs)
            except self.adapter.retry_errors:
                if not retries_left:
                    raise
            time.sleep(RETRY_DELAY)

    def _get_response(self, request):
        """
        Generate a response in one piece.

        :param request: The request to answer
        :type request: LLMRequest
        :return: The complete response
        """
        try:
            answer = self._call_server(
                self.adapter.create, self._get_deadline(request), **self._build_arguments(request)
            )
        except self.request_errors as e:
            return self.response_class("", 0, error=self._report_error(e))

        self._warn_if_no_answer(answer.text, answer.finish_reason)
        output = self.response_class(
            answer.text,
            self.adapter.count_tokens(answer.usage),
            finish_reason=answer.finish_reason,
            cached_tokens=self.adapter.count_cached_tokens(answer.usage),
        )
        if self.send_raw_response:
            output.raw_response = answer.raw_response
        if self._send_usage_data():
            output.usage_data = answer.usage
        return output

    def _stream_response(self, request):
        """
        Generate a response and send every piece over the output channel as soon as it arrives.

        :param request: The request to answer
        :type request: LLMRequest
        :return: The complete response, so that a caller of request() does not have to collect the pieces
        """
        full_content = ""
        usage = None
        finish_reason = None
        error = None
        try:
            arguments = self._build_arguments(request)
            piece = None
            deadline = self._get_deadline(request)
            stream = self._call_server(self.adapter.open_stream, deadline, **arguments)
            for piece in self.adapter.read_stream(stream):
                if deadline is not None and time.monotonic() >= deadline:
                    # Without this the server keeps writing
                    stream.close()
                    raise TimeLimitError(TIME_LIMIT_PASSED)
                usage = piece.usage or usage
                finish_reason = piece.finish_reason or finish_reason
                if piece.text:
                    full_content += piece.text
                    self.output_message(
                        self._make_stream_message(
                            piece.text, full_content, usage, is_chunk=True, finish_reason=piece.finish_reason
                        )
                    )
            if piece is None:
                raise NoAnswerError(INVALID_ANSWER)
        except self.request_errors as e:
            error = self._report_error(e)

        self._warn_if_no_answer(full_content, finish_reason)
        final_response = self._make_stream_message(
            full_content, full_content, usage, is_chunk=False, finish_reason=finish_reason
        )
        final_response.error = error
        final_response.cached_tokens = self.adapter.count_cached_tokens(usage)
        # Also send the final response over the output channel, so that subscribers know the stream has ended
        self.output_message(final_response)
        return final_response

    def _make_stream_message(self, content, full_content, usage, is_chunk, finish_reason=None):
        """Create the message for one piece of a streamed response, or for the complete response at the end."""
        num_tokens = 0 if is_chunk else self.adapter.count_tokens(usage)
        message = self.response_class(content, num_tokens, finish_reason=finish_reason)
        message.is_stream_chunk = is_chunk
        message.full_response = full_content
        if self._send_usage_data():
            message.usage_data = usage
        return message

    def _get_models(self, request):
        """
        Ask the server which models it has.

        :param request: The request to answer
        :type request: AvailableModelsRequest
        :return: AvailableModels, with an empty list and an error if the server gives none
        """
        try:
            return AvailableModels(self._call_server(self.adapter.get_models, self._get_deadline(request)))
        except self.request_errors as e:
            return AvailableModels([], error=self._report_error(e))

    def _report_error(self, error):
        """
        Log why a request failed, and describe it for the application.

        The error does not leave the service as an exception, because that would stop the thread that answers requests.
        """
        if isinstance(error, self.adapter.key_errors):
            # The text of the server can have a part of the key in it
            reason = "The server does not accept the key"
        else:
            # An error page can be long
            reason = " ".join(self.adapter.describe_error(error).split())[:300]
            reason = reason.replace(self.adapter.api_key, "<key>")
        text = "{}: {}".format(type(error).__name__, reason)
        self.logger.error("The language model gave no complete answer. {}".format(text))
        return text

    def _warn_if_no_answer(self, text, finish_reason):
        """Explain a refusal, and an empty answer that a reasoning model gives when it runs out of tokens."""
        if finish_reason == "refusal":
            self.logger.warning("The model refused to answer, or to finish its answer.")
        if not text and finish_reason == "length":
            self.logger.warning(
                "The model reached max_tokens before it answered. Raise max_tokens or lower reasoning_effort."
            )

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
            return self._get_models(request)

        if not is_sic_instance(request, self.get_inputs()[0]):
            error = "Invalid request type: {}".format(type(request))
            self.logger.error(error)
            return SICFailureMessage(error)

        if getattr(request, "stream", False):
            return self._stream_response(request)
        return self._get_response(request)

    def _cleanup(self):
        try:
            adapter = getattr(self, "adapter", None)
            if adapter is not None:
                adapter.close()
        except Exception:
            pass


class LLM(SICConnector):
    """
    Connector for the SIC LLM Component.
    """
    component_class = LLMComponent
    component_group = "LLM"


@service_command
def main():
    """
    Run a ComponentManager that can start the LLM Component, called by 'run-llm'
    """
    LLMComponent.preload()
    SICComponentManager([LLMComponent], component_group="LLM")


if __name__ == "__main__":
    main()
