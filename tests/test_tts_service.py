"""
Check the parts of the TTS service that could break without anyone noticing: that a stop always arrives, that cut off
speech never looks complete, and that a speaker always gets a last chunk.

The component is created with SICService.__init__ replaced, as in test_llm_service.py, so there is no Redis. The speech
server is a small HTTP server that acts like vLLM-Omni: it sends its headers together with the first audio, sends
chunks without a Content-Length, and notices when the connection closes.
"""

import json
import select
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from sic_framework.core.message_python2 import StopAudioMessage
from sic_framework.core.service_python2 import SICService
from sic_framework.services.tts import RegisterVoiceRequest, TTSComponent, TTSConf, TTSRequest
from sic_framework.services.tts import speech_server, tts_service
from sic_framework.services.tts.providers import PROVIDERS, resolve_endpoint
from sic_framework.services.tts.speech_server import TIME_LIMIT_PASSED
from sic_framework.services.tts.speech_text import clean_text

RATE = 24000
CLIP = b"\0\0" * 2 * RATE
# Far more than a stop needs, and far less than the 10 seconds of a time limit
SOON = 3


class FakeSpeechServer(ThreadingHTTPServer):
    """
    Answers each request with the next plan. The last plan is used again for all requests after it.

    A plan is a list of steps: bytes to send, WAIT until the test sets `go` or the connection closes, or BREAK the
    connection.
    """

    WAIT = "wait"
    BREAK = "break"
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), FakeSpeechHandler)
        self.plans = [[b"\1\0"]]
        self.content_length = None
        self.bodies = []
        self.keys = []
        self.waiting = threading.Event()
        self.go = threading.Event()
        self.client_left = threading.Event()

    def handle_error(self, request, client_address):
        """Do not print that a client closed its connection, because that is what the service must do."""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


class FakeSpeechHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):
        server = self.server
        server.keys.append(self.headers.get("Authorization"))
        server.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        plan = server.plans.pop(0) if len(server.plans) > 1 else server.plans[0]

        has_headers = False
        for step in plan:
            if step == server.WAIT:
                if not self.wait():
                    return
            elif step == server.BREAK:
                self.close_connection = True
                return
            else:
                if not has_headers:
                    self.send_audio_headers()
                    has_headers = True
                self.send_piece(step)
        if server.content_length is None:
            self.wfile.write(b"0\r\n\r\n")

    def send_audio_headers(self):
        self.send_response(200)
        self.send_header("Content-Type", "audio/pcm")
        self.send_header("x-audio-sample-rate", str(RATE))
        if self.server.content_length is None:
            self.send_header("Transfer-Encoding", "chunked")
        else:
            self.send_header("Content-Length", str(self.server.content_length))
        self.end_headers()

    def send_piece(self, data):
        if self.server.content_length is None:
            data = b"%x\r\n%s\r\n" % (len(data), data)
        self.wfile.write(data)

    def wait(self):
        """Return False if the client closes the connection."""
        self.server.waiting.set()
        while not self.server.go.is_set():
            if select.select([self.connection], [], [], 0.02)[0]:
                self.close_connection = True
                self.server.client_left.set()
                return False
        return True


WAIT, BREAK = FakeSpeechServer.WAIT, FakeSpeechServer.BREAK


