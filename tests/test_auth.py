import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from migaudit.server import create_server


class AuthTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.server = create_server(
            port=0, base_dir=cls.tmp.name, data_dir=os.path.join(cls.tmp.name, "data"),
            token="test-token", read_token="read-token",
        )
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)
        cls.tmp.cleanup()

    def request(self, path, token=None):
        headers = {}
        if token:
            headers["X-API-Token"] = token
        request = urllib.request.Request(self.base + path, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def test_health_is_public(self):
        status, _ = self.request("/api/health")
        self.assertEqual(status, 200)

    def test_meta_requires_token(self):
        status, body = self.request("/api/meta")
        self.assertEqual(status, 401)
        self.assertIn("API Token", json.loads(body.decode("utf-8"))["error"])

    def test_meta_with_token(self):
        status, body = self.request("/api/meta", token="test-token")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8"))["version"], "1.3.0")

    def post(self, path, token):
        request = urllib.request.Request(
            self.base + path, data=b"{}", method="POST",
            headers={"Content-Type": "application/json", "X-API-Token": token},
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def test_read_token_can_read(self):
        status, _ = self.request("/api/meta", token="read-token")
        self.assertEqual(status, 200)

    def test_read_token_cannot_write(self):
        status, body = self.post("/api/jobs", "read-token")
        self.assertEqual(status, 403)
        self.assertIn("只读", json.loads(body.decode("utf-8"))["error"])

    def test_write_token_can_attempt_write(self):
        status, _ = self.post("/api/jobs", "test-token")
        self.assertIn(status, (400, 422))

    def test_non_loopback_requires_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                create_server(host="0.0.0.0", port=0, base_dir=tmp, data_dir=os.path.join(tmp, "data"))


if __name__ == "__main__":
    unittest.main()
