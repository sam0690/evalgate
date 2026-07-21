"""Evalgate CLI — golden-set regression testing.

Reads evalgate.yaml, sends each golden-set case to the target HTTP endpoint,
scores the response (exact | regex | semantic | judge), prints a report, and
exits non-zero if any case fails. That exit code is what makes it a CI gate.
"""

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request

import yaml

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

def call_target(url: str, text: str, timeout: float = 30.0) -> tuple[str, float]:
    """POST {"input": text} to the target, return (output, latency_ms)."""
    req = urllib.request.Request(
        url,
        data=json.dumps({"input": text}).encode(),
        headers={"Content-Type": "application/json"},
    )
    start = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.load(resp)
    latency_ms = (time.perf_counter() - start) * 1000
    return body["output"], latency_ms


# ---------------- runner ----------------

def run_golden(config: dict) -> list[dict]:
    url = config["target"]["url"]
    judge_cfg = config.get("judge", {})
    with open(config["suites"]["golden"]) as f:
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
            output, latency_ms = call_target(url, case["input"])
        except (urllib.error.URLError, OSError) as e:
            results.append({"id": case["id"], "method": method, "score": 0.0,
                            "passed": False, "latency_ms": 0.0,
                            "output": f"<target error: {e}>"})
            continue
        extra = {}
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
        results.append({"id": case["id"], "method": method, "score": score,
                        "passed": score >= threshold, "latency_ms": latency_ms,
                        "output": output, **extra})
    return results


def run_calibrate(config: dict, labels_path: str) -> int:
    from evalgate import judge
    judge_cfg = config.get("judge", {})
    with open(labels_path) as f:
        labeled = yaml.safe_load(f)

    report = judge.calibrate(
        labeled,
        samples=judge_cfg.get("samples", judge.DEFAULT_SAMPLES),
        model=judge_cfg.get("model", judge.DEFAULT_JUDGE_MODEL))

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
        print(f"{mark}  {r['id']:<30} {r['method']:<9} "
              f"score={r['score']:.2f}  {r['latency_ms']:.0f}ms")
        if not r["passed"]:
            print(f"      output: {r['output'][:200]}")
    passed = sum(r["passed"] for r in results)
    print(f"\n{passed}/{len(results)} passed")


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
    args = parser.parse_args(argv)

    with open(args.config) as f:
        config = yaml.safe_load(f)

    if args.command == "calibrate":
        return run_calibrate(config, args.labels)

    results = run_golden(config)
    print_report(results)
    return 0 if all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
