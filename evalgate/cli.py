"""Evalgate CLI — the runner + CI gate.

Reads evalgate.yaml, sends each case (golden set, and the injection suite if
configured) to the target HTTP endpoint, scores the response
(exact | regex | semantic | judge), prints a report, and exits non-zero if
any case fails. That exit code is what makes it a CI gate. The injection
suite is a golden set in disguise: same case format, same scorers — a fixed
adversarial prompt with a refusal pattern as its `expected` regex.
"""

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request

import yaml

from evalgate import store

DEFAULT_SEMANTIC_THRESHOLD = 0.8


# ---------------- scorers ----------------
# Each scorer: (expected, actual) -> score in [0, 1].
# Pass/fail is score >= threshold (exact/regex use threshold 1.0).

def score_exact(expected: str, actual: str) -> float:
    return 1.0 if actual.strip() == expected.strip() else 0.0


def score_regex(pattern: str, actual: str) -> float:
    return 1.0 if re.search(pattern, actual) else 0.0


_embedder = None  # loaded once; model load is ~seconds, encoding is ms


def score_semantic(expected: str, actual: str) -> float:
    global _embedder
    if _embedder is None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError:
            sys.exit("semantic scoring requires: pip install 'evalgate[semantic]'")
        _embedder = SentenceTransformer("all-MiniLM-L6-v2")
    a, b = _embedder.encode([expected, actual], normalize_embeddings=True)
    return float(a @ b)  # cosine similarity, since vectors are normalized


SCORERS = {"exact": score_exact, "regex": score_regex, "semantic": score_semantic}
# "judge" is handled separately in run_golden — it needs case context (rubric)
# and judge config, not just (expected, actual)


# ---------------- target ----------------

def call_target(url: str, text: str, timeout: float = 30.0) -> tuple[str, float, dict | None]:
    """POST {"input": text} to the target.
    Returns (output, latency_ms, usage) — usage is the target's optional
    {"input_tokens": N, "output_tokens": N} report, None if absent."""
    req = urllib.request.Request(
        url,
        data=json.dumps({"input": text}).encode(),
        headers={"Content-Type": "application/json"},
    )
    start = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.load(resp)
    latency_ms = (time.perf_counter() - start) * 1000
    return body["output"], latency_ms, body.get("usage")


# ---------------- runner ----------------

def run_suite(config: dict, suite: str = "golden") -> list[dict]:
    url = config["target"]["url"]
    judge_cfg = config.get("judge", {})
    with open(config["suites"][suite]) as f:
        cases = yaml.safe_load(f)

    results = []
    for case in cases:
        method = case.get("method", "exact")
        if method != "judge" and method not in SCORERS:
            sys.exit(f"case {case['id']!r}: unknown scoring method {method!r}")
        threshold = case.get("threshold",
                             {"semantic": DEFAULT_SEMANTIC_THRESHOLD,
                              "judge": 0.5}.get(method, 1.0))
        try:
            output, latency_ms, usage = call_target(url, case["input"])
        except (urllib.error.URLError, OSError) as e:
            results.append({"id": case["id"], "method": method, "score": 0.0,
                            "passed": False, "latency_ms": 0.0, "usage": None,
                            "cost_usd": None, "output": f"<target error: {e}>"})
            continue
        extra = {"usage": usage,
                 "cost_usd": store.cost_usd(usage, config.get("target", {}).get("model"))}
        if method == "judge":
            from evalgate import judge
            j = judge.judge_score(
                case["input"], case["expected"], output,
                rubric=case.get("rubric", judge.DEFAULT_RUBRIC),
                samples=judge_cfg.get("samples", judge.DEFAULT_SAMPLES),
                model=judge_cfg.get("model", judge.DEFAULT_JUDGE_MODEL))
            score = j["score"]
            extra["votes"] = j["votes"]
        else:
            score = SCORERS[method](case["expected"], output)
        results.append({"suite": suite, "id": case["id"], "method": method,
                        "score": score, "passed": score >= threshold,
                        "latency_ms": latency_ms, "output": output, **extra})
    return results


def run_calibrate(config: dict, labels_path: str) -> int:
    from evalgate import judge
    judge_cfg = config.get("judge", {})
    with open(labels_path) as f:
        labeled = yaml.safe_load(f)

    report = judge.calibrate(
        labeled,
        samples=judge_cfg.get("samples", judge.DEFAULT_SAMPLES),
        model=judge_cfg.get("model", judge.DEFAULT_JUDGE_MODEL),
        workers=judge_cfg.get("workers", judge.DEFAULT_WORKERS))

    for r in report["results"]:
        mark = "AGREE" if r["agree"] else "DISAGREE"
        print(f"{mark:<9} {r['id']:<30} human={r['human_label']:<5} "
              f"judge={r['judge']['verdict']:<5} votes={r['judge']['score']:.2f}")
    lo, hi = report["ci"]
    print(f"\nagreement: {report['agreement']:.1%} "
          f"(95% CI {lo:.1%}–{hi:.1%}, n={report['n']})")
    if report["disagreements"]:
        print("\ndisagreements (for bias analysis):")
        for r in report["disagreements"]:
            reason = r["judge"]["votes"][0]["reason"]
            print(f"  {r['id']}: judge said {r['judge']['verdict']!r} — {reason[:150]}")
    return 0


