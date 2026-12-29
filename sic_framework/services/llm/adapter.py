"""
What the LLM service needs from the client of a server.

The service itself does not know which client it uses. An adapter translates the settings of a request to the
arguments of its client, and the answers back.
"""


class NoAnswerError(Exception):
    """There is no answer, but the client of the server does not see that as an error."""


INVALID_ANSWER = "The server gave no valid answer. Check the address of the server and the name of the model"


class LLMAnswer:
    """An answer in one piece, or one piece of a stream."""

    def __init__(self, text, finish_reason=None, usage=None, raw_response=None):
        """
        :param text: The text, empty if this piece of the stream has none
        :param finish_reason: Why the model stopped, or None if it did not stop yet
        :param usage: The usage data in the form of the client, or None if the server did not send it
        :param raw_response: The complete response of the client
        """
        self.text = text
        self.finish_reason = finish_reason
        self.usage = usage
        self.raw_response = raw_response


class LLMAdapter:
    """
    Base class of the adapters.

    create, open_stream and get_models each send one request. They accept a timeout in seconds, and leave trying
    again to the service.
    """

    # Errors that a request can give
    request_errors = ()
    # The request errors that can be gone at the next attempt
    retry_errors = ()
    # The request errors that mean that the server does not accept the key
    key_errors = ()

    def __init__(self, client, api_key):
        self.client = client
        self.api_key = api_key
        self.load_client()

    def load_client(self):
        """
        Let the client load now what it otherwise loads at the first request, so that the first answer is not slower.

        This sends nothing to the server.
        """

    def build_arguments(self, messages, settings):
        """
        Construct the arguments of create and open_stream.

        :param messages: The chat messages, as a list of {"role": ..., "content": ...}
        :param settings: Dict with the settings of LLMConf and LLMRequest. A setting that is not set is None.
        :raises NoAnswerError: If the server cannot answer with these settings
        """
        raise NotImplementedError

    def create(self, **arguments):
        """Ask for an answer in one piece, and return it as an LLMAnswer."""
        raise NotImplementedError

    def open_stream(self, **arguments):
        """Ask for an answer in pieces, and return the stream of the client. It has a close method."""
        raise NotImplementedError

    def read_stream(self, stream):
        """Give an LLMAnswer for everything that arrives, also without text, so that the service can watch the time."""
        raise NotImplementedError

    def get_models(self, **arguments):
        """Return the names of the models on the server."""
        raise NotImplementedError

    def count_tokens(self, usage):
        """Return the number of tokens of the prompt and the answer together."""
        raise NotImplementedError

    def count_cached_tokens(self, usage):
        """Read how much of the prompt came from the cache. None if the server does not tell, which is not 0."""
        raise NotImplementedError

    def describe_error(self, error):
        """Return the reason of one of the request_errors as text."""
        return str(error)

    def close(self):
        self.client.close()
