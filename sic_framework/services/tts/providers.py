"""
The places where the TTS service can send its requests, called providers.
"""

import os
from urllib.parse import urlsplit

# To add a provider, add an entry here.
#   base_url_env:  environment variable of the service that holds the address, which ends in /v1.
#   api_key_env:   environment variable of the service that holds the key. The server may not need one.
#   speech_tags:   True if the model understands tags such as <|emotion:amusement|>. They are removed for the others,
#                  because those read them aloud.
PROVIDERS = {
    "local": {
        "base_url_env": "LOCAL_TTS_URL",
        "api_key_env": "LOCAL_MODEL_KEY",
        "speech_tags": True,
    },
}


def resolve_endpoint(provider, environ=None):
    """
    Find the address and the key of the server of a provider.

    A key only ever goes to the server of its own provider.

    :param provider: One of the names in PROVIDERS
    :type provider: str
    :param environ: The environment variables of the service, os.environ by default
    :type environ: dict
    :return: Tuple of (base_url, api_key). The key is None if there is none.
    :rtype: tuple[str, str]
    :raises ValueError: If the provider is unknown, or its address is missing or wrong
    """
    environ = os.environ if environ is None else environ

    if provider not in PROVIDERS:
        raise ValueError(
            "Unknown TTS provider {!r}. Set provider in TTSConf to one of: {}".format(provider, ", ".join(PROVIDERS))
        )
    settings = PROVIDERS[provider]

    variable = settings["base_url_env"]
    base_url = environ.get(variable, "").strip()
    if not base_url:
        raise ValueError(
            "This machine has no {} speech server: {} is not set. "
            "Connect to a machine that has one with ip=...".format(provider, variable)
        )
    if not _is_web_address(base_url):
        raise ValueError("{} is not a web address such as http://127.0.0.1:8000/v1".format(variable))

    return base_url, environ.get(settings["api_key_env"], "").strip() or None


def _is_web_address(url):
    """Check the address here, because the error is clearer than that of a failed request."""
    try:
        parts = urlsplit(url)
        parts.port  # raises an error if it is not a number
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname)
