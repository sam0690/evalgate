"""Smallest check that fails if the runner or scorers break.

Run: python test_evalgate.py
Spins the toy target on a random port, runs the golden suite end-to-end.
Semantic case is skipped unless sentence-transformers is installed.
"""

import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from evalgate.cli import SCORERS, run_golden, score_exact, score_regex
from examples.toy_target import Handler

# scorer units
assert score_exact("hi", " hi ") == 1.0
assert score_exact("hi", "hello") == 0.0
assert score_regex(r"\b3-5\b", "takes 3-5 days") == 1.0
assert score_regex(r"refund", "no idea") == 0.0

# end-to-end against the toy target
server = ThreadingHTTPServer(("localhost", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()

cases = yaml.safe_load(Path("examples/golden.yaml").read_text())
try:
    import sentence_transformers  # noqa: F401
except ImportError:
    cases = [c for c in cases if c.get("method") != "semantic"]
    print("(semantic case skipped: sentence-transformers not installed)")

suite = Path("test_golden_tmp.yaml")
suite.write_text(yaml.safe_dump(cases))
try:
    config = {"target": {"url": f"http://localhost:{server.server_port}/chat"},
              "suites": {"golden": str(suite)}}
    results = run_golden(config)
    assert len(results) == len(cases)
    assert all(r["passed"] for r in results), [r for r in results if not r["passed"]]
    assert all(r["latency_ms"] > 0 for r in results)
finally:
    suite.unlink()
    server.shutdown()

print(f"ok — {len(results)} e2e cases + scorer units passed")
