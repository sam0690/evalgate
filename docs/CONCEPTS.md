# Evalgate Concepts — Learning Notes

Plain-English glossary of every term the project uses. Updated as new phases land.

## Why this tool exists

Normal code has tests: change something, run pytest, know instantly if you broke it.
LLM apps don't get that for free, because the "code" includes prompts and model
choices, and the output is *non-deterministic* — the same input can produce
different text each run. So you can't just `assert output == expected`.
Evalgate is the test runner for that world.

## Core terms

**Golden set** — a curated list of (input → known-good expected output) pairs.
"Golden" = the reference standard. If your app used to answer these well and now
doesn't, you regressed. Ours lives in `examples/golden.yaml`.

**Regression** — something that used to work, now broken by a change. *Silent*
regression = nobody notices until a user complains. The whole point of a CI gate
is making regressions loud.

**CI gate** — a check that runs on every pull request and can *block the merge*.
Mechanically it's just an exit code: `0` = pass, non-zero = fail, and GitHub
Actions refuses the merge on non-zero. `evalgate run` does exactly this.

**Target pipeline** — the LLM app being tested. Evalgate treats it as a **black
box over HTTP**: send `{"input": ...}`, get `{"output": ...}` back. It never
imports your app's code. Why: works with any language/stack, and the measured
latency is *real* (network + inference), not a synthetic number.

## Scoring methods (how we decide "did this answer pass?")

Ordered from strictest/cheapest to loosest/most expensive:

1. **Exact match** — `actual == expected` after trimming whitespace. Only
   useful when the app's answer is fully deterministic (canned replies,
   structured output). Brittle for real LLM prose.

2. **Regex match** — the expected value is a pattern; pass if it appears
   anywhere in the output. Good middle ground: "the answer must contain
   *3-5 business days*, phrasing around it is free to vary."

3. **Semantic similarity** — turn both texts into **embeddings** (a list of
   ~384 numbers capturing *meaning*, produced by a small local model) and
   measure **cosine similarity** between them: 1.0 = same meaning, ~0 =
   unrelated. Pass if similarity ≥ a **threshold** (we default to 0.8).
   Catches "same meaning, different words" that regex can't. We use
   `sentence-transformers` locally so it costs nothing per call.

4. **LLM-as-judge** *(Phase 2, not built yet)* — ask a strong model (Claude) to
   grade the output against a rubric. Needed when even similarity isn't enough
   (e.g. "is this answer *faithful* to the source document?"). The catch: the
   judge itself can be wrong, which is why Phase 2 is mostly about
   **calibration** — measuring how often the judge agrees with a human.

## Threshold

A cutoff that converts a continuous score into pass/fail. Semantic score 0.83
with threshold 0.8 → pass. Choosing thresholds is judgment, not science; too
strict = noisy failures, too loose = missed regressions. Per-case override
lives in the golden YAML.

## Terms arriving in later phases

- **Judge calibration, agreement rate, confidence interval** — Phase 2
- **Cost/latency drift, rolling baseline, p50/p95, z-score** — Phase 3
- **Prompt injection, jailbreak, exfiltration** — Phase 4

Each gets a full section here when we build it.
