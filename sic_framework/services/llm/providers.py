"""
The places where the LLM service can send its requests, called providers.

Most providers offer the same kind of API: OpenAI-compatible chat completions. They differ in the
address of the server and in the key that belongs to it. Anthropic has its own kind of API.
"""

import os

# Some servers do not check the key, but the OpenAI client refuses to start without one.
NO_KEY = "EMPTY"

# To add a provider, add an entry here. The rules that use these fields are in resolve_endpoint().
#   adapter:       "anthropic" for the API of Anthropic. All others are OpenAI-compatible.
#   base_url:      fixed address of the server. None means the default of the client.
#   base_url_env:  environment variable of the service that holds the address.
#   base_url_conf: True if the application gives the address in its configuration.
#   api_key_env:   environment variable of the service that holds the key.
#   api_key_conf:  True if the application may give the key in its configuration.
#   key_required:  True if the service must not start without a key.
#   token_limit:   name of the setting that limits the length of an answer, "max_tokens" by default.
#   no_reasoning_models: start of the names of the models that can turn reasoning off. The effort "none" gives an error
#                  for all others. Only needed if the server accepts "none" but then uses another effort.
#   stream_usage:  True if the server can send the number of tokens at the end of a stream.
PROVIDERS = {
    "local": {
        "base_url_env": "LOCAL_LLM_URL",
        "api_key_env": "LOCAL_MODEL_KEY",
        "stream_usage": True,
    },
    "openai": {
        "base_url": None,
        "api_key_env": "OPENAI_API_KEY",
        "api_key_conf": True,
        "key_required": True,
        # Reasoning models of OpenAI can reject max_tokens
        "token_limit": "max_completion_tokens",
        "stream_usage": True,
    },
    "anthropic": {
        "adapter": "anthropic",
        "base_url": None,
        "api_key_env": "ANTHROPIC_API_KEY",
        "api_key_conf": True,
        "key_required": True,
    },
    # The Gemini models
    "google": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "api_key_env": "GEMINI_API_KEY",
        "api_key_conf": True,
        "key_required": True,
        # For Gemini 3 and 4, Google changes "none" to "minimal" without telling, and some of them then still reason
        "no_reasoning_models": ("gemini-2.5", "gemma-"),
        "stream_usage": True,
    },
    "nebula": {
        "base_url": "https://pro.nebula.cs.vu.nl/api/",
        "api_key_env": "NEBULA_API_KEY",
        "api_key_conf": True,
        "key_required": True,
    },
    # The server for trial accounts of Nebula
    "nebula-try": {
        "base_url": "https://try.nebula.cs.vu.nl/api/",
        "api_key_env": "NEBULA_API_KEY",
        "api_key_conf": True,
        "key_required": True,
    },
    "huggingface": {
        "base_url": "https://router.huggingface.co/v1",
        "api_key_env": "HF_TOKEN",
        "api_key_conf": True,
        "key_required": True,
        "stream_usage": True,
    },
    "mistral": {
        "base_url": "https://api.mistral.ai/v1",
        "api_key_env": "MISTRAL_API_KEY",
        "api_key_conf": True,
        "key_required": True,
        "stream_usage": True,
    },
    # Processes requests in the EU and EFTA countries only. Its models and prices differ
    "mistral-eu": {
        "base_url": "https://api.eu.mistral.ai/v1",
        "api_key_env": "MISTRAL_API_KEY",
        "api_key_conf": True,
        "key_required": True,
        "stream_usage": True,
    },
    "custom": {
        "base_url_conf": True,
        "api_key_conf": True,
    },
}


def resolve_endpoint(provider, base_url=None, api_key=None, environ=None):
    """
    Find the address and the key for the client of the provider.

    A key from the environment of the service only ever goes to the server of its own provider.

    :param provider: One of the names in PROVIDERS
    :param base_url: The address in the configuration of the application, if any
    :param api_key: The key in the configuration of the application, if any
    :param environ: The environment variables of the service, os.environ by default
    :return: Tuple of (base_url, api_key)
    :raises ValueError: If the provider is unknown, or its settings are missing or not allowed
    """
    environ = os.environ if environ is None else environ

    if provider not in PROVIDERS:
        raise ValueError(
            "Unknown LLM provider {!r}. Set provider in LLMConf to one of: {}".format(
                provider, ", ".join(PROVIDERS)
            )
        )
    settings = PROVIDERS[provider]

    if not settings.get("api_key_conf") and (base_url or api_key):
        raise ValueError(
            "provider '{}' takes its address and key from the machine that runs the service, "
            "so leave base_url and api_key empty".format(provider)
        )
    if not settings.get("base_url_conf") and base_url:
        raise ValueError(
            "provider '{}' has a fixed address, so leave base_url empty. "
            "Use provider 'custom' for another server".format(provider)
        )

    return (
        _find_base_url(provider, settings, base_url, environ),
        _find_api_key(provider, settings, api_key, environ),
    )


def _find_base_url(provider, settings, base_url, environ):
    """Take the address from the configuration, the environment or the table."""
    if settings.get("base_url_conf"):
        if not base_url:
            raise ValueError("provider '{}' needs the address of the server in base_url".format(provider))
        return base_url

    variable = settings.get("base_url_env")
    if variable:
        if not environ.get(variable):
            raise ValueError(
                "This machine has no {} LLM: {} is not set. "
                "Connect to a machine that has one with ip=...".format(provider, variable)
            )
        return environ[variable]

    return settings["base_url"]


def _find_api_key(provider, settings, api_key, environ):
    """Take the key from the configuration, or else from the variable that belongs to this provider."""
    variable = settings.get("api_key_env")
    key = api_key or (environ.get(variable) if variable else None)
    if key:
        return key
    if settings.get("key_required"):
        raise ValueError(
            "provider '{}' needs a key. Set api_key in the configuration, "
            "or set {} on the machine that runs the service".format(provider, variable)
        )
    return NO_KEY
