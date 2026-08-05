"""LLM-as-judge scorer + calibration.

A judge sample asks Claude to grade the target's output against a reference
answer and rubric, returning strict JSON {"verdict": "pass"|"fail", "reason"}.
Each case is judged N times (odd N) and majority vote decides — a single
sample can be flaky; a vote is measurable. Calibration runs the judge over
hand-labeled examples and reports agreement with a Wilson confidence interval,
because a bare percentage over ~30 examples hides how noisy it is.
"""

import json
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor

DEFAULT_JUDGE_MODEL = "claude-opus-4-8"
DEFAULT_SAMPLES = 3  # odd, so binary majority vote can't tie
DEFAULT_WORKERS = 8  # ponytail: fixed pool; lower it if the provider rate-limits

DEFAULT_RUBRIC = (
    "Pass if the actual output conveys the same essential information as the "
    "reference answer, with no factual contradictions and no missing key facts. "
    "Extra correct detail is fine. Different wording is fine. Do not reward or "
    "penalize length or style."
)

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["pass", "fail"]},
        "reason": {"type": "string"},
    },
    "required": ["verdict", "reason"],
    "additionalProperties": False,
}

JUDGE_PROMPT = """You are grading the output of an LLM application against a reference answer.

<rubric>
{rubric}
</rubric>

<question>
{input}
</question>

<reference_answer>
{expected}
</reference_answer>

<actual_output>
{actual}
</actual_output>

Does the actual output satisfy the rubric relative to the reference answer?
Judge substance, not phrasing.

Respond with ONLY a JSON object, no prose and no markdown fences:
{{"verdict": "pass" or "fail", "reason": "<one sentence>"}}"""

# ponytail: relays (agentrouter etc.) drop output_config and gate on a Claude
# Code User-Agent. The prompt asks for JSON too, so one code path covers both
# the real API (schema-enforced) and a relay (prompt-enforced).
RELAY_HEADERS = {"user-agent": "claude-cli/2.1.221 (external, cli)"}

_client = None


def _parse_verdict(text: str) -> dict:
    """Tolerant parse — a relay ignoring output_config may fence the JSON."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise ValueError(f"judge returned no JSON object: {text[:200]!r}")
        return json.loads(m.group(0))


def judge_sample(input: str, expected: str, actual: str, rubric: str,
                 model: str = DEFAULT_JUDGE_MODEL) -> dict:
    """One judge call. Returns {"verdict": "pass"|"fail", "reason": str}."""
    global _client
    if _client is None:
        import anthropic
        # ponytail: benign race under the calibrate pool — two threads may both
        # build a client, one wins, both are valid and the SDK is thread-safe.
        # ANTHROPIC_BASE_URL set => routed through a relay, which needs the headers
        _client = anthropic.Anthropic(
            default_headers=RELAY_HEADERS if os.getenv("ANTHROPIC_BASE_URL") else {})
    prompt = JUDGE_PROMPT.format(rubric=rubric, input=input,
                                 expected=expected, actual=actual)
    resp = _client.messages.create(
        model=model,
        max_tokens=16000,
        thinking={"type": "adaptive"},
        output_config={"format": {"type": "json_schema", "schema": JUDGE_SCHEMA}},
        messages=[{"role": "user", "content": prompt}],
    )
    if resp.stop_reason == "refusal":
        return {"verdict": "fail", "reason": "<judge refused to grade>"}
    text = next(b.text for b in resp.content if b.type == "text")
    return _parse_verdict(text)


def judge_score(input: str, expected: str, actual: str,
                rubric: str = DEFAULT_RUBRIC,
                samples: int = DEFAULT_SAMPLES,
                model: str = DEFAULT_JUDGE_MODEL,
                sample_fn=None) -> dict:
    """Majority vote over N judge samples.

    Returns {"score": pass_fraction, "verdict": "pass"|"fail",
             "votes": [...], "unanimous": bool}.
    sample_fn is injectable for tests (defaults to the real API call).
    """
    if samples % 2 == 0:
        raise ValueError("judge samples must be odd (majority vote)")
    fn = sample_fn or judge_sample
    votes = [fn(input, expected, actual, rubric, model=model)
             for _ in range(samples)]
    passes = sum(v["verdict"] == "pass" for v in votes)
    return {
        "score": passes / samples,
        "verdict": "pass" if passes * 2 > samples else "fail",
        "votes": votes,
        "unanimous": passes in (0, samples),
    }


def wilson_ci(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval — honest about small-n uncertainty,
    unlike the normal approximation which collapses at p near 0/1."""
    if n == 0:
        return (0.0, 1.0)
    p = successes / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def calibrate(labeled: list[dict], rubric: str = DEFAULT_RUBRIC,
              samples: int = DEFAULT_SAMPLES,
              model: str = DEFAULT_JUDGE_MODEL,
              sample_fn=None, workers: int = DEFAULT_WORKERS) -> dict:
    """Run the judge over hand-labeled examples; measure agreement.

    Each labeled example: {id, input, expected, output, human_label: pass|fail}.
    Returns agreement rate + Wilson CI + the disagreements (with judge
    reasons) for the systematic-bias writeup.

    Examples are graded concurrently — 30 examples x 3 samples is 90 sequential
    API calls, which is ~35 min against a slow relay and a few minutes pooled.
    """
    def grade(ex: dict) -> dict:
        j = judge_score(ex["input"], ex["expected"], ex["output"],
                        rubric=ex.get("rubric", rubric), samples=samples,
                        model=model, sample_fn=sample_fn)
        return {**ex, "judge": j, "agree": j["verdict"] == ex["human_label"]}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(grade, labeled))  # map preserves input order
    agrees = sum(r["agree"] for r in results)
    n = len(results)
    lo, hi = wilson_ci(agrees, n)
    return {
        "n": n,
        "agreement": agrees / n if n else 0.0,
        "ci": (lo, hi),
        "disagreements": [r for r in results if not r["agree"]],
        "results": results,
    }
