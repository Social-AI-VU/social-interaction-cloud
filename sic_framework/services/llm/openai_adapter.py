"""
Adapter for OpenAI and all servers with the same kind of API: OpenAI-compatible chat completions.
"""

from json import JSONDecodeError

import openai
from openai import APIConnectionError, APIError, AuthenticationError, InternalServerError, OpenAI, RateLimitError
from sic_framework.services.llm.adapter import INVALID_ANSWER, LLMAdapter, LLMAnswer, NoAnswerError

# Version 3 of the openai package uses httpx2 instead of httpx
if int(openai.__version__.split(".")[0]) >= 3:
    import httpx2 as httpx
else:
    import httpx


def read_text(content):
    """
    Take the text of an answer out of the content of a message.

    Some servers send a list of parts when the model reasons. Only the parts of type "text" are the answer. The other
    parts, such as the reasoning, must not reach the application, because a robot would say them.

    :param content: A string, a list of parts, or None
    :return: The text, empty if there is none
    """
    if isinstance(content, list):
        return "".join(part.get("text") or "" for part in content if part.get("type") == "text")
    return content or ""


class OpenAIAdapter(LLMAdapter):
    """Sends requests with the OpenAI client."""

    # The client does not turn everything into an APIError: a connection that breaks during a stream gives an httpx
    # error, and an answer that is not valid JSON a JSONDecodeError.
    request_errors = (APIError, httpx.HTTPError, JSONDecodeError)
    # A timeout is an APIConnectionError too
    retry_errors = (APIConnectionError, InternalServerError, RateLimitError)
    key_errors = (AuthenticationError,)

    def __init__(self, provider_settings, base_url, api_key, timeout):
        """
        :param provider_settings: The entry of the provider in PROVIDERS
        """
        self.provider_settings = provider_settings
        # The service tries again itself, because the client does not know a time limit for all attempts together
        super().__init__(OpenAI(base_url=base_url, api_key=api_key, timeout=timeout, max_retries=0), api_key)

    def load_client(self):
        # This takes about half a second. Reading these properties is enough: the first loads the code for chat, the
        # second looks up the system details that the client sends along with every request.
        self.client.chat.completions
        self.client.default_headers

    def build_arguments(self, messages, settings):
        self._check_no_reasoning(settings)
        arguments = {
            "model": settings["model"],
            "messages": messages,
            "temperature": settings["temp"],
            self.provider_settings.get("token_limit", "max_tokens"): settings["max_tokens"],
            "reasoning_effort": settings["reasoning_effort"],
            "response_format": settings["response_format"],
            "extra_body": settings["extra_body"],
        }
        # Leave out what is not set, because a server can reject a setting that is empty
        return {name: value for name, value in arguments.items() if value is not None}

    def _check_no_reasoning(self, settings):
        """Refuse the effort "none" if the server would silently use another one. In a study you must know that."""
        models = self.provider_settings.get("no_reasoning_models")
        if models is None or settings["reasoning_effort"] != "none":
            return
        # Google lists its models as models/NAME, and accepts the name with and without that
        if not settings["model"].split("/")[-1].startswith(models):
            raise NoAnswerError(
                "The server does not turn reasoning off for this model. Use reasoning_effort 'minimal' or 'low'"
            )

    def create(self, **arguments):
        response = self.client.chat.completions.create(**arguments)
        if not getattr(response, "choices", None):
            raise NoAnswerError(INVALID_ANSWER)
        choice = response.choices[0]
        return LLMAnswer(read_text(choice.message.content), choice.finish_reason, response.usage, response)

    def open_stream(self, **arguments):
        if self.provider_settings.get("stream_usage"):
            arguments["stream_options"] = {"include_usage": True}
        return self.client.chat.completions.create(stream=True, **arguments)

    def read_stream(self, stream):
        for chunk in stream:
            usage = getattr(chunk, "usage", None)
            if not chunk.choices:
                # The chunk with the usage at the end of a stream has no text
                yield LLMAnswer("", usage=usage)
                continue
            choice = chunk.choices[0]
            yield LLMAnswer(read_text(getattr(choice.delta, "content", None)), choice.finish_reason, usage)

    def get_models(self, **arguments):
        try:
            return [model.id for model in self.client.models.list(**arguments).data or []]
        except AttributeError:
            # The client itself fails like this if the server sends a web page
            raise NoAnswerError(INVALID_ANSWER)

    def count_tokens(self, usage):
        return usage.total_tokens if usage else 0

    def count_cached_tokens(self, usage):
        return getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", None)

    def describe_error(self, error):
        # Google puts its error in a list. The client cannot read that, and then only gives the status code.
        body = getattr(error, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], dict):
            details = body[0].get("error")
            if isinstance(details, dict) and details.get("message"):
                return "{} - {}".format(error, details["message"])
        return super().describe_error(error)
