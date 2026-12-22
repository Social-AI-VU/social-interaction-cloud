"""
Regression tests for Dialogflow stream errors.

Google can raise an error (e.g. OutOfRange "Audio Timeout Error") when the stream is started
and while responses are read. get_intent must return an empty QueryResult instead of raising,
because an escaping exception kills the component's request handler thread.

Requires the dialogflow extra (google-cloud-dialogflow). No network access or credentials are used.
"""

import threading
import unittest
from unittest import mock

try:
    from google.api_core import exceptions as google_exceptions

    from sic_framework.services.dialogflow.dialogflow import (
        DialogflowComponent,
        GetIntentRequest,
        QueryResult,
    )
except ImportError as e:  # pragma: no cover
    raise unittest.SkipTest("dialogflow extra not installed: {}".format(e))


def make_component(session_client):
    """Create a DialogflowComponent without connecting to Redis or Google."""
    component = DialogflowComponent.__new__(DialogflowComponent)
    component.logger = mock.Mock()
    component.params = mock.Mock(project_id="test-project", timeout=None)
    component.session_client = session_client
    component.session_client.session_path.return_value = "projects/test/sessions/0"
    component.query_input = None
    component.dialogflow_context = []
    component.message_was_final = threading.Event()
    component._signal_to_stop = threading.Event()
    component._redis = mock.Mock()
    component.component_channel = "test-channel"
    return component


def raising_iterator(error):
    """A response stream that fails while it is being read."""
    raise error
    yield  # makes this a generator


class FakeResponse(object):
    """Minimal stand-in for a StreamingDetectIntentResponse with a query result."""

    def __init__(self):
        self.recognition_result = None
        self.query_result = mock.Mock(
            action="greet", query_text="hello", fulfillment_messages=[]
        )

    def __contains__(self, key):
        return key == "query_result"


class TestDialogflowStreamErrors(unittest.TestCase):
    def assert_empty_result(self, result):
        self.assertIsInstance(result, QueryResult)
        self.assertIsNone(result.intent)
        self.assertIsNone(result.fulfillment_message)

    def test_error_when_starting_stream(self):
        client = mock.Mock()
        client.streaming_detect_intent.side_effect = google_exceptions.OutOfRange(
            "Audio Timeout Error: Long duration elapsed without audio."
        )
        component = make_component(client)

        result = component.get_intent(GetIntentRequest())

        self.assert_empty_result(result)
        component.logger.warning.assert_called_once()

    def test_error_while_reading_responses(self):
        client = mock.Mock()
        client.streaming_detect_intent.return_value = raising_iterator(
            google_exceptions.OutOfRange(
                "Audio Timeout Error: Long duration elapsed without audio."
            )
        )
        component = make_component(client)

        result = component.get_intent(GetIntentRequest())

        self.assert_empty_result(result)
        component.logger.warning.assert_called_once()

    def test_invalid_argument_still_returns_empty_result(self):
        client = mock.Mock()
        client.streaming_detect_intent.side_effect = google_exceptions.InvalidArgument(
            "bad request"
        )
        component = make_component(client)

        self.assert_empty_result(component.get_intent(GetIntentRequest()))

    def test_next_request_works_after_error(self):
        client = mock.Mock()
        response = FakeResponse()
        client.streaming_detect_intent.side_effect = [
            raising_iterator(google_exceptions.OutOfRange("Audio Timeout Error")),
            iter([response]),
        ]
        component = make_component(client)

        self.assert_empty_result(component.get_intent(GetIntentRequest()))
        result = component.get_intent(GetIntentRequest())

        self.assertIs(result.response, response)
        self.assertEqual(client.streaming_detect_intent.call_count, 2)

    def test_other_exceptions_are_not_swallowed(self):
        client = mock.Mock()
        client.streaming_detect_intent.side_effect = RuntimeError("bug")
        component = make_component(client)

        with self.assertRaises(RuntimeError):
            component.get_intent(GetIntentRequest())


if __name__ == "__main__":
    unittest.main()
