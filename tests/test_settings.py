import tempfile
import unittest
from pathlib import Path

from runtime.run import SettingsError, threads


class SettingsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "options.json"

    def test_priority(self):
        self.assertEqual(threads(self.path, {}), 2)
        self.assertEqual(threads(self.path, {"TTS_THREADS": "16"}), 16)
        self.path.write_text("{}")
        self.assertEqual(threads(self.path, {"TTS_THREADS": "3"}), 3)
        for n in (1, 16):
            self.path.write_text(f'{{"threads": {n}}}')
            self.assertEqual(threads(self.path, {"TTS_THREADS": "bad"}), n)

    def test_invalid_values_do_not_fall_back(self):
        for value in ("", "-1", "0", "17", "1.5", "true", "two"):
            with self.subTest(value=value), self.assertRaisesRegex(SettingsError, "TTS_THREADS"):
                threads(self.path, {"TTS_THREADS": value})
        for value in ('"2"', "true", "null", "2.0", "-1", "0", "17"):
            self.path.write_text(f'{{"threads": {value}}}')
            with self.subTest(value=value), self.assertRaisesRegex(SettingsError, "threads"):
                threads(self.path, {"TTS_THREADS": "2"})
        for raw in ("[2]", "null", "{", ""):
            self.path.write_text(raw)
            with self.subTest(raw=raw), self.assertRaisesRegex(SettingsError, "options.json"):
                threads(self.path, {})
