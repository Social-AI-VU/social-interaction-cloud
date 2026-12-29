from sic_framework import SICConfMessage, SICMessage, SICRequest

# The model of a GPTConf that does not name one
DEFAULT_GPT_MODEL = "gpt-6-luna"


class LLMConf(SICConfMessage):
    """
    Configuration message for LLM service.

    This configuration class contains all the parameters needed to initialize and configure
    an LLM service. It includes authentication credentials, model selection,
    and various parameters that control the behavior of the language model.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        temp: float | None = None,
        max_tokens: int = 100,
        system_message: str = "",
        return_usage_data: bool = False,
        response_format: dict | None = None,
        provider: str | None = None,
        base_url: str | None = None,
        extra_body: dict | None = None,
        reasoning_effort: str | None = None,
        cache_prompt: bool = False,
    ):
        """
        :param api_key: Your secret API key for authentication. Leave it empty to use the key on the machine
                        that runs the service. The 'local' provider does not accept a key here.
        :param model: LLM model to use (availability depends on exact LLM service)
        :param temp: Temperature parameter controlling randomness (0.0 = deterministic, 1.0 = very random).
                     None uses the default of the model. Some reasoning models reject any other value, and
                     the 'anthropic' provider accepts none at all.
        :param max_tokens: Maximum number of tokens in the model's response. For a reasoning model this includes
                           the tokens it uses to reason, so a low limit can give an empty answer.
        :param system_message: System message that sets the behavior/context for the LLM
        :param return_usage_data: Boolean flag to output usage data
        :param response_format: Optional OpenAI response_format dict used as a default
        :param provider: Where requests go: 'local' (a server that the machine running the service knows),
                         'openai', 'anthropic', 'google' (the Gemini models), 'mistral', 'mistral-eu' (processes requests
                         in Europe), 'nebula', 'nebula-try' (for a trial account), 'huggingface' or 'custom' (the server
                         in base_url)
        :param base_url: Address of an OpenAI-compatible server. Only for the 'custom' provider.
        :param extra_body: Model-specific options passed to the server as-is,
                           for example {"chat_template_kwargs": {"enable_thinking": False}}
        :param reasoning_effort: How much a reasoning model reasons before it answers, for example 'none', 'low' or
                                 'medium'. The possible values depend on the model. None uses its default.
                                 'none' turns reasoning off for 'openai', 'anthropic' and 'mistral', if the model
                                 allows that.
        :param cache_prompt: True lets Anthropic remember the start of the prompt for the next request. Only the
                             'anthropic' provider uses this. Other servers decide themselves what they remember.
        """
        super().__init__()
        self.api_key = api_key
        self.model = model
        self.temp = temp
        self.max_tokens = max_tokens
        self.system_message = system_message
        self.return_usage_data = return_usage_data
        self.response_format = response_format
        self.provider = provider
        self.base_url = base_url
        self.extra_body = extra_body
        self.reasoning_effort = reasoning_effort
        self.cache_prompt = cache_prompt


class GPTConf(LLMConf):
    """
    Configuration message for OpenAI GPT service.

    This configuration class contains all the parameters needed to initialize and configure
    the OpenAI GPT service. It includes authentication credentials, model selection,
    and various parameters that control the behavior of the language model.

    Deprecated: will be removed in SIC 3.0. Use LLMConf(provider="openai") instead.

    Available models can be found at: https://platform.openai.com/docs/models
    For API key setup, see: https://platform.openai.com/docs/quickstart
    """

    def __init__(
        self,
        openai_key=None,
        model=None,
        temp=None,
        max_tokens=100,
        system_message="",
        return_usage_data: bool = False,
        response_format: dict | None = None,
        reasoning_effort: str | None = None,
    ):
        """
        :param openai_key: Your secret OpenAI API key for authentication. Leave it empty to use OPENAI_API_KEY
                           on the machine that runs the service.
        :type openai_key: str or None
        :param model: OpenAI model to use, DEFAULT_GPT_MODEL if empty
        :type model: str or None
        :param temp: Temperature parameter controlling randomness (0.0 = deterministic, 1.0 = very random).
                     If empty, the default model uses its own default and any other model uses 0.7.
        :type temp: float or None
        :param max_tokens: Maximum number of tokens in the model's response
        :type max_tokens: int
        :param system_message: System message that sets the behavior/context for the LLM
        :type system_message: str
        :param return_usage_data: Boolean flag to output usage data
        :param response_format: Optional OpenAI response_format dict used as a default
        :type return_usage_data: bool
        :param reasoning_effort: How much the model reasons before it answers. If empty, the default model does not
                                 reason and any other model uses its own default.
        """
        if model in (None, DEFAULT_GPT_MODEL):
            model = DEFAULT_GPT_MODEL
            # This model reasons by default. That is slow in a conversation, and uses up a low max_tokens.
            if reasoning_effort is None:
                reasoning_effort = "none"
        elif temp is None:
            # The default from before DEFAULT_GPT_MODEL, for existing applications that name their model
            temp = 0.7

        super().__init__(
            openai_key,
            model,
            temp,
            max_tokens,
            system_message,
            return_usage_data,
            response_format=response_format,
            provider="openai",
            reasoning_effort=reasoning_effort,
        )


class LLMResponse(SICMessage):
    """
    Response message containing the output from the LLM model.

    This message class encapsulates the response generated by the LLM service,
    including both the text content and metadata.
    """

    def __init__(self, response: str, num_tokens: int, usage_data: dict = None, finish_reason: str | None = None,
                 error: str | None = None, cached_tokens: int | None = None):
        """
        :param response: The actual text response generated by the LLM model
        :param num_tokens: Total number of tokens used in the request (prompt + response)
        :param usage_data: Additional information about the usage of the model
        :param finish_reason: Why the model stopped, for example 'stop' at the end of its answer, or 'length' if
                              max_tokens cut it off, or 'refusal' if a Claude model did not want to answer
        :param error: Why there is no complete answer, or None if nothing went wrong. The response text is then empty,
                      or the part of a stream that did arrive.
        :param cached_tokens: How many tokens of the prompt came from the cache of the server, or None if the server
                              does not tell
        """
        super().__init__()
        self.response = response
        self.num_tokens = num_tokens
        self.usage_data = usage_data
        self.finish_reason = finish_reason
        self.error = error
        self.cached_tokens = cached_tokens


class GPTResponse(LLMResponse):
    """OpenAI-specific LLM response."""


class LLMRequest(SICRequest):
    """
    Request message for sending prompts to an LLM model.

    This request class supports conversation context through context_messages and
    allows fine-tuning of model parameters for specific requests.
    """

    def __init__(
        self,
        prompt: str = "",
        context_messages: list[str] | None = None,
        system_message: str | None = None,
        model: str | None = None,
        temp: float | None = None,
        max_tokens: int | None = None,
        response_format: dict | None = None,
        stream: bool = False,
        role_messages: list[dict] | None = None,
        reasoning_effort: str | None = None,
    ):
        """  
        :param prompt: The main text prompt to send to the LLM model
        :param context_messages: Optional list of previous messages to provide conversation context
        :param system_message: Optional system message to set the behavior/context for the AI assistant
        :param model: Optional model override (if None, uses service default from GPTConf)
        :param temp: Optional temperature override (if None, uses service default from GPTConf)
        :param max_tokens: Optional max tokens override (if None, uses service default from GPTConf)
        :param reasoning_effort: Optional reasoning effort override (if None, uses the one in the configuration, except
                                 when this request names another model)
        """
        super().__init__()
        self.prompt = prompt
        self.context_messages = context_messages or []
        self.system_message = system_message
        self.model = model
        self.temp = temp
        self.max_tokens = max_tokens
        self.response_format = response_format
        self.stream = stream
        self.role_messages = role_messages or []
        self.reasoning_effort = reasoning_effort


class GPTRequest(LLMRequest):
    """OpenAI-specific LLM request."""


class AvailableModelsRequest(SICRequest):
    """
    Request message for getting all available models of the LLM service.
    """


class AvailableModels(SICMessage):
    """
    All available models of the LLM service.
    """
    def __init__(self, models: list[str] = None, error: str | None = None):
        """
        param models: list of available models of the LLM service.
        param error: why the list is empty, or None if nothing went wrong.
        """
        super().__init__()
        self.models = models
        self.error = error
