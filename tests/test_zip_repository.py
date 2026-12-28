"""Check that only the files for an installation go to a robot, and that keys stay on the computer."""

import os
import tempfile
import unittest
import zipfile

from sic_framework.core.utils import zip_sic_repository

NEEDED = [
    "setup.py",
    "README.md",
    "sic_framework/__init__.py",
    "sic_framework/core/cert.pem",
    "lib/libturbojpeg/lib32/libturbojpeg.so.0",
]
PRIVATE = [
    ".env",
    ".git/config",
    ".venv/pyvenv.cfg",
    "conf/.env",
    "conf/google/google-key.json",
    "my-key.json",
    "sic_framework/.env",
    "sic_framework/.cache/key.json",
    "sic_framework/__pycache__/utils.pyc",
]


class ZipRepositoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = os.path.join(folder.name, "social-interaction-cloud")

    def make_files(self, names):
        for name in names:
            path = os.path.join(self.repo, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as file:
                file.write(name)

    def test_only_has_the_files_for_an_installation(self):
        self.make_files(NEEDED + PRIVATE)

        with zipfile.ZipFile(zip_sic_repository(self.repo)) as archive:
            names = archive.namelist()

        self.assertEqual(sorted(names), sorted("social-interaction-cloud/" + name for name in NEEDED))

    def test_refuses_a_folder_that_is_not_a_sic_repository(self):
        self.make_files(["conf/.env"])

        with self.assertRaises(ValueError):
            zip_sic_repository(self.repo)
        self.assertFalse(os.path.exists(self.repo + ".zip"))


if __name__ == "__main__":
    unittest.main()
