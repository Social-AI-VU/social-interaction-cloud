"""
Check the parts of the LLM service that could break without anyone noticing: which server gets which key,
and what existing GPT and Nebula applications depend on.

The components are created with SICService.__init__ replaced, as in test_voice_detection.py. That skips
Redis and leaves only the configuration and the logger. The OpenAI client is replaced as well.
"""

import json
import unittest
from json import JSONDecodeError
from types import SimpleNamespace
from unittest import mock

try:
    from openai import APIConnectionError, AuthenticationError, BadRequestError
except ImportError as e:  # pragma: no cover
    raise unittest.SkipTest("llm extra not installed: {}".format(e))

# Not in the try above, because a service that cannot be imported must fail these tests and not skip them
from sic_framework.core.service_python2 import SICService
from sic_framework.services.llm import LLM, GPTConf, GPTRequest, GPTResponse, LLMComponent, LLMConf, LLMRequest
from sic_framework.services.llm.nebula import NebulaComponent
from sic_framework.services.llm.openai_adapter import httpx
from sic_framework.services.llm.openai_gpt import GPTComponent
from sic_framework.services.llm.providers import PROVIDERS, resolve_endpoint

try:
    import httpx2
    from anthropic import Anthropic
except ImportError:
    Anthropic = None

NEBULA_URL = "https://pro.nebula.cs.vu.nl/api/"


def older_conf(conf):
    """Remove the settings that a configuration made by an older SIC version does not have."""
    for name in ("provider", "base_url", "extra_body"):
        delattr(conf, name)
    return conf


def stream_chunk(text, finish_reason=None):
    choice = SimpleNamespace(delta=SimpleNamespace(content=text), finish_reason=finish_reason)
    return SimpleNamespace(choices=[choice], usage=None)


class ProviderTests(unittest.TestCase):
    def test_local_key_only_goes_to_the_local_server(self):
        environ = {"LOCAL_LLM_URL": "http://box/v1", "LOCAL_MODEL_KEY": "local-key"}
        self.assertEqual(resolve_endpoint("local", environ=environ), ("http://box/v1", "local-key"))

        # An application cannot send the local key to an address of its own
        with self.assertRaises(ValueError):
            resolve_endpoint("local", base_url="http://x/v1", environ=environ)

        for provider in set(PROVIDERS) - {"local"}:
            with self.subTest(provider=provider):
                base_url = "http://x/v1" if provider == "custom" else None
                try:
                    self.assertNotIn("local-key", resolve_endpoint(provider, base_url, environ=environ))
                except ValueError:
                    pass  # refusing to start without a key of its own is fine too


class LLMServiceTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("sic_framework.services.llm.openai_adapter.OpenAI")
        self.openai = patcher.start()
        self.addCleanup(patcher.stop)
        self.openai.return_value.api_key = "key"
        self.create = self.openai.return_value.chat.completions.create

    def make_component(self, component_class, conf):
        def fake_init(component, *args, **kwargs):
            component.params = conf
            component.logger = mock.Mock()

        with mock.patch.object(SICService, "__init__", fake_init):
            component = component_class()
        component.output_message = mock.Mock()
        return component

    def test_aliases_use_their_own_server(self):
        cases = [
            (GPTComponent, GPTConf("key"), None),
            (GPTComponent, older_conf(GPTConf("key")), None),
            (NebulaComponent, LLMConf("key", "a-model"), NEBULA_URL),
            (NebulaComponent, older_conf(LLMConf("key", "a-model")), NEBULA_URL),
            (NebulaComponent, LLMConf("key", "a-model", provider="openai"), NEBULA_URL),
            (NebulaComponent, LLMConf("key", "a-model", provider="nebula-try"), "https://try.nebula.cs.vu.nl/api/"),
        ]
        for component_class, conf, base_url in cases:
            with self.subTest(component_class=component_class, conf=vars(conf)):
                self.make_component(component_class, conf)
                kwargs = self.openai.call_args.kwargs
                self.assertEqual((kwargs["base_url"], kwargs["api_key"]), (base_url, "key"))

    def test_settings_in_the_request_go_before_the_configuration(self):
        conf = LLMConf(provider="custom", base_url="http://x/v1", model="a-model", temp=0.7, max_tokens=100)
        llm = self.make_component(LLMComponent, conf)

        # A temperature of 0 is a setting too. It used to be ignored.
        llm.on_request(LLMRequest("Hi", temp=0, max_tokens=5))

        kwargs = self.create.call_args.kwargs
        self.assertEqual((kwargs["model"], kwargs["temperature"], kwargs["max_tokens"]), ("a-model", 0, 5))

    def test_model_settings_that_a_server_can_reject(self):
        current = {"model": "gpt-6-luna", "max_completion_tokens": 100, "reasoning_effort": "none"}
        older = {"model": "older", "max_completion_tokens": 100, "temperature": 0.7}
        cases = [
            (GPTComponent, GPTConf("key"), GPTRequest("Hi"), current),
            # What an application gets that only replaces the name of its old model
            (GPTComponent, GPTConf("key", model="gpt-6-luna"), GPTRequest("Hi"), current),
            (GPTComponent, GPTConf("key", model="older"), GPTRequest("Hi"), older),
            # The effort of the default model is not sent to another model
            (GPTComponent, GPTConf("key"), GPTRequest("Hi", model="older", temp=0.7), older),
            (NebulaComponent, LLMConf("key", "a-model"), LLMRequest("Hi"),
             {"model": "a-model", "max_tokens": 100, "temperature": 0.7}),
        ]
        for component_class, conf, request, expected in cases:
            with self.subTest(component_class=component_class, conf=vars(conf), model=request.model):
                self.make_component(component_class, conf).on_request(request)
                kwargs = dict(self.create.call_args.kwargs)
                kwargs.pop("messages")
                self.assertEqual(kwargs, expected)

    def test_position_of_the_system_message(self):
        cases = [
            # Many local models only accept a system message at the start
            (NebulaComponent, LLMConf("key", "a-model", system_message="system"), ["system", "before", "now"]),
            # GPT keeps its original order for existing applications
            (GPTComponent, GPTConf("key", system_message="system"), ["before", "system", "now"]),
        ]
        for component_class, conf, expected in cases:
            with self.subTest(component_class=component_class):
                component = self.make_component(component_class, conf)
                component.on_request(GPTRequest("now", role_messages=[{"role": "user", "content": "before"}]))
                messages = self.create.call_args.kwargs["messages"]
                self.assertEqual([message["content"] for message in messages], expected)

    def test_the_next_turn_starts_with_the_previous_prompt(self):
        # A server can only use its cache if the start is exactly the same. Otherwise it is only slower.
        conf = LLMConf("key", "a-model", provider="openai", system_message="fixed")
        llm = self.make_component(LLMComponent, conf)
        prompts = []
        for request in (
            LLMRequest("one", system_message="extra"),
            LLMRequest("two", system_message="extra", context_messages=["one", {"role": "assistant", "content": "1"}]),
        ):
            llm.on_request(request)
            prompts.append(self.create.call_args.kwargs["messages"])

        self.assertEqual(prompts[1][:len(prompts[0])], prompts[0])

    def test_gpt_streams_gpt_responses_and_then_the_complete_one(self):
        # The last chunk has the usage and no choices
        usage_chunk = SimpleNamespace(choices=[], usage=SimpleNamespace(total_tokens=7))
        self.create.return_value = [
            stream_chunk("Hel"), stream_chunk(None), stream_chunk("lo"), stream_chunk(None, "length"), usage_chunk
        ]
        gpt = self.make_component(GPTComponent, GPTConf("key"))

        reply = gpt.on_request(GPTRequest("Hi", stream=True))

        sent = [call.args[0] for call in gpt.output_message.call_args_list]
        self.assertEqual(
            [(message.response, message.is_stream_chunk) for message in sent],
            [("Hel", True), ("lo", True), ("Hello", False)],
        )
        self.assertIs(sent[-1], reply)
        self.assertEqual((reply.num_tokens, reply.finish_reason), (7, "length"))
        self.assertTrue(all(isinstance(message, GPTResponse) for message in sent))

    def test_the_reasoning_is_not_part_of_the_answer(self):
        # Mistral sends a list of parts when the model reasons. A robot would say the reasoning out loud.
        thinking = {"type": "thinking", "thinking": [{"type": "text", "text": "secret"}]}
        text = {"type": "text", "text": "Hel"}
        llm = self.make_component(LLMComponent, LLMConf("key", "a-model", provider="mistral"))

        message = SimpleNamespace(content=[thinking, text])
        self.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="stop")], usage=None
        )
        self.assertEqual(llm.on_request(LLMRequest("Hi")).response, "Hel")

        # The reasoning, the piece where the answer starts, and then plain text
        self.create.return_value = [
            stream_chunk([thinking]), stream_chunk([thinking, text]), stream_chunk("lo", "stop")
        ]
        reply = llm.on_request(LLMRequest("Hi", stream=True))
        sent = [call.args[0].response for call in llm.output_message.call_args_list]
        self.assertEqual((sent, reply.response), (["Hel", "lo", "Hello"], "Hello"))

    def test_a_failed_request_gives_an_error_and_not_an_exception(self):
        # An exception stops the thread that answers requests, and with it the service
        web_request = httpx.Request("POST", "http://x/v1")
        refused = AuthenticationError(
            "Wrong key: sk-***wxyz", response=httpx.Response(401, request=web_request), body=None
        )
        failures = [
            refused,
            APIConnectionError(request=web_request),
            JSONDecodeError("not JSON", "", 0),
            # A web page, which is what a wrong address gives
            ["<html></html>"],
        ]
        for failure in failures:
            with self.subTest(failure=failure):
                self.create.side_effect = failure
                llm = self.make_component(LLMComponent, LLMConf(provider="custom", base_url="http://x", model="a-model"))
                reply = llm.on_request(LLMRequest("Hi"))
                self.assertEqual(reply.response, "")
                self.assertTrue(reply.error)
                if failure is refused:
                    self.assertNotIn("wxyz", reply.error + str(llm.logger.mock_calls))

    def test_the_reason_of_an_error_in_a_list_reaches_the_application(self):
        # Google sends its errors like this, and the client then only gives the status code
        body = [{"error": {"code": 400, "message": "Unknown model", "status": "INVALID_ARGUMENT"}}]
        response = httpx.Response(400, json=body, request=httpx.Request("POST", "http://x/v1"))
        self.create.side_effect = BadRequestError("Error code: 400", response=response, body=body)
        llm = self.make_component(LLMComponent, LLMConf("key", "a-model", provider="google"))

        self.assertIn("Unknown model", llm.on_request(LLMRequest("Hi")).error)

    def test_google_does_not_silently_replace_the_effort_none(self):
        # Google accepts "none" for every model, but uses "minimal" for the newer ones
        llm = self.make_component(LLMComponent, LLMConf("key", provider="google", reasoning_effort="none"))
        for model in ("gemini-helium", "models/gemini-helium"):
            reply = llm.on_request(LLMRequest("Hi", model=model, reasoning_effort="none"))
            self.assertIn("minimal", reply.error)
        self.create.assert_not_called()

        llm.on_request(LLMRequest("Hi", model="models/gemma-4-26b-a4b-it", reasoning_effort="none"))
        self.assertEqual(self.create.call_args.kwargs["reasoning_effort"], "none")

    def test_a_broken_stream_ends_with_the_text_so_far_and_an_error(self):
        def broken_stream():
            yield stream_chunk("Hel")
            raise httpx.RemoteProtocolError("connection closed")

        self.create.return_value = broken_stream()
        gpt = self.make_component(GPTComponent, GPTConf("key"))

        reply = gpt.on_request(GPTRequest("Hi", stream=True))

        self.assertEqual((reply.response, reply.is_stream_chunk), ("Hel", False))
        self.assertIn("connection closed", reply.error)
        self.assertIs(gpt.output_message.call_args.args[0], reply)

    def test_the_service_stops_when_the_application_stops_waiting(self):
        # Otherwise the next request waits behind one that nobody needs anymore, and fails too
        connector = LLM.__new__(LLM)
        connector.logger, connector._redis, connector.request_reply_channel = mock.Mock(), mock.Mock(), "channel"
        connector._redis.time.return_value = (100, 0)
        request = LLMRequest("Hi")
        connector.request(request, timeout=20)

        llm = self.make_component(LLMComponent, LLMConf(provider="custom", base_url="http://x", model="a-model"))
        # The request has waited 15 seconds behind another one
        llm._get_timestamp = lambda: (115, 0)
        llm.on_request(request)
        self.assertAlmostEqual(self.create.call_args.kwargs["timeout"], 5, delta=1)

        self.create.reset_mock()
        llm._get_timestamp = lambda: (121, 0)
        self.assertIn("stopped waiting", llm.on_request(request).error)
        self.create.assert_not_called()


