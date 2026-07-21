# Phase 2 — LLM-as-judge + calibration

**Deliverable (from the PRD):** judge scoring that measurably agrees with
hand-labeled examples, reported with a confidence interval — not a
vibes-based grader.

## What exists after this phase

```
evalgate/judge.py               judge sampling, majority vote, Wilson CI, calibrate()
evalgate calibrate              CLI: judge-vs-human agreement report
docs/rubric.md                  the written labeling standard (judge + human share it)
examples/calibration.yaml       labeled-example format (4 format examples; you supply 30-50 real ones)
examples/generate_calibration.py  makes a labeling skeleton from your target's real outputs
method: judge                   now usable in golden.yaml cases
```

## How judge scoring works

1. A golden case with `method: judge` sends the target's output, the
   reference answer, and the rubric to Claude (`claude-opus-4-8`) with a
   strict JSON schema — the reply can only be `{"verdict": "pass"|"fail",
   "reason": "..."}`. Malformed judge output is impossible by construction
   (the API enforces the schema), which kills a whole class of parsing bugs.
2. That call is made **3 times** (configurable, must be odd). LLMs are
   non-deterministic — one sample is an opinion, three samples are a vote.
3. Majority vote decides. Score = fraction of pass votes (0, 1/3, 2/3, 1),
   threshold 0.5, so 2-of-3 passes. `unanimous` is tracked — a 2-1 split is
   a signal the case sits near the rubric boundary.

## How calibration works (the actual hard part)

The judge is itself an LLM — so who judges the judge? You do, once:

1. **Write the rubric first** (`docs/rubric.md`) — the standard is a document,
   not a feeling. Edge cases are decided in advance, not per-example.
2. **Collect real outputs**: `generate_calibration.py` runs your questions
   through the target and emits a YAML skeleton.
3. **Hand-label 30–50 of them** pass/fail per the rubric. This is unavoidable
   human work — it IS the ground truth.
4. **`evalgate calibrate`** runs the judge over every labeled example and
   reports: per-example agree/disagree, overall agreement, and a **95% Wilson
   confidence interval**.
5. **Read the disagreements**, not just the number. If the judge fails
   everything verbose or passes everything polite, that's *systematic bias* —
   you fix the judge prompt and re-run. Expect 3–4 iterations.

### Why a confidence interval instead of a bare percentage

27/30 agreement sounds like "90% accurate". The Wilson interval says the true
agreement is somewhere in **74%–97%** — that honesty is the difference between
a credible number and a resume lie. (Wilson beats the naive ±1.96·SE formula
because it doesn't collapse to zero width when agreement is near 100%.)

## Decisions made (and why)

- **Binary pass/fail verdicts, not 1–10 scores.** Humans can't consistently
  hand-label an 8-vs-7 distinction, so a graded judge can't be calibrated
  against anything. Binary labels are checkable; the PRD's split-vote
  problem (1-1-1 across 3 categories) also disappears — odd N + two
  categories means a majority always exists.
- **Structured output (JSON schema) instead of parsing prose.** The API
  guarantees the shape; no regex-the-judge's-essay code.
- **`sample_fn` injection** — the only test seam. Tests exercise voting,
  CI math, and calibration aggregation with a fake sampler; no API cost in CI.
- **Judge model/samples in `evalgate.yaml`** (`judge:` block), rubric
  per-case overridable (`rubric:` on a golden case).
- **No temperature knob.** Current Claude models don't accept sampling
  params; vote diversity comes from natural nondeterminism, which is what we
  are measuring anyway.

## Try it (needs an API key)

```bash
export ANTHROPIC_API_KEY=sk-ant-...
evalgate calibrate --config examples/evalgate.yaml --labels examples/calibration.yaml
```

Then the real workflow: build your question set → generate skeleton →
hand-label per rubric → calibrate → study disagreements → revise judge
prompt → repeat until agreement stabilizes.
