"""Check where the LLM service sends its requests, and which key it uses there."""

import unittest

from sic_framework.services.llm.providers import PROVIDERS, resolve_endpoint

NEBULA_URL = "https://nebula.cs.vu.nl/api/"
ENVIRON = {
    "LOCAL_LLM_URL": "http://box:8000/v1",
    "LOCAL_MODEL_KEY": "local-key",
    "OPENAI_API_KEY": "openai-env-key",
    "NEBULA_API_KEY": "nebula-env-key",
}


class ResolveEndpointTests(unittest.TestCase):
    def test_address_and_key(self):
        cases = [
            # provider, conf values, environment, expected (base_url, api_key)
            ("local", {}, ENVIRON, ("http://box:8000/v1", "local-key")),
            ("local", {}, {"LOCAL_LLM_URL": "http://box:8000/v1"}, ("http://box:8000/v1", "EMPTY")),
            ("openai", {"api_key": "conf-key"}, ENVIRON, (None, "conf-key")),
            ("openai", {}, ENVIRON, (None, "openai-env-key")),
            ("nebula", {"api_key": "conf-key"}, ENVIRON, (NEBULA_URL, "conf-key")),
            ("nebula", {}, ENVIRON, (NEBULA_URL, "nebula-env-key")),
            ("custom", {"base_url": "http://x/v1", "api_key": "conf-key"}, ENVIRON, ("http://x/v1", "conf-key")),
            ("custom", {"base_url": "http://x/v1"}, ENVIRON, ("http://x/v1", "EMPTY")),
        ]
        for provider, conf, environ, expected in cases:
            with self.subTest(provider=provider, conf=conf):
                self.assertEqual(resolve_endpoint(provider, environ=environ, **conf), expected)

    def test_errors(self):
        cases = [
            # provider, conf values, environment, text in the error
            ("local", {}, {}, "LOCAL_LLM_URL is not set. Connect to a machine that has one with ip="),
            ("local", {"base_url": "http://x"}, ENVIRON, "leave base_url and api_key empty"),
            ("local", {"api_key": "conf-key"}, ENVIRON, "leave base_url and api_key empty"),
            ("openai", {}, {}, "OPENAI_API_KEY"),
            ("openai", {"api_key": "conf-key", "base_url": "http://x"}, ENVIRON, "'custom'"),
            ("nebula", {}, {}, "NEBULA_API_KEY"),
            ("nebula", {"api_key": "conf-key", "base_url": "http://x"}, ENVIRON, "'custom'"),
            ("custom", {}, ENVIRON, "needs the address"),
        ]
        for provider, conf, environ, text in cases:
            with self.subTest(provider=provider, conf=conf):
                with self.assertRaises(ValueError) as caught:
                    resolve_endpoint(provider, environ=environ, **conf)
                self.assertIn(text, str(caught.exception))
                self.assertNotIn("conf-key", str(caught.exception))

    def test_unknown_provider_lists_the_possible_names(self):
        for provider in (None, "", "OpenAI", "something"):
            with self.subTest(provider=provider):
                with self.assertRaises(ValueError) as caught:
                    resolve_endpoint(provider, environ=ENVIRON)
                for name in PROVIDERS:
                    self.assertIn(name, str(caught.exception))

    def test_local_key_never_goes_to_another_provider(self):
        environ = {"LOCAL_LLM_URL": "http://box:8000/v1", "LOCAL_MODEL_KEY": "local-key"}
        for provider in PROVIDERS:
            if provider == "local":
                continue
            base_url = "http://x/v1" if provider == "custom" else None
            for api_key in (None, "conf-key"):
                with self.subTest(provider=provider, api_key=api_key):
                    try:
                        endpoint = resolve_endpoint(provider, base_url, api_key, environ)
                    except ValueError as error:
                        self.assertNotIn("local-key", str(error))
                    else:
                        self.assertNotIn("local-key", endpoint)


if __name__ == "__main__":
    unittest.main()