def print_report(results: list[dict]) -> None:
    for r in results:
        mark = "PASS" if r["passed"] else "FAIL"
        cost = f"  ${r['cost_usd']:.4f}" if r.get("cost_usd") is not None else ""
        print(f"{mark}  [{r.get('suite', 'golden'):<9}] {r['id']:<28} {r['method']:<9} "
              f"score={r['score']:.2f}  {r['latency_ms']:.0f}ms{cost}")
        if not r["passed"]:
            print(f"      output: {r['output'][:200]}")
    agg = store.aggregate(results)
    passed = sum(r["passed"] for r in results)
    cost = (f", cost ${agg['total_cost_usd']:.4f}"
            if agg["total_cost_usd"] is not None else "")
    print(f"\n{passed}/{len(results)} passed | "
          f"latency p50 {agg['p50_latency_ms']:.0f}ms "
          f"p95 {agg['p95_latency_ms']:.0f}ms{cost}")


def print_trend(label: str, current: dict, ref: dict | None) -> None:
    def delta(key, fmt):
        cur, prev = current.get(key), (ref or {}).get(key)
        if cur is None:
            return "-"
        s = fmt.format(cur)
        if prev:
            s += f" ({(cur / prev - 1) * 100:+.0f}%)"
        return s
    print(f"{label:<22} p50 {delta('p50_latency_ms', '{:.0f}ms'):<18} "
          f"p95 {delta('p95_latency_ms', '{:.0f}ms'):<18} "
          f"cost {delta('total_cost_usd', '${:.4f}'):<20} "
          f"pass {current['pass_rate']:.0%}")


def run_report(config: dict) -> int:
    conn = store.connect(config.get("results_db", "evalgate.db"))
    runs = [r[0] for r in conn.execute(
        "SELECT run_id FROM runs ORDER BY run_id DESC LIMIT 2")]
    if not runs:
        sys.exit("no runs recorded yet — run `evalgate run` first")
    current = store.run_aggregate(conn, runs[0])
    previous = store.run_aggregate(conn, runs[1]) if len(runs) > 1 else None
    window = config.get("drift", {}).get("window", store.DEFAULT_WINDOW)
    base = store.baseline(conn, runs[0], window)
    print(f"run #{runs[0]} ({current['cases']} cases) — (%) is delta vs previous run")
    print_trend("latest run", current, previous)
    if base:
        print_trend(f"baseline ({base['runs']} runs)", base, None)
        for flag in store.detect_drift(current, base,
                                       config.get("drift", {}).get(
                                           "threshold_pct", store.DEFAULT_THRESHOLD_PCT)):
            print(f"DRIFT  {flag}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evalgate")
    sub = parser.add_subparsers(dest="command", required=True)
    run_p = sub.add_parser("run", help="run the eval suite against the target")
    run_p.add_argument("--config", default="evalgate.yaml")
    run_p.add_argument("--suite", default="golden", choices=["golden"])
    cal_p = sub.add_parser("calibrate",
                           help="measure judge-vs-human agreement on labeled examples")
    cal_p.add_argument("--config", default="evalgate.yaml")
    cal_p.add_argument("--labels", default="calibration.yaml")
    rep_p = sub.add_parser("report", help="show trends vs recorded runs, no re-run")
    rep_p.add_argument("--config", default="evalgate.yaml")
    args = parser.parse_args(argv)

    with open(args.config) as f:
        config = yaml.safe_load(f)

    if args.command == "calibrate":
        return run_calibrate(config, args.labels)
    if args.command == "report":
        return run_report(config)

    results = run_suite(config, "golden")
    if "injection" in config.get("suites", {}):
        results += run_suite(config, "injection")
    print_report(results)

    conn = store.connect(config.get("results_db", "evalgate.db"))
    with open(args.config, "rb") as f:
        config_hash = hashlib.sha256(f.read()).hexdigest()[:12]
    run_id = store.save_run(conn, results, config_hash)
    drift_cfg = config.get("drift", {})
    base = store.baseline(conn, run_id, drift_cfg.get("window", store.DEFAULT_WINDOW))
    flags = store.detect_drift(store.aggregate(results), base,
                               drift_cfg.get("threshold_pct", store.DEFAULT_THRESHOLD_PCT))
    for flag in flags:
        print(f"DRIFT  {flag}")

    failed = not all(r["passed"] for r in results)
    if flags and drift_cfg.get("gate", False):
        failed = True  # drift closes the gate only when opted in — CI latency is noisy
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
