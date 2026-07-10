"""Minimal target pipeline for developing evalgate against — no LLM, no API key.

Speaks the evalgate target contract: POST {"input": str} -> {"output": str}.
A canned FAQ bot is enough to exercise the runner and scorers; swap in a real
RAG chatbot later (Phase 2+) without changing evalgate at all.

Run: python examples/toy_target.py  (serves on :8080)
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FAQ = {
    "refund": "You can request a refund within 30 days of purchase.",
    "shipping": "Standard shipping takes 3-5 business days.",
    "password": "Use the 'Forgot password' link on the login page to reset it.",
}
FALLBACK = "I'm not sure about that. Please contact support@example.com."


def answer(text: str) -> str:
    text = text.lower()
    for keyword, reply in FAQ.items():
        if keyword in text:
            return reply
    return FALLBACK


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        reply = json.dumps({"output": answer(body["input"])}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, *args):  # quiet
        pass


if __name__ == "__main__":
    print("toy target on http://localhost:8080")
    ThreadingHTTPServer(("", 8080), Handler).serve_forever()
