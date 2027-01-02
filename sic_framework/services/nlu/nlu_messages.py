"""
The messages of the NLU service.

They say what an application wants to know, and nothing about how a provider finds it.
"""

from sic_framework import SICConfMessage, SICMessage, SICRequest


class NLUConf(SICConfMessage):
    """
    Configuration of the NLU service. A request can name other settings for itself.

    :param provider: What finds the meaning. The service does not start without it. 'local' is the language model that
                     the machine running the service knows.
    :type provider: str
    :param model: Name of the model. None uses the model of the server, if it has exactly one.
    :type model: str
    """

    provider = None
    model = None

    def __init__(self, provider=None, model=None):
        super().__init__()
        self.provider = provider
        self.model = model


class NLURequest(SICRequest):
    """
    Ask what an answer means. The reply is an NLUResponse. Give intents, entities or both.

    :param text: What the person said
    :type text: str
    :param intents: The possible meanings, as {name: [examples]}. The list of examples can be empty.
    :type intents: dict[str, list[str]]
    :param entities: What to find in the text, as {name: description} for words that the person said, or as
                     {name: [allowed values]} to choose from a list
    :type entities: dict[str, str | list[str]]
    :param question: What the robot asked. A short answer often only has a meaning together with the question.
    :type question: str
    :param provider: The provider, or None for the one in the configuration
    :type provider: str
    :param model: The model, or None for the one in the configuration
    :type model: str
    """

    text = ""
    intents = None
    entities = None
    question = None
    provider = None
    model = None

    def __init__(self, text, intents=None, entities=None, question=None, provider=None, model=None):
        super().__init__()
        self.text = text
        self.intents = intents
        self.entities = entities
        self.question = question
        self.provider = provider
        self.model = model

    def __repr__(self):
        # SIC writes requests to its log, and what a person said must not be there
        return "NLURequest (content not shown)"


class NLUResponse(SICMessage):
    """
    What an answer means.

    :param intent: One of the names in the intents of the request, or None if nothing fits
    :type intent: str
    :param entities: The entities that were found, as {name: value}
    :type entities: dict[str, str]
    :param confidence: How sure the provider is, from 0 to 1. None if it cannot tell.
    :type confidence: float
    :param error: Why there is no result, or None if nothing went wrong. Without an error, an intent of None means that
                  the answer was not understood.
    :type error: str
    """

    intent = None
    entities = None
    confidence = None
    error = None

    def __init__(self, intent=None, entities=None, confidence=None, error=None):
        super().__init__()
        self.intent = intent
        self.entities = entities or {}
        self.confidence = confidence
        self.error = error

    def __repr__(self):
        return "NLUResponse (content not shown)"
