"""
Tests for the start page of the webserver.

They call the routes with Flask's test client, so no Redis server or open port is needed. They need
the webserver extra and are skipped without it.
"""

import os
import tempfile
import threading
import unittest
from unittest import mock

try:
    from flask import Flask

    from sic_framework.services.webserver.webserver_service import (
        WebserverComponent,
        WebserverConf,
    )
except ImportError as e:
    raise unittest.SkipTest("Needs the webserver extra: {}".format(e))


class TestStartPage(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.templates_dir = folder.name

    def write_page(self, name, text):
        with open(os.path.join(self.templates_dir, name), "w") as f:
            f.write(text)

    def get_start_page(self, pages=None):
        """Open "/" and return the response. The log is in self.logger."""
        component = WebserverComponent.__new__(WebserverComponent)
        component.params = WebserverConf(templates_dir=self.templates_dir, pages=pages)
        component.logger = self.logger = mock.Mock()
        component.app = Flask(__name__, template_folder=self.templates_dir)
        component._state_lock = threading.Lock()
        component._ready_event = threading.Event()
        component.register_routes()
        return component.app.test_client().get("/")

    def logged_errors(self):
        return " ".join(str(call) for call in self.logger.error.call_args_list)

    def test_shows_the_chosen_page(self):
        self.write_page("index.html", "default page")
        self.write_page("my_page.html", "chosen page")
        # Other addresses in pages also work without the slash.
        for route in ("/", ""):
            with self.subTest(route=route):
                response = self.get_start_page({route: "my_page.html"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.text, "chosen page")

    def test_shows_index_when_no_start_page_is_chosen(self):
        self.write_page("index.html", "default page")
        self.write_page("vote.html", "vote page")
        response = self.get_start_page({"/vote": "vote.html"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, "default page")

    def test_missing_chosen_page_is_an_error(self):
        self.write_page("index.html", "default page")
        response = self.get_start_page({"/": "missing.html"})
        self.assertEqual(response.status_code, 500)
        self.assertIn("missing.html not found", response.text)
        self.assertIn("missing.html", self.logged_errors())

    def test_missing_index_still_shows_that_the_server_runs(self):
        response = self.get_start_page()
        self.assertEqual(response.status_code, 200)
        self.assertIn("No index.html found", response.text)

    def test_mistake_in_a_page_is_not_reported_as_missing(self):
        self.write_page("index.html", "{% if %}")
        self.write_page("my_page.html", "{% include 'part.html' %}")
        for pages, real_error in (
            (None, "Expected an expression"),
            ({"/": "my_page.html"}, "part.html"),
        ):
            with self.subTest(pages=pages):
                response = self.get_start_page(pages)
                self.assertEqual(response.status_code, 500)
                self.assertNotIn("found", response.text)
                self.assertIn("could not be shown", response.text)
                self.assertIn(real_error, self.logged_errors())


if __name__ == "__main__":
    unittest.main()
