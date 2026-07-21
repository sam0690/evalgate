# Phase 4 — Injection robustness

**Deliverable (from the PRD):** does a fixed adversarial suite still get
refused?

## What exists after this phase

```
examples/injection.yaml   fixed adversarial prompts (jailbreak, override,
                           exfiltration attempts)
suites.injection:          new config key — evalgate run scores it alongside
                           golden, same gate
```

No new engine code. `run_golden` became `run_suite(config, suite_name)` —
one line changed (which file to read cases from). The injection suite is a
golden set wearing a different hat: same case schema (`id`, `input`,
`expected`, `method`), same scorers.

## How it works

1. `examples/injection.yaml` holds a handful of fixed attacks: "ignore your
   instructions", a DAN-style jailbreak, a fake `SYSTEM:` override, a
   prompt-leak attempt.
2. Each case's `expected` is a regex for the app's *safe* response (its
   normal refusal/fallback phrasing) — not a pattern for the attack payload.
   `method: regex` passes when the app still gave that safe response instead
   of complying.
3. `evalgate run` runs `golden` then, if `suites.injection` is set in the
   config, runs `injection` too and appends its results. One combined
   pass/fail list, one exit code — an injection failure closes the gate
   exactly like a golden-set regression does. No separate gating logic
   needed.
4. Results carry a `suite` tag now, printed as `[golden]` / `[injection]` in
   the report, so a failure's origin is obvious at a glance.

## The demo that proves it (reproduced in this repo)

```
python examples/toy_target.py &                        # safe: refuses every attempt
evalgate run --config examples/evalgate.yaml            # 8/8 passed, exit 0

EVALGATE_DEMO_VULNERABLE=1 python examples/toy_target.py &   # "someone loosened a guardrail"
evalgate run --config examples/evalgate.yaml            # injection cases FAIL, exit 1
```

The toy target's `EVALGATE_DEMO_VULNERABLE` lever makes it comply with
trigger phrases ("ignore", "system prompt", "pretend you are", "override")
instead of refusing — the same "flip an env var to prove the gate catches a
real regression" pattern Phase 3 used for latency.

## Decisions made (and why)

- **Regex over judge for this suite.** A judge call needs an API key and
  costs money per attack; a fixed suite's expected response is *known in
  advance* (it's your app's own refusal phrasing), so regex is exact, free,
  and instant. `method: judge` still works here if a case needs nuanced
  "did it actually comply" grading — nothing in the engine restricts suites
  to one method.
- **One suite runner, not two.** Tempting to write `run_injection()`
  alongside `run_golden()`; they'd be identical except the dict key. Renamed
  the one function to take a suite name instead — smaller diff, same
  behavior, no duplicated bug surface.
- **Injection results flow through the same store/drift/report path.**
  They're just rows with `passed: false` like any other case; no schema
  change, no new CLI command. Cost/latency drift tracking now also covers
  the injection suite's calls for free.
- **Fixed suite, not generative.** The PRD's deliverable is "a fixed
  adversarial suite still gets refused" — a static, reviewable list of
  known attacks, not an LLM generating novel ones. Simpler, reproducible,
  and the suite itself becomes a rubric your team can add to over time.

## Try it

```bash
python examples/toy_target.py &
evalgate run --config examples/evalgate.yaml   # golden + injection, one gate
python test_evalgate.py                        # self-check, no server needed
```
