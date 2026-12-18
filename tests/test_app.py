"""Tests for the web front end (app.py). Starts the server on a free port."""
import json
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import app


class TestApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def get(self, path):
        with urllib.request.urlopen(self.base + path) as r:
            return r.status, r.read().decode("utf-8")

    def post(self, path, body: bytes):
        req = urllib.request.Request(self.base + path, data=body,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_page_and_health(self):
        status, html = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("Grounded", html)
        self.assertEqual(self.get("/healthz"), (200, "ok"))

    def test_cases_list_every_example(self):
        status, body = self.get("/api/cases")
        cases = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(len(cases), len(list(app.CASES_DIR.glob("*.json"))))
        self.assertTrue(all(c["reference"] and c["answer"] for c in cases))

    def test_check_matches_the_cli(self):
        case = next(c for c in app.load_cases() if "mixed" in c["id"])
        payload = {"reference": case["reference"], "answer": case["answer"], "required": case["required"]}
        status, report = self.post("/api/check", json.dumps(payload).encode())
        self.assertEqual(status, 200)
        self.assertEqual(report["overall"], "mixed")
        self.assertEqual(len(report["required"]), 2)
        self.assertIn(report["claims"][0]["evidence"], report["reference_sentences"])

    def test_bad_requests_get_a_readable_error(self):
        for body in (b"not json", json.dumps({"reference": "", "answer": "x"}).encode(),
                     json.dumps({"reference": "x", "answer": "x", "required": "nope"}).encode()):
            with self.subTest(body=body):
                status, data = self.post("/api/check", body)
                self.assertEqual(status, 400)
                self.assertTrue(data["error"])

    def test_unknown_path_is_404(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("/nope")
        self.assertEqual(ctx.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
