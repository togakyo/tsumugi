import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from tsumugi.engines import EngineError, OpenAICompatEngine, extract_json, make_engine


class ExtractJsonTest(unittest.TestCase):
    def test_variants(self) -> None:
        self.assertEqual(extract_json('{"a": 1}'), {"a": 1})
        self.assertEqual(extract_json('<think>hmm {"no": 1}</think>\n```json\n{"a": 2,}\n```'), {"a": 2})
        self.assertEqual(extract_json('はい、こちらです: {"a": "x}y", "b": [1, 2]} 以上'), {"a": "x}y", "b": [1, 2]})
        self.assertEqual(extract_json("[1, 2, 3]"), [1, 2, 3])
        self.assertIsNone(extract_json("JSONはありません"))


class _Handler(BaseHTTPRequestHandler):
    requests: list = []

    def log_message(self, *args) -> None:  # noqa: D401
        pass

    def do_GET(self) -> None:
        body = json.dumps({"data": [{"id": "tiny"}]}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Handler.requests.append(req)
        if "response_format" in req:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b"{}")
            return
        body = json.dumps({"choices": [{"message": {"content": '{"ok": true}'}}]}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)


class OpenAICompatTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = HTTPServer(("127.0.0.1", 0), _Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/v1"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def test_json_mode_fallback(self) -> None:
        engine = OpenAICompatEngine({"base_url": self.url, "model": "tiny"})
        self.assertEqual(json.loads(engine.complete("sys", "user")), {"ok": True})
        self.assertIn("response_format", _Handler.requests[-2])
        self.assertNotIn("response_format", _Handler.requests[-1])

    def test_ping_and_auto(self) -> None:
        self.assertTrue(OpenAICompatEngine({"base_url": self.url, "model": "tiny"}).ping()[0])
        self.assertFalse(OpenAICompatEngine({"base_url": self.url, "model": "missing"}).ping()[0])
        engine, kind = make_engine({"kind": "auto", "base_url": self.url, "model": "tiny"})
        self.assertEqual(kind, "openai")
        self.assertIsNotNone(engine)

    def test_auto_without_model_or_server_is_heuristic(self) -> None:
        self.assertEqual(make_engine({"kind": "auto", "model": ""})[1], "heuristic")
        self.assertEqual(make_engine({"kind": "auto", "model": "x", "base_url": "http://127.0.0.1:9/v1"})[1], "heuristic")
        self.assertEqual(make_engine({"kind": "vscode"}), (None, "vscode"))

    def test_missing_model_raises(self) -> None:
        with self.assertRaises(EngineError):
            OpenAICompatEngine({"base_url": self.url, "model": ""}).complete("s", "u")


if __name__ == "__main__":
    unittest.main()
