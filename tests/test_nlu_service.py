"""
Check what the NLU service asks the language model, and what it makes of the answer.

The component is created with SICService.__init__ replaced, as in test_llm_service.py. That skips Redis. The OpenAI
client is replaced as well.
"""

import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

try:
    from openai import APIConnectionError, BadRequestError, NotFoundError
except ImportError as e:  # pragma: no cover
    raise unittest.SkipTest("nlu extra not installed: {}".format(e))

# Not in the try above, because a service that cannot be imported must fail these tests and not skip them
from sic_framework.core.service_python2 import SICService
from sic_framework.services.llm.openai_adapter import httpx
from sic_framework.services.nlu import NLUComponent, NLUConf, NLURequest

INTENTS = {"names_animal": ["een kat"], "dont_know": []}
ANIMAL = {"animal": "the animal that the person likes"}


class NLUServiceTests(unittest.TestCase):
    def setUp(self):
        for patcher in (
            mock.patch.dict(os.environ, {"LOCAL_LLM_URL": "http://box/v1", "LOCAL_MODEL_KEY": "secret-key"}),
            mock.patch("sic_framework.services.nlu.language_model.time.sleep"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch("sic_framework.services.llm.openai_adapter.OpenAI")
        client = patcher.start().return_value
        self.addCleanup(patcher.stop)
        self.create = client.chat.completions.create
        self.list_models = client.models.list
        self.set_models("gemma")
        self.nlu = self.make_component()

    def make_component(self, **conf):
        def fake_init(component, *args, **kwargs):
            component.params = NLUConf(**{"provider": "local", **conf})
            component.logger = mock.Mock()

        with mock.patch.object(SICService, "__init__", fake_init):
            return NLUComponent()

    def set_models(self, *names):
        self.list_models.return_value = SimpleNamespace(data=[SimpleNamespace(id=name) for name in names])

    def ask(self, text, answer, **fields):
        """Send a request. The model gives the answer: a text, or the fields of a JSON object."""
        text_of_model = answer if isinstance(answer, str) else json.dumps(answer)
        choice = SimpleNamespace(message=SimpleNamespace(content=text_of_model), finish_reason="stop")
        self.create.side_effect = None
        self.create.return_value = SimpleNamespace(choices=[choice], usage=None)
        return self.nlu.on_request(NLURequest(text, **fields))

    def test_only_intents_lets_the_model_choose_a_label(self):
        reply = self.ask("honden", "names_animal", intents=INTENTS, question="Welk dier?")

        self.assertEqual((reply.intent, reply.entities, reply.error), ("names_animal", {}, None))
        sent = self.create.call_args.kwargs
        self.assertEqual(sent["extra_body"]["structured_outputs"], {"choice": ["names_animal", "dont_know", "none"]})
        self.assertEqual((sent["model"], sent["temperature"]), ("gemma", 0))
        for quoted in ('"honden"', '"Welk dier?"', '"een kat"'):
            self.assertIn(quoted, sent["messages"][0]["content"])

    def test_nothing_fits(self):
        reply = self.ask("het regent", "none", intents=INTENTS)
        self.assertEqual((reply.intent, reply.error), (None, None))

        # Otherwise nobody can see the difference between this intent and "nothing fits"
        self.assertIn("none", self.ask("het regent", "none", intents={"none": []}).error)

    def test_entities_with_a_description_must_be_said(self):
        cases = [
            ("Honden!", {"animal": "Honden!"}),  # without capitals and punctuation
            ("de grote hond", {"animal": "de grote hond"}),
            ("hond", {}),  # only a part of a word, for the sentence with "honden"
            ("katten", {}),  # made up
            ("", {}),
            (None, {}),
        ]
        for value, expected in cases:
            text = "ik vind de grote hond leuk" if value == "de grote hond" else "ik vind honden het leukst"
            with self.subTest(value=value):
                reply = self.ask(
                    text, {"intent": "names_animal", "entities": {"animal": value}}, intents=INTENTS, entities=ANIMAL
                )
                self.assertEqual((reply.intent, reply.entities, reply.error), ("names_animal", expected, None))

    def test_entities_with_allowed_values(self):
        entities = {"size": ["small", "large"], "intent": "why the person wants it"}
        reply = self.ask(
            "a huge one for my brother", {"entities": {"size": "large", "intent": "for my brother"}}, entities=entities
        )
        self.assertEqual(reply.entities, {"size": "large", "intent": "for my brother"})
        schema = self.create.call_args.kwargs["response_format"]["json_schema"]["schema"]
        self.assertEqual(schema["properties"]["entities"]["properties"]["size"]["enum"], ["small", "large", None])

        # A server can ignore the list
        reply = self.ask("a huge one", {"entities": {"size": "huge", "intent": None}}, entities=entities)
        self.assertEqual((reply.entities, reply.error), ({}, None))

    def test_requests_that_do_not_reach_the_server(self):
        reply = self.ask("  ", "names_animal", intents=INTENTS)
        self.assertEqual((reply.intent, reply.entities, reply.error), (None, {}, None))

        for fields in ({}, {"intents": {"ja": "ja hoor"}}, {"entities": {"size": []}}):
            with self.subTest(fields=fields):
                self.assertTrue(self.ask("", "ja", **fields).error)
        # The text must never go to a server in the cloud
        self.assertIn("Unknown", self.ask("ja", "ja", intents=INTENTS, provider="openai").error)
        self.create.assert_not_called()
        self.list_models.assert_not_called()

    def test_a_failure_gives_an_error_without_what_the_person_said(self):
        text = "geheim van Sam"
        request = httpx.Request("POST", "http://box/v1")
        # A server can repeat the request in its error
        refused = BadRequestError(text, response=httpx.Response(400, request=request), body={"message": text})
        answers = [
            "not JSON " + text,
            {"intent": text, "entities": {"animal": None}},
            {"entities": {}},
            [],
            {"entities": 1},
        ]
        failures = [refused, APIConnectionError(message=text, request=request), RuntimeError(text)]

        for failure in answers + failures:
            with self.subTest(failure=failure):
                if isinstance(failure, Exception):
                    self.create.side_effect = failure
                    reply = self.nlu.on_request(NLURequest(text, INTENTS, ANIMAL))
                else:
                    reply = self.ask(text, failure, intents=INTENTS, entities=ANIMAL)
                self.assertTrue(reply.error)
                self.assertNotIn("geheim", reply.error)

        # The next request works
        reply = self.ask(text, {"intent": "dont_know", "entities": {"animal": "Sam"}}, intents=INTENTS, entities=ANIMAL)
        self.assertEqual((reply.intent, reply.entities, reply.error), ("dont_know", {"animal": "Sam"}, None))

        log = str(self.nlu.logger.mock_calls)
        self.assertIn("1 entities", log)
        for secret in ("geheim", "Sam", "secret-key"):
            self.assertNotIn(secret, log)
        # SIC itself writes a request to the log like this
        self.assertNotIn("Sam", "{} {}".format(NLURequest(text, INTENTS, question="Sam?"), reply))

    def test_an_answer_that_was_cut_off(self):
        choice = SimpleNamespace(message=SimpleNamespace(content="dont_know"), finish_reason="length")
        self.create.return_value = SimpleNamespace(choices=[choice], usage=None)
        self.assertIn("too long", self.nlu.on_request(NLURequest("tja", INTENTS)).error)

    def test_the_model_of_the_server(self):
        for _ in range(2):
            self.ask("tja", "none", intents=INTENTS)
        self.list_models.assert_called_once()

        # The server was started again with another model
        self.create.side_effect = NotFoundError(
            "no gemma", response=httpx.Response(404, request=httpx.Request("POST", "http://box/v1")), body=None
        )
        self.assertTrue(self.nlu.on_request(NLURequest("tja", INTENTS)).error)
        self.set_models("gemma", "qwen")
        self.assertIn("gemma, qwen", self.ask("tja", "none", intents=INTENTS).error)

        self.ask("tja", "none", intents=INTENTS, model="qwen")
        self.assertEqual(self.create.call_args.kwargs["model"], "qwen")

    def test_time_limits(self):
        def sent_limit():
            timeout = self.create.call_args.kwargs["timeout"]
            return timeout.connect + timeout.read

        self.ask("tja", "none", intents=INTENTS)
        self.assertAlmostEqual(sent_limit(), 5, delta=0.5)

        # The application waits 4 seconds, and the request waited 2 seconds behind another one
        request = NLURequest("tja", INTENTS)
        request._timestamp, request._timeout = (100, 0), 4
        self.nlu._get_timestamp = lambda: (102, 0)
        self.nlu.on_request(request)
        self.assertAlmostEqual(sent_limit(), 2, delta=0.5)

        self.create.reset_mock()
        self.nlu._get_timestamp = lambda: (105, 0)
        self.assertIn("in time", self.nlu.on_request(request).error)
        self.create.assert_not_called()

    def test_a_second_attempt(self):
        self.ask("tja", "none", intents=INTENTS)
        failure = APIConnectionError(request=httpx.Request("POST", "http://box/v1"))
        self.create.side_effect = [failure, self.create.return_value]
        self.assertIsNone(self.nlu.on_request(NLURequest("tja", INTENTS)).error)

    def test_a_wrong_provider_is_an_error_at_the_start(self):
        with self.assertRaisesRegex(Exception, "local"):
            self.make_component(provider=None)


if __name__ == "__main__":
    unittest.main()
