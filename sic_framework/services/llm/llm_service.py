"""
LLM service.

This service sends text prompts to a large language model and returns the generated responses. Where the
requests go is a setting in the configuration, the provider. See providers.py for the possible providers.
"""

import time
from json import JSONDecodeError

import httpx
from openai import APIConnectionError, APIError, AuthenticationError, InternalServerError, OpenAI, RateLimitError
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
from sic_framework.services.llm.providers import PROVIDERS, resolve_endpoint

# An application waits 100 seconds for a reply by default. The client would wait 10 minutes, and the service cannot
# answer another request in the meantime.
SERVER_TIMEOUT = 90  # seconds
MAX_RETRIES = 1
RETRY_DELAY = 0.5  # seconds

# Errors that can be gone at the next attempt. A timeout is an APIConnectionError too.
RETRY_ERRORS = (APIConnectionError, InternalServerError, RateLimitError)


class NoAnswerError(Exception):
    """There is no answer, but the client of the server does not see that as an error."""


class TimeLimitError(Exception):
    """The application does not wait for the answer anymore."""


INVALID_ANSWER = "The server gave no valid answer. Check the address of the server and the name of the model"

TIME_LIMIT_PASSED = "The application stopped waiting before the answer was complete"

# What can go wrong with a request. The client does not turn everything into an APIError: a connection that breaks
# during a stream gives an httpx error, and an answer that is not valid JSON a JSONDecodeError.
REQUEST_ERRORS = (APIError, httpx.HTTPError, JSONDecodeError, NoAnswerError, TimeLimitError)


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
        self.provider_settings = PROVIDERS[provider]
        # _call_server tries again itself, because the client does not know a time limit for all attempts together
        self.client = OpenAI(base_url=base_url, api_key=api_key, timeout=SERVER_TIMEOUT, max_retries=0)
        self._load_client()

    def _load_client(self):
        """
        Let the client load now what it otherwise loads at the first request, so that the first answer is not slower.

        This takes about half a second and sends nothing to the server.
        """
        # Reading these properties is enough: the first loads the code for chat, the second looks up the system details
        # that the client sends along with every request.
        self.client.chat.completions
        self.client.default_headers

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

    def _build_completion_kwargs(self, request):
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

        kwargs = {
            "model": setting("model"),
            "messages": self._build_messages(request),
            "temperature": temp if temp is not None else self.default_temp,
            self.provider_settings.get("token_limit", "max_tokens"): setting("max_tokens"),
            "reasoning_effort": reasoning_effort,
            "response_format": setting("response_format"),
            "extra_body": self._get_param("extra_body"),
        }
        # Leave out what is not set, because a server can reject a setting that is empty
        return {name: value for name, value in kwargs.items() if value is not None}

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
        Call a function of the client, and try again after an error that can be temporary.

        :param function: The function to call, such as self.client.models.list
        :param deadline: When all attempts together must be finished, or None
        :param kwargs: The arguments of the function
        """
        for retries_left in range(MAX_RETRIES, -1, -1):
            if deadline is not None:
                kwargs["timeout"] = min(SERVER_TIMEOUT, self._get_time_left(deadline))
            try:
                return function(**kwargs)
            except RETRY_ERRORS:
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
            response = self._call_server(
                self.client.chat.completions.create, self._get_deadline(request), **self._build_completion_kwargs(request)
            )
            if not getattr(response, "choices", None):
                raise NoAnswerError(INVALID_ANSWER)
        except REQUEST_ERRORS as e:
            return self.response_class("", 0, error=self._report_error(e))

        num_tokens = response.usage.total_tokens if response.usage else 0
        choice = response.choices[0]
        text = choice.message.content or ""
        self._warn_if_no_answer(text, choice.finish_reason)
        output = self.response_class(
            text, num_tokens, finish_reason=choice.finish_reason, cached_tokens=self._count_cached_tokens(response.usage)
        )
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
        full_content = ""
        usage = None
        finish_reason = None
        error = None
        try:
            kwargs = self._build_completion_kwargs(request)
            if self.provider_settings.get("stream_usage"):
                kwargs["stream_options"] = {"include_usage": True}
            chunk = None
            deadline = self._get_deadline(request)
            stream = self._call_server(self.client.chat.completions.create, deadline, stream=True, **kwargs)
            for chunk in stream:
                if deadline is not None and time.monotonic() >= deadline:
                    # Without this the server keeps writing
                    stream.close()
                    raise TimeLimitError(TIME_LIMIT_PASSED)
                usage = getattr(chunk, "usage", None) or usage
                if not chunk.choices:
                    # The chunk with the usage at the end of a stream has no text
                    continue
                choice = chunk.choices[0]
                finish_reason = choice.finish_reason or finish_reason
                content = getattr(choice.delta, "content", None)
                if content:
                    full_content += content
                    self.output_message(
                        self._make_stream_message(
                            content, full_content, usage, is_chunk=True, finish_reason=choice.finish_reason
                        )
                    )
            if chunk is None:
                raise NoAnswerError(INVALID_ANSWER)
        except REQUEST_ERRORS as e:
            error = self._report_error(e)

        self._warn_if_no_answer(full_content, finish_reason)
        final_response = self._make_stream_message(
            full_content, full_content, usage, is_chunk=False, finish_reason=finish_reason
        )
        final_response.error = error
        final_response.cached_tokens = self._count_cached_tokens(usage)
        # Also send the final response over the output channel, so that subscribers know the stream has ended
        self.output_message(final_response)
        return final_response

    def _make_stream_message(self, content, full_content, usage, is_chunk, finish_reason=None):
        """Create the message for one piece of a streamed response, or for the complete response at the end."""
        num_tokens = usage.total_tokens if usage and not is_chunk else 0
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
            models = self._call_server(self.client.models.list, self._get_deadline(request))
            return AvailableModels([model.id for model in models.data or []])
        except AttributeError:
            # The client itself fails like this if the server sends a web page
            error = NoAnswerError(INVALID_ANSWER)
        except REQUEST_ERRORS as e:
            error = e
        return AvailableModels([], error=self._report_error(error))

    def _report_error(self, error):
        """
        Log why a request failed, and describe it for the application.

        The error does not leave the service as an exception, because that would stop the thread that answers requests.
        """
        if isinstance(error, AuthenticationError):
            # The text of the server can have a part of the key in it
            reason = "The server does not accept the key"
        else:
            # An error page can be long
            reason = " ".join(str(error).split())[:300]
            reason = reason.replace(self.client.api_key, "<key>")
        text = "{}: {}".format(type(error).__name__, reason)
        self.logger.error("The language model gave no complete answer. {}".format(text))
        return text

    def _warn_if_no_answer(self, text, finish_reason):
        """Explain an empty answer that a reasoning model gives when it runs out of tokens."""
        if not text and finish_reason == "length":
            self.logger.warning(
                "The model reached max_tokens before it answered. Raise max_tokens or lower reasoning_effort."
            )

    @staticmethod
    def _count_cached_tokens(usage):
        """Read how much of the prompt came from the cache. None if the server does not tell, which is not 0."""
        return getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", None)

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