class TTSServiceTests(unittest.TestCase):
    def setUp(self):
        self.server = FakeSpeechServer()
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.go.set)

        environ = {"LOCAL_TTS_URL": "http://127.0.0.1:{}/v1".format(self.server.server_port), "LOCAL_MODEL_KEY": "key"}
        patcher = mock.patch.dict("os.environ", environ)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.clock = 100
        self.tts = self.make_component()
        self.assertIsNone(self.tts.on_request(self.sent(RegisterVoiceRequest("robin", CLIP, RATE, "Hallo!"))).error)
        self.server.bodies.clear()

    def make_component(self):
        def fake_init(component, *args, **kwargs):
            component.params = TTSConf(provider="local", voice="robin")
            component.logger = mock.Mock()
            component._signal_to_stop = threading.Event()
            # stop() of the base class waits for these two
            component._stopped = threading.Event()
            component._stopped.set()
            component._no_active_calls = threading.Event()
            component._no_active_calls.set()

        with mock.patch.object(SICService, "__init__", fake_init):
            component = TTSComponent()
        component._get_timestamp = lambda: (self.clock, 0)
        self.chunks = []
        component.output_message = self.chunks.append
        return component

    def sent(self, message, timeout=None):
        """Do what the connector does when it sends a message. Every message is one second later."""
        self.clock += 1
        message._timestamp = (self.clock, 0)
        if timeout is not None:
            message._timeout = timeout
        return message

    def start(self, request):
        """Handle a request on another thread. Returns a function that waits for the reply."""
        replies = []
        thread = threading.Thread(target=lambda: replies.append(self.tts.on_request(request)), daemon=True)
        thread.start()

        def get_reply():
            thread.join(SOON)
            self.assertFalse(thread.is_alive(), "The request did not end quickly")
            return replies[0]

        return get_reply

    def wait_for(self, event):
        self.assertTrue(event.wait(SOON))

    def assert_last_chunk(self):
        self.assertEqual([chunk.is_last for chunk in self.chunks], [False] * (len(self.chunks) - 1) + [True])
        self.assertEqual(self.chunks[-1].waveform, b"")

    def test_pieces_arrive_while_the_server_is_still_busy(self):
        self.server.plans = [[b"\1\0\2\0", WAIT, b"\3\0"]]
        first_chunk = threading.Event()
        self.tts.output_message = lambda chunk: (self.chunks.append(chunk), first_chunk.set())
        request = self.sent(TTSRequest("Hoi!", stream=True, seed=3))

        get_reply = self.start(request)
        self.wait_for(first_chunk)
        self.assertEqual(self.chunks[0].waveform, b"\1\0\2\0")
        self.server.go.set()
        reply = get_reply()

        self.assert_last_chunk()
        self.assertEqual(reply.waveform, b"\1\0\2\0\3\0")
        self.assertEqual(b"".join(chunk.waveform for chunk in self.chunks), reply.waveform)
        self.assertEqual({(chunk.stream_id, chunk.sample_rate) for chunk in self.chunks}, {(request.stream_id, RATE)})
        self.assertEqual((reply.stream_id, reply.sample_rate), (request.stream_id, RATE))
        self.assertEqual((reply.stopped, reply.error), (False, None))

        body = self.server.bodies[0]
        self.assertEqual((body["input"], body["ref_text"], body["seed"]), ("Hoi!", "Hallo!", 3))
        self.assertTrue(body["ref_audio"].startswith("data:audio/wav;base64,"))
        # The server chooses these itself if they are left out
        self.assertFalse({"model", "sample_rate"} & set(body))

    def test_odd_pieces_become_whole_samples(self):
        self.server.plans = [[b"\1", b"\2\3\4", b"\5", b"\6\7", b"\x08"]]
        reply = self.tts.on_request(self.sent(TTSRequest("Hoi!", stream=True)))

        self.assertEqual(reply.waveform, b"\1\2\3\4\5\6\7\x08")
        self.assertEqual(b"".join(chunk.waveform for chunk in self.chunks), reply.waveform)
        self.assertTrue(all(len(chunk.waveform) % 2 == 0 for chunk in self.chunks))

    def test_stop_before_and_during_the_audio(self):
        for plan, audio in (([WAIT], b""), ([b"\1\0", WAIT], b"\1\0")):
            for stop_everything in (False, True):
                with self.subTest(audio=audio, stop_everything=stop_everything):
                    self.chunks.clear()
                    self.server.plans = [plan, [b"\2\0"]]
                    self.server.waiting.clear()
                    self.server.client_left.clear()
                    first_chunk = threading.Event()
                    self.tts.output_message = lambda chunk: (self.chunks.append(chunk), first_chunk.set())
                    request = self.sent(TTSRequest("Hoi!", stream=True))

                    get_reply = self.start(request)
                    self.wait_for(self.server.waiting)
                    if audio:
                        self.wait_for(first_chunk)
                    stop_id = None if stop_everything else request.stream_id
                    self.tts.on_message(self.sent(StopAudioMessage(stop_id)))
                    reply = get_reply()

                    self.assertEqual((reply.stopped, reply.error, reply.waveform), (True, None, audio))
                    self.assert_last_chunk()
                    # Otherwise the model keeps working on speech that nobody hears
                    self.wait_for(self.server.client_left)
                    # Requests that are sent after the stop work normally
                    self.assertEqual(self.tts.on_request(self.sent(TTSRequest("En nu?"))).waveform, b"\2\0")

    def test_stop_a_waiting_request(self):
        first, second, third = [self.sent(TTSRequest(text, stream=True)) for text in ("een", "twee", "drie")]
        self.tts.on_message(self.sent(StopAudioMessage(second.stream_id)))

        replies = [self.tts.on_request(request) for request in (first, second, third)]

        self.assertEqual([reply.stopped for reply in replies], [False, True, False])
        self.assertEqual([body["input"] for body in self.server.bodies], ["een", "drie"])
        self.assertEqual([c.stream_id for c in self.chunks if c.is_last], [r.stream_id for r in (first, second, third)])

    def test_a_stop_message_does_not_end_a_registration(self):
        self.server.plans = [[WAIT, b"\1\0"]]
        get_reply = self.start(self.sent(RegisterVoiceRequest("kim", CLIP, RATE, "Hallo!")))
        self.wait_for(self.server.waiting)
        self.tts.on_message(self.sent(StopAudioMessage()))
        self.server.go.set()

        self.assertIsNone(get_reply().error)
        self.assertIsNone(self.tts.on_request(self.sent(TTSRequest("Hoi!", voice="kim"))).error)

    def test_the_end_of_the_application_ends_every_request(self):
        for request in (TTSRequest("Hoi!"), RegisterVoiceRequest("robin", CLIP, RATE, "Hallo!")):
            with self.subTest(request=type(request).__name__):
                self.tts = self.make_component()
                self.server.plans = [[b"\1\0"], [WAIT]]
                self.tts.on_request(self.sent(RegisterVoiceRequest("robin", CLIP, RATE, "Hallo!")))
                self.server.waiting.clear()
                self.server.client_left.clear()

                get_reply = self.start(self.sent(request))
                self.wait_for(self.server.waiting)
                waiting_request = self.sent(TTSRequest("Nog iets", stream=True))
                self.tts.stop()
                reply = get_reply()

                self.assertTrue(getattr(reply, "stopped", False) or reply.error)
                self.wait_for(self.server.client_left)

                # A request that was waiting for its turn must not start anymore
                number_of_requests = len(self.server.bodies)
                self.assertTrue(self.tts.on_request(waiting_request).stopped)
                self.assertEqual(len(self.server.bodies), number_of_requests)
                self.assert_last_chunk()

    def test_a_broken_connection_does_not_look_like_complete_speech(self):
        # With a Content-Length, Python does not notice by itself that audio is missing
        for content_length in (None, 100):
            with self.subTest(content_length=content_length):
                self.chunks.clear()
                self.server.content_length = content_length
                self.server.plans = [[b"\1\0", BREAK]]
                reply = self.tts.on_request(self.sent(TTSRequest("Hoi!", stream=True)))

                self.assertIn("broke", reply.error)
                self.assertEqual((reply.waveform, reply.stopped), (b"\1\0", False))
                self.assert_last_chunk()

    def test_time_limits(self):
        cases = [
            # (plan, limit of the application, error)
            ([WAIT], None, "no audio within"),
            ([b"\1\0", WAIT], None, "stopped sending audio"),
            ([WAIT], 0.3, TIME_LIMIT_PASSED),
            ([b"\1\0", WAIT], 0.3, TIME_LIMIT_PASSED),
        ]
        for plan, timeout, error in cases:
            with self.subTest(plan=plan, timeout=timeout):
                self.chunks.clear()
                self.server.client_left.clear()
                self.server.plans = [plan]
                limit = 0.3 if timeout is None else 60
                with mock.patch.object(tts_service, "FIRST_AUDIO_LIMIT", limit), \
                        mock.patch.object(speech_server, "PIECE_LIMIT", limit):
                    reply = self.start(self.sent(TTSRequest("Hoi!", stream=True), timeout))()

                self.assertIn(error, reply.error)
                self.assert_last_chunk()
                self.wait_for(self.server.client_left)

    def test_a_request_whose_time_passed_before_its_turn(self):
        request = self.sent(TTSRequest("Hoi!", stream=True), timeout=5)
        self.clock += 6  # the request before it took this long
        reply = self.tts.on_request(request)

        self.assertEqual((reply.error, reply.stopped), (TIME_LIMIT_PASSED, False))
        self.assertEqual(self.server.bodies, [])
        self.assert_last_chunk()

    def test_nothing_is_sent_without_a_registered_voice(self):
        # Otherwise the server uses another voice for every sentence
        reply = self.tts.on_request(self.sent(TTSRequest("Hoi!", voice="kim", stream=True)))

        self.assertIn("not registered", reply.error)
        self.assertEqual(self.server.bodies, [])
        self.assert_last_chunk()

    def test_a_voice_is_only_kept_if_it_works(self):
        for plan, clip in (([BREAK], CLIP), ([b"\1\0"], CLIP[:RATE])):
            self.server.plans = [plan]
            self.assertTrue(self.tts.on_request(self.sent(RegisterVoiceRequest("kim", clip, RATE, "Hallo!"))).error)
        self.assertIn("not registered", self.tts.on_request(self.sent(TTSRequest("Hoi!", voice="kim"))).error)

    def test_the_key_only_goes_to_its_own_server(self):
        self.tts.on_request(self.sent(TTSRequest("Hoi!")))
        self.assertEqual(set(self.server.keys), {"Bearer key"})

        other = {"base_url_env": "OTHER_URL", "api_key_env": "OTHER_KEY", "speech_tags": False}
        environ = {"LOCAL_TTS_URL": "http://box/v1", "LOCAL_MODEL_KEY": "local-key", "OTHER_URL": "http://x/v1"}
        with mock.patch.dict(PROVIDERS, {"other": other}):
            self.assertEqual(resolve_endpoint("local", environ), ("http://box/v1", "local-key"))
            self.assertEqual(resolve_endpoint("other", environ), ("http://x/v1", None))


class CleanTextTests(unittest.TestCase):
    def test_clean_text(self):
        unchanged = "Zo’n 3,5 meter… “ja” – €5, 20°C? © 2026 → Één!"
        tagged = "<|emotion:amusement|>Hahaha! 😂"
        cases = [
            ("Hoi 😀! Leuk", True, "Hoi! Leuk"),
            ("Super!😀Goed zo", True, "Super! Goed zo"),
            ("Ik hou ❤️ van 👩‍🚀 🇳🇱 jou", True, "Ik hou van jou"),
            ("(😀 leuk 😀) toch", True, "(leuk) toch"),
            (unchanged, True, unchanged),
            (unchanged, False, unchanged),
            ("Kies 1️⃣ of 2️⃣", True, "Kies 1 of 2"),
            (tagged, True, "<|emotion:amusement|>Hahaha!"),
            (tagged, False, "Hahaha!"),
            ("👍🏽", True, ""),
        ]
        for text, keep_tags, expected in cases:
            with self.subTest(text=text, keep_tags=keep_tags):
                self.assertEqual(clean_text(text, keep_tags), expected)


if __name__ == "__main__":
    unittest.main()
