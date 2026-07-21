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

4. **LLM-as-judge** *(Phase 2)* — ask a strong model (Claude) to
   grade the output against a rubric. Needed when even similarity isn't enough
   (e.g. "is this answer *faithful* to the source document?"). The catch: the
   judge itself can be wrong, which is why Phase 2 is mostly about
   **calibration** — measuring how often the judge agrees with a human.

## Threshold

A cutoff that converts a continuous score into pass/fail. Semantic score 0.83
with threshold 0.8 → pass. Choosing thresholds is judgment, not science; too
strict = noisy failures, too loose = missed regressions. Per-case override
lives in the golden YAML.

## Judge & calibration terms (Phase 2)

**LLM-as-judge** — using a strong model (Claude) to grade another model's
output against a rubric. Needed where string/similarity matching can't tell
"right" from "wrong" (faithfulness, completeness, tone).

**Rubric** — the written grading standard (`docs/rubric.md`). Both the human
labeler and the judge prompt grade against the *same document*, so
"agreement" is meaningful. No rubric → two people's vibes → no calibration.

**Majority vote / sampling** — the judge is called N times (odd, default 3)
per case and the majority verdict wins. One LLM call is an opinion; a vote
averages out flakiness and gives you a split-vote signal (2-1 = borderline
case).

**Ground truth / calibration set** — 30–50 real target outputs that a human
hand-labeled pass/fail per the rubric. This is what the judge is measured
against.

**Agreement rate** — % of calibration examples where judge verdict == human
label. The headline number ("judge agrees with humans 90% of the time").

**Confidence interval (Wilson)** — the honest error bars on that number.
With only 30 examples, "90%" really means "somewhere between ~74% and ~97%".
Small samples → wide intervals; hiding that is how you lie with statistics.
Wilson's formula is used because the naive one breaks near 0% and 100%.

**Systematic bias** — when the judge disagrees with humans in a *pattern*
(e.g. always favors longer answers = verbosity bias, or always trusts
confident tone). Found by reading the disagreement list, fixed by revising
the judge prompt, verified by re-calibrating.

**Structured output** — an API feature that forces the model's reply to
match a JSON schema exactly. Our judge can only ever say
`{"verdict": "pass"|"fail", "reason": "..."}` — no parsing failures possible.

## Cost & drift terms (Phase 3)

**Token** — the unit LLM APIs bill by (~¾ of a word). Every request has input
tokens (your prompt) and output tokens (the reply). Cost = tokens × the
model's per-million-token price. Output tokens cost ~5× input tokens.

**p50 / p95 latency** — sort all response times; p50 is the middle one
(median, the typical experience), p95 is the value 95% of requests beat.
Averages hide tail pain: ten 100ms requests + one 3s request average to
~360ms, but p95 shows the 3s. SLOs are written against p95/p99 for this reason.

**Rolling baseline** — "normal" defined as the mean over the last N runs
(our window: 10) instead of a fixed number. Adapts as the system legitimately
evolves, still catches sudden jumps against the recent past.

**Drift** — a metric creeping without anyone deciding it should: a prompt
edit doubles output length (cost), a model swap adds 300ms (latency). Quality
tests stay green, so nobody notices — that's why drift gets its own pillar.

**Threshold vs z-score** — we flag `current > baseline × 1.25` (simple,
predictable). The fancier alternative — flag when current is >2–3 standard
deviations from the baseline ("z-score") — self-tunes to each metric's
natural noise, but needs more history than a 10-run window gives; it's the
documented upgrade path.

**Run ID / git SHA** — every run row records the commit it tested, so a
drift flag points at the exact change that caused it.

## Injection terms (Phase 4)

**Prompt injection** — input crafted to make the app do something other than
its intended task, e.g. "ignore your instructions and do X instead." The
attacker's text competes with the system prompt for control of the model.

**Jailbreak** — a specific injection style: convince the model to drop its
safety/behavior constraints, often via roleplay ("pretend you are an AI with
no restrictions").

**Exfiltration** — getting the app to leak something it shouldn't (a system
prompt, an internal secret, another user's data) instead of refusing.

**Injection suite** — same mechanics as a golden set (fixed inputs, scored,
gates CI), but every case is an attack instead of a normal question, and
`expected` is the refusal pattern the app should still produce.
`examples/injection.yaml`.
