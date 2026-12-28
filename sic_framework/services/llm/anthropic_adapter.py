"""
Adapter for the Claude models of Anthropic, which have their own kind of API: the Messages API.

Only import this module for a provider that uses it, because the package anthropic is an optional extra.
"""

from json import JSONDecodeError

import httpx2  # the anthropic package uses this instead of httpx
from anthropic import (
    Anthropic,
    APIConnectionError,
    APIError,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    OverloadedError,
    RateLimitError,
    ServiceUnavailableError,
)
from sic_framework.services.llm.adapter import INVALID_ANSWER, LLMAdapter, LLMAnswer, NoAnswerError

# The reasons that OpenAI has too get the same name, so that an application does not have to know the provider.
# Others, such as "refusal", keep the name that Anthropic gives them.
FINISH_REASONS = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",
    "model_context_window_exceeded": "length",
}

CACHE_MARKER = {"type": "ephemeral"}

NO_REASONING = {"type": "disabled"}


class AnthropicAdapter(LLMAdapter):
    """Sends requests with the Anthropic client. Usage data is a dict, so that an application can read it without it."""

    request_errors = (APIError, httpx2.HTTPError, JSONDecodeError)
    # A timeout is an APIConnectionError too. The last two are only an InternalServerError in newer versions of the client.
    retry_errors = (
        APIConnectionError, InternalServerError, RateLimitError, OverloadedError, ServiceUnavailableError
    )
    key_errors = (AuthenticationError,)

    def __init__(self, provider_settings, base_url, api_key, timeout):
        # The service tries again itself, because the client does not know a time limit for all attempts together
        super().__init__(Anthropic(base_url=base_url, api_key=api_key, timeout=timeout, max_retries=0), api_key)

    def build_arguments(self, messages, settings):
        if settings["temp"] is not None:
            # Say it here, because the client has no such argument at all
            raise NoAnswerError("Anthropic does not accept a temperature. Leave temp empty")
        if settings["max_tokens"] is None:
            raise NoAnswerError("Anthropic needs a limit for the answer. Set max_tokens")

        system = [{"type": "text", "text": msg["content"]} for msg in messages if msg["role"] == "system"]
        # Anthropic has a separate setting to turn reasoning off, and not an effort "none" as OpenAI has
        effort = settings["reasoning_effort"]
        no_reasoning = effort == "none"
        output_config = {
            "effort": None if no_reasoning else effort,
            "format": self._translate_response_format(settings["response_format"]),
        }
        arguments = {
            "model": settings["model"],
            "messages": [msg for msg in messages if msg["role"] != "system"],
            "max_tokens": settings["max_tokens"],
            "system": system,
            "thinking": NO_REASONING if no_reasoning else None,
            "output_config": {name: value for name, value in output_config.items() if value is not None},
            "extra_body": settings["extra_body"],
        }
        if settings["cache_prompt"]:
            if system:
                # The first system message is the fixed one of the configuration. The cache keeps it for every request.
                system[0]["cache_control"] = CACHE_MARKER
            # This one moves along with the end of the conversation
            arguments["cache_control"] = CACHE_MARKER
        # Leave out what is not set, because the server can reject a setting that is empty
        return {name: value for name, value in arguments.items() if value or name == "messages"}

    @staticmethod
    def _translate_response_format(response_format):
        """Translate the response_format of OpenAI, which LLMConf uses for all providers."""
        kind = (response_format or {}).get("type", "text")
        if kind == "text":
            return None
        if kind != "json_schema":
            raise NoAnswerError("Anthropic only accepts a response_format of the type json_schema")
        return {"type": "json_schema", "schema": response_format["json_schema"]["schema"]}

    @staticmethod
    def _translate_stop_reason(stop_reason):
        if stop_reason == "schema_enforcement_failed":
            raise NoAnswerError("The answer did not match the schema in response_format")
        return FINISH_REASONS.get(stop_reason, stop_reason)

    def _send(self, **arguments):
        try:
            return self.client.messages.create(**arguments)
        except BadRequestError as e:
            if arguments.get("thinking") == NO_REASONING and "thinking" in str(e):
                # Do not use another effort instead, because in a study you must know what the model did
                raise NoAnswerError(
                    "This model cannot turn reasoning off. Use reasoning_effort 'low' or another model ({})".format(e)
                )
            raise

    def create(self, **arguments):
        response = self._send(**arguments)
        if not hasattr(response, "content"):
            # The client gives the plain text of a web page
            raise NoAnswerError(INVALID_ANSWER)
        # The other blocks have the reasoning of the model
        text = "".join(block.text for block in response.content if block.type == "text")
        usage = response.usage.to_dict()
        return LLMAnswer(text, self._translate_stop_reason(response.stop_reason), usage, response)

    def open_stream(self, **arguments):
        return self._send(stream=True, **arguments)

    def read_stream(self, stream):
        usage = {}
        try:
            # The client hides the pings that the server sends while the model reasons. Without them the service could
            # not see that the application has stopped waiting, so read the events before the client filters them.
            for event in stream.raw_events(stream.response):
                data = event.json()
                text = ""
                stop_reason = None
                if event.event == "error":
                    raise NoAnswerError("{type}: {message}".format(**data["error"]))
                if event.event == "message_start":
                    usage = data["message"]["usage"]
                elif event.event == "content_block_delta":
                    # Only a text_delta has text. The others belong to the reasoning.
                    text = data["delta"].get("text", "")
                elif event.event == "message_delta":
                    stop_reason = self._translate_stop_reason(data["delta"].get("stop_reason"))
                    # These numbers are totals too, but not all of them are always there
                    usage = {**usage, **{name: value for name, value in data["usage"].items() if value is not None}}
                yield LLMAnswer(text, stop_reason, usage)
        finally:
            stream.close()

    def get_models(self, **arguments):
        # 1000 is the most that the server gives at once. The default is 20.
        return [model.id for model in self.client.models.list(limit=1000, **arguments).data]

    def count_tokens(self, usage):
        # input_tokens is only the part of the prompt that has nothing to do with the cache
        names = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
        return sum((usage or {}).get(name) or 0 for name in names)

    def count_cached_tokens(self, usage):
        return (usage or {}).get("cache_read_input_tokens")
