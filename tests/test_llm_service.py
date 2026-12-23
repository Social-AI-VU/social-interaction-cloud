"""
Check what the LLM service and its aliases send to the server and return to the application.

The components are created with SICService.__init__ replaced, as in test_voice_detection.py. That skips
Redis and leaves only the configuration and the logger. The OpenAI client is replaced as well.
"""

import os
import pickle
import unittest
from types import SimpleNamespace
from unittest import mock

try:
    from sic_framework.core.message_python2 import SICFailureMessage, SICRequest
    from sic_framework.core.service_python2 import SICService
    from sic_framework.services.llm import (
        AvailableModelsRequest,
        GPTConf,
        GPTRequest,
        GPTResponse,
        LLMComponent,
        LLMConf,
        LLMRequest,
        LLMResponse,
    )
    from sic_framework.services.llm.nebula import NebulaComponent
    from sic_framework.services.llm.openai_gpt import GPTComponent
except ImportError as e:  # pragma: no cover
    raise unittest.SkipTest("llm extra not installed: {}".format(e))

USAGE = SimpleNamespace(total_tokens=12)


def full_response(text):
    choice = SimpleNamespace(message=SimpleNamespace(content=text))
    return SimpleNamespace(choices=[choice], usage=USAGE)


def stream_chunk(text, usage=None):
    choice = SimpleNamespace(delta=SimpleNamespace(content=text), finish_reason=None)
    return SimpleNamespace(choices=[choice], usage=usage)


def older_conf(conf):
    """Remove the settings that a configuration made by an older SIC version does not have."""
    for name in ("provider", "base_url", "extra_body"):
        delattr(conf, name)
    return pickle.loads(pickle.dumps(conf))


