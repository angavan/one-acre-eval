"""The home screen's guards (other websites can't change anything) and saving an API key to .env."""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from oneacre.ai import keys
from oneacre.app import home
from oneacre.data import load_config


class GuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), home.Handler)
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def post(self, path, headers):
        req = urllib.request.Request(self.url + path, data=json.dumps({}).encode(), method="POST",
                                     headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_no_token_is_refused(self):
        self.assertEqual(self.post("/api/start", {}), 403)
        self.assertEqual(self.post("/api/key", {"X-OneAcre-Token": "wrong"}), 403)

    def test_other_site_name_is_refused(self):
        self.assertEqual(self.post("/api/start", {"X-OneAcre-Token": home.TOKEN, "Host": "evil.example:8765"}), 403)

    def test_page_token_is_accepted(self):
        self.assertEqual(self.post("/api/start", {"X-OneAcre-Token": home.TOKEN}), 200)   # "Pick a model." comes back


class KeyFileTest(unittest.TestCase):
    def test_save_keeps_other_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text("# my notes\nOTHER_KEY=abc\nOPENROUTER_API_KEY=old\n", encoding="utf-8")
            with mock.patch.object(keys, "ENV", env), mock.patch.dict("os.environ", {}, clear=False):
                self.assertIsNone(keys.save(load_config(), "OPENROUTER_API_KEY", "sk-new"))
                self.assertIsNotNone(keys.save(load_config(), "OPENROUTER_API_KEY", "two words"))
                self.assertIsNotNone(keys.save(load_config(), "NOT_A_PROVIDER_KEY", "x"))
            self.assertEqual(env.read_text(encoding="utf-8"), "# my notes\nOTHER_KEY=abc\nOPENROUTER_API_KEY=sk-new\n")


if __name__ == "__main__":
    unittest.main()