@unittest.skipIf(Anthropic is None, "llm-anthropic extra not installed")
class AnthropicTests(unittest.TestCase):
    """These use the real client of Anthropic, with a function in the place of the server."""

    make_component = LLMServiceTests.make_component

    def ask(self, request, reply, **conf):
        """Let the component answer a request. The server gives the reply, and self.sent is what it received."""

        def server(http_request):
            self.sent = json.loads(http_request.content)
            return reply

        def make_client(**kwargs):
            return Anthropic(http_client=httpx2.Client(transport=httpx2.MockTransport(server)), **kwargs)

        with mock.patch("sic_framework.services.llm.anthropic_adapter.Anthropic", make_client):
            self.llm = self.make_component(
                LLMComponent, LLMConf("key", "a-model", provider="anthropic", return_usage_data=True, **conf)
            )
        return self.llm.on_request(request)

    @staticmethod
    def stream(*events):
        text = "".join("event: {}\ndata: {}\n\n".format(event["type"], json.dumps(event)) for event in events)
        return httpx2.Response(200, text=text, headers={"content-type": "text/event-stream"})

    def test_a_conversation_with_caching(self):
        usage = {
            "input_tokens": 1, "cache_creation_input_tokens": 20, "cache_read_input_tokens": 300, "output_tokens": 4000
        }
        answer = {
            "id": "1", "type": "message", "role": "assistant", "model": "a-model", "stop_reason": "end_turn",
            "content": [{"type": "thinking", "thinking": "", "signature": "x"}, {"type": "text", "text": "Hello"}],
            "usage": usage,
        }
        request = LLMRequest("two", system_message="extra", context_messages=["one", {"role": "assistant", "content": "1"}])

        reply = self.ask(request, httpx2.Response(200, json=answer), system_message="fixed", cache_prompt=True)

        marker = {"type": "ephemeral"}
        self.assertEqual(self.sent, {
            "model": "a-model",
            "max_tokens": 100,
            # Only the fixed part has a marker. A marker on text that changes costs money and saves nothing.
            "system": [{"type": "text", "text": "fixed", "cache_control": marker}, {"type": "text", "text": "extra"}],
            "messages": [
                {"role": "user", "content": "one"},
                {"role": "assistant", "content": "1"},
                {"role": "user", "content": "two"},
            ],
            "cache_control": marker,
        })
        self.assertEqual((reply.response, reply.finish_reason, reply.error), ("Hello", "stop", None))
        # Anthropic does not count the cached part of the prompt in input_tokens
        self.assertEqual((reply.num_tokens, reply.cached_tokens), (4321, 300))
        # An application without the package of Anthropic could not read its own classes
        self.assertIs(type(reply.usage_data), dict)

    def test_reasoning_off(self):
        # Applications use the same value as for OpenAI. Anthropic would reject it as an effort.
        self.ask(LLMRequest("Hi", reasoning_effort="none"), httpx2.Response(400, json={}))

        self.assertEqual(self.sent["thinking"], {"type": "disabled"})
        self.assertNotIn("output_config", self.sent)

    def test_a_refusal_in_a_stream(self):
        reply = self.ask(LLMRequest("Hi", stream=True), self.stream(
            {"type": "message_start", "message": {"usage": {"input_tokens": 10, "output_tokens": 1}}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Hel"}},
            {"type": "message_delta", "delta": {"stop_reason": "refusal"}, "usage": {"output_tokens": 5}},
            {"type": "message_stop"},
        ))

        # Nothing went wrong, so there is no error. Only finish_reason tells why the answer stops.
        self.assertEqual((reply.response, reply.finish_reason, reply.error), ("Hel", "refusal", None))
        self.assertEqual(reply.num_tokens, 15)

    def test_the_time_limit_also_works_while_the_model_reasons(self):
        # The server then only sends pings, which the client hides
        with mock.patch("sic_framework.services.llm.llm_service.get_deadline", return_value=0), \
                mock.patch.object(LLMComponent, "_get_time_left", return_value=5):
            reply = self.ask(LLMRequest("Hi", stream=True), self.stream({"type": "ping"}))

        self.assertIn("stopped waiting", reply.error)


if __name__ == "__main__":
    unittest.main()
