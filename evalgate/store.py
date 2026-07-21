"""Results history (SQLite) + cost computation + drift detection.

Every `evalgate run` appends a run row and per-case result rows. Drift
compares the current run's aggregates against the mean of the last N runs
(the rolling baseline) and flags increases beyond a percentage threshold.
"""

import sqlite3
import statistics
import subprocess
import time

# $ per million tokens (input, output)
PRICING = {
    "claude-fable-5": (10.0, 50.0),
    "claude-opus-4-8": (5.0, 25.0),
    "claude-sonnet-5": (3.0, 15.0),
    "claude-haiku-4-5": (1.0, 5.0),
}

DEFAULT_WINDOW = 10
DEFAULT_THRESHOLD_PCT = 25

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp REAL, git_sha TEXT, config_hash TEXT);
CREATE TABLE IF NOT EXISTS results (
    run_id INTEGER, case_id TEXT, method TEXT, score REAL, passed INTEGER,
    latency_ms REAL, input_tokens INTEGER, output_tokens INTEGER,
    cost_usd REAL, output TEXT);
"""


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    return conn


def cost_usd(usage: dict | None, model: str | None) -> float | None:
    """None when the target reports no usage or the model is unpriced."""
    if not usage or model not in PRICING:
        return None
    p_in, p_out = PRICING[model]
    return (usage.get("input_tokens", 0) * p_in
            + usage.get("output_tokens", 0) * p_out) / 1e6


def save_run(conn: sqlite3.Connection, results: list[dict],
             config_hash: str = "") -> int:
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True).stdout.strip()
    except OSError:
        sha = ""
    cur = conn.execute(
        "INSERT INTO runs (timestamp, git_sha, config_hash) VALUES (?, ?, ?)",
        (time.time(), sha, config_hash))
    run_id = cur.lastrowid
    conn.executemany(
        "INSERT INTO results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(run_id, r["id"], r["method"], r["score"], int(r["passed"]),
          r["latency_ms"], (r.get("usage") or {}).get("input_tokens"),
          (r.get("usage") or {}).get("output_tokens"), r.get("cost_usd"),
          r["output"][:2000]) for r in results])
    conn.commit()
    return run_id


def _pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, int(q * len(s)))]


def aggregate(results: list[dict]) -> dict:
    """One run's headline numbers."""
    lat = [r["latency_ms"] for r in results]
    costs = [r["cost_usd"] for r in results if r.get("cost_usd") is not None]
    return {
        "cases": len(results),
        "pass_rate": sum(r["passed"] for r in results) / len(results) if results else 0.0,
        "p50_latency_ms": _pct(lat, 0.50),
        "p95_latency_ms": _pct(lat, 0.95),
        "total_cost_usd": sum(costs) if costs else None,
    }


def run_aggregate(conn: sqlite3.Connection, run_id: int) -> dict | None:
    rows = conn.execute(
        "SELECT latency_ms, cost_usd, passed FROM results WHERE run_id = ?",
        (run_id,)).fetchall()
    if not rows:
        return None
    return aggregate([{"latency_ms": lat, "cost_usd": cost, "passed": p,
                       "id": "", "method": "", "score": 0, "output": ""}
                      for lat, cost, p in rows])


def baseline(conn: sqlite3.Connection, before_run_id: int,
             window: int = DEFAULT_WINDOW) -> dict | None:
    """Mean of per-run aggregates over the last `window` runs before this one."""
    run_ids = [r[0] for r in conn.execute(
        "SELECT run_id FROM runs WHERE run_id < ? ORDER BY run_id DESC LIMIT ?",
        (before_run_id, window))]
    aggs = [a for rid in run_ids if (a := run_aggregate(conn, rid))]
    if not aggs:
        return None
    out = {"runs": len(aggs)}
    for key in ("p50_latency_ms", "p95_latency_ms", "total_cost_usd", "pass_rate"):
        vals = [a[key] for a in aggs if a[key] is not None]
        out[key] = statistics.mean(vals) if vals else None
    return out


def detect_drift(current: dict, base: dict | None,
                 threshold_pct: float = DEFAULT_THRESHOLD_PCT) -> list[str]:
    """Human-readable flags where current exceeds baseline by > threshold.
    ponytail: flat %-threshold; z-score vs rolling stddev if false positives bite."""
    if not base:
        return []
    flags = []
    checks = [("p50 latency", "p50_latency_ms", "{:.0f}ms"),
              ("p95 latency", "p95_latency_ms", "{:.0f}ms"),
              ("cost per run", "total_cost_usd", "${:.4f}")]
    for label, key, fmt in checks:
        cur, ref = current.get(key), base.get(key)
        if cur and ref and cur > ref * (1 + threshold_pct / 100):
            flags.append(f"{label} +{(cur / ref - 1) * 100:.0f}% vs baseline "
                         f"({fmt.format(cur)} vs {fmt.format(ref)}, "
                         f"n={base['runs']} runs)")
    return flags