class LLMServiceTestCase(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("sic_framework.services.llm.llm_service.OpenAI")
        self.openai = patcher.start()
        self.addCleanup(patcher.stop)
        self.create = self.openai.return_value.chat.completions.create
        self.create.return_value = full_response("Hello")

        # The keys and addresses on the machine that runs the tests must not matter
        patcher = mock.patch.dict(os.environ, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def make_component(self, component_class, conf):
        def fake_init(component, *args, **kwargs):
            component.params = conf
            component.logger = mock.Mock()

        with mock.patch.object(SICService, "__init__", fake_init):
            component = component_class()
        component.output_message = mock.Mock()
        return component

    def make_llm(self, **conf):
        conf = {"provider": "custom", "base_url": "http://x/v1", "model": "a-model", **conf}
        return self.make_component(LLMComponent, LLMConf(**conf))

    def sent_messages(self, component):
        return [call.args[0] for call in component.output_message.call_args_list]


class RequestTests(LLMServiceTestCase):
    def test_settings_in_the_configuration_are_used(self):
        response_format = {"type": "json_object"}
        llm = self.make_llm(temp=0.2, max_tokens=60, response_format=response_format)

        reply = llm.on_request(LLMRequest(prompt="Hi"))

        self.create.assert_called_once_with(
            model="a-model",
            messages=[{"role": "user", "content": "Hi"}],
            temperature=0.2,
            max_tokens=60,
            response_format=response_format,
        )
        self.assertIs(type(reply), LLMResponse)
        self.assertEqual((reply.response, reply.num_tokens), ("Hello", 12))

    def test_settings_in_the_request_go_first(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.create.reset_mock()
                self.create.return_value = [] if stream else full_response("Hello")
                llm = self.make_llm(temp=0.7, max_tokens=100)

                # A temperature of 0 is a valid setting and not the same as no setting
                llm.on_request(LLMRequest("Hi", model="other", temp=0, max_tokens=5, stream=stream))

                kwargs = self.create.call_args.kwargs
                self.assertEqual(kwargs["temperature"], 0)
                self.assertEqual(kwargs["max_tokens"], 5)
                self.assertEqual(kwargs["model"], "other")

    def test_extra_body_is_only_sent_when_set(self):
        extra_body = {"chat_template_kwargs": {"enable_thinking": False}}
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.create.return_value = [] if stream else full_response("Hello")
                request = LLMRequest("Hi", stream=stream)

                self.make_llm(extra_body=extra_body).on_request(request)
                self.assertEqual(self.create.call_args.kwargs["extra_body"], extra_body)

                self.make_llm().on_request(request)
                self.assertNotIn("extra_body", self.create.call_args.kwargs)

    def test_message_order(self):
        request = dict(
            prompt="now",
            system_message="request system",
            role_messages=[{"role": "assistant", "content": "before"}, "not a chat message"],
            context_messages=["context", {"role": "assistant", "content": "answer"}],
        )
        system = ["conf system", "request system"]
        rest = ["context", "answer", "now"]

        self.make_llm(system_message="conf system").on_request(LLMRequest(**request))
        self.assertEqual(self.sent_contents(), system + ["before"] + rest)

        gpt = self.make_component(GPTComponent, GPTConf("key", system_message="conf system"))
        gpt.on_request(GPTRequest(**request))
        self.assertEqual(self.sent_contents(), ["before"] + system + rest)

    def sent_contents(self):
        return [message["content"] for message in self.create.call_args.kwargs["messages"]]

    def test_usage_data_is_only_returned_when_asked_for(self):
        self.assertIsNone(self.make_llm().on_request(LLMRequest("Hi")).usage_data)
        self.assertIs(self.make_llm(return_usage_data=True).on_request(LLMRequest("Hi")).usage_data, USAGE)

    def test_available_models(self):
        models = self.openai.return_value.models.list.return_value
        models.data = [SimpleNamespace(id="one"), SimpleNamespace(id="two")]

        reply = self.make_llm().on_request(AvailableModelsRequest())

        self.assertEqual(reply.models, ["one", "two"])

    def test_invalid_request(self):
        self.assertIsInstance(self.make_llm().on_request(SICRequest()), SICFailureMessage)
        self.create.assert_not_called()


class StreamTests(LLMServiceTestCase):
    def check_stream(self, component, request, response_class):
        self.create.return_value = [stream_chunk("Hel"), stream_chunk(None), stream_chunk("lo", USAGE)]

        reply = component.on_request(request)

        self.assertIs(self.create.call_args.kwargs["stream"], True)
        first, second, final = self.sent_messages(component)
        self.assertEqual([first.response, second.response, final.response], ["Hel", "lo", "Hello"])
        self.assertEqual([first.full_response, second.full_response], ["Hel", "Hello"])
        self.assertEqual(
            [message.is_stream_chunk for message in (first, second, final)], [True, True, False]
        )
        self.assertIs(final, reply)
        self.assertEqual(reply.num_tokens, 12)
        for message in (first, second, final):
            self.assertIs(type(message), response_class)

    def test_llm_streams_chunks_and_returns_the_complete_response(self):
        self.check_stream(self.make_llm(), LLMRequest("Hi", stream=True), LLMResponse)

    def test_gpt_streams_gpt_responses(self):
        gpt = self.make_component(GPTComponent, GPTConf("key"))
        self.check_stream(gpt, GPTRequest("Hi", stream=True), GPTResponse)

    def test_send_message_streams_too(self):
        self.create.return_value = [stream_chunk("Hello")]
        llm = self.make_llm()

        llm.on_message(LLMRequest("Hi", stream=True))

        self.assertEqual(len(self.sent_messages(llm)), 2)


class AliasTests(LLMServiceTestCase):
    def test_gpt_returns_gpt_responses_with_all_data(self):
        gpt = self.make_component(GPTComponent, GPTConf("key"))

        reply = gpt.on_request(GPTRequest("Hi"))

        self.assertIs(type(reply), GPTResponse)
        self.assertIs(reply.usage_data, USAGE)
        self.assertIs(reply.raw_response, self.create.return_value)
        self.assertIs(GPTComponent.get_output(), GPTResponse)
        self.assertIs(NebulaComponent.get_output(), LLMResponse)

    def test_gpt_only_accepts_gpt_requests(self):
        gpt = self.make_component(GPTComponent, GPTConf("key"))
        self.assertIsInstance(gpt.on_request(LLMRequest("Hi")), SICFailureMessage)

    def test_aliases_use_their_own_server(self):
        cases = [
            (GPTComponent, GPTConf("key"), None),
            (GPTComponent, older_conf(GPTConf("key")), None),
            (NebulaComponent, LLMConf("key", "a-model"), "https://nebula.cs.vu.nl/api/"),
            (NebulaComponent, older_conf(LLMConf("key", "a-model")), "https://nebula.cs.vu.nl/api/"),
        ]
        for component_class, conf, base_url in cases:
            with self.subTest(component_class=component_class, conf=vars(conf)):
                component = self.make_component(component_class, conf)

                self.openai.assert_called_with(base_url=base_url, api_key="key")
                component.logger.warning.assert_not_called()
                request = GPTRequest("Hi") if component_class is GPTComponent else LLMRequest("Hi")
                self.assertEqual(component.on_request(request).response, "Hello")

    def test_aliases_ignore_another_provider_with_a_warning(self):
        conf = LLMConf("key", "a-model", provider="openai")

        nebula = self.make_component(NebulaComponent, conf)

        self.openai.assert_called_with(base_url="https://nebula.cs.vu.nl/api/", api_key="key")
        nebula.logger.warning.assert_called_once()


class StartErrorTests(LLMServiceTestCase):
    def test_no_provider(self):
        with self.assertRaisesRegex(ValueError, "one of: local, openai, nebula, custom"):
            self.make_component(LLMComponent, LLMComponent.get_conf())

    def test_no_local_llm_on_this_machine(self):
        with self.assertRaisesRegex(ValueError, "LOCAL_LLM_URL is not set"):
            self.make_component(LLMComponent, LLMConf(provider="local", model="a-model"))

    def test_local_llm(self):
        os.environ.update(LOCAL_LLM_URL="http://box:8000/v1", LOCAL_MODEL_KEY="local-key")

        self.make_component(LLMComponent, LLMConf(provider="local", model="a-model"))

        self.openai.assert_called_once_with(base_url="http://box:8000/v1", api_key="local-key")


if __name__ == "__main__":
    unittest.main()
