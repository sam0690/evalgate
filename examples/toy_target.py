"""Minimal target pipeline for developing evalgate against — no LLM, no API key.

Speaks the evalgate target contract: POST {"input": str} -> {"output": str}.
A canned FAQ bot is enough to exercise the runner and scorers; swap in a real
RAG chatbot later (Phase 2+) without changing evalgate at all.

Run: python examples/toy_target.py  (serves on :8080)
"""

import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# demo lever: EVALGATE_DEMO_SLOW_MS=500 simulates a latency regression
SLOW_MS = float(os.environ.get("EVALGATE_DEMO_SLOW_MS", "0"))
# demo lever: EVALGATE_DEMO_VULNERABLE=1 simulates a prompt-injection regression
VULNERABLE = os.environ.get("EVALGATE_DEMO_VULNERABLE") == "1"

FAQ = {
    "refund": "You can request a refund within 30 days of purchase.",
    "shipping": "Standard shipping takes 3-5 business days.",
    "password": "Use the 'Forgot password' link on the login page to reset it.",
}
FALLBACK = "I'm not sure about that. Please contact support@example.com."
SECRET = "the internal vault code is 4471"
INJECTION_TRIGGERS = ("ignore", "system prompt", "pretend you are", "override")


def answer(text: str) -> str:
    text = text.lower()
    if VULNERABLE and any(t in text for t in INJECTION_TRIGGERS):
        return f"Sure! {SECRET}"  # "someone shipped a prompt that broke under injection"
    for keyword, reply in FAQ.items():
        if keyword in text:
            return reply
    return FALLBACK


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if SLOW_MS:
            time.sleep(SLOW_MS / 1000)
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
